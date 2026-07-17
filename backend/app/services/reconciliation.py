"""Reconciliation diff engine (Phase 3): matches entitlements to invoice line
items per customer and generates evidence-backed recovery cases for every
discrepancy found. Only contract terms that cleared the Section 5
verification checkpoint (auto_approved or human-approved) are eligible.
"""
import re

from dateutil import parser as date_parser
from sqlalchemy.orm import Session

from app.models.contract import Contract
from app.models.contract_term import ContractTerm, TermType
from app.models.invoice import Invoice
from app.models.manual_match import ManualMatch
from app.models.reconciliation_run import ReconciliationRun, RunStatus
from app.models.recovery_case import CaseStatus, RecoveryCase
# confidence.py is the rules-based verification layer, not the LLM path —
# importing its currency-code list here keeps one definition of "what counts
# as a currency" across extraction sanity checks and this guard.
from app.services.confidence import COMMON_CURRENCY_CODES

DELTA_THRESHOLD = 0.01  # ignore rounding noise below one cent

# Generic billing vocabulary excluded from the word-overlap matcher below —
# these appear on almost every line item/clause regardless of product, so
# matching on them alone would false-positive-match unrelated terms (e.g.
# "Support Fee" vs "License Fee" sharing only "fee").
_GENERIC_BILLING_WORDS = {
    "the", "a", "an", "of", "for", "and", "or", "to", "in", "on", "at", "is",
    "are", "with", "this", "that", "fee", "fees", "monthly", "annual",
    "annually", "per", "seat", "seats", "charge", "charges", "cost", "price",
    "pricing", "amount", "total", "subscription", "service", "services",
    "billed", "billing", "bill", "invoice", "invoiced", "invoicing",
}


def _significant_words(text: str) -> set[str]:
    words = re.findall(r"[a-z]+", text.lower())
    return {w for w in words if len(w) > 3 and w not in _GENERIC_BILLING_WORDS}


def _matches(term: ContractTerm, line_item: dict) -> bool:
    """Match a line item description against a term three ways:

    1. The term's own type/unit vocabulary literally appearing in the
       description (e.g. an invoice line that says "price escalator seat
       fee") — works when invoice naming is deliberately consistent with
       contract terminology.
    2. A significant word shared between the term's source clause and the
       description (e.g. contract clause "Enterprise Platform entitlement"
       vs. invoice line "Enterprise Platform seat fee") — works for more
       realistic, independently-worded invoices, which #1 alone missed in
       live testing (a real Xero invoice line matched zero contract terms
       because neither literally contained "price"/"discount"/etc.).
    3. A significant word shared between the term's product_name and the
       description. Needed on top of #2 because in structured/tabular
       contracts the product name and the price often sit in different
       rows — the extracted source_clause_text for the price alone can be
       as generic as "Annual Subscription Fee", sharing no vocabulary with
       an invoice line like "Enterprise AI License" even though the same
       contract clearly names that product elsewhere. product_name is
       extracted separately for exactly this (see extraction.py).

    Still no ML/embeddings (deferred per SKILL.md Section 8) — just a wider,
    still-plain-Python keyword heuristic. If a contract genuinely never
    identifies a product name anywhere and the price clause shares no
    vocabulary with the invoice line either, no keyword-based matcher can
    link them — that's an honest limitation, not something this broadening
    papers over.
    """
    description = line_item.get("description", "").lower()
    if term.term_type.value in description or term.unit.lower().replace("_", " ") in description:
        return True

    description_words = _significant_words(description)
    clause_words = _significant_words(term.source_clause_text)
    if clause_words & description_words:
        return True

    if term.product_name:
        product_words = _significant_words(term.product_name)
        if product_words & description_words:
            return True

    return False


def _effective_on_or_before(term_effective_date: str | None, invoice_date: str) -> bool:
    # No recorded date means the term is unconstrained (e.g. a flat price
    # with no date anywhere in the contract) — it applies to every invoice,
    # not to none of them. See confidence.py's _is_date_required: only
    # escalators and (non-open-ended) discounts are ever required to have
    # a date, so this is the common, expected case for prices/entitlements.
    if not term_effective_date:
        return True
    try:
        return date_parser.isoparse(term_effective_date).date() <= date_parser.isoparse(invoice_date).date()
    except (ValueError, TypeError):
        return False


