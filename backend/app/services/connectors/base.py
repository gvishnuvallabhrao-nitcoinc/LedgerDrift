"""Pluggable ERP/CRM invoice connector interface (Phase 5).

Every connector, regardless of source system, normalizes into the same
`invoices` shape from Section 6 so the reconciliation engine never has to
know where an invoice came from. Add a new connector by implementing
`InvoiceConnector`.

This is the *structured* data track (Improved_Version.md Section 1.1):
plain-Python normalization only. Invoice/CRM data must never be routed
through app/services/extraction.py's LLM path — that path is reserved for
unstructured contract text, which is the only place hallucination risk
exists in this system.
"""
from abc import ABC, abstractmethod


class InvoiceConnector(ABC):
    source_system: str

    @abstractmethod
    def fetch_invoices(self, **kwargs) -> list[dict]:
        """Returns a list of normalized invoice dicts:
        {"invoice_date": str, "line_items": [{"description", "quantity", "unit_price", "amount"}], "raw_payload": dict}
        """
        raise NotImplementedError
