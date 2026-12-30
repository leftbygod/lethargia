"""Download retention for both libraries. Only explicit, successful installs are eligible."""
from widgets import *
from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEnginePage
from language import tr_msg
from flatui import Tick
import recovery

EXTENSIONS = ('.zip', '.rar', '.7z', '.pak')
POLICIES = ('keep', 'delete', 'removed')


def files(folder):
    result = []
    for path in folder.iterdir():
        if path.suffix.lower() not in EXTENSIONS:
            continue
        try:
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and not info.st_file_attributes & 1024:
                result.append((path, info))
        except OSError:
            continue
    return sorted(result, key=lambda item: -item[1].st_mtime_ns)


def identity(path, folder):
    if path.parent != folder or path.suffix.lower() not in EXTENSIONS:
        return None
    safe(path, folder)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def finish(path, folder, original, policy):
    if not original or policy not in ('delete', 'removed'):
        return
    root, _ = recovery.roots(None)
    if root != folder or identity(path, root) != original:
        raise ValueError(tr_msg('Загрузка изменилась. Файл сохранён.'))
    if policy == 'removed':
        recovery.batch(path, [path], None, False)
    else:
        path.unlink()


def move_existing(owner, parent, folder):
    try:
        recovery.idle(owner)
        dialog = QDialog(parent)
        dialog.setWindowTitle(tr_msg('Перенести загрузки в «Удалённые моды»'))
        dialog.resize(560, 400)
        layout = stack(dialog, 18, 12)
        label(layout, tr_msg('Выбери файлы для переноса'), 'h2')
        items = QListWidget()
        layout.addWidget(items)
        choices = []
        for path, info in files(folder):
            stamp = identity(path, folder)
            if not stamp:
                continue
            item = QListWidgetItem(tr_msg('{name}   ·   {size:.1f} MB', name=path.name, size=info.st_size / 1e6))
            item.setCheckState(Qt.Unchecked)
            items.addItem(item)
            choices.append((item, path, stamp))
        actions = row(layout)
        actions.addStretch()
        btn(actions, tr_msg('Отмена'), dialog.reject)
        move = btn(actions, tr_msg('Перенести выбранные'), dialog.accept, 'go')
        move.setEnabled(False)
        items.itemChanged.connect(lambda _: move.setEnabled(any(i.checkState() == Qt.Checked for i, _, _ in choices)))
        if not dialog.exec():
            return
        recovery.idle(owner)
        chosen = [(p, stamp) for i, p, stamp in choices if i.checkState() == Qt.Checked]
        if not chosen:
            return
        if recovery.roots(None)[0] != folder or any(identity(p, folder) != stamp for p, stamp in chosen):
            raise ValueError(tr_msg('Файл изменился. Обнови загрузки.'))
        paths = [p for p, _ in chosen]
        recovery.batch(paths[0], paths, None, False)
        owner.listfiles()
        notify_saved(parent, tr_msg('Перенесено в «Удалённые моды»'))
    except (OSError, ValueError) as error:
        alarm(parent, error)


def options(owner, folder):
    dialog = QDialog(owner)
    dialog.setWindowTitle(tr_msg('Настройки загрузок'))
    dialog.setFixedWidth(540)
    layout = stack(dialog, 16, 8)
    layout.setContentsMargins(16, 10, 16, 14)
    label(layout, tr_msg('После успешной установки из «Загрузок» в любой из игр'), 'dim').setFixedHeight(24)
    choices = QButtonGroup(dialog)
    selected = owner.prefs.get('downloadPolicy', 'keep')
    if selected not in POLICIES:
        selected = 'keep'
    days = owner.prefs.get('backupDays', 90)
    for policy, caption, detail in (
        ('keep', tr_msg('Никогда не удалять'),
         tr_msg('Файл останется в «Загрузках».')),
        ('delete', tr_msg('Удалять навсегда'),
         tr_msg('Сразу удалить файл без резервной копии.')),
        ('removed', tr_msg('Переносить в «Удалённые моды»'),
         tr_msg('Восстановление в «Настройки → Удалённые моды». Через {days} дней хаб предложит удалить копию с твоего согласия.', days=days)),
    ):
        card = panel(layout, 'downloadOption', 10, 2)
        option = Tick(caption)
        option.setObjectName(policy)
        option.setCursor(Qt.PointingHandCursor)
        option.setStyleSheet('font-weight: 700; font-size: 15px;')
        option.setChecked(selected == policy)
        choices.addButton(option)
        card.addWidget(option)
        note = label(card, detail, 'dim', True)
        note.setIndent(28)
        note.setStyleSheet('font-size: 13px;')
        frame = card.parentWidget()
        frame.setCursor(Qt.PointingHandCursor)
        frame.mousePressEvent = lambda event, option=option: option.click() if event.button()==Qt.LeftButton else None
        def highlight(checked, frame=frame):
            color = '#829cd5' if checked else '#3a3b42'
            background = '#242c3b' if checked else '#1c1e22'
            frame.setStyleSheet(f'QFrame#downloadOption {{background:{background}; border:1px solid {color}; border-radius:8px;}}')
        option.toggled.connect(highlight)
        highlight(option.isChecked())
    actions = row(layout)
    existing = btn(actions, tr_msg('Перенести скачанные…'),
                   lambda: move_existing(owner, dialog, folder), 'quiet')
    existing.setEnabled(bool(files(folder)) and not owner.jobs_busy())
    actions.addStretch()
    btn(actions, tr_msg('Отмена'), dialog.reject)
    btn(actions, tr_msg('Сохранить'), dialog.accept, 'go')
    dialog.adjustSize()
    if dialog.exec():
        updated = dict(owner.prefs, downloadPolicy=choices.checkedButton().objectName())
        try:
            dump(BASE / 'user.json', updated)
        except OSError as error:
            return alarm(owner, error)
        owner.prefs.update(updated)
        notify_saved(owner, tr_msg('Настройки сохранены'))

