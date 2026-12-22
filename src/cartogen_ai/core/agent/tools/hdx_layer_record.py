"""The record an HDX dataset leaves on a QGIS layer: the dataset facts worth keeping (title, publisher, licence as HDX lists it, dates, page) and
the writer that puts them in the layer's own QGIS metadata. A leaf module: load_hdx_resource (hdx_resource_tool) and fetch_hdx_admin_boundaries
(humanitarian_tools) both use it, and hdx_resource_tool already imports humanitarian_tools, so the shared code lives here (PLAN-110)."""
from .. import dataset_ranking
from ...logger import log_event


def dataset_facts(package):
    """The dataset-level facts worth keeping beside a layer: title, publisher, licence as HDX lists it (with the plain-words reading), dates, update frequency, source and caveats. Pure."""
    package = package if isinstance(package, dict) else {}
    _score, licence_label, licence_reading = dataset_ranking.licence_part(package)
    caveats = str(package.get("caveats") or "").strip()
    return {"title": package.get("title"), "name": package.get("name"), "organization": (package.get("organization") or {}).get("title"),
            "licence": licence_label, "licence_reading": licence_reading, "dataset_date": package.get("dataset_date"), "last_modified": package.get("last_modified"),
            "update_frequency": package.get("data_update_frequency"), "dataset_source": package.get("dataset_source"), "methodology": package.get("methodology"),
            "caveats": caveats[:600] + (" ..." if len(caveats) > 600 else "") if caveats else None, "archived": bool(package.get("archived")),
            "page_url": f"https://data.humdata.org/dataset/{package.get('name')}" if package.get("name") else None}


def write_layer_metadata(layer_name, facts, resource, retrieved):
    """Stores the dataset's licence, publisher and dates in the new layer's own QGIS metadata (Layer Properties > Information / Metadata), so they are visible where a person looks and saved
    with the project. MAIN THREAD. Returns True when written; never raises.

    rc21 PC run, row C30 (2026-12-18): 'no HDX licence on the layer'. The licence had only been kept in the plugin's own source-record property, which QGIS does not show anywhere, so a person (or
    a tester) who opened the layer's properties found nothing. The licence is written exactly as HDX lists it, with the plain-words reading beside it; it is not checked."""
    try:
        from qgis.core import QgsProject
        layers = QgsProject.instance().mapLayersByName(layer_name)
        if not layers:
            return False
        layer = layers[-1]
        meta = layer.metadata()
        meta.setTitle(str(facts.get("title") or facts.get("name") or layer_name))
        licence = str(facts.get("licence") or "licence not stated on HDX")
        meta.setLicenses([licence])
        rights = [f"Publisher: {facts['organization']}"] if facts.get("organization") else []
        if facts.get("licence_reading"):
            rights.append(str(facts["licence_reading"]))
        meta.setRights(rights)
        lines = [f"HDX dataset: {facts.get('title') or facts.get('name')}", f"Publisher: {facts.get('organization') or 'not stated'}", f"Licence as HDX lists it: {licence}",
                 f"File: {resource.get('name')} ({resource.get('format')})", f"Data last changed: {facts.get('last_modified') or 'not stated'}; dataset date: {facts.get('dataset_date') or 'not stated'}",
                 f"Retrieved: {retrieved}", f"Dataset page: {facts.get('page_url') or 'https://data.humdata.org'}"]
        if facts.get("caveats"):
            lines.append(f"Caveats: {facts['caveats']}")
        meta.setAbstract("\n".join(lines))
        layer.setMetadata(meta)
        return True
    except Exception as _exc:
        log_event("swallowed_exception", tag="Tools", tool="hdx_write_layer_metadata", error_class=type(_exc).__name__, error=True)
        return False
