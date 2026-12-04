# mouldrisk — SPEC

**Version:** 1.0
**Date:** 2026-12-02
**Builder:** repo-builder (spec) → Antigravity agy (implementation)
**Idea source:** `idea-queue.json` 2026-W49, id 3, rank 3

---

## 1. The decision

One question, one person, one answer this week:

> **"Which room will grow mould, and what is the one thing I do today?"**

Mould is a surface humidity problem. A wall stays below the indoor dew point
for hours. Spores then grow. The trigger is not the outdoor weather alone. It is
the join of outdoor dew point, indoor temperature, ventilation habit and indoor
moisture.

This tool estimates the surface climate of each room. It returns a weekly risk,
one action per room per day, and the best airing window for tonight.

### Primary decision
`which room and what to do today`

### UI tier
`uiTier: B` — interactive dashboard.

The answer is quantitative and temporal. It maps to a weekly risk chart and a
daily schedule. A 3D room model would add no data that the chart does not show.
Tier A is rejected for that reason.

### Hero object (Tier B, 2D)
A **168-hour surface humidity chart** for the selected room. It shows surface RH
against the critical RH curve for mould growth. A 7-day strip below it shows the
condensation hours for every room. A text table is the mandatory fallback.

---

## 2. Scope

### In scope

- One home location, chosen by suburb search.
- Three to six rooms. Each room has a construction type, an indoor temperature,
  an airing schedule and an optional laundry-drying flag.
- Seven-day hourly forecast from Open-Meteo. No API key.
- A psychrometric model for indoor vapour and surface temperature.
- A simplified VTT-style mould index from 0 to 6.
- One action per room per day, and one best airing window for tonight.
- A timestamped evidence log with CSV export. Renters use it in a dispute.
- A light game layer: one quest, XP, streak, badges, localStorage only.

### Out of scope

- No thermal simulation of a whole building.
- No sensor integration in v1.
- No legal advice. The evidence log is a record, not a claim.
- No medical advice. The tool links public health guidance.
- No account, no server-side user data, no tracking.

---

## 3. Physics and model

All formulas live in `mouldrisk/psychro.py` and `mouldrisk/model.py`. Every
function is pure. Tests import them directly.

### 3.1 Psychrometrics (Magnus-Tetens)

```
es(T)  = 6.112 * exp((17.62 * T) / (243.12 + T))          # hPa, T in °C
e      = es(T) * rh / 100                                  # hPa
Td(e)  = 243.12 * ln(e / 6.112) / (17.62 - ln(e / 6.112))  # °C
AH     = 216.7 * e / (T + 273.15)                          # g/m³
RH(T,e)= 100 * e / es(T)                                   # %
```

Reference values for tests:

| Input | Expected | Tolerance |
|---|---|---|
| `es(20)` | 23.33 hPa | ±0.10 |
| `td(11.67)` | 9.26 °C | ±0.30 |
| `ah(20, 50)` | 8.63 g/m³ | ±0.20 |
| `ah(20, 100)` | 17.25 g/m³ | ±0.20 |
| `rh_from_vapour(20, 23.33)` | 100 % | ±0.5 |

### 3.2 Indoor moisture balance

Each room has a volume `V` in m³ and an air-change rate in ACH.

```
C_eq = C_out + G / (ACH * V)                  # g/m³, G in g/h
C_in(t+1h) = C_eq + (C_in - C_eq) * exp(-ACH) # one-hour step
```

- `C_out` is the outdoor absolute humidity for that hour.
- `G` is the room moisture production in g/h.
- `ACH` is `ach_open` during an airing, else `ach_closed`.
- Start value: `C_in(0) = C_eq` for the first hour, using `ach_closed`.
  This removes the spin-up artifact and keeps the run deterministic.

Default moisture production `G` by room type:

