"""Pure room condensation, VTT-style mould index, action, and airing model."""

from __future__ import annotations

import copy
import math
from datetime import datetime
from typing import Any

from mouldrisk.psychro import (
    absolute_humidity,
    clamp,
    dew_point,
    rh_from_vapour,
    vapour_pressure_from_ah,
)

CEILING_HEIGHT_M = 2.4
LAUNDRY_MOISTURE_G_PER_H = 150.0
SHOWER_PULSE_G = 400.0
DEFAULT_ACH_OPEN = 4.0
DEFAULT_ACH_CLOSED = 0.6

ROOM_MOISTURE_G_PER_H: dict[str, float] = {
    "living": 80.0,
    "bedroom": 60.0,
    "bathroom": 40.0,
    "kitchen": 100.0,
    "laundry": 120.0,
}

CONSTRUCTION_K: dict[str, float] = {
    "well": 0.12,
    "typical": 0.20,
    "poor": 0.30,
}

LEVEL_RANK: dict[str, int] = {
    "low": 0,
    "moderate": 1,
    "high": 2,
    "severe": 3,
}

MODEL_LIMITS: list[str] = [
    "Surface temperature is an estimate, not a measurement.",
    "The mould index is a model output, not a lab result.",
    "This tool provides no legal or medical advice.",
]

DEFAULT_PROFILE: dict[str, Any] = {
    "location": {
        "name": "Point Cook",
        "admin1": "Victoria",
        "country": "Australia",
        "lat": -37.91482,
        "lon": 144.75089,
        "timezone": "Australia/Melbourne",
    },
    "household": {
        "laundryDrying": True,
        "laundryRoomId": "bedroom-2",
        "showers": True,
    },
    "rooms": [
        {
            "id": "bedroom-2",
            "name": "Bedroom 2",
            "type": "bedroom",
            "construction": "poor",
            "areaM2": 12.0,
            "tempC": 18.0,
            "airings": [{"start": "07:00", "minutes": 20}],
            "achOpen": 4.0,
            "achClosed": 0.6,
            "startIndex": 0.0,
            "measuredTemp": False,
            "measuredSurfaceC": None,
            "extractor": True,
        },
        {
            "id": "bathroom",
            "name": "Bathroom",
            "type": "bathroom",
            "construction": "poor",
            "areaM2": 6.0,
            "tempC": 19.0,
            "airings": [{"start": "07:30", "minutes": 15}],
            "achOpen": 4.0,
            "achClosed": 0.6,
            "startIndex": 0.0,
            "measuredTemp": False,
            "measuredSurfaceC": None,
            "extractor": False,
        },
        {
            "id": "living",
            "name": "Living room",
            "type": "living",
            "construction": "well",
            "areaM2": 24.0,
            "tempC": 22.0,
            "airings": [
                {"start": "07:00", "minutes": 30},
                {"start": "17:00", "minutes": 20},
            ],
            "achOpen": 4.0,
            "achClosed": 0.6,
            "startIndex": 0.0,
            "measuredTemp": False,
            "measuredSurfaceC": None,
            "extractor": True,
        },
    ],
}


def default_profile() -> dict[str, Any]:
    """Return a deep copy of the default household profile."""
    return copy.deepcopy(DEFAULT_PROFILE)


def room_volume(area_m2: float) -> float:
    """Compute room air volume (m³) from floor area (m²)."""
    return area_m2 * CEILING_HEIGHT_M


def equilibrium_ah(c_out: float, g_per_h: float, ach: float, volume_m3: float) -> float:
    """Steady-state indoor absolute humidity (g/m³)."""
    return c_out + g_per_h / (ach * volume_m3)


def step_indoor_ah(
    c_in: float,
    c_out: float,
    g_per_h: float,
    ach: float,
    volume_m3: float,
) -> float:
    """Advance indoor absolute humidity (g/m³) by one hour."""
    c_eq = equilibrium_ah(c_out, g_per_h, ach, volume_m3)
    return c_eq + (c_in - c_eq) * math.exp(-ach)


def surface_temp(t_in: float, t_out_eff: float, construction: str) -> float:
    """Estimate interior wall surface temperature (°C)."""
    k = CONSTRUCTION_K[construction]
    return t_in - k * (t_in - t_out_eff)


