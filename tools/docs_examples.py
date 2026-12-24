"""Makes the worked examples and pictures in the documentation from REAL runs: the real plugin dock, the real agent, a real local model.

    python3 tools/docs_examples.py --out OUT --ollama http://ollama:11434 --model qwen2.5:7b [--only E1,E2] [--ui]

Run it with QGIS's own Python, headless (QT_QPA_PLATFORM=offscreen). The workflow .github/workflows/docs-examples.yml does that in the pinned
QGIS 4.2.2 docker image with an Ollama server beside it, so it needs no API key and no person.

For each example it: clears the project, builds the real CartogenAi agent (provider Ollama, the model given), opens the real dock, types the
prompt into the real input box and presses the real Send button, then pumps the Qt event loop until the request is done. Where the plugin
stops for the person (the prompt preview, a missing detail, a confirm card for a step that changes data) the script answers the way a person
would, and the transcript says so. It then saves:

    OUT/<id>/chat.png        the dock as it looks at the end (real UI)
    OUT/<id>/map.png         the project's layers drawn by QGIS's own renderer (rendered output, with the OpenStreetMap credit when tiles are used)
    OUT/<id>/transcript.json the prompt, every tool call with its arguments and a short result, the replies, the answers the script gave, timings

Honest limits: the model is a small local one on a CPU runner, so its choices and wording are those of that model, not of a large cloud model;
an example that failed is written as failed (status in transcript.json) and must not be shown as a success in the docs.
--ui also saves the dock's welcome state and the Settings and Connections windows (real UI, no model)."""
import argparse
import contextlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

EXAMPLES = [
    {
        "id": "E1-jordan-admin1",
        "title": "Admin boundaries with P-codes",
        "turns": ["Load the governorate (admin 1) boundaries of Jordan with their P-codes."],
        "answers": {},
    },
    {
        "id": "E2-earthquakes",
        "title": "Recent earthquakes in a region",
        "turns": ["Show earthquakes of magnitude 4.5 or more from the last 30 days in Turkey and Syria."],
        "answers": {},
    },
    {
        "id": "E3-gdacs-alerts",
        "title": "Current disaster alerts",
        "turns": ["What GDACS disaster alerts are there right now, worldwide? Put them on the map."],
        "answers": {},
    },
    {
        "id": "E4-yemen-health",
        "title": "Health facilities per governorate",
        "turns": [
            "Load the admin 1 boundaries of Yemen with P-codes.",
            "Now load the OpenStreetMap health facilities of Yemen from HDX and count how many fall in each governorate.",
            "Yes, load that HDX file and count the facilities in each governorate.",
        ],
        "answers": {},
    },
    {
        "id": "E5-jordan-layout",
        "title": "A print layout, exported",
        "turns": [
            "Load the governorate (admin 1) boundaries of Jordan with their P-codes.",
            "Make an A4 print layout of the Jordan governorates with a title, legend, scale bar and the data source, and export it as a PNG.",
        ],
        "answers": {},
        # Diagnostic: the layout this request exported from the chat (the agent's worker thread) came out with an empty map and legend in
        # run 51478609259. Re-running the same tool call on the main thread tells a threading cause apart from a tool cause.
        "replay_on_main_thread": "create_print_layout",
    },
]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def boot():
    from qgis.core import QgsApplication
    from qgis.PyQt.QtWidgets import QApplication, QStyleFactory
    app = QgsApplication([b"docs-examples"], True)
    QgsApplication.setPrefixPath("/usr", True)
    app.initQgis()
    plugins_dir = os.path.join(QgsApplication.pkgDataPath(), "python", "plugins")
    if os.path.isdir(plugins_dir) and plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    try:
        import processing
        from processing.core.Processing import Processing
        Processing.initialize()
        del processing
    except Exception as e:
        log("processing init failed", repr(e))
    # The offscreen platform's default palette lacks roles (AlternateBase...), see CLAUDE.md: force a complete one.
    style = QStyleFactory.create("Fusion")
    QApplication.setStyle(style)
    QApplication.setPalette(style.standardPalette())
    src = REPO / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    return app


