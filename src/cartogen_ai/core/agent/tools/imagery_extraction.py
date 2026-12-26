"""
Imagery feature extraction via SAM-family segmentation (FastSAM), for
Cartogen AI. See docs/archive/SAM_IMAGERY_EXTRACTION_SPEC.md for the full design
rationale -- this module implements that spec's recommended defaults
(FastSAM only, hard reject over max_pixel_dimension, library's own default
checkpoint cache).

Deliberately isolated in its own module, not folded into raster_tools.py or
multimodal_remote_sensing.py: this is the only tool in the codebase needing
a real ML runtime (torch, via the `ultralytics` package) and a downloaded
model checkpoint rather than an API-key-only provider integration.
`ultralytics` is imported lazily, inside the tool function -- the same
guard pattern generate_chart already uses for matplotlib -- so a missing
optional dependency here can't break plugin startup or any other tool.

Class-agnostic by design: FastSAM finds object BOUNDARIES, not identities
-- it never returns "building" or "tree", only a polygon and a confidence
score. Labeling a result with a specific class the model didn't actually
determine would be a fabrication, exactly what agent/prompts.py rule 12
exists to prevent -- applied here to this codebase's own tool output, not
just the LLM's text.
"""

import os
import re
import tempfile
from ._layer_lookup import find_layer
from ._memory_layer import with_crs
from .registry import register_tool
from ... import net as _net
import contextlib
from ...logger import log_event
from ...net import build_request as _net_build_request
from ._layer_checks import require_valid_layer

try:
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer, QgsFeature, QgsField, QgsGeometry
    from qgis.PyQt.QtCore import QMetaType
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

_DEFAULT_MAX_PIXEL_DIMENSION = 2048


def _find_layer_by_name(name):
    if not QGIS_AVAILABLE:
        return None
    return find_layer(name, QgsProject.instance())   # R10: an ID wins; a name two layers share is refused


_URL = re.compile(r"https?://\S+")
_DOWNLOAD_HINTS = ("download", "http error", "416", "range not satisfiable", "urlopen", "connection", "timed out", "ssl")


def describe_model_failure(exc):
    """The error text for a failed FastSAM load or inference, with no URLs in it.

    rc15 hand test D06 (2026-10-06): the first run downloaded the FastSAM-s checkpoint, got HTTP 416 (Range Not Satisfiable,
    which is what a download resuming from a PARTIAL file earns), QGIS showed Not Responding for about a minute, and the chat
    printed the whole signed download URL. The exception text is kept for the log-free summary but every URL is removed from
    it, and a download failure says what to do. The download still happens on QGIS's main thread; that is not fixed here. Pure."""
    text = _URL.sub("<url removed>", str(exc) or type(exc).__name__)
    if any(h in text.lower() for h in _DOWNLOAD_HINTS):
        return ("The FastSAM model checkpoint (FastSAM-s.pt) could not be downloaded, so nothing was detected: "
                f"{text[:200]}. QGIS can stop responding while this download runs. An HTTP 416 usually means an earlier "
                "download left a partial FastSAM-s.pt behind: delete that file from the ultralytics weights folder (or from "
                "QGIS's working folder) and try again on a stable connection, or place a complete copy there yourself.")
    return f"FastSAM inference failed: {text[:300]}"


_CHECKPOINT_MIN_BYTES = 5 * 1024 * 1024

# R31 (task list phase 5, register A11): the checkpoint is a pickled PyTorch file, so loading a substituted one runs its code. Only a file of
# exactly this size and SHA-256 is accepted, wherever it came from (our download, ultralytics' own downloader, or a file already in the
# weights folder). Measured 2026-12-26 on FastSAM-s.pt from both the v8.3.0 and v8.2.0 releases of ultralytics/assets (identical files).
_CHECKPOINTS = {"FastSAM-s.pt": (23_851_578, "c9f78716a81c7aff0d608ccc73e1b82ab3aaad86005049f6a92106a0be6d0844")}  # pragma: allowlist secret (a public file checksum)
CHECKPOINT_MISMATCH = ("The FastSAM model file did not match the published checksum, so it was not used and was removed. Try again; if it "
                       "keeps happening, the download is being changed on its way to you.")


def checkpoint_matches(path, name):
    """True when `path` has the pinned size and SHA-256 for `name`. A name with no pinned value never matches (fail closed). Pure apart from
    reading the file."""
    import hashlib
    expected = _CHECKPOINTS.get(name)
    if expected is None or not os.path.isfile(path):
        return False
    size, digest = expected
    if os.path.getsize(path) != size:
        return False
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == digest


