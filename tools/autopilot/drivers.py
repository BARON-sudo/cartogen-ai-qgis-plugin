"""The testers. A driver gets one card and the harness tools and either records a result (through ToolBox) or fails with a failure kind from failures.py.

HaikuDriver  : Claude Haiku 5.5 through the Anthropic API with the computer toolset (computer_toolset_20260801, GA, no beta header) plus the harness tools. The harness executes every action.
CliDriver    : the Codex CLI or the Gemini CLI as the tester, for use as a fallback or as the simulated human. The CLI brings its own computer-use skill; it reaches the harness tools by running
               `python tools/run_autopilot.py tool <name> --json ...` (it needs a shell, which both CLIs have).
ScriptedDriver: a fake for tests.

Nothing here has called the real API or CLIs from the cloud session: the loop is tested with fake clients (tests/test_autopilot.py). The first real run is the check, see the plan."""
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import ClassVar

from . import failures
from .desktop import COMPUTER_MEMBERS, Desktop, DesktopError, png_block

DEFAULT_MODEL = "claude-haiku-5-5"


@dataclass
class Budget:
    max_steps: int = 120               # model turns per attempt
    max_seconds: float = 1500.0        # wall clock per attempt (slow rows carry their own, larger value from the runner)
    stuck_after: int = 6               # identical screen + identical action this many times in a row = stuck


@dataclass
class DriverResult:
    kind: str = ""                     # "" when the row was recorded; otherwise a failures.* kind
    detail: str = ""
    steps: int = 0
    usage: dict = field(default_factory=lambda: {"input": 0, "output": 0})
    transcript: list = field(default_factory=list)       # short lines for results/autopilot/transcripts/<row>.txt (no screenshots, no secrets)

    @property
    def ok(self):
        return not self.kind


class StuckDetector:
    """True when the same action has been taken on the same screen `n` times in a row. Pure."""

    def __init__(self, n):
        self.n, self.last, self.count = n, None, 0

    def push(self, action_sig, screen_hash):
        sig = (action_sig, screen_hash)
        self.count = self.count + 1 if sig == self.last else 1
        self.last = sig
        return self.count >= self.n


def _sig(name, args):
    return name + json.dumps(args or {}, sort_keys=True, default=str)


class Driver:
    name = "driver"

    def run_row(self, card, toolbox, system_prompt, budget, desktop=None, monitor=None):  # pragma: no cover - interface
        raise NotImplementedError


