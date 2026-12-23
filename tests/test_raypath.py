"""Ray path geometry and page (the page test needs what test_ui needs)."""
import math
import unittest

from test_ui import MainWindow, app, wait

from hflinksim.link import EARTH_KM, Point
from hflinksim.ui.raypath import Route, Trace, parse_mode, ray_shape, strength


def point(mode, reliability=80.0, height=None):
    return Point("20m", 14.15, 3, 18.0, -90.0, 10.0, reliability, mode, 8.0, height)


class Geometry(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(parse_mode("2F2"), (2, "F2"))
        self.assertEqual(parse_mode("1E"), (1, "E"))
        self.assertIsNone(parse_mode("-"))

    def test_hops_start_and_end_on_the_ground_below_the_virtual_height(self):
        angle = 3000 / EARTH_KM
        shape = ray_shape(angle, 2, 300)
        self.assertAlmostEqual(shape[0][0], 0, 6)
        self.assertAlmostEqual(shape[-1][0], angle, 6)
        self.assertLess(shape[len(shape) // 2 - 1][1], 1)          # ground reflection between the hops
        self.assertTrue(230 < max(h for _, h in shape) <= 300)     # turns over just below it
        self.assertTrue(all(b >= a - 1e-9 for (a, _), (b, _) in zip(shape, shape[1:])))   # always forwards

    def test_ray_fades_from_the_transmitter_to_the_received_level(self):
        shape = ray_shape(3000 / EARTH_KM, 2, 300)
        for listed in (shape, shape[::-1]):                        # either direction
            strong, weak = strength(listed, -73), strength(listed, -121)
            self.assertAlmostEqual(strong[0], 1)
            self.assertTrue(all(b <= a + 1e-9 for a, b in zip(weak, weak[1:])))
            self.assertLess(weak[-1], strong[-1])
            self.assertAlmostEqual(weak[-1], 0.12)

    def test_long_path_goes_the_other_way(self):
        short, long = Route((0, 0), (0, 90)), Route((0, 0), (0, 90), True)
        self.assertAlmostEqual(short.angle + long.angle, 2 * math.pi)
        for route in (short, long):
            self.assertAlmostEqual(float(route.at(route.angle)[1]), 1.0, 6)

    def test_what_is_drawn(self):
        self.assertEqual(Trace(point("2F2", height=320), 3000).height, 320)
        self.assertEqual(Trace(point("-"), 3000).hops, 0)
        far = Trace(point("-"), 17000)
        self.assertTrue(far.illustrative)
        self.assertEqual(far.hops, 5)


class Page(unittest.TestCase):
    def test_follows_the_results_time_band_and_direction(self):
        win = MainWindow()
        try:
            for band, box in win.band_checks.items():
                box.setChecked(band in ("40m", "20m"))
            win.calculate()
            wait(win.worker)
            win.show_page(3)
            ray = win.ray
            self.assertEqual(ray.band.count(), 3)
            seen = set()
            for i in range(24):
                ray.slider.setValue(i)
                self.assertEqual(ray.trace.point.hour, ray.clock.columns()[i])
                seen.add(ray.trace.hops)
            self.assertTrue(all(seen))
            ray.band.setCurrentIndex(ray.band.findData("20m"))
            self.assertEqual(ray.trace.point.band, "20m")
            self.assertGreater(ray.trace.height, 80)
            points = win.result["points"]
            at = lambda d: next(p.signal_dbm for p in points[d] if p.band == "20m" and p.hour == ray.hour)
            self.assertIn(f"{at(1):.0f} dBm", ray.levels[0])          # A hears B
            self.assertIn(f"{at(0):.0f} dBm", ray.levels[1])          # B hears A
            win.show_direction(1)
            self.assertIn(f"{at(1):.0f} dBm", ray.levels[0])          # unchanged by the direction shown
            self.assertIn(f"{win.result['names'][1]} →", ray.heading())
            hour = ray.hour
            win.next_theme()
            self.assertEqual((win.ray.hour, win.ray.band.currentData()), (hour, "20m"))
            app.processEvents()
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
