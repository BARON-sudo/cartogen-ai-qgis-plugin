"""Starting, watching, stopping and repairing QGIS, and the windows around it.

Platform commands are built by pure functions (tested on Linux for both Windows and POSIX); the thin class that runs them takes an injectable `run` and `popen`, so recovery logic is tested
with fakes. NOT run against a real Windows desktop yet: the Windows branch is written from the existing supervisor.ps1 and the Win32 API documentation."""
import contextlib
import glob
import ntpath
import os
import shutil
import subprocess
import sys
import time

CRASH_PROCESSES = ("qgiscrashhandler",)
CRASH_TITLES = ("qgis crash", "crash handler", "qgis has crashed", "qgis - crash", "an unexpected error")
HUNG_TITLE_MARK = "(not responding)"


def find_qgis(environ=None, platform=sys.platform, exists=os.path.isfile, glob_fn=glob.glob):
    """The installed QGIS folder (the one with bin/qgis-bin.exe) or ''. Windows: C:\\Program Files\\QGIS <version>, newest first; override with CARTOGEN_QGIS_DIR. Pure given the injected lookups."""
    env = environ if environ is not None else os.environ
    override = env.get("CARTOGEN_QGIS_DIR", "")
    exe = "qgis-bin.exe" if platform.startswith("win") else "qgis"
    join = ntpath.join if platform.startswith("win") else os.path.join
    if override and exists(join(override, "bin", exe)):
        return override
    if platform.startswith("win"):
        for folder in sorted(glob_fn(r"C:\Program Files\QGIS*"), reverse=True):
            if exists(join(folder, "bin", exe)):
                return folder
    return ""


def start_command(qgis_dir, package_dir, platform=sys.platform):
    """argv that opens QGIS with the watcher start-up script and the smoke project, exactly like supervisor.ps1. Pure."""
    join = ntpath.join if platform.startswith("win") else os.path.join
    exe = join(qgis_dir, "bin", "qgis-bin.exe" if platform.startswith("win") else "qgis")
    return [exe, "--code", join(package_dir, "tools", "smoke_watch_start.py"), join(package_dir, "3_test_files", "smoke_start.qgz")]


def kill_command(process_name, platform=sys.platform):
    """argv that force-stops every process of that name. Pure."""
    return ["taskkill", "/F", "/IM", process_name + ".exe"] if platform.startswith("win") else ["pkill", "-9", "-x", process_name]


def is_running_command(process_name, platform=sys.platform):
    return ["tasklist", "/FI", f"IMAGENAME eq {process_name}.exe", "/NH"] if platform.startswith("win") else ["pgrep", "-x", process_name]


def parse_running(output, process_name, returncode=0, platform=sys.platform):
    """Whether the process list shows the process. tasklist exits 0 either way, so Windows reads the text. Pure."""
    if platform.startswith("win"):
        return process_name.lower() in (output or "").lower() and "no tasks" not in (output or "").lower()
    return returncode == 0


def profile_ini(environ=None, platform=sys.platform):
    """The QGIS profile settings file (QGIS4.ini), where Cartogen AI's settings live ('' when unknown). Pure."""
    env = environ if environ is not None else os.environ
    if platform.startswith("win"):
        base = env.get("APPDATA", "")
        return os.path.join(base, "QGIS", "QGIS4", "profiles", "default", "QGIS", "QGIS4.ini") if base else ""
    home = env.get("HOME", "")
    return os.path.join(home, ".local", "share", "QGIS", "QGIS4", "profiles", "default", "QGIS", "QGIS4.ini") if home else ""


# ---- windows: pure geometry first, the Win32 enumeration second

def offscreen(rect, screen, min_visible=0.5):
    """True when less than `min_visible` of a window's area is on the screen. rect and screen are (left, top, right, bottom). A zero-size window is not off-screen (it is just not drawn). Pure."""
    left, top, right, bottom = rect
    area = max(0, right - left) * max(0, bottom - top)
    if area == 0:
        return False
    vis_w = max(0, min(right, screen[2]) - max(left, screen[0]))
    vis_h = max(0, min(bottom, screen[3]) - max(top, screen[1]))
    visible = vis_w * vis_h
    screen_area = max(0, screen[2] - screen[0]) * max(0, screen[3] - screen[1])
    if screen_area and visible / screen_area >= 0.9:
        return False                                  # a window bigger than the screen (QGIS maximised on a 1280x720 PC) fills it: that is not "off screen"; moving it each poll
                                                      # made the harness report an off-screen dialog and restart QGIS (PC trial 2, 2026-12-17)
    return visible / area < min_visible


