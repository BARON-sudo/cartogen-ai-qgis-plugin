"""Two things the test kit does inside the running QGIS for a card step that the tester cannot do reliably by hand (v5 Haiku run, 2027-01-02).

1. Slow steps. C48, C52A and C53A ask the tester to press Stop or Esc while a request is still working. With a fast model every step was over before the
   press landed, so the Stopping label and the Stopped card were never seen. For those rows (row_setup.SETUP "slow_tools") the kit waits a few seconds before each
   tool step runs, on the agent's own worker thread, so the panel stays usable. If Stop is pressed during the wait, the step is not run and reports that, the way
   a long tool does when it notices Stop. Every other row runs at full speed: apply() sets the pause of every row, 0 when it has none.
2. Window width. C56A asked the tester to drag the Settings window's edge; the drag did nothing. A card step now writes narrow (or normal) into
   <short root>\\WINDOW.txt and the watcher resizes the open Cartogen window to its narrowest width (or back), then writes what it did into WINDOW_DONE.txt.

Nothing here changes the plugin's files. Never raises."""
import contextlib
import os
import sys
import time

WINDOW_REQUEST = "WINDOW.txt"
WINDOW_DONE = "WINDOW_DONE.txt"
_PAUSE = {"seconds": 0.0, "original": None, "cls": None}
STOPPED = "Stopped by the user before this step ran."


def _module(suffix):
    return next((m for name, m in list(sys.modules.items()) if name.endswith(suffix) and m is not None), None)


def set_tool_pause(seconds, cls=None):
    """Waits `seconds` before each tool step of the plugin's agent (0 puts the normal speed back). Returns what it did, as words for the setup log.
    `cls` is the agent class; by default the plugin's own CartogenAi."""
    seconds = max(0.0, float(seconds or 0))
    cls = cls or getattr(_module("core.agent.agent_orchestrator"), "CartogenAi", None)
    if cls is None:
        return "the agent was not found; steps run at normal speed"
    if _PAUSE["cls"] is not cls:
        if _PAUSE["cls"] is not None:
            _PAUSE["cls"]._execute_tool = _PAUSE["original"]          # one patched class at a time
        _PAUSE["original"], _PAUSE["cls"] = cls.__dict__.get("_execute_tool", cls._execute_tool), cls
    _PAUSE["seconds"] = seconds
    if not seconds:
        cls._execute_tool = _PAUSE["original"]
        return "steps run at normal speed"
    cls._execute_tool = _slow_execute_tool
    return f"each tool step waits {seconds:g} s before it runs"


def _slow_execute_tool(self, name, arguments):
    """The agent's _execute_tool with the pause in front (see the module docstring). Runs on the agent's worker thread."""
    signal = sys.modules.get(_PAUSE["cls"].__module__.rsplit(".agent.", 1)[0] + ".cancel_signal")       # the plugin's own, next to its agent package
    deadline = time.monotonic() + _PAUSE["seconds"]
    while time.monotonic() < deadline:
        time.sleep(0.2)
    if signal is not None and signal.is_cancelled():
        return {"success": False, "error": STOPPED}
    return _PAUSE["original"](self, name, arguments)


def _cartogen_window():
    """The open top-level window of the plugin (Settings, Connections, Memory, Privacy), or None."""
    from qgis.PyQt.QtWidgets import QApplication, QDialog
    found = [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible() and "cartogen" in type(w).__module__.lower()]
    return found[-1] if found else None


def set_window(mode, window=None):
    """Resizes the open Cartogen window: narrow = its narrowest width, normal = the width it asks for. Returns what it did. Never raises."""
    try:
        from qgis.PyQt.QtWidgets import QApplication
        window = window if window is not None else _cartogen_window()
        if window is None:
            return "no Cartogen window is open; open it first, then write the word again"
        width = window.minimumWidth() if mode == "narrow" else max(window.minimumWidth(), window.sizeHint().width())
        window.resize(max(width, 1), window.height())
        QApplication.processEvents()
        return f"{window.windowTitle() or type(window).__name__} is {window.width()} px wide"
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def window_request(root, apply=set_window):
    """Handles <root>\\WINDOW.txt like PANEL.txt: reads narrow or normal, removes the file, writes the answer into WINDOW_DONE.txt. Returns the answer, or ''."""
    path = os.path.join(root, WINDOW_REQUEST)
    try:
        with open(path, encoding="utf-8-sig") as fh:
            word = fh.read().strip().lower()
    except OSError:
        return ""
    with contextlib.suppress(OSError):
        os.remove(path)
    mode = next((m for m in ("narrow", "normal") if m in word), "")
    answer = apply(mode) if mode else f"'{word[:40]}' is not narrow or normal; nothing changed"
    with contextlib.suppress(OSError), open(os.path.join(root, WINDOW_DONE), "w", encoding="utf-8") as fh:
        fh.write(f"{word[:40]}: {answer}\n")
    return answer