| Room type | G (g/h) | Note |
|---|---|---|
| living | 80 | two occupants |
| bedroom | 60 | two sleeping occupants |
| bathroom | 40 | baseline, showers add a pulse |
| kitchen | 100 | cooking |
| laundry | 120 | wet room |

Add 300 g/h to the chosen room from 18:00 to 23:59 on each selected laundry
day. A laundry day adds 1.8 kg of water to the room. Add nothing on other days.

Airing: default one window from 07:00 for 20 minutes. `ach_open` = 4.0.
`ach_closed` = 0.6.

Default volume: floor area × 2.4 m ceiling. A 12 m² room is 28.8 m³.

### 3.3 Surface temperature

```
T_out_eff = mean of outdoor temperature over the trailing 3 hours
T_surface = T_in - k * (T_in - T_out_eff)
```

`k` by construction:

| Construction | k | Meaning |
|---|---|---|
| well | 0.12 | insulated, double glazed |
| typical | 0.20 | brick veneer, some insulation |
| poor | 0.30 | single glazed, no wall insulation |

Surface relative humidity:

```
e_in = C_in * (T_in + 273.15) / 216.7
RH_surface = 100 * e_in / es(T_surface)
condensing = T_surface < Td(e_in)
```

### 3.4 Mould index (simplified VTT-style)

Index `M` runs from 0 to 6. It is a growth estimate, not a measurement.

```
RH_crit(T) = clamp(80 + 0.6 * max(0, 20 - T), 80, 95)     # %
temp_factor(T) = 0                          if T < 1 or T > 40
                 1                          if 12 <= T <= 30
                 (T - 1) / 11               if 1 <= T < 12
                 (40 - T) / 10              if 30 < T <= 40
```

Per hour:

```
if RH_surface > RH_crit + 2:
    dM = min(0.06, 0.02 * ((RH_surface - RH_crit) / 10) * temp_factor)
elif RH_surface < 75:
    dM = -0.005
else:
    dM = 0
M = clamp(M + dM, 0, 6)
```

Start index: user value from 0 to 4. Default 0.

Calibration note: at 100 % surface RH and 20 °C the index rises about 1.0 per
day. The VTT curve for pine reaches index 1 in roughly one day at that
humidity. The simplified rate must not exceed that pace.

### 3.5 Risk level

Evaluate the seven-day window:

| Level | Condition |
|---|---|
| severe | `M_end >= 3.0` or `condensation_hours >= 40` |
| high | `M_end >= 2.0` or `condensation_hours >= 20` or (`condensation_hours >= 8` and `peak_rh_surface >= 95`) |
| moderate | `M_end >= 1.0` or `condensation_hours >= 8` or (`condensation_hours >= 2` and `peak_rh_surface >= 90`) |
| low | none of the above |

Apply the first match from the top. A single high surface RH value must not
raise a dry room above `low`. The level must agree with the action. A room at
`high` or `severe` always has an action other than `none`.

### 3.6 Actions

Choose the first matching rule for each room and day:

1. Laundry dries indoors in this room today, and the outdoor drying score is
   `>= 0.6` → `laundry-out`. "Dry the laundry outside. The line is good until
   HH:MM."
2. Bathroom, extractor marked off, and condensation hours in the next 24 hours
   `> 0` → `extract`. "Run the extractor for 20 minutes after each shower."
   Detail: "No extractor? Open the window wide for 20 minutes." Extract at the
   source beats a later airing for a shower room.
3. Condensation hours in the next 24 hours `> 0` and outdoor AH is at least
   1.0 g/m³ below indoor AH → `ventilate`. "Open windows wide at HH:MM for 30
   minutes." Add `tomorrow` or the weekday when the window is not today.
4. Condensation hours in the next 24 hours `> 0` and outdoor AH is not lower →
   `dehumidify`. "Keep the window closed. Run the extractor or dehumidifier."
5. Peak surface RH `>= 85`, no condensation, and indoor temperature `< 19` →
   `heat`. "Raise the room by 2 °C before sunset."
