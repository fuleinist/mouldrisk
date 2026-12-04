"""Pure outdoor and indoor spore release forecast model (0-100 index)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from mouldrisk.model import WEEKDAYS, clamp

SPORECAST_NOTE = (
    "Spore pressure is a model estimate from rain, humidity and the mould index. "
    "It is not a spore count."
)


def trailing_rain_mm(
    hours: list[dict[str, Any]],
    idx: int,
    window: int = 24,
) -> float:
    """Return total precipitation (mm) over hours[max(0, idx-window+1) .. idx] inclusive."""
    if not hours or idx < 0 or idx >= len(hours) or window <= 0:
        return 0.0
    start = max(0, idx - window + 1)
    return sum(float(hours[i].get("precipMm", 0.0) or 0.0) for i in range(start, idx + 1))


def rh_fall(
    hours: list[dict[str, Any]],
    idx: int,
    window: int = 3,
) -> float:
    """Return RH drop from peak of preceding window-1 hours to hours[idx], floored at 0."""
    if not hours or idx < 0 or idx >= len(hours):
        return 0.0
    current_rh = float(hours[idx]["rh"])
    start = max(0, idx - window + 1)
    prev_rhs = [float(hours[i]["rh"]) for i in range(start, idx)]
    peak_prev = max(prev_rhs, default=current_rh)
    return max(0.0, peak_prev - current_rh)


def outdoor_spore_index(hours: list[dict[str, Any]], idx: int) -> float:
    """Compute outdoor spore release index (0-100) for forecast hour idx."""
    wet = clamp(trailing_rain_mm(hours, idx, 24) / 5.0, 0.0, 1.0)
    release = clamp(rh_fall(hours, idx, 3) / 15.0, 0.0, 1.0)
    warm = clamp(1.0 - abs(float(hours[idx]["tempC"]) - 22.0) / 16.0, 0.0, 1.0)
    raw = 100.0 * wet * warm * (0.30 + 0.70 * release)
    return round(clamp(raw, 0.0, 100.0), 1)


def indoor_spore_index(
    mould_index: float,
    rh_prev: float,
    rh_now: float,
    ach: float,
) -> float:
    """Compute indoor spore release index (0-100) for one room hour."""
    reservoir = clamp(mould_index / 3.0, 0.0, 1.0)
    drying = clamp((rh_prev - rh_now) / 15.0, 0.0, 1.0)
    airing = clamp((ach - 0.6) / 3.4, 0.0, 1.0)
    raw = 100.0 * reservoir * (0.15 + 0.85 * max(drying, airing))
    return round(clamp(raw, 0.0, 100.0), 1)


def spore_level(index: float) -> str:
    """Classify a 0-100 spore release index into low, moderate, high, or severe."""
    if index < 20.0:
        return "low"
    if index < 45.0:
        return "moderate"
    if index < 70.0:
        return "high"
    return "severe"


def daily_sporecast(
    rows: list[dict[str, Any]],
    index_key: str,
    time_key: str = "time",
) -> list[dict[str, Any]]:
    """Aggregate hourly rows into consecutive 24-hour positional chunks."""
    if not rows:
        return []
    days: list[dict[str, Any]] = []
    for start in range(0, len(rows), 24):
        chunk = rows[start : start + 24]
        peak_row = max(chunk, key=lambda r: float(r[index_key]))
        peak_val = round(clamp(float(peak_row[index_key]), 0.0, 100.0), 1)
        mean_val = round(
            clamp(
                sum(float(r[index_key]) for r in chunk) / len(chunk),
                0.0,
                100.0,
            ),
            1,
        )
        entry: dict[str, Any] = {
            "date": str(chunk[0][time_key])[:10],
            "peakIndex": peak_val,
            "peakTime": str(peak_row[time_key]),
            "meanIndex": mean_val,
        }
        if any("precipMm" in r for r in chunk):
            entry["wetMm"] = round(
                sum(float(r.get("precipMm", 0.0) or 0.0) for r in chunk),
                1,
            )
        days.append(entry)
    return days


def _format_outdoor_summary(
    peak_index: float,
    peak_time: str,
    peak_day_wet_mm: float,
) -> str:
    """Format the one-line outdoor spore release summary sentence."""
    if peak_index < 20.0 or not peak_time:
        return "Outdoor spore release stays low this week."
    dt = datetime.strptime(peak_time, "%Y-%m-%dT%H:%M")
    weekday = WEEKDAYS[dt.weekday()]
    hhmm = dt.strftime("%H:%M")
    if peak_day_wet_mm > 0.0:
        return (
            f"Outdoor spore release peaks at {peak_index:.0f}/100 on {weekday} {hhmm}, "
            f"after {peak_day_wet_mm:.1f} mm of rain in the previous 24 hours."
        )
    return (
        f"Outdoor spore release peaks at {peak_index:.0f}/100 on {weekday} {hhmm}, "
        "with no rain in the previous 24 hours."
    )


def build_sporecast(
    forecast_hours: list[dict[str, Any]],
    room_simulations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the full 7-day outdoor and per-room spore release forecast."""
    outdoor_rows: list[dict[str, Any]] = [
        {
            "time": h["time"],
            "sporeIndex": outdoor_spore_index(forecast_hours, idx),
            "precipMm": float(h.get("precipMm", 0.0) or 0.0),
        }
        for idx, h in enumerate(forecast_hours)
    ]
    outdoor_days = daily_sporecast(outdoor_rows, "sporeIndex")

    if outdoor_days:
        peak_day = max(outdoor_days, key=lambda d: d["peakIndex"])
        peak_index = peak_day["peakIndex"]
        peak_time = peak_day["peakTime"]
        peak_wet_mm = float(peak_day.get("wetMm", 0.0))
    else:
        peak_index = 0.0
        peak_time = ""
        peak_wet_mm = 0.0

    outdoor_level = spore_level(peak_index)
    summary = _format_outdoor_summary(peak_index, peak_time, peak_wet_mm)

    rooms_out: list[dict[str, Any]] = []
    for sim in room_simulations:
        hours = sim.get("hours", [])
        room_rows: list[dict[str, Any]] = []
        for idx, row in enumerate(hours):
            rh_now = float(row["surfaceRh"])
            rh_prev = float(hours[idx - 1]["surfaceRh"]) if idx > 0 else rh_now
            sp_idx = indoor_spore_index(
                float(row["mouldIndex"]),
                rh_prev,
                rh_now,
                float(row["ach"]),
            )
            room_rows.append({"time": row["time"], "sporeIndex": sp_idx})

        room_days = daily_sporecast(room_rows, "sporeIndex")
        if room_rows:
            room_peak_row = max(room_rows, key=lambda r: r["sporeIndex"])
            room_peak_index = room_peak_row["sporeIndex"]
            room_peak_time = room_peak_row["time"]
            room_mean_index = round(
                clamp(
                    sum(r["sporeIndex"] for r in room_rows) / len(room_rows),
                    0.0,
                    100.0,
                ),
                1,
            )
            max_mould = max(float(row["mouldIndex"]) for row in hours)
            reservoir = round(clamp(max_mould / 3.0, 0.0, 1.0), 2)
        else:
            room_peak_index = 0.0
            room_peak_time = ""
            room_mean_index = 0.0
            reservoir = 0.0

        rooms_out.append(
            {
                "id": sim["id"],
                "name": sim["name"],
                "level": spore_level(room_peak_index),
                "peakIndex": room_peak_index,
                "peakTime": room_peak_time,
                "meanIndex": room_mean_index,
                "reservoir": reservoir,
                "days": room_days,
            }
        )

    rooms_out.sort(key=lambda r: r["peakIndex"], reverse=True)

    return {
        "level": outdoor_level,
        "summary": summary,
        "peak": {
            "time": peak_time,
            "index": peak_index,
            "level": outdoor_level,
        },
        "outdoor": {
            "level": outdoor_level,
            "days": outdoor_days,
        },
        "rooms": rooms_out,
        "note": SPORECAST_NOTE,
    }
