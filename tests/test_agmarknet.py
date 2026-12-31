"""Agmarknet integration behavior, with every HTTP call mocked by respx."""

import json
from pathlib import Path

import httpx
import pytest
import respx

from app.core.config import Settings
from app.core.exceptions import AgmarknetError
from app.services.agmarknet import AgmarknetClient

URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"


@pytest.fixture
def onion_payload() -> dict:
    return json.loads(
        (Path(__file__).parent / "fixtures" / "nashik_onion.json").read_text(
            encoding="utf-8"
        )
    )


def settings() -> Settings:
    return Settings(agmarknet_url=URL, agmarknet_api_key="test-key")


@respx.mock
async def test_filtered_request_normalizes_rows_and_caches(onion_payload: dict) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=onion_payload))
    async with httpx.AsyncClient() as http_client:
        service = AgmarknetClient(http_client, settings())
        rows = await service.fetch_records("Nasik", "kanda")
        again = await service.fetch_records("Nashik", "Onion")

    assert route.call_count == 1
    query = route.calls[0].request.url.params
    assert query["format"] == "json"
    assert query["limit"] == "100"
    assert query["filters[district]"] == "Nashik"
    assert query["filters[commodity]"] == "Onion"
    assert query["api-key"] == "test-key"
    assert len(rows) == len(again) == 4
    assert rows[0].market == "APMC Kalvan"
    assert rows[0].state == "Maharashtra"
    assert rows[0].commodity == "Onion"
    assert all(row.district == "Nashik" for row in rows)
    assert rows[1].modal_price == 1800.0


@respx.mock
async def test_variety_is_preserved_and_trimmed(onion_payload: dict) -> None:
    onion_payload["records"][0]["variety"] = "  Red Onion  "
    respx.get(URL).mock(return_value=httpx.Response(200, json=onion_payload))
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", "Onion"
        )
    assert rows[0].variety == "Red Onion"
    assert rows[0].model_dump()["modal_price_per_kg"] == 15.01
    assert rows[1].variety is None


@respx.mock
async def test_fallback_is_district_only_and_filters_other_commodities(
    onion_payload: dict,
) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if "filters[commodity]" in request.url.params:
            return httpx.Response(200, json={"records": []})
        return httpx.Response(
            200,
            json={
                "records": onion_payload["records"]
                + [{**onion_payload["records"][0], "commodity": "Potato"}]
            },
        )

    respx.get(URL).mock(side_effect=respond)
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", "Onion"
        )

    assert len(requests) == 2
    assert requests[0].url.params["filters[commodity]"] == "Onion"
    assert "filters[commodity]" not in requests[1].url.params
    assert requests[1].url.params["format"] == "json"
    assert requests[1].url.params["limit"] == "100"
    assert len(rows) == 4
    assert all(row.commodity == "Onion" for row in rows)


@respx.mock
@pytest.mark.parametrize(
    ("agmarknet_name", "requested", "canonical"),
    [
        ("Cucumbar(Kheera)", "Cucumber", "Cucumber"),
        (
            "Bengal Gram(Gram)(Whole)",
            "chana",
            "Bengal Gram(Gram)(Whole)",
        ),
    ],
)
async def test_fallback_matches_inconsistent_commodity_names(
    onion_payload: dict, agmarknet_name: str, requested: str, canonical: str
) -> None:
    requests: list[httpx.Request] = []
    district_row = {**onion_payload["records"][0], "commodity": agmarknet_name}

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if "filters[commodity]" in request.url.params:
            return httpx.Response(200, json={"records": []})
        return httpx.Response(200, json={"records": [district_row]})

    respx.get(URL).mock(side_effect=respond)
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", requested
        )

    assert len(requests) == 2
    assert requests[0].url.params["filters[commodity]"] == canonical
    assert len(rows) == 1
    assert rows[0].commodity == canonical


@respx.mock
async def test_district_fallback_matches_casefolded_bhindi_token(onion_payload: dict) -> None:
    requests: list[httpx.Request] = []
    district_row = {**onion_payload["records"][0], "commodity": "BHINDI"}

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if "filters[commodity]" in request.url.params:
            return httpx.Response(200, json={"records": []})
        return httpx.Response(200, json={"records": [district_row]})

    respx.get(URL).mock(side_effect=respond)
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", "भेंडीचा"
        )

    assert requests[0].url.params["filters[commodity]"] == "Bhindi(Ladies Finger)"
    assert "filters[commodity]" not in requests[1].url.params
    assert len(rows) == 1
    assert rows[0].commodity == "Bhindi(Ladies Finger)"


