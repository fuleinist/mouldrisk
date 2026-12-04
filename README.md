<img src="docs/logo.png" alt="mouldrisk logo" width="180" />

# mouldrisk

Room-level condensation and mould risk forecast for the next seven days — answering which room will grow mould and the one action to take today.

[![License: MIT](https://img.shields.io/badge/License-MIT-35d0c0.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-5aa9ff.svg)](#quick-start)
[![Runtime deps](https://img.shields.io/badge/runtime%20dependencies-none-3ddc97.svg)](#quick-start)
[![UI tier](https://img.shields.io/badge/UI-tier%20B%20dashboard-5aa9ff.svg)](SPEC.md)

![mouldrisk dashboard](docs/screenshots/hero-desktop.png)

## Why this exists

Mould is a surface humidity problem, not simply an outdoor weather problem. When an interior wall cools below the indoor dew point for hours at a time, condensation forms and spores grow. The real driver is the interaction between outdoor dew point, indoor room temperature, wall insulation, ventilation habits, and indoor moisture sources such as showers or drying laundry.

`mouldrisk` models each room's hourly wall surface climate over the next 168 hours and reduces it to one weekly risk ranking, one concrete daily action per room, and the next best two-hour airing window.

## Features

- **168-hour surface humidity chart**: plots each room's estimated surface RH against the critical mould growth curve, shading condensation hours, with a 7-day all-room condensation strip and a real `<details>` data table fallback.
- **One action per room per day**: deterministic priority rules choose between `laundry-out`, `ventilate`, `dehumidify`, `heat`, `extract`, or `none`.
- **Next airing window (`airingWindow`)**: scores every two-hour block over the next 24 hours from the current hour by indoor-to-outdoor absolute humidity drop minus rainfall penalty.
- **Sporecast**: deterministic 0–100 hourly spore release index for outdoor air (trailing 24 h rain, 3 h RH fall, warmth) and each room (mould reservoir, surface drying, airing ACH), rolled up over 7 days with an inline SVG bar chart and data table fallback.
- **Timestamped evidence log with CSV export**: log condensation, mould, smell, or remedial actions to SQLite and export RFC-4180 CSV (`at,room_id,room_name,kind,value,note`) for household records or rental disputes.
- **Honest offline & stale handling**: caches Open-Meteo forecasts in SQLite for 60 minutes, surfaces stale cache age in an amber badge, and falls back to the clearly labelled recorded Melbourne sample (`2026-12-02`) when offline with no cache.
- **Zero runtime dependencies**: Python 3.10+ standard library backend (`http.server`, `sqlite3`, `zoneinfo`, `urllib`) and plain browser ES modules with inline SVG charts — no framework, no CDN, no build step.

## Quick start

```powershell
git clone https://github.com/fuleinist/mouldrisk.git
cd mouldrisk
py -3 run.py --port 8099
```

Open `http://127.0.0.1:8099/` in your browser. Requires Python 3.10 or newer and no third-party packages.

Run the offline test suite:

```powershell
py -3 -m unittest discover -s tests -v
```

## Screenshots

| Desktop 1440 px | Mobile 390 px |
|---|---|
| ![desktop](docs/screenshots/hero-desktop.png) | ![mobile](docs/screenshots/hero-mobile.png) |

Capture metadata lives in `docs/screenshots/manifest.json`.

## Data sources

| Source | What it provides | Access |
|---|---|---|
| [Open-Meteo Forecast API](https://open-meteo.com/) | 7-day hourly temperature, relative humidity, dew point, precipitation, wind speed, surface pressure, cloud cover | Free, no API key |
| [Open-Meteo Geocoding API](https://open-meteo.com/en/docs/geocoding-api) | Suburb search, coordinates, and IANA timezone | Free, no API key |
| VTT / Hukka–Viitanen mould growth model | Critical surface relative humidity curve and 0–6 growth index shape | Published research |
| [WHO Guidelines for Indoor Air Quality: Dampness and Mould](https://www.who.int/publications/i/item/9789289041683) | Public health context on indoor dampness and mould | Public guidance |
| [ASCIA](https://www.allergy.org.au/) & [National Asthma Council Australia](https://www.nationalasthma.org.au/) | Allergy and asthma guidance links | Public guidance |

## How it works

The physics model runs four pure, deterministic steps over every hour of the 168-hour forecast:

1. **Psychrometrics (Magnus–Tetens)**: computes saturation vapour pressure `es(T)`, vapour pressure `e`, dew point `Td(e)`, and outdoor absolute humidity `AH` (`g/m³`) for every forecast hour.
2. **Indoor moisture balance**: advances each room's indoor absolute humidity `C_in` using a one-hour relaxation step driven by outdoor absolute humidity, room moisture generation (`G` by room type, plus `+300 g/h` from 18:00 to 23:59 on selected indoor laundry days and `400 g` bathroom shower pulses), room air volume (`area × 2.4 m`), and time-weighted air-change rate (`ach_open` during airings, `ach_closed` otherwise).
3. **Wall surface climate**: estimates interior surface temperature `T_surface = T_in - k * (T_in - T_out_eff)` from the trailing 3-hour outdoor temperature and wall construction factor `k` (`0.12` well insulated, `0.20` typical, `0.30` poor), then computes surface relative humidity `RH_surface` and condensation hours (`T_surface < Td(e_in)`).
4. **Simplified VTT mould index & actions**: integrates a 0–6 mould index following the VTT / Hukka–Viitanen critical RH curve (`RH_crit(T) = clamp(80 + 0.6 * max(0, 20 - T), 80, 95)`) and temperature factor, classifies weekly risk (`low`, `moderate`, `high`, `severe`), and selects one daily action and the best two-hour airing window. Public health context follows WHO indoor air quality guidance on dampness and mould.

Full formulas and API contracts are specified in [SPEC.md](SPEC.md).

## Limits

- **Surface temperature is an estimate, not a measurement.** Thermal bridges, furniture against external walls, and cold corners can sit colder than the room average. Entering a measured surface temperature tightens the reported confidence band to `±0.25`.
- **The mould index is a model output, not a lab result.** It estimates growth conditions from forecast weather and room inputs rather than measuring spore counts or surface colonisation.
- **The sporecast index is a model estimate, not a spore count, and not medical advice.** It combines forecast rainfall, humidity drops, temperature, room mould index, and ventilation rate into a 0–100 pressure score rather than measuring airborne spores.
- **No legal or medical advice.** The timestamped evidence log is a personal record only, not legal advice for tenancy disputes, and the risk score is not medical advice. Consult public health guidance (WHO, ASCIA, National Asthma Council) or a clinician for health concerns.
- **No whole-building thermal simulation or live sensors in v1.** Indoor temperature is treated as a steady user input per room.

## License

MIT License — see [LICENSE](LICENSE).
