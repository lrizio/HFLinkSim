"""Stage 1 proof: AntennaCalc dipole -> Type 13 -> ITU-R P.533, with checks.  Run: py -3.14 stage1_test.py"""
from pathlib import Path

import numpy as np

from hflinksim import antenna, engine

WORK = Path(__file__).resolve().parent / "out"
MELBOURNE, PERTH = (-37.81, 144.96), (-31.95, 115.86)
F, HOURS = 14.15, range(1, 25)
LINK = dict(tx=MELBOURNE, rx=PERTH, freqs=[F], hours=HOURS, year=2027, month=1,
            ssn=52)  # SWS predicted T index, January 2027

WORK.mkdir(exist_ok=True)
res = antenna.solve_antenna("dipole", F, height=10.0)
table = antenna.gain_table(res)               # block 0 = model +y, which is broadside to the dipole
ant = WORK / "dipole_20m_10m.13"
antenna.write_type13(ant, "HFLinkSim: 20 m dipole at 10 m", table, F)

# Check 1: the exported table agrees with AntennaCalc's own pattern result
az, el = np.unravel_index(np.argmax(table), table.shape)
print(f"AntennaCalc : peak {res.pattern.peak_db:6.2f} dBi, take-off {res.pattern.takeoff:4.1f} deg")
print(f"Export table: peak {table.max():6.2f} dBi, take-off {el:4.1f} deg, azimuth {az}")
assert abs(table.max() - res.pattern.peak_db) < 0.1, "peak gain mismatch"
assert abs(el - res.pattern.takeoff) <= 1.0, "take-off mismatch"
assert table[0, 30] > table[90, 30] + 3, "broadside should beat end-on"

iso = engine.run(WORK / "iso", **LINK)
dip = engine.run(WORK / "dip", tx_ant=ant, rx_ant=ant, **LINK)

# Check 2: the engine's receive gain equals the table value at the mode's elevation and arrival azimuth.
# TX2RX points block 0 at the other station, so the path is at azimuth 0 of each antenna.
G, ELE = "Dominant mode - Receiver Antenna Gain (dBi)", "Dominant mode - Elevation angle (deg)"
keys = list(dip[0])
SNR = next(k for k in keys if "signal-to-noise" in k.lower())
errs = [abs(r[G] - np.interp(r[ELE], np.arange(91), table[0])) for r in dip if G in r]
print(f"Engine RX gain vs table: {len(errs)} hours, worst difference {max(errs):.2f} dB")
assert max(errs) < 0.05

# Check 3: turning both antennas end-on must cost signal
from_brg = engine.run(WORK / "endon", tx_ant=ant, rx_ant=ant, tx_bearing=0.0, rx_bearing=0.0, **LINK)
drop = np.mean([a[SNR] - c[SNR] for a, c in zip(dip, from_brg)])
print(f"Both antennas turned to bearing 0 (near end-on): mean SNR change {-drop:.1f} dB")
assert drop > 15, "rotating the antennas had too little effect"

MUF = next(k for k in keys if "basic" in k.lower() and "muf" in k.lower() and "dominant" not in k.lower())
print(f"\nMelbourne -> Perth, {F} MHz, January 2027, T=52, 100 W, 2.4 kHz, rural noise")
print("UTC  MUF   mode   elev  SNR dipole  SNR isotropic  SNR both bearing 0")
for a, b, c in zip(dip, iso, from_brg):
    mode, e = a.get("Dominant mode", "-"), a.get(ELE, float("nan"))
    print(f"{int(a['Hour']) if 'Hour' in a else 0:3d} {a[MUF]:5.1f}  {mode!s:5} {e:5.1f}  {a[SNR]:9.1f}  {b[SNR]:12.1f}  {c[SNR]:14.1f}")
