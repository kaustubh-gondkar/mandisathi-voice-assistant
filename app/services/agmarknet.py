"""Async, injectable Agmarknet client with retries, normalization and caching."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from cachetools import TTLCache
from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import AgmarknetError
from app.models.schemas import MandiRecord
from app.services.normalizer import commodity_matches, normalize_commodity, normalize_district


_PAGE_SIZE = 100


class AgmarknetClient:
    """Call the data.gov.in Agmarknet resource through an injected HTTP client.

    The caller owns and closes ``http_client``; no networking occurs at import time.
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        settings: Settings | None = None,
        *,
        cache: TTLCache[tuple[str, str], tuple[MandiRecord, ...]] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.http_client = http_client
        self.settings = settings or Settings()
        self.cache = (
            cache
            if cache is not None
            else TTLCache(
                maxsize=self.settings.agmarknet_cache_size,
                ttl=self.settings.agmarknet_cache_ttl_seconds,
            )
        )
        self.sleep = sleep
        self.cache_hits = 0
        self.cache_misses = 0

    async def _fetch(
        self, district: str, commodity: str | None, *, offset: int = 0
    ) -> list[Any]:
        params: dict[str, str | int] = {
            "format": "json",
            "limit": _PAGE_SIZE,
            "filters[district]": district,
        }
        if offset:
            params["offset"] = offset
        if self.settings.agmarknet_api_key:
            params["api-key"] = self.settings.agmarknet_api_key
        if commodity is not None:
            params["filters[commodity]"] = commodity

        for attempt in range(3):  # initial request plus at most two retries
            try:
                headers = {
                    "accept": "application/json",
                    "User-Agent": "PostmanRuntime/7.43.0",
                }
                response = await self.http_client.get(
                    self.settings.agmarknet_url,
                    params=params,
                    headers=headers,
                    timeout=self.settings.agmarknet_timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or not isinstance(
                    payload.get("records"), list
                ):
                    raise AgmarknetError("Agmarknet response has no records list")
                return payload["records"]
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code < 500 or attempt == 2:
                    raise AgmarknetError(
                        f"Agmarknet returned HTTP {exc.response.status_code}"
                    ) from exc
            except httpx.TimeoutException as exc:
                if attempt == 2:
                    raise AgmarknetError(
                        "Agmarknet timed out after three attempts"
                    ) from exc
            except httpx.RequestError as exc:
                raise AgmarknetError("Agmarknet could not be reached") from exc
            except ValueError as exc:
                raise AgmarknetError("Agmarknet returned invalid JSON") from exc
            await self.sleep(0.25 * 2**attempt)
        raise AssertionError("Unreachable: request loop always returns or raises")

    @staticmethod
    def _normalize_rows(
        rows: list[Any], district: str, commodity: str
    ) -> list[MandiRecord]:
        result: list[MandiRecord] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                record = MandiRecord.model_validate(row)
            except ValidationError:
                continue  # malformed prices and incomplete rows must not break the batch
            record.district = normalize_district(record.district)
            if (
                record.district.casefold() == district.casefold()
                and commodity_matches(record.commodity, commodity)
            ):
                # Keep downstream pricing comparisons on the requested canonical label,
                # even when Agmarknet used a typo or a parenthetical local name.
                record.commodity = commodity
                result.append(record)
        return result

    async def _fetch_district_records(self, district: str) -> list[Any]:
        """Fetch every district page; data.gov.in may return 200+ rows per day."""
        rows: list[Any] = []
        previous_page: list[Any] | None = None
        offset = 0
        while True:
            page = await self._fetch(district, None, offset=offset)
            if page == previous_page:
                # Avoid an unbounded loop if the upstream ignores the offset.
                return rows
            rows.extend(page)
            if len(page) < _PAGE_SIZE:
                return rows
            previous_page = page
            offset += _PAGE_SIZE

    def cache_stats(self) -> dict[str, int | float]:
        """Expose current TTL cache capacity and request counters."""
        return {
            "size": len(self.cache),
            "max_size": self.cache.maxsize,
            "ttl_seconds": self.cache.ttl,
            "hits": self.cache_hits,
            "misses": self.cache_misses,
        }

    async def fetch_records(self, district: str, commodity: str) -> list[MandiRecord]:
        """Fetch matching rows; retry district-only if a filtered query has none."""
        district = normalize_district(district)
        commodity = normalize_commodity(commodity)
        key = (district.casefold(), commodity.casefold())
        if key in self.cache:
            self.cache_hits += 1
            return list(self.cache[key])

        self.cache_misses += 1
        rows = await self._fetch(district, commodity)
        records = self._normalize_rows(rows, district, commodity)
        if not records:
            records = self._normalize_rows(
                await self._fetch_district_records(district), district, commodity
            )
        self.cache[key] = tuple(records)
        return list(records)
