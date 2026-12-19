"""
Automated packaging and release script for Cartogen AI.
Zips plugin assets for deployment and upload to QGIS Plugin Repository.
"""

import fnmatch
import os
import re
import shutil
import zipfile

PLUGIN_NAME = "cartogen_ai"

# The single top-level folder inside the release zip -- and therefore the name
# of the directory QGIS installs the plugin into.
#
# This used to be derived from the build directory's own name, via
#   os.path.relpath(abs_path, os.path.dirname(script_dir))
# which made the installed plugin folder depend on whatever the checkout
# happened to be called. Confirmed live: v1.4.3 was built from a scratch
# directory and shipped with a top-level folder "_tmp_v143_build", so QGIS
# installed it as a SECOND, separately-named plugin sitting alongside the
# existing install instead of replacing it. Two copies of the
# same plugin then load in one session, each inserting its own src/ onto
# sys.path, and whichever loads first wins the cartogen_ai namespace for both.
#
# MUST be a valid Python identifier (letters, digits, underscores, not starting with a digit):
# plugins.qgis.org rejects any other top-level name (2026-10-10: the old "cartogen-ai" was refused),
# and QGIS imports the folder by this name. MUST NOT be exactly "cartogen_ai": the plugins directory
# is on sys.path, so a folder with that name is a REGULAR package (it has __init__.py) that contains
# no core/ -- it would beat the PEP-420 namespace package under src/ at any sys.path position and
# produce "No module named 'cartogen_ai.core'". See __init__.py's _bootstrap_namespace().
# Upgrade note: an install made from a release before rc25 lives in a folder named "cartogen-ai";
# the new folder installs beside it, so users must remove the old one (README, Installation).
PACKAGE_DIR = "cartogen_ai_plugin"

if PACKAGE_DIR == "cartogen_ai":
    raise SystemExit(
        "PACKAGE_DIR must not be 'cartogen_ai': an importable folder of that "
        "name in the plugins directory shadows the cartogen_ai namespace "
        "package under src/ and breaks every cartogen_ai.core import."
    )
