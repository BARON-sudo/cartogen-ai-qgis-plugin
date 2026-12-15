"""Agent-run smoke runner: runs the rows of docs/AGENT_RUN_ROWS.json against the real plugin tools in a real (headless) QGIS and writes every
evidence file itself. No model, no network, no clicking, no clipboard. Run it with QGIS's own Python (Windows: the python-qgis.bat of the QGIS install):

    python-qgis.bat run_smoke_headless.py --out C:\\Cartogen-AI-Smoke\\run1 [--rows H1-rates-crude,H2-moran-checkerboard] [--plugin-src <folder that holds cartogen_ai>]

Writes OUT\\inputs\\ (the shipped fixtures), OUT\\evidence\\<row>\\ (row.json: every step's arguments, result and timing, the layer table and sha256 of any file a tool wrote;
checks.txt; verdict.json), OUT\\RESULTS.csv and OUT\\SUMMARY.md. Exit code 0 only if every selected row is PASS and the evidence is complete (tools/smoke_core.verify_evidence).

Status: tools/smoke_core.py is covered offline by tests/test_smoke_core.py; this QGIS half is exercised by tests/test_run_smoke_headless_live.py in the QGIS CI job. NOT yet run on a
real Windows QGIS by hand: the first such run is the dry run in the package README."""
import argparse
import contextlib
import json
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import smoke_core as core  # noqa: E402

ROWS_FILE = HERE.parent / "docs" / "AGENT_RUN_ROWS.json"


def find_plugin_src(hint):
    """The folder that contains the cartogen_ai package, from --plugin-src, the repo's src/, or next to this script. Pure apart from reads."""
    for base in [Path(hint)] if hint else [HERE.parent / "src", HERE.parent, HERE]:
        for cand in (base, *sorted(p for p in base.glob("*") if p.is_dir())) if base.is_dir() else ():
            if (cand / "cartogen_ai" / "core").is_dir():
                return cand
    return None


def boot_qgis():
    from qgis.core import QgsApplication
    app = QgsApplication([b"smoke-runner"], False)
    QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", "/usr"), True)
    app.initQgis()
    plugins = os.path.join(QgsApplication.pkgDataPath(), "python", "plugins")
    if os.path.isdir(plugins) and plugins not in sys.path:
        sys.path.insert(0, plugins)
    init_processing()
    return app


def init_processing():
    """Registers QGIS's built-in algorithms. Without it every algorithm id is "not found": the owner's Windows run (QGIS 4.2.3, 2026-11-26) failed rows H17-batch-twice and
    H18-points-to-path with "Algorithm native:buffer not found" and "native:pointstopath not found" because boot_qgis only started QgsApplication, and a bare
    QgsApplication has no processing providers (the plugin's own Processing provider is added by the plugin, the native one is not). The CI live test booted through
    tests/test_chat_widget_live.py, which does call Processing.initialize(), so CI could not see this. Returns True when the native provider is present afterwards."""
    from qgis.core import QgsApplication
    with contextlib.suppress(Exception):
        from processing.core.Processing import Processing
        Processing.initialize()
    return QgsApplication.processingRegistry().algorithmById("native:buffer") is not None


def layer_table():
    from qgis.core import QgsProject
    return [{"name": layer.name(), "type": str(layer.type()), "provider": layer.providerType() if hasattr(layer, "providerType") else "",
             "crs": layer.crs().authid(), "features": layer.featureCount() if hasattr(layer, "featureCount") else None,
             "fields": [f.name() for f in layer.fields()] if hasattr(layer, "fields") else []}
            for layer in QgsProject.instance().mapLayers().values()]


def layer_values(name, field):
    from qgis.core import QgsProject
    layers = QgsProject.instance().mapLayersByName(name)
    if not layers or layers[0].fields().indexFromName(field) < 0:
        return None
    return [f[field] for f in layers[0].getFeatures()]


def validate_workflow_file(path):
    """What the plugin's import dialog would say about one workflow file, from its own validator and without opening a dialog (row W10 moved here by LR-15,
    because a click-only agent cannot type the terminal command the hand row needed). Needs the plugin on sys.path, not a QGIS project."""
    import cartogen_ai.core.agent.agent_orchestrator  # noqa: F401  (registers every tool)
    from cartogen_ai.core import tool_operations
    from cartogen_ai.core.agent import workflow_file
    from cartogen_ai.core.agent.tools.registry import TOOLS_SCHEMA
    schemas = workflow_file.schemas_from(TOOLS_SCHEMA)
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    document, problems, _warnings = workflow_file.validate(text, schemas, tool_operations.get_tool_operation_type)
    return {"accepted": not problems, "problems": list(problems), "first_problem": problems[0] if problems else "",
            "steps": [s.get("tool") for s in (document or {}).get("steps", [])]}


