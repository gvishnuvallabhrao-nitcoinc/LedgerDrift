"""XeroConnector tests use httpx.MockTransport so they run without a live
Xero account/token — same hermetic-by-design approach as the mock LLM
extractor and the routing tests.

The two-request-per-invoice shape (list, then fetch-by-ID) here isn't
speculative: it's a regression test for a real bug found via live testing —
Xero's GET /Invoices list endpoint always returns LineItems: [], even for
an invoice with a real, non-zero Total. Full line item detail only comes
back from GET /Invoices/{InvoiceID}.
"""
import httpx
import pytest

from app.services.connectors.xero_connector import XeroConnector


def test_raises_when_not_configured(monkeypatch):
    monkeypatch.setattr("app.services.connectors.xero_connector.get_settings", lambda: _EmptySettings())
    with pytest.raises(RuntimeError):
        XeroConnector()


class _EmptySettings:
    xero_access_token = ""
    xero_tenant_id = ""


def _mock_transport(captured_requests: list) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)

        if request.url.path == "/api.xro/2.0/Invoices":
            # List endpoint: summary only, LineItems always empty — this is
            # the real behavior that caused the bug.
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {"InvoiceID": "inv-1", "Type": "ACCREC", "Total": 200.0, "LineItems": []}
                    ]
                },
            )

        if request.url.path == "/api.xro/2.0/Invoices/inv-1":
            # Detail endpoint: full LineItems.
            return httpx.Response(
                200,
                json={
                    "Invoices": [
                        {
                            "InvoiceID": "inv-1",
                            "Type": "ACCREC",
                            "DateString": "2026-06-01T00:00:00",
                            "LineItems": [
                                {
                                    "Description": "Seat fee",
                                    "Quantity": 2,
                                    "UnitAmount": 100.0,
                                    "LineAmount": 200.0,
                                }
                            ],
                        }
                    ]
                },
            )

        return httpx.Response(404, json={"error": f"unexpected path {request.url.path}"})

    return httpx.MockTransport(handler)


def test_fetch_invoices_normalizes_line_items_from_detail_fetch():
    captured: list[httpx.Request] = []
    connector = XeroConnector(
        access_token="test-token", tenant_id="tenant-123", transport=_mock_transport(captured)
    )

    invoices = connector.fetch_invoices()

    assert len(invoices) == 1
    assert invoices[0]["invoice_date"] == "2026-06-01"
    assert invoices[0]["line_items"] == [
        {"description": "Seat fee", "quantity": 2.0, "unit_price": 100.0, "amount": 200.0}
    ]


def test_fetch_invoices_makes_a_detail_request_per_invoice():
    captured: list[httpx.Request] = []
    connector = XeroConnector(
        access_token="test-token", tenant_id="tenant-123", transport=_mock_transport(captured)
    )

    connector.fetch_invoices()

    # One list request + one detail request for the single invoice returned.
    assert len(captured) == 2
    assert captured[0].url.path == "/api.xro/2.0/Invoices"
    assert captured[1].url.path == "/api.xro/2.0/Invoices/inv-1"


def test_fetch_invoices_sends_tenant_header_and_auth():
    captured: list[httpx.Request] = []
    connector = XeroConnector(
        access_token="test-token", tenant_id="tenant-123", transport=_mock_transport(captured)
    )

    connector.fetch_invoices()

    assert captured[0].headers["authorization"] == "Bearer test-token"
    assert captured[0].headers["xero-tenant-id"] == "tenant-123"


def test_fetch_invoices_filters_by_contact_name():
    """Regression test: without a Contact.Name filter in the `where` clause,
    every ACCREC invoice in the Xero org comes back regardless of which
    customer the sync was triggered for — found live, an invoice actually
    billed to "Google" got imported under a LedgerDrift customer named
    "Acme Technologies"."""
    captured: list[httpx.Request] = []
    connector = XeroConnector(
        access_token="test-token", tenant_id="tenant-123", transport=_mock_transport(captured)
    )

    connector.fetch_invoices(contact_name="Acme Technologies")

    assert captured[0].url.path == "/api.xro/2.0/Invoices"
    where = captured[0].url.params["where"]
    assert 'Type=="ACCREC"' in where
    assert 'Contact.Name=="Acme Technologies"' in where


def test_fetch_invoices_escapes_quotes_in_contact_name():
    captured: list[httpx.Request] = []
    connector = XeroConnector(
        access_token="test-token", tenant_id="tenant-123", transport=_mock_transport(captured)
    )

    connector.fetch_invoices(contact_name='Bob "The Builder" Inc')

    where = captured[0].url.params["where"]
    assert 'Contact.Name=="Bob \\"The Builder\\" Inc"' in where


def _multi_contact_list_transport(captured_requests: list) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        assert request.url.path == "/api.xro/2.0/Invoices"
        return httpx.Response(
            200,
            json={
                "Invoices": [
                    {
                        "InvoiceID": "inv-1",
                        "Type": "ACCREC",
                        "Total": 8000.0,
                        "CurrencyCode": "INR",
                        "Contact": {"ContactID": "contact-google", "Name": "Google"},
                        "LineItems": [],
                    },
                    {
                        "InvoiceID": "inv-2",
                        "Type": "ACCREC",
                        "Total": 600.0,
                        "CurrencyCode": "USD",
                        "Contact": {"ContactID": "contact-acme", "Name": "Acme Technologies"},
                        "LineItems": [],
                    },
                    {
                        "InvoiceID": "inv-3",
                        "Type": "ACCREC",
                        "Total": 400.0,
                        "CurrencyCode": "USD",
                        "Contact": {"ContactID": "contact-acme", "Name": "Acme Technologies"},
                        "LineItems": [],
                    },
                ]
            },
        )

    return httpx.MockTransport(handler)


def test_list_invoiced_contacts_groups_by_contact_without_detail_fetch():
    """Regression guard: this must stay a single list-endpoint call, no
    per-invoice detail fetch — it's a discovery view over many invoices at
    once and doesn't need line items, just contact identity and totals."""
    captured: list[httpx.Request] = []
    connector = XeroConnector(
        access_token="test-token", tenant_id="tenant-123", transport=_multi_contact_list_transport(captured)
    )

    contacts = connector.list_invoiced_contacts()

    assert len(captured) == 1
    by_name = {c["name"]: c for c in contacts}
    assert by_name["Google"]["invoice_count"] == 1
    assert by_name["Google"]["total_amount"] == 8000.0
    assert by_name["Google"]["contact_id"] == "contact-google"
    assert by_name["Acme Technologies"]["invoice_count"] == 2
    assert by_name["Acme Technologies"]["total_amount"] == 1000.0
