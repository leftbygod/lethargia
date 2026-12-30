"""Stable GitHub releases for the installed app, independent of game components."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

from language import tr_msg
from library import BASE, SANDBOX, running

REPO = "leftbygod/lethargia"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET = "Lethargia-Setup.exe"
LIMIT = 900 * 1024**2


def version(text):
    part = r"(?:0|[1-9]\d{0,5})"
    pattern = part + r"(?:\." + part + r"){2,3}"
    if not re.fullmatch(pattern, text, re.ASCII):
        raise ValueError(tr_msg('Неверная версия'))
    parts = tuple(map(int, text.split(".")))
    return parts if len(parts) == 4 else parts + (0,)


def installed():
    path = BASE / "version.txt"
    return path.read_text("ascii").strip() if path.is_file() else ""


def channel():
    marker = BASE / "_internal/channel.txt"
    if not marker.exists() and not getattr(sys, "frozen", False):
        return "Stable"
    try:
        return marker.read_text("ascii").strip()
    except (OSError, UnicodeError):
        return ""


def select(release, current):
    if channel() != "Stable":
        return None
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
        raise ValueError(tr_msg('Неверные данные установщика'))
    return tag[1:], url, asset["size"], asset["digest"][7:]


def check():
    if SANDBOX or channel() != "Stable" or not installed():
        return None
    request = Request(API, headers={"User-Agent": "Lethargia-desktop", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=15) as result:
        return select(json.loads(result.read(2_000_000)), installed())


def download(update):
    if channel() != "Stable":
        raise PermissionError("Public updates require the Stable channel")
    _, url, size, digest = update
    folder = Path(tempfile.mkdtemp(prefix="Lethargia-"))
    path = folder / ASSET
    h = hashlib.sha256()
    with urlopen(url, timeout=45) as response, path.open("xb") as file:
        if not response.url.startswith("https://"):
            raise ValueError(tr_msg('Требуется HTTPS'))
        remaining = size
        while remaining:
            chunk = response.read(min(1024**2, remaining))
            if not chunk:
                raise ValueError(tr_msg('Загрузка не завершена'))
            file.write(chunk)
            h.update(chunk)
            remaining -= len(chunk)
        if response.read(1) or h.hexdigest() != digest:
            raise ValueError(tr_msg('Неверная контрольная сумма SHA-256'))
    return path


def launch(path, target):
    if channel() != "Stable":
        raise PermissionError("Public updates require the Stable channel")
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
            raise TimeoutError(tr_msg('Установщик не запустился'))
    finally:
        kernel.CloseHandle(ready)


def show_future_notice(window):
    """Only the in-app installer queues this letter. Acknowledgment survives upgrades."""
    pending = BASE / "future-notice.pending"
    acknowledged = BASE / "future-notice.read"
    if not pending.is_file() or acknowledged.is_file():
        return

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from widgets import QDialog, QMessageBox, area, btn, label, row, stack

    class Notice(QDialog):
        def reject(self):
            # Escape and window-close requests cannot acknowledge the letter.
            pass

        def acknowledge(self):
            try:
                pending.replace(acknowledged)
            except OSError:
                QMessageBox.warning(self, self.windowTitle(), tr_msg(
                    'Не удалось сохранить подтверждение. Проверь доступ к папке Lethargia и попробуй снова.'))
                return
            self.accept()

    dialog = Notice(window)
    dialog.header.x.hide()
    dialog.setWindowTitle('Lethargia')
    screen = window.screen().availableGeometry()
    dialog.resize(min(680, screen.width() - 32), min(550, screen.height() - 32))
    layout = stack(dialog, 22, 14)
    label(layout, tr_msg('О будущем Lethargia'), 'title', True)
    body = area(layout, 14)
    label(body, tr_msg(
        'После проблем с модерацией на GameBanana Lethargia там больше недоступна. '
        'Я прекращаю попытки распространять и публиковать проект на других площадках, кроме GitHub. '
        'Я продолжу поддерживать его в первую очередь для личного использования. '
        'Репозиторий на GitHub останется доступен.'), wrap=True)
    url = 'https://github.com/' + REPO
    link = btn(body, url, lambda: QDesktopServices.openUrl(QUrl(url)), 'quiet')
    link.setAutoDefault(False)
    label(body, tr_msg(
        'Lethargia разработана с помощью ИИ. '
        'Я не программист, хотя лично тестирую приложение перед выпуском обновлений. '
        'Я не могу гарантировать стабильную работу, отсутствие ошибок в коде или регулярные обновления.'), wrap=True)
    label(body, tr_msg(
        'Ты можешь и дальше пользоваться Lethargia. '
        'Однако если тебе нужно более надёжное решение на долгий срок, я бы рекомендовал присмотреться к другим проверенным менеджерам модов.'), wrap=True)
    label(body, tr_msg('Спасибо, что дал моему маленькому проекту шанс и доверился мне.'), wrap=True)
    label(body, '— leftbygod', 'strong')
    body.addStretch()
    actions = row(layout)
    actions.addStretch()
    confirm = btn(actions, tr_msg('Да, я ознакомился'), dialog.acknowledge, 'go')
    confirm.setAutoDefault(False)
    confirm.setDefault(False)
    dialog.exec()
    dialog.deleteLater()


def busy(window):
    return (window.exiting or window.jobs_busy() or window.validating() or window.updating or window.checking
            or running(0) or running(1) or not window.games.isEnabled())


def offer(window, update, dialog=None):
    from PySide6.QtWidgets import QMessageBox, QApplication
    from flatui import WorkLocal

    if channel() != "Stable":
        return
    target = update[0]

    def blocked():
        active = QApplication.activeModalWidget()
        return busy(window) or (active is not None and active is not dialog)

    if blocked() or not window.isVisible():
        window.hint.setText(tr_msg('Обновление отложено'))
        if dialog is not None and QApplication.activeModalWidget() is dialog:
            QMessageBox.information(dialog, f"Lethargia {target}", window.hint.text())
        return
    title = f"Lethargia {target}"
    message = tr_msg('Скачать и установить новую версию? Lethargia перезапустится.')
    automatic = not window.manual and window.prefs.get('autoInstall', False)
    parent = QApplication.activeModalWidget() or window
    if not automatic and QMessageBox.question(parent, title, message) != QMessageBox.Yes:
        return

    def finished(path):
        window.checking = False
        window.hint.clear()
        if window.exiting:
            return
        if isinstance(path, Exception):
            QMessageBox.warning(QApplication.activeModalWidget() or window, title, str(path))
        elif blocked():
            window.hint.setText(tr_msg('Обновление отложено'))
        else:
            try:
                launch(path, target)
                if dialog is not None and QApplication.activeModalWidget() is dialog:
                    dialog.reject()
                window.quitTray()
            except Exception as error:
                QMessageBox.warning(QApplication.activeModalWidget() or window, title, str(error))

    window.checking = True
    window.hint.setText(tr_msg('Скачивание {name}', name=title))
    window.hub_job = WorkLocal(lambda: download(update))
    window.hub_job.done.connect(finished)
    window.hub_job.start()
