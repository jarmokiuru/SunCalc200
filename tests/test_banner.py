"""
Banner parsing tests.

Fixtures are the verbatim OCR output captured from two real Artemis exports --
one saved with project metadata on, one with it off -- so real OCR quirks are
locked in: "Se." for "Sc.", a dropped umlaut in a place name, the focal length
splitting into "3 2 mm", and Finnish decimal commas in the coordinates.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from suncalc200.banner import parse_banner  # noqa: E402

# --- IMG_0002.JPG: metadata setting ON -------------------------------------
WITH_META = dict(
    top_text="Alexa Mini 2.8K 4:3 - 1.33:1 3° (U) 152° (SE) Anamorphic/i 2x\n",
    footer_text=(
        "Example Production 73° Notes:\n"
        "Se. i ;\n"
        "Shot 12 of 96\n"
        "Example Road 1, Somewhere, 00100\n"
        "Lat: 60,1699 Lon: 24,9384 ///example.words.here\n"
        "3 2 mm Taken on: 25. Jul 2026 at 11.50\n"
    ),
    left_text=(
        "Example Production\n"
        "Se. 1\n\n"
        "Shot 12 of 96\n\n"
        "Example Road 1, Somewhere, 00100\n\n"
        "Lat: 60,1699 Lon: 24,9384 ///example.words.here\n"
    ),
)

# --- IMG_0001.jpeg: metadata setting OFF -----------------------------------
WITHOUT_META = dict(
    top_text="Alexa Mini 2.8K 4:3 - 1.33:1 14° (U) 305° (NW) Anamorphic/i 2x\n",
    footer_text=(
        ": :\n"
        "3 2 mim Taken on: 5. May 2026 at 12.52 using "
        "Artemis Pro Director's Viewfinder\n"
    ),
    left_text="",
)


class TestBannerWithMetadata(unittest.TestCase):
    def setUp(self):
        self.b = parse_banner("IMG_0002.JPG", **WITH_META)

    def test_coordinates_parse_through_finnish_decimal_commas(self):
        self.assertAlmostEqual(self.b.lat, 60.1699, places=4)
        self.assertAlmostEqual(self.b.lon, 24.9384, places=4)
        self.assertTrue(self.b.has_position)

    def test_bearing_and_tilt(self):
        self.assertAlmostEqual(self.b.bearing, 152.0)
        self.assertEqual(self.b.cardinal, "SE")
        self.assertAlmostEqual(self.b.tilt, 3.0)
        self.assertEqual(self.b.tilt_dir, "U")

    def test_eight_point_cardinal_does_not_trigger_a_false_warning(self):
        # 152 deg is SSE on a 16-point rose but legitimately SE on the
        # 8-point one Artemis prints. This must not be flagged.
        self.assertEqual(self.b.warnings, ())

    def test_timestamp(self):
        self.assertEqual(self.b.shot_at.year, 2026)
        self.assertEqual(self.b.shot_at.month, 7)
        self.assertEqual(self.b.shot_at.day, 25)
        self.assertEqual(self.b.shot_at.hour, 11)
        self.assertEqual(self.b.shot_at.minute, 50)

    def test_project_scene_and_shot_come_from_the_left_column_only(self):
        self.assertEqual(self.b.project, "Example Production")
        self.assertEqual(self.b.scene, "1")
        self.assertEqual(self.b.shot, "12 of 96")
        self.assertEqual(self.b.label(), "Sc. 1 / shot 12 of 96")

    def test_address_and_what3words(self):
        self.assertEqual(self.b.address, "Example Road 1, Somewhere, 00100")
        self.assertEqual(self.b.what3words, "///example.words.here")

    def test_split_focal_length_is_dropped_rather_than_misread(self):
        # OCR renders "32mm" as "3 2 mm"; a wrong 2.0 would be worse than None.
        self.assertIsNone(self.b.focal_length)


class TestBannerWithoutMetadata(unittest.TestCase):
    def setUp(self):
        self.b = parse_banner("IMG_0001.jpeg", **WITHOUT_META)

    def test_bearing_still_available_from_the_top_bar(self):
        self.assertAlmostEqual(self.b.bearing, 305.0)
        self.assertEqual(self.b.cardinal, "NW")
        self.assertTrue(self.b.has_bearing)

    def test_no_position_when_the_setting_was_off(self):
        self.assertFalse(self.b.has_position)
        self.assertIsNone(self.b.lat)

    def test_timestamp_still_parses(self):
        self.assertEqual(self.b.shot_at.month, 5)
        self.assertEqual(self.b.shot_at.day, 5)

    def test_junk_footer_yields_no_project_or_address(self):
        self.assertIsNone(self.b.project)
        self.assertIsNone(self.b.address)
        self.assertIsNone(self.b.scene)
        self.assertIsNone(self.b.label())


class TestBannerSanityChecks(unittest.TestCase):
    def test_bearing_disagreeing_with_cardinal_is_flagged(self):
        b = parse_banner("x.jpg", top_text="0° (U) 20° (SE)", footer_text="", left_text="")
        self.assertTrue(any("disagrees" in w for w in b.warnings))

    def test_implausible_coordinates_are_rejected(self):
        b = parse_banner("x.jpg", top_text="", left_text="",
                         footer_text="Lat: 915,5017 Lon: 24,9384")
        self.assertIsNone(b.lat)
        self.assertTrue(any("implausible" in w for w in b.warnings))

    def test_empty_banner_warns_rather_than_raising(self):
        b = parse_banner("x.jpg", top_text="", footer_text="", left_text="")
        self.assertFalse(b.has_position)
        self.assertFalse(b.has_bearing)
        self.assertTrue(b.warnings)


if __name__ == "__main__":
    unittest.main()
