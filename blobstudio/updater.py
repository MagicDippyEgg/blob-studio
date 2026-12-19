"""Built-in updates: find the newest GitHub release and install it the same way
Blob Studio was installed (Windows setup, AppImage, .run installer, .deb/.rpm).

Only GitHub is contacted, with no personal data: the request names the app
and its version, nothing else."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from . import __version__

REPO = "MagicDippyEgg/blob-studio"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases/latest"
HEADERS = {"User-Agent": f"BlobStudio/{__version__}", "Accept": "application/vnd.github+json"}


def parse_version(text):
    """'v1.2.3' -> (1, 2, 3); anything unreadable -> (0,)."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(p) for p in m.group(1).split(".")) if m else (0,)


def is_newer(latest, current=__version__):
    return parse_version(latest) > parse_version(current)


def latest_release(timeout=10):
    """{'version', 'notes', 'url', 'assets': {name: (url, size, sha256 or None)}}."""
    req = urllib.request.Request(API, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    assets = {}
    for a in d.get("assets", []):
        digest = a.get("digest") or ""
        assets[a["name"]] = (a["browser_download_url"], a.get("size", 0),
                             digest[7:] if digest.startswith("sha256:") else None)
    return {"version": d.get("tag_name", "").lstrip("v"), "notes": d.get("body") or "",
            "url": d.get("html_url") or RELEASES, "assets": assets}


# ---------- how was this copy installed? ----------

def install_kind():
    """One of: 'windows', 'appimage', 'run-user', 'run-system', 'deb', 'rpm',
    'source' (running from the code, e.g. run_linux.sh)."""
    if not getattr(sys, "frozen", False):
        return "source"
    if sys.platform.startswith("win"):
        return "windows"
    if os.environ.get("APPIMAGE"):
        return "appimage"
    here = os.path.dirname(os.path.realpath(sys.executable))
    if os.path.exists(os.path.join(here, "uninstall.sh")):  # made by the .run installer
        return "run-system" if here.startswith("/opt/") else "run-user"
    if shutil.which("dpkg") and subprocess.run(
            ["dpkg", "-S", sys.executable], capture_output=True).returncode == 0:
        return "deb"
    if shutil.which("rpm") and subprocess.run(
            ["rpm", "-qf", sys.executable], capture_output=True).returncode == 0:
        return "rpm"
    return "run-user"


ASSET_PATTERNS = {
    "windows": r"Windows-Setup\.exe$",
    "appimage": r"\.AppImage$",
    "run-user": r"Linux-Installer\.run$",
    "run-system": r"Linux-Installer\.run$",
    "deb": r"\.deb$",
    "rpm": r"\.rpm$",
}


def pick_asset(release, kind):
    """(name, url, size, sha256) of the download for this kind of install, or None."""
    pat = ASSET_PATTERNS.get(kind)
    for name, (url, size, sha) in (release["assets"].items() if pat else ()):
        if re.search(pat, name):
            return name, url, size, sha
    return None


# ---------- download ----------

class Cancelled(Exception):
    pass


def download(url, dest, size=0, sha256=None, progress=None):
    """Download to dest, calling progress(done, total) -> False to cancel.
    Checks the SHA-256 GitHub reports. Removes the file on any failure."""
    req = urllib.request.Request(url, headers={"User-Agent": HEADERS["User-Agent"]})
    h = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or size or 0)
            done = 0
            while chunk := r.read(1 << 16):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress and progress(done, total) is False:
                    raise Cancelled()
        if sha256 and h.hexdigest() != sha256.lower():
            raise ValueError("the download was damaged (checksum didn't match); try again")
    except BaseException:
        if os.path.exists(dest):
            os.remove(dest)
        raise
    return dest


def download_dir():
    d = os.path.join(tempfile.gettempdir(), "blob-studio-update")
    os.makedirs(d, exist_ok=True)
    return d


# ---------- install ----------

def _spawn(args, **kw):
    kw.setdefault("stdin", subprocess.DEVNULL)
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    if sys.platform.startswith("win"):
        kw["creationflags"] = 0x00000008 | 0x00000200  # detached, own process group
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(args, **kw)


def install(kind, path):
    """Start installing the downloaded file. Returns what the app should do next:
    'quit'  - the installer takes over (and restarts Blob Studio); quit now
    'restart' - the new version is in place; restart Blob Studio
    'opened' - the system's software installer was opened; the user finishes there."""
    if kind == "windows":
        # silent update in the same place and for the same users as before; the
        # setup closes this app, then starts the new version when done
        _spawn([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"])
        return "quit"
    if kind == "appimage":
        target = os.environ["APPIMAGE"]
        tmp = target + ".new"
        shutil.copyfile(path, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, target)  # the running copy keeps working until it exits
        os.remove(path)
        return "restart"
    if kind in ("run-user", "run-system"):
        os.chmod(path, 0o755)
        scope = "--user" if kind == "run-user" else "--system"
        cmd = [path, "--nox11", "--", scope, "--quiet"]
        if kind == "run-system" and os.geteuid() != 0:
            if not shutil.which("pkexec"):
                raise OSError("updating an install for everyone needs pkexec; "
                              f"run {path} yourself instead")
            cmd = ["pkexec"] + cmd
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise OSError((r.stderr or r.stdout or "the installer failed").strip()[-400:])
        return "restart"
    if kind in ("deb", "rpm"):
        _spawn(["xdg-open", path])
        return "opened"
    raise OSError(f"can't update this kind of install ({kind})")


def restart():
    """Start a fresh copy of Blob Studio (the caller then quits)."""
    if os.environ.get("APPIMAGE"):
        args = [os.environ["APPIMAGE"]]
    elif getattr(sys, "frozen", False):
        args = [sys.executable]
    else:
        args = [sys.executable, "-m", "blobstudio"]
    # the AppImage runtime sets these again for the new copy
    env = {k: v for k, v in os.environ.items()
           if k not in ("APPIMAGE", "APPDIR", "ARGV0", "OWD")}
    _spawn(args + sys.argv[1:], env=env)


# ---------- remembering choices ----------

class Prefs:
    """Small JSON file: automatic checks on/off, last check time, skipped version."""

    def __init__(self, path):
        self.path = path
        try:
            self.data = json.load(open(path))
        except (OSError, ValueError):
            self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        try:
            with open(self.path, "w") as f:
                json.dump(self.data, f, indent=2)
        except OSError:
            pass

    def due(self, hours=20):
        return (self.get("auto", True)
                and time.time() - self.get("last_check", 0) > hours * 3600)