_CHECKPOINT_URLS = ("https://github.com/ultralytics/assets/releases/download/v8.3.0/{name}",
                    "https://github.com/ultralytics/assets/releases/download/v8.2.0/{name}")


def download_checkpoint(name, dest_dir, opener=None, urls=_CHECKPOINT_URLS, min_bytes=None):
    """Plain whole-file GET of the checkpoint into `dest_dir`, written to a temporary name and renamed only when complete. Returns the final
    path, or raises. rc18 hand test R3 (2026-10-06): ultralytics' own downloader failed with HTTP 416 ("Retry limit reached") after 357 s and
    deleting a partial file did not help, so the first attempt now bypasses it. No Range header is ever sent, so a 416 cannot happen, and a
    file smaller than `min_bytes` is never accepted. Written against the real asset (checked 2026-10-06: FastSAM-s.pt is 23,851,578 bytes at
    the v8.3.0 release; a plain GET returned it complete)."""
    min_bytes = _CHECKPOINT_MIN_BYTES if min_bytes is None else min_bytes
    os.makedirs(dest_dir, exist_ok=True)
    final = os.path.join(dest_dir, name)
    last = None
    for template in urls:
        tmp = final + ".partial"
        try:
            req = _net_build_request(template.format(name=name), headers={"User-Agent": "CartogenAI-QGIS"})
            with (opener or (lambda r, timeout: _net.urlopen(r, timeout=timeout, stream=True)))(req, timeout=60) as resp, open(tmp, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
            if os.path.getsize(tmp) < min_bytes:
                raise RuntimeError(f"download incomplete ({os.path.getsize(tmp)} bytes)")
            if name in _CHECKPOINTS and not checkpoint_matches(tmp, name):
                raise RuntimeError(CHECKPOINT_MISMATCH)        # R31: never renamed into the cache
            os.replace(tmp, final)
            return final
        except Exception as e:
            last = e
            with contextlib.suppress(OSError):
                if os.path.isfile(tmp):
                    os.remove(tmp)
    raise last or RuntimeError("download failed")


def ensure_checkpoint(name="FastSAM-s.pt"):
    """NETWORK PHASE (runs on the agent's background thread, never on QGIS's main thread): makes sure the model checkpoint is on disk.

    rc15 and rc17 hand tests: the first extraction downloaded the ~24 MB FastSAM checkpoint INSIDE the tool, on the main thread, so
    QGIS showed Not Responding for 43 s and then failed on HTTP 416. An HTTP 416 means a download resumed from a PARTIAL file, so a
    failed attempt deletes the partial checkpoint and tries once more from scratch. Returns {"success": True, "path": ...} or
    {"error": ...} with no URLs in the text. Needs `ultralytics`; without it the main phase reports the usual install message."""
    try:
        from ultralytics.utils import SETTINGS
        from ultralytics.utils.downloads import attempt_download_asset
    except ImportError:
        return {"success": True, "path": None, "note": "ultralytics not importable here; the main phase reports it"}
    last_error = None
    weights_dir = str(SETTINGS.get("weights_dir") or "")
    target = os.path.join(weights_dir, name) if weights_dir else None
    if target and os.path.isfile(target):
        if checkpoint_matches(target, name):
            return {"success": True, "path": target}
        with contextlib.suppress(OSError):
            os.remove(target)                    # R31: a cached file that is not the published one is never loaded
        log_event("checkpoint_rejected", tag="Tools", status="cached_mismatch")
    if weights_dir:
        try:
            return {"success": True, "path": download_checkpoint(name, weights_dir)}
        except Exception as e:
            last_error = e        # fall through to ultralytics' own downloader once, then report whichever error is more useful
    for _attempt in (1,) if last_error is not None else (1, 2):
        try:
            path = attempt_download_asset(name)
            if path and os.path.exists(str(path)):
                if checkpoint_matches(str(path), name):
                    return {"success": True, "path": str(path)}
                with contextlib.suppress(OSError):
                    os.remove(str(path))         # R31: ultralytics' own download is held to the same checksum
                return {"error": CHECKPOINT_MISMATCH}
            last_error = RuntimeError("download finished but the file is missing")
        except Exception as e:
            last_error = e
        # Only a PARTIAL file is deleted: an HTTP 416 / range error, or a file far smaller than the real checkpoint (~24 MB). A good
        # cached checkpoint is never removed because of an unrelated failure such as a dropped connection (code review).
        looks_partial = any(k in str(last_error).lower() for k in ("416", "range not satisfiable", "partial"))
        try:
            if target and os.path.isfile(target) and (looks_partial or os.path.getsize(target) < _CHECKPOINT_MIN_BYTES):
                os.remove(target)
            elif not looks_partial:
                break                    # not a partial-file problem, so a second identical attempt will not help
        except OSError:
            break
    return {"error": describe_model_failure(last_error or RuntimeError("download failed"))}


def _temp_path(suffix):
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    return path


def _pixel_to_map(px, py, geotransform):
    """Converts a pixel (column, row) coordinate to a real-world map
    coordinate using a GDAL 6-element geotransform (origin_x, pixel_w,
    rot_x, origin_y, rot_y, pixel_h). Pure arithmetic, no GDAL/QGIS objects
    needed -- kept as its own function so it's testable without a real
    raster (see docs/archive/SAM_IMAGERY_EXTRACTION_SPEC.md section 9's "can verify"
    list)."""
    origin_x, pixel_w, rot_x, origin_y, rot_y, pixel_h = geotransform
    map_x = origin_x + px * pixel_w + py * rot_x
    map_y = origin_y + px * rot_y + py * pixel_h
    return map_x, map_y


def _mask_pixel_count(mask, threshold=0.5):
    """Counts pixels above threshold in a 2D mask array -- works with numpy
    arrays (via a boolean-sum) or plain nested lists/tuples (pure Python
    fallback), so it's testable without requiring numpy in the test
    environment. Used to cheaply skip degenerate all-empty masks before the
    expensive polygonize step, not for the real-world area filter (that
    uses the polygon's actual geometry area in map units instead, which
    accounts for pixel size correctly -- pixel count alone does not)."""
    try:
        return int((mask > threshold).sum())
    except (AttributeError, TypeError):
        return sum(1 for row in mask for v in row if v > threshold)


def _scaled_geotransform(gt, scale_x, scale_y):
    """The geotransform of a mask whose pixels are `scale_x` x `scale_y` source pixels wide and tall. A source pixel (col, row) is
    (c * scale_x, r * scale_y) of the mask, so BOTH terms of each axis scale: gt1 and gt4 by scale_x, gt2 and gt5 by scale_y. The
    cross terms gt2/gt4 (rotation/shear) used to be left unscaled, which shifted and sheared the footprints of a rotated raster
    (audit A10). Pure."""
    return (gt[0], gt[1] * scale_x, gt[2] * scale_y, gt[3], gt[4] * scale_x, gt[5] * scale_y)


def _pixel_size(gt):
    """Length of one pixel's column vector, the simplification tolerance: abs(gt1) for a north-up grid, correct for a rotated one."""
    import math
    return math.hypot(gt[1], gt[4])


def _polygonize_mask(mask, geotransform, projection, srs):
    """Polygonize only the FOREGROUND of a 0/1 mask into an in-memory OGR layer; returns (layer, ogr_ds, mem_ds) (audit A01).

    gdal.Polygonize() with no mask band traces every connected region of equal value, background included: a 4x4 object in a
    10x10 mask came back as a 16-pixel and an 84-pixel polygon, and the 84-pixel background was reported as a detection. The mask
    band is therefore the mask itself (only non-zero pixels are eligible), and the pixel value is also written to field 0 so any
    zero-valued region that still slips through is dropped here."""
    from osgeo import gdal, ogr
    h, w = mask.shape
    mem_ds = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
    mem_ds.SetGeoTransform(geotransform)
    mem_ds.SetProjection(projection)
    band = mem_ds.GetRasterBand(1)
    band.WriteArray((mask > 0.5).astype("uint8"))
    ogr_ds = ogr.GetDriverByName("Memory").CreateDataSource("")
    ogr_layer = ogr_ds.CreateLayer("mask", srs=srs)
    ogr_layer.CreateField(ogr.FieldDefn("DN", ogr.OFTInteger))
    status = gdal.Polygonize(band, band, ogr_layer, 0)
    if status != 0:
        raise RuntimeError(f"gdal.Polygonize failed with status {status}")
    for feat in list(ogr_layer):
        if feat.GetField("DN") == 0:
            ogr_layer.DeleteFeature(feat.GetFID())
    return ogr_layer, ogr_ds, mem_ds       # the datasets must outlive the layer: the caller keeps all three


def _finalize_extracted_geometry(qgs_geom, pixel_size, min_area_m2, area_m2=None):
    """Simplifies a raw gdal.Polygonize-traced geometry (smooths the jagged pixel-grid
    "staircase" boundary by roughly one pixel width, Douglas-Peucker via
    QgsGeometry.simplify()), repairs it if simplification introduced a self-intersection
    (QgsGeometry.makeValid()), and applies the min_area_m2 filter -- extracted from
    extract_features_from_imagery's per-feature loop so this decision logic is directly
    unit-testable with a mocked QgsGeometry, without needing the GDAL/OGR/FastSAM
    pipeline around it (out of scope for this suite -- see this file's own test module
    docstring). Returns the finalized geometry, or None if it should be dropped
    (empty/invalid after repair, or below min_area_m2)."""
    if pixel_size > 0:
        qgs_geom = qgs_geom.simplify(pixel_size)
    if not qgs_geom.isGeosValid():
        qgs_geom = qgs_geom.makeValid()
    if qgs_geom is None or qgs_geom.isEmpty():
        return None
    # Audit F18 (#154): geometry.area() is planar, in the layer's CRS units (degrees squared for EPSG:4326, feet squared for
    # a US-foot CRS), so a "square metres" threshold was compared with the wrong unit. `area_m2` is a callable that measures
    # in square metres on the ellipsoid; without one (unit tests) the planar area is used.
    if min_area_m2 is not None:
        area = area_m2(qgs_geom) if area_m2 is not None else qgs_geom.area()
        if area < min_area_m2:
            return None
    return qgs_geom


def _checked_raster(raster_layer, confidence_threshold, max_pixel_dimension):
    """(layer, error): the named raster layer, or a sentence when it is missing, not a raster, the confidence is outside 0-1, or the raster is
    larger than `max_pixel_dimension` on a side (clip to a smaller area first)."""
    layer = _find_layer_by_name(raster_layer)
    if layer is None:
        return None, f"Layer '{raster_layer}' not found"
    if not isinstance(layer, QgsRasterLayer):
        return None, f"'{raster_layer}' is not a raster layer."
    if not (0 <= confidence_threshold <= 1):
        return None, "confidence_threshold must be between 0 and 1."
    width, height = layer.width(), layer.height()
    if width > max_pixel_dimension or height > max_pixel_dimension:
        return None, (f"Raster is {width}x{height}px, exceeding the {max_pixel_dimension}px cap. "
                      "Clip to a smaller area of interest first rather than processing the full extent.")
    return layer, None


def _export_png(ds, png_path):
    """Writes the raster as an 8-bit PNG the model can read; None on success, else a sentence.

    FastSAM expects a standard 8-bit visual image, not necessarily what the source raster's band count/bit depth already is (satellite/drone
    imagery is often >8-bit or has more than 3 bands) -- gdal.Translate handles the type/band-count conversion in one step, reusing GDAL's
    own conversion rather than hand-rolling one."""
    from osgeo import gdal
    try:
        band_list = [1, 2, 3] if ds.RasterCount >= 3 else [1, 1, 1]
        gdal.Translate(png_path, ds, format="PNG", outputType=gdal.GDT_Byte, bandList=band_list, scaleParams=[[]])
    except Exception as e:
        return f"Failed to prepare imagery for the model: {e}"
    if not os.path.exists(png_path):
        return "Failed to export the raster to an image the model can read."
    return None


@register_tool(
    "extract_features_from_imagery",
    "Extract object boundary polygons from a loaded raster using a class-agnostic segmentation "
    "model (FastSAM) -- for a specific image the user actually has (a fresh drone/satellite photo, "
    "a scanned map), NOT for pre-vetted baseline data (use fetch_building_footprints for that "
    "instead, which is faster and free but can lag real conditions by months). Runs entirely "
    "locally/offline once the model is downloaded -- no cloud vision API call, matching this "
    "plugin's offline-first posture. IMPORTANT: this tool is class-agnostic -- it finds object "
    "BOUNDARIES, never object IDENTITIES. Never describe a result polygon as a specific class "
    "('this is a building') unless the user's own request already established that framing for "
    "the whole image; state plainly that these are detected boundaries with a confidence score, "
    "not classified objects. Requires the raster's pixel dimensions to be at most "
    "max_pixel_dimension -- clip to a smaller area of interest first for a large image rather than "
    "expecting this tool to silently downsample it for you. Requires the optional `ultralytics` "
    "package (installs a real ML runtime plus a ~150MB+ model checkpoint on first use) -- install "
    "via qpip if prompted, or manually in the OSGeo4W Shell.",
    {
        "type": "object",
        "properties": {
            "raster_layer": {"type": "string", "description": "An already-loaded raster layer to extract features from."},
            "output_layer_name": {"type": "string", "description": "Name for the resulting polygon layer. Defaults to '{raster_layer}_extracted_features'."},
            "min_area_m2": {"type": "number", "description": "Optional: drop detected features smaller than this real-world area (square meters) -- SAM-family 'segment everything' mode reliably produces noise-scale false positives worth filtering out."},
            "confidence_threshold": {"type": "number", "description": "Minimum model confidence (0-1) to keep a detected feature. Defaults to 0.4."},
            "max_pixel_dimension": {"type": "integer", "description": "Hard cap on the raster's width/height in pixels. Defaults to 2048 -- larger rasters are rejected with an error asking you to clip first, rather than silently downsampled."},
        },
        "required": ["raster_layer"],
    },
)
def extract_features_from_imagery(raster_layer, output_layer_name=None, min_area_m2=None,
                                   confidence_threshold=0.4, max_pixel_dimension=_DEFAULT_MAX_PIXEL_DIMENSION,
                                   model_path=None):
    if not QGIS_AVAILABLE:
        return {"error": "QGIS not available"}

    layer, input_error = _checked_raster(raster_layer, confidence_threshold, max_pixel_dimension)
    if input_error:
        return {"error": input_error}
    width, height = layer.width(), layer.height()

    try:
        from ultralytics import FastSAM
    except ImportError:
        return {
            "error": "The 'ultralytics' package is required for imagery feature extraction "
                     "(installs a real ML runtime plus a model checkpoint on first use). Install it "
                     "with QGIS fully closed, not while it's running: this dependency group shares "
                     "jinja2/markupsafe with folium (already installed for generate_html_dashboard), "
                     "and Windows can't replace a .pyd file QGIS already has loaded -- installing while "
                     "QGIS is open can fail with 'PermissionError: [WinError 5] Access is denied' on a "
                     "locked file (confirmed in real use, see docs/archive/SAM_IMAGERY_EXTRACTION_SPEC.md). Close "
                     "QGIS completely, then install via qpip on next launch or in the OSGeo4W Shell: "
                     "python -m pip install -r requirements-imagery.txt (in the plugin folder) or python -m pip install ultralytics -- then reopen QGIS."
        }

    try:
        from osgeo import gdal, osr
    except ImportError:
        return {"error": "GDAL Python bindings (osgeo) not available in this environment."}

    source_path = layer.source()
    ds = gdal.Open(source_path)
    if ds is None:
        return {
            "error": f"GDAL could not open '{raster_layer}''s source directly ({source_path}) -- "
                     "this tool needs a real file-backed raster, not a virtual/streamed layer."
        }

    geotransform = ds.GetGeoTransform()
    projection = ds.GetProjection()

    # FastSAM expects a standard 8-bit visual image, not necessarily what
    # the source raster's band count/bit depth already is (satellite/drone
    # imagery is often >8-bit or has more than 3 bands) -- gdal.Translate
    # handles the type/band-count conversion in one step, reusing GDAL's
    # own conversion rather than hand-rolling one.
    if not (model_path and checkpoint_matches(model_path, "FastSAM-s.pt")):
        # R31: never let ultralytics fetch or load a checkpoint that was not checked (the network phase hands over a checked path).
        return {"error": CHECKPOINT_MISMATCH if model_path else "The FastSAM model file is not ready; run the extraction again to download it."}
    png_path = _temp_path(".png")
    export_error = _export_png(ds, png_path)
    if export_error:
        return {"error": export_error}

    def _infer():
        # No QGIS objects in here (audit A14): CPU inference on a PNG file can take minutes, so it runs off the GUI thread.
        model = FastSAM(model_path or "FastSAM-s.pt")
        results = model(png_path, device="cpu", retina_masks=True, conf=confidence_threshold, verbose=False)
        if not results or results[0].masks is None:
            return None
        boxes = results[0].boxes
        masks = results[0].masks.data.cpu().numpy()
        return masks, (boxes.conf.cpu().numpy() if boxes is not None else [1.0] * len(masks))

    try:
        from ... import _background_processing as _bg
        inferred = _bg.run_callable(_infer, label="Feature extraction (model)")
    except _bg.AnalysisCancelledError as e:
        return {"error": f"Stopped: {e}", "cancelled": True}
    except Exception as e:
        return {"error": describe_model_failure(e)}
    finally:
        with contextlib.suppress(OSError):
            os.remove(png_path)

    if inferred is None:
        return {"success": True, "feature_count": 0, "message": "No features detected."}
    masks, confidences = inferred

    out_name = output_layer_name or f"{raster_layer}_extracted_features"
    crs = layer.crs().authid()
    from qgis.core import QgsDistanceArea
    distance_area = QgsDistanceArea()
    distance_area.setSourceCrs(layer.crs(), QgsProject.instance().transformContext())
    project_ellipsoid = QgsProject.instance().ellipsoid()
    distance_area.setEllipsoid(project_ellipsoid if project_ellipsoid and project_ellipsoid != "NONE" else "WGS84")
    out_layer = with_crs(QgsVectorLayer(f"Polygon?crs={crs}", out_name, "memory"), layer.crs())
    require_valid_layer(out_layer)
    provider = out_layer.dataProvider()
    provider.addAttributes([QgsField("confidence", QMetaType.Type.Double)])
    out_layer.updateFields()

    srs = osr.SpatialReference()
    srs.ImportFromWkt(projection)

    def _trace_all():
        """Pure GDAL/OGR + numpy (no QGIS objects), so it can run off the GUI thread: [(confidence, pixel_size, [wkt, ...])]."""
        traced = []
        for mask, raw_conf in zip(masks, confidences, strict=False):
            conf = float(raw_conf)
            if conf < confidence_threshold or _mask_pixel_count(mask) == 0:
                continue
            mask_h, mask_w = mask.shape
            # FastSAM's mask resolution may differ from the source raster's own pixel grid (retina_masks=True keeps it close,
            # but not guaranteed identical), so the mask gets its own geotransform: the full affine, see _scaled_geotransform
            # (audit A10).
            mask_geotransform = _scaled_geotransform(geotransform, width / mask_w, height / mask_h)
            ogr_layer, _ogr_ds, _mem_ds = _polygonize_mask(mask, mask_geotransform, projection, srs)
            wkts = []
            for ogr_feat in ogr_layer:
                geom = ogr_feat.GetGeometryRef()
                if geom is not None and not geom.IsEmpty():
                    wkts.append(geom.ExportToWkt())
            traced.append((conf, _pixel_size(mask_geotransform), wkts))
        return traced

    try:
        traced_masks = _bg.run_callable(_trace_all, label="Feature extraction (outlines)")
    except _bg.AnalysisCancelledError as e:
        return {"error": f"Stopped: {e}", "cancelled": True}

    # gdal.Polygonize traces the raw pixel grid, so every boundary is a jagged "staircase" of right angles at the mask's own
    # pixel resolution -- not a real cartographic edge. Simplifying by roughly one pixel width (Douglas-Peucker via
    # QgsGeometry.simplify()) smooths that staircase without losing real shape detail beyond what the source imagery's own
    # resolution could show anyway. QgsGeometry work stays on the GUI thread.
    new_features = []
    for conf, pixel_size, wkts in traced_masks:
        for wkt in wkts:
            qgs_geom = QgsGeometry.fromWkt(wkt)
            qgs_geom = _finalize_extracted_geometry(qgs_geom, pixel_size, min_area_m2, distance_area.measureArea)
            if qgs_geom is None:
                continue
            new_feat = QgsFeature(out_layer.fields())
            new_feat.setGeometry(qgs_geom)
            new_feat.setAttributes([conf])
            new_features.append(new_feat)

    provider.addFeatures(new_features)
    out_layer.updateExtents()
    QgsProject.instance().addMapLayer(out_layer)
    from .humanitarian_style import style_detected_features
    style_detected_features(out_layer)      # HX1b: confidence bands (best effort)

    return {
        "success": True,
        "layer_name": out_name,
        "feature_count": len(new_features),
        "raw_mask_count": len(masks),
        "confidence_threshold": confidence_threshold,
        "note": (
            "Boundaries only, not classified -- state plainly that these are detected object "
            "boundaries with a confidence score, not identified object types, unless the user's "
            "own request already framed what they're looking for."
        ),
    }
