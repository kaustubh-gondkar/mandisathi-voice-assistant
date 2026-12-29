"""User-facing fallback messages, independent of the language model."""

_MESSAGES = {
    "en": {
        "no_data": "No arrivals were reported in this district today. Please check again after the next market session.",
        "needs_clarification": "Please specify a commodity and district to check mandi prices.",
        "needs_location": "Which district or mandi would you like me to check?",
        "audio_unavailable": "Audio unavailable; text and price data are still available.",
        "tts_error": "Audio unavailable.",
        "market_error": "Market prices are unavailable right now. Please try again later.",
    },
    "hi": {
        "no_data": "आज इस ज़िले में आवक दर्ज नहीं हुई है। अगली मंडी बैठक के बाद फिर से जाँचें।",
        "needs_clarification": "मंडी भाव जानने के लिए फसल और ज़िले का नाम बताएं।",
        "needs_location": "कृपया बताएं, किस ज़िले या मंडी का भाव जानना चाहते हैं?",
        "audio_unavailable": "आवाज़ उपलब्ध नहीं है; लिखित जवाब और भाव अभी भी उपलब्ध हैं।",
        "tts_error": "आवाज़ उपलब्ध नहीं है।",
        "market_error": "मंडी भाव अभी उपलब्ध नहीं हैं। कृपया बाद में फिर कोशिश करें।",
    },
    "mr": {
        "no_data": "आज या जिल्ह्यात आवक नोंदवली गेली नाही. पुढील बाजार सत्रानंतर पुन्हा तपासा.",
        "needs_clarification": "मंडीचे भाव जाणून घेण्यासाठी पीक आणि जिल्ह्याचे नाव सांगा.",
        "needs_location": "कृपया कोणत्या जिल्ह्यातील किंवा मंडईतील भाव पाहिजेत ते सांगा.",
        "audio_unavailable": "आवाज उपलब्ध नाही; लिखित उत्तर आणि भाव उपलब्ध आहेत.",
        "tts_error": "आवाज उपलब्ध नाही.",
        "market_error": "मंडीचे भाव सध्या उपलब्ध नाहीत. कृपया नंतर पुन्हा प्रयत्न करा.",
    },
}


def localized_message(key: str, language: str) -> str:
    return _MESSAGES.get(language, _MESSAGES["en"])[key]
