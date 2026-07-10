"""Extraction + verification pipeline (Section 5) — the one non-negotiable
path an LLM extraction must go through before it can ever become a
customer-facing dollar claim:

    LLM extract -> rules-based sanity check -> combined confidence -> routing

High confidence terms are auto-approved and become eligible for
reconciliation. Everything else is parked in the Verification Queue (the
*first* of two separate review gates — see app/api/routes/cases.py for the
second, Finance-owned gate).

This is the unstructured-contract track only (Improved_Version.md Section
1.1's two-track architecture). Structured invoice/CRM data never runs
through this pipeline — see app/services/connectors/ for that track, which
is plain-Python normalization with no LLM call.
"""
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.contract import Contract, ContractStatus
from app.models.contract_term import ContractTerm, ReviewStatus, TermType
from app.models.customer import Customer
from app.services import cache
from app.services.confidence import combine_confidence, run_sanity_checks
from app.services.extraction import extract_contract_terms

settings = get_settings()


def run_extraction_pipeline(db: Session, contract: Contract, contract_text: str) -> list[ContractTerm]:
    contract.status = ContractStatus.extracting
    db.flush()

    customer = db.get(Customer, contract.customer_id)
    contract_currency = customer.currency if customer else "USD"

    text_hash = cache.contract_text_hash(contract_text)
    cached = cache.get_cached_extraction(text_hash)
    if cached is not None:
        raw_terms = cached
    else:
        result = extract_contract_terms(contract_text)
        raw_terms = [t.model_dump() for t in result.terms]
        cache.set_cached_extraction(text_hash, raw_terms)

    persisted: list[ContractTerm] = []
    for raw in raw_terms:
        sanity = run_sanity_checks(
            term_type=raw["term_type"],
            value=raw["value"],
            unit=raw["unit"],
            effective_date=raw.get("effective_date"),
            contract_currency=contract_currency,
            no_expiration=raw.get("no_expiration", False),
        )
        combined = combine_confidence(raw["confidence"], sanity)
        review_status = (
            ReviewStatus.auto_approved
            if combined >= settings.extraction_confidence_threshold
            else ReviewStatus.pending_review
        )

        term = ContractTerm(
            contract_id=contract.id,
            term_type=TermType(raw["term_type"]),
            value=raw["value"],
            unit=raw["unit"],
            effective_date=raw.get("effective_date"),
            no_expiration=raw.get("no_expiration", False),
            confidence_score=combined,
            source_clause_text=raw["source_clause_text"],
            product_name=raw.get("product_name"),
            source_location=raw["source_location"],
            review_status=review_status,
            sanity_checks=sanity.checks,
        )
        db.add(term)
        persisted.append(term)

    contract.status = ContractStatus.extracted
    db.commit()
    for term in persisted:
        db.refresh(term)
    return persisted
