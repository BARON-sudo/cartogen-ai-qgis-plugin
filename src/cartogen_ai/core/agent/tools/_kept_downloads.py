"""Where a downloaded file is kept once a project layer reads it (R01 of the 1.20.0 findings register, fixed for 1.20.1).

What broke: a web-address import (GeoJSON, GeoPackage, GeoTIFF), the HDX, OSM, boundary and footprint fetches and the archive unpacking all built
the layer on the temporary download and then deleted that file. On Linux the open handle kept the first draw working; once OGR or GDAL reopened
the source the file was gone, so the layer read zero features and the saved .qgz held an invalid layer (Baron's native QGIS audit, A01/A04; code
audit N1/N3). Three fallbacks made it worse: an archive that could not be unpacked, went over the 2 GiB cap or did not hold the member fell back
to the /vsizip/ path of the archive that was then deleted, and a failed "kept copy" fell back to the deleted file itself.

The rule now, for every format: the layer reads a file under the kept-downloads folder, copied there BEFORE the layer is made; if the copy
cannot be made the tool fails with a reason instead of returning a layer that is about to lose its file. The temporary download is still
deleted by its caller, as before.

Where: <project>/data/00_raw/downloads for a saved project (next to the OSM extracts and WorldPop rasters in data/00_raw), else
<QGIS profile>/cartogen_ai/data/downloads. That is no longer the OS temporary folder, so a reboot or a temp cleaner does not remove it either.
R04 (phase 2) adds kept_outputs_root/new_output_file for tool OUTPUTS (WorldPop clips, Copernicus EMS products, raster-analysis results) and
the first-save move of the profile copies into the project (tools/project_tools.save_project).

Qt-free apart from the lazy QGIS lookup of the root folder, so the rules run in the offline tests."""
import contextlib
import os
import re
import shutil
import tempfile
import zipfile

from ...logger import log_event

KEEP_FAILED = ("The file was downloaded, but a copy that the layer can keep reading could not be saved, so no layer was added "
               "(the temporary download is deleted after this step). Check that the project folder, or the QGIS profile folder for an unsaved "
               "project, can be written to and has free space.")


def kept_downloads_root():
    """The folder every kept download goes under. Asks QgsProject, so call it on the main thread (every caller here is a main-thread phase)."""
    try:
        from qgis.core import QgsApplication, QgsProject
    except ImportError:     # offline tests: no QGIS, so no project or profile folder exists
        return os.path.join(tempfile.gettempdir(), "cartogen_kept_downloads")
    try:
        home = QgsProject.instance().homePath()
        if home:
            return os.path.join(home, "data", "00_raw", "downloads")
        return os.path.join(QgsApplication.qgisSettingsDirPath(), "cartogen_ai", "data", "downloads")
    except Exception as exc:     # never decide the folder by crashing the import
        log_event("swallowed_exception", tag="Tools", tool="kept_downloads_root", error_class=type(exc).__name__, error=True)
        return os.path.join(os.path.expanduser("~"), "cartogen_ai", "data", "downloads")


def kept_outputs_root():
    """R04: where a tool's own output files go when the layer reads them: <project>/data/20_processed/cartogen for a saved project, else
    <QGIS profile>/cartogen_ai/data/outputs. Asks QgsProject, so call it on the main thread and hand the folder to any worker."""
    try:
        from qgis.core import QgsApplication, QgsProject
    except ImportError:
        return os.path.join(tempfile.gettempdir(), "cartogen_kept_outputs")
    try:
        home = QgsProject.instance().homePath()
        if home:
            return os.path.join(home, "data", "20_processed", "cartogen")
        return os.path.join(QgsApplication.qgisSettingsDirPath(), "cartogen_ai", "data", "outputs")
    except Exception as exc:
        log_event("swallowed_exception", tag="Tools", tool="kept_outputs_root", error_class=type(exc).__name__, error=True)
        return os.path.join(os.path.expanduser("~"), "cartogen_ai", "data", "outputs")


def new_output_file(suffix, prefix="out_", root=None):
    """A new empty file for a tool output under `root` (default kept_outputs_root()). Falls back to the system temporary folder only when the
    kept folder cannot be made, so a read-only project folder still gets its result (the result then says where it is: _paths.temp_location_note).
    Returns the path; the caller writes it."""
    folder = root or kept_outputs_root()
    try:
        os.makedirs(folder, exist_ok=True)
        fd, path = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=folder)
    except OSError as exc:
        log_event("kept_output_folder_unwritable", tag="Tools", error_class=type(exc).__name__, error=True)
        fd, path = tempfile.mkstemp(suffix=suffix, prefix=prefix)
    os.close(fd)
    return path


def new_output_folder(prefix="out_", root=None):
    """new_output_file for a tool that writes several files (Copernicus EMS products). Same fallback."""
    folder = root or kept_outputs_root()
    try:
        os.makedirs(folder, exist_ok=True)
        return tempfile.mkdtemp(prefix=prefix, dir=folder)
    except OSError as exc:
        log_event("kept_output_folder_unwritable", tag="Tools", error_class=type(exc).__name__, error=True)
        return tempfile.mkdtemp(prefix=prefix)


