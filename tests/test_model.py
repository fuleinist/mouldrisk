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

        # Just above RH_crit + 2 -> rises above 0 with revised rate (coeff 0.02, cap 0.06)
        m_high = model.step_mould_index(0.0, 88.0, 20.0)
        self.assertAlmostEqual(m_high, 0.016, places=6)
        self.assertLessEqual(m_high, 0.06)

        # Calibration check: 100% RH at 20 °C rises ~0.96/day (<= 1.0/day)
        m_day = 0.0
        for _ in range(24):
            m_day = model.step_mould_index(m_day, 100.0, 20.0)
        self.assertAlmostEqual(m_day, 0.96, places=6)
        self.assertLessEqual(m_day, 1.0)

        # Hourly rate cap at 0.06
        self.assertAlmostEqual(model.step_mould_index(0.0, 120.0, 20.0), 0.06, places=6)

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
        self.assertEqual(model.risk_level(0.5, 8, 95.0), "high")
        self.assertEqual(model.risk_level(1.2, 0, 80.0), "moderate")
        self.assertEqual(model.risk_level(0.2, 8, 80.0), "moderate")
        self.assertEqual(model.risk_level(0.2, 2, 90.0), "moderate")
        self.assertEqual(model.risk_level(0.1, 0, 76.0), "low")

    def test_risk_level_dry_room_single_high_rh_stays_low(self) -> None:
        # 0 condensation hours and M_end < 1.0 must stay low even if peak RH spikes.
        self.assertEqual(model.risk_level(0.12, 0, 96.0), "low")
        self.assertEqual(model.risk_level(0.12, 1, 96.0), "low")
        # 7 condensation hours with 96% RH is moderate (needs >= 8 for high).
        self.assertEqual(model.risk_level(0.5, 7, 96.0), "moderate")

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
            day_cond_hours=2,
            day_peak_rh=95.0,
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

    def test_bathroom_extractor_off_with_condensation_gets_extract(self) -> None:
        bathroom = model.default_profile()["rooms"][1]
        dry_hours = _make_day_hours(temp_c=10.0, rh=50.0, precip_mm=0.0)
        indoor_ahs = [12.0] * 24

        action = model.choose_day_action(
            room=bathroom,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=3,
            day_peak_rh=98.0,
        )
        self.assertEqual(action["type"], "extract")
        self.assertEqual(
            action["label"],
            "Run the extractor for 20 minutes after each shower.",
        )
        self.assertEqual(
            action["detail"],
            "No extractor? Open the window wide for 20 minutes.",
        )

        # Without condensation hours, the bathroom extract rule does not fire.
        dry_bath_action = model.choose_day_action(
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
        self.assertEqual(dry_bath_action["type"], "none")

        # With extractor on, a condensing bathroom falls through to ventilate.
        bathroom_with_fan = dict(bathroom, extractor=True)
        fan_action = model.choose_day_action(
            room=bathroom_with_fan,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=3,
            day_peak_rh=98.0,
        )
        self.assertEqual(fan_action["type"], "ventilate")

    def test_bedroom_with_same_conditions_gets_ventilate(self) -> None:
        bedroom = dict(model.default_profile()["rooms"][0], extractor=False)
        dry_hours = _make_day_hours(temp_c=10.0, rh=50.0, precip_mm=0.0)
        indoor_ahs = [12.0] * 24

        action = model.choose_day_action(
            room=bedroom,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=dry_hours,
            all_hours=dry_hours,
            day_start_idx=0,
            day_indoor_ahs=indoor_ahs,
            day_cond_hours=3,
            day_peak_rh=98.0,
        )
        self.assertEqual(action["type"], "ventilate")
        self.assertIn("Open windows wide", action["label"])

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
        self.assertIn("airingWindow", plan)
        self.assertNotIn("tonight", plan)
        self.assertEqual(len(plan["rooms"]), 3)
        for room in plan["rooms"]:
            self.assertEqual(len(room["hours"]), 168)
            self.assertEqual(len(room["days"]), 7)
            if room["level"] in ("high", "severe"):
                self.assertNotEqual(room["action"]["type"], "none")
        # Rooms sorted highest risk first
        self.assertEqual(plan["rooms"][0]["id"], plan["hero"]["roomId"])
        self.assertEqual(plan["rooms"][-1]["id"], "living")
        self.assertEqual(plan["rooms"][-1]["level"], "low")
        self.assertNotEqual(plan["hero"]["level"], "low")
        # Not all three rooms share the same risk level
        self.assertGreater(len({r["level"] for r in plan["rooms"]}), 1)

    def test_airing_window_from_noon_never_in_past(self) -> None:
        raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
        parsed = parse_openmeteo_forecast(raw)
        forecast = {
            "source": "Open-Meteo",
            "fetchedAt": "2026-12-02T12:00:00+11:00",
            "timezone": parsed["timezone"],
            "stale": False,
            "sample": False,
            "ageHours": 0.0,
            "hours": parsed["hours"],
        }
        profile = model.default_profile()
        now_iso = "2026-12-02T12:00:00+11:00"
        now_idx = model.current_hour_index(parsed["hours"], now_iso)
        self.assertEqual(now_idx, 12)

        plan = model.build_plan(profile, forecast, generated_at=now_iso, current_hour_idx=now_idx)
        self.assertIsNotNone(plan["airingWindow"])
        assert plan["airingWindow"] is not None
        self.assertGreaterEqual(plan["airingWindow"]["start"], "2026-12-02T12:00")
        self.assertLess(plan["airingWindow"]["start"], "2026-12-03T12:00")
        self.assertGreater(plan["airingWindow"]["dropAh"], 0.0)

        # Verify every room's individual airing window also starts >= 12:00
        for room in profile["rooms"]:
            sim = model.simulate_room(
                room, parsed["hours"], profile["household"], current_hour_idx=now_idx
            )
            if sim["airingWindow"] is not None:
                self.assertGreaterEqual(sim["airingWindow"]["start"], "2026-12-02T12:00")
                self.assertGreater(sim["airingWindow"]["dropAh"], 0.0)

    def test_airing_window_skips_better_past_block(self) -> None:
        two_days = _make_day_hours(18.0, 80.0, date_prefix="2026-12-02") + _make_day_hours(
            18.0, 80.0, date_prefix="2026-12-03"
        )
        # Hour 05:00-07:00 is extremely dry (in the past once now = 12:00)
        two_days[5]["tempC"], two_days[5]["rh"] = 5.0, 30.0
        two_days[6]["tempC"], two_days[6]["rh"] = 5.0, 30.0
        # Tomorrow 04:00-06:00 (idx 28, 29) is dry and within 24h horizon from 12:00
        two_days[28]["tempC"], two_days[28]["rh"] = 10.0, 40.0
        two_days[29]["tempC"], two_days[29]["rh"] = 10.0, 40.0

        best = model.find_best_airing_window(two_days, [12.0] * 48, start_idx=12, horizon=24)
        self.assertIsNotNone(best)
        assert best is not None
        self.assertEqual(best["start"], "2026-12-03T04:00")
        self.assertEqual(best["end"], "2026-12-03T06:00")
        self.assertGreater(best["dropAh"], 0.0)

    def test_ventilate_action_mentions_tomorrow_or_weekday(self) -> None:
        room = model.default_profile()["rooms"][0]
        day_hours = _make_day_hours(10.0, 45.0, date_prefix="2026-12-02")
        tomorrow_win = {
            "start": "2026-12-03T05:00",
            "end": "2026-12-03T07:00",
            "outdoorAh": 5.0,
            "indoorAh": 11.0,
            "dropAh": 6.0,
            "rainMm": 0.0,
            "score": 6.0,
        }
        act_tomorrow = model.choose_day_action(
            room=room,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=day_hours,
            all_hours=day_hours,
            day_start_idx=0,
            day_indoor_ahs=[11.0] * 24,
            day_cond_hours=3,
            day_peak_rh=96.0,
            airing_window=tomorrow_win,
            today_date="2026-12-02",
        )
        self.assertEqual(act_tomorrow["type"], "ventilate")
        self.assertIn("tomorrow", act_tomorrow["label"])
        self.assertIn("05:00", act_tomorrow["label"])

        later_win = dict(tomorrow_win, start="2026-12-04T05:00", end="2026-12-04T07:00")
        act_weekday = model.choose_day_action(
            room=room,
            laundry_in_room=False,
            showers_enabled=True,
            day_hours=day_hours,
            all_hours=day_hours,
            day_start_idx=0,
            day_indoor_ahs=[11.0] * 24,
            day_cond_hours=3,
            day_peak_rh=96.0,
            airing_window=later_win,
            today_date="2026-12-02",
        )
        self.assertEqual(act_weekday["type"], "ventilate")
        self.assertIn("Fri", act_weekday["label"])

    def test_high_and_severe_rooms_never_get_none_action(self) -> None:
        # Warm room with high startIndex so 7-day level stays high/severe despite 0 condensation
        # (168 dry hours decay M by 168 * 0.005 = 0.84, so start 3.0 -> 2.16 high, 4.0 -> 3.16 severe).
        dry_hours = _make_day_hours(12.0, 45.0) * 7
        wet_hours = _make_day_hours(22.0, 95.0, precip_mm=2.0) * 7
        for start_idx, expected_level in ((3.0, "high"), (4.0, "severe")):
            warm_room = {
                "id": "warm",
                "name": "Warm room",
                "type": "living",
                "construction": "well",
                "areaM2": 24.0,
                "tempC": 22.0,
                "airings": [{"start": "07:00", "minutes": 20}],
                "achOpen": 4.0,
                "achClosed": 0.6,
                "startIndex": start_idx,
                "measuredTemp": False,
                "measuredSurfaceC": None,
                "extractor": True,
            }
            # Direct action rule check with 0 condensation hours
            act_dry = model.choose_day_action(
                room=warm_room,
                laundry_in_room=False,
                showers_enabled=True,
                day_hours=dry_hours[:24],
                all_hours=dry_hours,
                day_start_idx=0,
                day_indoor_ahs=[10.0] * 24,
                day_cond_hours=0,
                day_peak_rh=70.0,
                level=expected_level,
            )
            self.assertNotEqual(act_dry["type"], "none")
            self.assertEqual(act_dry["type"], "ventilate")

            act_wet = model.choose_day_action(
                room=warm_room,
                laundry_in_room=False,
                showers_enabled=True,
                day_hours=wet_hours[:24],
                all_hours=wet_hours,
                day_start_idx=0,
                day_indoor_ahs=[10.0] * 24,
                day_cond_hours=0,
                day_peak_rh=70.0,
                level=expected_level,
            )
            self.assertNotEqual(act_wet["type"], "none")
            self.assertEqual(act_wet["type"], "dehumidify")

            # Full room simulation invariant check
            sim = model.simulate_room(
                warm_room,
                dry_hours,
                {"laundryDrying": False, "laundryRoomId": None, "laundryDays": [], "showers": False},
            )
            self.assertEqual(sim["level"], expected_level)
            self.assertNotEqual(sim["action"]["type"], "none")

    def test_laundry_days_only_raise_bedroom2_on_selected_days_evenings(self) -> None:
        raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
        parsed = parse_openmeteo_forecast(raw)
        hours = parsed["hours"]
        profile = model.default_profile()
        bedroom2 = profile["rooms"][0]

        self.assertEqual(profile["household"]["laundryDays"], ["Mon", "Thu"])
        self.assertEqual(
            bedroom2["airings"],
            [{"start": "07:00", "minutes": 20}, {"start": "18:30", "minutes": 20}],
        )

        with_laundry = model.simulate_room(
            bedroom2,
            hours,
            {
                "laundryDrying": True,
                "laundryRoomId": "bedroom-2",
                "laundryDays": ["Mon", "Thu"],
                "showers": True,
            },
        )
        no_laundry = model.simulate_room(
            bedroom2,
            hours,
            {
                "laundryDrying": True,
                "laundryRoomId": "bedroom-2",
                "laundryDays": [],
                "showers": True,
            },
        )

        # Fixture starts 2026-12-02 (Wed):
        # Day 0 Wed -> identical all day (no laundry yet)
        for idx in range(0, 24):
            self.assertEqual(
                with_laundry["hours"][idx]["indoorAh"],
                no_laundry["hours"][idx]["indoorAh"],
            )
        # Day 1 Thu (idx 24..47): 00:00..17:00 unchanged, 18:00..23:00 strictly higher
        for idx in range(24, 42):
            self.assertEqual(
                with_laundry["hours"][idx]["indoorAh"],
                no_laundry["hours"][idx]["indoorAh"],
            )
        for idx in range(42, 48):
            self.assertGreater(
                with_laundry["hours"][idx]["indoorAh"],
                no_laundry["hours"][idx]["indoorAh"],
            )
        # Day 5 Mon (idx 120..143): evening 18:00..23:00 strictly higher
        for idx in range(138, 144):
            self.assertGreater(
                with_laundry["hours"][idx]["indoorAh"],
                no_laundry["hours"][idx]["indoorAh"],
            )
        # Non-laundry day evening (Day 3 Sat, idx 90..95) matches baseline closely (no pulse)
        for idx in range(90, 96):
            self.assertAlmostEqual(
                with_laundry["hours"][idx]["indoorAh"],
                no_laundry["hours"][idx]["indoorAh"],
                delta=0.05,
            )
        # Laundry days raise Thu/Mon end-of-day mould index and weekly condensation vs baseline
        self.assertGreater(
            with_laundry["days"][1]["indexEnd"],
            no_laundry["days"][1]["indexEnd"],
        )
        self.assertGreater(
            with_laundry["days"][5]["condensationHours"],
            no_laundry["days"][5]["condensationHours"],
        )
        self.assertGreater(
            with_laundry["condensationHours"],
            no_laundry["condensationHours"],
        )

    def test_current_hour_index_handles_exact_before_and_after(self) -> None:
        raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
        hours = parse_openmeteo_forecast(raw)["hours"]
        self.assertEqual(model.current_hour_index(hours, "2026-12-02T06:40:00+11:00"), 6)
        self.assertEqual(model.current_hour_index(hours, "2026-12-02T12:00:00+11:00"), 12)
        self.assertEqual(model.current_hour_index(hours, "2026-12-01T23:00:00+11:00"), 0)
        # Past-date offline sample falls back to current hour-of-day on day 0
        self.assertEqual(model.current_hour_index(hours, "2027-05-10T14:25:00+10:00"), 14)


if __name__ == "__main__":
    unittest.main()