State = QWebEngineDownloadRequest.DownloadState


def reason(request):
    # WebEngine can abort on interruptReasonString() for a resumable network error.
    code = request.interruptReason().name
    return tr_msg({
        "38": "Соединение прервано",
        "ServerForbidden": "Сервер отклонил запрос",
        "ServerUnauthorized": "Нужна авторизация",
        "ServerBadContent": "Файл недоступен",
        "FileNoSpace": "Недостаточно места на диске",
        "FileAccessDenied": "Нет доступа к файлу",
        "NetworkDisconnected": "Соединение прервано",
        "NetworkTimeout": "Время ожидания истекло",
    }.get(code, "Ошибка загрузки")) + " (" + code + ")"


def volume(size):
    if size < 0:
        return "?"
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.1f} {unit}"
        size /= 1024


def publish(path, folder, name, received, total):
    """Expose the archive only after WebEngine has closed the complete file."""
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_file_attributes & 1024
            or received <= 0 or info.st_size != received or (total >= 0 and total != received)):
        raise ValueError(tr_msg("Неполная загрузка"))
    destination = folder / name
    try:
        return path.rename(destination)
    except FileExistsError:
        return path.rename(folder / (uuid.uuid4().hex[:8] + "-" + name))


class Transfers(QDialog):
    def __init__(self, owner, folder):
        super().__init__(owner, Qt.Tool)
        self.owner = owner
        self.folder = folder
        self.setWindowTitle(tr_msg("Загрузки"))
        self.resize(480, 246)
        layout = stack(self, 12, 10)
        label(layout, tr_msg("Можешь закрыть окно. Загрузки продолжатся. "
                             "Во вкладке «Загрузки» нажми «Показать загрузки», чтобы открыть окно снова."), "dim", True)
        self.rows = area(layout)
        self.rows.addStretch()
        self.retries = {}
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)

    def refresh(self):
        for transfer in list(self.owner.jobs.values()):
            transfer.refresh()
        if not self.owner.jobs:
            self.timer.stop()

    def start(self, request, name, game, target, origin):
        transfer = Transfer(self, name, game, target, origin)
        self.rows.insertWidget(0, transfer)
        self.showNormal()
        self.raise_()
        transfer.accept(request)

    def retry(self, request):
        transfer = self.retries.pop(request.page(), None)
        if transfer is None:
            return False
        transfer.accept(request)
        return True


