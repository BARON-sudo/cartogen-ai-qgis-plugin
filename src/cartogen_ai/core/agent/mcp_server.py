"""A local MCP server over the tool registry (PLAN-034, roadmap step F). Policy and protocol are in mcp_policy.py; this module is the socket and the
QGIS side. Read tools run at once. Write tools run only when the server was given an `approve` function and a person says yes to that exact call.

Properties, by construction:
  * Binds 127.0.0.1 only, on an ephemeral port unless one is given. Off until a person starts it from the plugin menu; never started by a setting, so a
    restart of QGIS always begins with it off. The token is random per start, held in memory only, never written to disk or logged.
  * Streamable HTTP, JSON replies only (no event stream, no GET): POST /mcp.
  * A tool runs on the QGIS main thread through the plugin's existing ToolDispatcher, never on the HTTP thread.
  * Every call goes through the egress gate in ENFORCE mode with the client counted as NON-local, whatever the user's own egress setting is: a layer
    tagged RESTRICTED or SENSITIVE (or derived from one) is refused, with no override path.
  * Arguments the tool does not advertise are dropped (this is what stops a client passing `confirmed`).
Not verified in a real client (Claude Desktop, Claude Code, Cursor): the protocol is implemented from the MCP specification text, not tested against them."""
import contextlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..logger import log_event
from . import mcp_policy


def _filter_arguments(schemas, name, arguments):
    """Only the arguments the tool advertises. Pure."""
    for item in schemas:
        fn = item.get("function", {}) if isinstance(item, dict) else {}
        if fn.get("name") == name:
            props = (fn.get("parameters") or {}).get("properties", {})
            return {k: v for k, v in arguments.items() if k in props}
    return {}


def egress_refusal(name, arguments):
    """The EGRESS_BLOCKED result when the call would return protected layer data to this client, else None. MAIN THREAD. A gate that cannot decide
    refuses (a privacy gate that fails open is worse than one that over-blocks)."""
    from ...core.models import egress_gate
    try:
        from qgis.core import QgsProject
        from .protection import lookups
        project = QgsProject.instance()
        get_level, get_sources = lookups(list(project.mapLayers().values()))
        decision = egress_gate.evaluate(
            mode=egress_gate.MODE_ENFORCE, provider_is_local=False, tool_name=name, arguments=arguments,
            project_layer_names=[layer.name() for layer in project.mapLayers().values()], get_level=get_level, get_sources=get_sources,
            strict=egress_gate.read_strict(), visible_layer_names=None)
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="egress_refusal", error_class=type(_exc).__name__, error=True)
        # The RESULT part, like the block branch below. Returning the whole decision ({"action", "layers", "result", ...}) handed the client a
        # payload with no "error" key and no EGRESS_BLOCKED status, so mcp_policy marked it isError false: the tool did not run, but the client
        # was told the call succeeded (found 2026-12-10 driving the real server with no QGIS project, tests/test_headless_mcp_and_export_rows.py).
        return egress_gate.check_failed_decision(name)["result"]
    if decision is not None and decision.get("action") == "block":
        return decision["result"]
    return None


def _layer_ids():
    """The ids of the layers open before a write call, or None when QGIS cannot list them. None is not "no layers": _tag_lineage then counts every layer as a
    source, which can only add protection to a created layer, never drop it (DEF-8, fail closed). Offline test only."""
    try:
        from qgis.core import QgsProject
        return set(QgsProject.instance().mapLayers().keys())
    except Exception as exc:
        log_event("swallowed_exception", tag="MCP", tool="layer_ids", error_class=type(exc).__name__, error=True)
        return None


def _tag_lineage(name, args, result, ids_before):
    """Records which layers the call read and tags the layers it created, exactly as the chat does (agent_orchestrator._tag_created_layers), so a
    layer made over MCP keeps its place in the egress gate's chain and in the workflow report. MAIN THREAD. Never raises."""
    try:
        from qgis.core import QgsProject
        from .lineage import created_layer_names, derive_sources, source_layer_ids, tag_layer_lineage
        project = QgsProject.instance()
        all_layers = list(project.mapLayers().values())
        read_layers = [lyr for lyr in all_layers if ids_before is None or lyr.id() in ids_before]
        sources = derive_sources(name, args, [lyr.name() for lyr in read_layers])
        source_ids = source_layer_ids(sources, read_layers)
        for created in created_layer_names(result, sources, [lyr.name() for lyr in all_layers]):
            for layer in project.mapLayersByName(created)[:1]:
                tag_layer_lineage(layer, name, args, sources, source_ids)
    except Exception as e:
        log_event("swallowed_exception", tag="MCP", tool="lineage_tagging", error_class=type(e).__name__, error=True)


