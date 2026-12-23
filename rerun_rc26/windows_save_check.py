"""rc26 headless rerun, Windows half (no QGIS): does the L6 dashboard default name now save on Windows in the rc25 package folder, and is a typed
folder accepted as an answer? Prints one JSON line per check and exits 1 if any check fails."""
import datetime
import json
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from cartogen_ai.core.agent import agent_orchestrator as agent_mod  # noqa: E402
from cartogen_ai.core.agent import task_matcher as tm  # noqa: E402
from cartogen_ai.core.agent.tools import export_tools as et  # noqa: E402

FOLDER = (r"C:\RCTest\cartogen_ai_rc26_two_rows_1.20.0\cartogen_ai_computer_use_1.20.0\results\outputs\L6-middle-east-hazard-watch"
          r"\data\20_processed")
TITLE = "Middle East Hazard Dashboard | 34-60 E, 12-42 N | Retrieved 23 December 2026 | USGS M4.5+ past 30 days and current GDACS alerts"
NOW = datetime.datetime(2026, 12, 23, 23, 26, 9)
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(json.dumps({"check": name, "result": "PASS" if ok else "FAIL", "detail": str(detail)}))


def long_paths_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
            return winreg.QueryValueEx(k, "LongPathsEnabled")[0]
    except Exception as exc:  # noqa: BLE001
        return f"unknown ({exc})"


os.makedirs(FOLDER, exist_ok=True)
print(json.dumps({"info": "LongPathsEnabled on this runner", "value": long_paths_enabled(), "python": sys.version}))

# Control: the rc25 name (the whole title) in the same folder, as the rc25 plugin built it.
old = os.path.join(FOLDER, f"{et._sanitize_filename(TITLE)}_{NOW.strftime('%Y%m%d_%H%M%S')}.html")
try:
    with open(old, "w", encoding="utf-8") as fh:
        fh.write("<html></html>")
    control = "written (this runner allows long paths, so it cannot reproduce the rc25 failure by itself)"
except OSError as exc:
    control = f"refused as in rc25: {exc}"
print(json.dumps({"info": "control: rc25 name", "length": len(old), "outcome": control}))

with mock.patch.object(et, "_default_export_dir", return_value=FOLDER):
    new = et._dashboard_output_path(TITLE, now=NOW)
check("rc26 default dashboard path is under 240 characters", len(new) <= 240, f"{len(new)} characters: {new}")
try:
    with open(new, "w", encoding="utf-8") as fh:
        fh.write("<html><body>dashboard</body></html>")
    with open(new, encoding="utf-8") as fh:
        check("rc26 default dashboard path saves and reads back on Windows", "dashboard" in fh.read(), new)
except OSError as exc:
    check("rc26 default dashboard path saves and reads back on Windows", False, exc)

for answer in (r"C:\rc21test\L6", "C:/rc21test/L6", r"D:\maps\dashboards"):
    check(f"typed folder {answer!r} is an answer, not a stray fragment", not tm.is_stray_fragment(answer), "")

agent = agent_mod.CartogenAi.__new__(agent_mod.CartogenAi)
agent.task_manager = mock.MagicMock()
agent.task_manager.tasks = []
reply = ("I could not save the dashboard because the default file path is too long for Windows. Which folder should I save it in?\n\n"
         f"{agent_mod.TOOL_ERROR_NOTE_MARK} a tool call in this turn (`generate_html_dashboard`) actually returned an error that isn't reflected above: "
         "generate_html_dashboard failed: [Errno 2] No such file or directory: '" + old + "'")
agent._read_history_snapshot = lambda: [{"role": "assistant", "content": reply}]
check("the rc25 L6 exchange: the folder answer after the error note is not blocked", not agent._is_stray_fragment_turn(r"C:\rc21test\L6"), "")
check("the rc25 L6 exchange: a key: value answer after the question is not blocked", not agent._is_stray_fragment_turn("folder: C:\\rc21test\\L6"), "")
hint = et._path_failure_hint(FileNotFoundError(2, "No such file or directory"), old)
check("a failed long-path write says why", "260" in hint and "do not invent a folder" in hint, hint)
sys.exit(0 if all(results) else 1)