def pump(seconds):
    from qgis.PyQt.QtCore import QCoreApplication, QEventLoop
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        time.sleep(0.02)


def close_modals(notes):
    """A modal dialog would block a headless run for ever: close it and record that it appeared."""
    from qgis.PyQt.QtWidgets import QApplication
    w = QApplication.activeModalWidget()
    if w is not None:
        notes.append({"modal_closed": type(w).__name__, "title": w.windowTitle()})
        log("closing modal", type(w).__name__, w.windowTitle())
        w.reject() if hasattr(w, "reject") else w.close()


def set_settings(model):
    from qgis.core import QgsSettings
    from cartogen_ai.infrastructure import settings_keys as k
    s = QgsSettings()
    s.setValue(k.SETTINGS_PROVIDER, "ollama")
    s.setValue(k.SETTINGS_OLLAMA_MODEL, model)
    s.setValue(k.SETTINGS_ONBOARDING_COMPLETED, True)


WARM = {"calls": 0, "seconds": 0.0, "prompt_tokens": []}
CALLS = []


def make_agent(ollama, model):
    from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
    from cartogen_ai.infrastructure.providers.ollama import OllamaClient

    from cartogen_ai.infrastructure.providers import ollama as ollama_mod
    real_post = ollama_mod.post_with_retry

    def long_timeout_post(*a, **kw):
        """The plugin's Ollama client waits 180 s for an answer. A GitHub CPU runner reads a prompt at about 13 tokens a second (measured in
        the Ollama log of run 51470945619: 9,166 tokens) and writes about 3 to 5 tokens a second with a long context, so one model call can
        take 10 to 20 minutes. Only that timeout is raised here, to 60 minutes; the request itself is built and read by the plugin's code."""
        if "timeout" in kw:
            kw["timeout"] = 3600
        t = time.time()
        r = real_post(*a, **kw)
        WARM["calls"] += 1
        WARM["seconds"] += time.time() - t
        with contextlib.suppress(Exception):
            body = r.json()
            WARM["prompt_tokens"].append(body.get("prompt_eval_count") or (body.get("usage") or {}).get("prompt_tokens"))
        log(f"model call {WARM['calls']}: {round(time.time() - t)} s, prompt tokens {WARM['prompt_tokens'][-1:]}")
        return r

    ollama_mod.post_with_retry = long_timeout_post

    agent = CartogenAi()
    def recorder(real, confirmed):
        def recorded(name, arguments, *a, **kw):
            """Records each tool call (name, arguments, a short result) for the transcript; the call itself is unchanged."""
            t = time.time()
            res = real(name, arguments, *a, **kw)
            CALLS.append({"tool": name, "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments, default=str),
                          "after_person_confirmed": confirmed, "seconds": round(time.time() - t, 1),
                          "result": json.dumps(res, default=str)[:2500]})
            return res
        return recorded

    # _execute_tool is the agent loop's single entry point for every tool call; execute_confirmed is what a confirm card runs.
    agent._execute_tool = recorder(agent._execute_tool, False)
    agent.execute_confirmed = recorder(agent.execute_confirmed, True)
    # The plugin reads the Ollama address from QGIS's credential store (a person types it in Connections). Here the server runs beside the
    # QGIS container under the host name "ollama", so the same client class is built with that address.
    agent.client = OllamaClient(endpoint_url=ollama.rstrip("/") + "/v1/chat/completions", model=model)
    return agent


def make_dock(agent, w=520, h=980):
    from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
    dock = CartogenAiDockWidget(agent_provider=lambda: agent)
    dock.resize(w, h)
    dock.show()
    pump(1.5)
    return dock


def busy(ct):
    return ct.stop_btn.isEnabled()


def type_and_send(ct, text):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    ct.input_edit.setPlainText(text)
    QTest.mouseClick(ct.send_btn, Qt.MouseButton.LeftButton)


