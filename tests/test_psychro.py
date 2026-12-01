"""Unit tests for mouldrisk.psychro (SPEC section 3.1)."""

from __future__ import annotations

import unittest

from mouldrisk import psychro


class TestPsychro(unittest.TestCase):
    def test_saturation_vapour_pressure_20c(self) -> None:
        self.assertAlmostEqual(psychro.es(20.0), 23.33, delta=0.10)

    def test_dew_point_reference(self) -> None:
        self.assertAlmostEqual(psychro.td(11.67), 9.26, delta=0.30)
        self.assertAlmostEqual(psychro.dew_point(11.67), 9.26, delta=0.30)

    def test_absolute_humidity_50_percent(self) -> None:
        self.assertAlmostEqual(psychro.ah(20.0, 50.0), 8.63, delta=0.20)
        self.assertAlmostEqual(psychro.absolute_humidity(20.0, 50.0), 8.63, delta=0.20)

    def test_absolute_humidity_100_percent(self) -> None:
        self.assertAlmostEqual(psychro.ah(20.0, 100.0), 17.25, delta=0.20)

    def test_rh_from_vapour_reference(self) -> None:
        self.assertAlmostEqual(psychro.rh_from_vapour(20.0, 23.33), 100.0, delta=0.5)

    def test_vapour_pressure_and_ah_roundtrip(self) -> None:
        e_orig = psychro.vapour_pressure(18.5, 68.0)
        ah_val = psychro.absolute_humidity(18.5, 68.0)
        e_back = psychro.vapour_pressure_from_ah(ah_val, 18.5)
        self.assertAlmostEqual(e_back, e_orig, places=6)

    def test_es_monotonic_with_temperature(self) -> None:
        self.assertLess(psychro.es(0.0), psychro.es(10.0))
        self.assertLess(psychro.es(10.0), psychro.es(20.0))
        self.assertLess(psychro.es(20.0), psychro.es(30.0))

    def test_dew_point_handles_zero_vapour_safely(self) -> None:
        val = psychro.dew_point(0.0)
        self.assertLess(val, -40.0)

    def test_clamp(self) -> None:
        self.assertEqual(psychro.clamp(-5.0, 0.0, 10.0), 0.0)
        self.assertEqual(psychro.clamp(15.0, 0.0, 10.0), 10.0)
        self.assertEqual(psychro.clamp(4.5, 0.0, 10.0), 4.5)


if __name__ == "__main__":
    unittest.main()
