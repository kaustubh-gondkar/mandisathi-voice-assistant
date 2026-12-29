"""Hindi, Marathi, Hinglish and English market-name normalization."""

import re
import unicodedata
from difflib import SequenceMatcher


# Agmarknet commodity labels are retained verbatim for filtered API requests.
_COMMODITY_ALIASES: dict[str, tuple[str, ...]] = {
    "Onion": ("pyaaz", "pyaz", "kanda", "कांदा", "कांद्याचा", "कांद्याचे", "कांद्याची", "कांद्याच्या", "प्याज", "प्याज़", "प्याज का", "प्याज़ का", "onions"),
    "Tomato": ("tamatar", "tamata", "टमाटर", "टोमॅटो", "टोमॅटोचा", "टोमॅटोचे", "टोमॅटोची", "tomatoes"),
    "Potato": ("batata", "aloo", "alu", "बटाटा", "बटाट्याचा", "बटाट्याचे", "बटाट्याची", "आलू", "potatoes"),
    "Wheat": ("gehu", "gehun", "gahu", "गेहूं", "गहू"),
    "Soyabean": ("soybean", "soya bean", "सोयाबीन", "सोयाबीनचा", "सोयाबीनचे", "सोयाबीनची", "सोयाबीनचे दाणे"),
    "Bengal Gram(Gram)(Whole)": ("chana", "चना", "हरभरा", "harbhara", "gram", "bengal gram"),
    "Red gram/Arhar/Tur(whole)": ("tur", "toor", "arhar", "तूर", "अरहर", "तुअर", "pigeon pea"),
    "Rice": ("chawal", "tandul", "चावल", "तांदूळ"),
    "Maize": ("makka", "maka", "मक्का", "मका", "corn"),
    "Bajra(Pearl Millet/Cumbu)": ("bajra", "bajri", "बाजरा", "बाजरी", "pearl millet"),
    "Jowar(Sorghum)": ("jowar", "ज्वार", "ज्वारी", "sorghum"),
    "Cotton": ("kapas", "कपास", "कापूस"),
    "Groundnut": ("moongphali", "mungfali", "shengdana", "मूंगफली", "शेंगदाणा", "peanut"),
    "Garlic": ("lahsun", "lasun", "लहसुन", "लसूण"),
    "Ginger": ("adrak", "ale", "अदरक", "आले"),
    "Green Chilli": ("hari mirch", "hirvi mirchi", "हरी मिर्च", "हिरवी मिरची", "chilli"),
    "Brinjal": ("baingan", "vangi", "बैंगन", "वांगी", "eggplant"),
    "Cabbage": ("patta gobhi", "kobi", "पत्ता गोभी", "कोबी"),
    "Cauliflower": ("phool gobhi", "fulkobi", "फूल गोभी", "फुलकोबी"),
    "Banana": ("kela", "keli", "केला", "केळी"),
    "Grapes": ("angoor", "draksha", "अंगूर", "द्राक्ष"),
    "Pomegranate": ("anar", "dalimb", "अनार", "डाळिंब"),
    "Sugarcane": ("ganna", "oos", "गन्ना", "ऊस"),
    "Mustard": ("sarson", "mohri", "सरसों", "मोहरी"),
    "Coriander(Leaves)": ("dhaniya", "kothimbir", "धनिया", "कोथिंबीर", "coriander"),
    "Cucumber": ("kheera", "khira", "खीरा", "Cucumbar"),
}

_STATE_ALIASES: dict[str, tuple[str, ...]] = {
    "Maharashtra": ("महाराष्ट्र",),
    "Rajasthan": ("राजस्थान",),
    "Madhya Pradesh": ("मध्य प्रदेश", "मध्यप्रदेश"),
    "Uttar Pradesh": ("उत्तर प्रदेश", "उत्तरप्रदेश"),
}

_DISTRICT_ALIASES: dict[str, tuple[str, ...]] = {
    "Nashik": ("Nasik", "नाशिक", "नासिक"),
    "Ahmednagar": ("Ahilyanagar", "Ahilya Nagar", "अहमदनगर", "अहिल्यानगर"),
    "Pune": ("Poona", "पुणे"),
}


def _key(text: str) -> str:
    """Fold case and punctuation without dropping Devanagari combining marks."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(
        "".join(
            char if char.isalnum() or unicodedata.category(char).startswith("M") else " "
            for char in text
        ).split()
    )


def _lookup(aliases: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {_key(name): name for name, variants in aliases.items()} | {
        _key(variant): name
        for name, variants in aliases.items()
        for variant in variants
    }


_COMMODITIES = _lookup(_COMMODITY_ALIASES)
_DISTRICTS = _lookup(_DISTRICT_ALIASES)
_STATES = _lookup(_STATE_ALIASES)


def normalize_commodity(name: str) -> str:
    """Resolve a known crop alias to the Agmarknet commodity label."""
    return _COMMODITIES.get(_key(name), name.strip())


def commodity_matches(candidate: str, requested: str) -> bool:
    """Match Agmarknet's inconsistent crop labels against a requested commodity.

    Exact known aliases are preferred. A conservative typo match on a one-word
    commodity handles labels such as ``Cucumbar(Kheera)`` without treating any
    multi-word crop that happens to share a token as the requested crop.
    """
    target = normalize_commodity(requested)
    target_key = _key(target)
    candidate_key = _key(candidate)
    if not target_key or not candidate_key:
        return False

    if _key(normalize_commodity(candidate)) == target_key:
        return True

    # Parenthetical Agmarknet alternatives often contain the exact local name.
    alternatives = re.findall(r"\(([^()]*)\)", candidate)
    if any(_key(normalize_commodity(token)) == target_key for token in alternatives):
        return True

    target_words = target_key.split()
    if len(target_words) == 1:
        primary_word = candidate_key.split()[0]
        return SequenceMatcher(None, target_words[0], primary_word).ratio() >= 0.82

    return SequenceMatcher(None, target_key.replace(" ", ""), candidate_key.replace(" ", "")).ratio() >= 0.9


def normalize_district(name: str) -> str:
    """Resolve historical/local district spellings to a shared query label."""
    return _DISTRICTS.get(_key(name), name.strip())


def district_is_mentioned(text: str, district: str) -> bool:
    """Check that an extracted district (or a known spelling) occurs in the query."""
    canonical = normalize_district(district)
    variants = (canonical, *_DISTRICT_ALIASES.get(canonical, ()))
    folded_text = _key(text)
    return any(_key(variant) in folded_text for variant in variants)


def normalize_state(name: str) -> str:
    """Resolve known local state spellings to Agmarknet English names."""
    return _STATES.get(_key(name), name.strip())


def market_tokens(name: str) -> set[str]:
    """Ignore generic market prefixes and fold district spelling within market names."""
    tokens = _key(name).split()
    tokens = [_key(normalize_district(token)) for token in tokens]
    return set(tokens) - {"apmc", "mandi", "market"}
