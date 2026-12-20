"""Silences GDAL's error printout for one block of code.

Why: QgsLayoutExporter.exportToImage writes the PNG/JPEG with Qt, then opens the file with GDAL in update mode to add georeferencing. GDAL's PNG
and JPEG drivers cannot update a file, so every image export prints "ERROR 6: The PNG driver does not support update access to existing
datasets." to the console and the QGIS log, although the export succeeds and the file is complete (reproduced in the QGIS 4.2.2 image,
2026-12-20: result Success with and without metadata and world file; the rc22 Haiku run on Windows took the line for a failure in the CS1 and
CS2 crisis scenarios). The block is kept as small as one export call, so no other GDAL error is hidden. A leaf module: no plugin imports."""
import contextlib


@contextlib.contextmanager
def quiet_gdal_errors():
    """GDAL errors raised inside the block are not printed. Does nothing where osgeo is missing (the unit tests run without it)."""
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
