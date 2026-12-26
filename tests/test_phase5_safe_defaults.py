"""Phase 5 of the 1.20.1 task list (PLAN-121): safe settings by default, and background work that does not outlive QGIS. Offline."""
import contextlib
import hashlib
import os
import socket
import tempfile
import time
import types
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core import net
from cartogen_ai.core.models import egress_gate
from cartogen_ai.infrastructure import deps, settings_keys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fake_qgis(values, raise_on_read=False):
    """A qgis.core module whose QgsSettings answers from `values`."""
    class QgsSettings:
        def value(self, key, default=None, type=None):
            if raise_on_read:
                raise RuntimeError("unreadable")
            return values.get(key, default)
    core = types.ModuleType("qgis.core")
    core.QgsSettings = QgsSettings
    pkg = types.ModuleType("qgis")
    pkg.core = core
    return patch.dict("sys.modules", {"qgis": pkg, "qgis.core": core})


class TestR29InvalidSettingFailsClosed(unittest.TestCase):
    def test_a_value_that_is_not_a_mode_reads_as_block_inside_qgis(self):
        for junk in ("Enforce ", "blok", "1", "warn-only"):
            with _fake_qgis({settings_keys.SETTINGS_EGRESS_GATE_MODE: junk}):
                self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_ENFORCE, junk)

    def test_known_values_and_unset_are_unchanged(self):
        with _fake_qgis({settings_keys.SETTINGS_EGRESS_GATE_MODE: "off"}):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_OFF)
        with _fake_qgis({}):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_WARN)
        with _fake_qgis({}, raise_on_read=True):
            self.assertEqual(egress_gate.read_mode(), egress_gate.MODE_ENFORCE)


class TestR30ProxyNeedsAnApprovedPolicy(unittest.TestCase):
    def test_a_model_named_url_behind_a_proxy_is_refused_without_the_policy(self):
        opened = []
        with patch.object(net, "proxy_in_use", return_value=True), patch.object(net, "proxy_policy_approved", return_value=False), \
                patch.object(net, "_stream_open_once", side_effect=lambda *a, **k: opened.append(1)), \
                self.assertRaises(net.ProxyPolicyRequiredError) as caught:
            net.stream_following("https://example.org/a.geojson", pin_addresses=True)
        self.assertEqual(opened, [])
        self.assertIn("Settings > Privacy", str(caught.exception))

    def test_with_the_policy_or_without_a_proxy_it_goes_ahead(self):
        reply = MagicMock(status=200)
        with patch.object(net, "proxy_in_use", return_value=True), patch.object(net, "proxy_policy_approved", return_value=True), \
                patch.object(net, "_stream_open_once", return_value=reply):
            self.assertIs(net.stream_following("https://example.org/a.geojson", pin_addresses=True), reply)
        with patch.object(net, "proxy_in_use", return_value=False), patch.object(net, "_pinned_open_once", return_value=reply):
            self.assertIs(net.stream_following("https://example.org/a.geojson", pin_addresses=True), reply)

    def test_the_apps_own_urls_are_not_affected(self):
        reply = MagicMock(status=200)
        with patch.object(net, "proxy_in_use", return_value=True), patch.object(net, "proxy_policy_approved", return_value=False), \
                patch.object(net, "_stream_open_once", return_value=reply):
            self.assertIs(net.stream_following("https://example.org/a.geojson"), reply)

    def test_the_policy_reads_false_when_unset_or_unreadable(self):
        with _fake_qgis({}):
            self.assertFalse(net.proxy_policy_approved())
        with _fake_qgis({}, raise_on_read=True):
            self.assertFalse(net.proxy_policy_approved())
        with _fake_qgis({settings_keys.SETTINGS_PROXY_BLOCKS_INTERNAL: True}):
            self.assertTrue(net.proxy_policy_approved())


