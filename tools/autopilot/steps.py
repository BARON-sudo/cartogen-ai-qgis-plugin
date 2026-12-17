"""Steps the HARNESS runs itself, so the tester agent never has to (PC trial 3, 2026-12-17: Codex lost its place in a card and every harness tool call it made opened a PowerShell window,
which the monitor then reported as an off-screen dialog). A row listed here is executed by the harness with QGIS's own Python; the agent is only shown the pictures and judges them.
Pure apart from files and the injected `run`."""
import json
import os
import re
import subprocess
import sys

_EXEC_SCRIPT = re.compile(r"exec\(open\(r?[\"']([^\"']+\.py)[\"']")
_BASENAME_OF = {"layout_check_script.py": "layout_check"}


def script_path(card, package):
    """The package script a card tells the tester to exec() in the QGIS console, as an absolute path, or ''. Pure."""
    m = _EXEC_SCRIPT.search(card.get("do", ""))
    if not m:
        return ""
    path = m.group(1).replace("<PACKAGE>", package).replace("\\\\", "\\")
    return path.replace("\\", os.sep) if os.sep == "/" else path


def qgis_python(qgis_dir, platform=sys.platform):
    """QGIS's own Python launcher (the same one PY.bat uses). Pure."""
    if platform.startswith("win"):
        return os.path.join(qgis_dir, "bin", "python-qgis.bat")
    return "python3"


def launcher_source(script, out_dir, plugin_src):
    """The little program the harness runs under QGIS's Python: boots QGIS the way run_smoke_headless does, exec()s the card's script and calls its run(). Pure."""
    return (
        "import os, sys\n"
        f"sys.path.insert(0, {plugin_src!r})\n"
        f"os.environ['CARTOGEN_LAYOUT_CHECK_DIR'] = {out_dir!r}\n"
        "from qgis.core import QgsApplication\n"
        "app = QgsApplication([b'autopilot-steps'], False)  # kept referenced: a dropped app is freed and crashes on Windows (crisis_scenarios, 2026-12-17)\n"
        "app.initQgis()\n"
        "try:\n"
        "    from processing.core.Processing import Processing\n"
        "    Processing.initialize()\n"
        "except Exception:\n"
        "    pass\n"
        f"ns = {{'__name__': 'autopilot_step'}}\n"
        f"exec(compile(open({script!r}, encoding='utf-8').read(), {script!r}, 'exec'), ns)\n"
        "ns['run'](quiet=True)\n"
        "app.exitQgis()\n")


def read_checks(out_dir):
    """(passed, failed_ids, pngs) from layout_check.json in out_dir, or None when it is missing or unreadable. Pure apart from files."""
    try:
        with open(os.path.join(out_dir, "layout_check.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    pngs = sorted(os.path.join(out_dir, f) for f in os.listdir(out_dir) if f.lower().endswith(".png"))
    return data.get("passed", 0), list(data.get("failed") or []), pngs


def pre_steps(card, package, qgis_dir, run=subprocess.run, platform=sys.platform, timeout_s=900):
    """Runs the harness's part of a row. None when the row has no such part. Otherwise a dict: notes (what the harness did, for the agent), images (files to show the agent),
    verdict (None, or (status, note, observations) when the harness already knows the answer and the agent is not needed)."""
    script = script_path(card, package)
    if not script or os.path.basename(script) not in _BASENAME_OF:
        return None
    out_dir = os.path.join(package, "results", "outputs", card["id"])
    os.makedirs(out_dir, exist_ok=True)
    launcher = os.path.join(package, "results", "autopilot", f"step_{card['id']}.py")
    os.makedirs(os.path.dirname(launcher), exist_ok=True)
    with open(launcher, "w", encoding="utf-8") as fh:
        fh.write(launcher_source(script, out_dir, os.path.join(package, "plugin")))
    try:
        proc = run([qgis_python(qgis_dir, platform), launcher], capture_output=True, text=True, timeout=timeout_s, check=False, cwd=package)
    except (OSError, subprocess.SubprocessError) as e:
        return {"notes": "", "images": [], "verdict": ("SKIP", f"the harness could not run the script: {type(e).__name__}", f"harness step failed to start: {e}")}
    checks = read_checks(out_dir)
    if checks is None:
        tail = " ".join(((proc.stdout or "") + (proc.stderr or "")).split())[-200:]
        return {"notes": "", "images": [], "verdict": ("FAIL", "the layout check script wrote no layout_check.json", f"harness ran the script, exit {proc.returncode}; output ends: {tail}")}
    passed, failed, pngs = checks
    if failed:
        return {"notes": "", "images": pngs, "verdict": ("FAIL", "failed checks: " + ", ".join(failed), f"harness ran the layout script: {passed} checks passed, failed: {', '.join(failed)}")}
    notes = (f"The harness already ran the layout script for you: {passed} checks passed, none failed, and it wrote {len(pngs)} page pictures (attached to this message). "
             "Do not run it again. Your part is only the visual check of the attached pages.")
    return {"notes": notes, "images": pngs, "verdict": None, "passed": passed}
