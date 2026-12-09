from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from hx711_host.calibration import (
    STANDARD_GRAVITY, CalibrationPoint, CalibrationProfile, load_calibration,
    mass_in_kg, save_calibration,
)


def point(kg, counts):
    return CalibrationPoint(Decimal(kg), Decimal(counts), 20)


class CalibrationTests(TestCase):
    def test_uses_all_loads_and_keeps_the_measured_zero(self):
        zero, first, second = point("0", "11.25"), point("1", "111.25"), point("2", "221.25")
        profile = CalibrationProfile((zero, first, second))
        expected_slope = (100 + 210 * 2) * STANDARD_GRAVITY / (100**2 + 210**2)
        self.assertEqual(profile.slope, expected_slope)
        self.assertEqual(profile.force_n(zero.average_counts), 0)
        self.assertLess(profile.residual_n(first), 0)
        self.assertGreater(profile.residual_n(second), 0)

    def test_mass_units_and_reverse_sensor_direction(self):
        mass = mass_in_kg("250.0", "g")
        self.assertEqual(mass, mass_in_kg(".25", "kg"))
        profile = CalibrationProfile((point(0, 20), CalibrationPoint(mass, Decimal(-80), 20)))
        self.assertLess(profile.slope, 0)
        self.assertEqual(profile.force_n(-80), mass * STANDARD_GRAVITY)
        for invalid in ("", "1,2", "-10", "0", "NaN", "1e9999999"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                mass_in_kg(invalid, "g")

    def test_rejects_unchanged_or_conflicting_load_counts(self):
        for points in ((point(0, 4),), (point(0, 4), point(1, 4)),
                       (point(0, 4), point(1, 12), point(2, 0))):
            with self.subTest(points=points), self.assertRaises(ValueError):
                CalibrationProfile(points)

    def test_saved_profile_round_trips_and_failed_replace_keeps_it(self):
        profile = CalibrationProfile((point(0, -2), point(1, 49), point(2, 100)))
        with TemporaryDirectory() as folder:
            target = Path(folder) / "标定档案.json"
            save_calibration(target, profile)
            self.assertEqual(load_calibration(target), profile)
            existing = target.read_bytes()
            replacement = CalibrationProfile((point(0, 0), point(1, 100)))
            with mock.patch("hx711_host.calibration.os.replace", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    save_calibration(target, replacement)
            self.assertEqual(target.read_bytes(), existing)
            self.assertEqual(list(target.parent.iterdir()), [target])
            target.write_text('{"version":99}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_calibration(target)
