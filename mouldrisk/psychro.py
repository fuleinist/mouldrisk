"""Pure psychrometric functions (Magnus-Tetens approximation)."""

from __future__ import annotations

import math

_MIN_VAPOUR_HPA = 1e-6


def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp value to the inclusive range [lo, hi]."""
    return max(lo, min(hi, value))


def es(temp_c: float) -> float:
    """Saturation vapour pressure in hPa for temperature in °C."""
    return 6.112 * math.exp((17.62 * temp_c) / (243.12 + temp_c))


def vapour_pressure(temp_c: float, rh_pct: float) -> float:
    """Actual vapour pressure in hPa from temperature (°C) and RH (%)."""
    return es(temp_c) * rh_pct / 100.0


def dew_point(e_hpa: float) -> float:
    """Dew-point temperature in °C from vapour pressure in hPa."""
    safe_e = max(e_hpa, _MIN_VAPOUR_HPA)
    gamma = math.log(safe_e / 6.112)
    return 243.12 * gamma / (17.62 - gamma)


def absolute_humidity(temp_c: float, rh_pct: float) -> float:
    """Absolute humidity in g/m³ from temperature (°C) and RH (%)."""
    e_hpa = vapour_pressure(temp_c, rh_pct)
    return 216.7 * e_hpa / (temp_c + 273.15)


def vapour_pressure_from_ah(ah_g_m3: float, temp_c: float) -> float:
    """Vapour pressure in hPa from absolute humidity (g/m³) and temperature (°C)."""
    return ah_g_m3 * (temp_c + 273.15) / 216.7


def rh_from_vapour(temp_c: float, e_hpa: float) -> float:
    """Relative humidity in % from temperature (°C) and vapour pressure (hPa)."""
    return 100.0 * e_hpa / es(temp_c)


# Concise aliases matching SPEC.md section 3.1
td = dew_point
ah = absolute_humidity
