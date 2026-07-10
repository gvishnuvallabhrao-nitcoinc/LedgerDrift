"""Item 4 (currency-mismatch guard): a USD term matched against an INR
invoice must never compute a confident, wrong delta — detection and refusal
only, no conversion. The guard must also never CLAIM a mismatch it can't
establish (unknown invoice currency), which would be its own kind of
confident wrong claim.
"""
import uuid

import httpx

from app.models.contract_term import ContractTerm, ReviewStatus, TermType
from app.services.connectors.xero_connector import XeroConnector
from app.services.reconciliation import detect_currency_mismatch


def make_term(unit: str, term_type: TermType = TermType.price) -> ContractTerm:
    return ContractTerm(
        id=uuid.uuid4(),
        contract_id=uuid.uuid4(),
        term_type=term_type,
        value=100.0,
        unit=unit,
        effective_date="2026-01-01",
        confidence_score=0.9,
        source_clause_text="clause",
        source_location="p1",
        review_status=ReviewStatus.auto_approved,
        sanity_checks={},
    )


def test_detects_mismatch_between_usd_term_and_inr_invoice():
    mismatch = detect_currency_mismatch("INR", [make_term("usd")])
    assert mismatch == {"invoice_currency": "INR", "term_currencies": ["USD"]}


def test_matching_currencies_are_not_flagged():
    assert detect_currency_mismatch("USD", [make_term("usd")]) is None
    assert detect_currency_mismatch("usd", [make_term("USD")]) is None  # case-insensitive


def test_non_monetary_units_have_no_currency_to_mismatch():
    """A percent escalator has no denomination — an INR invoice with only a
    percent term matched must not be flagged."""
    assert detect_currency_mismatch("INR", [make_term("percent", TermType.escalator)]) is None
    assert detect_currency_mismatch("INR", [make_term("seat")]) is None


def test_per_unit_suffixed_units_are_recognized():
    mismatch = detect_currency_mismatch("INR", [make_term("usd_per_unit")])
    assert mismatch is not None
    assert mismatch["term_currencies"] == ["USD"]
    assert detect_currency_mismatch("USD", [make_term("usd_per_unit")]) is None


def test_unknown_invoice_currency_never_claims_a_mismatch():
    """None (source didn't say) or an unrecognized code -> the guard cannot
    establish anything, so it must stay silent rather than guess."""
    assert detect_currency_mismatch(None, [make_term("usd")]) is None
    assert detect_currency_mismatch("", [make_term("usd")]) is None
    assert detect_currency_mismatch("BTC", [make_term("usd")]) is None


def test_one_mismatched_term_among_matching_ones_still_flags():
    terms = [make_term("inr"), make_term("usd", TermType.discount)]
    mismatch = detect_currency_mismatch("INR", terms)
    assert mismatch is not None
    assert mismatch["term_currencies"] == ["USD"]


def _mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api.xro/2.0/Invoices":
            return httpx.Response(
                200,
                json={"Invoices": [{"InvoiceID": "inv-1", "Type": "ACCREC", "Total": 200.0, "LineItems": []}]},
            )
        if request.url.path == "/api.xro/2.0/Invoices/inv-1":
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {
                            "InvoiceID": "inv-1",
                            "Type": "ACCREC",
                            "DateString": "2026-06-01T00:00:00",
                            "CurrencyCode": "INR",
                            "LineItems": [
                                {"Description": "Seat fee", "Quantity": 1, "UnitAmount": 200.0, "LineAmount": 200.0}
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


def test_xero_normalization_carries_the_invoices_real_currency():
    """The guard compares against what Xero says the invoice is denominated
    in — not what the LedgerDrift customer record assumes."""
    connector = XeroConnector(access_token="t", tenant_id="tid", transport=_mock_transport())
    [invoice] = connector.fetch_invoices()
    assert invoice["currency"] == "INR"