6. Otherwise → `none`. "No action. The room dries itself this week."

The outdoor drying score is `clamp((8.0 - outdoor_ah) / 5.0, 0, 1) * (1 - rain_factor)`,
where `rain_factor = min(1, rain_mm_3h / 2.0)`.

### 3.7 Airing window

Search the next 24 hours for the best two-hour block. Start the search at the
current hour. A block that starts before the current hour is not valid, even if
it scores well.

Score each block:

```
score = (indoor_ah - mean_outdoor_ah) - 1.5 * mean_rain_mm
```

Return the highest non-negative block. Report start, end, mean outdoor AH,
indoor AH and the expected drop as a positive number. If no block is positive,
return `null` and the action becomes `dehumidify`.

### 3.8 Confidence

| Level | Condition | Band on M |
|---|---|---|
| high | the user entered a measured surface temperature | ±0.25 |
| medium | the user entered a measured indoor temperature | ±0.50 |
| low | defaults only | ±1.00 |

Show the band as text, for example `2.4 ± 0.5`.

### 3.9 Spore release index

Deterministic 0–100 hourly spore release pressure for outdoor air and each room,
implemented as pure functions in `mouldrisk/spores.py`. Every index is clamped
to `0..100` before rounding to one decimal place.

Outdoor spore release index for hour `idx`:

```
trailing_rain_mm(idx, 24) = sum(precipMm over max(0, idx-23)..idx)
rh_fall(idx, 3)           = max(0, max(rh over max(0, idx-2)..idx-1, default=rh[idx]) - rh[idx])
wet     = clamp(trailing_rain_mm(idx, 24) / 5.0, 0, 1)
release = clamp(rh_fall(idx, 3) / 15.0, 0, 1)
warm    = clamp(1 - abs(tempC[idx] - 22) / 16, 0, 1)
index   = round(clamp(100 * wet * warm * (0.30 + 0.70 * release), 0, 100), 1)
```

Indoor spore release index for one room hour:

```
reservoir = clamp(mould_index / 3.0, 0, 1)
drying    = clamp((rh_prev - rh_now) / 15.0, 0, 1)
airing    = clamp((ach - 0.6) / 3.4, 0, 1)
index     = round(clamp(100 * reservoir * (0.15 + 0.85 * max(drying, airing)), 0, 100), 1)
```

Constants:

| Constant | Meaning |
|---|---|
| `5.0 mm` | 24-hour rainfall saturating the outdoor wetness term (`wet = 1`) |
| `15.0 %` | RH drop saturating the drying release term (`release = 1`, `drying = 1`) |
| `22 °C`, `16 °C` | Optimal outdoor release temperature and half-width (`warm = 0` at `<= 6 °C` or `>= 38 °C`) |
| `0.30` / `0.70` | Outdoor baseline wet release fraction vs drying-burst release weight |
| `3.0` | Mould index saturating the indoor spore reservoir (`reservoir = 1`) |
| `0.6`, `3.4` | Baseline closed ACH (`0.6`) and span to open ACH (`4.0 - 0.6 = 3.4`) |
| `0.15` / `0.85` | Indoor still-air baseline release fraction vs drying/airing disturbance weight |

Level thresholds:

| Level | Condition |
|---|---|
| low | `index < 20` |
| moderate | `20 <= index < 45` |
| high | `45 <= index < 70` |
| severe | `index >= 70` |

Hourly values are rolled up into 24-hour positional chunks (`date`, `peakIndex`,
`peakTime`, `meanIndex`, plus `wetMm` for outdoor rows). Rooms are sorted by
`peakIndex` descending.

---

## 4. Data sources

| Source | Use | Access |
|---|---|---|
| Open-Meteo forecast | hourly temperature, RH, dew point, rain, wind, cloud, pressure for 7 days | free, no key |
| Open-Meteo geocoding | suburb search and timezone | free, no key |
| VTT / Hukka-Viitanen mould model | growth index shape and critical RH curve | published research |
| WHO indoor air quality guidance | dampness and mould health note | public |
| ASCIA and National Asthma Council | allergy and asthma guidance link | public |

