"""Builds the state-check package (owner's plan, 2027-01-02): the plugin zip under test, tools/state_checks.py and its start script, and
RUN_STATE_CHECKS.bat, which installs that plugin into QGIS, runs the checks inside QGIS with no model and no agent, and shows results/STATE_CHECKS.txt.

  python3 tools/build_state_checks.py --plugin-zip dist/cartogen_ai_v1.20.1.zip --out-dir DIR --label "1.20.1 test build <sha>"
"""
import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "cartogen_ai_state_checks_1.20.1"

RUN = r"""@echo off
rem Installs the plugin in this package into QGIS 4, runs the state checks INSIDE QGIS (no model, no agent, nothing to click) and shows the results.
rem QGIS opens, runs the checks for about two minutes and closes by itself. Do not touch it while it runs.
setlocal
set PKG=%~dp0
set PKG=%PKG:~0,-1%
set QGIS=C:\Program Files\QGIS 4.2.3
if not exist "%QGIS%\bin\qgis-bin.exe" for /d %%D in ("C:\Program Files\QGIS*") do if exist "%%D\bin\qgis-bin.exe" set QGIS=%%D
if not exist "%QGIS%\bin\qgis-bin.exe" (echo Cannot find qgis-bin.exe under C:\Program Files. & pause & exit /b 2)
set PLUGINS=%APPDATA%\QGIS\QGIS4\profiles\default\python\plugins
tasklist /fi "imagename eq qgis-bin.exe" 2>nul | find /i "qgis-bin.exe" >nul
if not errorlevel 1 (echo QGIS is open. Close it, then run this file again, so the plugin of this package can be installed. & pause & exit /b 3)
if exist "%PLUGINS%\cartogen_ai_plugin" rmdir /s /q "%PLUGINS%\cartogen_ai_plugin"
mkdir "%PLUGINS%" 2>nul
powershell -NoProfile -Command "Expand-Archive -Force -Path (Get-ChildItem '%PKG%\1_plugin\cartogen_ai_v*.zip' | Select-Object -First 1).FullName -DestinationPath '%PLUGINS%'"
if exist "%PKG%\results\STATE_CHECKS.txt" del "%PKG%\results\STATE_CHECKS.txt"
mkdir "%PKG%\results" 2>nul
set CARTOGEN_STATE_DIR=%PKG%
echo Running the state checks inside QGIS ("%QGIS%"). QGIS opens and closes by itself. Do not touch it.
start "" /wait /max "%QGIS%\bin\qgis-bin.exe" --code "%PKG%\tools\state_checks_start.py"
if not exist "%PKG%\results\STATE_CHECKS.txt" (echo No results file was written: QGIS closed before the checks ran. & pause & exit /b 4)
echo.
type "%PKG%\results\STATE_CHECKS.txt"
start "" notepad "%PKG%\results\STATE_CHECKS.txt"
echo.
echo The results are in results\STATE_CHECKS.txt (and results\state_screens for pictures).
pause
"""

README = """Cartogen AI 1.20.1 state checks

What it is: a script that runs inside QGIS on this PC with the Cartogen plugin of this package. It does each check through the plugin's own code and
measures the result directly (files on disk and their size, a layout's map extent against the layer's, a note inside the saved .qgz, a dialog opened by a
real mouse click, a window's width, how dark a window is). No model and no agent take part, and no one judges a screenshot: the same build gives the same
answer every run.

How to run it: close QGIS, then double-click RUN_STATE_CHECKS.bat. QGIS opens, runs the checks and closes by itself (about two minutes). Then
results\\STATE_CHECKS.txt opens: one line per check, PASS, FAIL or SKIP, with what was measured.

What it changes: it installs the plugin in 1_plugin into your QGIS profile (replacing the Cartogen plugin there, as RUN_EVERYTHING does), and it sets the
QGIS theme to Night Mapping for one check and back afterwards. It writes its test files into a temporary folder. It does not need the internet.

Release checks (1.20.1) must all PASS. The checks marked 1.21 are the UI polish rows you moved to 1.21; they are reported, not release blockers.
"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build(plugin_zip, out_dir, label):
    stage = os.path.join(tempfile.mkdtemp(prefix="cartogen_state_build_"), NAME)
    os.makedirs(os.path.join(stage, "1_plugin"))
    os.makedirs(os.path.join(stage, "tools"))
    os.makedirs(os.path.join(stage, "results"))
    shutil.copy(plugin_zip, os.path.join(stage, "1_plugin", os.path.basename(plugin_zip)))
    with open(os.path.join(stage, "1_plugin", "checksum_sha256.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"{sha256(plugin_zip)}  {os.path.basename(plugin_zip)}\n")
    for name in ("state_checks.py", "state_checks_start.py"):
        shutil.copy(os.path.join(ROOT, "tools", name), os.path.join(stage, "tools", name))
    with open(os.path.join(stage, "RUN_STATE_CHECKS.bat"), "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(RUN.replace("\r\n", "\n"))
    with open(os.path.join(stage, "README.txt"), "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(README)
    with open(os.path.join(stage, "BUILD.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"state checks + plugin {label} built {time.strftime('%Y-%m-%d %H:%M')}\n")
    with open(os.path.join(stage, "results", "README.txt"), "w", encoding="utf-8") as fh:
        fh.write("STATE_CHECKS.txt appears here after RUN_STATE_CHECKS.bat.\n")
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, NAME + ".zip")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _dirs, files in os.walk(stage):
            for f in files:
                full = os.path.join(folder, f)
                z.write(full, os.path.relpath(full, os.path.dirname(stage)))
    return target


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plugin-zip", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--label", required=True)
    args = ap.parse_args(argv)
    target = build(args.plugin_zip, args.out_dir, args.label)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