def _dedupe_identical_clauses(terms: list[ContractTerm]) -> list[ContractTerm]:
    """Collapse terms that are exact duplicates of the same clause (same
    type, value, unit, date, and source text) down to one, keeping the
    first. Found live: the same contract PDF got uploaded twice for a
    customer, producing two identical "Year 1 Discount (20%)" terms —
    both matched the same invoice line item and both got applied, silently
    doubling the discount ($18,000 -> $10,800 instead of $14,400). This is
    deliberately a narrow, exact-duplicate check, not deduping by value
    alone — two genuinely different discounts that happen to share a value
    (e.g. two different products each getting "10% off" on the same date)
    must still both apply."""
    seen: set[tuple] = set()
    deduped = []
    for term in terms:
        key = (term.term_type, float(term.value), term.unit.lower(), term.effective_date, term.source_clause_text)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(term)
    return deduped


def _expected_amount_for_line_item(
    line_item: dict, eligible_terms: list[ContractTerm], invoice_date: str
) -> tuple[float, list[ContractTerm], list[dict]]:
    """The third return value is a step-by-step breakdown of how `expected`
    was derived (one entry per term actually applied, in application
    order) — stored on the resulting case's evidence so the case detail
    page can show the real arithmetic instead of just a bare "expected vs.
    billed" pair. Previously there was no record of *why* a given dollar
    figure was expected, only the final number."""
    matched = [
        t
        for t in eligible_terms
        if _matches(t, line_item) and _effective_on_or_before(t.effective_date, invoice_date)
    ]
    expected, breakdown = apply_matched_terms(line_item, matched)
    return expected, matched, breakdown


def _latest_price_term(price_terms: list[ContractTerm]) -> ContractTerm:
    """Among several matched price/entitlement terms, the applicable one is
    whichever has the most recent effective_date — a later price-schedule
    entry supersedes an earlier one, the same "most current price wins"
    logic any dated price list follows. Undated terms rank below any dated
    one (a flat, date-agnostic price is the fallback, not the override).
    Ties on date prefer the higher value: when a contract states both a
    gross figure and an already-net one for the same date (common when a
    pricing table lists a computed subtotal alongside the base rate), the
    higher one is the safer pick — the lower one is far more likely to
    already have a discount baked in, which would double-count once a
    separate discount term is applied to it too."""

    def sort_key(t: ContractTerm):
        if not t.effective_date:
            return (0, None, float(t.value))
        try:
            return (1, date_parser.isoparse(t.effective_date).date(), float(t.value))
        except (ValueError, TypeError):
            return (0, None, float(t.value))

    return max(price_terms, key=sort_key)


def _is_superseded_by_later_price(adjustment: ContractTerm, price_terms: list[ContractTerm]) -> bool:
    """A discount/escalator only applies up until a newer, explicitly dated
    price term takes over — without this, e.g. a "Year 1 only" discount
    (the schema has no way to record an end date, only a start) keeps
    reducing every subsequent year's price forever. Found live: a contract
    stated both "Year 1 Discount: 10%" / "-$2,500" AND a full year-by-year
    billing table with each year's already-computed total — the $2,500
    discount kept getting reapplied to years 2 and 3 too, even though
    those years' own dated price terms already reflect no discount
    (produced the exact same wrong expected amount for all three years)."""
    if not adjustment.effective_date:
        return False  # no date at all -> no window concept, always applies
    try:
        adjustment_date = date_parser.isoparse(adjustment.effective_date).date()
    except (ValueError, TypeError):
        return False
    for price in price_terms:
        if not price.effective_date:
            continue
        try:
            price_date = date_parser.isoparse(price.effective_date).date()
        except (ValueError, TypeError):
            continue
        if price_date > adjustment_date:
            return True
    return False


def _price_is_scheduled_successor(best_price: ContractTerm, price_terms: list[ContractTerm]) -> bool:
    """True when the applied price is a *later* entry in an explicit
    per-period price schedule — i.e. some other matched price term is dated
    strictly earlier. Such a figure already reflects every escalation up to
    its own period (a year-by-year billing table states each year's
    already-escalated total), so a separately-stated escalator term must not
    be stacked on top of it. Found live: a contract carried both a schedule
    (Year 1 $17,000 / Year 2 $21,000 / Year 3 $22,050) AND a restated
    "5% annual escalation", so the Year 2 invoice computed
    $21,000 * 1.05 = $22,050 instead of the schedule's own $21,000,
    double-counting the escalation the schedule had already applied.

    A single, base-only price with an escalator — the ordinary "derive
    future years from the base rate" case — is deliberately untouched: there
    is no strictly-earlier price for the base to be a successor of, so this
    returns False and the escalator applies as normal."""
    if not best_price.effective_date:
        return False
    try:
        best_date = date_parser.isoparse(best_price.effective_date).date()
    except (ValueError, TypeError):
        return False
    for other in price_terms:
        if other is best_price or not other.effective_date:
            continue
        try:
            other_date = date_parser.isoparse(other.effective_date).date()
        except (ValueError, TypeError):
            continue
        if other_date < best_date:
            return True
    return False


