"""Standard-library HTTP server and JSON/CSV/static router for mouldrisk."""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mouldrisk import __version__
from mouldrisk.geo import GeoClient, GeocodeUnavailableError
from mouldrisk.model import (
    CONSTRUCTION_K,
    DEFAULT_LAUNDRY_DAYS,
    ROOM_MOISTURE_G_PER_H,
    WEEKDAYS,
    build_plan,
    current_hour_index,
    default_profile,
)
from mouldrisk.store import Store
from mouldrisk.weather import ForecastUnavailableError, WeatherClient, now_iso

STATIC_DIR = Path(__file__).resolve().parent / "static"
DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
EVIDENCE_KINDS = frozenset({"condensation", "mould", "smell", "action", "other"})
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
ROOM_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")
WEEKDAY_CANON: dict[str, str] = {day.lower(): day for day in WEEKDAYS}


class ValidationError(ValueError):
    """Raised when an API payload fails field validation."""

    def __init__(self, field: str, detail: str) -> None:
        super().__init__(detail)
        self.field = field
        self.detail = detail


def validate_lat_lon(lat: Any, lon: Any) -> tuple[float, float]:
    """Validate latitude and longitude coordinates."""
    try:
        lat_f = float(lat)
    except (TypeError, ValueError) as exc:
        raise ValidationError("lat", "Latitude must be a number between -90 and 90.") from exc
    try:
        lon_f = float(lon)
    except (TypeError, ValueError) as exc:
        raise ValidationError("lon", "Longitude must be a number between -180 and 180.") from exc
    if not (-90.0 <= lat_f <= 90.0):
        raise ValidationError("lat", "Latitude must be between -90 and 90.")
    if not (-180.0 <= lon_f <= 180.0):
        raise ValidationError("lon", "Longitude must be between -180 and 180.")
    return lat_f, lon_f


