"""Xero connector (Phase 5 alternate live connector).

Chosen over QuickBooks because Xero's developer program (developer.xero.com)
gives a free demo/sandbox company with no regional restrictions — QuickBooks
is being discontinued in India, which rules it out as a build-and-test
target here.

Scope note: Xero's Accounting API is OAuth2, not a static bearer token like
HubSpot's private-app key. Building the full authorization-code flow (a
callback route, per-customer token storage, refresh-token rotation) is a
separate, larger piece of work than a single connector — and isn't worth
building until there's an actual customer live on Xero (same "don't build
infrastructure you don't have a customer for" reasoning the rest of this
project follows). This connector takes an already-obtained access_token +
tenant_id and does the data pull + normalization; see README for how to get
a token by hand against the free sandbox for now.
"""
import httpx

from app.core.config import get_settings
from app.services.connectors.base import InvoiceConnector

XERO_API_BASE = "https://api.xero.com/api.xro/2.0"


class XeroConnector(InvoiceConnector):
    source_system = "xero"

    def __init__(
        self,
        access_token: str | None = None,
        tenant_id: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        settings = get_settings()
        self.access_token = access_token or settings.xero_access_token
        self.tenant_id = tenant_id or settings.xero_tenant_id
        self._transport = transport  # injectable for tests; None = real network
        if not self.access_token or not self.tenant_id:
            raise RuntimeError("XERO_ACCESS_TOKEN and XERO_TENANT_ID are not configured")

    def list_invoiced_contacts(self) -> list[dict]:
        """Discovery helper: which Xero contacts actually have ACCREC
        invoices, without pulling full line-item detail for any of them.

        Built because the connector's sync is a manual, name-matching
        integration (see class docstring) — a customer must already exist
        in LedgerDrift with a name matching the Xero contact exactly before
        anything from Xero is visible at all. There was previously no way to
        see, e.g., "Google" has invoices in Xero unless you already knew to
        go create a customer named that. Only hits the summary /Invoices
        list (Contact.Name/ContactID/Total/CurrencyCode are already present
        there — confirmed live), not the per-invoice detail endpoint that
        fetch_invoices() needs for line items."""
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Xero-tenant-id": self.tenant_id,
            "Accept": "application/json",
        }
        with httpx.Client(
            base_url=XERO_API_BASE, headers=headers, timeout=30.0, transport=self._transport
        ) as client:
            list_response = client.get("/Invoices", params={"where": 'Type=="ACCREC"'})
            list_response.raise_for_status()
            summaries = list_response.json().get("Invoices", [])

        by_contact: dict[str, dict] = {}
        for summary in summaries:
            contact = summary.get("Contact") or {}
            name = contact.get("Name")
            if not name:
                continue
            entry = by_contact.setdefault(
                name,
                {
                    "contact_id": contact.get("ContactID"),
                    "name": name,
                    "invoice_count": 0,
                    # A contact could technically have invoices in more than
                    # one currency; this sums raw Total regardless and
                    # reports whichever currency was seen first — a rough
                    # discovery-view total, not a reconciliation figure.
                    "total_amount": 0.0,
                    "currency_code": summary.get("CurrencyCode"),
                },
            )
            entry["invoice_count"] += 1
            entry["total_amount"] += float(summary.get("Total") or 0)

        return list(by_contact.values())

    def fetch_invoices(self, contact_name: str | None = None, **kwargs) -> list[dict]:
        """contact_name, when given, restricts the pull to invoices billed to
        that exact Xero Contact — without it, every ACCREC invoice in the
        whole Xero org comes back. Found live: syncing "for Acme" with no
        filter also imported an invoice actually billed to a different
        contact ("Google") under Acme's customer_id in LedgerDrift, and a
        second sync under a different LedgerDrift customer duplicated both
        again. The caller (sync_xero_invoices route) always passes the
        selected customer's name."""
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Xero-tenant-id": self.tenant_id,
            "Accept": "application/json",
        }
        with httpx.Client(
            base_url=XERO_API_BASE, headers=headers, timeout=30.0, transport=self._transport
        ) as client:
            # ACCREC = accounts receivable — invoices the vendor issued to
            # this customer, as opposed to ACCPAY (bills the vendor owes).
            where = 'Type=="ACCREC"'
            if contact_name:
                escaped_name = contact_name.replace('"', '\\"')
                where += f' AND Contact.Name=="{escaped_name}"'
            list_response = client.get("/Invoices", params={"where": where})
            list_response.raise_for_status()
            summaries = list_response.json().get("Invoices", [])

            # Xero's list endpoint always returns LineItems as [] — confirmed
            # live against a real invoice with Total > 0 and LineItems: [].
            # Full line item detail requires fetching each invoice by ID
            # individually, the same "list is a summary, detail needs a
            # second call" shape HubSpotConnector already handles for deals.
            full_invoices = []
            for summary in summaries:
                invoice_id = summary.get("InvoiceID")
                if not invoice_id:
                    continue
                detail_response = client.get(f"/Invoices/{invoice_id}")
                detail_response.raise_for_status()
                detail_invoices = detail_response.json().get("Invoices", [])
                if detail_invoices:
                    full_invoices.append(detail_invoices[0])

        normalized: list[dict] = []
        for inv in full_invoices:
            line_items = []
            for li in inv.get("LineItems", []):
                quantity = float(li.get("Quantity") or 1)
                unit_price = float(li.get("UnitAmount") or 0)
                line_items.append(
                    {
                        "description": li.get("Description", ""),
                        "quantity": quantity,
                        "unit_price": unit_price,
                        "amount": float(li.get("LineAmount") or quantity * unit_price),
                    }
                )

            # Xero's raw `Date` field is .NET-style ("/Date(169...+0000)/");
            # `DateString` is the ISO-ish convenience field meant for exactly
            # this — prefer it and avoid parsing the former at all.
            invoice_date = (inv.get("DateString") or inv.get("Date") or "")[:10]

            normalized.append(
                {
                    "invoice_date": invoice_date,
                    "line_items": line_items,
                    # The invoice's real denomination — persisted so the
                    # reconciliation currency guard compares against what
                    # Xero says, not what the LedgerDrift customer record
                    # assumes.
                    "currency": inv.get("CurrencyCode"),
                    "raw_payload": inv,
                }
            )

        return normalized
