from widgets import (BASE, EN, QApplication, QColor, QDesktopServices, QDialog,
                     QIcon, QPainter, QPen, QPixmap, QPointF, QPolygonF, QUrl,
                     Qt, QWidget, btn, dump, label, row, stack, tr_msg, notify_saved)
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtCore import QTimer, Signal, QRect
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QShortcut
import ctypes
import psutil
from PySide6.QtWidgets import QFileDialog, QLabel, QSizeGrip
from flatui import Tick, ResizeFrame
from pathlib import Path
from datetime import datetime
import json

URLS = ('https://wuwabase.com/en/tools/interactive-map/',
        'https://silverpalaceinteractivemap.space/')
HOSTS = ('wuwabase.com', 'silverpalaceinteractivemap.space')

# The map writes its progress to localStorage on each committed change.
# Observe only its own progress records, including changes with equal counts.
SP_WATCH = """
(() => {
    if (location.origin !== 'https://silverpalaceinteractivemap.space') return;
    const original = Storage.prototype.setItem;
    const notify = console.info.bind(console);
    Storage.prototype.setItem = function(key, value) {
        const result = original.apply(this, arguments);
        if (this === localStorage && (key === 'silv.atlas.release.1' || key === 'silv.atlas.1')) {
            notify('Lethargia:Silvernia:' + key + ':' + value);
        }
        return result;
    };
})()
"""

# Read the map's own export field. The short-lived dialog opens and closes
# in one event before repaint, leaving the site's marker data untouched.
WU_EXPORT = """
(() => {
    const open = document.querySelector('#map-panel [data-progress-open]');
    const dialog = document.querySelector('dialog[data-progress]');
    const field = dialog?.querySelector('textarea[data-progress-code]');
    if (!open || !field || !dialog || document.querySelector('dialog[open]')) return '';
    const active = document.activeElement;
    if (active?.matches('input, textarea, [contenteditable=true]')) return '';
    try {
        open.click();
        return dialog.open ? field.value.trim() : '';
    } finally {
        if (dialog.open) dialog.close();
        if (active && active !== document.body) active.focus({preventScroll:true});
    }
})()
"""

WU_MENU = """
(hidden => {
    const side = document.querySelector('aside#sidebar');
    const map = document.querySelector('#map-app');
    if (!side || !map || side.contains(map)) return false;
    let style = document.getElementById('lethargia-sidebar-style');
    if (!style) {
        style = document.createElement('style');
        style.id = 'lethargia-sidebar-style';
        document.head.append(style);
    }
    style.textContent = hidden ? 'aside#sidebar { display:none !important; } .shell { padding-left:0 !important; } .shell > main { width:100% !important; max-width:none !important; margin-left:0 !important; }' : '';
    window.dispatchEvent(new Event('resize'));
    return true;
})
"""