class HaikuDriver(Driver):
    """The API loop. `client` is an anthropic.Anthropic() (or a fake with .messages.create). `monitor()` is called every few steps by the runner and returns (kind, note): kind is a failure
    kind to stop on (a crash window), '' to go on; note is text for the model (for example 'a dialog was moved onto the screen')."""

    def __init__(self, client=None, model=DEFAULT_MODEL, effort="medium", max_tokens=4096, clock=time.monotonic, monitor_every=4):
        self.client, self.model, self.effort, self.max_tokens, self.clock, self.monitor_every = client, model, effort, max_tokens, clock, monitor_every
        self.name = f"haiku:{model}"

    def _client(self):
        if self.client is None:
            import anthropic
            self.client = anthropic.Anthropic(max_retries=2)           # the SDK already retries 429/5xx twice; the runner's policy handles what is left
        return self.client

    def run_row(self, card, toolbox, system_prompt, budget, desktop=None, monitor=None):
        from .agent_tools import tool_specs
        desktop = desktop or Desktop()
        res = DriverResult()
        tools = [{"type": "computer_toolset_20260801"}, *tool_specs()]
        messages = [{"role": "user", "content": f"Test row {card['id']} now. First call read_card, then do the steps on the screen, then call record_result exactly once."}]
        end = self.clock() + budget.max_seconds
        stuck = StuckDetector(budget.stuck_after)
        screen_hash = ""
        for step in range(1, budget.max_steps + 1):
            if self.clock() > end:
                res.kind, res.detail = failures.TIMEOUT, f"over {int(budget.max_seconds)} s"
                return res
            try:
                resp = self._client().messages.create(model=self.model, max_tokens=self.max_tokens, system=system_prompt, tools=tools, messages=messages,
                                                      output_config={"effort": self.effort}, cache_control={"type": "ephemeral"})
            except Exception as e:                                       # classified, never swallowed: the runner decides
                res.kind, res.detail = classify_exception(e)
                res.steps = step - 1
                return res
            res.steps = step
            usage = getattr(resp, "usage", None)
            if usage is not None:
                res.usage["input"] += getattr(usage, "input_tokens", 0) or 0
                res.usage["output"] += getattr(usage, "output_tokens", 0) or 0
            if resp.stop_reason == "refusal":
                res.kind, res.detail = failures.REFUSAL, "the model refused: " + str(getattr(resp, "stop_details", ""))[:200]
                return res
            if resp.stop_reason == "max_tokens":
                messages.append({"role": "assistant", "content": resp.content})
                messages.append({"role": "user", "content": "Your reply was cut off. Continue with one tool call."})
                continue
            calls = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
            messages.append({"role": "assistant", "content": resp.content})        # unchanged, thinking blocks included (editing history can invalidate them)
            if not calls:
                if toolbox.recorded:
                    return res
                res.kind, res.detail = failures.NO_RESULT, "the model stopped without calling record_result: " + _text_of(resp)[:200]
                return res
            results, failed = [], False
            for call in calls:
                name, args = call.name, dict(call.input or {})
                is_computer = getattr(call, "toolset_name", None) == "computer" or name in COMPUTER_MEMBERS
                if failed:
                    results.append(_result(call, "Not executed: an earlier computer action in this turn failed.", True, is_computer))
                    continue
                if is_computer:
                    try:
                        kind, payload = desktop.execute(name, args)
                    except (DesktopError, OSError, KeyError, TypeError, ValueError) as e:
                        failed = True
                        results.append(_result(call, f"Error: {e}", True, True))
                        res.transcript.append(f"{step} {name} ERROR {e}")
                        continue
                    if kind == "image":
                        screen_hash = hashlib.sha1(payload).hexdigest()[:12]  # noqa: S324 - a cheap fingerprint, not security
                        results.append(_result(call, [png_block(payload)], False, True))
                    else:
                        results.append(_result(call, payload, False, True))
                    if stuck.push(_sig(name, args), screen_hash):
                        res.kind, res.detail = failures.AGENT_STUCK, f"{name} repeated {budget.stuck_after} times on the same screen"
                    res.transcript.append(f"{step} {name} {_short(args)}")
                else:
                    text, err = toolbox.call(name, args)
                    results.append(_result(call, text, err, False))
                    res.transcript.append(f"{step} {name} {'ERROR ' if err else ''}{_short(args)} -> {text[:120]}")
            if res.kind:
                return res
            if toolbox.recorded:
                return res                                              # the row has its result; the runner waits for the evidence
            note = ""
            if monitor and step % self.monitor_every == 0:
                kind, note = monitor()
                if kind:
                    res.kind, res.detail = kind, note
                    return res
            if note:
                results.append({"type": "text", "text": f"[harness] {note}"})
            messages.append({"role": "user", "content": results})
        res.kind, res.detail = failures.AGENT_STUCK, f"step budget of {budget.max_steps} spent without a result"
        return res


def _result(call, content, is_error, computer):
    block = {"type": "tool_result", "tool_use_id": call.id, "content": content if isinstance(content, list) else [{"type": "text", "text": str(content)}]}
    if computer:
        block["toolset_name"] = "computer"
    if is_error:
        block["is_error"] = True
    return block


def _text_of(resp):
    return " ".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")


def _short(args):
    return json.dumps({k: (v if len(str(v)) < 60 else str(v)[:57] + "...") for k, v in (args or {}).items()}, ensure_ascii=False, default=str)