EXCLUDE_DIRS = {
    ".git", ".github", "__pycache__", ".pytest_cache", "tests", ".idea", ".vscode", ".claude",
    "dist", "brain", "scratch", "work", "outputs",
    # Tool caches. A build from a working checkout shipped .ruff_cache/ and src/cartogen_ai_core.egg-info/ (21 junk files) in the
    # rc17 zip rebuilt by hand on 2026-10-06; a clean CI checkout has neither, so the published zips were not affected.
    ".ruff_cache", ".mypy_cache",
    # Sample data for the live-test runbook (rasters, GeoPackage, QGIS project, Word and PDF tables). The QGIS plugin directory says "don't
    # include binaries", the files do nothing inside an installed plugin, and the runbook (docs/RELEASE_LIVE_TEST_SCENARIOS.md) copies them
    # from the repository checkout, not from the installed plugin.
    "release_smoke_assets",
    # setuptools output: a stale second copy of the plugin (build/lib/cartogen_ai) rode into the 2026-10-03 audited zip.
    "build",
    # Brand assets (guidelines HTML, SVG lockups) have no function inside an
    # installed plugin.
    "branding",
    # service/ is the standalone hosted-gateway/monetization prototype --
    # not part of the QGIS plugin. Also matters for correctness, not just
    # scope: it contains
    # node_modules/, whose .bin/ entries are Windows reparse points that
    # zipfile.write() can fail to os.stat() (WinError 1920), aborting the
    # whole build -- confirmed live, this exclusion is what fixed it.
    "service",
    # Scratch holding area for content moved out of the old root-level
    # agent/ui/cartogen_ai.py locations during the namespace-package
    # restructure (see docs/BUG_TRACKER.md BUG-2026-08-21-6). Not part of
    # the published package.
    "_legacy_stubs",
    # Standalone web-dashboard prototype (Phase 0/1) for the planned
    # Professional-tier Cloud Connect Gateway -- not part of the QGIS plugin,
    # same category as service/ above. Confirmed live on 2026-08-26: without
    # this exclusion the release zip pulled in web-platform/phase-1's
    # node_modules/ wholesale (2400+ files), ballooning a ~600KB plugin
    # package to over 10MB with code that can't even run inside QGIS.
    "web-platform",
    # Marker directory for files awaiting manual deletion once this sandbox's
    # FUSE-mount unlink restriction allows it (see docs/BUG_TRACKER.md's
    # rm/mv finding) -- by definition nothing here belongs in a release.
    "_to_delete",
    # graphify (installed 2026-09-20, .claude/skills/graphify/) writes its
    # generated knowledge graph here -- graph.json/graph.html/GRAPH_REPORT.md
    # plus intermediates, several MB, fully regenerable via `graphify update .`
    # and gitignored for the same reason. A dev-tool artifact, not plugin code;
    # without this exclusion it would ship inside the actual QGIS plugin zip.
    "graphify-out",
}
# Directory names excluded ONLY at the plugin root, not wherever they occur --
# unlike EXCLUDE_DIRS above, these bare names ("agent", "ui") also legitimately
# exist deeper in the tree now (src/cartogen_ai/core/agent/, .../ui/, the real
# code after the namespace-package restructure -- see
# docs/archive/MULTITIER_REPO_ARCHITECTURE_SPEC.md). A plain EXCLUDE_DIRS entry would
# match by bare name at every depth and silently drop the real code from the
# release zip. These two are leftover "MOVED" stub directories at the plugin
# root only (can't be deleted -- see their own file contents for why).
# tools/ at the repo ROOT holds build-time dev scripts (tools/derive_task_io.py
# regenerates the task register's derived fields); it has no caller inside an
# installed plugin. It MUST be root-only, not an EXCLUDE_DIRS entry: there is a
# real src/cartogen_ai/core/agent/tools/ package holding every registered tool,
# and a bare-name exclusion drops all 19 of those modules from the release zip,
# shipping a plugin whose agent has nothing to call. Verified: adding "tools" to
# EXCLUDE_DIRS took the zip from 63 source files to 44.
# site/ is the documentation-site generator, theme and authored pages (GitHub Pages); like tools/ it has no caller inside an installed
# plugin. Root-only for the same reason as tools/ above.
EXCLUDE_ROOT_ONLY_DIRS = {"agent", "ui", "tools", "site"}
# The only top-level folders an installed plugin carries. Added 2026-12-17 after the rc19 review found a tracked folder literally named
# "--help" (26 smoke fixtures, written when `make_full_smoke_fixtures.py --help` took the flag as an output directory) in every candidate
# zip since it was committed (5019496): the exclusion lists above only name what is known to be unwanted, so a new stray folder shipped
# silently. This is the inverse check: anything else at the root is an error, so a stray folder fails the build instead of shipping.
ALLOWED_ROOT_DIRS = {"src", "docs", "i18n"}
# Binary documents and data. Their only users in this repository are tests and the runbook, which read them from the checkout.
EXCLUDE_EXTS = {".pyc", ".zip", ".tmp", ".docx", ".pdf", ".tif", ".tiff", ".gpkg", ".qgz"}
# Internal dev docs/scripts/config that have no purpose inside an installed QGIS
# plugin and shouldn't ship in the release package.
#
# IMPLEMENTATION_TASK_LIST.md, LICENSE_AUDIT.md, CARTOGEN_AI_PRD.md, and
# CARTOGEN_AI_FEATURE_LIST.md used to be listed here -- they lived at the repo
# root before the 2026-09-12 repo-organization pass moved them into
# docs/archive/. A prior comment claimed the move "didn't require a functional
# change" because this set matches by basename regardless of directory -- that
# was wrong, and it was a real, shipped bug: docs/archive/ is not an excluded
# directory and its other ~29 files ship normally in the release zip, but these
# 4 basenames kept matching there too, so they silently vanished from
# cartogen_ai_v1.8.2.zip while their sibling DOCUMENTATION.md (never listed
# here) shipped fine. Caught live by unzip -l against the built zip. Removed
# from this set so all 5 moved docs ship consistently with the rest of
# docs/archive/.
EXCLUDE_FILES = {
    "pytest.ini", "plugin_upload.py",
    # A git WORKTREE has a .git FILE (a pointer to a path on the builder's machine), not a directory, so the ".git" directory
    # exclusion above does not catch it; it must never ship.
    ".git",
    # Hidden repository files. The QGIS plugin directory's guidance is that a package carries none, they do nothing inside an installed
    # plugin, and a rejected upload costs a round trip. (.gitkeep only holds empty folders open in git; the live-test runbook tells the
    # tester to create outputs/, screenshots/ and logs/ when they are missing.)
    ".gitattributes", ".gitignore", ".gitkeep",
    "API open router.txt", "CLAUDE.md",
    # Leftover stub from consolidating this repo out of the old dual-tree
    # setup -- see the file's own docstring. Not git-tracked; safe to delete
    # by hand, kept excluded here defensively in case it's still present.
    "build_cartogen_ai.py",
    # Leftover stub from the namespace-package restructure -- this filename
    # collided with the cartogen_ai.core namespace package (see
    # docs/BUG_TRACKER.md BUG-2026-08-21-6). Real content now at
    # plugin_main.py, which is NOT excluded and ships normally.
    "cartogen_ai.py",
    # QGIS runtime sqlite database created during live testing sessions
    "symbology-style.db",
}
# Name PATTERNS (fnmatch, not exact match) for stray files that land at the repo
# root and must never ship, even when the dev environment couldn't clean them up
# before packaging -- confirmed live on 2026-08-21: a sandbox whose file-deletion
# was blocked left 6 scratch_test_*.csv/.docx/.pdf files (written by
# tests/test_reporting_tools.py's cleanup-on-teardown, which normally os.remove()s
# them) and a leftover .git_commit_msg.txt (a git -F scratch file) sitting in the
# repo root, and the v1.2.34 zip built that day silently included all 7 of them
# because EXCLUDE_FILES only does exact matches and neither of these was ever
# expected to exist at build time. The packaging step must defend against this
# itself -- it can't assume the working tree is always clean when it runs.
# _delete_probe.py is a 5-byte scratch file containing the literal word
# "test" -- left over from probing this sandbox's FUSE unlink restriction.
# Nothing imports it and it is not valid Python, so it fails any
# import-everything sweep (including pyqgis4-checker on upload). Caught by
# importing all 59 modules against real QGIS bindings: 58 OK, this one
# NameError: name 'test' is not defined. Excluded from the package;
# delete the file itself when the mount allows it.
# *.bak-YYYYmmdd-HHMMSS files are backups this workflow writes before an
# in-place edit. They are the previous version of a shipped module, so
# packaging them would put two copies of the same file in the plugin --
# and the stale one would still be importable.
# _*.json / _*.html / _*.tgz: staging files this workflow writes into the repo
# root to hand a file across to the cloud sandbox (the mount is the only shared
# path). Confirmed live: _register_page.html and _reg_compact.json shipped in a
# build before this pattern existed. Nothing the plugin needs starts with an
# underscore at the repo root, so the pattern is safe to be broad.
# User-facing documentation is the only part of docs/ that ships. The rest (dated smoke reports, triage notes, scope studies, audits,
# trackers, the archive) is project history: 3+ MB of it did nothing inside an installed plugin, and it made the package look like a
# repository dump. Nothing at runtime reads docs/ (the in-plugin Help comes from core/release_notes.py). Everything under images/ ships
# because the README and the user guide embed those screenshots.
SHIPPED_DOCS = {"README.md", "USER_GUIDE.md", "TOOLS_REFERENCE.md", "HUMANITARIAN_TOOLS_CATALOGUE.md"}
SHIPPED_DOCS_DIRS = {"images"}