def surface_rh(c_in: float, t_in: float, t_surface: float) -> float:
    """Compute unclamped surface relative humidity (%)."""
    e_in = vapour_pressure_from_ah(c_in, t_in)
    return rh_from_vapour(t_surface, e_in)


def rh_crit(t_surface: float) -> float:
    """VTT-style critical surface RH (%) for mould growth."""
    return clamp(80.0 + 0.6 * max(0.0, 20.0 - t_surface), 80.0, 95.0)


def temp_factor(t_surface: float) -> float:
    """Temperature sensitivity factor for mould growth (0..1)."""
    if t_surface < 1.0 or t_surface > 40.0:
        return 0.0
    if 12.0 <= t_surface <= 30.0:
        return 1.0
    if t_surface < 12.0:
        return (t_surface - 1.0) / 11.0
    return (40.0 - t_surface) / 10.0


def step_mould_index(m_index: float, rh_surf: float, t_surface: float) -> float:
    """Advance the simplified VTT mould index (0..6) by one hour."""
    crit = rh_crit(t_surface)
    if rh_surf > crit + 2.0:
        tf = temp_factor(t_surface)
        dm = min(0.08, 0.03 * ((rh_surf - crit) / 10.0) * tf)
    elif rh_surf < 75.0:
        dm = -0.005
    else:
        dm = 0.0
    return clamp(m_index + dm, 0.0, 6.0)


def risk_level(m_end: float, condensation_hours: int, peak_rh_surface: float) -> str:
    """Classify seven-day room risk into severe, high, moderate, or low."""
    if m_end >= 3.0 or condensation_hours >= 40:
        return "severe"
    if m_end >= 2.0 or condensation_hours >= 20 or peak_rh_surface >= 95.0:
        return "high"
    if m_end >= 1.0 or condensation_hours >= 8 or peak_rh_surface >= 88.0:
        return "moderate"
    return "low"


def outdoor_drying_score(outdoor_ah: float, rain_mm_3h: float) -> float:
    """Compute outdoor laundry drying score (0..1)."""
    rain_factor = min(1.0, max(0.0, rain_mm_3h) / 2.0)
    return clamp((8.0 - outdoor_ah) / 5.0, 0.0, 1.0) * (1.0 - rain_factor)


def room_confidence(room: dict[str, Any]) -> tuple[str, float]:
    """Return (confidence_label, index_band) for a room configuration."""
    if room.get("measuredSurfaceC") is not None:
        return "high", 0.25
    if room.get("measuredTemp"):
        return "medium", 0.50
    return "low", 1.00


def _parse_hhmm(value: str) -> int:
    hh_str, mm_str = value.split(":", 1)
    return int(hh_str) * 60 + int(mm_str)


def _hour_of_iso(time_str: str) -> int:
    return int(time_str[11:13])


def _effective_ach(
    hour_of_day: int,
    airings: list[dict[str, Any]],
    ach_open: float,
    ach_closed: float,
) -> float:
    """Time-weighted ACH during a one-hour slot given airing schedules."""
    slot_start = hour_of_day * 60
    slot_end = slot_start + 60
    open_minutes = 0
    for airing in airings:
        start_min = _parse_hhmm(airing["start"])
        duration = int(airing["minutes"])
        end_min = start_min + duration
        overlap = max(0, min(slot_end, end_min) - max(slot_start, start_min))
        if end_min > 1440:
            wrap = max(0, min(slot_end, end_min - 1440) - max(slot_start, 0))
            overlap += wrap
        open_minutes += overlap
    fraction = clamp(open_minutes / 60.0, 0.0, 1.0)
    return fraction * ach_open + (1.0 - fraction) * ach_closed


def _shower_moisture(hour_of_day: int, room_type: str, showers_enabled: bool) -> float:
    """Return shower moisture pulse (g/h) for 07:00 and 19:30 pulses."""
    if room_type != "bathroom" or not showers_enabled:
        return 0.0
    if hour_of_day == 7:
        return SHOWER_PULSE_G
    if hour_of_day in (19, 20):
        return SHOWER_PULSE_G / 2.0
    return 0.0


