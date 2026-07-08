"""CSV connector — the Phase 1 ingestion path. Expected columns:

invoice_date, description, quantity, unit_price, amount

All rows sharing the same invoice_date are grouped into one invoice.
"""
import csv
import io
from collections import defaultdict

from app.services.connectors.base import InvoiceConnector


class CSVConnector(InvoiceConnector):
    source_system = "csv"

    def fetch_invoices(self, csv_bytes: bytes) -> list[dict]:
        text = csv_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))

        grouped: dict[str, list[dict]] = defaultdict(list)
        for row in reader:
            invoice_date = row["invoice_date"].strip()
            quantity = float(row.get("quantity") or 1.0)
            unit_price = float(row["unit_price"])
            amount = float(row.get("amount") or (quantity * unit_price))
            grouped[invoice_date].append(
                {
                    "description": row["description"].strip(),
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "amount": amount,
                }
            )

        return [
            {
                "invoice_date": invoice_date,
                "line_items": line_items,
                "raw_payload": {"source": "csv_upload"},
            }
            for invoice_date, line_items in grouped.items()
        ]