def is_hidden(name):
    """Dotfiles and dot-directories never ship (the plugin directory asks for none). A by-hand build from a working checkout once
    carried a 92 KB .coverage file that the enumerated lists above did not name, so this is a rule, not another list entry."""
    return name.startswith(".")


def docs_entry_ships(rel_path):
    """True when a path relative to the repository root is allowed to ship. Only paths under docs/ are restricted."""
    parts = rel_path.replace("\\", "/").split("/")
    if parts[0] != "docs" or len(parts) == 1:
        return True
    if len(parts) == 2:
        return parts[1] in SHIPPED_DOCS
    return parts[1] in SHIPPED_DOCS_DIRS


EXCLUDE_FILE_PATTERNS = ("scratch_test_*", ".git_commit_msg*", "_delete_probe.py",
                         "*.bak", "*.bak-*", "*.orig", "*.rej",
                         "_*.json", "_*.html", "_*.tgz", "_*.tar.gz",
                         "out_*.txt")


def get_plugin_version(script_dir):
    metadata_path = os.path.join(script_dir, "metadata.txt")
    if os.path.exists(metadata_path):
        with open(metadata_path, encoding="utf-8") as f:
            for line in f:
                match = re.match(r"^version\s*=\s*(.+)$", line.strip())
                if match:
                    return match.group(1).strip()
    return "0.1.0"


