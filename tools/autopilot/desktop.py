"""The screen, mouse and keyboard, as the members of Anthropic's computer toolset (computer_toolset_20260801) expect them.

`pyautogui` and `mss` (or Pillow's ImageGrab) are imported only when a real desktop is driven, so this module imports and is tested everywhere. The pure parts (screenshot scaling, key
names, what is blocked) are unit-tested; the real mouse and keyboard have never been driven from here (no desktop in the cloud session).
Install on the test PC:  pip install anthropic pyautogui pillow mss"""
import base64
import io
import math

from .consent import looks_like_secret

MAX_EDGE = 1568                  # long edge sent to the model; the API rejects larger images and does not resize (1568 also stays under the stricter per-side limit once a conversation holds more than 20 images)
MAX_TOKENS_VISUAL = 4000         # ceil(w/28)*ceil(h/28), kept under the model's 4,784-token limit with headroom

_KEYS = {"return": "enter", "escape": "esc", "page_down": "pagedown", "page_up": "pageup", "super": "win", "super_l": "win", "control": "ctrl", "backspace": "backspace", "delete": "delete",
         "space": "space", "tab": "tab", "left": "left", "right": "right", "up": "up", "down": "down", "home": "home", "end": "end", "alt": "alt", "shift": "shift", "meta": "win", "cmd": "win"}


def fit(width, height, max_edge=MAX_EDGE, max_tokens=MAX_TOKENS_VISUAL):
    """(out_w, out_h) the screenshot is scaled to. Never up. Respects both the long-edge limit and the visual-token limit. Pure."""
    scale = min(1.0, max_edge / max(width, height))
    w, h = max(1, int(width * scale)), max(1, int(height * scale))
    while math.ceil(w / 28) * math.ceil(h / 28) > max_tokens:
        w, h = int(w * 0.95), int(h * 0.95)
    return w, h


def to_screen(x, y, shot_size, screen_size):
    """Model coordinates (in the scaled screenshot) -> real screen pixels. Pure."""
    return round(x * screen_size[0] / shot_size[0]), round(y * screen_size[1] / shot_size[1])


def parse_key(text):
    """'ctrl+Shift+S' -> ['ctrl','shift','s'] in pyautogui's names. Pure."""
    return [_KEYS.get(p.strip().lower(), p.strip().lower()) for p in str(text).split("+") if p.strip()]


class DesktopError(Exception):
    pass


class Desktop:
    """Executes one computer-toolset member. `gui` and `grab` are injectable (fakes in tests); by default pyautogui and a screen grab are loaded on first use."""

    def __init__(self, gui=None, grab=None, sleep=None, max_edge=MAX_EDGE):
        self._gui, self._grab, self.max_edge = gui, grab, max_edge
        import time
        self.sleep = sleep or time.sleep
        self.shot_size = None
        self.screen_size = None

    # --- lazy real backends
    @property
    def gui(self):
        if self._gui is None:
            import pyautogui
            pyautogui.FAILSAFE = False                  # the corner fail-safe would abort the run on a mouse that rests in a corner; the runner has its own stop
            self._gui = pyautogui
        return self._gui

    def grab(self):
        """A PIL image of the whole screen."""
        if self._grab is not None:
            return self._grab()
        from PIL import ImageGrab
        return ImageGrab.grab(all_screens=False)

    # --- helpers
    def screenshot_png(self, region=None):
        img = self.grab()
        self.screen_size = img.size
        if region:
            ss = self.shot_size or img.size
            x0, y0 = to_screen(region[0], region[1], ss, img.size)
            x1, y1 = to_screen(region[2], region[3], ss, img.size)
            img = img.crop((x0, y0, x1, y1))
        else:
            self.shot_size = fit(*img.size, max_edge=self.max_edge)
        if not region and self.shot_size != img.size:
            img = img.resize(self.shot_size)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def _pt(self, coordinate):
        if self.shot_size is None or self.screen_size is None:
            self.screenshot_png()
        return to_screen(coordinate[0], coordinate[1], self.shot_size, self.screen_size)

    # --- the members
    def execute(self, name, args):
        """(kind, payload): ('image', png_bytes) for screenshot and zoom, ('text', str) for everything else. Raises DesktopError for a refused or failed action."""
        a = args or {}
        g = self.gui if name not in ("screenshot", "zoom", "wait", "cursor_position") else None
        if name == "screenshot":
            return "image", self.screenshot_png()
        if name == "zoom":
            return "image", self.screenshot_png(region=a["region"])
        if name == "wait":
            self.sleep(min(float(a.get("duration", 1)), 300))
            return "text", "OK"
        if name == "cursor_position":
            x, y = self.gui.position()
            return "text", f"X={x}, Y={y}"
        if name in ("left_click", "right_click", "middle_click", "double_click", "triple_click"):
            kwargs = {}
            if a.get("coordinate"):
                kwargs["x"], kwargs["y"] = self._pt(a["coordinate"])
            held = parse_key(a["text"]) if a.get("text") else []
            for k in held:
                g.keyDown(k)
            try:
                {"left_click": lambda: g.click(**kwargs), "right_click": lambda: g.rightClick(**kwargs), "middle_click": lambda: g.middleClick(**kwargs),
                 "double_click": lambda: g.doubleClick(**kwargs), "triple_click": lambda: g.tripleClick(**kwargs)}[name]()
            finally:
                for k in reversed(held):
                    g.keyUp(k)
            return "text", "OK"
        if name == "mouse_move":
            x, y = self._pt(a["coordinate"])
            g.moveTo(x, y)
            return "text", "OK"
        if name == "left_click_drag":
            x0, y0 = self._pt(a["start_coordinate"])
            x1, y1 = self._pt(a["coordinate"])
            g.moveTo(x0, y0)
            g.dragTo(x1, y1, duration=0.4, button="left")
            return "text", "OK"
        if name in ("left_mouse_down", "left_mouse_up"):
            (g.mouseDown if name.endswith("down") else g.mouseUp)(button="left")
            return "text", "OK"
        if name == "scroll":
            if a.get("coordinate"):
                g.moveTo(*self._pt(a["coordinate"]))
            n = int(a.get("scroll_amount", 3))
            d = a.get("scroll_direction", "down")
            if d in ("up", "down"):
                g.scroll(n if d == "up" else -n)
            else:
                g.hscroll(n if d == "right" else -n)
            return "text", "OK"
        if name == "type":
            text = a.get("text", "")
            if looks_like_secret(text):
                raise DesktopError("refused: the text looks like an API key or password. Keys are never typed by the agent.")
            g.write(text, interval=0.01)
            return "text", "OK"
        if name == "key":
            keys = parse_key(a.get("text", ""))
            for _ in range(int(a.get("repeat", 1))):
                g.hotkey(*keys) if len(keys) > 1 else g.press(keys[0])
            return "text", "OK"
        if name == "hold_key":
            keys = parse_key(a.get("text", ""))
            for k in keys:
                g.keyDown(k)
            self.sleep(min(float(a.get("duration", 1)), 300))
            for k in reversed(keys):
                g.keyUp(k)
            return "text", "OK"
        raise DesktopError(f"unknown computer action {name}")


def png_block(png):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(png).decode("ascii")}}


COMPUTER_MEMBERS = ("screenshot", "zoom", "left_click", "right_click", "middle_click", "double_click", "triple_click", "left_click_drag", "mouse_move", "left_mouse_down", "left_mouse_up",
                    "cursor_position", "scroll", "type", "key", "hold_key", "wait")
