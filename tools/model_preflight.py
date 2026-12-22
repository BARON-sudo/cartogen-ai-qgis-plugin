"""Checks, before the first row of a computer-use run, that the model connection the plugin will use can answer (PLAN-108). Run by tools/supervisor.ps1 with QGIS's own Python:

    python-qgis.bat tools\\model_preflight.py PACKAGE [--ini PATH_TO_QGIS4.ini] [--timeout 120]

Why (Haiku rc22 re-check run, 2026-12-20): the Codex CLI hit its usage limit in the middle of row E3 and the Antigravity CLI had no quota left either, so eight rows were written SKIP
for a reason that had nothing to do with the plugin. One tiny question before row 1 would have shown that before any row started.

What it does: reads which connection is in use from the QGIS profile's settings file (the same QGIS4.ini the plugin reads; never a key or password) and, for the three CLI connections
(Claude Code, Codex, Antigravity), asks one tiny question through the plugin's own check, cli_bridge_status.check_connection: the same check as Check connection in Settings >
Connections. It spends a few tokens of the owner's plan. Connections that need an API key (OpenRouter, Gemini) are NOT checked here, because that would mean reading the key out of
QGIS's credential store: the line then says so and the run goes on (the README's step 2 is the Test button for those).

Writes results\\MODEL_CHECK.txt. Exit code 0: the connection answered, or it cannot be checked here. Exit code 3: it did not answer; the reason is also put on top of the short
CARD.md, where the tester looks first. Status: UNVERIFIED on Windows. The decision is unit-tested (tests/test_model_preflight.py) with a fake check; reading QGIS4.ini through
QSettings and the real CLI call have not been run from this script (no Windows or CLI in the cloud session that wrote it)."""
import argparse
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CLI = ("claude_cli", "codex_cli", "agy_cli")
NAMES = {"claude_cli": "Claude Code CLI", "codex_cli": "Codex CLI", "agy_cli": "Antigravity CLI", "router_cli": "CLI router", "openrouter": "OpenRouter", "gemini": "Google Gemini",
         "ollama": "Ollama", "cartogen": "Cartogen API"}
REPORT = "MODEL_CHECK.txt"
_LIMIT = re.compile(r"usage limit|quota|rate.?limit|resource_exhausted|too many requests|\b429\b|credits?", re.I)


