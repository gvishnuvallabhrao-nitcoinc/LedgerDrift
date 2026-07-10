"""Contract term extraction — Section 5, step 1.

All LLM calls use structured output (tool calling / JSON schema), never
free-text parsing (Section 9). If no LLM API key is configured, a
deterministic mock extractor is used instead so the pipeline can be
demoed/tested end-to-end without live credentials — it still flows through
the exact same confidence + routing logic as a real model call.
"""
from dataclasses import dataclass

from pydantic import BaseModel, Field, field_validator

from app.core.config import get_settings

settings = get_settings()

EXTRACTION_TOOL_SCHEMA = {
    "name": "record_contract_terms",
    "description": "Record every price, escalator, discount, and entitlement term found in the contract.",
    "input_schema": {
        "type": "object",
        "properties": {
            "terms": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "term_type": {
                            "type": "string",
                            "enum": ["price", "escalator", "discount", "entitlement"],
                        },
                        "value": {
                            "type": "number",
                            "description": (
                                "The numeric magnitude. For unit='percent', always express as a "
                                "whole-number percentage — e.g. 6 for '6%', never 0.06."
                            ),
                        },
                        "unit": {
                            "type": "string",
                            "description": "e.g. usd, percent, usd_per_unit",
                        },
                        "effective_date": {
                            "type": "string",
                            "description": (
                                "ISO 8601 date, only if the clause (or the contract's own preamble) "
                                "actually states or implies one. Omit entirely for a flat price with "
                                "no date context anywhere in the contract — do not invent one."
                            ),
                        },
                        "no_expiration": {
                            "type": "boolean",
                            "description": (
                                "For discount terms only: true if the clause states the discount does "
                                "not expire / has no end date, as an alternative to giving a date."
                            ),
                        },
                        "source_clause_text": {
                            "type": "string",
                            "description": (
                                "The exact clause text this term was extracted from — keep this to the "
                                "specific pricing/discount/escalator clause itself, not the whole "
                                "surrounding context (use product_name below for that)."
                            ),
                        },
                        "product_name": {
                            "type": "string",
                            "description": (
                                "The product/service/entitlement name this term applies to, if the "
                                "contract identifies one — e.g. a 'Product Name', 'License Type', or "
                                "'Service' field/label anywhere in the document, even if it's in a "
                                "different row/section than the price itself (common in structured "
                                "table-style contracts). Omit if no such name is identifiable."
                            ),
                        },
                        "source_location": {
                            "type": "string",
                            "description": "e.g. 'page 3, section 4.2'",
                        },
                        "confidence": {
                            "type": "number",
                            "description": "Model's self-reported confidence 0-1 that this extraction is correct",
                        },
                    },
                    "required": [
                        "term_type",
                        "value",
                        "unit",
                        "source_clause_text",
                        "source_location",
                        "confidence",
                    ],
                },
            }
        },
        "required": ["terms"],
    },
}

SYSTEM_PROMPT = (
    "You are a contract analyst extracting billing-relevant terms from a customer contract. "
    "Extract every price, escalator, discount, and entitlement clause. For each term, quote the "
    "exact source clause text and report your own confidence (0-1) that the extraction is correct. "
    "For percent-denominated values, always report the whole-number percentage (6 for '6%'), "
    "never the decimal fraction (never 0.06). "
    "A flat price with no date anywhere in the contract has no effective_date — omit the field "
    "rather than inventing a date. Escalators are inherently time-bound, so always give their "
    "effective_date if the contract states or implies one; if a clause references a date "
    "indirectly (e.g. 'the contract anniversary date') rather than stating one explicitly, extract "
    "the referring text as-is rather than guessing a calendar date. Discounts need either an "
    "effective_date or no_expiration=true if the clause says the discount doesn't expire. "
    "Always check the whole document for a product/service/entitlement name (a 'Product Name', "
    "'License Type', 'Service', or similar field/label — it is often in a different row or section "
    "than the price itself in structured/tabular contracts) and put it in product_name for every "
    "term it applies to, even if the price clause itself doesn't mention it. "
    "Only use the record_contract_terms tool. Do not answer in free text."
)


class ExtractedTerm(BaseModel):
    term_type: str
    value: float
    unit: str
    effective_date: str | None = None
    no_expiration: bool = False
    source_clause_text: str
    product_name: str | None = None
    source_location: str
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("effective_date", "product_name")
    @classmethod
    def _blank_optional_string_is_none(cls, v: str | None) -> str | None:
        # Some providers return "" instead of omitting an optional field
        # entirely — normalize to None so the DB/API consistently mean
        # "not given" the same way rather than storing an empty string.
        return v if v else None


