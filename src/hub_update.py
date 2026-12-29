"""Stable GitHub releases for the installed app, independent of game components."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import Request, urlopen

from library import BASE, SANDBOX, running

REPO = "leftbygod/lethargia"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET = "Lethargia-Setup.exe"
LIMIT = 900 * 1024**2


def version(text):
    part = r"(?:0|[1-9]\d{0,5})"
    pattern = part + r"(?:\." + part + r"){2,3}"
    if not re.fullmatch(pattern, text, re.ASCII):
        raise ValueError("Invalid version")
    parts = tuple(map(int, text.split(".")))
    return parts if len(parts) == 4 else parts + (0,)


def installed():
    path = BASE / "version.txt"
    return path.read_text("ascii").strip() if path.is_file() else ""


def select(release, current):
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not tag.startswith("v"):
        return None
    if version(tag[1:]) <= version(current):
        return None
    [asset] = [a for a in release["assets"] if a["name"] == ASSET]
    url = f"https://github.com/{REPO}/releases/download/{tag}/{ASSET}"
    if (asset["browser_download_url"] != url or asset["state"] != "uploaded"
            or not 0 < asset["size"] <= LIMIT
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", asset["digest"] or "")):
        raise ValueError("Invalid installer metadata")
    return tag[1:], url, asset["size"], asset["digest"][7:]


def check():
    if SANDBOX or not installed():
        return None
    request = Request(API, headers={"User-Agent": "Lethargia-desktop", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=15) as result:
        return select(json.loads(result.read(2_000_000)), installed())


def download(update):
    _, url, size, digest = update
    folder = Path(tempfile.mkdtemp(prefix="Lethargia-"))
    path = folder / ASSET
    h = hashlib.sha256()
    with urlopen(url, timeout=45) as response, path.open("xb") as file:
        if not response.url.startswith("https://"):
            raise ValueError("Expected HTTPS")
        remaining = size
        while remaining:
            chunk = response.read(min(1024**2, remaining))
            if not chunk:
                raise ValueError("Incomplete download")
            file.write(chunk)
            h.update(chunk)
            remaining -= len(chunk)
        if response.read(1) or h.hexdigest() != digest:
            raise ValueError("Invalid SHA-256")
    return path


def launch(path, target):
    """Wait for the installer to acquire the running process before closing it."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pid = os.getpid()
    ready = kernel.CreateEventW(None, False, False, f"LethargiaUpdate-{pid}")
    if not ready:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        subprocess.Popen([str(path), "--update", str(BASE), str(pid), target], cwd=path.parent)
        if kernel.WaitForSingleObject(ready, 5000) != 0:
            raise TimeoutError("Installer did not start")
    finally:
        kernel.CloseHandle(ready)


def busy(window):
    return (window.jobs_busy() or window.validating() or window.updating or window.checking
            or running(0) or running(1) or not window.games.isEnabled())


def offer(window, update, dialog=None):
    from PySide6.QtWidgets import QMessageBox, QApplication
    from language import EN
    from flatui import WorkLocal

    target = update[0]

    def blocked():
        active = QApplication.activeModalWidget()
        return busy(window) or (active is not None and active is not dialog)

    if blocked() or not window.isVisible():
        window.hint.setText("Update postponed" if EN else "Обновление отложено")
        if dialog is not None and QApplication.activeModalWidget() is dialog:
            QMessageBox.information(dialog, f"Lethargia {target}", window.hint.text())
        return
    title = f"Lethargia {target}"
    message = ("Download and install the new version? Lethargia will restart."
               if EN else "Скачать и установить новую версию? Lethargia перезапустится.")
    automatic = not window.manual and window.prefs.get('autoInstall', False)
    parent = QApplication.activeModalWidget() or window
    if not automatic and QMessageBox.question(parent, title, message) != QMessageBox.Yes:
        return

    def finished(path):
        window.checking = False
        window.hint.clear()
        if isinstance(path, Exception):
            QMessageBox.warning(QApplication.activeModalWidget() or window, title, str(path))
        elif blocked():
            window.hint.setText("Update postponed" if EN else "Обновление отложено")
        else:
            try:
                launch(path, target)
                if dialog is not None and QApplication.activeModalWidget() is dialog:
                    dialog.reject()
                window.quitTray()
            except Exception as error:
                QMessageBox.warning(QApplication.activeModalWidget() or window, title, str(error))

    window.checking = True
    window.hint.setText(("Downloading " if EN else "Скачивание ") + title)
    window.hub_job = WorkLocal(lambda: download(update))
    window.hub_job.done.connect(finished)
    window.hub_job.start()