def read_settings(ini):
    """The few settings the check needs, as plain strings, from the profile's QGIS4.ini. QSettings reads Qt's INI format exactly; the plain reader below is only for tests and for a
    Python without Qt (it understands the [section] key=value lines and the quoting QSettings writes for simple strings). Never reads a key or a password."""
    wanted = ["provider", "experimental_cli_providers"] + [f"{p}_path" for p in CLI] + [f"{p}_model" for p in CLI]
    try:
        from qgis.PyQt.QtCore import QSettings
        qs = QSettings(ini, QSettings.Format.IniFormat)
        return {k: str(qs.value(f"cartogen_ai/{k}", "") or "") for k in wanted}
    except ImportError:
        pass
    out, section = {}, ""
    try:
        with open(ini, encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                    continue
                key, sep, value = line.partition("=")
                if not sep:
                    continue
                full = f"{section}/{key.strip()}" if section and section != "General" else key.strip()
                if full.startswith("cartogen_ai/") and full[len("cartogen_ai/"):] in wanted:
                    value = value.strip()
                    if len(value) >= 2 and value[0] == value[-1] == '"':
                        value = value[1:-1]
                    out[full[len("cartogen_ai/"):]] = value.replace("\\\\", "\\")
    except OSError:
        pass
    return {k: out.get(k, "") for k in wanted}


def profile_ini(environ=None, platform=sys.platform):
    """The default QGIS 4 profile's settings file, where the plugin keeps which connection is in use ('' when unknown). Same rule as tools/autopilot/qgis_ctl.py (not shipped in the
    L1-L6 package, so not imported). Pure."""
    env = os.environ if environ is None else environ
    if platform.startswith("win"):
        base = env.get("APPDATA", "")
        return os.path.join(base, "QGIS", "QGIS4", "profiles", "default", "QGIS", "QGIS4.ini") if base else ""
    home = env.get("HOME", "")
    return os.path.join(home, ".local", "share", "QGIS", "QGIS4", "profiles", "default", "QGIS", "QGIS4.ini") if home else ""


def decide(settings, check, retries=1, sleep=time.sleep):
    """{'state': 'ready' | 'not_checked' | 'failed', 'provider', 'message', 'limit'}. `check(provider, path, model)` is the plugin's check_connection. Pure given `check`."""
    provider = (settings.get("provider") or "").strip()
    name = NAMES.get(provider, provider or "no connection")
    if not provider:
        return {"state": "not_checked", "provider": "", "limit": False,
                "message": "No connection is saved in this QGIS profile yet (the plugin would use its default). Set one up in Settings > Connections and press Test before the run."}
    if (provider in CLI or provider == "router_cli") and str(settings.get("experimental_cli_providers", "")).strip().lower() not in ("true", "1", "yes"):
        return {"state": "failed", "provider": provider, "limit": False,
                "message": f"The connection in use is {name}, but 'Allow CLI logins (experimental)' is switched off in Settings > Connections, so the plugin would not use it. Tick it, press Check connection, then start the run again."}
    if provider not in CLI:
        return {"state": "not_checked", "provider": provider, "limit": False,
                "message": f"The connection in use is {name}. It is not checked automatically (that would need its key, or it routes to several programs): press Test or Check connection in Settings > Connections yourself before the run."}
    model = (settings.get(f"{provider}_model") or "").strip()
    for attempt in range(retries + 1):
        try:
            got = check(provider, settings.get(f"{provider}_path") or "", None if model in ("", "auto") else model)
        except Exception as e:                   # a check that crashes must say so, not stop the supervisor with a traceback
            got = {"ok": False, "stage": "other", "message": f"the check itself failed: {type(e).__name__}: {e}"}
        if got.get("ok") or got.get("stage") == "install" or _LIMIT.search(str(got.get("message", ""))):
            break                                # PLAN-109 F5: only a slow or odd answer is worth a second try; a missing program or a usage limit will not change in seconds
        if attempt < retries:
            sleep(10)
    text = " ".join(str(got.get("message", "")).split())[:400].rstrip(".")
    if got.get("ok"):
        return {"state": "ready", "provider": provider, "limit": False, "message": f"{name} answered: {text}"}
    limit = bool(_LIMIT.search(text))
    hint = (" Its usage limit or quota is used up: wait until it resets, or pick another connection that works in Settings > Connections, then start the run again." if limit else
            " Open Settings > Connections, press Check connection on it and fix what it says, then start the run again.")
    return {"state": "failed", "provider": provider, "limit": limit, "message": f"{name} did not answer: {text}.{hint}"}


def _plugin_check(package):
    sys.path.insert(0, os.path.join(package, "plugin"))
    from cartogen_ai.infrastructure.providers.cli_bridge_status import check_connection
    return check_connection


def write_outcome(package, outcome, now=None):
    """MODEL_CHECK.txt in results, and for a failure the same words on top of the short CARD.md (the file the tester reads first). Returns the line written."""
    import row_setup
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now if now is not None else time.time()))
    word = {"ready": "OK", "not_checked": "NOT CHECKED", "failed": "FAILED"}[outcome["state"]]
    line = f"MODEL CHECK {word} ({stamp}): {outcome['message']}"
    results = os.path.join(package, "results")
    os.makedirs(results, exist_ok=True)
    with open(os.path.join(results, REPORT), "w", encoding="utf-8") as fh:
        fh.write(line + "\n")
    if outcome["state"] == "failed":
        card = os.path.join(row_setup.short_root(package), row_setup.SHORT_CARD)
        os.makedirs(os.path.dirname(card), exist_ok=True)
        with open(card, "w", encoding="utf-8") as fh:
            fh.write(f"{line}\n\nThe run has NOT started and NO row was skipped. Tell the owner these words and stop. Do not write anything into RESULT.txt. "
                     "Once the owner says the model works again, double-click RUN_EVERYTHING.bat again: it checks the model once more and then starts at the first row with no result.\n")
    return line


def main(argv=None, check=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("package")
    ap.add_argument("--ini", default="")
    ap.add_argument("--timeout", type=int, default=240, help="seconds for one answer (PLAN-109 F5: a slow first answer of a CLI is not a failure)")
    a = ap.parse_args(argv)
    ini = a.ini
    if not ini:
        ini = profile_ini()
    settings = read_settings(ini) if ini and os.path.isfile(ini) else {}
    if check is None:
        try:
            plugin_check = _plugin_check(a.package)

            def check(provider, path, model):
                return plugin_check(provider, path, model=model, timeout=a.timeout)
        except Exception as e:                   # an import that fails is a NOT CHECKED, never a reason to stop the run
            outcome = {"state": "not_checked", "provider": settings.get("provider", ""), "limit": False,
                       "message": f"the plugin's connection check could not be loaded ({type(e).__name__}: {e}); press Check connection in Settings > Connections yourself."}
            print(write_outcome(a.package, outcome))
            return 0
    outcome = decide(settings, check)
    print(write_outcome(a.package, outcome))
    return 3 if outcome["state"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