@dataclass
class ExtractionResult:
    terms: list[ExtractedTerm]
    provider: str


def _extract_with_anthropic(contract_text: str) -> list[ExtractedTerm]:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        tools=[EXTRACTION_TOOL_SCHEMA],
        tool_choice={"type": "tool", "name": "record_contract_terms"},
        messages=[{"role": "user", "content": contract_text}],
    )
    for block in response.content:
        if block.type == "tool_use" and block.name == "record_contract_terms":
            return [ExtractedTerm(**t) for t in block.input["terms"]]
    return []


def _extract_with_openai(contract_text: str) -> list[ExtractedTerm]:
    from openai import OpenAI

    client = OpenAI(api_key=settings.openai_api_key)
    response = client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": contract_text},
        ],
        tools=[{"type": "function", "function": EXTRACTION_TOOL_SCHEMA}],
        tool_choice={"type": "function", "function": {"name": "record_contract_terms"}},
    )
    import json

    message = response.choices[0].message
    if not message.tool_calls:
        return []
    args = json.loads(message.tool_calls[0].function.arguments)
    return [ExtractedTerm(**t) for t in args["terms"]]


COHERE_API_BASE = "https://api.cohere.com"


def _extract_with_cohere(contract_text: str) -> list[ExtractedTerm]:
    """Cohere's chat models support structured JSON outputs (a json_schema
    response_format) rather than free-form completion, satisfying the same
    structured-output requirement as the Anthropic/OpenAI paths. Cohere's
    free trial API keys work against this model out of the box.

    Called directly over REST (rather than the `cohere` SDK) because that
    SDK hard-depends on `sagemaker`/`boto3`, which pins numpy<2.0 and
    conflicts with pandas/scikit-learn's numpy 2.x requirement here.
    """
    import json

    import httpx

    response = httpx.post(
        f"{COHERE_API_BASE}/v2/chat",
        headers={"Authorization": f"Bearer {settings.cohere_api_key}"},
        json={
            "model": settings.cohere_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": contract_text},
            ],
            "response_format": {
                "type": "json_object",
                "json_schema": EXTRACTION_TOOL_SCHEMA["input_schema"],
            },
        },
        timeout=60.0,
    )
    response.raise_for_status()
    message = response.json()["message"]
    data = json.loads(message["content"][0]["text"])
    return [ExtractedTerm(**t) for t in data.get("terms", [])]


def _extract_with_mock(contract_text: str) -> list[ExtractedTerm]:
    """Deterministic stand-in used only when no LLM API key is configured.

    Looks for simple 'N% escalator' / '$N per unit' patterns so local dev and
    CI can exercise the full pipeline without network access or API keys.
    """
    import re
    from datetime import date

    terms: list[ExtractedTerm] = []
    today = date.today().isoformat()

    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%\s*(annual\s+)?escalat\w*", contract_text, re.IGNORECASE):
        terms.append(
            ExtractedTerm(
                term_type="escalator",
                value=float(match.group(1)),
                unit="percent",
                effective_date=today,
                source_clause_text=contract_text[max(0, match.start() - 40) : match.end() + 40].strip(),
                source_location="mock-extractor",
                confidence=0.6,
            )
        )

    for match in re.finditer(r"\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:per|/)\s*(\w+)", contract_text, re.IGNORECASE):
        terms.append(
            ExtractedTerm(
                term_type="price",
                value=float(match.group(1).replace(",", "")),
                unit="usd_per_unit",
                # A bare "$X per unit" match has no real date signal in the
                # surrounding text — leave it unset rather than inventing
                # today's date (Section 5: don't fabricate evidence).
                effective_date=None,
                source_clause_text=contract_text[max(0, match.start() - 40) : match.end() + 40].strip(),
                source_location="mock-extractor",
                confidence=0.6,
            )
        )

    return terms


def extract_contract_terms(contract_text: str) -> ExtractionResult:
    if settings.llm_provider == "anthropic" and settings.anthropic_api_key:
        return ExtractionResult(terms=_extract_with_anthropic(contract_text), provider="anthropic")
    if settings.llm_provider == "openai" and settings.openai_api_key:
        return ExtractionResult(terms=_extract_with_openai(contract_text), provider="openai")
    if settings.llm_provider == "cohere" and settings.cohere_api_key:
        return ExtractionResult(terms=_extract_with_cohere(contract_text), provider="cohere")
    return ExtractionResult(terms=_extract_with_mock(contract_text), provider="mock")
