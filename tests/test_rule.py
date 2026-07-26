"""200-degree rule, true-north conversion, and usable-span tests."""

import sys
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from suncalc200.rule import check, to_true_north, usable_spans  # noqa: E402
from suncalc200.solar import solar_position  # noqa: E402

# Helsinki, Finland. tz 3 = EEST.
LAT, LON, TZ = 60.1699, 24.9384, 3


class TestTrueNorth(unittest.TestCase):
    def test_true_reference_is_left_alone(self):
        bearing, note = to_true_north(305.0, "T", 10.5)
        self.assertAlmostEqual(bearing, 305.0)
        self.assertIn("true north", note)

    def test_magnetic_gets_declination_applied(self):
        bearing, note = to_true_north(305.0, "M", 10.5)
        self.assertAlmostEqual(bearing, 315.5)
        self.assertIn("declination", note)

    def test_magnetic_without_declination_is_flagged_not_guessed(self):
        bearing, note = to_true_north(305.0, "M", None)
        self.assertAlmostEqual(bearing, 305.0)
        self.assertIn("MAGNETIC", note)

    def test_wraps_past_north(self):
        bearing, _ = to_true_north(355.0, "M", 10.0)
        self.assertAlmostEqual(bearing, 5.0)


class TestSolarModel(unittest.TestCase):
    def test_sun_is_due_south_and_highest_near_local_solar_noon(self):
        best_alt, best_az = -90, None
        for minute in range(10 * 60, 15 * 60):
            alt, az = solar_position(LAT, LON, TZ, 2026, 6, 21, minute // 60, minute % 60)
            if alt > best_alt:
                best_alt, best_az = alt, az
        # Northern hemisphere: peak altitude sits within a degree of due south.
        self.assertAlmostEqual(best_az, 180.0, delta=1.0)
        # Midsummer at 60.17N: peak altitude approx 90 - 60.17 + 23.44 = 53.3
        self.assertAlmostEqual(best_alt, 53.3, delta=0.5)

    def test_sun_is_below_horizon_at_midwinter_midnight(self):
        alt, _ = solar_position(LAT, LON, 2, 2026, 12, 21, 0, 0)
        self.assertLess(alt, 0)


class TestRuleEvaluation(unittest.TestCase):
    def test_sun_inside_window_passes(self):
        # Midday sun is due south (az 171). A PSA pointing south puts it 9 deg
        # off axis -- inside the +/-45 band, in front of the lens and behind
        # the subject: back-lit, which passes.
        v = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=180.0)
        self.assertEqual(v.status, "PASS")
        self.assertEqual(v.action, "OK")
        self.assertIn("OK", v.compact())

    def test_sun_outside_window_fails(self):
        # PSA due north with the sun due south is 171 deg off axis: the sun is
        # behind the camera, flat-lighting the subject. Front-lit, so it fails.
        v = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=0.0)
        self.assertEqual(v.status, "FAIL")

    def test_driving_mode_keeps_the_opposite_sense(self):
        # A narrow +/-20 around the direction of travel is an exclusion zone:
        # the sun that close is straight down the lens.
        into_sun = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=180.0,
                         window=20.0, inside_is_pass=False)
        self.assertEqual(into_sun.status, "FAIL")
        clear = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=90.0,
                      window=20.0, inside_is_pass=False)
        self.assertEqual(clear.status, "PASS")

    def test_night_reports_sun_down_not_a_verdict(self):
        v = check(LAT, LON, TZ, datetime(2026, 12, 21, 1, 30), psa=0.0)
        self.assertEqual(v.action, "SUN DOWN")
        self.assertIn("SUN DOWN", v.compact())
        self.assertLess(v.altitude, 0)

    def test_fail_offers_a_shift_inside_the_shoot_day(self):
        # PSA 120 (ESE): the sun has already swung past by 13:00, but the band
        # was open earlier in the morning, so a same-day shift clears it.
        v = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=120.0,
                  day_start="05:00", day_end="23:00")
        self.assertEqual(v.action, "SHIFT")
        self.assertIsNotNone(v.shift_to)
        # The suggested time must itself pass.
        again = check(LAT, LON, TZ, v.shift_to, psa=120.0)
        self.assertEqual(again.status, "PASS")

    def test_narrow_shoot_day_with_no_passing_time_is_replan(self):
        v = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=120.0,
                  day_start="12:45", day_end="13:30")
        self.assertEqual(v.action, "REPLAN")
        self.assertIn("REPLAN", v.compact())

    def test_a_north_facing_psa_has_no_window_at_this_latitude(self):
        # A real consequence of the +/-45 band: at 60N in August the sun never
        # comes within 59 deg of due north while it is up, so a north-facing
        # setup cannot be shot at any hour. At +/-100 this was mostly fine.
        v = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=0.0)
        self.assertEqual(v.action, "REPLAN")
        self.assertEqual(usable_spans(LAT, LON, TZ, date(2026, 8, 12), psa=0.0), [])

    def test_psa_source_is_carried_through(self):
        v = check(LAT, LON, TZ, datetime(2026, 8, 12, 13, 0), psa=180.0,
                  psa_source="handheld compass")
        self.assertEqual(v.psa_source, "handheld compass")


class TestUsableSpans(unittest.TestCase):
    def test_spans_never_include_a_failing_or_dark_minute(self):
        spans = usable_spans(LAT, LON, TZ, date(2026, 8, 12), psa=180.0)
        self.assertTrue(spans)
        for start, end in spans:
            for moment in (start, end):
                v = check(LAT, LON, TZ, moment, psa=180.0)
                self.assertEqual(v.status, "PASS", f"{moment} should pass")
                self.assertGreaterEqual(v.altitude, 0.0)

    def test_spans_are_ordered_and_disjoint(self):
        spans = usable_spans(LAT, LON, TZ, date(2026, 8, 12), psa=0.0)
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            self.assertLess(e1, s2)

    def test_a_south_facing_psa_opens_around_solar_noon(self):
        # Camera facing south: the sun enters the +/-45 band only as it swings
        # round to the south, so the window is centred on solar noon rather
        # than covering the whole day. At +/-100 this was 10:00-16:00 solid.
        spans = usable_spans(LAT, LON, TZ, date(2026, 6, 21), psa=180.0,
                             day_start="10:00", day_end="16:00")
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0][0].strftime("%H:%M"), "11:16")
        self.assertEqual(spans[0][1].strftime("%H:%M"), "15:28")

    def test_the_band_is_about_four_hours_wide(self):
        # +/-45 of azimuth is roughly a four-hour window at this latitude,
        # which matches the "reversing over two to four hours" the rule
        # describes. A much wider result would mean the window is wrong.
        spans = usable_spans(LAT, LON, TZ, date(2026, 8, 12), psa=180.0)
        self.assertEqual(len(spans), 1)
        hours = (spans[0][1] - spans[0][0]).total_seconds() / 3600
        self.assertGreater(hours, 2.0)
        self.assertLess(hours, 6.0)


if __name__ == "__main__":
    unittest.main()
