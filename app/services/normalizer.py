"""Hindi, Marathi, Hinglish and English market-name normalization."""

import re
import unicodedata
from difflib import SequenceMatcher


# Agmarknet commodity labels are retained verbatim for filtered API requests.
_COMMODITY_ALIASES: dict[str, tuple[str, ...]] = {
    "Onion": (
        "pyaaz",
        "pyaz",
        "kanda",
        "कांदा",
        "कांद्याचा",
        "कांद्याचे",
        "कांद्याची",
        "कांद्याच्या",
        "प्याज",
        "प्याज़",
        "प्याज का",
        "प्याज़ का",
        "onions",
    ),
    "Onion Green": (
        "कांदापात",
        "कांद्याची पात",
        "हरी प्याज",
        "हरी प्याज़",
        "spring onion",
        "green onion",
        "scallion",
    ),
    "Tomato": (
        "tamatar",
        "tamata",
        "टमाटर",
        "टोमॅटो",
        "टोमॅटोचा",
        "टोमॅटोचे",
        "टोमॅटोची",
        "tomatoes",
    ),
    "Potato": (
        "batata",
        "aloo",
        "alu",
        "बटाटा",
        "बटाट्याचा",
        "बटाट्याचे",
        "बटाट्याची",
        "आलू",
        "potatoes",
    ),
    "Wheat": ("gehu", "gehun", "gahu", "गेहूं", "गहू"),
    "Soyabean": (
        "soybean",
        "soya bean",
        "सोयाबीन",
        "सोयाबीनचा",
        "सोयाबीनचे",
        "सोयाबीनची",
        "सोयाबीनचे दाणे",
    ),
    "Bengal Gram(Gram)(Whole)": (
        "chana",
        "चना",
        "हरभरा",
        "harbhara",
        "gram",
        "bengal gram",
    ),
    "Red gram/Arhar/Tur(whole)": (
        "tur",
        "toor",
        "arhar",
        "तूर",
        "अरहर",
        "तुअर",
        "pigeon pea",
    ),
    "Rice": ("chawal", "tandul", "चावल", "तांदूळ"),
    "Maize": ("makka", "maka", "मक्का", "मका", "corn"),
    "Bajra(Pearl Millet/Cumbu)": ("bajra", "bajri", "बाजरा", "बाजरी", "pearl millet"),
    "Jowar(Sorghum)": ("jowar", "ज्वार", "ज्वारी", "sorghum"),
    "Cotton": ("kapas", "कपास", "कापूस"),
    "Groundnut": ("moongphali", "mungfali", "shengdana", "मूंगफली", "शेंगदाणा", "peanut"),
    "Garlic": ("lahsun", "lasun", "लहसुन", "लसूण"),
    "Ginger": ("adrak", "ale", "अदरक", "आले"),
    "Green Chilli": ("hari mirch", "hirvi mirchi", "हरी मिर्च", "हिरवी मिरची", "chilli"),
    "Spinach": ("पालक", "पालकाचा", "पालकाचे", "पालकाची", "palak", "spinach"),
    "Bhindi(Ladies Finger)": (
        "भेंडी",
        "भेंडीचा",
        "भेंडीचे",
        "भेंडीची",
        "भिंडी",
        "भिंडीचा",
        "bhindi",
        "okra",
        "ladies finger",
        "lady finger",
    ),
    "Bitter gourd": (
        "कारले",
        "कारल्याचा",
        "कारल्याचे",
        "करेला",
        "करेले",
        "karela",
        "bitter gourd",
        "bitter melon",
    ),
    "Brinjal": (
        "baingan",
        "vangi",
        "वांगी",
        "वांग्याचा",
        "वांग्याचे",
        "बैंगन",
        "brinjal",
        "eggplant",
    ),
    "Bottle gourd": (
        "दुधी",
        "दुधीचा",
        "दुधीचे",
        "दुधीची",
        "लौकी",
        "घिया",
        "bottle gourd",
        "calabash",
    ),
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
    "Maharashtra": ("महाराष्ट्र", "महाराष्ट्र राज्य"),
    "Rajasthan": ("राजस्थान",),
    "Madhya Pradesh": ("मध्य प्रदेश", "मध्यप्रदेश"),
    "Uttar Pradesh": ("उत्तर प्रदेश", "उत्तरप्रदेश"),
}

