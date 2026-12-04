"""Unit and mutation-killing tests for mouldrisk.spores."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from mouldrisk import model, spores
from mouldrisk.weather import parse_openmeteo_forecast

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openmeteo-melbourne.json"


def _make_hour(
    hour_index: int,
    temp_c: float = 20.0,
    rh: float = 70.0,
    precip_mm: float = 0.0,
    date_prefix: str = "2026-12-02",
) -> dict[str, Any]:
    hh = hour_index % 24
    return {
        "time": f"{date_prefix}T{hh:02d}:00",
        "tempC": temp_c,
        "rh": rh,
        "dewC": temp_c - 4.0,
        "precipMm": precip_mm,
        "windKmh": 8.0,
        "cloudPct": 20.0,
    }


def _load_fixture_hours() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    parsed = parse_openmeteo_forecast(raw)
    return parsed, parsed["hours"]


class TestSpores(unittest.TestCase):
    def test_no_rain_means_no_outdoor_release(self) -> None:
        hours = [
            _make_hour(0, temp_c=22.0, rh=95.0, precip_mm=0.0),
            _make_hour(1, temp_c=22.0, rh=80.0, precip_mm=0.0),
            _make_hour(2, temp_c=22.0, rh=60.0, precip_mm=0.0),
        ]
        self.assertEqual(spores.outdoor_spore_index(hours, 2), 0.0)

    def test_steady_wet_without_drying_stays_low(self) -> None:
        hours = [
            _make_hour(i, temp_c=14.0, rh=95.0, precip_mm=0.3)
            for i in range(24)
        ]
        self.assertLess(spores.outdoor_spore_index(hours, 23), 20.0)

    def test_rain_then_drying_burst_peaks_after_the_shower(self) -> None:
        hours = [
            _make_hour(i, temp_c=20.0, rh=90.0, precip_mm=1.5)
            for i in range(6)
        ]
        hours.append(_make_hour(6, temp_c=21.0, rh=84.0, precip_mm=0.0))
        hours.append(_make_hour(7, temp_c=22.0, rh=68.0, precip_mm=0.0))
        hours.append(_make_hour(8, temp_c=22.0, rh=76.0, precip_mm=0.0))
        hours.append(_make_hour(9, temp_c=22.0, rh=76.0, precip_mm=0.0))

        scores = [spores.outdoor_spore_index(hours, i) for i in range(len(hours))]
        peak_idx = max(range(len(scores)), key=lambda i: scores[i])
        self.assertEqual(peak_idx, 7)
        self.assertGreaterEqual(scores[peak_idx], 55.0)

    def test_cold_suppresses_the_burst(self) -> None:
        hours = [
            _make_hour(i, temp_c=7.0, rh=90.0, precip_mm=1.5)
            for i in range(6)
        ]
        hours.append(_make_hour(6, temp_c=7.0, rh=84.0, precip_mm=0.0))
        hours.append(_make_hour(7, temp_c=7.0, rh=68.0, precip_mm=0.0))
        self.assertLess(spores.outdoor_spore_index(hours, 7), 15.0)

    def test_indoor_zero_reservoir_never_releases(self) -> None:
        self.assertEqual(spores.indoor_spore_index(0.0, 95.0, 60.0, 4.0), 0.0)

    def test_indoor_reservoir_with_still_air_is_low(self) -> None:
        self.assertLessEqual(spores.indoor_spore_index(3.0, 85.0, 85.0, 0.6), 20.0)

    def test_indoor_drying_releases_more_than_still_air(self) -> None:
        flat_val = spores.indoor_spore_index(2.4, 90.0, 90.0, 0.6)
        drying_val = spores.indoor_spore_index(2.4, 90.0, 72.0, 0.6)
        self.assertGreaterEqual(drying_val, 40.0)
        self.assertGreater(drying_val, flat_val)

    def test_indoor_airing_releases_more_than_closed(self) -> None:
        closed_val = spores.indoor_spore_index(2.0, 80.0, 80.0, 0.6)
        open_val = spores.indoor_spore_index(2.0, 80.0, 80.0, 4.0)
        self.assertGreaterEqual(open_val - closed_val, 20.0)

    def test_spore_levels_are_monotone(self) -> None:
        expected = [
            (19.9, "low"),
            (20.0, "moderate"),
            (44.9, "moderate"),
            (45.0, "high"),
            (69.9, "high"),
            (70.0, "severe"),
        ]
        for val, label in expected:
            self.assertEqual(spores.spore_level(val), label)

        rank = {"low": 0, "moderate": 1, "high": 2, "severe": 3}
        prev_rank = -1
        for val in range(0, 101):
            curr_rank = rank[spores.spore_level(float(val))]
            self.assertGreaterEqual(curr_rank, prev_rank)
            prev_rank = curr_rank

    def test_daily_sporecast_returns_seven_days(self) -> None:
        _, hours = _load_fixture_hours()
        rows = [
            {
                "time": h["time"],
                "sporeIndex": spores.outdoor_spore_index(hours, idx),
                "precipMm": h["precipMm"],
            }
            for idx, h in enumerate(hours)
        ]
        days = spores.daily_sporecast(rows, "sporeIndex")
        self.assertEqual(len(days), 7)
        required_keys = {"date", "peakIndex", "peakTime", "meanIndex", "wetMm"}
        for day in days:
            self.assertEqual(set(day.keys()), required_keys)
            self.assertGreaterEqual(day["peakIndex"], 0.0)
            self.assertLessEqual(day["peakIndex"], 100.0)
            self.assertGreaterEqual(day["meanIndex"], 0.0)
            self.assertLessEqual(day["meanIndex"], 100.0)

    def test_build_plan_carries_the_sporecast(self) -> None:
        parsed, hours = _load_fixture_hours()
        forecast = {
            "source": "Open-Meteo",
            "fetchedAt": "2026-12-02T05:40:00+11:00",
            "timezone": parsed["timezone"],
            "stale": False,
            "sample": False,
            "ageHours": 0.0,
            "hours": hours,
        }
        plan = model.build_plan(
            model.default_profile(),
            forecast,
            generated_at="2026-12-02T05:41:00+11:00",
        )
        self.assertIn("sporecast", plan)
        sc = plan["sporecast"]
        self.assertEqual(len(sc["outdoor"]["days"]), 7)
        self.assertEqual(len(sc["rooms"]), 3)
        peaks = [r["peakIndex"] for r in sc["rooms"]]
        self.assertEqual(peaks, sorted(peaks, reverse=True))
        self.assertTrue(sc["note"])
        forecast_dates = {h["time"][:10] for h in hours}
        self.assertTrue(
            any(sc["peak"]["time"].startswith(d) for d in forecast_dates)
        )

    def test_room_hourly_rows_carry_ach(self) -> None:
        day_hours = [_make_hour(i, temp_c=16.0, rh=70.0) for i in range(24)]
        profile = model.default_profile()
        bedroom = profile["rooms"][0]
        sim = model.simulate_room(bedroom, day_hours, profile["household"])
        for row in sim["hours"]:
            self.assertIn("ach", row)
        self.assertEqual(sim["hours"][3]["ach"], 0.6)
        # Default 07:00 airing is 20 minutes -> time-weighted effective ACH = 1.73
        self.assertEqual(sim["hours"][7]["ach"], 1.73)
        self.assertGreater(sim["hours"][7]["ach"], 0.6)

        full_hour_room = dict(bedroom, airings=[{"start": "07:00", "minutes": 60}])
        sim_full = model.simulate_room(full_hour_room, day_hours, profile["household"])
        self.assertEqual(sim_full["hours"][7]["ach"], 4.0)
        self.assertEqual(sim_full["hours"][3]["ach"], 0.6)


if __name__ == "__main__":
    unittest.main()