def classify_exception(e):
    """(kind, detail) for an exception raised by the Anthropic SDK (or anything else). Uses the status code and the message, never the class name alone. Pure."""
    status = getattr(e, "status_code", None)
    text = str(getattr(e, "message", "") or e)
    name = type(e).__name__
    if status is None and name in ("APIConnectionError", "APITimeoutError", "ConnectError", "ReadTimeout"):
        return failures.OUTAGE, f"{name}: {text[:200]}"
    headers = getattr(getattr(e, "response", None), "headers", None)
    retry_after = ""
    try:
        retry_after = (headers or {}).get("retry-after", "") if headers is not None else ""
    except AttributeError:
        retry_after = ""
    kind = failures.classify(text, http_status=status)
    return kind, f"HTTP {status} {text[:200]}" + (f" retry-after: {retry_after}" if retry_after else "")


class CliDriver(Driver):
    """Codex CLI or Gemini CLI as the tester. The prompt tells it to run the harness tools through `tools/run_autopilot.py tool`; the row is done when record_result ran (ToolBox.recorded is
    re-read from the result file after the process ends). Output is kept (tail) and classified for usage limits, which is how the 2026-12-15 Codex run ended."""

    TEMPLATES: ClassVar[dict] = {
        # {prompt} is passed as ONE argument. Flags are the documented ones (Codex: learn.chatgpt.com/docs/non-interactive-mode; Gemini CLI: --prompt, --yolo); `run_autopilot.py selftest` checks them against --help.
        "codex": ["codex", "exec", "--sandbox", "danger-full-access", "--skip-git-repo-check", "-C", "{package}", "{prompt}"],
        "gemini": ["gemini", "--yolo", "--prompt", "{prompt}"],
    }

    def __init__(self, which="codex", template=None, run=subprocess.run, env_extra=None):
        self.which, self.template, self.run, self.env_extra = which, template or self.TEMPLATES[which], run, env_extra or {}
        self.name = f"cli:{which}"

    def argv(self, prompt, package):
        return [p.format(prompt=prompt, package=package) if "{" in p else p for p in self.template]

    def run_row(self, card, toolbox, system_prompt, budget, desktop=None, monitor=None):
        res = DriverResult()
        prompt = system_prompt + f"\n\nYour row is {card['id']}. Start with: {cli_tool_hint(toolbox.package, 'read_card')}"
        env = dict(os.environ, AUTOPILOT_PACKAGE=toolbox.package, AUTOPILOT_ROW=card["id"], **self.env_extra)
        try:
            p = self.run(self.argv(prompt, toolbox.package), capture_output=True, text=True, timeout=budget.max_seconds, env=env, check=False, cwd=toolbox.package)
        except subprocess.TimeoutExpired as e:
            res.kind, res.detail = failures.TIMEOUT, f"{self.which} ran over {int(budget.max_seconds)} s: {str(e.stdout or '')[-200:]}"
            return res
        except FileNotFoundError:
            res.kind, res.detail = failures.AUTH, f"{self.which} is not installed or not on PATH"
            return res
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        res.transcript.append(out[-4000:])
        if _recorded_on_disk(toolbox):
            toolbox.recorded = toolbox.recorded or "recorded"
            return res
        res.kind = failures.classify(out) if p.returncode else failures.NO_RESULT
        if res.kind == failures.UNKNOWN and p.returncode == 0:
            res.kind = failures.NO_RESULT
        res.detail = f"exit {p.returncode}: " + out.strip()[-300:]
        return res


def cli_tool_hint(package, tool):
    return f"{shlex.quote(sys.executable)} {shlex.quote(os.path.join(package, 'tools', 'run_autopilot.py'))} tool {tool}"


def _recorded_on_disk(toolbox):
    from smoke_cards import load_results
    line = load_results(toolbox.results).get(toolbox.row_id)
    return bool(line) and float(line.get("started") or 0) >= toolbox.started - 1


class ScriptedDriver(Driver):
    """For tests: `script(card, toolbox, desktop)` returns a DriverResult (and may call toolbox.call)."""

    def __init__(self, script, name="scripted"):
        self.script, self.name = script, name

    def run_row(self, card, toolbox, system_prompt, budget, desktop=None, monitor=None):
        return self.script(card, toolbox, desktop) or DriverResult()