### 4.1 Network rules

- Cache each forecast response in SQLite for 60 minutes.
- If a fetch fails and a cached response exists, serve it with `stale: true` and
  `ageHours`.
- If a fetch fails and no cache exists, return HTTP 503 with
  `{"error":"forecast_unavailable","detail":"...","retryAfterSeconds":60}`.
- Never invent a weather value. Never ship a fake chart.

### 4.2 Recorded fixture

`tests/fixtures/openmeteo-melbourne.json` is a real 168-hour response for
Melbourne, recorded 2026-12-02. Use it in tests. Do not edit its values.

Observed range in that file: temperature 11.3 to 34.2 °C, dew point 2.8 to
18.1 °C.

### 4.3 Offline sample mode

If the live fetch fails and no cache exists, load the recorded fixture. Mark the
response `sample: true`, `source: "Recorded Open-Meteo sample, Melbourne, 2026-12-02"`
and `stale: true`. Show an amber badge with the sample date. Label every chart
with the same note. This keeps the demo honest and usable offline. The app must
never present the sample as current weather.

---

## 5. API contract

All responses are JSON with `Content-Type: application/json; charset=utf-8`.
Errors use `{"error":"code","detail":"text"}`.

### `GET /api/health`
```json
{"status": "ok", "version": "1.0.0"}
```

### `GET /api/geocode?q=<text>`
```json
{"query": "Point Cook", "results": [
  {"name": "Point Cook", "admin1": "Victoria", "country": "Australia",
   "countryCode": "AU", "lat": -37.91482, "lon": 144.75089,
   "timezone": "Australia/Melbourne"}
]}
```
Limit 5 results. Cache for 24 hours. Empty `q` returns 400.

### `GET /api/forecast?lat=<f>&lon=<f>`
```json
{"source": "Open-Meteo", "fetchedAt": "2026-12-02T05:40:00+11:00",
 "timezone": "Australia/Melbourne", "stale": false, "ageHours": 0.2,
 "hours": [{"time": "2026-12-02T00:00", "tempC": 17.7, "rh": 56,
            "dewC": 8.8, "precipMm": 0.0, "windKmh": 9.0, "cloudPct": 40}]}
```
Exactly 168 entries. Reject a missing or out-of-range `lat`/`lon` with 400.

### `GET /api/profile`
```json
{"location": {"name": "Point Cook", "lat": -37.91482, "lon": 144.75089,
              "timezone": "Australia/Melbourne"},
 "household": {"laundryDrying": true, "laundryRoomId": "bedroom-2",
               "laundryDays": ["Mon", "Thu"], "showers": true},
 "rooms": [
   {"id": "bedroom-2", "name": "Bedroom 2", "type": "bedroom",
    "construction": "poor", "areaM2": 12, "tempC": 18.0,
    "airings": [{"start": "07:00", "minutes": 20}],
    "achOpen": 4.0, "achClosed": 0.6, "startIndex": 0,
    "measuredSurfaceC": null, "extractor": true}
 ]}
```
If no profile exists, return the default profile from §6 with HTTP 200 and
`"isDefault": true`.

### `PUT /api/profile`
Replace the whole profile. Validate every field. Invalid input returns 400 with
the field name. Persist to SQLite.

### `POST /api/plan`
Body: `{"lat": -37.9, "lon": 144.75}` (optional when the profile has a location).

