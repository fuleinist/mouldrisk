"""Unit tests for mouldrisk.model (SPEC sections 3.2–3.8)."""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from mouldrisk import model
from mouldrisk.weather import parse_openmeteo_forecast

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openmeteo-melbourne.json"


def _make_day_hours(
    temp_c: float,
    rh: float,
    precip_mm: float = 0.0,
    date_prefix: str = "2026-12-02",
) -> list[dict]:
    return [
        {
            "time": f"{date_prefix}T{hh:02d}:00",
            "tempC": temp_c,
            "rh": rh,
            "dewC": temp_c - 4.0,
            "precipMm": precip_mm,
            "windKmh": 8.0,
            "cloudPct": 20.0,
        }
        for hh in range(24)
    ]


class TestModel(unittest.TestCase):
    def test_room_volume_and_moisture_balance(self) -> None:
        vol = model.room_volume(12.0)
        self.assertAlmostEqual(vol, 28.8, places=4)
        c_eq = model.equilibrium_ah(8.0, 60.0, 0.6, vol)
        self.assertAlmostEqual(c_eq, 8.0 + 60.0 / (0.6 * 28.8), places=6)
        c_next = model.step_indoor_ah(10.0, 8.0, 60.0, 0.6, vol)
        expected = c_eq + (10.0 - c_eq) * math.exp(-0.6)
        self.assertAlmostEqual(c_next, expected, places=6)

    def test_surface_temp_by_construction(self) -> None:
        self.assertAlmostEqual(model.surface_temp(20.0, 10.0, "well"), 18.8, places=4)
        self.assertAlmostEqual(model.surface_temp(20.0, 10.0, "typical"), 18.0, places=4)
        self.assertAlmostEqual(model.surface_temp(20.0, 10.0, "poor"), 17.0, places=4)

    def test_rh_crit_and_temp_factor(self) -> None:
        self.assertAlmostEqual(model.rh_crit(20.0), 80.0, places=4)
        self.assertAlmostEqual(model.rh_crit(25.0), 80.0, places=4)
        self.assertAlmostEqual(model.rh_crit(10.0), 86.0, places=4)
        self.assertAlmostEqual(model.rh_crit(-10.0), 95.0, places=4)

        self.assertEqual(model.temp_factor(0.5), 0.0)
        self.assertEqual(model.temp_factor(41.0), 0.0)
        self.assertEqual(model.temp_factor(18.0), 1.0)
        self.assertAlmostEqual(model.temp_factor(6.5), 0.5, places=4)
        self.assertAlmostEqual(model.temp_factor(35.0), 0.5, places=4)

    def test_mould_index_rises_only_above_critical_curve(self) -> None:
        # At 20 °C, RH_crit = 80.0%, so growth starts strictly above 82.0%.
        m = 0.0
        for _ in range(24):
            m = model.step_mould_index(m, 81.5, 20.0)
        self.assertEqual(m, 0.0)

        # Just above RH_crit + 2 -> rises above 0
        m_high = model.step_mould_index(0.0, 88.0, 20.0)
        self.assertGreater(m_high, 0.0)
        self.assertLessEqual(m_high, 0.08)

        # Below 75% -> decays by 0.005 per hour
        m_decayed = model.step_mould_index(1.0, 65.0, 20.0)
        self.assertAlmostEqual(m_decayed, 0.995, places=6)

        # Clamped at [0, 6]
        self.assertEqual(model.step_mould_index(0.0, 50.0, 20.0), 0.0)
        self.assertEqual(model.step_mould_index(6.0, 100.0, 20.0), 6.0)

    def test_risk_level_classification(self) -> None:
        self.assertEqual(model.risk_level(3.0, 0, 70.0), "severe")
        self.assertEqual(model.risk_level(0.5, 40, 70.0), "severe")
        self.assertEqual(model.risk_level(2.1, 5, 80.0), "high")
        self.assertEqual(model.risk_level(0.5, 20, 80.0), "high")
        self.assertEqual(model.risk_level(0.5, 2, 95.0), "high")
        self.assertEqual(model.risk_level(1.2, 0, 80.0), "moderate")
        self.assertEqual(model.risk_level(0.2, 8, 80.0), "moderate")
        self.assertEqual(model.risk_level(0.2, 0, 88.5), "moderate")
        self.assertEqual(model.risk_level(0.1, 0, 76.0), "low")

    def test_outdoor_drying_score(self) -> None:
        self.assertAlmostEqual(model.outdoor_drying_score(3.0, 0.0), 1.0, places=4)
        self.assertAlmostEqual(model.outdoor_drying_score(5.0, 0.0), 0.6, places=4)
        self.assertAlmostEqual(model.outdoor_drying_score(5.0, 1.0), 0.3, places=4)
        self.assertEqual(model.outdoor_drying_score(5.0, 2.5), 0.0)
        self.assertEqual(model.outdoor_drying_score(9.0, 0.0), 0.0)

    def test_action_dry_outdoor_night_selects_ventilate(self) -> None:
        room = model.default_profile()["rooms"][0]
        # Dry cool outdoor air (~4.7 g/m³) vs humid indoor air (12.0 g/m³)
        dry_hours = _make_day_hours(temp_c=10.0, rh=50.0, precip_mm=0.0)
        indoor_ahs = [12.0] * 24
        action = model.choose_day_action(
            room=room,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=5,
            day_peak_rh=98.0,
        )
        self.assertEqual(action["type"], "ventilate")
        self.assertIn("Open windows wide", action["label"])

    def test_action_wet_outdoor_day_selects_dehumidify(self) -> None:
        room = model.default_profile()["rooms"][0]
        # Warm humid rainy outdoor air (~16.4 g/m³) vs indoor air (11.5 g/m³)
        wet_hours = _make_day_hours(temp_c=20.0, rh=95.0, precip_mm=3.0)
        indoor_ahs = [11.5] * 24
        action = model.choose_day_action(
            room=room,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=wet_hours,
            all_hours=wet_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=6,
            day_peak_rh=99.0,
        )
        self.assertEqual(action["type"], "dehumidify")
        self.assertIn("Keep the window closed", action["label"])

    def test_action_laundry_out_heat_extract_none(self) -> None:
        dry_hours = _make_day_hours(temp_c=12.0, rh=40.0, precip_mm=0.0)
        indoor_ahs = [10.0] * 24

        bedroom = model.default_profile()["rooms"][0]
        act_laundry = model.choose_day_action(
            room=bedroom,
            laundry_in_room=True,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=4,
            day_peak_rh=95.0,
        )
        self.assertEqual(act_laundry["type"], "laundry-out")

        act_heat = model.choose_day_action(
            room=bedroom,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=0,
            day_peak_rh=87.0,
        )
        self.assertEqual(act_heat["type"], "heat")

        bathroom = model.default_profile()["rooms"][1]
        act_extract = model.choose_day_action(
            room=bathroom,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=0,
            day_peak_rh=78.0,
        )
        self.assertEqual(act_extract["type"], "extract")

        living = model.default_profile()["rooms"][2]
        act_none = model.choose_day_action(
            room=living,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=0,
            day_peak_rh=72.0,
        )
        self.assertEqual(act_none["type"], "none")

    def test_airing_window_picks_best_block_or_none(self) -> None:
        wet_hours = _make_day_hours(temp_c=22.0, rh=90.0, precip_mm=2.0)
        self.assertIsNone(model.find_best_airing_window(wet_hours, [10.0] * 24))

        mixed = _make_day_hours(temp_c=18.0, rh=85.0, precip_mm=0.0)
        mixed[19]["tempC"], mixed[19]["rh"] = 12.0, 45.0
        mixed[20]["tempC"], mixed[20]["rh"] = 12.0, 45.0
        best = model.find_best_airing_window(mixed, [12.0] * 24)
        self.assertIsNotNone(best)
        assert best is not None
        self.assertEqual(best["start"], "2026-12-02T19:00")
        self.assertEqual(best["end"], "2026-12-02T21:00")
        self.assertGreater(best["dropAh"], 5.0)

    def test_confidence_levels(self) -> None:
        self.assertEqual(model.room_confidence({"measuredSurfaceC": 14.5}), ("high", 0.25))
        self.assertEqual(
            model.room_confidence({"measuredSurfaceC": None, "measuredTemp": True}),
            ("medium", 0.50),
        )
        self.assertEqual(
            model.room_confidence({"measuredSurfaceC": None, "measuredTemp": False}),
            ("low", 1.00),
        )

    def test_full_plan_against_melbourne_fixture(self) -> None:
        raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
        parsed = parse_openmeteo_forecast(raw)
        forecast = {
            "source": "Open-Meteo",
            "fetchedAt": "2026-12-02T05:40:00+11:00",
            "timezone": parsed["timezone"],
            "stale": False,
            "sample": False,
            "ageHours": 0.0,
            "hours": parsed["hours"],
        }
        plan = model.build_plan(
            model.default_profile(),
            forecast,
            generated_at="2026-12-02T05:41:00+11:00",
        )
        self.assertIsNotNone(plan["hero"])
        self.assertEqual(len(plan["rooms"]), 3)
        for room in plan["rooms"]:
            self.assertEqual(len(room["hours"]), 168)
            self.assertEqual(len(room["days"]), 7)
        # Rooms sorted highest risk first
        self.assertEqual(plan["rooms"][0]["id"], plan["hero"]["roomId"])
        self.assertEqual(plan["rooms"][-1]["id"], "living")
        self.assertEqual(plan["rooms"][-1]["level"], "low")
        self.assertNotEqual(plan["hero"]["level"], "low")


if __name__ == "__main__":
    unittest.main()
