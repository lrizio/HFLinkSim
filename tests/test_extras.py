"""Stage 4: current conditions (service replies mocked from its API documentation), comparison and report."""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from hflinksim import describe, sws  # noqa: E402
from hflinksim.ui.main_window import MainWindow  # noqa: E402
from hflinksim.ui.report import write_report  # noqa: E402

app = QApplication.instance() or QApplication([])

STORM = {
    "get-k-index": [{"valid_time": "2026-12-22 09:00:00", "analysis_time": "2026-12-22 12:00:00", "index": 6}],
    "get-a-index": [{"valid_time": "2026-12-22 00:00:00", "index": 38}],
    "get-dst-index": [{"valid_time": "2026-12-22 11:55:00", "index": "-72"}],
    "get-mag-alert": [{"start_time": "2026-12-22 08:45:00", "valid_until": "2026-12-22 20:45:00",
                       "g_scale": 2, "description": "major"}],
    "get-mag-warning": [{"issue_time": "2026-12-21 23:18:00", "start_date": "2026-12-22", "end_date": "2026-12-23",
                         "cause": "coronal hole",
                         "activity": [{"date": "2026-12-22", "forecast": "Unsettled to minor storm"}]}],
    "get-aurora-alert": [],
    "get-aurora-watch": [{"start_date": "2026-12-23", "end_date": "2026-12-24", "k_aus": 6, "lat_band": "high"}],
    "get-aurora-outlook": [],
}


def fake(replies):
    return lambda method, key, options=None: replies[method]


class Conditions(unittest.TestCase):
    def test_storm(self):
        c = sws.current("k", fetch=fake(STORM), now=dt.datetime(2026, 12, 22, 12, 0))
        self.assertEqual(c.level, 2)
        self.assertEqual(c.headline, "Disturbed now (K 6, A 38, magnetic alert G2, warning 2026-12-22 to 2026-12-23)")
        self.assertTrue(any("Aurora watch 2026-12-23" in line for line in c.lines))

    def test_quiet(self):
        replies = {m: [] for m in STORM}
        replies["get-k-index"] = [{"valid_time": "2026-12-22 09:00:00", "index": 1}]
        c = sws.current("k", fetch=fake(replies))
        self.assertEqual((c.level, c.headline), (0, "Quiet now (K 1)"))

    def test_one_failed_item_is_reported_and_the_rest_kept(self):
        def partial(method, key, options=None):
            if method == "get-dst-index":
                raise RuntimeError("Space Weather Services: unavailable (HTTP 503)")
            return STORM[method]
        c = sws.current("k", fetch=partial)
        self.assertIn("1 item(s) could not be read", c.lines[-1])

    def test_bad_key_is_one_clear_error(self):
        body = json.dumps({"errors": [{"code": 22, "message": "Unsupported API key: secret"}]}).encode()
        error = urllib.error.HTTPError(sws.URL, 403, "Forbidden", {}, io.BytesIO(body))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "did not accept the API key") as caught:
                sws.current("secret")
        self.assertNotIn("secret", str(caught.exception))

    def test_live_reply_shapes(self):
        replies = {"get-k-index": '[{"index": 1, "valid_time": "2026-12-22 09:00:00"}]',
                   "get-a-index": '[[{"index": "6", "valid_time": "2026-12-21 00:00:00"}]]',
                   "get-dst-index": '[[{"index": "2", "valid_time": "2026-12-22 11:25:00"}]]'}

        def urlopen(req, timeout):
            return io.BytesIO(('{"data": %s}' % replies.get(req.full_url.split("/")[-1], "[]")).encode())

        with mock.patch("urllib.request.urlopen", urlopen):
            c = sws.current("k")
        self.assertEqual(c.headline, "Quiet now (K 1, A 6)")
        self.assertIn("Dst 2 nT at 2026-12-22 11:25:00 UTC", c.lines)

    def test_path_latitude(self):
        self.assertAlmostEqual(sws.geomagnetic_latitude(80.7, -72.7), 90, places=1)
        self.assertIn("hardest", sws.advice(2, [(-37.8, 145), (-65, 100)]))
        self.assertIn("small", sws.advice(0, [(-6, 107), (1, 104)]))


class CompareAndReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = MainWindow()
        for band, box in cls.win.band_checks.items():
            box.setChecked(band in ("40m", "20m"))
        cls.first = cls.calculate()
        cls.win.keep_reference()
        cls.win.panel_a.power.setValue(cls.win.panel_a.power.value() / 10)
        cls.second = cls.calculate()

    @classmethod
    def calculate(cls):
        cls.win.calculate()
        while not cls.win.worker.wait(20):
            app.processEvents()
        app.processEvents()
        return cls.win.result

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def test_a_tenth_of_the_power_is_10_db_down_one_way_only(self):
        self.win.show_metric("change")
        for direction, expected in ((0, -10), (1, 0)):
            self.win.show_direction(direction)
            values = [v for p in self.win.heat.points.values() if (v := self.win.heat.value(p)) is not None]
            self.assertTrue(values)
            for v in values:
                self.assertAlmostEqual(v, expected, delta=0.3)
        self.assertIn("station A power: 100.0 -> 10.0 W", self.win.detail.text())

    def test_changes_text(self):
        self.assertEqual(describe.changes(self.first["cfg"], self.first["cfg"]), [])
        self.assertAlmostEqual(describe.distance_km(self.first["cfg"]), 2720, delta=30)

    def test_report_pages(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.pdf"
            self.assertEqual(write_report(path, self.second), 3)
            conditions = sws.current("k", fetch=fake(STORM))
            self.assertEqual(write_report(path, self.second, self.first, conditions), 4)
            self.assertEqual(path.read_bytes()[:5], b"%PDF-")

    def test_report_to_an_unwritable_path_raises(self):
        with self.assertRaises(OSError):
            write_report(ROOT / "no_such_folder" / "r.pdf", self.second)

    def test_conditions_banner(self):
        self.win.show_conditions(sws.current("k", fetch=fake(STORM)))
        self.assertIn("Disturbed now", self.win.notice.text())
        self.win.next_theme()
        self.assertIn("Disturbed now", self.win.notice.text())


if __name__ == "__main__":
    unittest.main()
