"""Offline unit tests for mouldrisk.weather and mouldrisk.geo."""

from __future__ import annotations

import json
import unittest
from datetime import timezone
from pathlib import Path

from mouldrisk.geo import GeoClient, GeocodeUnavailableError
from mouldrisk.store import Store
from mouldrisk.weather import (
    SAMPLE_SOURCE,
    ForecastUnavailableError,
    WeatherClient,
    parse_openmeteo_forecast,
    resolve_tz,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openmeteo-melbourne.json"


class TestWeatherAndGeo(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")
        self.raw_fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.store.close()

    def test_parse_fixture_matches_spec_observed_ranges(self) -> None:
        parsed = parse_openmeteo_forecast(self.raw_fixture)
        self.assertEqual(parsed["timezone"], "Australia/Melbourne")
        self.assertEqual(len(parsed["hours"]), 168)
        temps = [h["tempC"] for h in parsed["hours"]]
        dews = [h["dewC"] for h in parsed["hours"]]
        self.assertAlmostEqual(min(temps), 11.3, places=1)
        self.assertAlmostEqual(max(temps), 34.2, places=1)
        self.assertAlmostEqual(min(dews), 2.8, places=1)
        self.assertAlmostEqual(max(dews), 18.1, places=1)

    def test_weather_cache_hit_and_stale_fallback(self) -> None:
        calls = {"count": 0}
        now = {"t": 1_764_600_000.0}

        def ok_fetcher(_url: str, _timeout: float) -> dict:
            calls["count"] += 1
            return self.raw_fixture

        client = WeatherClient(
            self.store,
            fetcher=ok_fetcher,
            clock=lambda: now["t"],
            ttl_seconds=3600,
        )
        first = client.get_forecast(-37.91, 144.75)
        self.assertEqual(calls["count"], 1)
        self.assertFalse(first["stale"])
        self.assertFalse(first["sample"])
        self.assertEqual(len(first["hours"]), 168)

        # Within 60 minutes -> served from cache without calling fetcher
        now["t"] += 1200.0
        second = client.get_forecast(-37.91, 144.75)
        self.assertEqual(calls["count"], 1)
        self.assertFalse(second["stale"])
        self.assertAlmostEqual(second["ageHours"], 0.33, delta=0.05)

        # After 60 minutes with failing network -> serves stale cache
        now["t"] += 7200.0

        def fail_fetcher(_url: str, _timeout: float) -> dict:
            raise OSError("network offline")

        client.fetcher = fail_fetcher
        stale = client.get_forecast(-37.91, 144.75)
        self.assertTrue(stale["stale"])
        self.assertFalse(stale["sample"])
        self.assertGreater(stale["ageHours"], 2.0)

    def test_weather_offline_sample_mode(self) -> None:
        def fail_fetcher(_url: str, _timeout: float) -> dict:
            raise OSError("no internet")

        client = WeatherClient(
            self.store,
            fetcher=fail_fetcher,
            allow_sample_fallback=True,
            fixture_path=FIXTURE,
        )
        res = client.get_forecast(-37.91, 144.75)
        self.assertTrue(res["sample"])
        self.assertTrue(res["stale"])
        self.assertEqual(res["source"], SAMPLE_SOURCE)
        self.assertEqual(len(res["hours"]), 168)

    def test_weather_raises_unavailable_when_sample_disabled(self) -> None:
        def fail_fetcher(_url: str, _timeout: float) -> dict:
            raise OSError("no internet")

        client = WeatherClient(
            self.store,
            fetcher=fail_fetcher,
            allow_sample_fallback=False,
        )
        with self.assertRaises(ForecastUnavailableError):
            client.get_forecast(-37.91, 144.75)

    def test_resolve_tz_fallback_to_utc(self) -> None:
        with self.assertLogs(level="WARNING"):
            tz = resolve_tz("Mars/Olympus_Mons")
        self.assertEqual(tz, timezone.utc)

    def test_geo_search_caches_and_limits_results(self) -> None:
        calls = {"count": 0}
        sample_geo = {
            "results": [
                {
                    "name": f"Place {i}",
                    "admin1": "Victoria",
                    "country": "Australia",
                    "country_code": "AU",
                    "latitude": -37.9 - i * 0.01,
                    "longitude": 144.75,
                    "timezone": "Australia/Melbourne",
                }
                for i in range(8)
            ]
        }

        def fetcher(_url: str, _timeout: float) -> dict:
            calls["count"] += 1
            return sample_geo

        client = GeoClient(self.store, fetcher=fetcher)
        first = client.search("Point Cook")
        self.assertEqual(len(first), 5)
        self.assertEqual(calls["count"], 1)

        second = client.search("  point cook ")
        self.assertEqual(len(second), 5)
        self.assertEqual(calls["count"], 1)

        with self.assertRaises(ValueError):
            client.search("   ")

    def test_geo_unavailable_without_cache(self) -> None:
        def fail_fetcher(_url: str, _timeout: float) -> dict:
            raise OSError("offline")

        client = GeoClient(self.store, fetcher=fail_fetcher)
        with self.assertRaises(GeocodeUnavailableError):
            client.search("Melbourne")


if __name__ == "__main__":
    unittest.main()