def drive(ct, agent, turn_text, answers, events, limit_s):
    """Sends one turn and keeps it moving the way a person would, until nothing is running and nothing waits."""
    t0 = time.time()
    type_and_send(ct, turn_text)
    events.append({"t": 0, "person": turn_text})
    idle_since = None
    rounds = 0
    while time.time() - t0 < limit_s:
        pump(1.0)
        close_modals(events)
        if busy(ct):
            idle_since = None
            continue
        if getattr(ct, "_awaiting_preview_reply", False):
            rounds += 1
            events.append({"t": round(time.time() - t0), "person": "yes", "why": "answered the prompt preview"})
            type_and_send(ct, "yes")
            continue
        if getattr(ct, "_awaiting_requirement_reply", False):
            rounds += 1
            ans = answers.get("requirement", "Use the usual default for that.")
            events.append({"t": round(time.time() - t0), "person": ans, "why": "answered the plugin's question for a missing detail"})
            type_and_send(ct, ans)
            continue
        if getattr(ct, "_awaiting_local_data_reply", False) or getattr(ct, "_awaiting_job_queue_reply", False):
            rounds += 1
            ans = answers.get("local_data", "Download it from the public source.")
            events.append({"t": round(time.time() - t0), "person": ans, "why": "answered the plugin's question"})
            type_and_send(ct, ans)
            continue
        task = ct._pending_confirmation_task(agent)
        if task is not None:
            rounds += 1
            events.append({"t": round(time.time() - t0), "person": "Confirm", "why": f"confirmed the card for {task.get('pending_tool')}"})
            ct._resolve_pending_confirmation(agent, task, True)
            continue
        if idle_since is None:
            idle_since = time.time()
        elif time.time() - idle_since > 4:
            return {"done": True, "seconds": round(time.time() - t0), "rounds": rounds}
        if rounds > 8:
            return {"done": False, "seconds": round(time.time() - t0), "rounds": rounds, "why": "too many rounds"}
    return {"done": False, "seconds": round(time.time() - t0), "rounds": rounds, "why": "time limit"}


def grab_chat(dock, path, max_h=2600):
    """Grows the dock to the chat's full height (capped) so the whole conversation is in one picture."""
    ct = dock.chat_tab_widget
    doc_h = int(ct.chat_browser.document().size().height())
    extra = dock.height() - ct.chat_browser.height()
    dock.resize(dock.width(), max(dock.height(), min(max_h, doc_h + extra + 30)))
    pump(1.0)
    sb = ct.chat_browser.verticalScrollBar()
    sb.setValue(sb.maximum())
    pump(0.5)
    dock.grab().save(str(path))


def render_map(path, with_osm=False, size=(1400, 1000)):
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMapRendererParallelJob, QgsMapSettings,
                           QgsProject, QgsRasterLayer, QgsRectangle)
    from qgis.PyQt.QtCore import QSize
    from qgis.PyQt.QtGui import QColor
    proj = QgsProject.instance()
    root = proj.layerTreeRoot()
    layers = [n.layer() for n in root.findLayers() if n.layer() is not None and n.isVisible()]
    if not layers:
        return {"rendered": False, "why": "no layers in the project"}
    crs = QgsCoordinateReferenceSystem("EPSG:3857")
    ext = QgsRectangle()
    for lyr in layers:
        if lyr.extent().isEmpty() or not lyr.isValid():
            continue
        tr = QgsCoordinateTransform(lyr.crs(), crs, proj)
        try:
            e = tr.transformBoundingBox(lyr.extent())
        except Exception as err:
            log("extent of", lyr.name(), "not usable:", repr(err))
            continue
        if ext.isEmpty():
            ext = e
        else:
            ext.combineExtentWith(e)
    if ext.isEmpty():
        return {"rendered": False, "why": "layers have no extent"}
    ext.scale(1.12)
    used_osm = False
    draw = list(layers)
    if with_osm:
        osm = QgsRasterLayer("type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmax=19&zmin=0", "OpenStreetMap", "wms")
        if osm.isValid():
            draw.append(osm)
            used_osm = True
            keep = getattr(render_map, "_keep", [])
            keep.append(osm)
            render_map._keep = keep
    bg = world_background()
    if bg is not None:
        draw.append(bg)
    ms = QgsMapSettings()
    ms.setLayers(draw)
    ms.setDestinationCrs(crs)
    ms.setOutputSize(QSize(*size))
    ms.setExtent(ext)
    ms.setBackgroundColor(QColor("#f4f6f8"))
    job = QgsMapRendererParallelJob(ms)
    job.start()
    job.waitForFinished()
    img = job.renderedImage()
    if used_osm:
        from qgis.PyQt.QtGui import QFont, QPainter
        p = QPainter(img)
        p.setFont(QFont("DejaVu Sans", 11))
        txt = "Basemap © OpenStreetMap contributors"
        p.fillRect(img.width() - 300, img.height() - 26, 300, 26, QColor(255, 255, 255, 210))
        p.setPen(QColor("#333333"))
        p.drawText(img.width() - 292, img.height() - 8, txt)
        p.end()
    img.save(str(path))
    return {"rendered": True, "layers": [lyr.name() for lyr in layers], "osm_basemap": used_osm, "natural_earth_background": bg is not None}