class MainThreadJobs:
    """Runs work handed over by another thread on THIS (main) thread while that thread is alive, the way the plugin's dispatcher runs MCP calls on QGIS's
    main thread. A worker calls run_on_main(func, arg) and waits; the main thread calls pump_until(worker). Used by the MCP rows (LR-15)."""

    def __init__(self):
        self.jobs = queue.Queue()

    def run_on_main(self, func, arg):
        if threading.current_thread() is threading.main_thread():
            return func(arg)
        box, done = [], threading.Event()
        self.jobs.put((func, arg, box, done))
        done.wait(120)
        return box[0] if box else None

    def pump_until(self, thread, timeout=180):
        try:
            from qgis.PyQt.QtCore import QCoreApplication
            process_events = QCoreApplication.processEvents
        except ImportError:                          # the offline test (no QGIS): nothing else needs the event loop there
            process_events = lambda: None  # noqa: E731
        deadline = time.monotonic() + timeout
        while thread.is_alive() and time.monotonic() < deadline:
            try:
                func, arg, box, done = self.jobs.get(timeout=0.02)
            except queue.Empty:
                process_events()
                continue
            try:
                box.append(func(arg))
            except Exception as e:                   # the worker must get an answer, not wait 120 s
                box.append({"error": f"{type(e).__name__}: {e}"})
            finally:
                done.set()


def _in_worker(jobs, work):
    """Runs work() on a worker thread while this thread serves its main-thread jobs; returns what work() returned (or raises what it raised)."""
    out = {}

    def target():
        try:
            out["value"] = work()
        except Exception as e:
            out["error"] = e
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    jobs.pump_until(thread)
    if "error" in out:
        raise out["error"]
    if thread.is_alive():
        raise RuntimeError("the MCP exchange did not finish within 180 s")
    return out.get("value")


def mcp_probe_step(step, folder):
    """Hand row W6 without a terminal (LR-15): starts the plugin's MCP server (read-only, as the menu item does) in this QGIS, runs tools/mcp_probe.py's
    checks P1-P5 against it from a worker thread, stops it and checks that a further request cannot connect. Writes mcp_probe.json/.md to `folder`."""
    import mcp_probe
    from cartogen_ai.core.agent.mcp_server import McpServer
    jobs = MainThreadJobs()
    server = McpServer(jobs.run_on_main)
    url = server.start()
    probe = mcp_probe.Probe(url, server.token)
    args = argparse.Namespace(layer=step.get("layer"), sensitive_layer=step.get("sensitive_layer"), write_tool_check=False, wait_for_person=False)
    try:
        _in_worker(jobs, lambda: mcp_probe.run(probe, args))
    finally:
        server.stop()
    after_status, _reply = probe.post({"jsonrpc": "2.0", "id": 99, "method": "ping"}, label="after stop")
    mcp_probe.write_outputs(probe, folder)
    checks = {check_id: ok for check_id, ok, _what in probe.checks}
    return {"checks": checks, "check_count": len(checks), "failed": [c for c, ok in checks.items() if not ok], "after_stop_status": after_status}


ANSWERS = {"allow": True, "deny": False, "timeout": None}        # None is what the dialog gives when nobody answers in time


def mcp_call_step(step):
    """Hand row W7 without a person at the dialog (LR-15): one tools/call over the plugin's MCP server with writes enabled, the approval dialog replaced
    by a function that gives `answer` and records what it was shown. The dialog's own wording stays a person check."""
    from cartogen_ai.core.agent.mcp_server import McpServer
    jobs = MainThreadJobs()
    asked = []
    server = McpServer(jobs.run_on_main, approve=lambda name, text: asked.append((name, text)) or ANSWERS[step["answer"]])
    url = server.start()
    import mcp_probe
    probe = mcp_probe.Probe(url, server.token)
    try:
        status, reply = _in_worker(jobs, lambda: probe.rpc("tools/call", {"name": step["tool"], "arguments": step["args"]}))
    finally:
        server.stop()
    text = mcp_probe.tool_text(reply) if isinstance(reply, dict) else ""
    try:
        payload = json.loads(text) if text else {}
    except ValueError:
        payload = {"text": text}
    return {"http_status": status, "is_error": bool((reply or {}).get("result", {}).get("isError")) if isinstance(reply, dict) else True,
            "status": payload.get("status") if isinstance(payload, dict) else None, "asked": len(asked),
            "asked_tool": asked[0][0] if asked else "", "asked_text": asked[0][1] if asked else "",
            "layers_after": _layer_names()}


