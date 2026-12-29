"""Validated query, Agmarknet record, and price comparison schemas."""

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator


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

    @model_validator(mode="after")
    def require_commodity_and_district(self) -> "ParsedQuery":
        self.needs_clarification = not (self.commodity_raw and self.district)
        return self

    @property
    def commodity(self) -> str | None:
        return self.commodity_raw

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
    min_price: float = Field(ge=0)
    max_price: float = Field(ge=0)
    modal_price: float = Field(ge=0)
    arrival_date: str | None = None


class MandiComparison(BaseModel):
    """The chosen mandi's prices and the district's highest modal-price mandi."""

    district: str
    commodity: str
    records: list[MandiRecord]
    requested_mandi: MandiRecord | None
    best_nearby_mandi: MandiRecord
    min_price: float  # ₹/quintal at the selected mandi
    max_price: float  # ₹/quintal at the selected mandi
    modal_price: float  # ₹/quintal at the selected mandi
    modal_price_per_kg: float  # modal_price / 100


class QueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1)
    include_audio: bool = True


class TTSRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1)
    language: Literal["hi", "mr", "en"] = "en"


class QueryResponse(BaseModel):
    status: Literal["ok", "no_arrivals", "needs_clarification"]
    query: ParsedQuery
    comparison: MandiComparison | None = None
    message: str | None = None
    audio_base64: str | None = None
    audio_error: str | None = None
