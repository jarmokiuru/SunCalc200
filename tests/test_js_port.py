"""
Cross-check the JavaScript solar model against the Python one.

The PWA re-implements solar.py in JS. A silent drift between them would mean
the phone and the CLI disagree about the same scene, which is exactly the
failure this project exists to avoid. So every case here is computed twice --
once in Python, once in node -- and compared.

Skipped when node is unavailable.
"""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from suncalc200.solar import solar_position  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")

# lat, lon, tz, Y, M, D, h, m
CASES = [
    (60.1699, 24.9384, 3, 2026, 7, 25, 11, 50),   # northern Europe, summer midday
    (60.1699, 24.9384, 3, 2026, 8, 12, 14, 15),
    (60.1699, 24.9384, 2, 2026, 12, 21, 3, 0),    # sun well below horizon
    (60.1699, 24.9384, 3, 2026, 6, 21, 12, 0),    # midsummer noon
    (-33.8688, 151.2093, 11, 2026, 1, 15, 9, 30),  # southern hemisphere
    (0.0, 0.0, 0, 2026, 3, 20, 12, 0),            # equator, equinox
    (78.2232, 15.6267, 2, 2026, 5, 1, 23, 30),    # Svalbard, midnight sun
]


@unittest.skipIf(NODE is None, "node is not installed")
class TestJavaScriptPortMatchesPython(unittest.TestCase):
    def test_solar_position_agrees_to_a_thousandth_of_a_degree(self):
        script = f"""
        const m = require({str(WEB / 'app.js')!r});
        const cases = {json.dumps(CASES)};
        console.log(JSON.stringify(cases.map(c => {{
            const r = m.solarPosition(c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7]);
            return [r.altitude, r.azimuth];
        }})));
        """
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        js = json.loads(out.stdout)

        for case, (js_alt, js_az) in zip(CASES, js):
            lat, lon, tz, y, mo, d, h, mi = case
            py_alt, py_az = solar_position(lat, lon, tz, y, mo, d, h, mi)
            self.assertAlmostEqual(js_alt, py_alt, places=3, msg=f"altitude at {case}")
            self.assertAlmostEqual(js_az, py_az, places=3, msg=f"azimuth at {case}")

    def test_usable_spans_agree_with_python(self):
        from datetime import date
        from suncalc200.rule import usable_spans

        script = f"""
        const m = require({str(WEB / 'app.js')!r});
        const day = new Date(2026, 7, 12);
        const spans = m.usableSpans(60.1699, 24.9384, 3, day, 305, 100, 0, "05:00", "23:00");
        const p = (d) => String(d.getHours()).padStart(2,'0') + ':' +
                         String(d.getMinutes()).padStart(2,'0');
        console.log(JSON.stringify(spans.map(s => [p(s[0]), p(s[1])])));
        """
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        js_spans = json.loads(out.stdout)

        py_spans = usable_spans(60.1699, 24.9384, 3, date(2026, 8, 12), 305.0,
                                window=100.0, day_start="05:00", day_end="23:00")
        py_fmt = [[s.strftime("%H:%M"), e.strftime("%H:%M")] for s, e in py_spans]
        self.assertEqual(js_spans, py_fmt)


if __name__ == "__main__":
    unittest.main()