def _layer_names():
    try:
        from qgis.core import QgsProject
    except ImportError:
        return []
    return sorted(layer.name() for layer in QgsProject.instance().mapLayers().values())


def run_tool_step(step, registry, folder):
    """One plugin tool call. "{row_out}" in a string argument is the row's evidence folder (so a written file lands with the evidence). With
    "lineage": true the layers it creates are tagged the way the chat and the MCP server tag them (mcp_server._tag_lineage), which the workflow export
    reads; without it, as before, no lineage is recorded."""
    args = json.loads(json.dumps(step.get("args") or {}).replace("{row_out}", str(folder).replace("\\", "/")))
    func = registry.get(step["name"])
    if func is None:
        return {"error": f"Unknown tool: {step['name']}"}
    if not step.get("lineage"):
        return func(**args)
    from cartogen_ai.core.agent import mcp_server
    before = mcp_server._layer_ids()
    result = func(**args)
    if isinstance(result, dict) and result.get("success"):
        mcp_server._tag_lineage(step["name"], args, result, before)
    return result


def check_written_workflow(results, step):
    """The workflow file a previous export step wrote, judged by the plugin's own validator and check_workflow_file's leak scan (hand row W8's pass_if)."""
    import check_workflow_file
    path = (results[int(step["step"]) - 1] or {}).get("output_path")
    if not path or not Path(path).is_file():
        return {"error": f"step {step['step']} wrote no workflow file"}
    report = validate_workflow_file(path)
    leaks = check_workflow_file.leak_scan(Path(path).read_text(encoding="utf-8", errors="replace"))
    return {**report, "leaks": [kind for kind, _snippet in leaks], "leak_count": len(leaks)}


def _catalogue_hosts():
    from cartogen_ai.core import agent
    path = Path(agent.__file__).parent / "data_sources.json"
    return sorted({host for source in json.loads(path.read_text(encoding="utf-8"))["sources"] for host in source.get("hosts", [])})


