"""The one-time grant, and the guard that keeps the agent inside it.

The owner runs `python tools/run_autopilot.py grant` once. That writes results/AUTOPILOT_CONSENT.json naming exactly what the agent may touch: the package (test) folder for reading and
writing, the installed QGIS for reading and starting, and the QGIS profile folder for the harness's own settings snapshot. The runner refuses to start without a current grant for THIS
package folder. Every file or program the model asks the harness for goes through PathGuard; the screen and keyboard are not covered by it (they are the point of computer use), which is
why the model is also told, in its prompt, what is off limits, and why fs_write refuses key-like text and transcripts are redacted (looks_like_secret).

Pure apart from reading the grant and resolving paths."""
import fnmatch
import json
import os
import time

CONSENT_NAME = "AUTOPILOT_CONSENT.json"
DEFAULT_TTL_S = 48 * 3600
# Names that are never readable or writable, even inside a granted root: secrets must not reach a model.
DENY_NAMES = ("*.pem", "*.key", "*.pfx", ".env", ".env.*", "id_rsa*", "id_ed25519*", "credentials*", "*.kdbx", "qgis-auth.db", "*secret*", "*api_key*", "*apikey*", "*token*")
DENY_DIRS = (".ssh", ".aws", ".gnupg", ".git")


class ConsentError(Exception):
    pass


def consent_path(package_dir):
    return os.path.join(os.path.abspath(package_dir), "results", CONSENT_NAME)


def make_grant(package_dir, qgis_dir, profile_dir="", ttl_s=DEFAULT_TTL_S, clock=time.time, granted_by="owner, command line, --yes"):
    """The grant as a dict. Pure."""
    return {"version": 1, "package": os.path.abspath(package_dir), "granted_at": clock(), "expires_at": clock() + ttl_s, "granted_by": granted_by,
            "read_write": [os.path.abspath(package_dir)], "read_only": [os.path.abspath(qgis_dir)] if qgis_dir else [], "settings_snapshot": [os.path.abspath(profile_dir)] if profile_dir else [],
            "may": ["use the screen, mouse and keyboard", "read and write files in the package folder", "start, stop and restart QGIS", "change Cartogen AI and QGIS project settings the cards name"],
            "may_not": ["read or type API keys or passwords", "touch files outside the package folder", "install software or change Windows settings", "open websites"]}


def write_grant(grant):
    path = consent_path(grant["package"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(grant, fh, indent=1)
    return path


def load_grant(package_dir, clock=time.time):
    """The current grant, or ConsentError saying exactly why there is none. Pure apart from the read."""
    path = consent_path(package_dir)
    try:
        with open(path, encoding="utf-8") as fh:
            grant = json.load(fh)
    except (OSError, ValueError) as e:
        raise ConsentError(f"no grant at {path} ({type(e).__name__}). Run: python tools/run_autopilot.py grant --package <folder> --yes") from e
    if os.path.normcase(os.path.abspath(grant.get("package", ""))) != os.path.normcase(os.path.abspath(package_dir)):
        raise ConsentError(f"the grant at {path} is for {grant.get('package')}, not this folder: the package was moved or copied. Grant again.")
    if grant.get("expires_at", 0) < clock():
        raise ConsentError("the grant has expired. Grant again (it is meant to be given once per run).")
    return grant


class PathGuard:
    """Decides whether the harness may read or write a path for the model."""

    def __init__(self, grant):
        self.rw = [os.path.realpath(p) for p in grant.get("read_write", [])]
        self.ro = [os.path.realpath(p) for p in grant.get("read_only", [])]

    @staticmethod
    def _inside(path, root):
        try:
            return os.path.commonpath([path, root]) == root
        except ValueError:                                  # another drive on Windows
            return False

    def check(self, path, write=False):
        """The resolved path, or PermissionError with the reason. Symlinks and .. are resolved first, so a link out of the folder does not get past."""
        real = os.path.realpath(path)
        parts = [p for p in real.replace("\\", "/").split("/") if p]
        if any(p.lower() in DENY_DIRS for p in parts):
            raise PermissionError(f"{path}: a protected folder")
        name = os.path.basename(real).lower()
        if any(fnmatch.fnmatch(name, pat) for pat in DENY_NAMES):
            raise PermissionError(f"{path}: looks like a key, token or password file; never opened for the agent")
        if any(self._inside(real, r) for r in self.rw):
            return real
        if not write and any(self._inside(real, r) for r in self.ro):
            return real
        raise PermissionError(f"{path}: outside the folders the owner granted ({'write' if write else 'read'})")


KEY_LIKE = ("sk-ant-", "AIza", "sk-or-", "ghp_", "github_pat_", "-----BEGIN", "AKIA")


def looks_like_secret(text):
    """True when text looks like a key. The tester is told never to handle one; this is the second lock (fs_write refuses it, saved transcripts are redacted). Pure."""
    return any(k in (text or "") for k in KEY_LIKE)
