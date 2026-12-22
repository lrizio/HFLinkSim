"""Placing stations on the map, and showing results in local time."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from hflinksim.ui import clock  # noqa: E402
from hflinksim.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication([])


class Times(unittest.TestCase):
    def test_zone_and_daylight_saving(self):
        self.assertEqual(clock.zone_at(-37.81, 144.96), "Australia/Melbourne")
        self.assertEqual(clock.clock_for("Australia/Melbourne", "M", 2027, 1).offset, 11)
        self.assertEqual(clock.clock_for("Australia/Melbourne", "M", 2027, 7).offset, 10)
        april = clock.clock_for("Australia/Melbourne", "M", 2027, 4)
        self.assertTrue(april.changes)

    def test_columns_run_from_local_midnight(self):
        c = clock.Clock("M", 11.0)
        self.assertEqual([c.tick(h) for h in c.columns()], [f"{h:02d}" for h in range(24)])
        self.assertEqual(c.columns()[0], 13)          # 13 UTC is midnight
        half = clock.Clock("Adelaide", 10.5)
        self.assertEqual(half.tick(half.columns()[0]), "0:30")
        self.assertEqual(clock.UTC.columns(), list(range(1, 25)))


class Window(unittest.TestCase):
    def setUp(self):
        self.win = MainWindow()
        self.win.settings.setValue = lambda *a: None          # leave the user's choice alone
        self.win.resize(1500, 960)
        self.win.show()
        app.processEvents()

    def tearDown(self):
        self.win.close()

    def click_at(self, lat, lon):
        m = self.win.map
        m.repaint()
        r, west, north, lon_span, lat_span = m._frame
        x = r.left() + ((lon - west) % 360) / lon_span * r.width()
        y = r.top() + (north - lat) / lat_span * r.height()
        QTest.mouseClick(m, Qt.MouseButton.LeftButton, pos=QPoint(round(x), round(y)))

    def test_click_places_the_station(self):
        self.win.pick("b")
        app.processEvents()
        self.assertFalse(self.win.result_box.isVisible())
        self.click_at(51.5, -0.1)
        app.processEvents()
        self.assertAlmostEqual(self.win.panel_b.lat.value(), 51.5, delta=1)
        self.assertAlmostEqual(self.win.panel_b.lon.value(), -0.1, delta=1)
        self.assertIn("N", self.win.panel_b.name.text())
        self.assertIsNone(self.win.map.pick)
        self.assertTrue(self.win.result_box.isVisible())

    def test_small_move_keeps_the_name_and_cancel_changes_nothing(self):
        self.win.panel_a.move_to(-37.9, 145.0)
        self.assertEqual(self.win.panel_a.name.text(), "Melbourne")
        before = self.win.cfg()
        self.win.pick("a")
        QTest.keyClick(self.win.map, Qt.Key.Key_Escape)
        self.assertIsNone(self.win.map.pick)
        self.assertEqual(self.win.cfg(), before)

    def test_zoom_keeps_the_point_under_the_pointer(self):
        self.win.pick("a")
        app.processEvents()
        m = self.win.map
        m.repaint()
        pos = QPointF(m.width() * 0.7, m.height() * 0.6)
        before = m.position_at(pos)

        class Wheel:
            def position(self):
                return pos

            def angleDelta(self):
                return QPoint(0, 600)

        m.wheelEvent(Wheel())
        m.repaint()
        after = m.position_at(pos)
        self.assertLess(m._span, 130)
        self.assertAlmostEqual(before[0], after[0], delta=0.5)
        self.assertAlmostEqual(before[1], after[1], delta=0.5)

    def test_results_in_local_time(self):
        for band, box in self.win.band_checks.items():
            box.setChecked(band == "40m")
        self.win.calculate()
        while not self.win.worker.wait(20):
            app.processEvents()
        app.processEvents()
        self.win.times.setCurrentIndex(self.win.times.findData("b"))
        self.assertEqual(self.win.heat.clock.offset, 8)
        point = self.win.result["points"][0][4]           # 05 UTC
        self.win._hover(point)
        self.assertIn("05:00 UTC  =  13:00 at Perth", self.win.detail.text())
        self.win.times.setCurrentIndex(self.win.times.findData("utc"))
        self.assertIsNone(self.win.heat.clock.offset)


if __name__ == "__main__":
    unittest.main()