def apply_matched_terms(line_item: dict, matched: list[ContractTerm]) -> tuple[float, list[dict]]:
    """Applies already-matched terms to a line item, returning
    (expected_amount, calculation_breakdown). Split from
    _expected_amount_for_line_item so a manual invoice-line↔term link (made
    from the Unmatched lines view, where the automatic matcher found
    nothing by definition) can compute expected/breakdown through the exact
    same arithmetic as an automatic match, without going through _matches."""
    price_terms = _dedupe_identical_clauses(
        [t for t in matched if t.term_type == TermType.price or t.term_type == TermType.entitlement]
    )
    escalator_terms = _dedupe_identical_clauses([t for t in matched if t.term_type == TermType.escalator])
    discount_terms = _dedupe_identical_clauses([t for t in matched if t.term_type == TermType.discount])

    if not price_terms:
        return line_item.get("amount", 0.0), []

    escalator_terms = [t for t in escalator_terms if not _is_superseded_by_later_price(t, price_terms)]
    discount_terms = [t for t in discount_terms if not _is_superseded_by_later_price(t, price_terms)]

    best_price = _latest_price_term(price_terms)

    # If the applied price is a later entry in an explicit price schedule, its
    # amount already includes escalation up to that period — don't let a
    # standalone escalator term stack on top and double-count it.
    if _price_is_scheduled_successor(best_price, price_terms):
        escalator_terms = []
    quantity = float(line_item.get("quantity", 1.0))
    base = float(best_price.value) * quantity
    breakdown = [
        {
            "term_id": str(best_price.id),
            "label": best_price.source_clause_text,
            "term_type": "price",
            "amount": round(base, 2),
            "running_total": round(base, 2),
        }
    ]

    for esc in escalator_terms:
        base *= 1 + (float(esc.value) / 100.0)
        breakdown.append(
            {
                "term_id": str(esc.id),
                "label": esc.source_clause_text,
                "term_type": "escalator",
                "amount": f"+{float(esc.value):g}%",
                "running_total": round(base, 2),
            }
        )
    for disc in discount_terms:
        # A discount is extracted either as a percent (e.g. 20 for "20%") or
        # a flat currency amount (e.g. 3600 for "-$3,600.00") — both are
        # valid per extraction.py's schema, and tabular contracts commonly
        # state the dollar figure directly rather than the percentage.
        # Found live: a term with unit="usd", value=3600 on an $18,000 base
        # was being treated as a *3600%* discount (base *= 1 - 36),
        # producing a nonsensical large negative expected amount instead of
        # the correct $18,000 - $3,600 = $14,400.
        if disc.unit.lower() in ("percent", "%"):
            base *= 1 - (float(disc.value) / 100.0)
            amount_label = f"-{float(disc.value):g}%"
        else:
            base -= float(disc.value)
            amount_label = f"-{float(disc.value):g} {disc.unit}"
        breakdown.append(
            {
                "term_id": str(disc.id),
                "label": disc.source_clause_text,
                "term_type": "discount",
                "amount": amount_label,
                "running_total": round(base, 2),
            }
        )

    return round(base, 2), breakdown


def line_matches_any_term(line_item: dict, eligible_terms: list[ContractTerm], invoice_date: str) -> bool:
    return any(
        _matches(t, line_item) and _effective_on_or_before(t.effective_date, invoice_date)
        for t in eligible_terms
    )


def find_unmatched_line_items(
    invoices: list[Invoice],
    eligible_terms: list[ContractTerm],
    already_linked: set[tuple[str, int]] | None = None,
) -> list[dict]:
    """Every invoice line item that the automatic matcher links to zero
    eligible contract terms — the matcher's silent false negatives, computed
    on the fly against the current entitlement graph rather than persisted
    per run (so the list always reflects terms approved since the last run,
    not a stale snapshot).

    already_linked is a set of (invoice_id_str, line_index) pairs that a
    human has already manually linked to a term — those are handled, not
    unmatched, and would otherwise sit in this view forever (a manual link
    doesn't change what the automatic matcher can see)."""
    already_linked = already_linked or set()
    unmatched = []
    for invoice in invoices:
        for line_index, line_item in enumerate(invoice.line_items):
            if (str(invoice.id), line_index) in already_linked:
                continue
            if line_matches_any_term(line_item, eligible_terms, invoice.invoice_date):
                continue
            unmatched.append(
                {
                    "invoice_id": str(invoice.id),
                    "invoice_date": invoice.invoice_date,
                    "source_system": invoice.source_system.value,
                    "line_index": line_index,
                    "description": line_item.get("description", ""),
                    "quantity": float(line_item.get("quantity", 1.0)),
                    "unit_price": float(line_item.get("unit_price", 0.0)),
                    "amount": float(line_item.get("amount", 0.0)),
                }
            )
    return unmatched


