"""HFLinkSim window.

    py -3.14 main.py
    py -3.14 main.py --shot PREFIX     dev aid: calculate the example, save PNGs, quit
"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from hflinksim.ui.main_window import MainWindow
from hflinksim.ui.report import write_report


def selftest(out: str) -> int:
    """Check a built exe without showing it: predict the example, design its antenna, write the PDF report.
    Writes what it found to `out`."""
    import tempfile
    import time
    import traceback
    from pathlib import Path

    app = QApplication(sys.argv)
    lines = []
    try:
        win = MainWindow()

        def wait(done, limit=300):
            end = time.time() + limit
            while not done():
                app.processEvents()
                time.sleep(0.02)
                if time.time() > end:
                    raise RuntimeError("timed out")
            app.processEvents()

        win.calculate()
        wait(lambda: not win.worker.isRunning())
        if not win.result:
            raise RuntimeError(f"no result: {win.led.text}")
        for p in win.result["points"][0][::37]:
            lines.append(f"{p.band} {p.hour:02d} rel {p.reliability:.1f} snr {p.snr_db:.2f} muf {p.muf:.2f}")
        from hflinksim.ui import clock
        lines.append(clock.choose("a", win.result["cfg"]).title())
        designer = win.designers[0]
        designer.start_design()
        wait(lambda: designer.worker is None or not designer.worker.isRunning())
        lines.append(f"designed {designer.designed}")
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.pdf"
            write_report(str(report), win.result, None, None, clock.UTC)
            lines.append(f"pdf {report.stat().st_size > 10_000}")
        lines.append("OK")
    except Exception:
        lines.append(traceback.format_exc())
    Path(out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if lines[-1] == "OK" else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest(sys.argv[sys.argv.index("--selftest") + 1])
    app = QApplication(sys.argv)
    app.setApplicationName("HFLinkSim")
    win = MainWindow()
    win.show()
    if "--shot" in sys.argv:
        prefix = sys.argv[sys.argv.index("--shot") + 1]
        win.calculate()

        def grab(*_):
            app.processEvents()
            for i, metric in enumerate(("reliability", "snr", "signal")):
                win.show_metric(metric)
                win._hover(win.result["points"][win.direction][100])
                app.processEvents()
                win.grab().save(f"{prefix}_{i}.png")
            for _ in range(4):               # DAYLIGHT is the last theme
                win.next_theme()
            app.processEvents()
            win.grab().save(f"{prefix}_light.png")
            app.quit()

        def fail(message):
            print("FAILED:", message, file=sys.stderr)
            app.exit(1)

        win.worker.failed.disconnect()
        win.worker.done.connect(grab)
        win.worker.failed.connect(fail)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