def validate_profile(data: Any) -> dict[str, Any]:
    """Validate and normalize a full household profile payload."""
    if not isinstance(data, dict):
        raise ValidationError("profile", "Profile must be a JSON object.")

    loc = data.get("location")
    if not isinstance(loc, dict):
        raise ValidationError("location", "Location must be an object.")
    loc_name = str(loc.get("name") or "").strip()
    if not loc_name or len(loc_name) > 120:
        raise ValidationError("location.name", "Location name must be 1 to 120 characters.")
    lat, lon = validate_lat_lon(loc.get("lat"), loc.get("lon"))
    tz_name = str(loc.get("timezone") or "UTC").strip() or "UTC"
    clean_location = {
        "name": loc_name,
        "admin1": str(loc.get("admin1") or "").strip(),
        "country": str(loc.get("country") or "").strip(),
        "lat": lat,
        "lon": lon,
        "timezone": tz_name,
    }

    hh = data.get("household")
    if not isinstance(hh, dict):
        raise ValidationError("household", "Household must be an object.")
    laundry_drying = hh.get("laundryDrying", False)
    if not isinstance(laundry_drying, bool):
        raise ValidationError("household.laundryDrying", "laundryDrying must be a boolean.")
    showers = hh.get("showers", True)
    if not isinstance(showers, bool):
        raise ValidationError("household.showers", "showers must be a boolean.")
    laundry_room_id = hh.get("laundryRoomId")
    if laundry_room_id is not None and not isinstance(laundry_room_id, str):
        raise ValidationError("household.laundryRoomId", "laundryRoomId must be a string or null.")
    laundry_days = _validate_laundry_days(hh.get("laundryDays"))

    rooms_raw = data.get("rooms")
    if not isinstance(rooms_raw, list):
        raise ValidationError("rooms", "Rooms must be a list.")
    if len(rooms_raw) > 12:
        raise ValidationError("rooms", "At most 12 rooms are supported.")

    clean_rooms: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, room in enumerate(rooms_raw):
        prefix = f"rooms[{idx}]"
        if not isinstance(room, dict):
            raise ValidationError(prefix, "Each room must be an object.")
        rid = str(room.get("id") or "").strip()
        if not ROOM_ID_RE.match(rid):
            raise ValidationError(f"{prefix}.id", "Room id must match [a-zA-Z0-9_-]{1,48}.")
        if rid in seen_ids:
            raise ValidationError(f"{prefix}.id", f"Duplicate room id: {rid}.")
        seen_ids.add(rid)

        rname = str(room.get("name") or "").strip()
        if not rname or len(rname) > 80:
            raise ValidationError(f"{prefix}.name", "Room name must be 1 to 80 characters.")

        rtype = str(room.get("type") or "")
        if rtype not in ROOM_MOISTURE_G_PER_H:
            raise ValidationError(
                f"{prefix}.type",
                f"Room type must be one of {sorted(ROOM_MOISTURE_G_PER_H)}.",
            )

        construction = str(room.get("construction") or "")
        if construction not in CONSTRUCTION_K:
            raise ValidationError(
                f"{prefix}.construction",
                f"Construction must be one of {sorted(CONSTRUCTION_K)}.",
            )

        area = _validate_float_range(room.get("areaM2"), 2.0, 200.0, f"{prefix}.areaM2")
        temp_c = _validate_float_range(room.get("tempC"), 5.0, 35.0, f"{prefix}.tempC")
        ach_open = _validate_float_range(
            room.get("achOpen", 4.0), 0.5, 20.0, f"{prefix}.achOpen"
        )
        ach_closed = _validate_float_range(
            room.get("achClosed", 0.6), 0.1, 5.0, f"{prefix}.achClosed"
        )
        start_idx = _validate_float_range(
            room.get("startIndex", 0.0), 0.0, 4.0, f"{prefix}.startIndex"
        )

        measured_surf_raw = room.get("measuredSurfaceC")
        measured_surf: float | None
        if measured_surf_raw is None or measured_surf_raw == "":
            measured_surf = None
        else:
            measured_surf = _validate_float_range(
                measured_surf_raw, -10.0, 45.0, f"{prefix}.measuredSurfaceC"
            )

        measured_temp = room.get("measuredTemp", False)
        if not isinstance(measured_temp, bool):
            raise ValidationError(f"{prefix}.measuredTemp", "measuredTemp must be a boolean.")

        extractor = room.get("extractor", True)
        if not isinstance(extractor, bool):
            raise ValidationError(f"{prefix}.extractor", "extractor must be a boolean.")

        airings_raw = room.get("airings", [])
        if not isinstance(airings_raw, list) or len(airings_raw) > 8:
            raise ValidationError(f"{prefix}.airings", "airings must be a list of up to 8 items.")
        clean_airings: list[dict[str, Any]] = []
        for a_idx, airing in enumerate(airings_raw):
            a_prefix = f"{prefix}.airings[{a_idx}]"
            if not isinstance(airing, dict):
                raise ValidationError(a_prefix, "Each airing must be an object.")
            start_str = str(airing.get("start") or "")
            if not HHMM_RE.match(start_str):
                raise ValidationError(f"{a_prefix}.start", "Airing start must be HH:MM.")
            minutes = _validate_int_range(
                airing.get("minutes"), 1, 240, f"{a_prefix}.minutes"
            )
            clean_airings.append({"start": start_str, "minutes": minutes})

        clean_rooms.append(
            {
                "id": rid,
                "name": rname,
                "type": rtype,
                "construction": construction,
                "areaM2": round(area, 2),
                "tempC": round(temp_c, 1),
                "airings": clean_airings,
                "achOpen": round(ach_open, 2),
                "achClosed": round(ach_closed, 2),
                "startIndex": round(start_idx, 2),
                "measuredTemp": measured_temp,
                "measuredSurfaceC": round(measured_surf, 1) if measured_surf is not None else None,
                "extractor": extractor,
            }
        )

    if laundry_room_id and seen_ids and laundry_room_id not in seen_ids:
        raise ValidationError(
            "household.laundryRoomId",
            "laundryRoomId must match one of the configured room ids.",
        )

    return {
        "location": clean_location,
        "household": {
            "laundryDrying": laundry_drying,
            "laundryRoomId": laundry_room_id if seen_ids else None,
            "laundryDays": laundry_days,
            "showers": showers,
        },
        "rooms": clean_rooms,
    }


