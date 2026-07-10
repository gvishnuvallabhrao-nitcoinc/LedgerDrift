"""Tests for the deterministic mock extractor (see app/services/extraction.py).
Provider keys are explicitly blanked here so these tests are hermetic
regardless of what's configured in the ambient environment/.env."""
from app.services import extraction
from app.services.extraction import ExtractedTerm, extract_contract_terms


def _force_mock_provider(monkeypatch):
    monkeypatch.setattr(extraction.settings, "anthropic_api_key", "")
    monkeypatch.setattr(extraction.settings, "openai_api_key", "")
    monkeypatch.setattr(extraction.settings, "cohere_api_key", "")


def test_mock_extractor_finds_escalator_clause(monkeypatch):
    _force_mock_provider(monkeypatch)
    text = "Pricing shall increase by 5% annual escalator each renewal term."
    result = extract_contract_terms(text)

    assert result.provider == "mock"
    escalators = [t for t in result.terms if t.term_type == "escalator"]
    assert len(escalators) == 1
    assert escalators[0].value == 5.0


def test_mock_extractor_finds_price_clause(monkeypatch):
    _force_mock_provider(monkeypatch)
    text = "Customer shall be billed $250 per seat, monthly."
    result = extract_contract_terms(text)

    prices = [t for t in result.terms if t.term_type == "price"]
    assert len(prices) == 1
    assert prices[0].value == 250.0


def test_mock_extractor_leaves_price_date_unset_when_none_in_source(monkeypatch):
    """Exact reported bug scenario: 'Section 1 - Pricing. $100 per seat' has
    no date anywhere. The extractor must not invent one."""
    _force_mock_provider(monkeypatch)
    text = "Section 1 - Pricing. $100 per seat"
    result = extract_contract_terms(text)

    prices = [t for t in result.terms if t.term_type == "price"]
    assert len(prices) == 1
    assert prices[0].value == 100.0
    assert prices[0].effective_date is None


def test_extracted_term_defaults_product_name_to_none():
    term = ExtractedTerm(
        term_type="price", value=100.0, unit="usd", source_clause_text="x", source_location="y", confidence=0.9
    )
    assert term.product_name is None


def test_extracted_term_normalizes_blank_product_name_to_none():
    """Some providers return '' instead of omitting an optional field —
    same normalization already applied to effective_date."""
    term = ExtractedTerm(
        term_type="price",
        value=100.0,
        unit="usd",
        source_clause_text="x",
        product_name="",
        source_location="y",
        confidence=0.9,
    )
    assert term.product_name is None
