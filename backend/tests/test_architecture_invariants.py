"""Guards the two-track architecture (Improved_Version.md Section 1.1):
structured invoice/CRM data is normalized in plain Python and must never be
routed through the LLM extraction path — that path exists solely for
unstructured contract text, which is the only place this system risks
hallucination. This is a static import check, not a behavioral test: it
fails fast if someone wires an invoice connector into extraction.py instead
of catching it only via a slow, expensive live-LLM code review.
"""
import ast
from pathlib import Path

STRUCTURED_DATA_MODULES = [
    "app/services/connectors/base.py",
    "app/services/connectors/csv_connector.py",
    "app/services/connectors/hubspot_connector.py",
    "app/services/connectors/xero_connector.py",
    "app/services/xero_auth.py",
    "app/services/reconciliation.py",
    "app/api/routes/invoices.py",
]

FORBIDDEN_IMPORT_SUBSTRINGS = ["extraction", "anthropic", "openai"]


def _imported_module_names(source_path: Path) -> list[str]:
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_structured_data_track_never_imports_llm_extraction():
    repo_backend_root = Path(__file__).resolve().parent.parent

    for relative_path in STRUCTURED_DATA_MODULES:
        source_path = repo_backend_root / relative_path
        assert source_path.exists(), f"expected file not found: {relative_path}"

        imports = _imported_module_names(source_path)
        offending = [
            imp
            for imp in imports
            if any(forbidden in imp for forbidden in FORBIDDEN_IMPORT_SUBSTRINGS)
        ]
        assert not offending, (
            f"{relative_path} imports {offending} — structured invoice/CRM data "
            "must never be routed through the LLM extraction path"
        )
