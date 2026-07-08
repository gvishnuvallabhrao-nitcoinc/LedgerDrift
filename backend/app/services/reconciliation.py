"""Reconciliation diff engine (Phase 3): matches entitlements to invoice line
items per customer and generates evidence-backed recovery cases for every
discrepancy found. Only contract terms that cleared the Section 5
verification checkpoint (auto_approved or human-approved) are eligible.
"""
from dateutil import parser as date_parser
from sqlalchemy.orm import Session

from app.models.contract import Contract
from app.models.contract_term import ContractTerm, TermType
from app.models.invoice import Invoice
from app.models.reconciliation_run import ReconciliationRun, RunStatus
from app.models.recovery_case import CaseStatus, RecoveryCase

DELTA_THRESHOLD = 0.01  # ignore rounding noise below one cent


def _matches(term: ContractTerm, line_item: dict) -> bool:
    """Heuristic keyword match between a line item description and a term.

    MVP-level matcher: looks for the term's own unit/type vocabulary in the
    invoice line description. Good enough once a customer's invoice line
    naming is reasonably consistent; a dedicated SKU/product mapping is a
    natural post-MVP upgrade, not required to demo real leakage.
    """
    description = line_item.get("description", "").lower()
    return term.term_type.value in description or term.unit.lower().replace("_", " ") in description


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


def _expected_amount_for_line_item(line_item: dict, eligible_terms: list[ContractTerm], invoice_date: str) -> tuple[float, list[ContractTerm]]:
    matched = [
        t
        for t in eligible_terms
        if _matches(t, line_item) and _effective_on_or_before(t.effective_date, invoice_date)
    ]
    price_terms = [t for t in matched if t.term_type == TermType.price or t.term_type == TermType.entitlement]
    escalator_terms = [t for t in matched if t.term_type == TermType.escalator]
    discount_terms = [t for t in matched if t.term_type == TermType.discount]

    if not price_terms:
        return line_item.get("amount", 0.0), matched

    base = float(price_terms[0].value) * float(line_item.get("quantity", 1.0))
    for esc in escalator_terms:
        base *= 1 + (float(esc.value) / 100.0)
    for disc in discount_terms:
        base *= 1 - (float(disc.value) / 100.0)

    return round(base, 2), matched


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

        invoices = db.query(Invoice).filter(Invoice.customer_id == customer_id).all()

        cases_created = 0
        for invoice in invoices:
            for line_item in invoice.line_items:
                expected, matched_terms = _expected_amount_for_line_item(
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

                if abs(delta) < DELTA_THRESHOLD or not matched_terms:
                    continue

                primary_term = max(matched_terms, key=lambda t: abs(float(t.value)))

                existing = (
                    db.query(RecoveryCase)
                    .filter(
                        RecoveryCase.contract_term_id == primary_term.id,
                        RecoveryCase.invoice_id == invoice.id,
                    )
                    .first()
                )
                if existing is not None:
                    continue  # idempotent: never duplicate a case for the same term/invoice pair

                avg_confidence = sum(float(t.confidence_score) for t in matched_terms) / len(matched_terms)

                case = RecoveryCase(
                    org_id=org_id,
                    customer_id=customer_id,
                    contract_term_id=primary_term.id,
                    invoice_id=invoice.id,
                    expected_amount=expected,
                    billed_amount=billed,
                    delta_amount=delta,
                    confidence_score=avg_confidence,
                    status=CaseStatus.open,
                    evidence={
                        "clause_text": primary_term.source_clause_text,
                        "source_location": primary_term.source_location,
                        "invoice_line_refs": [line_item],
                        "matched_term_ids": [str(t.id) for t in matched_terms],
                    },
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
