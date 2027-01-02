"""A file the plugin says it made is on disk, or the person is told it is not (v5 Haiku run of 2027-01-02, row C47A).

The run's reply said it had exported three atlas pages and named them (District_1.pdf, District_2.pdf, District_3.pdf); the step's own record listed
no files and none were anywhere on the computer. The older guard (response_guard.unbacked_action_claims) looks for an export tool that succeeded
somewhere in the conversation and for full paths the tool results never mention, so a bare file name after an earlier, real export passed.

Two checks, both deterministic and with no model call:
  1. check_result_files: a tool result that reports success and lists output files is looked at on disk. A listed file that is missing or empty turns
     the result into a failure that names it, so the model is told before it writes its reply.
  2. missing_named_files / apply_missing_files_banner: every file name in the final reply (with or without a folder) that is stated as made, not asked
     about or denied, is looked for on disk: at its own path, under the folders the tool results name, and under the project folder. A name found
     nowhere goes into a banner at the top of the reply.
Never raises."""
import os
import re

from ..logger import log_event

EXTENSIONS = ("gpkg", "shp", "tif", "tiff", "geojson", "json", "csv", "pdf", "png", "jpg", "jpeg", "svg", "qgz", "qgs", "xlsx", "kml", "kmz", "zip", "html", "md",
              "txt", "docx")
_EXT = r"\.(?:" + "|".join(EXTENSIONS) + r")\b"
# a Windows path (its folders may hold spaces), a POSIX path, or a bare file name
_NAME = re.compile(r"[A-Za-z]:[\\/][^\n\"'`<>|*?]*?" + _EXT + r"|/[^\s\"'`<>|*?]+?" + _EXT + r"|[\w\-()]+(?:\.[\w\-()]+)*?" + _EXT, re.IGNORECASE)
_ANY_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|/)[^\s\"'`<>|*?]+", re.IGNORECASE)
_NOT_A_CLAIM = re.compile(r"\b(?:not|no|never|cannot|can't|couldn't|didn't|wasn't|weren't|isn't|aren't|failed|missing|would|could|should|can|will|"
                          r"shall|may|might|if|want|like me|unless|instead of)\b|n't\b|\?", re.IGNORECASE)
_SENTENCE = re.compile(r"[^.!?\n]+(?:\.(?![ \n]|$)[^.!?\n]*)*[.!?]?")
OUTPUT_KEYS = ("output_path", "output_file", "output_files", "output_paths", "files", "written_files", "exported_files", "pdf_path", "image_path")
BANNER_MARK = "Not on disk"
MAX_SCAN = 4000               # files looked at under one folder, so a huge project folder cannot stall the reply
MAX_LISTED = 8


def _listed_outputs(result):
    """The output files a result lists, as given (strings only)."""
    out = []
    for key in OUTPUT_KEYS:
        value = result.get(key)
        values = value if isinstance(value, (list, tuple)) else [value]
        out += [v for v in values if isinstance(v, str) and v.strip()]
    return out


def missing_outputs(result, exists=os.path.isfile, size=os.path.getsize):
    """The output files a successful result lists that are not on disk or are empty. [] for anything else."""
    if not isinstance(result, dict) or result.get("success") is not True:
        return []
    missing = []
    for path in _listed_outputs(result):
        if os.path.isdir(path) or not os.path.splitext(path)[1]:
            continue                                   # a folder, or a name with no extension (a layer, a URI): not a file claim
        try:
            ok = exists(path) and size(path) > 0
        except OSError:
            ok = False
        if not ok:
            missing.append(path)
    return missing


def check_result_files(name, result):
    """`result` as a failure naming the missing files when it reports success for files that are not on disk; otherwise unchanged. In place."""
    try:
        missing = missing_outputs(result)
        if not missing:
            return result
        shown = ", ".join(missing[:MAX_LISTED]) + (f" and {len(missing) - MAX_LISTED} more" if len(missing) > MAX_LISTED else "")
        result["success"] = False
        result["error"] = (f"{name} reported success, but these files are not on disk (or are empty): {shown}. Tell the person plainly that they "
                           "were not written; do not say they were made.")
        result["missing_files"] = missing
        log_event("output_file_missing", tag="Agent", tool=name, count=len(missing), error=True)
    except (OSError, TypeError, ValueError, AttributeError) as e:
        log_event("swallowed_exception", tag="Agent", tool="check_result_files", error_class=type(e).__name__, error=True)
    return result


def named_files(text):
    """The file names the reply states as made: (name as written, sentence). A sentence that denies, asks or offers is left out."""
    found = []
    text = re.sub(r"\b[a-z][a-z0-9+.-]*://\S+", " ", str(text or ""), flags=re.IGNORECASE)      # a web address is not a file on this computer
    for sentence in _SENTENCE.findall(text):
        if _NOT_A_CLAIM.search(sentence):
            continue
        for m in _NAME.finditer(sentence):
            name = m.group(0).strip(" ()")
            if name and (name, sentence) not in found:
                found.append((name, sentence))
    return found


def _folders(evidence, project_home):
    folders = []
    for m in _ANY_PATH.finditer(evidence or ""):
        path = m.group(0).rstrip(".,;:)]}'\"")
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        if folder and os.path.isdir(folder) and folder not in folders:
            folders.append(folder)
    if project_home and os.path.isdir(project_home):
        folders.append(project_home)
    return folders


def _found_under(base, folders):
    low = base.lower()
    for folder in folders:
        seen = 0
        for root, _dirs, files in os.walk(folder):
            for f in files:
                seen += 1
                if f.lower() == low:
                    path = os.path.join(root, f)
                    if os.path.getsize(path) > 0:
                        return True
            if seen > MAX_SCAN:
                break
    return False


def missing_named_files(text, evidence="", project_home=""):
    """The file names stated as made in `text` that are on disk nowhere: not at their own path, not under a folder the evidence names, not under the
    project folder. Never raises."""
    try:
        folders = None
        missing = []
        for name, _sentence in named_files(text):
            if (os.path.isabs(name) or re.match(r"[A-Za-z]:[\\/]", name)) and os.path.isfile(name) and os.path.getsize(name) > 0:
                continue
            folders = folders if folders is not None else _folders(evidence, project_home)
            if _found_under(re.split(r"[\\/]", name)[-1], folders):
                continue
            if name not in missing:
                missing.append(name)
        return missing
    except (OSError, TypeError, ValueError, re.error) as e:
        log_event("swallowed_exception", tag="Agent", tool="missing_named_files", error_class=type(e).__name__, error=True)
        return []


def apply_missing_files_banner(final_text, evidence="", project_home=None):
    """`final_text` with a banner on top naming each file the reply states as made that is not on disk, or unchanged."""
    text = str(final_text or "")
    if not text or BANNER_MARK in text or text.startswith(("[Agent stopped]", "[API error]")):
        return final_text
    if project_home is None:
        project_home = ""
        try:
            from qgis.core import QgsProject
            project_home = QgsProject.instance().homePath() if QgsProject.instance().fileName() else ""
        except (ImportError, RuntimeError):
            project_home = ""
    missing = missing_named_files(text, evidence, project_home)
    if not missing:
        return final_text
    log_event("reply_names_missing_files", tag="Guard", count=len(missing))
    shown = ", ".join(missing[:MAX_LISTED]) + (f" and {len(missing) - MAX_LISTED} more" if len(missing) > MAX_LISTED else "")
    return (f"\u26a0\ufe0f **{BANNER_MARK}:** this reply names files that are not on this computer: {shown}. They were not written; "
            f"check the folder before relying on them.\n\n{text}")
