"""
R20 (task list phase 4; merged register A07, N18): what a model-written script may touch, enforced inside the isolation worker.

The worker hands the script a scratch project whose file layers are COPIES (rc20 audit A06) and whose database layers are snapshots
(AUD-26), so editing a layer of the project cannot change the person's data. But the script could still open the person's own files
itself: `QgsVectorLayer("C:/data/roads.gpkg")` and an edit session wrote straight into that file, `QgsVectorFileWriter` could write
anywhere, `QgsProject.instance().read("C:/work/flood.qgz")` followed by `write()` replaced the person's project, and a layer opened with a
database or web provider could write through that provider. Those reached the person's data, and the reply then said only that the changes
were "not applied".

The worker (trusted code) gives each script `guarded_builtins(...)` and `guarded_names(...)`. Inside the script, a layer, a file writer or a project read/write may
use a local path only inside `allowed_dir` (the job's own temporary folder); a layer may not use a provider that writes to a database or a
web service. Every attempt is recorded even if the script catches the error, so the reply says "blocked". This is defence in depth on top
of the AST check and the restricted builtins; it is not an operating-system sandbox (that stays a native item, see PLAN-120).
"""
import os

# Providers that can write to something outside the job folder. A script layer with one of these is refused outright.
WRITE_CAPABLE_REMOTE_PROVIDERS = frozenset({"postgres", "postgresraster", "mssql", "oracle", "hana", "db2", "wfs", "oapif",
                                            "arcgisfeatureserver", "spatialite", "mdal", "pdal"})
_NOT_LOCAL_PREFIXES = ("memory", "http://", "https://", "/vsicurl/", "/vsis3/", "/vsigs/", "/vsiaz/", "xyz", "type=xyz", "url=", "crs=")

_attempts = []
_allowed = {"dir": None}


def attempts():
    """The blocked attempts of the current job, in order (plain sentences, no paths)."""
    return list(_attempts)


def reset(allowed_dir):
    _attempts.clear()
    _allowed["dir"] = os.path.realpath(allowed_dir) if allowed_dir else None


class ScriptBlockedError(PermissionError):
    """Raised inside the script when it reaches for something outside its copy of the project."""


def local_path_of(source):
    """The local file path a layer source, a writer target or a project path points at, or None when it is not a local file. Pure."""
    text = str(source or "").strip().strip('"').strip("'")
    if not text:
        return None
    if text.lower().startswith(_NOT_LOCAL_PREFIXES) or "://" in text:
        return None
    if text.lower().startswith(("dbname=", "pg:", "service=", "host=")):
        return None
    if text.lower().startswith("/vsizip/"):
        text = text[len("/vsizip/"):]
    if text.lower().startswith("file:"):
        text = text[5:].split("?", 1)[0]
    return text.split("|", 1)[0]


def outside_allowed(path, allowed_dir):
    """True when local `path` is not inside `allowed_dir` (symlinks and .. resolved). Pure apart from realpath."""
    if path is None:
        return False
    if not allowed_dir:
        return True
    try:
        real = os.path.realpath(path)
        base = os.path.realpath(allowed_dir)
        return os.path.commonpath([real, base]) != base
    except ValueError:          # different drives on Windows
        return True


def _refuse(what):
    message = (f"Blocked: the script tried to {what}. A script works only on its own copy of the project; use a dedicated tool to open, "
               "write or edit your files and databases.")
    _attempts.append(message)
    raise ScriptBlockedError(message)


def check_layer(source, provider):
    """Raises ScriptBlockedError for a layer the script may not open. Pure apart from the attempt record."""
    provider = str(provider or "").lower()
    if provider in WRITE_CAPABLE_REMOTE_PROVIDERS:
        _refuse(f"open a layer through the '{provider}' provider, which can write to a database or web service")
    if provider in ("memory", "virtual"):       # held in this process (a virtual layer only queries layers already in the project)
        return
    if outside_allowed(local_path_of(source), _allowed["dir"]):
        _refuse("open a file by its path")


def check_write_target(path, what="write a file"):
    if outside_allowed(local_path_of(path), _allowed["dir"]):
        _refuse(what)


_PROJECT_FILE_CALLS = ("read", "write", "setFileName", "readProject", "writeProject")


