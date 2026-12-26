"""R04 (merged register A03/B2, task list phase 2): what save_project does about layers whose files are not in the project folder.

Two cases. (1) An unsaved project keeps its downloads and tool outputs in the QGIS profile (<profile>/cartogen_ai/data/...), because there is no
project folder yet. When the project is first saved, those files are copied into the project's own data folder and the layers are pointed at
the copies, so the project folder is complete and can be moved or shared. The profile copy is left in place: another open project may read it.
(2) A layer that reads a file in the operating system's temporary folder (anything not yet moved off it, or a file the person loaded from
there) is named in the save result, because a reboot or a temp cleaner can remove it and the project would then reopen with a broken layer.

Only the agent's own save_project does this. QGIS's own Save menu does not call it (said in PLAN-118). Main thread only."""
import contextlib
import os
import shutil
import tempfile

from ...logger import log_event

# Profile subfolder (under <profile>/cartogen_ai/data) -> where the same files live in a saved project, relative to its home folder.
PROFILE_TO_PROJECT = {
    "downloads": ("data", "00_raw", "downloads"),
    "osm": ("data", "00_raw", "osm"),
    "worldpop": ("data", "00_raw", "worldpop"),
    "outputs": ("data", "20_processed", "cartogen"),
}


def source_file(source):
    """The file a layer source string reads, without the provider decorations. Pure.

    'C:/x/a.gpkg|layername=roads' -> 'C:/x/a.gpkg'; '/vsizip/C:/x/a.zip/roads.shp' -> 'C:/x/a.zip'; a URI with no file part -> ''."""
    text = str(source or "").split("|", 1)[0].strip()
    if text.startswith("/vsizip/"):
        inner = text[len("/vsizip/"):]
        lower = inner.lower()
        cut = lower.find(".zip")
        return inner[:cut + 4] if cut >= 0 else inner
    if "://" in text or text.startswith(("dbname=", "url=", "type=")):
        return ""
    return text


def _inside(path, root):
    try:
        p = os.path.normcase(os.path.realpath(path))
        r = os.path.normcase(os.path.realpath(root))
    except (OSError, ValueError):
        return False
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def in_temp_folder(path, temp_dir=None):
    """True when `path` is inside the system temporary folder. Pure apart from realpath."""
    return bool(path) and _inside(path, temp_dir or tempfile.gettempdir())


def plan_move(file_path, profile_data, project_home):
    """Where a profile file goes in the project: (old_top, new_top, old_root, new_root), or None when it is not under a known profile folder.

    `top` is the item copied as a whole: the dl_/ems_ folder or the file itself directly under the subfolder, one level deeper for WorldPop
    clips (worldpop/clips/<file>). Pure."""
    for sub, target in PROFILE_TO_PROJECT.items():
        old_root = os.path.join(profile_data, sub)
        if not _inside(file_path, old_root):
            continue
        rel = os.path.relpath(os.path.realpath(file_path), os.path.realpath(old_root))
        parts = rel.split(os.sep)
        depth = 2 if parts[0] == "clips" and len(parts) > 1 else 1
        top_rel = os.path.join(*parts[:depth])
        new_root = os.path.join(project_home, *target)
        return os.path.join(old_root, top_rel), os.path.join(new_root, top_rel), old_root, new_root
    return None


def _copy_item(old_top, new_top):
    """Copy a folder whole, or a file with its sidecars (a .tif's .aux.xml, a .shp's .dbf ...). Existing targets are kept (a second save)."""
    if os.path.isdir(old_top):
        if not os.path.exists(new_top):
            shutil.copytree(old_top, new_top)
        return
    os.makedirs(os.path.dirname(new_top), exist_ok=True)
    folder, stem = os.path.dirname(old_top), os.path.splitext(os.path.basename(old_top))[0]
    for name in os.listdir(folder):
        if name == os.path.basename(old_top) or name.startswith(stem + "."):
            target = os.path.join(os.path.dirname(new_top), name)
            if not os.path.exists(target):
                shutil.copyfile(os.path.join(folder, name), target)


def _rewrite(source, old_root, new_root):
    """`source` with the old root folder replaced by the new one, in either separator style QGIS may have written. Pure."""
    for old, new in ((old_root, new_root), (old_root.replace("\\", "/"), new_root.replace("\\", "/"))):
        if old in source:
            return source.replace(old, new, 1)
    return None


def profile_data_folder():
    """<QGIS profile>/cartogen_ai/data, where an unsaved project's kept files are, or '' without QGIS."""
    try:
        from qgis.core import QgsApplication
        return os.path.join(QgsApplication.qgisSettingsDirPath(), "cartogen_ai", "data")
    except Exception as exc:
        log_event("swallowed_exception", tag="Tools", tool="profile_data_folder", error_class=type(exc).__name__, error=True)
        return ""


def move_profile_layers_into_project(project, profile_data):
    """Copies every profile-kept file a layer reads into the project's data folder and points the layer there. ([moved names], [failed names])."""
    from qgis.core import QgsDataProvider
    home = project.homePath()
    moved, failed = [], []
    if not home or not profile_data:
        return moved, failed
    for layer in list(project.mapLayers().values()):
        source = ""
        with contextlib.suppress(Exception):
            source = layer.source()
        path = source_file(source)
        plan = plan_move(path, profile_data, home) if path else None
        if not plan:
            continue
        old_top, new_top, old_root, new_root = plan
        new_source = _rewrite(source, os.path.realpath(old_root), os.path.realpath(new_root)) or _rewrite(source, old_root, new_root)
        try:
            if not new_source:
                raise ValueError("source path not recognised")
            _copy_item(old_top, new_top)
            layer.setDataSource(new_source, layer.name(), layer.providerType(), QgsDataProvider.ProviderOptions())
            if not layer.isValid():
                raise ValueError("the copy did not open")
            moved.append(layer.name())
        except Exception as exc:
            log_event("first_save_copy_failed", tag="Tools", error_class=type(exc).__name__, error=True)
            if not layer.isValid():
                with contextlib.suppress(Exception):
                    layer.setDataSource(source, layer.name(), layer.providerType(), QgsDataProvider.ProviderOptions())
            failed.append(layer.name())
    return moved, failed


def temp_folder_layer_names(project, temp_dir=None):
    """Names of the layers that read a file in the system temporary folder, sorted. Best-effort."""
    names = []
    for layer in project.mapLayers().values():
        with contextlib.suppress(Exception):
            if in_temp_folder(source_file(layer.source()), temp_dir):
                names.append(layer.name())
    return sorted(names)


def temp_folder_warning(names):
    """The sentence for a save result with layers on temporary files, or None. Pure."""
    if not names:
        return None
    listed = ", ".join(f"'{n}'" for n in names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
    return (f"{len(names)} layer(s) read files in the system temporary folder, which a restart or a cleanup tool may empty, and the project "
            f"would then reopen without them: {listed}. Export each to the project folder to keep it.")