class Transfer(QFrame):
    def __init__(self, window, name, game, target, origin):
        super().__init__()
        self.window = window
        self.name = name
        self.game = game
        self.target = target
        self.origin = origin
        self.request = None
        self.retry_page = None
        self.profile = None
        self.cancelled = False
        self.setObjectName("disabledCard")
        layout = stack(self, 12, 8)
        title = label(layout, GAME[game] + "  /  " + shorten(name, 350), "strong")
        title.setToolTip(name)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(7)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet(
            "QProgressBar { border:0; background:#303238; border-radius:3px; }"
            "QProgressBar::chunk { background:#a5b8ee; border-radius:3px; }")
        layout.addWidget(self.progress)
        self.status = label(layout, "", "dim", True)
        actions = row(layout)
        self.pause = btn(actions, tr_msg("Продолжить"), self.toggle)
        self.pause.setMinimumWidth(self.pause.sizeHint().width())
        self.stop = btn(actions, tr_msg("Отмена"), self.cancel)
        self.again = btn(actions, tr_msg("Повторить"), self.retry)
        actions.addStretch()
        self.dismiss = btn(actions, tr_msg("Убрать из списка"), self.deleteLater, "quiet")
        self.dismiss.setToolTip(tr_msg("Убрать запись из окна загрузок. Файл останется на диске."))
        for button in (self.pause, self.stop, self.again, self.dismiss):
            button.setAutoDefault(False)

    def accept(self, request):
        self.cancelled = False
        if self.retry_page is None:
            page = request.page()
            self.profile = page.profile() if page else None
            self.url = request.url()
        try:
            self.stage = P(tempfile.mkdtemp(prefix=".lethargia-", dir=self.window.folder))
        except OSError as error:
            request.cancel()
            self.release_page()
            self.terminal(str(error), True)
            return
        request.setDownloadDirectory(str(self.stage))
        # Leave WebEngine's filename intact so Chromium can restart interrupted transfers.
        self.filename = request.downloadFileName()
        if (not self.filename or P(self.filename).name != self.filename
                or os.path.isreserved(self.filename) or ":" in self.filename):
            request.cancel()
            self.release_page()
            self.stage.rmdir()
            self.terminal(tr_msg("Повтори загрузку с сайта"), True)
            return
        self.request = request
        self.window.owner.jobs[request] = self
        request.isFinishedChanged.connect(self.finished)
        request.stateChanged.connect(self.changed)
        request.isPausedChanged.connect(self.changed)
        self.pause.show()
        self.stop.show()
        self.dismiss.hide()
        self.again.hide()
        self.sample = (time.monotonic(), 0)
        self.speed = 0
        if not self.window.timer.isActive():
            self.window.timer.start()
        request.accept()
        self.refresh()

    def changed(self):
        if self.request:
            self.sample = (time.monotonic(), self.request.receivedBytes())
            self.speed = 0
            self.refresh()

    def refresh(self):
        request = self.request
        if not request:
            return
        received, total = request.receivedBytes(), request.totalBytes()
        now = time.monotonic()
        last, previous = self.sample
        if now - last >= .45:
            self.speed = max(0, received - previous) / (now - last)
            self.sample = now, received
        interrupted = request.state() == State.DownloadInterrupted
        paused = request.isPaused()
        self.progress.setRange(0, 1000 if total > 0 else 0)
        if total > 0:
            self.progress.setValue(min(1000, received * 1000 // total))
        self.pause.setText(tr_msg("Продолжить" if paused else "Пауза"))
        self.pause.setEnabled(not interrupted and not self.cancelled)
        self.again.setVisible(interrupted and not self.cancelled)
        if self.cancelled:
            state = tr_msg("Отмена")
        elif interrupted:
            state = tr_msg("Загрузка прервана: {reason}", reason=reason(request))
        elif paused:
            state = tr_msg("На паузе")
        else:
            state = tr_msg("Скачивание")
        speed = 0 if paused or interrupted or self.cancelled else self.speed
        percent = f"{self.progress.value() // 10}%  ·  " if total > 0 else ""
        self.status.setText(f"{percent}{volume(received)} / {volume(total)}  ·  {volume(speed)}/s  ·  {state}")

    def toggle(self):
        if not self.request:
            return
        if self.request.isPaused():
            self.request.resume()
        else:
            self.request.pause()

    def cancel(self):
        self.cancelled = True
        if self.request:
            self.request.cancel()
        elif self.retry_page:
            self.window.retries.pop(self.retry_page, None)
            self.release_page()
            self.terminal(tr_msg("Отменено"), True)

    def retry(self):
        if self.request:
            self.request.resume()
            return
        self.again.setEnabled(False)
        self.dismiss.hide()
        self.status.setText(tr_msg("Скачивание"))
        if not self.profile or self.url.scheme() not in ("http", "https"):
            self.terminal(tr_msg("Повтори загрузку с сайта"), True)
            return
        # The server may override the suggested name or redirect the URL.
        page = QWebEnginePage(self.profile, self.window)
        self.retry_page = page
        self.stop.show()
        self.window.retries[page] = self
        page.download(self.url, self.name)
        QTimer.singleShot(15000, partial(self.retry_timeout, page))

    def retry_timeout(self, page):
        if self.window.retries.pop(page, None):
            self.release_page()
            self.terminal(tr_msg("Повтори загрузку с сайта"), True)

    def release_page(self):
        if self.retry_page:
            self.retry_page.deleteLater()
            self.retry_page = None

    def terminal(self, state, retry):
        self.pause.hide()
        self.stop.hide()
        self.dismiss.show()
        self.again.setVisible(retry)
        self.again.setEnabled(True)
        self.progress.setRange(0, 1000)
        if retry:
            self.progress.setValue(0)
        self.status.setText(state)

    def finished(self):
        request = self.request
        if not request or not request.isFinished():
            return
        owner = self.window.owner
        self.request = None
        owner.jobs.pop(request)
        path = self.stage / self.filename
        destination = None
        cancelled = self.cancelled or request.state() == State.DownloadCancelled
        try:
            if cancelled:
                state = tr_msg("Отменено")
            elif request.state() != State.DownloadCompleted:
                state = tr_msg("Загрузка прервана: {reason}", reason=reason(request))
            else:
                destination = publish(path, self.window.folder, self.name,
                                      request.receivedBytes(), request.totalBytes())
                self.progress.setValue(1000)
                state = tr_msg("Загружено") + "  ·  100%  ·  " + volume(request.receivedBytes())
        except (ValueError, OSError) as error:
            state = str(error)
        finally:
            request.deleteLater()
            self.release_page()
            # This private directory belongs to just this request.
            shutil.rmtree(self.stage, ignore_errors=True)
        self.terminal(state, destination is None)
        if destination and not owner.exiting:
            owner.unpackmod(destination, *self.target, self.game, self.origin)
        if owner.page == 3 and not owner.exiting:
            owner.listfiles()