def world_background():
    """Country outlines from the Natural Earth world map that ships with QGIS (public domain), drawn under the layers so points have context.
    Not part of the plugin's output; the docs say so."""
    from qgis.core import QgsApplication, QgsFillSymbol, QgsVectorLayer
    path = os.path.join(QgsApplication.pkgDataPath(), "resources", "data", "world_map.gpkg")
    if not os.path.isfile(path):
        return None
    lyr = QgsVectorLayer(path + "|layername=countries", "countries", "ogr")
    if not lyr.isValid():
        return None
    lyr.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "#eceff2", "outline_color": "#a9b1ba", "outline_width": "0.3"}))
    keep = getattr(world_background, "_keep", [])
    keep.append(lyr)
    world_background._keep = keep
    return lyr


def layer_table():
    from qgis.core import QgsProject, QgsVectorLayer
    rows = []
    for lyr in QgsProject.instance().mapLayers().values():
        row = {"name": lyr.name(), "type": type(lyr).__name__, "crs": lyr.crs().authid(), "valid": lyr.isValid()}
        if isinstance(lyr, QgsVectorLayer):
            row["features"] = lyr.featureCount()
            row["fields"] = [f.name() for f in lyr.fields()][:25]
        rows.append(row)
    return rows


def transcript_from_history(history):
    """The tool calls the model made, with arguments and a short result, read from the agent's own conversation history."""
    out = []
    for m in history:
        role = m.get("role")
        if role == "assistant":
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                out.append({"tool_call": fn.get("name"), "arguments": fn.get("arguments")})
            if m.get("content"):
                out.append({"assistant": str(m.get("content"))[:4000]})
        elif role == "tool":
            out.append({"tool_result": str(m.get("content"))[:1500]})
        elif role == "user":
            out.append({"user": str(m.get("content"))[:1500]})
    return out


def copy_outputs(d):
    """Copies the files the tools wrote (layout PNG/PDF, dashboard HTML...) that their results name, so the docs can show the real output."""
    import re
    import shutil
    got = []
    for c in CALLS:
        for m in re.finditer(r"(/[^\s\"']+\.(?:png|pdf|html|jpg|svg))", c.get("result", "")):
            src = Path(m.group(1))
            if src.is_file() and src.stat().st_size < 15_000_000:
                (d / "files").mkdir(exist_ok=True)
                dst = d / "files" / src.name
                shutil.copy2(src, dst)
                got.append({"from": str(src), "saved_as": f"files/{src.name}", "bytes": src.stat().st_size})
    return got


