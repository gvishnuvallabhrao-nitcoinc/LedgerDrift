"""Provider-routing tests. These monkeypatch the provider functions
themselves so no real network/API call is made."""
from app.services import extraction


def test_routes_to_cohere_when_configured(monkeypatch):
    monkeypatch.setattr(extraction.settings, "llm_provider", "cohere")
    monkeypatch.setattr(extraction.settings, "cohere_api_key", "test-key")

    def fake_cohere(contract_text: str):
        return [
            extraction.ExtractedTerm(
                term_type="price",
                value=100.0,
                unit="usd",
                effective_date="2026-01-01",
                source_clause_text="clause",
                source_location="p1",
                confidence=0.9,
            )
        ]

    monkeypatch.setattr(extraction, "_extract_with_cohere", fake_cohere)

    result = extraction.extract_contract_terms("some contract text")

    assert result.provider == "cohere"
    assert len(result.terms) == 1
    assert result.terms[0].value == 100.0


def test_falls_back_to_mock_when_cohere_selected_without_key(monkeypatch):
    monkeypatch.setattr(extraction.settings, "llm_provider", "cohere")
    monkeypatch.setattr(extraction.settings, "cohere_api_key", "")

    result = extraction.extract_contract_terms("5% annual escalator")

    assert result.provider == "mock"
