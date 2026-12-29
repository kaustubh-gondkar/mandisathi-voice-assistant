"""Offline price arithmetic, market matching and alias normalization tests."""

import json
from pathlib import Path

import pytest

from app.models.schemas import MandiRecord, ParsedQuery
from app.services.normalizer import normalize_commodity, normalize_district, normalize_state
from app.services.pricing import compare_prices


@pytest.fixture
def onion_records() -> list[MandiRecord]:
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "nashik_onion.json").read_text(
            encoding="utf-8"
        )
    )
    return [MandiRecord.model_validate(row) for row in fixture["records"]]


def test_highest_modal_price_and_requested_market(onion_records: list[MandiRecord]) -> None:
    result = compare_prices(
        ParsedQuery(district="Nasik", commodity="pyaaz", mandi="APMC Kalvan"),
        onion_records,
    )
    assert result.status == "ok"
    assert result.comparison is not None
    assert result.comparison.best_nearby_mandi.market == "APMC Devala"
    assert result.comparison.best_nearby_mandi.modal_price == 1800
    assert result.comparison.requested_mandi is not None
    assert result.comparison.requested_mandi.market == "APMC Kalvan"
    assert result.comparison.min_price == 1100
    assert result.comparison.max_price == 1900
    assert result.comparison.modal_price == 1501
    assert result.comparison.modal_price_per_kg == 15.01


def test_fuzzy_market_tokens_match_nashik_to_apmc_nasik(
    onion_records: list[MandiRecord],
) -> None:
    result = compare_prices(
        ParsedQuery(district="Nashik", commodity="Onion", mandi="Nashik"),
        onion_records,
    )
    assert result.comparison is not None
    assert result.comparison.requested_mandi is not None
    assert result.comparison.requested_mandi.market == "APMC Nasik"
    assert result.comparison.modal_price_per_kg == 16
    assert result.comparison.best_nearby_mandi.market == "APMC Devala"


def test_no_requested_market_uses_best(onion_records: list[MandiRecord]) -> None:
    result = compare_prices(
        ParsedQuery(district="Nashik", commodity="kanda"), onion_records
    )
    assert result.comparison is not None
    assert result.comparison.requested_mandi is None
    assert result.comparison.modal_price == 1800
    assert result.comparison.modal_price_per_kg == 18


def test_no_arrivals_when_crop_or_district_missing(onion_records: list[MandiRecord]) -> None:
    for district, commodity in [("Nashik", "Potato"), ("Pune", "Onion")]:
        result = compare_prices(
            ParsedQuery(district=district, commodity=commodity), onion_records
        )
        assert result.status == "no_data"
        assert result.comparison is None
        assert "No arrivals" in result.message


@pytest.mark.parametrize(
    ("spoken", "canonical"),
    [
        ("pyaaz", "Onion"),
        ("कांदा", "Onion"),
        ("कांद्याचा", "Onion"),
        ("कांद्याचे", "Onion"),
        ("कांद्याची", "Onion"),
        ("बटाट्याचा", "Potato"),
        ("टोमॅटोचा", "Tomato"),
        ("सोयाबीनचा", "Soyabean"),
        ("प्याज़ का", "Onion"),
        ("tamatar", "Tomato"),
        ("batata", "Potato"),
        ("aloo", "Potato"),
        ("gehu", "Wheat"),
        ("soyabean", "Soyabean"),
        ("chana", "Bengal Gram(Gram)(Whole)"),
        ("tur", "Red gram/Arhar/Tur(whole)"),
        ("हरभरा", "Bengal Gram(Gram)(Whole)"),
        ("Pomegranate", "Pomegranate"),
    ],
)
def test_commodity_aliases(spoken: str, canonical: str) -> None:
    assert normalize_commodity(spoken) == canonical


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        (" Nasik ", "Nashik"),
        ("नाशिक", "Nashik"),
        ("Ahmednagar", "Ahmednagar"),
        ("Ahilyanagar", "Ahmednagar"),
        ("Poona", "Pune"),
        ("पुणे", "Pune"),
    ],
)
def test_district_aliases(variant: str, canonical: str) -> None:
    assert normalize_district(variant) == canonical


def test_devanagari_state_and_query_schema_canonicalize() -> None:
    assert normalize_state(" महाराष्ट्र ") == "Maharashtra"
    query = ParsedQuery(commodity_raw="कांद्याचा", district="नाशिक", state="महाराष्ट्र", reply_language="mr")
    assert query.model_dump()["commodity"] == "Onion"
    assert query.district == "Nashik"
    assert query.state == "Maharashtra"
    assert query.commodity_raw == "कांद्याचा"


@pytest.mark.parametrize("language,expected", [
    ("en", "No arrivals were reported"), ("hi", "आवक दर्ज नहीं"), ("mr", "आवक नोंदवली गेली नाही")
])
def test_no_arrivals_localized(language: str, expected: str) -> None:
    query = ParsedQuery(commodity_raw="कांद्याचा", district="नाशिक", reply_language=language)
    assert expected in compare_prices(query, []).message