def find_best_airing_window(
    hours: list[dict[str, Any]],
    indoor_ahs: list[float],
) -> dict[str, Any] | None:
    """Find the highest-scoring positive two-hour airing block in a window."""
    limit = min(len(hours), len(indoor_ahs), 24)
    if limit < 2:
        return None

    best: dict[str, Any] | None = None
    best_score = 0.0
    for idx in range(limit - 1):
        h0, h1 = hours[idx], hours[idx + 1]
        out_ah_0 = absolute_humidity(h0["tempC"], h0["rh"])
        out_ah_1 = absolute_humidity(h1["tempC"], h1["rh"])
        mean_out = (out_ah_0 + out_ah_1) / 2.0
        mean_in = (indoor_ahs[idx] + indoor_ahs[idx + 1]) / 2.0
        mean_rain = (h0["precipMm"] + h1["precipMm"]) / 2.0
        score = (mean_in - mean_out) - 1.5 * mean_rain
        if score > best_score:
            best_score = score
            end_time = _add_hours_iso(h0["time"], 2)
            best = {
                "start": h0["time"],
                "end": end_time,
                "outdoorAh": round(mean_out, 2),
                "indoorAh": round(mean_in, 2),
                "dropAh": round(mean_in - mean_out, 2),
                "rainMm": round(mean_rain, 2),
                "score": round(score, 2),
            }
    return best


def _add_hours_iso(iso_hour: str, delta_hours: int) -> str:
    dt = datetime.fromisoformat(iso_hour)
    from datetime import timedelta

    return (dt + timedelta(hours=delta_hours)).strftime("%Y-%m-%dT%H:%M")


def _laundry_good_until(
    day_hours: list[dict[str, Any]],
    all_hours: list[dict[str, Any]],
    day_start_idx: int,
) -> str | None:
    """Return HH:MM until which outdoor drying score stays >= 0.6, if any."""
    good_indices: list[int] = []
    for offset, h in enumerate(day_hours):
        global_idx = day_start_idx + offset
        out_ah = absolute_humidity(h["tempC"], h["rh"])
        rain_3h = sum(
            all_hours[j]["precipMm"]
            for j in range(global_idx, min(len(all_hours), global_idx + 3))
        )
        if outdoor_drying_score(out_ah, rain_3h) >= 0.6:
            good_indices.append(offset)
    if not good_indices:
        return None
    last_idx = good_indices[-1]
    end_iso = _add_hours_iso(day_hours[last_idx]["time"], 1)
    return end_iso[11:16]


def choose_day_action(
    room: dict[str, Any],
    laundry_in_room: bool,
    showers_enabled: bool,
    day_hours: list[dict[str, Any]],
    all_hours: list[dict[str, Any]],
    day_start_idx: int,
    day_indoor_ahs: list[float],
    day_cond_hours: int,
    day_peak_rh: float,
) -> dict[str, str]:
    """Select the single daily action for a room per SPEC.md section 3.6."""
    if laundry_in_room:
        until_hhmm = _laundry_good_until(day_hours, all_hours, day_start_idx)
        if until_hhmm is not None:
            return {
                "type": "laundry-out",
                "label": f"Dry the laundry outside. The line is good until {until_hhmm}.",
                "detail": "Moving wet washing outdoors removes 150 g/h of indoor vapour.",
            }

    window = find_best_airing_window(day_hours, day_indoor_ahs)
    if day_cond_hours > 0:
        if window is not None and window["dropAh"] >= 1.0:
            start_hhmm = window["start"][11:16]
            return {
                "type": "ventilate",
                "label": f"Open windows wide at {start_hhmm} for 30 minutes.",
                "detail": (
                    f"Outdoor air is {window['dropAh']:.1f} g/m³ drier than the room."
                ),
            }
        return {
            "type": "dehumidify",
            "label": "Keep the window closed. Run the extractor or dehumidifier.",
            "detail": "Outdoor air is too humid or wet to dry the room by airing.",
        }

    if day_peak_rh >= 85.0 and room["tempC"] < 19.0:
        return {
            "type": "heat",
            "label": "Raise the room by 2 °C before sunset.",
            "detail": "Warmer walls keep surface RH below the mould growth curve.",
        }

    if (
        room["type"] == "bathroom"
        and showers_enabled
        and not room.get("extractor", True)
    ):
        return {
            "type": "extract",
            "label": "Run the extractor for 20 minutes after each shower.",
            "detail": "Shower pulses add 400 g of vapour into a small volume.",
        }

    return {
        "type": "none",
        "label": "No action. The room dries itself this week.",
        "detail": "Surface humidity stays clear of the critical mould curve.",
    }