```json
{"generatedAt": "2026-12-02T05:41:00+11:00",
 "location": {"name": "Point Cook", "lat": -37.91482, "lon": 144.75089,
              "timezone": "Australia/Melbourne"},
 "outdoor": {"source": "Open-Meteo", "fetchedAt": "...", "stale": false},
 "hero": {"roomId": "bedroom-2", "roomName": "Bedroom 2", "level": "high",
          "index": 2.4, "band": 0.5, "condensationHours": 38,
          "action": {"type": "ventilate",
                     "label": "Open windows wide at 19:00 for 30 minutes",
                     "detail": "Outdoor air is 3.8 g/m3 drier than the room."}},
 "rooms": [
   {"id": "bedroom-2", "name": "Bedroom 2", "level": "high",
    "index": 2.4, "band": 0.5, "confidence": "medium",
    "condensationHours": 38, "peakSurfaceRh": 94.1,
    "meanSurfaceC": 16.9, "indoorDewC": 12.1,
    "days": [{"date": "2026-12-02", "condensationHours": 6,
              "peakSurfaceRh": 93.0, "indexEnd": 0.8,
              "minSurfaceC": 15.9, "actionType": "ventilate"}],
    "hours": [{"time": "2026-12-02T00:00", "surfaceC": 16.2,
               "surfaceRh": 88.4, "condensing": false, "mouldIndex": 0.2,
               "ach": 0.6}]}
 ],
 "airingWindow": {"start": "2026-12-02T19:00", "end": "2026-12-02T21:00",
             "outdoorAh": 7.4, "indoorAh": 11.2, "dropAh": 3.8,
             "rainMm": 0.0},
 "sporecast": {"level": "moderate",
               "summary": "Outdoor spore release peaks at 26/100 on Mon 01:00, after 0.6 mm of rain in the previous 24 hours.",
               "peak": {"time": "2026-12-07T01:00", "index": 26.2, "level": "moderate"},
               "outdoor": {"level": "moderate",
                           "days": [{"date": "2026-12-02", "peakIndex": 0.0,
                                     "peakTime": "2026-12-02T00:00",
                                     "meanIndex": 0.0, "wetMm": 0.0}]},
               "rooms": [{"id": "bathroom", "name": "Bathroom", "level": "severe",
                          "peakIndex": 72.5, "peakTime": "2026-12-08T09:00",
                          "meanIndex": 15.3, "reservoir": 1.0,
                          "days": [{"date": "2026-12-02", "peakIndex": 1.3,
                                    "peakTime": "2026-12-02T08:00",
                                    "meanIndex": 0.6}]}],
               "note": "Spore pressure is a model estimate from rain, humidity and the mould index. It is not a spore count."},
 "limits": ["Surface temperature is an estimate, not a measurement.",
            "The mould index is a model output, not a lab result."]}
```
`rooms[].hours` has 168 entries. `days` has 7 entries. Sort rooms by risk,
highest first.

### `GET /api/evidence` and `POST /api/evidence`
```json
{"items": [{"id": 1, "at": "2026-12-02T07:12:00+11:00", "roomId": "bedroom-2",
            "kind": "condensation", "note": "Water on the window frame.",
            "value": 1}]}
```
`kind` is one of `condensation`, `mould`, `smell`, `action`, `other`.
`note` is 1 to 500 characters. Timestamps use the server clock.

### `GET /api/evidence.csv`
Return `text/csv` with header
`at,room_id,room_name,kind,value,note`. Escape quotes and commas.

---

## 6. Default profile

Three rooms. The defaults must produce a non-trivial plan against the recorded
Melbourne fixture, so the demo shows a real decision.

| id | name | type | construction | area | temp | airings | extractor |
|---|---|---|---|---|---|---|---|
| bedroom-2 | Bedroom 2 | bedroom | poor | 12 m² | 18.0 °C | 07:00 × 20 min, 18:30 × 20 min | true |
| bathroom | Bathroom | bathroom | poor | 6 m² | 19.0 °C | 07:30 × 15 min | false |
| living | Living room | living | well | 24 m² | 22.0 °C | 07:00 × 30 min, 17:00 × 20 min | true |

Household: `laundryDrying: true`, `laundryRoomId: "bedroom-2"`,
`laundryDays: ["Mon", "Thu"]`.

