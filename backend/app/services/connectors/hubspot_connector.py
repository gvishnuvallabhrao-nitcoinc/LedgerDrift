"""HubSpot connector (Phase 5 first live connector).

Pulls closed-won deals and their line items via the HubSpot CRM API and
normalizes them into the same invoice shape the CSV connector produces.
Picked over Salesforce/NetSuite/SAP per Section 7 guidance: pick one real
connector for MVP, not all of them. Swap for whichever system the first
design partner actually uses.
"""
import httpx

from app.core.config import get_settings
from app.services.connectors.base import InvoiceConnector

HUBSPOT_API_BASE = "https://api.hubapi.com"


class HubSpotConnector(InvoiceConnector):
    source_system = "hubspot"

    def __init__(self, api_key: str | None = None):
        settings = get_settings()
        self.api_key = api_key or settings.hubspot_api_key
        if not self.api_key:
            raise RuntimeError("HUBSPOT_API_KEY is not configured")

    def fetch_invoices(self, hubspot_company_id: str) -> list[dict]:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        with httpx.Client(base_url=HUBSPOT_API_BASE, headers=headers, timeout=30.0) as client:
            deals_resp = client.get(
                "/crm/v3/objects/deals",
                params={
                    "associations": "line_items",
                    "properties": "closedate,dealstage",
                    "limit": 100,
                },
            )
            deals_resp.raise_for_status()
            deals = deals_resp.json().get("results", [])

            invoices: list[dict] = []
            for deal in deals:
                if deal.get("properties", {}).get("dealstage") != "closedwon":
                    continue

                line_item_ids = [
                    assoc["id"]
                    for assoc in deal.get("associations", {}).get("line items", {}).get("results", [])
                ]
                line_items = []
                for line_item_id in line_item_ids:
                    li_resp = client.get(
                        f"/crm/v3/objects/line_items/{line_item_id}",
                        params={"properties": "name,quantity,price,amount"},
                    )
                    li_resp.raise_for_status()
                    props = li_resp.json().get("properties", {})
                    quantity = float(props.get("quantity") or 1)
                    unit_price = float(props.get("price") or 0)
                    line_items.append(
                        {
                            "description": props.get("name", ""),
                            "quantity": quantity,
                            "unit_price": unit_price,
                            "amount": float(props.get("amount") or quantity * unit_price),
                        }
                    )

                invoices.append(
                    {
                        "invoice_date": deal.get("properties", {}).get("closedate", "")[:10],
                        "line_items": line_items,
                        "raw_payload": deal,
                    }
                )

            return invoices