# Current official names, with common older spellings, STT forms, and Hindi/Marathi names.
# Exactly 36 canonical names are represented here.
_DISTRICT_ALIASES: dict[str, tuple[str, ...]] = {
    "Ahilyanagar": (
        "Ahmednagar",
        "Ahmed Nagar",
        "Ahilya Nagar",
        "Ahalyanagar",
        "ahalyanagar",
        "अहिल्यानगर",
        "अहल्यानगर",
        "अहिल्या नगर",
        "अहमदनगर",
        "अहमद नगर",
        "अहिल्यानगरमध्ये",
        "अहिल्यानगरचा",
        "अहिल्यानगरचे",
        "अहिल्यानगरला",
        "अहिल्यानगरातील",
    ),
    "Akola": ("अकोला",),
    "Amravati": ("Amaravati", "अमरावती"),
    "Beed": ("Bid", "बीड"),
    "Bhandara": ("भंडारा",),
    "Buldhana": ("Buldana", "बुलढाणा"),
    "Chandrapur": ("Chanda", "चंद्रपुर", "चंद्रपूर"),
    "Chhatrapati Sambhajinagar": (
        "Chhatrapati Sambhaji Nagar",
        "Chatrapati Sambhajinagar",
        "Aurangabad",
        "छत्रपति संभाजीनगर",
        "छत्रपती संभाजीनगर",
        "संभाजीनगर",
        "औरंगाबाद",
    ),
    "Dharashiv": ("Darashiv", "Osmanabad", "धाराशिव", "उस्मानाबाद"),
    "Dhule": ("Dhulia", "धुले", "धुळे"),
    "Gadchiroli": ("गडचिरोली",),
    "Gondia": ("Gondiya", "गोंदिया"),
    "Hingoli": ("हिंगोली",),
    "Jalgaon": ("Jalgaum", "जलगांव", "जळगाव"),
    "Jalna": ("जालना",),
    "Kolhapur": ("कोल्हापुर", "कोल्हापूर"),
    "Latur": ("Latour", "लातूर"),
    "Mumbai City": ("Mumbai", "मुंबई", "मुंबई शहर"),
    "Mumbai Suburban": ("Mumbai Suburb", "मुंबई उपनगर", "मुंबई उपनगरी"),
    "Nagpur": ("नागपुर", "नागपूर"),
    "Nanded": ("नांदेड",),
    "Nandurbar": ("नंदुरबार",),
    "Nashik": (
        "Nasik",
        "नाशिक",
        "नासिक",
        "नाशिकमध्ये",
        "नाशिकचा",
        "नाशिकचे",
        "नाशिकची",
        "नाशिकला",
        "नाशिकतील",
    ),
    "Palghar": ("पालघर",),
    "Parbhani": ("परभणी",),
    "Pune": (
        "Poona",
        "पूना",
        "पुणे",
        "पुण्यामध्ये",
        "पुण्यात",
        "पुण्याचा",
        "पुण्याचे",
        "पुण्याची",
        "पुण्याला",
        "पुण्यातील",
    ),
    "Raigad": ("Raigarh", "रायगढ़", "रायगड"),
    "Ratnagiri": ("रत्नागिरी",),
    "Sangli": ("सांगली",),
    "Satara": ("सातारा",),
    "Sindhudurg": ("सिंधुदुर्ग",),
    "Solapur": ("Sholapur", "सोलापुर", "सोलापूर"),
    "Thane": (
        "Thana",
        "ठाणे",
        "ठाण्यात",
        "ठाणेकर",
        "ठाण्यामध्ये",
        "ठाण्याचा",
        "ठाण्याचे",
        "ठाण्याला",
        "ठाण्यातील",
        "थाने",
        "थाणे",
        "ठाने",
        "थाण्यात",
    ),
    "Wardha": ("वर्धा",),
    "Washim": ("वाशिम",),
    "Yavatmal": ("Yeotmal", "यवतमाल", "यवतमाळ"),
}

# Common suffixes attached to district names by speech recognition/transcription.
_DISTRICT_INFLECTIONS = (
    "मध्ये",
    "मधील",
    "चा",
    "चे",
    "ची",
    "च्या",
    "ला",
    "तील",
    "में",
    "का",
    "की",
    "के",
    "से",
)
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")


