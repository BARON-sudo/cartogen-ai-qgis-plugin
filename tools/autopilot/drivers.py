"""The testers: the Codex CLI and the Gemini CLI (CLI only, Alaa 2026-12-16). Each is started once per attempt with the card in its prompt, brings its own computer-use skill for the screen, mouse and
keyboard, and reaches the harness tools (files, the row's private copy, QGIS control, the result line) by running `python tools/run_autopilot.py tool <name> --json ...`.

What the harness adds around the CLI process (the same safety net for every CLI call):
- a watchdog loop: QGIS crash, 'Not Responding' and off-screen windows are checked every few seconds through the runner's monitor, and a crash kills the CLI at once instead of letting it click at a dead window;
- the row is finished the moment its result line appears on disk (the CLI gets a short grace period, then is stopped), so no tokens are spent after the verdict;
- an idle watchdog (no new output for a long time = stuck) and a wall-clock limit, both ending in a failure kind the runner turns into a retry, a failover or a skip;
- early detection of a usage limit in the live output, so a CLI that would sit retrying for an hour is stopped and the next tester takes over;
- the card is put into the prompt (no 'read the card' round trip), one session per attempt, no history carried between rows.

Nothing here has run against the real CLIs from the cloud session: the loop is tested with fake processes (tests/test_autopilot.py). The first real run is the check, see the plan."""
import contextlib
import json
import shutil
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import ClassVar

from . import failures

QUOTA_LIVE = re.compile(r"usage limit|RESOURCE_EXHAUSTED|exhausted your capacity|quota (?:exceeded|will reset)|credit balance|rate.?limit(?:ed)? ", re.I)


@dataclass
class Budget:
    max_seconds: float = 1500.0        # wall clock per attempt (slow rows carry their own, larger value from the runner)
    idle_seconds: float = 900.0        # no new output from the CLI for this long = stuck (long screen actions still print progress)
    poll_seconds: float = 3.0
    monitor_every_s: float = 10.0
    grace_seconds: float = 20.0        # after the result line appears, how long the CLI may take to exit by itself


@dataclass
class DriverResult:
    kind: str = ""                     # "" when the row was recorded; otherwise a failures.* kind
    detail: str = ""
    steps: int = 0
    usage: dict = field(default_factory=lambda: {"input": 0, "output": 0})
    transcript: list = field(default_factory=list)       # short lines for results/autopilot/transcripts/<row>.txt (no secrets)

    @property
    def ok(self):
        return not self.kind


class Driver:
    name = "driver"

    def run_row(self, card, toolbox, system_prompt, budget, monitor=None):  # pragma: no cover - interface
        raise NotImplementedError


def kill_tree(proc, platform=sys.platform, run=subprocess.run):
    """Stops the CLI and everything it started (the CLI launches its own helpers). Windows: taskkill /T; elsewhere kill. Never raises."""
    try:
        if platform.startswith("win"):
            run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=20, check=False)
        else:
            proc.kill()
    except (OSError, subprocess.SubprocessError, AttributeError):
        with contextlib.suppress(OSError, AttributeError):
            proc.kill()


def parse_usage(text):
    """Best-effort token counts from a `codex exec --json` stream (a 'usage' object with input_tokens / output_tokens). Zeros when absent. Pure."""
    total = {"input": 0, "output": 0}
    for line in (text or "").splitlines():
        if '"usage"' not in line:
            continue
        try:
            u = json.loads(line).get("usage") or {}
        except (ValueError, AttributeError):
            continue
        total["input"] += int(u.get("input_tokens", 0) or 0)
        total["output"] += int(u.get("output_tokens", 0) or 0)
    return total


_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_version(text):
    """(major, minor, patch) from the first x.y.z in a `--version` output, or None. Pure."""
    m = _VERSION.search(text or "")
    return tuple(int(g) for g in m.groups()) if m else None


def pick_newest(found):
    """The path with the highest version from [(path, version_or_None)], first on PATH winning a tie; a path whose version could not be read comes last. None when empty. Pure.

    PC run 2026-12-17: the Codex desktop app's bundled codex 0.173.0 sat earlier on PATH than the npm install of 0.178.0, so `shutil.which` found the old one and the run used it."""
    best = None
    for path, version in found:
        if best is None or (version or (-1,)) > (best[1] or (-1,)):
            best = (path, version)
    return best[0] if best else None


def candidates_on_path(name, path_value=None, which=shutil.which):
    """Every runnable `name` on PATH in PATH order (not just the first), one per folder, each only once. Windows extensions are handled by `which` itself."""
    seen, out = set(), []
    for folder in (path_value if path_value is not None else os.environ.get("PATH", "")).split(os.pathsep):
        if not folder:
            continue
        found = which(name, path=folder)
        key = os.path.normcase(os.path.realpath(found)) if found else None
        if found and key not in seen:
            seen.add(key)
            out.append(found)
    return out