def simulate_room(
    room: dict[str, Any],
    forecast_hours: list[dict[str, Any]],
    household: dict[str, Any],
) -> dict[str, Any]:
    """Run the 168-hour simulation for one room."""
    area_m2 = float(room["areaM2"])
    vol = room_volume(area_m2)
    t_in = float(room["tempC"])
    construction = room["construction"]
    k_val = CONSTRUCTION_K[construction]
    ach_open = float(room.get("achOpen", DEFAULT_ACH_OPEN))
    ach_closed = float(room.get("achClosed", DEFAULT_ACH_CLOSED))
    airings = room.get("airings", [])
    room_type = room["type"]
    laundry_here = bool(
        household.get("laundryDrying")
        and household.get("laundryRoomId") == room["id"]
    )
    showers_on = bool(household.get("showers", True))
    base_g = ROOM_MOISTURE_G_PER_H[room_type] + (
        LAUNDRY_MOISTURE_G_PER_H if laundry_here else 0.0
    )

    sat_in_ah = absolute_humidity(t_in, 100.0)
    first_out_ah = absolute_humidity(
        forecast_hours[0]["tempC"], forecast_hours[0]["rh"]
    )
    c_in = min(equilibrium_ah(first_out_ah, base_g, ach_closed, vol), sat_in_ah)
    m_index = clamp(float(room.get("startIndex", 0.0)), 0.0, 4.0)

    temps_out = [float(h["tempC"]) for h in forecast_hours]
    measured_surf = room.get("measuredSurfaceC")
    surface_offset = 0.0
    if measured_surf is not None:
        base_surf_0 = surface_temp(t_in, temps_out[0], construction)
        surface_offset = float(measured_surf) - base_surf_0

    hourly_rows: list[dict[str, Any]] = []
    indoor_ahs: list[float] = []
    indoor_dews: list[float] = []
    surface_temps: list[float] = []
    total_cond = 0
    peak_rh = 0.0

    for idx, h in enumerate(forecast_hours):
        hh = _hour_of_iso(h["time"])
        c_out = absolute_humidity(h["tempC"], h["rh"])
        g_hour = base_g + _shower_moisture(hh, room_type, showers_on)
        ach = _effective_ach(hh, airings, ach_open, ach_closed)
        c_in = min(step_indoor_ah(c_in, c_out, g_hour, ach, vol), sat_in_ah)

        win_start = max(0, idx - 2)
        t_out_eff = sum(temps_out[win_start : idx + 1]) / (idx - win_start + 1)
        t_surf = t_in - k_val * (t_in - t_out_eff) + surface_offset

        e_in = vapour_pressure_from_ah(c_in, t_in)
        dew_in = dew_point(e_in)
        raw_rh = rh_from_vapour(t_surf, e_in)
        clamped_rh = clamp(raw_rh, 0.0, 100.0)
        condensing = t_surf < dew_in
        crit_rh = rh_crit(t_surf)
        m_index = step_mould_index(m_index, clamped_rh, t_surf)

        if condensing:
            total_cond += 1
        if clamped_rh > peak_rh:
            peak_rh = clamped_rh

        indoor_ahs.append(c_in)
        indoor_dews.append(dew_in)
        surface_temps.append(t_surf)
        hourly_rows.append(
            {
                "time": h["time"],
                "surfaceC": round(t_surf, 1),
                "surfaceRh": round(clamped_rh, 1),
                "critRh": round(crit_rh, 1),
                "condensing": condensing,
                "mouldIndex": round(m_index, 2),
                "indoorAh": round(c_in, 2),
                "outdoorAh": round(c_out, 2),
            }
        )

    days: list[dict[str, Any]] = []
    day_actions: list[dict[str, str]] = []
    for day_idx in range(0, len(forecast_hours), 24):
        chunk_h = forecast_hours[day_idx : day_idx + 24]
        chunk_rows = hourly_rows[day_idx : day_idx + 24]
        chunk_in_ah = indoor_ahs[day_idx : day_idx + 24]
        if not chunk_rows:
            continue
        day_cond = sum(1 for row in chunk_rows if row["condensing"])
        day_peak = max(row["surfaceRh"] for row in chunk_rows)
        day_min_c = min(row["surfaceC"] for row in chunk_rows)
        action = choose_day_action(
            room=room,
            laundry_in_room=laundry_here,
            showers_enabled=showers_on,
            day_hours=chunk_h,
            all_hours=forecast_hours,
            day_start_idx=day_idx,
            day_indoor_ahs=chunk_in_ah,
            day_cond_hours=day_cond,
            day_peak_rh=day_peak,
        )
        day_actions.append(action)
        days.append(
            {
                "date": chunk_rows[0]["time"][:10],
                "condensationHours": day_cond,
                "peakSurfaceRh": round(day_peak, 1),
                "indexEnd": chunk_rows[-1]["mouldIndex"],
                "minSurfaceC": round(day_min_c, 1),
                "actionType": action["type"],
            }
        )

    confidence, band = room_confidence(room)
    level = risk_level(m_index, total_cond, peak_rh)
    today_action = day_actions[0] if day_actions else {
        "type": "none",
        "label": "No action. The room dries itself this week.",
        "detail": "",
    }
    tonight_window = find_best_airing_window(forecast_hours[:24], indoor_ahs[:24])

    return {
        "id": room["id"],
        "name": room["name"],
        "type": room_type,
        "construction": construction,
        "areaM2": area_m2,
        "tempC": t_in,
        "level": level,
        "index": round(m_index, 2),
        "band": band,
        "confidence": confidence,
        "condensationHours": total_cond,
        "peakSurfaceRh": round(peak_rh, 1),
        "meanSurfaceC": round(sum(surface_temps) / len(surface_temps), 1),
        "indoorDewC": round(sum(indoor_dews) / len(indoor_dews), 1),
        "action": today_action,
        "tonight": tonight_window,
        "days": days,
        "hours": hourly_rows,
    }