def _term_currency(term: ContractTerm) -> str | None:
    """The ISO currency a term's unit denominates it in, or None for
    non-monetary units (percent, seat, ...) which have no currency to
    mismatch."""
    unit = term.unit.lower()
    if unit.endswith("_per_unit"):
        unit = unit[: -len("_per_unit")]
    return unit if unit in COMMON_CURRENCY_CODES else None


def detect_currency_mismatch(invoice_currency: str | None, matched_terms: list[ContractTerm]) -> dict | None:
    """Roadmap item 4: a USD term matched against an INR invoice would
    compute a confident, wrong delta (~83x off) — the guard detects the
    mismatch and refuses, it deliberately does NOT convert (currency
    conversion is out of scope for this pass).

    Returns {"invoice_currency", "term_currencies"} when any matched
    monetary term is denominated differently than the invoice; None when
    consistent — or when the invoice's currency is unknown/unrecognized,
    since claiming a mismatch we can't actually establish would be its own
    kind of confident wrong claim."""
    if not invoice_currency:
        return None
    invoice_code = invoice_currency.lower()
    if invoice_code not in COMMON_CURRENCY_CODES:
        return None
    term_codes = sorted(
        {code for t in matched_terms if (code := _term_currency(t)) is not None and code != invoice_code}
    )
    if not term_codes:
        return None
    return {
        "invoice_currency": invoice_currency.upper(),
        "term_currencies": [c.upper() for c in term_codes],
    }