def find_cli(name, override="", run=subprocess.run, candidates=None):
    """(path, version, others): the CLI to use. An explicit `override` (the --codex-path flag or the AUTOPILOT_CODEX / AUTOPILOT_GEMINI environment variable) wins; otherwise the newest version on PATH.
    `others` lists the other copies found as (path, version) so the selftest can say which one shadows which. (None, None, []) when there is none."""
    chosen = override or os.environ.get(f"AUTOPILOT_{name.upper()}", "")
    if chosen:
        return chosen, _version_of(chosen, run), []
    found = [(p, _version_of(p, run)) for p in (candidates if candidates is not None else candidates_on_path(name))]
    best = pick_newest(found)
    return best, dict(found).get(best) if best else None, [f for f in found if f[0] != best]


def _version_of(path, run=subprocess.run):
    try:
        out = run([path, "--version"], capture_output=True, text=True, timeout=30, check=False)
        return parse_version((out.stdout or "") + " " + (out.stderr or ""))
    except (OSError, subprocess.SubprocessError):
        return None


def _agent_texts(stream):
    """The text of the agent's messages in a `codex exec --json` stream, plus the raw stream for CLIs that print plain text. Pure."""
    parts = []
    for raw in (stream or "").splitlines():
        line = raw.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            item = obj.get("item") if isinstance(obj, dict) else None
            for holder in (item, obj):
                if isinstance(holder, dict) and isinstance(holder.get("text"), str):
                    parts.append(holder["text"])
                    break
        else:
            parts.append(line)
    return "\n".join(parts)


def parse_verdict(stream):
    """(status, note, observations) from the LAST `RESULT {json}` line the agent wrote, or None. The prompt example is `RESULT {"status": "PASS", ...}`; a copy of the prompt echoed
    back has the placeholder note 'one line' and is ignored. Pure."""
    found = None
    for text in (_agent_texts(stream), stream or ""):
        for m in re.finditer(r"RESULT\s*(\{[^\n]*\})", text):
            try:
                obj = json.loads(m.group(1))
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("status") and obj.get("note") != "one line":
                found = (str(obj["status"]), str(obj.get("note", "")), str(obj.get("observations", "")))
        if found:
            break
    return found


