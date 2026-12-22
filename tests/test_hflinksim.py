"""Run:  py -3.14 -m unittest discover -s tests -v   (needs the built engine and data/TIndices.txt)"""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hflinksim import engine, link, tindex  # noqa: E402
from hflinksim.__main__ import load  # noqa: E402
from hflinksim.station import AntennaSystem, Station  # noqa: E402

MEL, PER, LON = (-37.81, 144.96), (-31.95, 115.86), (51.5, -0.13)
SAMPLE = """YEAR   JAN   FEB   MAR
2026    88    52*   56^
2027    52^   -3^
"""


def station(name, pos, ant, **kw):
    return Station(name, pos[0], pos[1], ant, **kw)


def predict(a, b, **kw):
    return link.predict(a, b, 2027, 1, bands=kw.pop("bands", ["20m"]), t_index=52, **kw)


class TIndex(unittest.TestCase):
    def test_markers_and_negative_values(self):
        t = tindex.parse(SAMPLE)
        self.assertEqual(t[(2026, 1)], (88, False))
        self.assertEqual(t[(2026, 2)], (52, False))
        self.assertEqual(t[(2026, 3)], (56, True))
        self.assertEqual(t[(2027, 2)], (-3, True))

    def test_rejects_a_page_that_is_not_the_table(self):
        with self.assertRaises(ValueError):
            tindex.parse("<html>Service unavailable</html>")

    def test_month_past_the_table(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.txt"
            p.write_text(SAMPLE)
            with self.assertRaisesRegex(ValueError, "ends at 2027-02"):
                tindex.lookup(2030, 1, p)


class Maths(unittest.TestCase):
    def test_bearing(self):
        self.assertAlmostEqual(link.bearing((0, 0), (0, 10)), 90, places=6)
        self.assertAlmostEqual(link.bearing((0, 0), (0, 10), long_path=True), 270, places=6)

    def test_noise_penalty(self):
        self.assertLess(link.noise_penalty_db(45, 1.0, 10), 0.01)      # external noise dominates
        self.assertGreater(link.noise_penalty_db(20, 0.01, 10), 10)    # very lossy antenna

    def test_reliability_matches_engine(self):
        with tempfile.TemporaryDirectory() as d:
            rows = engine.run(Path(d), MEL, PER, [14.15], range(1, 25), 2027, 1, 52, snr_req_db=10, bw_hz=2400)
        for r in rows:
            mine = link.reliability(link._col(r, "SNR"), 10, link._col(r, "DuSN"), link._col(r, "DlSN"))
            self.assertAlmostEqual(mine, link._col(r, "BCR"), delta=0.2)


class Links(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ant = AntennaSystem(design_mhz=14.15, height=10, coax_len=0)

    def test_feed_loss_comes_off_the_transmit_signal(self):
        lossy = AntennaSystem(design_mhz=14.15, height=10, coax_key="rg58", coax_len=60)
        rx = station("rx", PER, self.ant)
        clean = predict(station("tx", MEL, self.ant), rx)
        worse = predict(station("tx", MEL, lossy), rx)
        loss = lossy.at(14.15).system_loss_db - self.ant.at(14.15).system_loss_db
        self.assertGreater(loss, 3)
        for c, w in zip(clean, worse):
            self.assertAlmostEqual(c.snr_db - w.snr_db, loss, delta=0.05)

    def test_antenna_direction_matters(self):
        ends = [station("tx", MEL, self.ant), station("rx", PER, self.ant)]
        aimed = predict(*ends)
        for s, o in (ends, ends[::-1]):
            s.bearing = (link.bearing(s.position, o.position) + 90) % 360
        endon = predict(*ends)
        self.assertGreater(sum(a.snr_db - b.snr_db for a, b in zip(aimed, endon)) / 24, 15)

    def test_long_distance_with_and_without_dominant_mode(self):
        pts = predict(station("tx", MEL, self.ant), station("rx", LON, self.ant), bands=["40m", "20m"])
        self.assertEqual(len(pts), 48)
        for p in pts:
            self.assertTrue(math.isfinite(p.snr_db) and 0 <= p.reliability <= 100)


class Files(unittest.TestCase):
    def test_same_antenna(self):
        a, b, _ = load(Path(__file__).resolve().parents[1] / "examples" / "melbourne_perth.json")
        self.assertIs(a.antenna, b.antenna)

    def test_antcalc_file(self):
        state = {"type": "dipole", "f0": 14.15, "height": 12.0, "ground": "Average s=0.005, er=13",
                 "mat": "Copper (hard-drawn)", "diam": "2 mm", "diam_custom": 2.0, "ratio": 0, "coax": 3,
                 "coax_len": 20.0, "zref": 50.0, "lmatch": False, "quality": 1, "feeder": "model",
                 "feeder_len": 15.0, "balun_loss": 0.0, "tuner": "none", "tuner_q": 0.0,
                 "balun_type": "current", "params": {"shape": "Inverted-V", "vangle": 120.0}}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.antcalc"
            p.write_text(json.dumps({"state": state, "scales": {"len": 1.0}, "drawing": {}}))
            a = AntennaSystem.from_antcalc(p)
        self.assertEqual(a.ex["shape"], "invv")
        self.assertEqual((a.req.coax_key, a.req.coax_len, a.req.height), ("rg213", 20.0, 12.0))
        self.assertGreater(a.at(14.15).system_loss_db, 0)


if __name__ == "__main__":
    unittest.main()