def _key(text: str) -> str:
    """Fold case and punctuation without dropping Devanagari combining marks."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(
        "".join(
            char
            if char.isalnum() or unicodedata.category(char).startswith("M")
            else " "
            for char in text
        ).split()
    )


def _lookup(aliases: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {_key(name): name for name in aliases} | {
        _key(variant): name
        for name, variants in aliases.items()
        for variant in variants
    }


def _district_lookup() -> dict[str, str]:
    lookup = _lookup(_DISTRICT_ALIASES)
    for canonical, variants in _DISTRICT_ALIASES.items():
        for variant in (canonical, *variants):
            if not _DEVANAGARI.search(variant):
                continue
            for suffix in _DISTRICT_INFLECTIONS:
                lookup[_key(variant + suffix)] = canonical
                lookup[_key(f"{variant} {suffix}")] = canonical
    return lookup


_COMMODITIES = _lookup(_COMMODITY_ALIASES)
_DISTRICTS = _district_lookup()
_STATES = _lookup(_STATE_ALIASES)
_MAHARASHTRA_DISTRICTS = frozenset(_DISTRICT_ALIASES)


def normalize_commodity(name: str) -> str:
    """Resolve a known crop alias to the Agmarknet commodity label."""
    return _COMMODITIES.get(_key(name), name.strip())


def commodity_matches(candidate: str, requested: str) -> bool:
    """Match Agmarknet crop labels by canonical alias, including parenthetical names."""
    target = normalize_commodity(requested)
    target_key = _key(target)
    candidate_key = _key(candidate)
    if not target_key or not candidate_key:
        return False

    normalized_candidate = normalize_commodity(candidate)
    if _key(normalized_candidate) == target_key:
        return True

    # Agmarknet often appends local names in parentheses or omits the parenthetical
    # part entirely (for example, "Bhindi" for "Bhindi(Ladies Finger)").
    alternatives = re.findall(r"\(([^()]*)\)", candidate)
    if any(_key(normalize_commodity(token)) == target_key for token in alternatives):
        return True
    if "(" in target:
        target_base = _key(target.split("(", 1)[0])
        if target_base and target_base in candidate_key.split():
            return True

    target_words = target_key.split()
    if len(target_words) == 1:
        primary_word = candidate_key.split()[0]
        return SequenceMatcher(None, target_words[0], primary_word).ratio() >= 0.82

    return (
        SequenceMatcher(
            None, target_key.replace(" ", ""), candidate_key.replace(" ", "")
        ).ratio()
        >= 0.9
    )


def _alias_occurs(text_key: str, alias_key: str) -> bool:
    return f" {alias_key} " in f" {text_key} "


def district_from_text(text: str) -> str | None:
    """Find the longest known Maharashtra district spelling inside raw speech text."""
    text_key = _key(text)
    for alias_key, canonical in sorted(
        _DISTRICTS.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if _alias_occurs(text_key, alias_key):
            return canonical
    return None


def normalize_district(name: str) -> str:
    """Resolve historical, inflected, Hindi/Marathi and STT district spellings."""
    key = _key(name)
    exact = _DISTRICTS.get(key)
    if exact:
        return exact
    return district_from_text(name) or name.strip()


def district_is_mentioned(text: str, district: str) -> bool:
    """Check that a canonical district or any known spelling occurs in the query."""
    canonical = normalize_district(district)
    text_key = _key(text)
    known_match = any(
        _alias_occurs(text_key, alias_key)
        for alias_key, target in _DISTRICTS.items()
        if target == canonical
    )
    # Preserve explicitly mentioned non-Maharashtra districts such as Jaipur.
    return known_match or _alias_occurs(text_key, _key(canonical))


def is_maharashtra_district(name: str) -> bool:
    """Return whether a name resolves to one of Maharashtra's 36 districts."""
    return normalize_district(name) in _MAHARASHTRA_DISTRICTS


def normalize_state(name: str) -> str:
    """Resolve known local state spellings to Agmarknet English names."""
    return _STATES.get(_key(name), name.strip())


def market_tokens(name: str) -> set[str]:
    """Ignore generic market prefixes and fold district spelling within market names."""
    tokens = _key(name).split()
    tokens = [_key(normalize_district(token)) for token in tokens]
    return set(tokens) - {"apmc", "mandi", "market"}
