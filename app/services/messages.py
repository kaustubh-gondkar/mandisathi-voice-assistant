"""User-facing fallback messages, independent of the language model."""

_MESSAGES = {
    "en": {
        "no_arrivals": "No arrivals reported today for this commodity in this district.",
        "needs_clarification": "Please specify a commodity and district to check mandi prices.",
        "audio_unavailable": "Audio unavailable; text and price data are still available.",
        "tts_error": "Audio unavailable.",
        "market_error": "Market prices are unavailable right now. Please try again later.",
    },
    "hi": {
        "no_arrivals": "आज इस ज़िले में इस फसल की आवक दर्ज नहीं हुई है।",
        "needs_clarification": "मंडी भाव जानने के लिए फसल और ज़िले का नाम बताएं।",
        "audio_unavailable": "आवाज़ उपलब्ध नहीं है; लिखित जवाब और भाव अभी भी उपलब्ध हैं।",
        "tts_error": "आवाज़ उपलब्ध नहीं है।",
        "market_error": "मंडी भाव अभी उपलब्ध नहीं हैं। कृपया बाद में फिर कोशिश करें।",
    },
    "mr": {
        "no_arrivals": "आज या जिल्ह्यात या पिकाची आवक नोंदवली गेली नाही.",
        "needs_clarification": "मंडीचे भाव जाणून घेण्यासाठी पीक आणि जिल्ह्याचे नाव सांगा.",
        "audio_unavailable": "आवाज उपलब्ध नाही; लिखित उत्तर आणि भाव उपलब्ध आहेत.",
        "tts_error": "आवाज उपलब्ध नाही.",
        "market_error": "मंडीचे भाव सध्या उपलब्ध नाहीत. कृपया नंतर पुन्हा प्रयत्न करा.",
    },
}


def localized_message(key: str, language: str) -> str:
    return _MESSAGES.get(language, _MESSAGES["en"])[key]
