"""Autopilot for the live hand test (computer-use smoke package). Commands:

  grant     the ONE thing the owner does: authorise the agent for this package folder and the installed QGIS (writes results/AUTOPILOT_CONSENT.json)
  selftest  checks everything a real run needs and says exactly what is missing (Python, QGIS, the grant, the Codex / Gemini CLI and its flags)
  run       runs every row with no person involved; resumes where it stopped; exit 0 ok, 1 untrusted rows, 3 needs the owner, 75 parked for a quota
  tool      (used by the Codex / Gemini CLI as the tester) run one harness tool for the current row: tool record_result --json '{...}'
  status    one-screen summary of results/autopilot/state.json
  playbook  regenerate docs/AUTOPILOT_PLAYBOOK.md from docs/autopilot_playbook.json

Design and honest status: docs/plans/PLAN-085-autopilot-live-hand-test.md. Testers: the Codex CLI and the Gemini CLI only (no Anthropic API, no API key, nothing to pip install: the standard library is enough). Run from the package folder (the one holding cards.json)."""
import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from autopilot import consent, drivers, prompt, qgis_ctl, runner  # noqa: E402
from autopilot.agent_tools import ToolBox  # noqa: E402


def default_package():
    here = HERE.parent
    return str(here if (here / "cards.json").is_file() else Path.cwd())


def cmd_grant(a):
    qdir = a.qgis or qgis_ctl.find_qgis()
    if not a.yes:
        print(f"This authorises the autopilot (the Codex / Gemini CLI) to use the screen, mouse and keyboard, read and write files in\n  {a.package}\nand start and stop QGIS ({qdir or 'not found'}) for {a.hours} hours. It may not read keys, touch other folders or install anything.\nRe-run with --yes to grant.")
        return 2
    grant = consent.make_grant(a.package, qdir, os.path.dirname(qgis_ctl.profile_ini()) if qgis_ctl.profile_ini() else "", ttl_s=a.hours * 3600)
    print("grant written:", consent.write_grant(grant))
    return 0


def _check(ok, label, fix=""):
    print(("  ok      " if ok else "  MISSING ") + label + ("" if ok else f"  -> {fix}"))
    return ok


def cmd_selftest(a):
    print(f"autopilot selftest for {a.package}")
    hard = []
    hard.append(_check(sys.version_info >= (3, 10), "python 3.10+", "install Python 3.10 or newer"))
    hard.append(_check(os.path.isfile(os.path.join(a.package, "cards.json")), "cards.json in the package folder", "run from the unzipped computer-use package, or pass --package"))
    qdir = a.qgis or qgis_ctl.find_qgis()
    hard.append(_check(bool(qdir), f"installed QGIS ({qdir or 'none found'})", "install QGIS 4.2.x or set CARTOGEN_QGIS_DIR"))
    try:
        consent.load_grant(a.package)
        _check(True, "grant for this folder")
    except consent.ConsentError as e:
        hard.append(_check(False, "grant for this folder", str(e)))
    ready = []
    for n in ("codex", "gemini"):
        path, version, others = drivers.find_cli(n, getattr(a, f"{n}_path", ""))
        shown = f"{path} {'.'.join(map(str, version)) if version else '(version unknown)'}" if path else "not found"
        if not _check(bool(path), f"{n} CLI on PATH ({shown})", f"install the {n} CLI and sign in once with its own login (no API key is read or needed by the harness), or pass --{n}-path"):
            continue
        for other, other_version in others:
            print(f"          also on PATH, not used: {other} {'.'.join(map(str, other_version)) if other_version else '(version unknown)'}")
        try:
            help_text = subprocess.run([path, *drivers.CliDriver.HELP_ARGS[n]], capture_output=True, text=True, timeout=60, check=False).stdout  # noqa: S603
        except (OSError, subprocess.SubprocessError) as e:
            _check(False, f"{n} {' '.join(drivers.CliDriver.HELP_ARGS[n])} runs", str(e))
            continue
        missing = [f for f in drivers.CliDriver.HELP_FLAGS[n] if f not in help_text]
        if _check(not missing, f"{n} CLI has the flags the harness uses ({', '.join(drivers.CliDriver.HELP_FLAGS[n])})", f"this {n} version lacks {', '.join(missing)}: update it, or pass the new flags with --{n}-args"):
            ready.append(n)
    print()
    hard.append(_check(bool(ready), "at least one tester CLI ready (codex or gemini)", "fix the lines above once"))
    print("ready testers, in failover order:", ", ".join(ready) or "none")
    return 0 if all(hard) else 1


