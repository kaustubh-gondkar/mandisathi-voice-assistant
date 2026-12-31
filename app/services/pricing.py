"""Deterministic pricing and mandi selection: no LLM arithmetic."""

from difflib import SequenceMatcher
from collections.abc import Iterable

from app.models.schemas import MandiComparison, MandiRecord, ParsedQuery, QueryResponse
from app.services.messages import localized_message
from app.services.normalizer import market_tokens, normalize_commodity, normalize_district


def _market_score(requested: str, market: str) -> float:
    wanted = market_tokens(requested)
    found = market_tokens(market)
    if not wanted or not found:
        return 0.0
    # Compare individual words so prefixes (APMC) and word order are immaterial.
    similarities = [
        max(SequenceMatcher(None, word, candidate).ratio() for candidate in found)
        for word in wanted
    ]
    if min(similarities) < 0.8:
        return 0.0
    return sum(similarities) / len(similarities) + (0.1 if wanted == found else 0.0)


def compare_prices(query: ParsedQuery, records: Iterable[MandiRecord]) -> QueryResponse:
    """Choose the requested market when found, otherwise use the highest modal price."""
    if query.needs_clarification or not query.district or not query.commodity:
        raise ValueError("A commodity and district are required to compare prices")
    district = normalize_district(query.district)
    commodity = normalize_commodity(query.commodity)
    relevant = [
        record
        for record in records
        if normalize_district(record.district).casefold() == district.casefold()
        and normalize_commodity(record.commodity).casefold() == commodity.casefold()
    ]
    if not relevant:
        return QueryResponse(
            status="no_data",
            query=query,
            message=localized_message("no_data", query.reply_language),
        )

    best = max(relevant, key=lambda record: record.modal_price)
    requested_mandi = None
    if query.mandi:
        matches = [
            (score, record)
            for record in relevant
            if (score := _market_score(query.mandi, record.market)) > 0
        ]
        if matches:
            requested_mandi = max(
                matches, key=lambda pair: (pair[0], pair[1].modal_price)
            )[1]

    selected = requested_mandi or best
    comparison = MandiComparison(
        district=district,
        commodity=commodity,
        records=relevant,
        requested_mandi=requested_mandi,
        best_nearby_mandi=best,
        min_price=selected.min_price,
        max_price=selected.max_price,
        modal_price=selected.modal_price,
        price_unit=selected.price_unit,
        modal_price_per_kg=selected.modal_price_per_kg,
    )
    return QueryResponse(status="ok", query=query, comparison=comparison)
