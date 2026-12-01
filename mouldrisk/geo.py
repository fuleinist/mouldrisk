"""Open-Meteo geocoding client with 24-hour SQLite cache."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from mouldrisk.store import Store

GEOCODE_TTL_SECONDS = 86400
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
MAX_RESULTS = 5


class GeocodeUnavailableError(RuntimeError):
    """Raised when geocoding fails and no cached response is available."""


def _default_fetcher(url: str, timeout: float = 8.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "mouldrisk/1.0.0 (+https://github.com/fuleinist/mouldrisk)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_geocode_results(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Map Open-Meteo geocoding payload to SPEC.md section 5 format."""
    items = raw.get("results") or []
    results: list[dict[str, Any]] = []
    for item in items[:MAX_RESULTS]:
        if "latitude" not in item or "longitude" not in item:
            continue
        results.append(
            {
                "name": str(item.get("name") or ""),
                "admin1": str(item.get("admin1") or ""),
                "country": str(item.get("country") or ""),
                "countryCode": str(item.get("country_code") or ""),
                "lat": float(item["latitude"]),
                "lon": float(item["longitude"]),
                "timezone": str(item.get("timezone") or "UTC"),
            }
        )
    return results


class GeoClient:
    """Suburb geocoding client backed by Open-Meteo and SQLite cache."""

    def __init__(
        self,
        store: Store,
        fetcher: Callable[[str, float], dict[str, Any]] = _default_fetcher,
        clock: Callable[[], float] = time.time,
        ttl_seconds: int = GEOCODE_TTL_SECONDS,
    ) -> None:
        self.store = store
        self.fetcher = fetcher
        self.clock = clock
        self.ttl_seconds = ttl_seconds

    def search(self, query: str) -> list[dict[str, Any]]:
        """Search up to 5 locations for a suburb or place name."""
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Query must not be empty.")
        key = cleaned.lower()
        now = self.clock()
        cached = self.store.get_geocode_cache(key)
        if cached is not None:
            results, fetched_at = cached
            if max(0.0, now - fetched_at) < self.ttl_seconds:
                return results[:MAX_RESULTS]

        params = urllib.parse.urlencode(
            {"name": cleaned, "count": str(MAX_RESULTS), "language": "en", "format": "json"}
        )
        url = f"{GEOCODE_URL}?{params}"
        try:
            raw = self.fetcher(url, 8.0)
            results = normalize_geocode_results(raw)
            self.store.save_geocode_cache(key, results, fetched_at=now)
            return results
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            logging.warning("Geocode lookup failed for %r: %s", cleaned, exc)
            if cached is not None:
                return cached[0][:MAX_RESULTS]
            raise GeocodeUnavailableError(
                f"Could not reach geocoding service: {exc}"
            ) from exc