@respx.mock
async def test_district_fallback_paginates_past_200_rows(onion_payload: dict) -> None:
    base = onion_payload["records"][0]
    rows = [
        {**base, "market": f"Market {index}", "commodity": "Cucumbar(Kheera)"}
        for index in range(205)
    ]
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if "filters[commodity]" in request.url.params:
            return httpx.Response(200, json={"records": []})
        offset = int(request.url.params.get("offset", "0"))
        return httpx.Response(200, json={"records": rows[offset : offset + 100]})

    respx.get(URL).mock(side_effect=respond)
    async with httpx.AsyncClient() as http_client:
        records = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", "Cucumber"
        )

    assert [request.url.params.get("offset", "0") for request in requests] == [
        "0", "0", "100", "200"
    ]
    assert len(records) == 205
    assert all(record.commodity == "Cucumber" for record in records)


@respx.mock
async def test_pagination_stops_if_upstream_repeats_page(onion_payload: dict) -> None:
    page = [
        {**onion_payload["records"][0], "market": f"Market {index}"}
        for index in range(100)
    ]
    route = respx.get(URL).mock(
        side_effect=[
            httpx.Response(200, json={"records": []}),
            httpx.Response(200, json={"records": page}),
            httpx.Response(200, json={"records": page}),
        ]
    )
    async with httpx.AsyncClient() as http_client:
        records = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", "Onion"
        )

    assert route.call_count == 3
    assert len(records) == 100


@respx.mock
async def test_bad_price_rows_are_skipped(onion_payload: dict) -> None:
    bad = [
        {**onion_payload["records"][0], "modal_price": "bad"},
        {**onion_payload["records"][0], "modal_price": "NaN"},
        {**onion_payload["records"][0], "min_price": None},
    ]
    respx.get(URL).mock(
        return_value=httpx.Response(
            200, json={"records": onion_payload["records"] + bad}
        )
    )
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(http_client, settings()).fetch_records(
            "Nashik", "Onion"
        )
    assert len(rows) == 4


@respx.mock
async def test_retries_5xx_twice_with_exponential_backoff(onion_payload: dict) -> None:
    attempts: list[httpx.Request] = []
    delays: list[float] = []

    def respond(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(
            503 if len(attempts) < 3 else 200,
            json={"records": []} if len(attempts) < 3 else onion_payload,
        )

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    respx.get(URL).mock(side_effect=respond)
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(
            http_client, settings(), sleep=fake_sleep
        ).fetch_records("Nashik", "Onion")
    assert len(rows) == 4
    assert len(attempts) == 3
    assert delays == [0.25, 0.5]
    assert attempts[0].extensions["timeout"]["read"] == 10.0


@respx.mock
async def test_timeout_is_retried(onion_payload: dict) -> None:
    attempts = 0
    delays: list[float] = []

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json=onion_payload)

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    respx.get(URL).mock(side_effect=respond)
    async with httpx.AsyncClient() as http_client:
        rows = await AgmarknetClient(
            http_client, settings(), sleep=fake_sleep
        ).fetch_records("Nashik", "Onion")
    assert len(rows) == 4
    assert attempts == 2
    assert delays == [0.25]


@respx.mock
async def test_no_arrivals_are_cached_after_fallback() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json={"records": []}))
    async with httpx.AsyncClient() as http_client:
        service = AgmarknetClient(http_client, settings())
        assert await service.fetch_records("Nashik", "Onion") == []
        assert await service.fetch_records("Nashik", "Onion") == []
    assert route.call_count == 2  # filtered once, then district-only once


@respx.mock
async def test_non_retryable_http_error() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(403))
    async with httpx.AsyncClient() as http_client:
        with pytest.raises(AgmarknetError, match="403"):
            await AgmarknetClient(http_client, settings()).fetch_records(
                "Nashik", "Onion"
            )
    assert route.call_count == 1