def static_refusal(script):
    """Refuses a script that reads or writes a project file by name, before it runs. Pure apart from the attempt record.

    The project object cannot be wrapped (C++ APIs such as QgsCoordinateTransform need the real one), so this is checked on the source:
    `.read(...)`, `.write(...)` and `.setFileName(...)` with an argument. `project.write()` with no argument writes the scratch copy and
    stays allowed."""
    import ast
    try:
        tree = ast.parse(script)
    except SyntaxError:
        return None                       # the AST safety check reports the syntax error itself
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _PROJECT_FILE_CALLS
                and (node.args or node.keywords or node.func.attr == "setFileName")):
            message = ("Blocked: the script tried to open or write a project file by name. A script works only on its own copy of "
                       "the project; save or open projects with the dedicated tools.")
            _attempts.append(message)
            return message
    return None


class _GuardedClass(type):
    """A stand-in for a PyQGIS class inside the script: calling it checks the arguments, `isinstance(x, it)` and every other attribute
    behave as the real class, so a script that tests `isinstance(layer, QgsVectorLayer)` on a project layer still works."""

    def __new__(mcs, real, check):
        return super().__new__(mcs, real.__name__, (), {"_real": real, "_check": staticmethod(check)})

    def __init__(cls, real, check):
        super().__init__(real.__name__, (), {})

    def __call__(cls, *args, **kwargs):
        cls._check(args, kwargs)
        return cls._real(*args, **kwargs)

    def __instancecheck__(cls, obj):
        return isinstance(obj, cls._real)

    def __subclasscheck__(cls, sub):
        return issubclass(sub, cls._real)

    def __getattr__(cls, name):
        return getattr(cls._real, name)


def _vector_check(args, kwargs):
    source = args[0] if args else kwargs.get("path", "")
    if source:
        check_layer(source, args[2] if len(args) > 2 else kwargs.get("providerLib", "ogr"))


def _raster_check(args, kwargs):
    source = args[0] if args else kwargs.get("uri", "")
    if source:
        check_layer(source, args[2] if len(args) > 2 else kwargs.get("providerType", "gdal"))


class _GuardedWriter(type):
    """QgsVectorFileWriter inside the script: its writing functions check the target; everything else is the real class."""

    _WRITERS = ("writeAsVectorFormat", "writeAsVectorFormatV2", "writeAsVectorFormatV3", "create")

    def __new__(mcs, real):
        return super().__new__(mcs, real.__name__, (), {"_real": real})

    def __init__(cls, real):
        super().__init__(real.__name__, (), {})

    def __call__(cls, *args, **kwargs):
        check_write_target(args[0] if args and isinstance(args[0], str) else kwargs.get("vectorFileName", ""))
        return cls._real(*args, **kwargs)

    def __getattr__(cls, name):
        attr = getattr(cls._real, name)
        if name not in cls._WRITERS:
            return attr

        def guarded(*args, **kwargs):
            target = args[0] if args and isinstance(args[0], str) else (args[1] if len(args) > 1 else kwargs.get("fileName", ""))
            check_write_target(target)
            return attr(*args, **kwargs)
        return guarded


def guarded_names(core):
    """{name: stand-in} for the PyQGIS names a script may not use freely. `core` is qgis.core."""
    return {"QgsVectorLayer": _GuardedClass(core.QgsVectorLayer, _vector_check),
            "QgsRasterLayer": _GuardedClass(core.QgsRasterLayer, _raster_check),
            "QgsVectorFileWriter": _GuardedWriter(core.QgsVectorFileWriter)}


def guarded_builtins(builtins, allowed_dir):
    """A copy of `builtins` (the script's restricted builtins) whose `import` hands the script the guarded names from qgis.core. Nothing
    outside the script changes: no module is patched, so the worker's own code and any other code in the process see the real classes."""
    import types
    reset(allowed_dir)
    real_import = builtins["__import__"]
    import qgis.core as core
    names = guarded_names(core)

    class _CoreView(types.ModuleType):
        def __getattr__(self, name):
            return names[name] if name in names else getattr(core, name)

    core_view = _CoreView("qgis.core")

    class _QgisView(types.ModuleType):
        def __getattr__(self, name):
            return core_view if name == "core" else getattr(real_import("qgis"), name)

    qgis_view = _QgisView("qgis")

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002 -- the signature of __import__
        module = real_import(name, globals, locals, fromlist, level)
        if name == "qgis.core":
            return core_view if fromlist else qgis_view
        if name == "qgis" and fromlist and "core" in fromlist:
            return qgis_view
        return module

    guarded = dict(builtins)
    guarded["__import__"] = guarded_import
    return guarded, names