def build_plan(
    profile: dict[str, Any],
    forecast: dict[str, Any],
    generated_at: str,
) -> dict[str, Any]:
    """Assemble the complete weekly household risk plan."""
    forecast_hours = forecast["hours"]
    household = profile.get("household", {})
    rooms_input = profile.get("rooms", [])

    simulated = [
        simulate_room(room, forecast_hours, household) for room in rooms_input
    ]
    simulated.sort(
        key=lambda r: (
            LEVEL_RANK.get(r["level"], 0),
            r["index"],
            r["condensationHours"],
            r["peakSurfaceRh"],
        ),
        reverse=True,
    )

    hero: dict[str, Any] | None = None
    tonight: dict[str, Any] | None = None
    if simulated:
        worst = simulated[0]
        tonight = worst.get("tonight")
        hero = {
            "roomId": worst["id"],
            "roomName": worst["name"],
            "level": worst["level"],
            "index": worst["index"],
            "band": worst["band"],
            "confidence": worst["confidence"],
            "condensationHours": worst["condensationHours"],
            "action": worst["action"],
        }

    cleaned_rooms = [
        {k: v for k, v in r.items() if k != "tonight"} for r in simulated
    ]

    outdoor_meta: dict[str, Any] = {
        "source": forecast["source"],
        "fetchedAt": forecast["fetchedAt"],
        "stale": bool(forecast.get("stale", False)),
        "sample": bool(forecast.get("sample", False)),
        "ageHours": forecast.get("ageHours", 0.0),
        "timezone": forecast.get("timezone", "UTC"),
        "hours": forecast_hours,
    }

    return {
        "generatedAt": generated_at,
        "location": profile["location"],
        "outdoor": outdoor_meta,
        "hero": hero,
        "rooms": cleaned_rooms,
        "tonight": tonight,
        "limits": list(MODEL_LIMITS),
    }