def run_example(ex, args, out_root):
    from qgis.core import QgsProject
    d = out_root / ex["id"]
    d.mkdir(parents=True, exist_ok=True)
    QgsProject.instance().clear()
    agent = make_agent(args.ollama, args.model)
    dock = make_dock(agent)
    ct = dock.chat_tab_widget
    events, turns = [], []
    status = "done"
    t0 = time.time()
    WARM.update(calls=0, seconds=0.0, prompt_tokens=[])
    CALLS.clear()
    try:
        for text in ex["turns"]:
            log(ex["id"], "turn:", text)
            r = drive(ct, agent, text, ex.get("answers", {}), events, args.turn_limit)
            turns.append(r)
            log(ex["id"], "turn result", r)
            if not r.get("done"):
                status = "unfinished"
                break
    except Exception:
        status = "crashed"
        events.append({"error": traceback.format_exc()[-3000:]})
    replay = ex.get("replay_on_main_thread")
    if replay:
        for c in [c for c in CALLS if c["tool"] == replay][:1]:
            args2 = json.loads(c["arguments"])
            args2["output_path"] = "main_thread_replay.png"
            try:
                res = agent._execute_tool(replay, json.dumps(args2))
                events.append({"diagnostic": f"{replay} replayed on the main thread", "result": json.dumps(res, default=str)[:1500]})
            except Exception:
                events.append({"diagnostic": f"{replay} replay failed", "error": traceback.format_exc()[-1500:]})
    grab_chat(dock, d / "chat.png")
    try:
        m = render_map(d / "map.png", with_osm=args.osm)
    except Exception:
        m = {"rendered": False, "why": traceback.format_exc()[-1500:]}
    hist = list(getattr(agent, "conversation_history", []) or [])
    files = copy_outputs(d)
    rec = {
        "id": ex["id"], "title": ex["title"], "status": status, "model": args.model, "provider": "ollama (local, CPU)",
        "turns": ex["turns"], "turn_results": turns, "person_actions": events, "seconds_total": round(time.time() - t0),
        "model_calls": dict(WARM), "chat_text": ct.chat_browser.toPlainText()[-12000:], "tool_calls": list(CALLS), "history": transcript_from_history(hist), "layers": layer_table(), "map": m, "files": files,
    }
    (d / "transcript.json").write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
    log(ex["id"], "status", status, "layers", [r["name"] for r in rec["layers"]])
    dock.close()
    dock.deleteLater()
    pump(1.0)
    return rec


def ui_shots(out_root):
    """Real UI with no model: the dock's welcome state and the Settings and Connections windows."""
    d = out_root / "ui"
    d.mkdir(parents=True, exist_ok=True)
    from cartogen_ai.core.ui.connections_dialog import CartogenAiConnectionsDialog
    from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
    dock = make_dock(None, 460, 900)
    dock.grab().save(str(d / "dock-panel.png"))
    dock.close()
    for name, cls in (("settings-dialog.png", CartogenAiSettingsDialog), ("connections.png", CartogenAiConnectionsDialog)):
        try:
            dlg = cls()
            dlg.show()
            pump(1.0)
            dlg.grab().save(str(d / name))
            dlg.close()
        except Exception:
            (d / (name + ".error.txt")).write_text(traceback.format_exc(), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--ollama", default="http://ollama:11434")
    ap.add_argument("--model", default="qwen2.5:7b")
    ap.add_argument("--only", default="")
    ap.add_argument("--turn-limit", type=int, default=5400, help="seconds per turn")
    ap.add_argument("--osm", action="store_true", help="draw OpenStreetMap tiles under the layers")
    ap.add_argument("--ui", action="store_true")
    args = ap.parse_args()
    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    app = boot()
    set_settings(args.model)
    if args.ui:
        ui_shots(out_root)
    wanted = [x for x in args.only.split(",") if x]
    summary = []
    for ex in EXAMPLES:
        if wanted and not any(ex["id"].startswith(w) for w in wanted):
            continue
        rec = run_example(ex, args, out_root)
        summary.append({k: rec[k] for k in ("id", "status", "seconds_total")} | {"layers": [r["name"] for r in rec["layers"]]})
    (out_root / "SUMMARY.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    from qgis.core import QgsProject
    QgsProject.instance().clear()
    pump(0.5)
    app.exitQgis()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