def map_icon():
    pix = QPixmap(96, 96)
    pix.fill(Qt.transparent)
    paint = QPainter(pix)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.setPen(QPen(QColor('#c1c2c9'), 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    points = [(10, 21), (35, 12), (61, 21), (86, 12), (86, 75),
              (61, 84), (35, 75), (10, 84)]
    paint.drawPolygon(QPolygonF([QPointF(*p) for p in points]))
    for x, y in ((35, 12), (61, 21)):
        paint.drawLine(x, y, x, y + 63)
    paint.end()
    return QIcon(pix)


class MapPage(QWebEnginePage):
    progress_written = Signal(str, str)

    def __init__(self, profile, view, game):
        super().__init__(profile, view)
        self.game = game
        if game == 1:
            script = QWebEngineScript()
            script.setName('Silvernia progress')
            script.setWorldId(QWebEngineScript.MainWorld)
            script.setInjectionPoint(QWebEngineScript.DocumentCreation)
            script.setRunsOnSubFrames(False)
            script.setSourceCode(SP_WATCH)
            self.scripts().insert(script)

    def javaScriptConsoleMessage(self, level, message, line, source):
        prefix = 'Lethargia:Silvernia:'
        if self.game == 1 and message.startswith(prefix) and self.url().host() == HOSTS[1]:
            key, _, raw = message[len(prefix):].partition(':')
            if key == 'silv.atlas.release.1':
                self.progress_written.emit('release', raw)
            elif key == 'silv.atlas.1':
                self.progress_written.emit('beta', raw)
            return
        super().javaScriptConsoleMessage(level, message, line, source)

    def acceptNavigationRequest(self, url, kind, main):
        if not main:
            return url.scheme() in ('https', 'data', 'blob', 'about')
        if url.scheme() != 'https':
            return False
        if url.host() == HOSTS[self.game] and not url.path().startswith('/api/auth/'):
            return True
        if kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            QDesktopServices.openUrl(url)
        return False

    def createWindow(self, kind):
        return self


def foreground_game():
    """Prefer the focused game when the library is set to the other title."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = user32.GetForegroundWindow()
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    if pid.value:
        try:
            name = psutil.Process(pid.value).name().lower()
            if name.startswith('client-win64-shipping'):
                return 0
            if name.startswith('silverpalaceclient'):
                return 1
        except psutil.Error:
            pass
    return None


class MapGrip(QSizeGrip):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#b6c1de' if self.underMouse() else '#78808f'), 1.3))
        for length in (4, 8, 12):
            painter.drawLine(15 - length, 15, 15, 15 - length)
        painter.end()


class MapOverlay(ResizeFrame, QDialog):
    def __init__(self, owner):
        super().__init__(None, Qt.Tool | Qt.WindowStaysOnTopHint)
        self.owner = owner
        self.setWindowTitle('Game map' if EN else 'Карта игры')
        self.setMinimumSize(720, 400)
        self.header.setCursor(Qt.SizeAllCursor)
        self.header.setToolTip('Drag to move' if EN else 'Перетащи окно за заголовок')
        self.shortcut = QLabel('Alt + Shift + K', self.header)
        self.shortcut.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shortcut.setStyleSheet('color:#dbe4ff;background:#303643;border:1px solid #495269;'
                                    'border-radius:6px;padding:3px 10px;font-weight:600;')
        self.shortcut.adjustSize()
        self.layout_box = stack(self, 0, 0)
        self.grip = MapGrip(self)
        self.grip.setToolTip('Resize' if EN else 'Изменить размер')
        self.grip.setFixedSize(18, 18)
        self.escape = QShortcut(QKeySequence('Esc'), self, activated=self.hide)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.shortcut.move(self.header.width() - self.shortcut.width() - 54,
                           (self.header.height() - self.shortcut.height()) // 2)
        self.grip.move(self.width() - self.grip.width() - 1, self.height() - self.grip.height() - 1)

    def restore_position(self):
        saved = self.owner.prefs.get('mapOverlayGeometry')
        if isinstance(saved, list) and len(saved) == 4 and all(type(v) is int and abs(v) < 100000 for v in saved):
            rect = QRect(*saved)
            if (rect.width() >= self.minimumWidth() and rect.height() >= self.minimumHeight()
                    and any(s.availableGeometry().contains(rect) for s in QGuiApplication.screens())):
                self.setGeometry(rect)
                return
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        width = min(1500, int(area.width() * .88))
        height = min(1020, int(area.height() * .9))
        self.setGeometry(area.x() + (area.width()-width)//2,
                         area.y() + (area.height()-height)//2, width, height)

    def toggle(self):
        if QApplication.activeModalWidget():
            return
        if self.isVisible():
            self.hide()
            return
        game = foreground_game()
        if game is None:
            game = self.owner.game
        self.restore_position()
        self.owner.overlay.hide()
        self.owner.place_map(self.layout_box, game)
        self.grip.raise_()
        self.show()
        self.raise_()
        self.activateWindow()

    def hideEvent(self, event):
        super().hideEvent(event)
        geometry = list(self.geometry().getRect())
        if self.owner.prefs.get('mapOverlayGeometry') != geometry:
            self.owner.prefs['mapOverlayGeometry'] = geometry
            dump(BASE / 'user.json', self.owner.prefs)
        if self.owner.page == 6 and self.owner.isVisible():
            self.owner.place_map(self.owner.map_slot, self.owner.game)


class Maps(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.views = {}
        self.profile = QWebEngineProfile('maps', self)
        self.profile.setPersistentStoragePath(str(BASE / 'Browser/maps'))
        self.profile.setCachePath(str(BASE / 'Browser/map-cache'))
        self.profile.setHttpCacheMaximumSize(128 * 1024**2)
        self.profile.downloadRequested.connect(self.download_backup)
        self.hidden = bool(owner.prefs.get('wuHideSidebar', True))
        self.last_count = None
        self.saved_at_count = None
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.check_progress)
        layout = stack(self, 12, 8)
        controls = row(layout)
        self.caption = label(controls, '', 'strong', False, 1)
        self.shortcut_hint = label(controls, owner.map_tip, 'dim')
        self.shortcut_hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.shortcut_hint.setMinimumWidth(self.shortcut_hint.sizeHint().width())
        controls.addSpacing(8)
        self.ready = False
        self.export_pending = False
        self.export_timeout = QTimer(self)
        self.export_timeout.setSingleShot(True)
        self.export_timeout.timeout.connect(self.export_failed)
        self.panel_button = btn(controls, '', self.toggle_sidebar)
        self.panel_button.setToolTip('WUWABASE navigation' if EN else 'Навигация WUWABASE')
        self.update_panel_button()
        self.progress = btn(controls, 'Progress code' if EN else 'Код прогресса', self.backup)
        self.autosave = Tick('Autosave' if EN else 'Автосохранение')
        self.autosave.setCursor(Qt.PointingHandCursor)
        self.autosave.setFixedHeight(32)
        self.autosave.setChecked(owner.prefs.get('spAutosave', True))
        self.autosave.setToolTip(str(BASE / 'Exports'))
        self.autosave.toggled.connect(self.toggle_autosave)
        controls.addWidget(self.autosave)
        self.last_saved = {}
        self.export_button = btn(controls, 'Export' if EN else 'Экспорт', self.export_sp)
        self.import_button = btn(controls, 'Import' if EN else 'Импорт', self.import_sp)
        btn(controls, tr_msg('Обновить'), lambda: self.views[self.current].reload())
        btn(controls, tr_msg('Браузер'), self.external)
        self.status = label(layout, '', 'dim', True)
        self.status.hide()
        self.layout_box = layout

    def show_game(self, game):
        self.current = game
        for view in self.views.values():
            view.hide()
        self.caption.setText('WUWABASE' if not game else 'Silver Palace Interactive Map')
        self.panel_button.setVisible(not game)
        self.progress.setVisible(game == 0)
        self.autosave.setVisible(game == 1)
        self.export_button.setVisible(game == 1)
        self.import_button.setVisible(game == 1)
        self.status.hide()
        if game not in self.views:
            view = QWebEngineView(self)
            view.setPage(MapPage(self.profile, view, game))
            if game == 1:
                view.loadStarted.connect(self.sp_loading)
                view.page().progress_written.connect(self.save_progress)
            view.loadFinished.connect(lambda ok: self.failed(game, ok))
            self.layout_box.addWidget(view, 1)
            self.views[game] = view
            view.setUrl(QUrl(URLS[game]))
        self.views[game].show()
        if game == 0:
            self.timer.start()
        else:
            self.timer.stop()
            self.check_progress()

    def toggle_autosave(self, enabled):
        self.owner.prefs['spAutosave'] = enabled
        dump(BASE / 'user.json', self.owner.prefs)
        if enabled:
            self.sync_progress()

    def sync_progress(self):
        view = self.views.get(1)
        if not self.autosave.isChecked() or not self.ready or not view or view.url().host() != HOSTS[1]:
            return
        for build, key in [('release', 'silv.atlas.release.1'), ('beta', 'silv.atlas.1')]:
            view.page().runJavaScript(f"localStorage.getItem('{key}') || ''",
                                      lambda raw, version=build: self.save_progress(version, raw))

    def save_progress(self, build, raw):
        if not self.autosave.isChecked() or not raw or len(raw) > 4 * 1024**2:
            return
        try:
            state = json.loads(raw)
            if not isinstance(state, dict) or not all(isinstance(state.get(key), list) for key in ('f', 'd', 'r')):
                return
            data = dict(state, format='silvernia', version=2, build=build)
            path = BASE / 'Exports' / f'SilverPalace-auto-{build}.json'
            if self.last_saved.get(build) == data and path.is_file():
                return
            if path.is_file() and path.stat().st_size <= 4 * 1024**2:
                try:
                    if json.loads(path.read_text('utf8')) == data:
                        self.last_saved[build] = data
                        return
                except ValueError:
                    pass
            dump(path, data)
            self.last_saved[build] = data
        except (OSError, ValueError, RecursionError):
            self.message('Autosave failed.' if EN else 'Ошибка автосохранения.')
            return
        notify_saved(self.owner, ('Map saved to ' if EN else 'Карта сохранена в ') + str(path.parent))

    def message(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def sp_loading(self):
        self.ready = False

    def sp_page(self):
        view = self.views.get(1)
        if not self.ready or not view or view.url().host() != HOSTS[1]:
            self.message('Wait for the map to load.' if EN else 'Дождись загрузки карты.')
            return
        return view.page()

    def export_failed(self):
        self.export_timeout.stop()
        self.export_pending = False
        self.message('Export unavailable. Reload the map and try again.' if EN else
                     'Экспорт недоступен. Обнови карту и попробуй снова.')

    def export_sp(self):
        page = self.sp_page()
        if not page or self.export_pending:
            return
        self.message('Preparing backup…' if EN else 'Готовлю копию…')
        self.export_pending = True
        self.export_timeout.start(5000)
        page.runJavaScript("""
        (() => {
            if (!document.querySelector('details.backup')) {
                [...document.querySelectorAll('button')].find(e => e.innerText.trim() === 'Saved')?.click();
            }
            const button = document.querySelector('details.backup button[data-a="export"]');
            if (!button) return false;
            button.click();
            return true;
        })()
        """, lambda ok: self.export_failed() if not ok and self.export_pending else None)

    def import_sp(self):
        page = self.sp_page()
        if not page:
            return
        folder = BASE / 'Exports'
        filename, _ = QFileDialog.getOpenFileName(
            self, 'Import map progress' if EN else 'Импорт прогресса карты',
            str(folder if folder.is_dir() else BASE), 'JSON (*.json)')
        if not filename:
            return
        path = Path(filename)
        try:
            if path.stat().st_size > 4 * 1024**2:
                raise ValueError()
            raw = path.read_text('utf-8-sig')
            backup = json.loads(raw)
            if not isinstance(backup, dict) or backup.get('format') != 'silvernia':
                raise ValueError()
        except (OSError, ValueError, RecursionError):
            self.message('Invalid map backup.' if EN else 'Неверный файл прогресса карты.')
            return
        if self.sp_page() is not page:
            return
        # Feed the selected file to the site's own import and review flow.
        script = """
        (raw => {
            if (!document.querySelector('details.backup')) {
                [...document.querySelectorAll('button')].find(e => e.innerText.trim() === 'Saved')?.click();
            }
            const input = document.querySelector('input[type="file"]');
            if (!input) return false;
            const transfer = new DataTransfer();
            transfer.items.add(new File([raw], 'map.json', {type:'application/json'}));
            input.files = transfer.files;
            input.dispatchEvent(new Event('change', {bubbles:true}));
            return true;
        })
        """
        def loaded(ok):
            if ok:
                self.message('Merge adds progress. Replace overwrites it.' if EN else
                             'Merge добавит отметки. Replace заменит текущий прогресс.')
            else:
                self.message('Import unavailable. Reload the map.' if EN else 'Импорт недоступен. Обнови карту.')
        page.runJavaScript(script + '(' + json.dumps(raw) + ')', loaded)

    def download_backup(self, request):
        page = request.page()
        if not page or page.url().host() != HOSTS[1] or not request.suggestedFileName().lower().endswith('.json'):
            request.cancel()
            return
        self.export_timeout.stop()
        self.export_pending = False
        folder = BASE / 'Exports'
        try:
            folder.mkdir(exist_ok=True)
        except OSError:
            request.cancel()
            self.message('Could not create the Exports folder.' if EN else
                         'Не удалось создать папку Exports.')
            return
        default_name = f'SilverPalace-map-{datetime.now():%Y-%m-%d_%H-%M-%S}.json'
        filename, _ = QFileDialog.getSaveFileName(
            self, 'Save map progress' if EN else 'Сохранить прогресс карты',
            str(folder / default_name), 'JSON (*.json)')
        if not filename:
            request.cancel()
            self.message('')
            return
        path = Path(filename)
        request.setDownloadDirectory(str(path.parent))
        request.setDownloadFileName(path.name)
        def completed():
            if request.isFinished():
                if request.state() == request.DownloadState.DownloadCompleted:
                    self.message(('Saved ' if EN else 'Сохранено ') + path.name)
                else:
                    self.message('Could not save the file.' if EN else 'Не удалось сохранить файл.')
        request.isFinishedChanged.connect(completed)
        request.accept()

    def update_panel_button(self):
        self.panel_button.setText(('Show menu' if EN else 'Показать меню') if self.hidden
                                  else ('Hide menu' if EN else 'Скрыть меню'))

    def toggle_sidebar(self):
        self.hidden = not self.hidden
        self.owner.prefs['wuHideSidebar'] = self.hidden
        dump(BASE / 'user.json', self.owner.prefs)
        self.update_panel_button()
        self.apply_sidebar()

    def apply_sidebar(self):
        view = self.views[0]
        if view.url().host() == HOSTS[0] and view.url().path() == '/en/tools/interactive-map/':
            view.page().runJavaScript(WU_MENU + ('(true)' if self.hidden else '(false)'))

    def check_progress(self):
        view = self.views.get(0)
        if not view or view.url().host() != HOSTS[0] or view.url().path() != '/en/tools/interactive-map/':
            return
        view.page().runJavaScript("""
        (() => {
            const button = document.querySelector('#map-panel [data-progress-open]');
            const counter = button?.parentElement.textContent.match(/([\\d,]+)\\s+found/i);
            return counter ? counter[1].replaceAll(',', '') : '';
        })()
        """, self.progress_changed)

    def progress_changed(self, count):
        if isinstance(count, str) and count.isdigit() and count != self.last_count:
            self.export_progress(count)

    def export_progress(self, count=None):
        view = self.views.get(0)
        if not view or view.url().host() != HOSTS[0] or view.url().path() != '/en/tools/interactive-map/':
            return
        def finish(value):
            if not isinstance(value, str) or not value.startswith('hg1.wuwa.') or len(value) > 1024**2:
                return
            self.last_count = count
            if count == '0' and self.owner.prefs.get('wuMapCode') and self.saved_at_count is None:
                return
            self.saved_at_count = count
            if value != self.owner.prefs.get('wuMapCode'):
                self.owner.prefs['wuMapCode'] = value
                dump(BASE / 'user.json', self.owner.prefs)
        view.page().runJavaScript(WU_EXPORT, finish)

    def failed(self, game, ok):
        if game == 1:
            self.ready = ok
            if ok:
                self.sync_progress()
        if game == 0 and ok:
            self.last_count = None
            self.apply_sidebar()
            self.check_progress()
        if self.current == game:
            self.status.setText('Map unavailable. Try opening it in your browser.' if EN else
                                'Карта недоступна. Попробуй открыть её в браузере.')
            self.status.setVisible(not ok)

    def external(self):
        game = self.current
        url = self.views[game].url()
        if url.host() != HOSTS[game]:
            url = QUrl(URLS[game])
        QDesktopServices.openUrl(url)

    def backup(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('WUWABASE')
        dialog.setFixedWidth(490)
        layout = stack(dialog, 20, 10)
        label(layout, 'Progress code' if EN else 'Код прогресса', 'h2')
        label(layout, ('Your code is saved automatically. To restore it, copy it into Progress → Restore on the map.') if EN else
                      ('Код сохраняется автоматически. Для восстановления скопируй его в Progress → Restore на карте.'), 'dim', True)
        from PySide6.QtWidgets import QPlainTextEdit
        code = QPlainTextEdit(self.owner.prefs.get('wuMapCode', ''))
        code.setFixedHeight(94)
        layout.addWidget(code)
        actions = row(layout)
        btn(actions, 'Paste' if EN else 'Вставить', lambda: code.setPlainText(QApplication.clipboard().text()))
        copy = btn(actions, 'Copy' if EN else 'Копировать', lambda: QApplication.clipboard().setText(code.toPlainText()))
        def save():
            value = code.toPlainText().strip()
            if value and len(value) <= 1024**2:
                self.owner.prefs['wuMapCode'] = value
                dump(BASE / 'user.json', self.owner.prefs)
                dialog.accept()
        store = btn(actions, 'Save' if EN else 'Сохранить', save, 'go')
        def validate():
            valid = 0 < len(code.toPlainText().strip()) <= 1024**2
            store.setEnabled(valid)
            copy.setEnabled(valid)
        code.textChanged.connect(validate)
        validate()
        dialog.exec()

    def dispose(self):
        self.timer.stop()
        for view in self.views.values():
            view.page().deleteLater()
            view.deleteLater()
