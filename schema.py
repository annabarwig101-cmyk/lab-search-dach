from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from registry import QUESTIONS, REGISTRY_MAP

# --- Classification Types ---

Confidence = Literal["low", "medium", "high"]
Status = Literal["raw", "auto", "needs_review", "verified"]


# --- GeOJSON Schemas ---

class Address(BaseModel):
    street: str | None = None
    housenumber: str | None = None
    postcode: str | None = None
    city: str | None = None
    country: str | None = None


class ServiceDetail(BaseModel):
    value: bool | float | str | None = None
    currency: str | None = None  
    evidence: str | None = None
    source_url: str | None = None
    confidence: Confidence | None = None


class Price(BaseModel):
    service: str
    amount: float
    currency: str = "EUR"
    source_url: str | None = None


class Meta(BaseModel):
    schema_version: int = 1
    status: Status = "raw"
    last_checked: date | None = None
    extraction: str | None = None  


class Entry(BaseModel):
    id: str  # OSM ID, e.g. "node/123"
    name: str | None = None
    categories: list[str]
    address: Address = Field(default_factory=Address)
    website: str | None = None
    services: dict[str, ServiceDetail] = Field(default_factory=dict)
    self_pay: bool | None = None
    prices: list[Price] = Field(default_factory=list)
    meta: Meta = Field(default_factory=Meta)

    @field_validator("categories", "services")
    @classmethod
    def check_known_keys(cls, v, info: ValidationInfo):
        registry, label = REGISTRY_MAP[info.field_name]
        if unknown := set(v) - set(registry):
            raise ValueError(f"Unknown {label}: {unknown}")
        return v


# --- Language Model Response Schemas ---

class BoolAnswer(BaseModel):
    value: bool | None
    quote: str | None
    confidence: Confidence


class PriceAnswer(BaseModel):
    value: float | None
    currency: str
    quote: str | None
    confidence: Confidence


class TextAnswer(BaseModel):
    value: str | None
    quote: str | None
    confidence: Confidence


ANSWER_TYPES = {
    "bool": BoolAnswer,
    "price": PriceAnswer,
    "text": TextAnswer,
}


# --- Initializers ---

def initialize_QA_template() -> dict[str, dict]:
    """Return question-answer template."""
    return {q: ServiceDetail().model_dump(mode="json") for q in QUESTIONS}