class TestR31CheckpointChecksum(unittest.TestCase):
    def setUp(self):
        from cartogen_ai.core.agent.tools import imagery_extraction
        self.ie = imagery_extraction
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.payload = b"fastsam" * 50

    def _pin(self, data):
        return patch.dict(self.ie._CHECKPOINTS, {"FastSAM-s.pt": (len(data), hashlib.sha256(data).hexdigest())})

    class _Resp:
        def __init__(self, data):
            self.data = data

        def read(self, n):
            chunk, self.data = self.data[:n], self.data[n:]
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def test_the_real_pin(self):
        self.assertEqual(self.ie._CHECKPOINTS["FastSAM-s.pt"],
                         (23_851_578, "c9f78716a81c7aff0d608ccc73e1b82ab3aaad86005049f6a92106a0be6d0844"))

    def test_right_length_wrong_hash_is_rejected_and_nothing_is_cached(self):
        tampered = bytes(len(self.payload))
        with self._pin(self.payload), self.assertRaises(RuntimeError) as caught:
            self.ie.download_checkpoint("FastSAM-s.pt", self.dir, opener=lambda r, timeout: self._Resp(tampered), min_bytes=10,
                                        urls=("https://a/{name}",))
        self.assertIn("checksum", str(caught.exception))
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_cut_download_leaves_nothing(self):
        with self._pin(self.payload), self.assertRaises(RuntimeError):
            self.ie.download_checkpoint("FastSAM-s.pt", self.dir, opener=lambda r, timeout: self._Resp(self.payload[:100]), min_bytes=10,
                                        urls=("https://a/{name}",))
        self.assertEqual(os.listdir(self.dir), [])

    def test_the_right_file_is_kept(self):
        with self._pin(self.payload):
            path = self.ie.download_checkpoint("FastSAM-s.pt", self.dir, opener=lambda r, timeout: self._Resp(self.payload), min_bytes=10,
                                               urls=("https://a/{name}",))
            self.assertTrue(self.ie.checkpoint_matches(path, "FastSAM-s.pt"))

    def test_an_unpinned_name_never_matches(self):
        path = os.path.join(self.dir, "other.pt")
        with open(path, "wb") as handle:
            handle.write(self.payload)
        self.assertFalse(self.ie.checkpoint_matches(path, "other.pt"))


