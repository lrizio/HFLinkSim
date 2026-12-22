"""Builds build/HFLinkSim/HFLinkSim.exe (a folder, windowed) with PyInstaller, and a zip of it.

    py -3.14 build_exe.py

Needs ../AntennaCalc, the built engine/ folder and third_party/ITU-R-HF. A folder rather than a single
file, because the propagation data is large and a single file would unpack it at every start.
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ANTCALC = os.path.join(os.path.dirname(ROOT), "AntennaCalc")
ITU_DATA = os.path.join("third_party", "ITU-R-HF", "ITURHFProp", "Data")
BUILD = os.path.join(ROOT, "build")
APP = os.path.join(BUILD, "HFLinkSim")


def main():
    work = os.path.join(ROOT, "build_tmp")
    shutil.rmtree(work, ignore_errors=True)
    # the ITU data without its sample antennas (HFLinkSim writes its own)
    data = os.path.join(work, "itu_data")
    shutil.copytree(os.path.join(ROOT, ITU_DATA), data, ignore=shutil.ignore_patterns("Antenna"))

    add = [(os.path.join(ROOT, "engine"), "engine"), (data, ITU_DATA),
           (os.path.join(ROOT, "hflinksim", "ui", "coastlines.json"), os.path.join("hflinksim", "ui")),
           (os.path.join(ANTCALC, "icon.ico"), ".")]
    for name in ("AntennaCalc User Guide.pdf", os.path.join("build", "AntennaCalc User Guide.pdf"),
                 os.path.join("docs", "AntennaCalc User Guide.pdf")):
        if os.path.exists(os.path.join(ANTCALC, name)):          # the antenna page's Help menu opens it
            add.append((os.path.join(ANTCALC, name), "."))
            break

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--noconsole",
           "--name", "HFLinkSim", "--distpath", BUILD, "--workpath", work, "--specpath", work,
           "--paths", ROOT, "--paths", ANTCALC,
           "--collect-submodules", "hflinksim", "--collect-submodules", "antennacalc",
           "--collect-submodules", "scipy._external",
           "--collect-all", "timezonefinder", "--collect-all", "timezonefinder_data"]
    for source, target in add:
        cmd += ["--add-data", f"{source}{os.pathsep}{target}"]
    for module in ("matplotlib", "pytest", "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
                   "PySide6.Qt3DCore", "PySide6.QtQuick"):
        cmd += ["--exclude-module", module]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((ROOT, ANTCALC)))
    subprocess.check_call(cmd + [os.path.join(ROOT, "main.py")], env=env, cwd=ROOT)
    shutil.rmtree(work, ignore_errors=True)

    # files the user opens, next to the exe
    shutil.copytree(os.path.join(ROOT, "examples"), os.path.join(APP, "examples"))
    for name in (os.path.join("docs", "HFLinkSim_User_Guide.pdf"), "LICENSE", "THIRD_PARTY.md"):
        shutil.copy(os.path.join(ROOT, name), APP)
    print("built", os.path.join(APP, "HFLinkSim.exe"))
    print("zipped", shutil.make_archive(os.path.join(BUILD, "HFLinkSim-win64"), "zip", BUILD, "HFLinkSim"))


if __name__ == "__main__":
    main()