class CliDriver(Driver):
    TEMPLATES: ClassVar[dict] = {
        # {prompt} is passed as ONE argument, {package} is the package folder. Flags are the documented ones (Codex: learn.chatgpt.com/docs/non-interactive-mode: `codex exec`, `--sandbox danger-full-access`,
        # `--json`; Gemini CLI: `--prompt`, `--yolo`); `run_autopilot.py selftest` checks each against `--help`, and extra flags (model, reasoning effort) can be added with --codex-args / --gemini-args.
        # `-c approval_policy="never"`: PC trial 2 (2026-12-17, codex-cli 0.178.0) printed "This thread is configured to ask a human for approval. codex exec runs non-interactively and
        # immediately rejects approval requests", so every approval-gated step (screen control, a script) was refused and the tester wandered. A config override works on `exec` whatever
        # the global flags are; the sandbox flag still bounds what it can touch. Unverified against 0.178 on the PC until the next run.
        "codex": ["codex", "exec", "--sandbox", "danger-full-access", "-c", 'approval_policy="never"', "--skip-git-repo-check", "--json", "-C", "{package}", "{prompt}"],
        "gemini": ["gemini", "--yolo", "--prompt", "{prompt}"],
    }
    HELP_FLAGS: ClassVar[dict] = {"codex": ("--sandbox", "--json"), "gemini": ("--prompt", "--yolo")}
    # `--json` belongs to the `exec` subcommand, so Codex's flags are looked up in `codex exec --help`; `codex --help` does not list it (PC run 2026-12-17: a false "missing --json").
    HELP_ARGS: ClassVar[dict] = {"codex": ("exec", "--help"), "gemini": ("--help",)}

    def __init__(self, which="codex", template=None, extra_args=(), popen=subprocess.Popen, clock=time.monotonic, sleep=time.sleep, kill=kill_tree, env_extra=None, path=None):
        self.which = which
        base = list(template or self.TEMPLATES[which])
        if path:
            base[0] = path
        self.template = base[:-1] + list(extra_args) + base[-1:]         # extra flags go before the prompt, which stays last
        self.popen, self.clock, self.sleep, self.kill, self.env_extra = popen, clock, sleep, kill, env_extra or {}
        self.name = f"cli:{which}"

    def argv(self, prompt, package, images=()):
        argv = [p.replace("{prompt}", prompt).replace("{package}", package) if "{" in p else p for p in self.template]
        if images and self.which == "codex":
            # `--image` takes a list of files, so `--` ends it before the prompt. Unverified against codex 0.178 on the PC.
            argv = argv[:-1] + [a for img in images for a in ("--image", img)] + ["--", argv[-1]]
        return argv

    def run_row(self, card, toolbox, system_prompt, budget, monitor=None):
        res = DriverResult()
        out_dir = os.path.join(toolbox.results, "autopilot", "transcripts")
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{card['id']}_{self.which}_output.txt")
        env = dict(os.environ, AUTOPILOT_PACKAGE=toolbox.package, AUTOPILOT_ROW=card["id"], **self.env_extra)
        try:
            with open(out_path, "wb") as sink:
                proc = self.popen(self.argv(system_prompt, toolbox.package, getattr(toolbox, "images", ())), stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, cwd=toolbox.package)
        except FileNotFoundError:
            res.kind, res.detail = failures.AUTH, f"{self.which} is not installed or not on PATH"
            return res
        except OSError as e:
            res.kind, res.detail = failures.UNKNOWN, f"could not start {self.which}: {e}"
            return res
        start = last_growth = last_monitor = self.clock()
        last_size, recorded_at, last_size_v = 0, None, -1
        while True:
            self.sleep(budget.poll_seconds)
            now = self.clock()
            size = _size(out_path)
            if size != last_size:
                last_size, last_growth = size, now
                tail = _tail(out_path)
                if QUOTA_LIVE.search(tail) and failures.classify(tail) == failures.USAGE_LIMIT:
                    return self._stop(proc, res, out_path, failures.USAGE_LIMIT, "usage limit in the live output")
            if recorded_at is None and getattr(toolbox, "verdict_mode", False) and size != last_size_v:
                last_size_v = size
                if parse_verdict(_read(out_path)):
                    recorded_at = now                            # the agent's RESULT line is out: give the CLI a moment to exit, then record it ourselves
            if recorded_at is None and _recorded_on_disk(toolbox):
                recorded_at = now
            code = proc.poll()
            if code is not None:
                break
            if recorded_at is not None and now - recorded_at >= budget.grace_seconds:
                self.kill(proc)                                  # the verdict is in: stop paying for the CLI's closing remarks
                break
            if recorded_at is None:
                if now - start > budget.max_seconds:
                    return self._stop(proc, res, out_path, failures.TIMEOUT, f"{self.which} ran over {int(budget.max_seconds)} s")
                if now - last_growth > budget.idle_seconds:
                    return self._stop(proc, res, out_path, failures.AGENT_STUCK, f"no output from {self.which} for {int(budget.idle_seconds)} s")
                if monitor and now - last_monitor >= budget.monitor_every_s:
                    last_monitor = now
                    kind, note = monitor()
                    if kind:
                        return self._stop(proc, res, out_path, kind, note)
        out = _read(out_path)
        res.transcript.append(out[-4000:])
        res.usage = parse_usage(out)
        res.steps = out.count('"item.completed"') or out.count("\n")
        if getattr(toolbox, "verdict_mode", False) and not _recorded_on_disk(toolbox):
            verdict = parse_verdict(out)
            if verdict:
                text, is_error = toolbox.call("record_result", {"status": verdict[0], "note": verdict[1] or "see observations", "observations": verdict[2]})
                if is_error:
                    res.transcript.append("harness could not record the agent's RESULT: " + text)
        if _recorded_on_disk(toolbox):
            toolbox.recorded = toolbox.recorded or "recorded"
            return res
        rc = proc.poll()
        res.kind = failures.classify(out) if rc else failures.NO_RESULT
        if res.kind == failures.UNKNOWN and not rc:
            res.kind = failures.NO_RESULT
        res.detail = f"exit {rc}: " + out.strip()[-300:]
        return res

    def _stop(self, proc, res, out_path, kind, detail):
        self.kill(proc)
        out = _read(out_path)
        res.transcript.append(out[-4000:])
        res.usage = parse_usage(out)
        res.kind, res.detail = kind, detail + ": " + out.strip()[-300:]
        return res


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _tail(path, n=4000):
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - n))
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _recorded_on_disk(toolbox):
    from smoke_cards import load_results
    line = load_results(toolbox.results).get(toolbox.row_id)
    return bool(line) and float(line.get("started") or 0) >= toolbox.started - 1


class ScriptedDriver(Driver):
    """For tests: `script(card, toolbox)` returns a DriverResult (and may call toolbox.call)."""

    def __init__(self, script, name="scripted"):
        self.script, self.name = script, name

    def run_row(self, card, toolbox, system_prompt, budget, monitor=None):
        return self.script(card, toolbox) or DriverResult()