def safe_stem(name, fallback="download"):
    """`name` as one file-name stem: no separators, no '..', at most 60 characters. Pure.

    60, not the 80 of the old session copy: the copy now sits inside the project folder (data/00_raw/downloads/dl_xxxxxxxx/), and Windows refuses a
    path of 260 characters or more (see _paths.MAX_DEFAULT_PATH)."""
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name or "")).strip("._")
    stem = stem.replace("..", "_")
    return stem[:60] or fallback


def _new_folder(root):
    os.makedirs(root, exist_ok=True)
    return tempfile.mkdtemp(prefix="dl_", dir=root)


def keep_file(local_path, layer_name, root=None, ext=None):
    """Copy `local_path` into a new folder of its own under the kept root, named after the layer. (kept_path, None), or (None, reason).

    `ext` overrides the extension of the copy (a download saved without one still opens with the driver its URL named)."""
    try:
        if not local_path or not os.path.isfile(local_path):
            return None, "the downloaded file is missing"
        ext = ext if ext is not None else os.path.splitext(str(local_path))[1]
        folder = _new_folder(root or kept_downloads_root())
        target = os.path.join(folder, safe_stem(layer_name) + ext)
        shutil.copyfile(local_path, target)
        if os.path.getsize(target) != os.path.getsize(local_path):
            drop_kept(target)
            return None, "the copy came out a different size from the download"
        return target, None
    except (OSError, ValueError) as exc:
        log_event("download_keep_failed", tag="Tools", tool="keep_file", error_class=type(exc).__name__, error=True)
        # strerror, not str(exc): the message goes back to the model and must not carry the local path
        return None, f"{type(exc).__name__}: {getattr(exc, 'strerror', None) or 'copy failed'}"


def _vsizip_member(local_path, source):
    prefix = "/vsizip/" + str(local_path).replace("\\", "/")
    return source[len(prefix):].lstrip("/") if str(source).startswith(prefix) else ""


def keep_archive(local_path, source, layer_name, max_unpacked_bytes, root=None):
    """The source a layer made from a DOWNLOADED zip should read, kept under the kept root. (source, None), or (None, reason).

    `source` is the /vsizip/<download>/<member> string vector_tools.archive_source built. The archive is unpacked into a folder that stays and the
    layer reads the unpacked member. When unpacking would go past `max_unpacked_bytes`, or the member is not found after unpacking, the zip itself is
    kept instead and the layer reads /vsizip/<kept zip>/<member> (read-only, in place, as before), so no path ever points into the deleted download."""
    member = _vsizip_member(local_path, source)
    try:
        with zipfile.ZipFile(local_path) as archive:
            too_large = sum(i.file_size for i in archive.infolist()) > max_unpacked_bytes
            if member and not too_large:
                folder = _new_folder(root or kept_downloads_root())
                archive.extractall(folder)      # zipfile drops absolute and ".." parts of a member name, so nothing lands outside `folder`
                unpacked = os.path.join(folder, *member.split("/"))
                if os.path.isfile(unpacked):
                    return unpacked, None
                shutil.rmtree(folder, ignore_errors=True)
            if too_large:
                log_event("download_archive_too_large_to_unpack", tag="Tools", error=True)
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        log_event("download_keep_failed", tag="Tools", tool="keep_archive", error_class=type(exc).__name__, error=True)
        return None, f"the archive could not be read ({type(exc).__name__})"
    kept_zip, reason = keep_file(local_path, layer_name, root, ext=".zip")
    if kept_zip is None:
        return None, reason
    base = "/vsizip/" + kept_zip.replace("\\", "/")
    return (f"{base}/{member}" if member else base), None


def drop_kept(path):
    """Remove a kept copy (and its folder, once empty) when no layer could be made from it. Never raises."""
    if not path:
        return
    target = str(path)
    if target.startswith("/vsizip/"):
        target = target[len("/vsizip/"):]
        cut = target.lower().find(".zip")
        target = target[:cut + 4] if cut >= 0 else target
    with contextlib.suppress(OSError):
        if os.path.isfile(target):
            os.remove(target)
        folder = os.path.dirname(target)
        if os.path.basename(folder).startswith("dl_"):
            shutil.rmtree(folder, ignore_errors=True)


def reads_path(layer_source, path):
    """True when a layer's source string reads `path` (directly, through /vsizip/, or with a |layername= suffix). Pure.

    Used as the last check before a downloaded layer is returned: a layer that still reads the temporary download would lose its file the
    moment the caller deletes it, so the tool must fail instead of reporting success."""
    if not layer_source or not path:
        return False
    def norm(p):
        return os.path.normcase(os.path.normpath(str(p).replace("\\", "/")))

    source = str(layer_source).split("|", 1)[0]
    if source.startswith("/vsizip/"):
        source = source[len("/vsizip/"):]
        cut = source.lower().find(".zip")
        source = source[:cut + 4] if cut >= 0 else source
    return norm(source) == norm(path)