def build_providers(a):
    chain = []
    for raw in a.providers.split(","):
        name = raw.strip()
        if name in ("codex", "gemini"):
            path, _version, _others = drivers.find_cli(name, getattr(a, f"{name}_path", ""))
            if path:
                chain.append(drivers.CliDriver(name, extra_args=shlex.split(getattr(a, f"{name}_args", "") or ""), path=path))
            else:
                print(f"{name} CLI not found; left out of the chain")
        elif name:
            print(f"unknown provider {name!r}; use codex, gemini")
    return chain


def cmd_run(a):
    qdir = a.qgis or qgis_ctl.find_qgis()
    cfg = runner.Config(a.package, qgis_dir=qdir, max_wait_s=a.max_wait * 60, hung_limit_s=a.hung_limit, only_rows=tuple(x for x in a.only.split(",") if x), manage_qgis=not a.no_qgis, verdict_mode=not a.tool_prompt, harness_steps=not a.no_harness_steps,
                        row_budget=drivers.Budget(max_seconds=a.row_minutes * 60, idle_seconds=a.idle_minutes * 60))
    ctl = qgis_ctl.QgisController(a.package, qdir)
    r = runner.Runner(cfg, build_providers(a), ctl)
    return r.run()


def tool_arguments(json_text="{}", pairs=(), json_file="", stdin=None):
    """The arguments of one harness tool call, from `--set key=value` (repeat it; no JSON, no quoting trouble), `--json-file PATH`, `--json -` (read stdin) or `--json '{...}'`. Pure apart from reading the file / stdin.

    PC run 2026-12-17: Windows PowerShell 5.1 drops the inner double quotes of a native command's argument, so `--json '{"status":"PASS"}'` arrived as `{status:PASS}` and every row's record_result failed. `--set` needs no inner quotes."""
    args = {}
    if json_file:
        args.update(_load_json_object(Path(json_file).read_text(encoding="utf-8-sig")))
    if json_text == "-":
        args.update(_load_json_object((stdin or sys.stdin).read()))
    elif json_text and json_text != "{}":
        args.update(_load_json_object(json_text))
    for pair in pairs or ():
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"--set wants key=value, got {pair!r}")
        low = value.strip().lower()
        args[key.strip()] = (low == "true") if low in ("true", "false") else value
    return args


def _load_json_object(text):
    try:
        value = json.loads(text)
    except ValueError as e:
        raise ValueError("the --json text is not valid JSON (Windows PowerShell 5.1 removes the inner double quotes; use --set key=value for each field, or --json-file PATH): " + str(e)) from e
    if not isinstance(value, dict):
        raise ValueError("the --json text must be a JSON object")
    return value


def cmd_tool(a):
    cur = json.loads((Path(a.package) / "results" / "autopilot" / "current_row.json").read_text(encoding="utf-8"))
    cards = json.loads((Path(a.package) / "cards.json").read_text(encoding="utf-8"))
    card = next(c for c in cards if c["id"] == os.environ.get("AUTOPILOT_ROW", cur["row"]))
    guard = consent.PathGuard(consent.load_grant(a.package))
    box = ToolBox(a.package, card, guard, qgis=qgis_ctl.QgisController(a.package, qgis_ctl.find_qgis()))
    box.started = cur["started"]
    try:
        args = tool_arguments(a.json, a.set, a.json_file)
    except ValueError as e:
        print(f"error: {e}")
        return 1
    text, err = box.call(a.name, args)
    print(text)
    return 1 if err else 0