def layer_sizes(arguments):
    """[(layer name, feature count or None)] for each argument value that names exactly one vector layer in the open project (at most
    mcp_policy.MAX_SIZE_LINES). MAIN THREAD. Only reads feature counts. Returns [] when QGIS is not there; a count the layer cannot give is None."""
    try:
        from qgis.core import QgsProject, QgsVectorLayer
    except ImportError:
        return []
    project = QgsProject.instance()
    sizes = []
    for candidate in mcp_policy.layer_name_candidates(arguments):
        layers = [layer for layer in project.mapLayersByName(candidate) if isinstance(layer, QgsVectorLayer)]
        if len(layers) != 1:
            continue
        try:
            count = int(layers[0].featureCount())
        except Exception as _exc:
            log_event("swallowed_exception", tag="Tools", tool="layer_sizes", error_class=type(_exc).__name__, error=True)
            count = None
        sizes.append((candidate, count))
        if len(sizes) >= mcp_policy.MAX_SIZE_LINES:
            break
    return sizes


def run_allowed_tool(name, arguments, approve=None):
    """Runs one allowed tool with the gates in front: egress first (so a person is never asked to approve a call that would be blocked anyway), then,
    for a write tool, the person's approval. MAIN THREAD. `approve(name, text) -> bool` is the dialog; None means writes are refused."""
    from .. import tool_operations
    from . import result_gate
    from .tools.registry import TOOL_REGISTRY, TOOLS_SCHEMA
    func = TOOL_REGISTRY.get(name)
    if func is None:
        return {"error": f"Unknown tool: {name}"}
    is_write = name in mcp_policy.WRITE_TOOLS
    if is_write and approve is None:
        return mcp_policy.refusal(name, True, writes=False)
    args = _filter_arguments(TOOLS_SCHEMA, name, arguments)
    blocked = egress_refusal(name, args)
    if blocked is not None:
        log_event("mcp_call", tag="MCP", tool=name, status="egress_blocked")
        return blocked
    operation = tool_operations.get_tool_operation_type(name)
    if is_write:
        try:
            try:
                sizes = layer_sizes(args)
            except Exception as e:                   # the size line is a help; a failing lookup must not stop the question being asked
                log_event("swallowed_exception", tag="MCP", tool="layer_sizes", error_class=type(e).__name__, error=True)
                sizes = []
            allowed = approve(name, mcp_policy.approval_text(name, args, operation, sizes=sizes)) is True       # only an explicit True is a yes
        except Exception as e:                       # a dialog that fails is a "no", never a "yes"
            log_event("swallowed_exception", tag="MCP", tool="approval", error_class=type(e).__name__, error=True)
            allowed = False
        if not allowed:
            log_event("mcp_call", tag="MCP", tool=name, status="denied")
            return {"status": "DENIED", "error": "The user did not approve this call in QGIS. Nothing was changed."}
    ids_before = _layer_ids() if is_write else set()
    try:
        result = func(**args)
    except TypeError as e:
        return {"error": f"Invalid arguments for {name}: {e}"}
    except Exception as e:
        return {"error": f"Tool {name} failed: {type(e).__name__}"}
    if is_write and isinstance(result, dict) and result.get("success"):
        _tag_lineage(name, args, result, ids_before)
        result = result_gate.attach_checks(name, result, operation)
    log_event("mcp_call", tag="MCP", tool=name, status="error" if isinstance(result, dict) and "error" in result else "ok", write=is_write)
    return result if result is not None else {"error": "The tool returned nothing."}



# R35 (task list phase 5, register A12): the local MCP server took a thread for every connection and waited on a silent client with no
# deadline, so a local process could hold threads open without limit. Each read now has a deadline and at most MAX_CONNECTIONS are served at
# once; one more is answered 503 and closed. Both values are judgements for one local client (an MCP host keeps one or two connections).
READ_TIMEOUT_S = 15
MAX_CONNECTIONS = 8


class BoundedHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer with a cap on connections served at once (R35)."""

    def __init__(self, *args, max_connections=MAX_CONNECTIONS, **kwargs):
        self._slots = threading.BoundedSemaphore(max_connections)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            log_event("mcp_request", tag="MCP", status="refused", http_status=503)
            with contextlib.suppress(OSError):
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

class McpServer:
    """Start/stop wrapper. `run_on_main(func, arg)` must run `func(arg)` on the QGIS main thread and return its result (the plugin passes the existing
    dispatcher; tests pass a direct call). `call_tool(name, args)` defaults to run_allowed_tool."""

    def __init__(self, run_on_main, schemas=None, call_tool=None, port=0, approve=None):
        self._run_on_main = run_on_main
        self._approve = approve
        self._approving = False                      # one approval at a time; main-thread state
        self._call = call_tool or self._run_tool
        self._schemas = schemas
        self._port = port
        self._httpd = None
        self._thread = None
        self.token = None

    @property
    def running(self):
        return self._httpd is not None

    @property
    def port(self):
        return self._httpd.server_address[1] if self._httpd else None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/mcp" if self._httpd else None

    def start(self):
        if self._httpd is not None:
            return self.url
        self.token = secrets.token_urlsafe(32)
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "CartogenMCP"
            timeout = READ_TIMEOUT_S        # R35: a client that connects and never sends is dropped, not waited on forever

            def log_message(self, *args):           # the default writes request lines to stderr; the plugin logs metadata itself
                return

            def _send(self, status, body=b"", content_type="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def _json(self, status, payload):
                self._send(status, json.dumps(payload).encode())

            def _refuse(self, status, body=b""):
                # A refusal used to reply without reading the request body and leave the
                # keep-alive connection open. The handler then parsed the unread JSON body as
                # the next request line, failed, and closed a socket that still had unread
                # bytes, which makes the OS send a TCP reset. On Windows that reset can reach
                # the client before it has read the refusal: main run 1795 (2026-12-10) failed
                # TestHttp with "ConnectionAbortedError: [WinError 10053]" on the 401 case.
                # Draining a bounded body and then closing cleanly lets every client read the
                # status. An oversize or unparsable length is not drained; that connection is
                # just closed.
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if 0 < length <= mcp_policy.MAX_BODY_BYTES:
                    with contextlib.suppress(OSError):
                        self.rfile.read(length)
                self.close_connection = True
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self):                       # no event stream in this slice
                self._send(405)

            def do_DELETE(self):
                self._send(405)

            def do_PUT(self):
                self._send(405)

            def do_PATCH(self):
                self._send(405)

            def do_POST(self):
                status, reason = mcp_policy.check_request(self.headers, server.token, server.port)
                if self.path.split("?", 1)[0] != "/mcp":
                    self._refuse(404)
                    return
                if status != 200:
                    log_event("mcp_request", tag="MCP", status="refused", http_status=status)
                    self._refuse(status, json.dumps({"error": reason}).encode())
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if length <= 0 or length > mcp_policy.MAX_BODY_BYTES:
                    self._refuse(413 if length > 0 else 400, json.dumps({"error": "Body missing or too large"}).encode())
                    return
                try:
                    message = json.loads(self.rfile.read(length).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": mcp_policy.PARSE_ERROR, "message": "Parse error"}})
                    return
                reply = mcp_policy.handle(message, server._list_tools, server._call_on_main, known_tools=server._known_tools(), writes=server.writes_enabled)
                if reply is None:
                    self._send(202)
                else:
                    self._json(200, reply)

        self._httpd = BoundedHTTPServer(("127.0.0.1", self._port), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="cartogen-mcp", daemon=True)
        self._thread.start()
        log_event("mcp_server", tag="MCP", status="started")
        return self.url

    def stop(self):
        if self._httpd is None:
            return
        httpd, self._httpd = self._httpd, None
        httpd.shutdown()
        httpd.server_close()
        self.token = None
        log_event("mcp_server", tag="MCP", status="stopped")

    def _schema_list(self):
        if self._schemas is not None:
            return self._schemas
        from .tools.registry import TOOLS_SCHEMA
        return TOOLS_SCHEMA

    def _known_tools(self):
        return {item.get("function", {}).get("name") for item in self._schema_list() if isinstance(item, dict)}

    @property
    def writes_enabled(self):
        return self._approve is not None

    def _ask(self, name, text):
        """The approval, one at a time: a second call that arrives while a dialog is open is refused, not queued behind it. MAIN THREAD."""
        if self._approving:
            return False
        self._approving = True
        try:
            # AUD-31 (audit 2026-12-10): the dialog runs a nested event loop, so a chat turn's next tool (a queued ToolDispatcher call)
            # used to run while the person read the text, and could change the very layer the text names and sizes. Marked as nested,
            # ToolDispatcher refuses such calls with a retryable BUSY result until the person has answered (core/reentry.py).
            from .. import reentry
            with reentry.nested():
                return bool(self._approve(name, text))
        finally:
            self._approving = False

    def _run_tool(self, name, arguments):
        return run_allowed_tool(name, arguments, approve=self._ask if self._approve is not None else None)

    def _list_tools(self):
        return mcp_policy.tool_descriptors(self._schema_list(), writes=self.writes_enabled)

    def _call_on_main(self, name, arguments):
        result = self._run_on_main(lambda _a: self._call_if_running(name, arguments), None)
        return result if result is not None else {"error": "The tool returned nothing."}

    def _call_if_running(self, name, arguments):
        """MAIN THREAD. AUD-32 (audit 2026-12-10): a request that passed the token check just before the person chose Stop still sat in
        the GUI thread's queue, and ran its tool after the server had been stopped (the queued call holds the dispatcher). The check is
        made again here, on the GUI thread, where stop() also runs, so nothing runs once the server is stopped."""
        if self._httpd is None:
            log_event("mcp_call", tag="MCP", tool=name, status="server_stopped")
            return {"error": "The MCP server was stopped in QGIS before this call ran. Nothing was run.", "status": "STOPPED"}
        return self._call(name, arguments)