def check_metadata_parses(script_dir):
    """Refuses to package a metadata.txt that the QGIS plugin directory would reject.

    2026-10-10: plugins.qgis.org answered "Errors parsing cartogen-ai/metadata.txt. '%' must be followed by '%' or '('" because it reads the
    file with Python's ConfigParser (default interpolation) and an old changelog block said "25% keyword coverage". Desktop QGIS did not
    mind, so nothing caught it. Reading every value the same way here makes the build fail instead of the upload."""
    import configparser
    parser = configparser.ConfigParser()
    parser.read(os.path.join(script_dir, "metadata.txt"), encoding="utf-8")
    try:
        for _key, _value in parser["general"].items():
            pass
    except (configparser.Error, KeyError) as e:
        raise SystemExit(f"[Release] metadata.txt would be rejected by plugins.qgis.org: {e}\n"
                         "Write 'percent' instead of '%' (and check the [general] section).") from e


def package_plugin():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    version = get_plugin_version(script_dir)
    check_metadata_parses(script_dir)

    dist_dir = os.path.join(script_dir, "dist")
    os.makedirs(dist_dir, exist_ok=True)

    versioned_filename = os.path.join(dist_dir, f"{PLUGIN_NAME}_v{version}.zip")
    root_filename = os.path.join(script_dir, f"{PLUGIN_NAME}.zip")

    print(f"[Release] Packaging '{PLUGIN_NAME}' v{version} into {versioned_filename}...")

    with zipfile.ZipFile(versioned_filename, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(script_dir):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.endswith(".egg-info") and not is_hidden(d)]
            if root == script_dir:
                dirs[:] = [d for d in dirs if d not in EXCLUDE_ROOT_ONLY_DIRS]
                stray = sorted(d for d in dirs if d not in ALLOWED_ROOT_DIRS)
                if stray:
                    raise SystemExit(f"[Release] Unexpected top-level folder(s) would ship in the zip: {stray}. "
                                     "Remove them, add them to EXCLUDE_DIRS, or (only if the plugin needs them) to ALLOWED_ROOT_DIRS.")

            for file in files:
                if (
                    is_hidden(file)
                    or not docs_entry_ships(os.path.relpath(os.path.join(root, file), script_dir))
                    or file in EXCLUDE_FILES
                    or any(file.endswith(ext) for ext in EXCLUDE_EXTS)
                    or any(fnmatch.fnmatch(file, pat) for pat in EXCLUDE_FILE_PATTERNS)
                ):
                    continue

                abs_path = os.path.join(root, file)
                rel_path = os.path.join(
                    PACKAGE_DIR, os.path.relpath(abs_path, script_dir)
                )
                zipf.write(abs_path, rel_path)
                print(f"  + Added: {rel_path}")

    shutil.copyfile(versioned_filename, root_filename)

    print("\n[Release] Success!")
    print(f"  Versioned archive: {versioned_filename}")
    print(f"  Latest bundle:     {root_filename}")
    return versioned_filename


if __name__ == "__main__":
    package_plugin()