def cmd_status(a):
    p = Path(a.package) / "results" / "autopilot" / "state.json"
    if not p.is_file():
        print("no run yet")
        return 0
    d = json.loads(p.read_text(encoding="utf-8"))
    for row, r in d["rows"].items():
        print(f"{row:34} {r['status']:8} attempts {r['attempts']}  " + ",".join(str(h.get("kind") or h.get("outcome")) for h in r["history"]))
    for n, pr in d["providers"].items():
        print(f"provider {n}: failures {pr['failures']} {pr['reason']}")
    for e in d["events"][-10:]:
        print(" -", e["text"])
    return 0


def cmd_playbook(_a):
    out = HERE.parent / "docs" / "AUTOPILOT_PLAYBOOK.md"
    out.write_text(prompt.render_playbook_md(prompt.load_playbook()) + "\n", encoding="utf-8")
    print("wrote", out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package", default=default_package())
    ap.add_argument("--qgis", default="")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grant")
    g.add_argument("--yes", action="store_true")
    g.add_argument("--hours", type=int, default=48)
    st = sub.add_parser("selftest")
    st.add_argument("--codex-path", default="")
    st.add_argument("--gemini-path", default="")
    r = sub.add_parser("run")
    r.add_argument("--providers", default="codex,gemini", help="failover order (the CLIs only)")
    r.add_argument("--codex-args", default="", help='extra flags for every codex call, e.g. "-m gpt-5.5 -c model_reasoning_effort=low" (put the cheapest model that can drive a screen)')
    r.add_argument("--gemini-args", default="", help='extra flags for every gemini call, e.g. "-m gemini-3-flash"')
    r.add_argument("--codex-path", default="", help="the codex program to use (default: the newest version found on PATH; or set AUTOPILOT_CODEX)")
    r.add_argument("--gemini-path", default="", help="the gemini program to use (default: the newest version found on PATH; or set AUTOPILOT_GEMINI)")
    r.add_argument("--only", default="", help="comma list of row ids (try the autopilot on two rows first)")
    r.add_argument("--max-wait", type=float, default=120, help="minutes to wait in-process for a quota reset before parking")
    r.add_argument("--hung-limit", type=float, default=480, help="seconds of Not Responding before QGIS is restarted")
    r.add_argument("--row-minutes", type=float, default=25, help="wall-clock limit per attempt (slow rows get 3x)")
    r.add_argument("--idle-minutes", type=float, default=15, help="no output from the CLI for this long = stuck")
    r.add_argument("--tool-prompt", action="store_true", help="old mode: the agent calls the harness tools itself (each call opens a console window on Windows; PC trial 3 failed that way)")
    r.add_argument("--no-harness-steps", action="store_true", help="do not let the harness run script rows itself (tools/autopilot/steps.py)")
    r.add_argument("--no-qgis", action="store_true", help="do not start/stop QGIS (it is managed elsewhere)")
    t = sub.add_parser("tool")
    t.add_argument("name")
    t.add_argument("--json", default="{}", help="a JSON object, or - to read it from stdin")
    t.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="one argument of the tool; repeat it (needs no JSON quoting, so it survives Windows PowerShell 5.1)")
    t.add_argument("--json-file", default="", help="a file inside the package folder holding the JSON object")
    sub.add_parser("status")
    sub.add_parser("playbook")
    a = ap.parse_args(argv)
    a.package = os.path.abspath(a.package)
    return {"grant": cmd_grant, "selftest": cmd_selftest, "run": cmd_run, "tool": cmd_tool, "status": cmd_status, "playbook": cmd_playbook}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
