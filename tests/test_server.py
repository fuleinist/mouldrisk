"""Offline HTTP integration tests for mouldrisk.server."""

from __future__ import annotations

import csv
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from mouldrisk.geo import GeoClient
from mouldrisk.model import default_profile
from mouldrisk.server import create_server
from mouldrisk.store import Store
from mouldrisk.weather import WeatherClient

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openmeteo-melbourne.json"


class TestServer(unittest.TestCase):
    def setUp(self) -> None:
        self.raw_fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.store = Store(":memory:")
        self.weather = WeatherClient(
            self.store,
            fetcher=lambda _url, _t: self.raw_fixture,
        )
        self.geo = GeoClient(
            self.store,
            fetcher=lambda _url, _t: {
                "results": [
                    {
                        "name": "Point Cook",
                        "admin1": "Victoria",
                        "country": "Australia",
                        "country_code": "AU",
                        "latitude": -37.91482,
                        "longitude": 144.75089,
                        "timezone": "Australia/Melbourne",
                    }
                ]
            },
        )
        self.server = create_server(
            host="127.0.0.1",
            port=0,
            store=self.store,
            weather_client=self.weather,
            geo_client=self.geo,
        )
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.store.close()
        self.thread.join(timeout=2.0)

    def _request(
        self,
        path: str,
        method: str = "GET",
        body: Any = None,
    ) -> tuple[int, dict[str, str], bytes]:
        data: bytes | None = None
        headers: dict[str, str] = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers.items()), err.read()

    def test_health_and_index(self) -> None:
        status, headers, raw = self._request("/api/health")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload, {"status": "ok", "version": "1.0.0"})

        idx_status, _, idx_raw = self._request("/")
        self.assertEqual(idx_status, 200)
        self.assertIn("mouldrisk", idx_raw.decode("utf-8"))

    def test_forecast_valid_and_invalid_coords(self) -> None:
        status, _, raw = self._request("/api/forecast?lat=-37.91&lon=144.75")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(len(data["hours"]), 168)
        self.assertEqual(data["source"], "Open-Meteo")

        bad_status, _, bad_raw = self._request("/api/forecast?lat=999&lon=144.75")
        self.assertEqual(bad_status, 400)
        self.assertIn("error", json.loads(bad_raw.decode("utf-8")))

        missing_status, _, _ = self._request("/api/forecast")
        self.assertEqual(missing_status, 400)

    def test_geocode_valid_and_empty_query(self) -> None:
        status, _, raw = self._request("/api/geocode?q=Point+Cook")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(data["query"], "Point Cook")
        self.assertEqual(len(data["results"]), 1)

        empty_status, _, _ = self._request("/api/geocode?q=")
        self.assertEqual(empty_status, 400)

    def test_profile_get_put_and_validation(self) -> None:
        status, _, raw = self._request("/api/profile")
        self.assertEqual(status, 200)
        prof = json.loads(raw.decode("utf-8"))
        self.assertTrue(prof.get("isDefault"))
        self.assertEqual(len(prof["rooms"]), 3)

        updated = default_profile()
        updated["rooms"][0]["tempC"] = 20.5
        updated["rooms"][0]["measuredTemp"] = True
        put_status, _, put_raw = self._request("/api/profile", method="PUT", body=updated)
        self.assertEqual(put_status, 200)
        saved = json.loads(put_raw.decode("utf-8"))
        self.assertFalse(saved.get("isDefault"))
        self.assertEqual(saved["rooms"][0]["tempC"], 20.5)

        bad = default_profile()
        bad["rooms"][0]["construction"] = "straw"
        err_status, _, err_raw = self._request("/api/profile", method="PUT", body=bad)
        self.assertEqual(err_status, 400)
        err_json = json.loads(err_raw.decode("utf-8"))
        self.assertEqual(err_json["field"], "rooms[0].construction")

    def test_plan_with_body_and_empty_body(self) -> None:
        status, _, raw = self._request(
            "/api/plan", method="POST", body={"lat": -37.91, "lon": 144.75}
        )
        self.assertEqual(status, 200)
        plan = json.loads(raw.decode("utf-8"))
        self.assertIsNotNone(plan["hero"])
        self.assertIn("airingWindow", plan)
        self.assertNotIn("tonight", plan)
        self.assertEqual(len(plan["rooms"]), 3)
        for r in plan["rooms"]:
            self.assertEqual(len(r["days"]), 7)
            self.assertEqual(len(r["hours"]), 168)
            if r["level"] in ("high", "severe"):
                self.assertNotEqual(r["action"]["type"], "none")
        self.assertGreater(len({r["level"] for r in plan["rooms"]}), 1)

        # Empty body POST (SPEC section 9 check #6)
        req = urllib.request.Request(f"{self.base_url}/api/plan", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            self.assertEqual(resp.status, 200)
            plan2 = json.loads(resp.read().decode("utf-8"))
            self.assertIsNotNone(plan2["hero"])
            self.assertIn("airingWindow", plan2)

    def test_plan_includes_sporecast(self) -> None:
        status, _, raw = self._request(
            "/api/plan", method="POST", body={"lat": -37.91, "lon": 144.75}
        )
        self.assertEqual(status, 200)
        plan = json.loads(raw.decode("utf-8"))
        self.assertIn("sporecast", plan)
        sporecast = plan["sporecast"]
        self.assertEqual(len(sporecast["outdoor"]["days"]), 7)
        self.assertEqual(len(sporecast["rooms"]), 3)

    def test_profile_laundry_days_validation_and_dedupe(self) -> None:
        # Default profile includes laundryDays ["Mon", "Thu"]
        status, _, raw = self._request("/api/profile")
        self.assertEqual(status, 200)
        prof = json.loads(raw.decode("utf-8"))
        self.assertEqual(prof["household"]["laundryDays"], ["Mon", "Thu"])

        # Case normalization and deduplication
        updated = default_profile()
        updated["household"]["laundryDays"] = ["mon", "Thu", "MON", "sat", "Thu"]
        put_st, _, put_raw = self._request("/api/profile", method="PUT", body=updated)
        self.assertEqual(put_st, 200)
        saved = json.loads(put_raw.decode("utf-8"))
        self.assertEqual(saved["household"]["laundryDays"], ["Mon", "Thu", "Sat"])

        # Empty list is valid
        updated["household"]["laundryDays"] = []
        empty_st, _, empty_raw = self._request("/api/profile", method="PUT", body=updated)
        self.assertEqual(empty_st, 200)
        self.assertEqual(json.loads(empty_raw.decode("utf-8"))["household"]["laundryDays"], [])

        # Unknown weekday rejected with 400 and field name
        bad = default_profile()
        bad["household"]["laundryDays"] = ["Mon", "Funday"]
        bad_st, _, bad_raw = self._request("/api/profile", method="PUT", body=bad)
        self.assertEqual(bad_st, 400)
        bad_json = json.loads(bad_raw.decode("utf-8"))
        self.assertEqual(bad_json["field"], "household.laundryDays")

        # Full weekday name rejected (must be Mon..Sun)
        bad2 = default_profile()
        bad2["household"]["laundryDays"] = ["Monday"]
        bad2_st, _, bad2_raw = self._request("/api/profile", method="PUT", body=bad2)
        self.assertEqual(bad2_st, 400)
        self.assertEqual(json.loads(bad2_raw.decode("utf-8"))["field"], "household.laundryDays")

        # Non-list rejected
        bad3 = default_profile()
        bad3["household"]["laundryDays"] = "Mon,Thu"
        bad3_st, _, bad3_raw = self._request("/api/profile", method="PUT", body=bad3)
        self.assertEqual(bad3_st, 400)
        self.assertEqual(json.loads(bad3_raw.decode("utf-8"))["field"], "household.laundryDays")

    def test_index_has_v11_copy_and_laundry_days_input(self) -> None:
        status, _, raw = self._request("/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")
        self.assertIn("Show next airing window", html)
        self.assertIn("Next airing window", html)
        self.assertIn("cfg-laundry-days", html)
        self.assertNotIn("Tonight's airing", html)

    def test_evidence_crud_and_csv_escaping(self) -> None:
        note = 'Water on frame, "corner" damp'
        st, _, raw = self._request(
            "/api/evidence",
            method="POST",
            body={
                "roomId": "bedroom-2",
                "kind": "condensation",
                "note": note,
                "value": 1,
            },
        )
        self.assertEqual(st, 201)
        created = json.loads(raw.decode("utf-8"))
        self.assertEqual(created["roomId"], "bedroom-2")

        list_st, _, list_raw = self._request("/api/evidence")
        self.assertEqual(list_st, 200)
        items = json.loads(list_raw.decode("utf-8"))["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["note"], note)

        csv_st, csv_hdrs, csv_raw = self._request("/api/evidence.csv")
        self.assertEqual(csv_st, 200)
        self.assertIn("text/csv", csv_hdrs.get("Content-Type", ""))
        rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8"))))
        self.assertEqual(
            rows[0], ["at", "room_id", "room_name", "kind", "value", "note"]
        )
        self.assertEqual(rows[1][1], "bedroom-2")
        self.assertEqual(rows[1][5], note)

        bad_st, _, _ = self._request(
            "/api/evidence",
            method="POST",
            body={"roomId": "bedroom-2", "kind": "invalid", "note": "x"},
        )
        self.assertEqual(bad_st, 400)

    def test_forecast_503_when_offline_and_sample_disabled(self) -> None:
        self.weather.allow_sample_fallback = False
        self.weather.fetcher = lambda _url, _t: (_ for _ in ()).throw(OSError("down"))
        status, _, raw = self._request("/api/forecast?lat=-33.86&lon=151.20")
        self.assertEqual(status, 503)
        body = json.loads(raw.decode("utf-8"))
        self.assertEqual(body["error"], "forecast_unavailable")
        self.assertEqual(body["retryAfterSeconds"], 60)


if __name__ == "__main__":
    unittest.main()