Laundry moisture: on each selected day, add 300 g/h from 18:00 to 23:59 to the
laundry room. That is 1.8 kg of water per wash day. A daily wash is not
realistic and makes the demo look alarmist.
Location: Point Cook, Victoria.

Bathroom shower pulses: 07:00 and 19:30, each 400 g over one hour, when the
household profile has `showers: true` (default true).

---

## 7. UI requirements

Lane P. Python standard library only at runtime. Static front-end with ES
modules. No build step. No runtime CDN. No chart library.

### 7.1 Palette

Use the shared dark tokens, with a cold-damp accent set. Do not use the default
purple gradient.

```
--accent: #35d0c0;  --accent-2: #5aa9ff;
--success: #3ddc97; --warn: #ffb020; --danger: #ff5c7a;
```

Background stays `#07090f`. Surfaces use the shared token values.

### 7.2 Layout

1. Topbar: logo mark, name, data badge with source and last updated, theme
   toggle, settings button.
2. Hero: decision sentence, one-line reason, primary button
   `Show next airing window`, and one big statistic (worst room index and band).
3. Hero visual: 168-hour surface RH chart for the selected room, with the
   critical RH curve. Below it, a 7-day condensation-hours strip for all rooms.
4. Bento: 5 cards.
   - Worst room: level, index, condensation hours, action.
   - Rooms: one row per room with a text level, hours and action.
   - Next airing window: the best block, or the reason there is none. Show the
     weekday when the block is not today. Label it `Next airing window`.
   - Drivers: outdoor dew point and rain sparkline, with a text table.
   - Evidence log: add a note, list the last five, export CSV.
5. Footer: sources, model note, licence, disclaimer.
6. Settings drawer: location search, room editor, laundry toggle.

Mobile first at 390 px. One column. The primary button is visible without
scrolling. No horizontal overflow at 390 px.

### 7.3 Chart fallback

Every chart has a `<table>` fallback inside `<details><summary>Data table</summary>`.
The table is real, not `sr-only` only. A screen reader user and a no-JS user both
get the numbers.

### 7.4 Game layer

- One quest: the top action for the worst room. `+20 XP`. `Mark done` and
  `Skip today` are always visible.
- Streak counts consecutive days with a completed quest.
- Badges: `first-action`, `airing-pro`, `week-watch` (three days), `evidence`
  (first log entry).
- Store in `localStorage` under `arcade-utility:mouldrisk:v1`.
- No sound. No confetti on load. No XP for page views.
- The full plan works with the game layer ignored.

### 7.5 States

- Loading: skeleton cards, no spinner over content.
- Empty: "No rooms yet. Add a room to see its risk." with one action.
- Error: what failed, why, and one retry button.
- Stale data: amber badge "Cached 3 h ago" with the timestamp.

### 7.6 Accessibility

- WCAG AA contrast, 44 px touch targets, visible focus rings.
- Level is always text, never colour alone.
- `prefers-reduced-motion: reduce` removes non-essential motion.
- Full keyboard path. Escape closes the settings drawer.

---

## 8. File layout

```
mouldrisk/
  mouldrisk/
    __init__.py          # __version__
    __main__.py          # argparse: --port, --host, --db
    psychro.py           # es, vapour_pressure, dew_point, absolute_humidity
    model.py             # room simulation, mould index, actions, airing window
    spores.py            # outdoor and indoor spore release index and 7-day rollup
    weather.py           # Open-Meteo client, cache, stale handling
    geo.py               # geocoding client and cache
    store.py             # SQLite: profile, forecast cache, geocode cache, evidence
    server.py            # stdlib ThreadingHTTPServer and router
    static/
      index.html
      tokens.css
      styles.css
      app.js
      components/chart.js
      components/sporecast.js
      components/quest.js
      components/toast.js
      components/format.js
  tests/
    fixtures/openmeteo-melbourne.json
    test_psychro.py
    test_model.py
    test_spores.py
    test_store.py
    test_weather.py
    test_server.py
  run.py
  SPEC.md
  README.md
  LICENSE
  .gitignore
  docs/
    logo.png
    screenshots/hero-desktop.png
    screenshots/hero-mobile.png
    screenshots/manifest.json
```

