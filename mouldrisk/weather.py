"""Open-Meteo forecast client with SQLite caching and offline sample mode."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mouldrisk.store import Store

FORECAST_TTL_SECONDS = 3600
SAMPLE_SOURCE = "Recorded Open-Meteo sample, Melbourne, 2026-12-02"
SAMPLE_FETCHED_ISO = "2026-12-02T00:00:00+11:00"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
FIXTURE_PATH = (
    Path(__file__).resolve().parent.parent
    / "tests"
    / "fixtures"
    / "openmeteo-melbourne.json"
)


class ForecastUnavailableError(RuntimeError):
    """Raised when live weather cannot be fetched and no fallback is available."""


def resolve_tz(tz_name: str | None) -> timezone | ZoneInfo:
    """Resolve an IANA timezone name via zoneinfo, falling back to UTC."""
    if not tz_name:
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        logging.warning("Unknown timezone %r; falling back to UTC", tz_name)
        return timezone.utc


def now_iso(tz_name: str | None = None, now_epoch: float | None = None) -> str:
    """Return an ISO-8601 timestamp string in the requested timezone."""
    tz = resolve_tz(tz_name)
    ts = time.time() if now_epoch is None else now_epoch
    return datetime.fromtimestamp(ts, tz=tz).isoformat(timespec="seconds")


def parse_openmeteo_forecast(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an Open-Meteo hourly JSON payload into 168 hourly rows."""
    hourly = raw.get("hourly") or {}
    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    rhs = hourly.get("relative_humidity_2m") or []
    dews = hourly.get("dew_point_2m") or []
    precips = hourly.get("precipitation") or []
    winds = hourly.get("wind_speed_10m") or []
    clouds = hourly.get("cloud_cover") or []

    count = min(
        168,
        len(times),
        len(temps),
        len(rhs),
        len(dews),
        len(precips),
        len(winds),
        len(clouds),
    )
    if count < 168:
        raise ValueError(f"Expected 168 hourly rows, got {count}")

    hours: list[dict[str, Any]] = []
    for i in range(168):
        hours.append(
            {
                "time": str(times[i]),
                "tempC": round(float(temps[i]), 1),
                "rh": round(float(rhs[i]), 1),
                "dewC": round(float(dews[i]), 1),
                "precipMm": round(float(precips[i]), 2),
                "windKmh": round(float(winds[i]), 1),
                "cloudPct": round(float(clouds[i]), 1),
            }
        )

    return {
        "timezone": str(raw.get("timezone") or "UTC"),
        "hours": hours,
    }


def load_sample_forecast(
    fixture_path: Path = FIXTURE_PATH,
    now_epoch: float | None = None,
) -> dict[str, Any]:
    """Load the recorded Melbourne Open-Meteo fixture for honest offline mode."""
    if not fixture_path.exists():
        raise ForecastUnavailableError("Offline sample fixture is missing.")
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    parsed = parse_openmeteo_forecast(raw)
    sample_dt = datetime.fromisoformat(SAMPLE_FETCHED_ISO)
    now_ts = time.time() if now_epoch is None else now_epoch
    age_h = max(0.0, (now_ts - sample_dt.timestamp()) / 3600.0)
    return {
        "source": SAMPLE_SOURCE,
        "fetchedAt": SAMPLE_FETCHED_ISO,
        "timezone": parsed["timezone"],
        "stale": True,
        "sample": True,
        "ageHours": round(age_h, 2),
        "hours": parsed["hours"],
    }


def _default_fetcher(url: str, timeout: float = 8.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "mouldrisk/1.0.0 (+https://github.com/fuleinist/mouldrisk)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class WeatherClient:
    """Fetches and caches 7-day Open-Meteo forecasts."""

    def __init__(
        self,
        store: Store,
        fetcher: Callable[[str, float], dict[str, Any]] = _default_fetcher,
        clock: Callable[[], float] = time.time,
        ttl_seconds: int = FORECAST_TTL_SECONDS,
        allow_sample_fallback: bool = True,
        fixture_path: Path = FIXTURE_PATH,
    ) -> None:
        self.store = store
        self.fetcher = fetcher
        self.clock = clock
        self.ttl_seconds = ttl_seconds
        self.allow_sample_fallback = allow_sample_fallback
        self.fixture_path = fixture_path

    def get_forecast(self, lat: float, lon: float) -> dict[str, Any]:
        """Return a 168-hour forecast, using cache, stale cache, or offline sample."""
        cache_key = f"{lat:.2f},{lon:.2f}"
        now = self.clock()
        cached = self.store.get_forecast_cache(cache_key)

        if cached is not None:
            payload, fetched_at, fetched_iso = cached
            age_s = max(0.0, now - fetched_at)
            if age_s < self.ttl_seconds:
                return {
                    "source": "Open-Meteo",
                    "fetchedAt": fetched_iso,
                    "timezone": payload["timezone"],
                    "stale": False,
                    "sample": False,
                    "ageHours": round(age_s / 3600.0, 2),
                    "hours": payload["hours"],
                }

        params = urllib.parse.urlencode(
            {
                "latitude": f"{lat:.4f}",
                "longitude": f"{lon:.4f}",
                "hourly": ",".join(
                    [
                        "temperature_2m",
                        "relative_humidity_2m",
                        "dew_point_2m",
                        "precipitation",
                        "wind_speed_10m",
                        "surface_pressure",
                        "cloud_cover",
                    ]
                ),
                "forecast_days": "7",
                "timezone": "auto",
            }
        )
        url = f"{OPEN_METEO_URL}?{params}"

        try:
            raw = self.fetcher(url, 8.0)
            parsed = parse_openmeteo_forecast(raw)
            fetched_iso = now_iso(parsed["timezone"], now_epoch=now)
            self.store.save_forecast_cache(cache_key, parsed, fetched_iso, fetched_at=now)
            return {
                "source": "Open-Meteo",
                "fetchedAt": fetched_iso,
                "timezone": parsed["timezone"],
                "stale": False,
                "sample": False,
                "ageHours": 0.0,
                "hours": parsed["hours"],
            }
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            logging.warning("Live forecast fetch failed: %s", exc)
            if cached is not None:
                payload, fetched_at, fetched_iso = cached
                age_s = max(0.0, now - fetched_at)
                return {
                    "source": "Open-Meteo",
                    "fetchedAt": fetched_iso,
                    "timezone": payload["timezone"],
                    "stale": True,
                    "sample": False,
                    "ageHours": round(age_s / 3600.0, 2),
                    "hours": payload["hours"],
                }
            if self.allow_sample_fallback and self.fixture_path.exists():
                return load_sample_forecast(self.fixture_path, now_epoch=now)
            raise ForecastUnavailableError(
                f"Could not fetch live weather forecast: {exc}"
            ) from exc
