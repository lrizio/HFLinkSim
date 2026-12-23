"""Window tests, run without a display (needs PySide6, the built engine and data/TIndices.txt)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from hflinksim.ui.main_window import MainWindow  # noqa: E402
from hflinksim.ui.mapview import view_window, path_points, WORLD  # noqa: E402

app = QApplication.instance() or QApplication([])


def wait(worker):
    while not worker.wait(20):
        app.processEvents()
    app.processEvents()


class Window(unittest.TestCase):
    def setUp(self):
        self.win = MainWindow()
        self.win.resize(1500, 960)
        for band, box in self.win.band_checks.items():
            box.setChecked(band in ("40m", "20m"))

    def tearDown(self):
        self.win.close()

    def test_calculate_both_directions(self):
        self.win.calculate()
        wait(self.win.worker)
        self.assertEqual([len(p) for p in self.win.result["points"]], [48, 48])
        self.assertEqual(self.win.table.columnCount(), 2)
        self.win.check_stale()
        self.assertFalse(self.win.stale)
        self.win.panel_a.power.setValue(5)
        self.win.check_stale()
        self.assertTrue(self.win.stale)

    def test_stop(self):
        self.win.calculate()
        self.win.calculate()                     # second press stops
        wait(self.win.worker)
        self.assertIsNone(self.win.result)
        self.assertEqual(self.win.run_btn.text, "CALCULATE")

    def test_save_and_open_keep_every_setting(self):
        p = self.win.panel_b
        p.same.setChecked(False)
        p.name.setText("London")
        p.lat.setValue(51.5)
        p.lon.setValue(-0.13)
        p.heading.setValue(75)
        d = self.win.designers[1]
        d.inputs.select("yagi")
        d.inputs.coax_len.setValue(33)
        first = self.win.cfg()
        self.win.load_cfg(json.loads(json.dumps(first)), str(ROOT))
        self.assertEqual(self.win.cfg(), first)
        self.win.next_theme()
        self.assertEqual(self.win.cfg(), first)

    def test_unticking_same_starts_from_station_a(self):
        a, b = self.win.designers
        self.win.panel_b.same.setChecked(False)
        self.assertEqual(b.inputs.state(), a.inputs.state())

    def test_looking_at_antenna_b_keeps_it_shared_until_changed(self):
        self.win.show_page(2)
        self.win.show_page(0)
        self.assertTrue(self.win.panel_b.same.isChecked())
        self.win.show_page(2)
        self.win.designers[1].inputs.height.setValue(18)
        self.win.show_page(0)
        self.assertFalse(self.win.panel_b.same.isChecked())
        self.assertEqual(self.win.designers[1].inputs.height.value(), 18)
        self.assertEqual(self.win.designers[0].inputs.height.value(), 10)

    def test_station_b_antenna_buttons_work_while_shared(self):
        b = self.win.panel_b
        self.assertTrue(b.same.isChecked())
        self.assertTrue(b.design_btn.isEnabled() and b.load_btn.isEnabled())
        b.design_btn.click()
        self.assertEqual(self.win.page, 2)
        self.win.show_page(0)
        with tempfile.TemporaryDirectory() as folder:
            data = self.win.designers[0].snapshot()
            data["state"]["height"] = 17
            Path(folder, "b.antcalc").write_text(json.dumps(data), encoding="utf-8")
            b.load_antcalc(Path(folder, "b.antcalc"))
        self.assertFalse(b.same.isChecked())
        self.assertEqual(self.win.designers[1].inputs.height.value(), 17)
        self.assertEqual(self.win.designers[0].inputs.height.value(), 10)

    def test_designer_changes_reach_the_link_without_any_file(self):
        self.win.calculate()
        wait(self.win.worker)
        before = self.win.result
        self.win.show_page(1)
        self.win.designers[0].inputs.coax_len.setValue(90)
        self.assertTrue(self.win.antennas_changed())
        self.win.show_page(0)                     # recalculates by itself
        wait(self.win.worker)
        self.assertIsNot(self.win.result, before)
        self.assertGreater(self.win.result["antennas"][0]["20m"].system_loss_db,
                           before["antennas"][0]["20m"].system_loss_db + 3)

    def test_designed_dimensions_are_used_until_the_geometry_changes(self):
        d = self.win.designers[0]
        self.assertFalse(d.designed)
        d.start_design(False)
        while d.worker is not None:
            app.processEvents()
        self.assertTrue(d.designed)
        scales = d.snapshot()["scales"]
        self.assertTrue(scales)
        d.inputs.coax_len.setValue(5)             # feed only
        self.assertEqual(d.snapshot()["scales"], scales)
        d.inputs.height.setValue(20)              # geometry
        self.assertEqual(d.snapshot()["scales"], {})

    def test_antcalc_file_is_read_relative_to_the_link_file(self):
        with tempfile.TemporaryDirectory() as folder:
            self.win.designers[0].inputs.select("ocfd")
            data = self.win.designers[0].snapshot()
            Path(folder, "mine.antcalc").write_text(json.dumps(data), encoding="utf-8")
            self.win.designers[0].inputs.select("dipole")
            cfg = self.win.cfg()
            cfg["a"]["antenna"] = {"antcalc": "mine.antcalc"}
            self.win.load_cfg(cfg, folder)
            self.assertEqual(self.win.designers[0].inputs.spec.key, "ocfd")

    def test_unusable_antenna_is_reported_not_raised(self):
        self.win.designers[0].inputs.select("dish")
        messages = []
        self.win.calculate()
        self.win.worker.failed.disconnect()
        self.win.worker.failed.connect(messages.append)
        wait(self.win.worker)
        self.assertEqual(len(messages), 1)
        self.win.check_stale()
        self.assertIn("no wire model", self.win.panel_a.summary.text())

class Map(unittest.TestCase):
    def test_zoom_and_date_line(self):
        short = view_window(path_points((-37.8, 145), (-32, 116)), 3.0)
        self.assertLess(short[2], 100)
        fiji_samoa = view_window(path_points((-18, 178), (-14, -172)), 3.0)
        self.assertLess(fiji_samoa[2], 100)
        self.assertEqual(view_window(path_points((-37.8, 145), (51.5, 0), long_path=True), 3.0), WORLD)


if __name__ == "__main__":
    unittest.main()