def centred(rect, screen):
    """Where to move a window so it sits in the middle of the screen (left, top). Pure."""
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    return screen[0] + max(0, (screen[2] - screen[0] - w) // 2), screen[1] + max(0, (screen[3] - screen[1] - h) // 2)


def classify_windows(windows, screen):
    """windows = [{'title','rect','pid','visible'}]. Returns {'crash': [...], 'hung': [...], 'offscreen': [...]} of titles/ids to act on. Pure."""
    out = {"crash": [], "hung": [], "offscreen": []}
    for w in windows:
        title = (w.get("title") or "").lower()
        if not w.get("visible", True):
            continue
        if any(t in title for t in CRASH_TITLES):
            out["crash"].append(w)
        elif HUNG_TITLE_MARK in title:
            out["hung"].append(w)
        elif title and offscreen(w["rect"], screen):
            out["offscreen"].append(w)
    return out


def list_windows_win32():
    """Top-level visible windows and the virtual screen, via ctypes. Windows only; returns ([], None) elsewhere."""
    if not sys.platform.startswith("win"):
        return [], None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    windows = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        windows.append({"hwnd": int(hwnd), "title": buf.value, "rect": (rect.left, rect.top, rect.right, rect.bottom), "pid": pid.value, "visible": True})
        return True

    user32.EnumWindows(proc(cb), 0)
    screen = (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77), user32.GetSystemMetrics(76) + user32.GetSystemMetrics(78), user32.GetSystemMetrics(77) + user32.GetSystemMetrics(79))
    return windows, screen


def move_window_win32(hwnd, left, top):
    """Moves a window to (left, top) keeping its size and brings it to the front. Windows only."""
    if not sys.platform.startswith("win"):
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    ok = user32.MoveWindow(hwnd, left, top, rect.right - rect.left, rect.bottom - rect.top, True)
    user32.SetForegroundWindow(hwnd)
    return bool(ok)


class QgisController:
    """Start, stop, check and repair QGIS. `run` (subprocess.run-like), `popen`, `windows` and `sleep` are injectable."""

    def __init__(self, package_dir, qgis_dir, platform=sys.platform, run=subprocess.run, popen=subprocess.Popen, windows=list_windows_win32, mover=move_window_win32, sleep=time.sleep, log=None):
        self.package, self.qgis_dir, self.platform = package_dir, qgis_dir, platform
        self.run, self.popen, self.windows, self.mover, self.sleep = run, popen, windows, mover, sleep
        self.log = log or (lambda _t: None)
        self.proc_name = "qgis-bin" if platform.startswith("win") else "qgis"

    def running(self):
        try:
            r = self.run(is_running_command(self.proc_name, self.platform), capture_output=True, text=True, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError):
            return False
        return parse_running(r.stdout, self.proc_name, r.returncode, self.platform)

    def start(self):
        env = dict(os.environ, CARTOGEN_SMOKE_DIR=self.package)         # the watcher start-up script reads this
        argv = start_command(self.qgis_dir, self.package, self.platform)
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if self.platform.startswith("win") else 0
        self.log(f"starting QGIS: {argv[0]}")
        self.popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)

    def stop(self, force_after_s=20.0):
        """Closes QGIS (the process, not a polite File > Exit: the row is already abandoned), removes the crash handler window, waits until it is gone."""
        for name in (*CRASH_PROCESSES,):
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                self.run(kill_command(name, self.platform), capture_output=True, timeout=20, check=False)
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            self.run(kill_command(self.proc_name, self.platform), capture_output=True, timeout=20, check=False)
        waited = 0.0
        while self.running() and waited < force_after_s:
            self.sleep(1.0)
            waited += 1.0
        return not self.running()

    def restart(self, settle_s=5.0):
        ok = self.stop()
        self.sleep(settle_s)
        self.start()
        return ok

    def inspect(self):
        """What is wrong on screen right now: {'crash': [...], 'hung': [...], 'offscreen': [...]} (empty lists when nothing, or when not on Windows)."""
        wins, screen = self.windows()
        if not wins or screen is None:
            return {"crash": [], "hung": [], "offscreen": []}
        return classify_windows(wins, screen)

    def bring_onscreen(self):
        """Moves every off-screen window to the middle of the screen. Returns how many were moved."""
        wins, screen = self.windows()
        moved = 0
        for w in classify_windows(wins, screen)["offscreen"] if wins and screen else []:
            left, top = centred(w["rect"], screen)
            if self.mover(w["hwnd"], left, top):
                moved += 1
        return moved


def snapshot_profile(ini_path, dest_dir):
    """Copies the QGIS settings file aside (QGIS must be closed). Returns the copy's path or ''. Pure apart from files."""
    if not ini_path or not os.path.isfile(ini_path):
        return ""
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, "QGIS4.ini.pristine")
    if not os.path.isfile(dest):                # only the FIRST snapshot is the pristine one
        shutil.copy2(ini_path, dest)
    return dest


def restore_profile(ini_path, pristine):
    """Puts the pristine settings back (QGIS must be closed). True when it changed anything. Pure apart from files."""
    if not pristine or not os.path.isfile(pristine) or not ini_path:
        return False
    with open(pristine, "rb") as fh:
        want = fh.read()
    have = None
    if os.path.isfile(ini_path):
        with open(ini_path, "rb") as fh:
            have = fh.read()
    if have == want:
        return False
    shutil.copy2(pristine, ini_path)
    return True


def wait_for(predicate, timeout_s, interval_s=1.0, clock=time.monotonic, sleep=time.sleep):
    """True as soon as predicate() is true, False at the timeout. Pure given the clock."""
    end = clock() + timeout_s
    while True:
        if predicate():
            return True
        if clock() >= end:
            return False
        sleep(interval_s)
