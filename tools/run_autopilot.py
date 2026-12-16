"""Autopilot for the live hand test (computer-use smoke package). Commands:

  grant     the ONE thing the owner does: authorise the agent for this package folder and the installed QGIS (writes results/AUTOPILOT_CONSENT.json)
  selftest  checks everything a real run needs and says exactly what is missing (key, packages, QGIS, CLIs)
  run       runs every row with no person involved; resumes where it stopped; exit 0 ok, 1 untrusted rows, 3 needs the owner, 75 parked for a quota
  tool      (used by the Codex / Gemini CLI as the tester) run one harness tool for the current row: tool record_result --json '{...}'
  status    one-screen summary of results/autopilot/state.json
  playbook  regenerate docs/AUTOPILOT_PLAYBOOK.md from docs/autopilot_playbook.json

Design and honest status: docs/plans/PLAN-085-autopilot-live-hand-test.md. Run from the package folder (the one holding cards.json) with the python that has `anthropic pyautogui pillow` installed."""
import argparse
import json
import os
import shutil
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
        print(f"This authorises the autopilot (a Claude Haiku agent, or the Codex / Gemini CLI) to use the screen, mouse and keyboard, read and write files in\n  {a.package}\nand start and stop QGIS ({qdir or 'not found'}) for {a.hours} hours. It may not read keys, touch other folders or install anything.\nRe-run with --yes to grant.")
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
    haiku = True
    for mod, pipname in (("anthropic", "anthropic"), ("pyautogui", "pyautogui"), ("PIL", "pillow")):
        try:
            __import__(mod)
            _check(True, f"python package {pipname}")
        except ImportError:
            haiku = False
            _check(False, f"python package {pipname}", f"pip install {pipname}")
    haiku = _check(bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")), "ANTHROPIC_API_KEY set (value not shown)", "set it in your own shell: setx ANTHROPIC_API_KEY ...; or sign in with `ant auth login`") and haiku
    clis = {n: shutil.which(n) for n in ("codex", "gemini")}
    for n, path in clis.items():
        _check(bool(path), f"{n} CLI on PATH (optional fallback tester)", f"install the {n} CLI and sign in")
    print()
    print("Haiku driver ready" if haiku else "Haiku driver NOT ready (see MISSING above)")
    usable = haiku or any(clis.values())
    hard.append(_check(usable, "at least one tester (Haiku, codex or gemini)", "fix the lines above once"))
    if a.ping and haiku:
        try:
            r = drivers.HaikuDriver()._client().messages.create(model=drivers.DEFAULT_MODEL, max_tokens=16, messages=[{"role": "user", "content": "ping"}])
            _check(True, f"API answers for {drivers.DEFAULT_MODEL} (stop_reason {r.stop_reason})")
        except Exception as e:
            kind, detail = drivers.classify_exception(e)
            hard.append(_check(False, f"API answers for {drivers.DEFAULT_MODEL}", f"{kind}: {detail}"))
    return 0 if all(hard) else 1


def build_providers(a):
    chain = []
    for raw in a.providers.split(","):
        name = raw.strip()
        if name == "haiku":
            chain.append(drivers.HaikuDriver(model=a.model))
        elif name in ("codex", "gemini"):
            if shutil.which(name):
                chain.append(drivers.CliDriver(name))
            else:
                print(f"{name} CLI not found; left out of the chain")
        elif name:
            print(f"unknown provider {name!r}; use haiku, codex, gemini")
    return chain


def cmd_run(a):
    qdir = a.qgis or qgis_ctl.find_qgis()
    cfg = runner.Config(a.package, qgis_dir=qdir, max_wait_s=a.max_wait * 60, hung_limit_s=a.hung_limit, only_rows=tuple(x for x in a.only.split(",") if x), manage_qgis=not a.no_qgis,
                        row_budget=drivers.Budget(a.max_steps, a.row_minutes * 60))
    ctl = qgis_ctl.QgisController(a.package, qdir)
    from autopilot.desktop import Desktop
    r = runner.Runner(cfg, build_providers(a), ctl, desktop=Desktop())
    return r.run()


def cmd_tool(a):
    cur = json.loads((Path(a.package) / "results" / "autopilot" / "current_row.json").read_text(encoding="utf-8"))
    cards = json.loads((Path(a.package) / "cards.json").read_text(encoding="utf-8"))
    card = next(c for c in cards if c["id"] == os.environ.get("AUTOPILOT_ROW", cur["row"]))
    guard = consent.PathGuard(consent.load_grant(a.package))
    box = ToolBox(a.package, card, guard, qgis=qgis_ctl.QgisController(a.package, qgis_ctl.find_qgis()))
    box.started = cur["started"]
    text, err = box.call(a.name, json.loads(a.json or "{}"))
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
    st.add_argument("--ping", action="store_true", help="make one tiny API call to prove the key and model work")
    r = sub.add_parser("run")
    r.add_argument("--providers", default="haiku,codex,gemini", help="failover order")
    r.add_argument("--model", default=drivers.DEFAULT_MODEL)
    r.add_argument("--only", default="", help="comma list of row ids (try the autopilot on two rows first)")
    r.add_argument("--max-wait", type=float, default=120, help="minutes to wait in-process for a quota reset before parking")
    r.add_argument("--hung-limit", type=float, default=480, help="seconds of Not Responding before QGIS is restarted")
    r.add_argument("--max-steps", type=int, default=120)
    r.add_argument("--row-minutes", type=float, default=25)
    r.add_argument("--no-qgis", action="store_true", help="do not start/stop QGIS (it is managed elsewhere)")
    t = sub.add_parser("tool")
    t.add_argument("name")
    t.add_argument("--json", default="{}")
    sub.add_parser("status")
    sub.add_parser("playbook")
    a = ap.parse_args(argv)
    a.package = os.path.abspath(a.package)
    return {"grant": cmd_grant, "selftest": cmd_selftest, "run": cmd_run, "tool": cmd_tool, "status": cmd_status, "playbook": cmd_playbook}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
