"""Offline price arithmetic, market matching and alias normalization tests."""

import json
from pathlib import Path

import pytest

from app.models.schemas import MandiRecord, ParsedQuery
from app.services.normalizer import (
    commodity_matches,
    district_from_text,
    is_maharashtra_district,
    normalize_commodity,
    normalize_district,
    normalize_state,
)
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


def test_low_spinach_modal_is_a_bunch_rate_not_a_per_kg_conversion() -> None:
    spinach = MandiRecord(
        market="APMC Nashik", district="Nashik", state="Maharashtra",
        commodity="Spinach", variety="Local", min_price=5, max_price=10,
        modal_price=7, arrival_date="30/12/2026",
    )
    result = compare_prices(
        ParsedQuery(district="Nashik", commodity_raw="पालकाचा"), [spinach]
    )

    assert result.comparison is not None
    assert result.comparison.price_unit == "per_unit_or_bunch"
    assert result.comparison.modal_price == 7
    assert result.comparison.modal_price_per_kg is None
    assert result.comparison.best_nearby_mandi.price_unit == "per_unit_or_bunch"
    assert result.comparison.best_nearby_mandi.modal_price_per_kg is None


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
        ("पालक", "Spinach"),
        ("पालकाचा", "Spinach"),
        ("पालकाचे", "Spinach"),
        ("palak", "Spinach"),
        ("spinach", "Spinach"),
        ("भेंडी", "Bhindi(Ladies Finger)"),
        ("भेंडीचा", "Bhindi(Ladies Finger)"),
        ("भिंडी", "Bhindi(Ladies Finger)"),
        ("bhindi", "Bhindi(Ladies Finger)"),
        ("okra", "Bhindi(Ladies Finger)"),
        ("ladies finger", "Bhindi(Ladies Finger)"),
        ("कारले", "Bitter gourd"),
        ("कारल्याचा", "Bitter gourd"),
        ("करेला", "Bitter gourd"),
        ("bitter gourd", "Bitter gourd"),
        ("वांगी", "Brinjal"),
        ("बैंगन", "Brinjal"),
        ("brinjal", "Brinjal"),
        ("दुधी", "Bottle gourd"),
        ("लौकी", "Bottle gourd"),
        ("bottle gourd", "Bottle gourd"),
        ("कांदापात", "Onion Green"),
        ("हरी प्याज", "Onion Green"),
        ("spring onion", "Onion Green"),
    ],
)
def test_commodity_aliases(spoken: str, canonical: str) -> None:
    assert normalize_commodity(spoken) == canonical


def test_agmarknet_parenthetical_commodity_matches_by_casefolded_token() -> None:
    assert commodity_matches("BHINDI", "भेंडीचा")
    assert commodity_matches("Bhindi (Ladies Finger)", "okra")


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        (" Nasik ", "Nashik"),
        ("नाशिक", "Nashik"),
        ("Ahmednagar", "Ahilyanagar"),
        ("Ahilyanagar", "Ahilyanagar"),
        ("अहल्यानगर", "Ahilyanagar"),
        ("अहिल्या नगर", "Ahilyanagar"),
        ("ahalyanagar", "Ahilyanagar"),
        ("अहमदनगर", "Ahilyanagar"),
        ("ठाण्यात", "Thane"),
        ("ठाणेकर", "Thane"),
        ("ठाण्यामध्ये", "Thane"),
        ("नाशिकमध्ये", "Nashik"),
        ("नाशिकचा", "Nashik"),
        ("पुण्याला", "Pune"),
        ("Poona", "Pune"),
        ("पुणे", "Pune"),
    ],
)
def test_district_aliases(variant: str, canonical: str) -> None:
    assert normalize_district(variant) == canonical


_MH_DISTRICT_LANGUAGE_NAMES = [
    ("Ahilyanagar", "अहिल्यानगर", "अहिल्यानगर"),
    ("Akola", "अकोला", "अकोला"),
    ("Amravati", "अमरावती", "अमरावती"),
    ("Beed", "बीड", "बीड"),
    ("Bhandara", "भंडारा", "भंडारा"),
    ("Buldhana", "बुलढाणा", "बुलढाणा"),
    ("Chandrapur", "चंद्रपुर", "चंद्रपूर"),
    ("Chhatrapati Sambhajinagar", "छत्रपति संभाजीनगर", "छत्रपती संभाजीनगर"),
    ("Dharashiv", "धाराशिव", "धाराशिव"),
    ("Dhule", "धुले", "धुळे"),
    ("Gadchiroli", "गडचिरोली", "गडचिरोली"),
    ("Gondia", "गोंदिया", "गोंदिया"),
    ("Hingoli", "हिंगोली", "हिंगोली"),
    ("Jalgaon", "जलगांव", "जळगाव"),
    ("Jalna", "जालना", "जालना"),
    ("Kolhapur", "कोल्हापुर", "कोल्हापूर"),
    ("Latur", "लातूर", "लातूर"),
    ("Mumbai City", "मुंबई शहर", "मुंबई शहर"),
    ("Mumbai Suburban", "मुंबई उपनगर", "मुंबई उपनगर"),
    ("Nagpur", "नागपुर", "नागपूर"),
    ("Nanded", "नांदेड", "नांदेड"),
    ("Nandurbar", "नंदुरबार", "नंदुरबार"),
    ("Nashik", "नासिक", "नाशिक"),
    ("Palghar", "पालघर", "पालघर"),
    ("Parbhani", "परभणी", "परभणी"),
    ("Pune", "पूना", "पुणे"),
    ("Raigad", "रायगढ़", "रायगड"),
    ("Ratnagiri", "रत्नागिरी", "रत्नागिरी"),
    ("Sangli", "सांगली", "सांगली"),
    ("Satara", "सातारा", "सातारा"),
    ("Sindhudurg", "सिंधुदुर्ग", "सिंधुदुर्ग"),
    ("Solapur", "सोलापुर", "सोलापूर"),
    ("Thane", "ठाणे", "ठाणे"),
    ("Wardha", "वर्धा", "वर्धा"),
    ("Washim", "वाशिम", "वाशिम"),
    ("Yavatmal", "यवतमाल", "यवतमाळ"),
]


def test_all_36_maharashtra_districts_have_hindi_and_marathi_names() -> None:
    assert len(_MH_DISTRICT_LANGUAGE_NAMES) == 36
    for canonical, hindi, marathi in _MH_DISTRICT_LANGUAGE_NAMES:
        assert normalize_district(canonical) == canonical
        assert normalize_district(hindi) == canonical
        assert normalize_district(marathi) == canonical
        assert is_maharashtra_district(canonical)


def test_district_text_fallback_finds_inflected_and_stt_names() -> None:
    assert district_from_text("आज अहल्यानगर में प्याज का भाव") == "Ahilyanagar"
    assert district_from_text("आज अहिल्यानगर मंडई मध्ये पालकाचा भाव") == "Ahilyanagar"
    assert district_from_text("आज ठाणे मंडई मध्ये भेंडीचा भाव") == "Thane"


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
