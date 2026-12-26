"""
Dependency Verification Utility for Cartogen AI.
Checks availability of optional third-party Python packages and reports what's
missing. Installation is handled by the qpip plugin (see metadata.txt
plugin_dependencies + requirements.txt) or manually by the user -- this
module deliberately does not run pip itself. Running pip from inside a
plugin can overwrite global libraries, silently downgrade a dependency
another plugin relies on, or fail on permissions the user doesn't have; the
QGIS community's own guidance is to let installation fail gracefully with
clear instructions instead. See get_dependency_warning_message().
"""

import sys

REQUIRED_PACKAGES = {
    "pypdf": "pypdf",
    "docx": "python-docx",
    "openpyxl": "openpyxl",
    "pandas": "pandas",
    # ddgs is the current package (system_tools.py's search_web imports it first,
    # falling back to the old duckduckgo_search name) -- live-verified, 2026-09-18:
    # duckduckgo_search silently returns zero results for a real query even at its
    # own pinned floor version, while ddgs works immediately for the same query.
    # Tracked here by its real importable module name so the startup dependency
    # banner/install command names the package that actually works.
    "ddgs": "ddgs",
    "pdfplumber": "pdfplumber",
    "matplotlib": "matplotlib",
    "folium": "folium",
}

# ultralytics (SAM-family imagery extraction, see
# docs/archive/SAM_IMAGERY_EXTRACTION_SPEC.md) is deliberately NOT added to
# REQUIRED_PACKAGES above: it pulls in torch, a meaningfully heavier install
# (~200MB+ plus a model checkpoint on first use) than anything in that list,
# and most users never touch imagery extraction. Surfacing it in the
# always-shown startup banner (get_dependency_warning_message(), wired from
# ui/dock_widget.py) would nag everyone about a dependency only the tool
# that actually needs it should ask for. extract_features_from_imagery
# (agent/tools/imagery_extraction.py) checks for it inline, the same
# try/except ImportError pattern generate_chart already uses for
# matplotlib, so the request for it only appears at the moment it's
# actually needed.


def qgis_python(executable=None, prefix=None, exists=None):
    """The Python interpreter of this QGIS install, for an install command a person can paste (R37, task list phase 5; register A14, B7).

    Inside QGIS `sys.executable` is often QGIS itself (qgis-bin.exe on Windows, the QGIS app binary on macOS), so "qgis-bin.exe -m pip" did
    nothing useful. The interpreter is looked for next to the running Python (sys.prefix: python.exe on Windows, bin/python3 elsewhere);
    when none is found the command says plain "python" (Windows) or "python3". Pure apart from the file checks; arguments are for tests."""
    import os
    executable = executable if executable is not None else sys.executable
    prefix = prefix if prefix is not None else sys.prefix
    exists = exists or os.path.isfile
    windows = "\\" in str(executable) or str(executable).lower().endswith(".exe")
    name = os.path.basename(str(executable).replace("\\", "/")).lower()
    if name.startswith("python"):
        return executable
    if windows:
        candidates = [prefix + "\\python.exe", prefix + "\\python3.exe"]
    else:
        base = str(prefix).rstrip("/")
        candidates = [base + "/bin/python3", base + "/bin/python"]     # "/" joined by hand: os.path.join would use "\\" when this runs on Windows
    for path in candidates:
        if exists(path):
            return path
    return "python" if windows else "python3"


def verify_dependencies() -> dict:
    """Verifies presence of optional and required third-party Python packages."""
    status = {}
    missing = []

    for mod_name, pip_name in REQUIRED_PACKAGES.items():
        try:
            __import__(mod_name)
            status[pip_name] = True
        except ImportError:
            status[pip_name] = False
            missing.append(pip_name)

    return {
        "all_installed": len(missing) == 0,
        "status": status,
        "missing_packages": missing,
        "install_command": f"{qgis_python()} -m pip install {' '.join(missing)}" if missing else "",
    }


def where_to_run(platform=None):
    """V7 (task list phase 6, register A22): the place to run an install command on this platform. Windows has the OSGeo4W Shell; Linux and
    macOS have a terminal, and the command itself names QGIS's own Python (qgis_python). Pure."""
    platform = platform or sys.platform
    if platform.startswith("win"):
        return "the **OSGeo4W Shell** (Start menu, under QGIS)"
    if platform == "darwin":
        return "the **Terminal** app"
    return "a terminal"


def install_hint(packages, platform=None):
    """One line: where to run what, for `packages`. Pure apart from qgis_python's file checks."""
    return f"Run in {where_to_run(platform)}: `{qgis_python()} -m pip install {' '.join(packages)}`"


def get_dependency_warning_message(platform=None) -> str:
    """Generates user-friendly message instructions for missing packages.
    Graceful-failure by design (see module docstring) -- this plugin never
    runs pip itself.

    V3 (task list phase 6, register A18): the notice filled most of a narrow panel. It is now three short lines, and the panel shows it in a
    box that can be closed. V7: the steps fit the platform, with no OSGeo4W Shell on Linux or macOS and no Plugin Reloader (which most
    people do not have): restarting QGIS is what loads a new package."""
    info = verify_dependencies()
    if info["all_installed"]:
        return ""
    return (
        f"**Optional packages missing:** {', '.join(info['missing_packages'])} (documents, web search, charts and dashboards; the rest works).\n\n"
        "The **qpip** plugin installs them from requirements.txt. Without it: "
        f"{install_hint(info['missing_packages'], platform)[0].lower()}{install_hint(info['missing_packages'], platform)[1:]}\n\n"
        "Then restart QGIS."
    )
