"""Validated query, Agmarknet record, and price comparison schemas."""

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.services.normalizer import normalize_commodity, normalize_district, normalize_state


class ParsedQuery(BaseModel):
    """Extracted intent; legacy pricing names remain available as aliases."""

    model_config = ConfigDict(str_strip_whitespace=True)

    commodity_raw: str | None = Field(
        default=None, validation_alias=AliasChoices("commodity_raw", "commodity")
    )
    district: str | None = None
    market_hint: str | None = Field(
        default=None, validation_alias=AliasChoices("market_hint", "mandi")
    )
    state: str | None = None
    reply_language: Literal["hi", "mr", "en"] = Field(
        default="en", validation_alias=AliasChoices("reply_language", "language")
    )
    needs_clarification: bool = False

    @field_validator("commodity_raw", "district", "market_hint", "state", mode="before")
    @classmethod
    def empty_optional_text(cls, value: str | None) -> str | None:
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("district", "state")
    @classmethod
    def canonicalize_place(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        return normalize_district(value) if info.field_name == "district" else normalize_state(value)

    @model_validator(mode="after")
    def require_commodity_and_district(self) -> "ParsedQuery":
        self.needs_clarification = not (self.commodity_raw and self.district)
        return self

    @computed_field
    @property
    def commodity(self) -> str | None:
        """Canonical Agmarknet label; raw extraction remains available separately."""
        return normalize_commodity(self.commodity_raw) if self.commodity_raw else None

    @property
    def mandi(self) -> str | None:
        return self.market_hint

    @property
    def language(self) -> str:
        return self.reply_language


class MandiRecord(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)

    market: str = Field(min_length=1)
    district: str = Field(min_length=1)
    state: str = Field(min_length=1)
    commodity: str = Field(min_length=1)
    variety: str | None = None
    min_price: float = Field(ge=0)
    max_price: float = Field(ge=0)
    modal_price: float = Field(ge=0)
    arrival_date: str | None = None

    @computed_field
    @property
    def price_unit(self) -> Literal["per_quintal", "per_unit_or_bunch"]:
        return "per_unit_or_bunch" if self.modal_price < 100 else "per_quintal"

    @computed_field
    @property
    def modal_price_per_kg(self) -> float | None:
        if self.modal_price < 100:
            return None
        return self.modal_price / 100


class MandiComparison(BaseModel):
    """The chosen mandi's prices and the district's highest modal-price mandi."""

    district: str
    commodity: str
    records: list[MandiRecord]
    requested_mandi: MandiRecord | None
    best_nearby_mandi: MandiRecord
    min_price: float  # ₹/quintal at the selected mandi
    max_price: float  # ₹/quintal at the selected mandi
    modal_price: float
    price_unit: Literal["per_quintal", "per_unit_or_bunch"]
    modal_price_per_kg: float | None


class QueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1)
    include_audio: bool = True
    language_hint: Literal["hi-IN", "mr-IN", "en-IN"] | None = None


class TTSRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1)
    language: Literal["hi", "mr", "en"] = "en"


class QueryResponse(BaseModel):
    status: Literal["ok", "no_data", "needs_clarification"]
    query: ParsedQuery
    comparison: MandiComparison | None = None
    message: str | None = None
    audio_base64: str | None = None
    audio_error: str | None = None
