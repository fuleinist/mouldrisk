"""Unit tests for mouldrisk.store SQLite persistence."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mouldrisk.model import default_profile
from mouldrisk.store import Store


class TestStore(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")

    def tearDown(self) -> None:
        self.store.close()

    def test_profile_roundtrip_and_overwrite(self) -> None:
        self.assertIsNone(self.store.get_profile())
        prof = default_profile()
        self.store.save_profile(prof, "2026-12-02T06:00:00+11:00")
        loaded = self.store.get_profile()
        self.assertEqual(loaded["location"]["name"], "Point Cook")

        prof["location"]["name"] = "Carlton"
        self.store.save_profile(prof, "2026-12-02T06:05:00+11:00")
        reloaded = self.store.get_profile()
        self.assertEqual(reloaded["location"]["name"], "Carlton")

    def test_forecast_cache_roundtrip(self) -> None:
        self.assertIsNone(self.store.get_forecast_cache("-37.91,144.75"))
        payload = {"timezone": "Australia/Melbourne", "hours": []}
        self.store.save_forecast_cache(
            "-37.91,144.75",
            payload,
            "2026-12-02T06:00:00+11:00",
            fetched_at=1000.0,
        )
        got = self.store.get_forecast_cache("-37.91,144.75")
        self.assertIsNotNone(got)
        assert got is not None
        self.assertEqual(got[0]["timezone"], "Australia/Melbourne")
        self.assertEqual(got[1], 1000.0)
        self.assertEqual(got[2], "2026-12-02T06:00:00+11:00")

    def test_geocode_cache_roundtrip(self) -> None:
        self.assertIsNone(self.store.get_geocode_cache("point cook"))
        items = [{"name": "Point Cook", "lat": -37.91, "lon": 144.75}]
        self.store.save_geocode_cache("point cook", items, fetched_at=2000.0)
        got = self.store.get_geocode_cache("point cook")
        self.assertIsNotNone(got)
        assert got is not None
        self.assertEqual(len(got[0]), 1)
        self.assertEqual(got[1], 2000.0)

    def test_evidence_add_and_list_order(self) -> None:
        first = self.store.add_evidence(
            at="2026-12-02T07:00:00+11:00",
            room_id="bedroom-2",
            kind="condensation",
            note="Droplets on sill",
            value=1,
        )
        second = self.store.add_evidence(
            at="2026-12-02T08:00:00+11:00",
            room_id="bathroom",
            kind="action",
            note="Opened window for 20 min",
            value=2,
        )
        items = self.store.list_evidence()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["id"], second["id"])
        self.assertEqual(items[1]["id"], first["id"])
        self.assertEqual(len(self.store.list_evidence(limit=1)), 1)

    def test_file_backed_db_creates_parent_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "nested" / "mouldrisk.db"
            disk_store = Store(db_file)
            try:
                disk_store.add_evidence(
                    "2026-12-02T09:00:00+11:00", "living", "other", "Dry wall"
                )
                self.assertTrue(db_file.exists())
                self.assertEqual(len(disk_store.list_evidence()), 1)
            finally:
                disk_store.close()


if __name__ == "__main__":
    unittest.main()