class TestR34Shutdown(unittest.TestCase):
    def test_abandoned_analyses_are_cancelled_waited_for_and_released(self):
        from cartogen_ai.core import _background_processing as bp
        task, feedback = MagicMock(), MagicMock()
        finished = {"at": time.monotonic() + 0.2}
        with patch.object(bp, "_ABANDONED", [(task, None, feedback, None, None)]):
            left = bp.shutdown(wait_s=2.0, is_done=lambda t: time.monotonic() >= finished["at"])
            self.assertEqual(left, 0)
            self.assertEqual(bp._ABANDONED, [])
        task.cancel.assert_called_once()
        feedback.cancel.assert_called_once()

    def test_a_task_that_will_not_stop_is_kept_and_counted(self):
        from cartogen_ai.core import _background_processing as bp
        entry = (MagicMock(), None, MagicMock(), None, None)
        with patch.object(bp, "_ABANDONED", [entry]):
            self.assertEqual(bp.shutdown(wait_s=0.1, is_done=lambda t: False), 1)
            self.assertEqual(bp._ABANDONED, [entry])      # never destroyed under a live worker thread

    def test_agent_tasks_are_cancelled_and_the_invoker_goes(self):
        from cartogen_ai.core.services import task_runner as tr
        task, invoker = MagicMock(), MagicMock()
        with patch.object(tr, "_LIVE_TASKS", {task}), patch.dict(tr._INVOKER, {"obj": invoker}):
            self.assertEqual(tr.shutdown(wait_s=0.1, is_done=lambda t: True), 0)
            self.assertIsNone(tr._INVOKER["obj"])
            self.assertEqual(tr._LIVE_TASKS, set())
        task.cancel.assert_called_once()
        invoker.deleteLater.assert_called_once()

    def test_unload_calls_both(self):
        with open(os.path.join(ROOT, "plugin_main.py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("task_runner.shutdown(wait_s=3.0)", source)
        self.assertIn("_background_processing.shutdown(wait_s=3.0)", source)


class TestR35McpServerBounded(unittest.TestCase):
    def test_a_silent_client_is_dropped_and_the_cap_holds(self):
        from cartogen_ai.core.agent import mcp_server
        self.assertEqual(mcp_server.READ_TIMEOUT_S, 15)
        self.assertEqual(mcp_server.MAX_CONNECTIONS, 8)
        from http.server import BaseHTTPRequestHandler

        class Slow(BaseHTTPRequestHandler):
            timeout = 0.5

            def do_GET(self):
                time.sleep(1.0)
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                return
        httpd = mcp_server.BoundedHTTPServer(("127.0.0.1", 0), Slow, max_connections=1)
        import threading
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]
        silent = socket.create_connection(("127.0.0.1", port))
        self.addCleanup(silent.close)
        time.sleep(0.2)
        second = socket.create_connection(("127.0.0.1", port))
        self.addCleanup(second.close)
        second.settimeout(2)
        self.assertIn(b"503", second.recv(100))                     # one slot, held by the silent client
        silent.settimeout(3)
        with contextlib.suppress(OSError):
            self.assertEqual(silent.recv(10), b"")                   # dropped after the read deadline
        time.sleep(0.3)
        third = socket.create_connection(("127.0.0.1", port))
        self.addCleanup(third.close)
        third.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        third.settimeout(3)
        self.assertIn(b"200", third.recv(100))                      # the slot came back


class TestR33ImageExport(unittest.TestCase):
    def test_an_empty_or_missing_file_is_a_failure(self):
        from cartogen_ai.core.agent.tools import _image_export
        handle, path = tempfile.mkstemp(suffix=".png")
        os.close(handle)
        self.addCleanup(os.remove, path)
        self.assertIn("empty", _image_export.file_problem(path))
        self.assertIn("no file", _image_export.file_problem(path + ".missing"))
        with open(path, "wb") as f:
            f.write(b"x" * 200)
        self.assertIsNone(_image_export.file_problem(path))

    def test_every_image_export_goes_through_it(self):
        tools = os.path.join(ROOT, "src", "cartogen_ai", "core", "agent", "tools")
        for name in ("layout_tools.py", "layout_item_tools.py"):
            with open(os.path.join(tools, name), encoding="utf-8") as handle:
                source = handle.read()
            self.assertNotIn("exporter.exportToImage(", source, name)


class TestR37InstallCommand(unittest.TestCase):
    def test_qgis_python_not_qgis_bin(self):
        self.assertEqual(deps.qgis_python(r"C:\QGIS\bin\qgis-bin.exe", r"C:\QGIS\apps\Python312", lambda p: p.endswith("python.exe")),
                         r"C:\QGIS\apps\Python312\python.exe")
        self.assertEqual(deps.qgis_python(r"C:\QGIS\bin\qgis-bin.exe", r"C:\QGIS\apps\Python312", lambda p: False), "python")
        self.assertEqual(deps.qgis_python("/Applications/QGIS.app/Contents/MacOS/QGIS", "/Applications/QGIS.app/Contents/MacOS",
                                          lambda p: p.endswith("/bin/python3")), "/Applications/QGIS.app/Contents/MacOS/bin/python3")
        self.assertEqual(deps.qgis_python("/usr/bin/python3.12", "/usr"), "/usr/bin/python3.12")

    def test_constraints_cap_every_optional_package(self):
        def names(path):
            with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                lines = [ln.strip() for ln in handle if ln.strip() and not ln.startswith("#")]
            return {ln.split("<")[0].split(">")[0].split("=")[0].strip().lower(): ln for ln in lines}
        required, capped = names("requirements.txt"), names("constraints.txt")
        self.assertEqual(set(required), set(capped))
        for name, line in capped.items():
            self.assertIn("<", line, name)

    def test_ci_installs_with_the_constraints(self):
        for wf in ("tests.yml", "release.yml"):
            with open(os.path.join(ROOT, ".github", "workflows", wf), encoding="utf-8") as handle:
                self.assertIn("xargs -r pip install -c constraints.txt", handle.read(), wf)


class TestR40Matrix(unittest.TestCase):
    def test_the_matrix_lists_every_required_run(self):
        with open(os.path.join(ROOT, "docs", "RELEASE_QA_MATRIX.md"), encoding="utf-8") as handle:
            text = handle.read()
        for needed in ("SHA-256", "QPIP", "1.18.4", "QGIS 4.4", "macOS", "live model", "C45", "C48"):
            self.assertIn(needed, text)


if __name__ == "__main__":
    unittest.main()