def _fetch_status(host, timeout=15):
    """HTTPS GET of the front page with the system proxy settings; any HTTP answer, error codes included, counts as 'answered'. No key, no cookie, no body kept."""
    import urllib.error
    import urllib.request
    request = urllib.request.Request(f"https://{host}/", headers={"User-Agent": "cartogen-ai-smoke/host-check"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - a fixed https URL built from the catalogue
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def reach_hosts_step(step, folder):
    """Row H25 (G3): every host in the plugin's data-source catalogue plus the step's extras, answered or not, written to hosts.csv next to the row's evidence."""
    import csv
    result = core.reach_hosts(_catalogue_hosts() + list(step.get("extra") or []), _fetch_status)
    with open(Path(folder) / "hosts.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ["host", "status", "error"])
        writer.writeheader()
        writer.writerows(result["hosts"])
    return {k: result[k] for k in ("count", "answered", "unreachable", "complete")}


def run_row(row, inputs_dir, registry, out_dir):
    from qgis.core import QgsProject, QgsVectorLayer
    QgsProject.instance().clear()
    record = {"steps": [], "results": [], "timings_ms": [], "error": None}
    results = []
    folder = Path(out_dir) / "evidence" / row["id"]
    folder.mkdir(parents=True, exist_ok=True)
    try:
        for step in row["steps"]:
            started = time.monotonic()
            kind = step["do"]
            if kind == "load":
                layer = QgsVectorLayer(str(Path(inputs_dir) / step["file"]), step["name"], "ogr")
                if not layer.isValid():
                    raise RuntimeError(f"could not load {step['file']}")
                QgsProject.instance().addMapLayer(layer)
                result = {"loaded": step["name"], "features": layer.featureCount()}
            elif kind == "load_raster":
                from qgis.core import QgsRasterLayer
                raster = QgsRasterLayer(str(Path(inputs_dir) / step["file"]), step["name"])
                if not raster.isValid():
                    raise RuntimeError(f"could not load {step['file']}")
                QgsProject.instance().addMapLayer(raster)
                result = {"loaded": step["name"], "width": raster.width(), "height": raster.height()}
            elif kind == "tag":
                from cartogen_ai.core.models import sensitivity
                layer = QgsProject.instance().mapLayersByName(step["layer"])[0]
                sensitivity.set_layer_sensitivity(layer, step["level"], "agent-run smoke")
                result = {"tagged": step["layer"], "level": step["level"]}
            elif kind == "validate_workflow":
                result = validate_workflow_file(Path(inputs_dir) / step["file"])
            elif kind == "tool":
                result = run_tool_step(step, registry, folder)
            elif kind == "check_workflow_output":
                result = check_written_workflow(results, step)
            elif kind == "mcp_probe":
                result = mcp_probe_step(step, folder / "mcp_probe")
            elif kind == "mcp_call":
                result = mcp_call_step(step)
            elif kind == "reach_hosts":
                result = reach_hosts_step(step, folder)
            else:
                raise RuntimeError(f"unknown step kind {kind!r}")
            results.append(result)
            record["steps"].append(step)
            record["results"].append(result)
            record["timings_ms"].append(round((time.monotonic() - started) * 1000, 1))
    except Exception:
        record["error"] = traceback.format_exc()
    record["layers"] = layer_table()
    from cartogen_ai.core.agent.evidence import output_files
    record["output_files"] = [{"path": p, "sha256": core.sha256_of(p)} for r in results for p in output_files(r)]
    outcomes = [core.evaluate(c, results, layer_values) for c in row.get("checks", [])]
    status = core.verdict(outcomes, error=record["error"], needs_eyes=bool(row.get("needs_eyes")))
    for ok, detail in outcomes:
        if not ok:
            print(f"  {row['id']}: CHECK FAILED: {detail}"[:400])        # so a CI log or a terminal shows WHICH check failed, not just FAIL
    if record["error"]:
        print(f"  {row['id']}: ERROR: {record['error'].splitlines()[-1]}"[:400])
    core.write_row(out_dir, row, record, outcomes, status, note=(record["error"] or "").splitlines()[-1] if record["error"] else "")
    return status


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--rows", default="")
    ap.add_argument("--plugin-src", default="")
    ap.add_argument("--rows-file", default=str(ROWS_FILE))
    args = ap.parse_args(argv)
    src = find_plugin_src(args.plugin_src)
    if src is None:
        print("cannot find the cartogen_ai package; pass --plugin-src <folder that contains cartogen_ai>")
        return 2
    sys.path.insert(0, str(src))
    all_rows = json.loads(Path(args.rows_file).read_text(encoding="utf-8"))["rows"]
    wanted = [r for r in args.rows.split(",") if r]
    rows = [r for r in all_rows if not wanted or r["id"] in wanted]
    unknown = sorted(set(wanted) - {r["id"] for r in all_rows})
    if unknown or not rows:
        print(f"no such row(s): {unknown or wanted}")
        return 2
    out = Path(args.out)
    app = boot_qgis()
    try:
        statuses, problems = run_rows(rows, out)
    finally:
        app.exitQgis()
    for p in problems:
        print("EVIDENCE PROBLEM:", p)
    return 0 if not problems and all(s == "PASS" for s in statuses.values()) else 1


def run_rows(rows, out):
    """Writes the fixtures, runs every row in an already-booted QGIS, writes RESULTS.csv/SUMMARY.md and returns ({row id: status}, evidence problems)."""
    init_processing()
    inputs = Path(out) / "inputs"
    import make_full_smoke_fixtures as fx
    fx.write_all(inputs)
    import cartogen_ai.core.agent.tools  # noqa: F401  (registers every tool)
    from cartogen_ai.core.agent.tools.registry import TOOL_REGISTRY
    statuses = {}
    try:
        for row in rows:
            statuses[row["id"]] = run_row(row, inputs, TOOL_REGISTRY, out)
            print(f"{row['id']}: {statuses[row['id']]}")
    finally:
        core.write_results(out, rows, statuses)
    return statuses, core.verify_evidence(out, [r["id"] for r in rows])


if __name__ == "__main__":
    sys.exit(main())