def run_reconciliation(db: Session, org_id, customer_id) -> ReconciliationRun:
    run = ReconciliationRun(org_id=org_id, customer_id=customer_id, status=RunStatus.running)
    db.add(run)
    db.flush()

    try:
        eligible_terms = (
            db.query(ContractTerm)
            .join(Contract, ContractTerm.contract_id == Contract.id)
            .filter(Contract.customer_id == customer_id)
            .all()
        )
        eligible_terms = [t for t in eligible_terms if t.is_eligible_for_reconciliation]

        # A term that is no longer eligible (e.g. rejected in the
        # Verification queue after a corrected contract replaced a mistaken
        # upload) must not leave its cases behind — they were derived
        # entirely from that term. Found live: rejecting all of a
        # superseded contract's terms left its open cases orphaned in the
        # Finance Review Queue forever, because the loop below only ever
        # touches cases keyed by a currently-eligible term. Only cases
        # without a completed human decision are removed (open, or
        # in_review — the machine-set currency-mismatch state);
        # resolved/dismissed reflect a judgment already made and stay.
        eligible_ids = {t.id for t in eligible_terms}
        orphan_query = db.query(RecoveryCase).filter(
            RecoveryCase.customer_id == customer_id,
            RecoveryCase.status.in_([CaseStatus.open, CaseStatus.in_review]),
        )
        if eligible_ids:
            orphan_query = orphan_query.filter(RecoveryCase.contract_term_id.notin_(eligible_ids))
        for orphan in orphan_query.all():
            # A manual match may point at this case; keep the link row (it's
            # training data about the line↔term pairing, still true) but
            # detach the dead case reference so the FK doesn't block the
            # delete.
            db.query(ManualMatch).filter(ManualMatch.recovery_case_id == orphan.id).update(
                {"recovery_case_id": None}, synchronize_session=False
            )
            db.delete(orphan)

        invoices = db.query(Invoice).filter(Invoice.customer_id == customer_id).all()

        cases_created = 0
        for invoice in invoices:
            for line_item in invoice.line_items:
                expected, matched_terms, calculation_breakdown = _expected_amount_for_line_item(
                    line_item, eligible_terms, invoice.invoice_date
                )
                billed = float(line_item.get("amount", 0.0))
                # Sign convention (intentional, not a bug — do not "fix" by
                # flipping this): delta = expected - billed.
                #   delta > 0  ->  billed less than contracted  -> under-billed,
                #                  recoverable revenue leakage (the common case).
                #   delta < 0  ->  billed more than contracted  -> over-billed,
                #                  the customer is owed a credit. Equally worth
                #                  surfacing to Finance — catching this before
                #                  the customer disputes it is a real win, not
                #                  a false positive.
                delta = round(expected - billed, 2)

                # Currency guard (item 4): if any matched monetary term is
                # denominated in a different currency than the invoice, the
                # computed expected/delta above is arithmetic across
                # currencies — a confident, wrong number. Refuse it: zero
                # out the amounts, flag the case, and route it to manual
                # review (in_review) so a human decides whether it's a real
                # match needing conversion or not a match at all.
                mismatch = detect_currency_mismatch(invoice.currency, matched_terms)
                if mismatch is not None:
                    expected = 0.0
                    delta = 0.0
                    calculation_breakdown = []

                if not matched_terms or (mismatch is None and abs(delta) < DELTA_THRESHOLD):
                    # The discrepancy this invoice line used to show (if any)
                    # is gone on recomputation — e.g. a term that had been
                    # wrongly applied to this invoice (see the "supersede"
                    # fix above) was corrected, and the freshly computed
                    # amount now matches what was billed. If a still-open
                    # case exists for it, delete it rather than leave a
                    # stale, no-longer-real leak sitting in the Finance
                    # Review Queue — found live: a case kept showing a
                    # $3,250 "leak" after the underlying bug that caused it
                    # was fixed, because this early-continue never touched
                    # the existing row. Only while still `open`: a
                    # resolved/dismissed case reflects a human decision
                    # already made and must never be silently removed.
                    if matched_terms:
                        stale_primary_term = max(matched_terms, key=lambda t: abs(float(t.value)))
                        stale = (
                            db.query(RecoveryCase)
                            .filter(
                                RecoveryCase.contract_term_id == stale_primary_term.id,
                                RecoveryCase.invoice_id == invoice.id,
                                RecoveryCase.status == CaseStatus.open,
                            )
                            .first()
                        )
                        if stale is not None:
                            db.delete(stale)
                    continue

                primary_term = max(matched_terms, key=lambda t: abs(float(t.value)))
                avg_confidence = sum(float(t.confidence_score) for t in matched_terms) / len(matched_terms)
                evidence = {
                    "clause_text": primary_term.source_clause_text,
                    "source_location": primary_term.source_location,
                    "invoice_line_refs": [line_item],
                    "matched_term_ids": [str(t.id) for t in matched_terms],
                    "calculation_breakdown": calculation_breakdown,
                }
                if mismatch is not None:
                    evidence["currency_mismatch"] = True
                    evidence["currency_mismatch_details"] = mismatch
                case_status = CaseStatus.in_review if mismatch is not None else CaseStatus.open

                existing = (
                    db.query(RecoveryCase)
                    .filter(
                        RecoveryCase.contract_term_id == primary_term.id,
                        RecoveryCase.invoice_id == invoice.id,
                    )
                    .first()
                )
                if existing is not None:
                    # Never duplicate a case for the same term/invoice pair —
                    # but an *open* case (no human decision made yet) should
                    # reflect the best current computation, not freeze at
                    # whatever was true the first time this pair was
                    # reconciled. Found live: a case was created before its
                    # matching discount term had been approved (so the
                    # discount wasn't yet eligible and wasn't applied),
                    # and approving the discount afterward never corrected
                    # the case — it silently kept showing the stale,
                    # discount-less amount. Resolved/dismissed cases are
                    # deliberately left untouched: a human already made a
                    # business call on those, and silently rewriting the
                    # numbers under a decision that's already been made
                    # would undermine trust more than a stale figure would.
                    if existing.status == CaseStatus.open:
                        existing.expected_amount = expected
                        existing.billed_amount = billed
                        existing.delta_amount = delta
                        existing.confidence_score = avg_confidence
                        existing.evidence = evidence
                        # A newly detected mismatch moves an open case to
                        # manual review; once in_review it stays a human's
                        # call (this branch only touches open cases).
                        existing.status = case_status
                        db.add(existing)
                    continue

                case = RecoveryCase(
                    org_id=org_id,
                    customer_id=customer_id,
                    contract_term_id=primary_term.id,
                    invoice_id=invoice.id,
                    expected_amount=expected,
                    billed_amount=billed,
                    delta_amount=delta,
                    confidence_score=avg_confidence,
                    status=case_status,
                    evidence=evidence,
                )
                db.add(case)
                cases_created += 1

        run.status = RunStatus.completed
        run.cases_created = cases_created
        db.commit()
    except Exception as exc:  # noqa: BLE001 -- surfaced on the run record for the UI
        db.rollback()
        run.status = RunStatus.failed
        run.error = str(exc)
        db.add(run)
        db.commit()
        raise

    db.refresh(run)
    return run
