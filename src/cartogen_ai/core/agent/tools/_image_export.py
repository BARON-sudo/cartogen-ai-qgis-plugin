"""R33 (task list phase 5, register A15, B3, B4): image export of a print layout without the GDAL warning, and with the file checked.

QGIS writes a PNG or JPEG layout export, then opens it with GDAL in update mode to add georeferencing. The PNG and JPEG drivers cannot
update a file, so every export logged "ERROR 6: The PNG driver does not support update access to existing datasets." (Windows log in the
1.20.0 audit; reproduced in the QGIS 4.2.2 docker image on 2026-12-26). The image itself is fine, but the line reads as a failure. GDAL's
quiet handler is pushed for the export only, so the line is not written; a GeoTIFF export, which GDAL can update, is not affected. The file
is then checked: a missing or empty file is a failure even when the exporter said Success."""
import contextlib
import os

from ...logger import log_event

MIN_IMAGE_BYTES = 64          # smaller than any real PNG/JPEG header plus one row of pixels


@contextlib.contextmanager
def quiet_gdal():
    """GDAL errors and warnings are not written while this runs (the handler is restored after). Without osgeo it does nothing."""
    try:
        from osgeo import gdal
    except ImportError:
        yield
        return
    gdal.PushErrorHandler("CPLQuietErrorHandler")
    try:
        yield
    finally:
        gdal.PopErrorHandler()


def export_image(exporter, path, settings):
    """exporter.exportToImage(path, settings) with GDAL quiet. Returns (code, problem): problem is None, or the sentence to report when the
    exporter said Success but the file is missing or empty."""
    with quiet_gdal():
        code = exporter.exportToImage(path, settings)
    return code, file_problem(path)


def file_problem(path):
    """None when `path` exists and is at least MIN_IMAGE_BYTES long, else a sentence. Pure apart from the file check."""
    try:
        size = os.path.getsize(path)
    except OSError:
        log_event("layout_export_file", tag="Tools", status="missing")
        return "the exporter reported success, but no file was written"
    if size < MIN_IMAGE_BYTES:
        log_event("layout_export_file", tag="Tools", status="empty", count=size)
        return f"the exporter reported success, but the file is empty ({size} bytes)"
    return None