`run.py` is a thin launcher, as in `thunderwatch`.

---

## 9. Acceptance criteria

The build is accepted only when every item passes. I re-run each one myself.

| # | Check | Command | Pass condition |
|---|---|---|---|
| 1 | Tests | `py -3 -m unittest discover -s tests -v` | 0 failures, at least 30 tests |
| 2 | Server starts | `py -3 run.py --port 8099` | prints the URL, exits 0 on Ctrl+C |
| 3 | Health | `curl http://127.0.0.1:8099/api/health` | 200 and `status: ok` |
| 4 | Index | `curl http://127.0.0.1:8099/` | 200 and contains `mouldrisk` |
| 5 | Forecast | `curl "http://127.0.0.1:8099/api/forecast?lat=-37.91&lon=144.75"` | 168 hours, real values |
| 6 | Plan | `curl -X POST http://127.0.0.1:8099/api/plan` | hero room present, 168 hourly rows per room, 7 days |
| 7 | Psychro | `py -3 -c "from mouldrisk import psychro; print(psychro.es(20))"` | 23.3 ± 0.1 |
| 8 | Mould index | unit test | rises above 0 only when RH exceeds the critical curve |
| 9 | Action rule | unit test | a dry outdoor night selects `ventilate`; a wet outdoor day selects `dehumidify` |
| 10 | Visual gate | `node .../gui-audit.mjs --url http://127.0.0.1:8099 --tier B --out docs/screenshots --repo .` | 0 hard failures |
| 11 | Screenshots | file check | `hero-desktop.png` and `hero-mobile.png` exist and are not identical |
| 12 | No CDN | `grep -R "https://" mouldrisk/static` | no script or style URL |
| 13 | README | file check | all sections from §10 present |
| 14 | Logo | file check | `docs/logo.png` under 500 KB, or `docs/logo.svg` with a note |
| 15 | Bundle | sum of static JS and CSS | under 120 KB raw |
| 16 | Airing time | `POST /api/plan` twice, 2 s apart | `airingWindow.start` is at or after the current hour |
| 17 | Level honesty | unit test | a room with 0 condensation hours and `M_end < 1.0` is `low` or `moderate`, never `high` |
| 18 | Action agreement | unit test | `high` and `severe` rooms never return the `none` action |

---

## 10. README sections

`docs/logo.png`, H1 `mouldrisk`, one-line pitch, badges, hero screenshot, then:

`## Why this exists`, `## Features`, `## Quick start`, `## Screenshots`,
`## Data sources`, `## How it works`, `## Limits`, `## License`.

The "How it works" section states the four model steps and cites VTT and WHO.
The "Limits" section states that surface temperature is an estimate, that the
index is not a lab result, and that the tool gives no legal or medical advice.

---

## 11. Constraints for the implementation

- Python 3.10 or newer. Standard library only. No pip install.
- No JavaScript framework. No build step. ES modules in the browser.
- `sqlite3` for storage. Default database path `.var/mouldrisk.db`.
- Every model function is pure and unit-testable.
- Keep every number traceable to an input. No random values.
- The server must not require network access to start.
- Use `zoneinfo` for the location timezone. Fall back to UTC with a warning.
- Write `docs/screenshots/manifest.json` with URL, viewports, tier, git SHA,
  timestamp and tool versions.
- Commit all work in one or a few clear commits. Do not commit `.var/` or
  `__pycache__/`.

---

## 12. Success metric

A household cuts condensation hours in one room. Target: the flagged room
reaches a mould index below the growth threshold within two weeks of following
the action.

Validation plan: compare the model's daily level with a user's logged
condensation observations. Report agreement after 21 days. Do not claim
accuracy before that.