def _validate_laundry_days(raw: Any) -> list[str]:
    """Validate household.laundryDays: Mon..Sun only, deduped, at most 7."""
    if raw is None:
        return list(DEFAULT_LAUNDRY_DAYS)
    if not isinstance(raw, list):
        raise ValidationError(
            "household.laundryDays",
            "laundryDays must be a list of weekday names (Mon to Sun).",
        )
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValidationError(
                "household.laundryDays",
                "Each laundry day must be a weekday name from Mon to Sun.",
            )
        canon = WEEKDAY_CANON.get(item.strip().lower())
        if canon is None:
            raise ValidationError(
                "household.laundryDays",
                f"Unknown weekday {item!r}. Use Mon, Tue, Wed, Thu, Fri, Sat, or Sun.",
            )
        if canon not in seen:
            seen.add(canon)
            cleaned.append(canon)
    return cleaned[:7]


def _validate_float_range(value: Any, lo: float, hi: float, field: str) -> float:
    if isinstance(value, bool):
        raise ValidationError(field, f"{field} must be a number between {lo} and {hi}.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(field, f"{field} must be a number between {lo} and {hi}.") from exc
    if not (lo <= num <= hi):
        raise ValidationError(field, f"{field} must be between {lo} and {hi}.")
    return num


def _validate_int_range(value: Any, lo: int, hi: int, field: str) -> int:
    if isinstance(value, bool):
        raise ValidationError(field, f"{field} must be an integer between {lo} and {hi}.")
    try:
        num = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(field, f"{field} must be an integer between {lo} and {hi}.") from exc
    if not (lo <= num <= hi):
        raise ValidationError(field, f"{field} must be between {lo} and {hi}.")
    return num


class MouldRiskApp:
    """Application container holding store and external API clients."""

    def __init__(
        self,
        store: Store,
        weather_client: WeatherClient | None = None,
        geo_client: GeoClient | None = None,
    ) -> None:
        self.store = store
        self.weather = weather_client or WeatherClient(store)
        self.geo = geo_client or GeoClient(store)

    def current_profile(self) -> tuple[dict[str, Any], bool]:
        """Return (profile, is_default)."""
        stored = self.store.get_profile()
        if stored is not None:
            hh = stored.setdefault("household", {})
            if "laundryDays" not in hh or hh["laundryDays"] is None:
                hh["laundryDays"] = list(DEFAULT_LAUNDRY_DAYS)
            return stored, False
        return default_profile(), True

    def room_name_map(self) -> dict[str, str]:
        profile, _ = self.current_profile()
        return {r["id"]: r["name"] for r in profile.get("rooms", [])}


class MouldRiskHandler(BaseHTTPRequestHandler):
    """HTTP request handler for mouldrisk API and static files."""

    app: MouldRiskApp

    def log_message(self, format: str, *args: Any) -> None:
        # Quiet default stderr request noise during tests and CLI runs.
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(
        self,
        status: int,
        code: str,
        detail: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {"error": code, "detail": detail}
        if extra:
            payload.update(extra)
        self._send_json(status, payload)

    def _read_json_body(self, allow_empty: bool = False) -> Any:
        length_hdr = self.headers.get("Content-Length")
        length = int(length_hdr) if length_hdr and length_hdr.isdigit() else 0
        if length == 0:
            if allow_empty:
                return {}
            raise ValidationError("body", "Request body is required.")
        if length > 256 * 1024:
            raise ValidationError("body", "Request body exceeds 256 KB limit.")
        raw = self.rfile.read(length)
        if not raw.strip() and allow_empty:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationError("body", f"Invalid JSON body: {exc}") from exc

    def _serve_file(self, base_dir: Path, rel_path: str) -> None:
        target = (base_dir / rel_path).resolve()
        base_resolved = base_dir.resolve()
        try:
            target.relative_to(base_resolved)
        except ValueError:
            self._send_error_json(HTTPStatus.FORBIDDEN, "forbidden", "Invalid path.")
            return
        if not target.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, "not_found", "Resource not found.")
            return

        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".svg":
            ctype = "image/svg+xml"
        elif not ctype:
            ctype = "application/octet-stream"

        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "version": __version__})
            return

        if path == "/api/geocode":
            self._handle_geocode(qs)
            return

        if path == "/api/forecast":
            self._handle_forecast(qs)
            return

        if path == "/api/profile":
            profile, is_default = self.app.current_profile()
            out = dict(profile)
            if is_default:
                out["isDefault"] = True
            self._send_json(HTTPStatus.OK, out)
            return

        if path == "/api/evidence":
            self._handle_evidence_list()
            return

        if path == "/api/evidence.csv":
            self._handle_evidence_csv()
            return

        if path in ("/", "/index.html"):
            self._serve_file(STATIC_DIR, "index.html")
            return

        if path.startswith("/static/"):
            self._serve_file(STATIC_DIR, path[len("/static/") :])
            return

        if path == "/docs/logo.png":
            self._serve_file(DOCS_DIR, "logo.png")
            return

        # Convenience root-relative paths for static assets
        rel = path.lstrip("/")
        if rel and not rel.startswith("api/"):
            candidate = (STATIC_DIR / rel).resolve()
            if candidate.is_file():
                self._serve_file(STATIC_DIR, rel)
                return

        self._send_error_json(HTTPStatus.NOT_FOUND, "not_found", f"No route for {path}")

    def do_PUT(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/profile":
            self._send_error_json(
                HTTPStatus.NOT_FOUND, "not_found", f"No route for {parsed.path}"
            )
            return
        try:
            body = self._read_json_body(allow_empty=False)
            profile = validate_profile(body)
        except ValidationError as exc:
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "validation_error",
                exc.detail,
                {"field": exc.field},
            )
            return

        tz_name = profile["location"].get("timezone", "UTC")
        self.app.store.save_profile(profile, now_iso(tz_name))
        out = dict(profile)
        out["isDefault"] = False
        self._send_json(HTTPStatus.OK, out)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/plan":
            self._handle_plan()
            return
        if parsed.path == "/api/evidence":
            self._handle_evidence_create()
            return
        self._send_error_json(
            HTTPStatus.NOT_FOUND, "not_found", f"No route for {parsed.path}"
        )

    def _handle_geocode(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0].strip()
        if not q:
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "invalid_query",
                "Query parameter q must not be empty.",
                {"field": "q"},
            )
            return
        try:
            results = self.app.geo.search(q)
        except GeocodeUnavailableError as exc:
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "geocode_unavailable",
                str(exc),
                {"retryAfterSeconds": 60},
            )
            return
        self._send_json(HTTPStatus.OK, {"query": q, "results": results})

    def _handle_forecast(self, qs: dict[str, list[str]]) -> None:
        lat_raw = (qs.get("lat") or [None])[0]
        lon_raw = (qs.get("lon") or [None])[0]
        try:
            lat, lon = validate_lat_lon(lat_raw, lon_raw)
        except ValidationError as exc:
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "invalid_coordinates",
                exc.detail,
                {"field": exc.field},
            )
            return
        try:
            forecast = self.app.weather.get_forecast(lat, lon)
        except ForecastUnavailableError as exc:
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "forecast_unavailable",
                str(exc),
                {"retryAfterSeconds": 60},
            )
            return
        self._send_json(HTTPStatus.OK, forecast)

    def _handle_plan(self) -> None:
        try:
            body = self._read_json_body(allow_empty=True)
            if not isinstance(body, dict):
                raise ValidationError("body", "Plan request body must be a JSON object.")
            profile, _ = self.app.current_profile()
            loc = dict(profile["location"])
            if "lat" in body or "lon" in body:
                lat, lon = validate_lat_lon(body.get("lat"), body.get("lon"))
                loc["lat"] = lat
                loc["lon"] = lon
            else:
                lat, lon = validate_lat_lon(loc.get("lat"), loc.get("lon"))
        except ValidationError as exc:
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "validation_error",
                exc.detail,
                {"field": exc.field},
            )
            return

        try:
            forecast = self.app.weather.get_forecast(lat, lon)
        except ForecastUnavailableError as exc:
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "forecast_unavailable",
                str(exc),
                {"retryAfterSeconds": 60},
            )
            return

        plan_profile = dict(profile)
        plan_profile["location"] = loc
        tz_name = forecast.get("timezone") or loc.get("timezone") or "UTC"
        generated_at = now_iso(tz_name)
        now_idx = current_hour_index(forecast["hours"], generated_at)
        plan = build_plan(
            plan_profile,
            forecast,
            generated_at=generated_at,
            current_hour_idx=now_idx,
        )
        self._send_json(HTTPStatus.OK, plan)

    def _handle_evidence_list(self) -> None:
        items = self.app.store.list_evidence()
        room_names = self.app.room_name_map()
        for item in items:
            item["roomName"] = room_names.get(item["roomId"], item["roomId"])
        self._send_json(HTTPStatus.OK, {"items": items})

    def _handle_evidence_create(self) -> None:
        try:
            body = self._read_json_body(allow_empty=False)
            if not isinstance(body, dict):
                raise ValidationError("body", "Evidence entry must be a JSON object.")
            room_id = str(body.get("roomId") or "").strip()
            if not room_id or not ROOM_ID_RE.match(room_id):
                raise ValidationError("roomId", "roomId must be a valid room identifier.")
            kind = str(body.get("kind") or "").strip()
            if kind not in EVIDENCE_KINDS:
                raise ValidationError(
                    "kind",
                    f"kind must be one of {sorted(EVIDENCE_KINDS)}.",
                )
            note = str(body.get("note") or "").strip()
            if not (1 <= len(note) <= 500):
                raise ValidationError("note", "note must be 1 to 500 characters.")
            val_raw = body.get("value", 1)
            value = _validate_float_range(val_raw, 0.0, 1000.0, "value")
        except ValidationError as exc:
            self._send_error_json(
                HTTPStatus.BAD_REQUEST,
                "validation_error",
                exc.detail,
                {"field": exc.field},
            )
            return

        profile, _ = self.app.current_profile()
        tz_name = profile["location"].get("timezone", "UTC")
        clean_val: int | float = int(value) if value.is_integer() else value
        item = self.app.store.add_evidence(
            at=now_iso(tz_name),
            room_id=room_id,
            kind=kind,
            note=note,
            value=clean_val,
        )
        room_names = self.app.room_name_map()
        item["roomName"] = room_names.get(item["roomId"], item["roomId"])
        self._send_json(HTTPStatus.CREATED, item)

    def _handle_evidence_csv(self) -> None:
        items = self.app.store.list_evidence()
        room_names = self.app.room_name_map()
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(["at", "room_id", "room_name", "kind", "value", "note"])
        for item in reversed(items):
            writer.writerow(
                [
                    item["at"],
                    item["roomId"],
                    room_names.get(item["roomId"], item["roomId"]),
                    item["kind"],
                    item["value"],
                    item["note"],
                ]
            )
        data = buf.getvalue().encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header(
            "Content-Disposition", 'attachment; filename="mouldrisk-evidence.csv"'
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8099,
    store: Store | None = None,
    weather_client: WeatherClient | None = None,
    geo_client: GeoClient | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer without touching the network."""
    db_store = store or Store()
    app = MouldRiskApp(db_store, weather_client=weather_client, geo_client=geo_client)

    class BoundHandler(MouldRiskHandler):
        pass

    BoundHandler.app = app
    server = ThreadingHTTPServer((host, port), BoundHandler)
    server.daemon_threads = True
    return server
