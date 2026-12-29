"""On-demand WuWa viewport with an isolated, local-only WebEngine profile."""
import json
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QFile, QIODevice, QProcess, QTimer, QUrl, Qt
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestJob,
                                   QWebEngineUrlScheme, QWebEngineUrlSchemeHandler)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLabel, QStackedLayout, QWidget

from language import tr_msg
from flatui import CenterCombo
from library import BASE, clean, title
from widgets import QDialog, btn, label, row, stack

SCHEME = b'lethargia-view'
URL = QUrl('lethargia-view://local/index.html')
ASSETS = BASE / 'flat/viewer' if getattr(sys, 'frozen', False) else BASE / 'viewer'
FILES = {'/index.html', '/viewer.js', '/three.webgpu.min.js', '/three.core.min.js', '/OrbitControls.js'}


def register():
    scheme = QWebEngineUrlScheme(SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    flags = QWebEngineUrlScheme.Flag
    scheme.setFlags(flags.SecureScheme | flags.CorsEnabled | flags.FetchApiAllowed)
    QWebEngineUrlScheme.registerScheme(scheme)


class Assets(QWebEngineUrlSchemeHandler):
    def __init__(self, profile, data):
        super().__init__(profile)
        self.data = data
        self.path = "/model.bin"

    def requestStarted(self, job):
        url = job.requestUrl()
        path = url.path()
        if job.requestMethod() != b'GET' or url.host() != 'local' or url.hasQuery():
            return job.fail(QWebEngineUrlRequestJob.RequestDenied)
        if path == self.path:
            stream = QBuffer(job)
            stream.setData(self.data)
            mime = b'application/octet-stream'
        elif path in FILES:
            stream = QFile(str(ASSETS / path[1:]), job)
            mime = b'text/html' if path == '/index.html' else b'text/javascript'
        else:
            return job.fail(QWebEngineUrlRequestJob.UrlNotFound)
        if not stream.open(QIODevice.ReadOnly):
            return job.fail(QWebEngineUrlRequestJob.RequestFailed)
        job.reply(mime, stream)


class Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, main):
        return main and url == URL

    def javaScriptConsoleMessage(self, level, message, line, source):
        if message.startswith('viewer:'):
            window = self.parent().window()
            if isinstance(window, Viewer) and window.view is self.parent():
                window.report(message[7:])


class Viewer(QDialog):
    def __init__(self, owner, path):
        super().__init__(owner)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('3D  ·  Alpha  /  ' + title(path))
        self.setMinimumSize(680, 480)
        self.resize(960, 760)
        self.view = None
        self.profile = None
        self.closing = False
        self.path = path
        self.key = path.parent / clean(path)
        self.job = None
        layout = stack(self, 12, 8)
        self.state = {}
        self.controls = []
        self.known = []
        self.shortcuts = []
        self.generation = 0
        self.screen = QStackedLayout()
        self.screen.setStackingMode(QStackedLayout.StackAll)
        layout.addLayout(self.screen, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setObjectName('dim')
        self.status.setWordWrap(True)
        self.screen.addWidget(self.status)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setStyleSheet('background:#151618')
        self.switch_panel = QWidget()
        layout.addWidget(self.switch_panel)
        switches = stack(self.switch_panel, h=True)
        label(switches, tr_msg('Переключатели'))
        self.selector = CenterCombo()
        switches.addWidget(self.selector, 1)
        self.selector.currentIndexChanged.connect(self.show_state)
        self.previous = btn(switches, '‹', lambda: self.step(-1))
        self.current = label(switches, '', 'dim')
        self.current.setAlignment(Qt.AlignCenter)
        self.current.setFixedWidth(64)
        self.next = btn(switches, '›', lambda: self.step(1))
        for button, text in ((self.previous, 'Назад'), (self.next, 'Далее')):
            button.setFixedWidth(36)
            button.setToolTip(tr_msg(text))
            button.setAccessibleName(tr_msg(text))
        self.notice = label(switches, tr_msg('Только в 3D'), 'dim')
        self.switch_panel.hide()
        self.unsupported = label(layout, tr_msg('Часть переключателей зависит от игры или не поддерживается.'),
                                 'dim', True)
        self.unsupported.hide()
        actions = row(layout)
        label(actions, tr_msg('ЛКМ — вращение   ·   Колесо — масштаб   ·   ПКМ — перемещение'),
              'dim', True, 1)
        self.quality = CenterCombo()
        self.quality.addItems(['1K', '2K', '4K'])
        self.quality.setFixedWidth(78)
        self.quality.setToolTip(tr_msg('Качество текстур. Максимум зависит от доступной памяти.'))
        self.quality.setCurrentIndex(getattr(owner, 'viewer_quality', 2))
        self.quality.activated.connect(self.start_load)
        actions.addWidget(self.quality)
        self.approximation = label(layout, tr_msg('Текстуры лица или глаз отсутствуют. Показан условный материал.'),
                                   'dim', True)
        self.approximation.hide()
        self.reset = btn(actions, tr_msg('Сбросить вид'), self.reset_view)
        self.reset.setEnabled(False)
        btn(actions, tr_msg('Закрыть'), self.reject)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.failed)
        self.start_load()

    def start_load(self):
        self.discard()
        self.known = []
        self.switch_panel.hide()
        self.unsupported.hide()
        self.reset.setEnabled(False)
        self.status.setText(tr_msg('Подготовка модели…'))
        self.status.show()
        self.status.raise_()
        self.approximation.hide()
        self.request(self.state)

    def show_state(self, index):
        if index < 0:
            return
        control = self.controls[index]
        self.selector.setToolTip(self.selector.currentText())
        current = control['current']
        self.current.setText(f"{current + 1 if current >= 0 else '–'} / {control['count']}")

    def step(self, direction):
        if self.timeout.isActive() or not self.view:
            return
        control = self.controls[self.selector.currentIndex()]
        current = control['current']
        index = (current + direction) % control['count'] if current >= 0 else (0 if direction > 0 else control['count'] - 1)
        self.switch_panel.setEnabled(False)
        self.notice.setText(tr_msg('Смена варианта…'))
        state = self.state.copy()
        state[control['key']] = index
        self.request(state)

    def request(self, state):
        self.generation += 1
        self.pending = state
        self.timeout.start(45000)
        owner = self.parent()
        owner.viewer_quality = self.quality.currentIndex()
        quality = (1024, 2048, 4096)[owner.viewer_quality]
        cache = getattr(owner, 'viewer_cache', None)
        self.cached = cache if not state and cache and cache[0] == self.key else None
        self.job = QProcess(QApplication.instance())
        self.job.finished.connect(self.prepared)
        self.job.finished.connect(self.job.deleteLater)
        self.job.errorOccurred.connect(self.process_error)
        args = [] if getattr(sys, 'frozen', False) else [str(Path(__file__).with_name('hub.py'))]
        cached_stamp = self.cached[1] if self.cached else '-'
        request = json.dumps(dict(state=state, known=self.known), separators=(',', ':'))
        self.job.start(sys.executable, args + ['--viewer-model', str(self.path), cached_stamp,
                                               str(quality), request])

    def process_error(self, error):
        if self.sender() is self.job and error == QProcess.FailedToStart:
            self.job.deleteLater()
            self.job = None
            self.failed()

    def prepared(self, code, status):
        if self.sender() is not self.job:
            return
        job, self.job = self.job, None
        if self.closing or not self.timeout.isActive():
            return
        data = job.readAllStandardOutput()
        if code or status != QProcess.NormalExit or data.size() < 64:
            return self.failed()
        stamp = bytes(data[:64]).decode('ascii')
        if data.size() == 64:
            if not self.cached or self.cached[1] != stamp:
                return self.failed()
            data = self.cached[2]
        else:
            data.remove(0, 64)
            if not self.pending:
                self.parent().viewer_cache = (self.key, stamp, data)
        length = int.from_bytes(bytes(data[:4]), 'little')
        self.metadata = json.loads(bytes(data[4:4+length]))
        if self.view:
            self.assets.path = f'/model-{self.generation}.bin'
            self.assets.data = data
            self.page.runJavaScript(f'window.updateModel({self.generation})')
            return
        self.set_controls()
        self.profile = QWebEngineProfile(QApplication.instance())
        self.profile.setHttpCacheType(QWebEngineProfile.NoCache)
        self.assets = Assets(self.profile, data)
        self.profile.installUrlSchemeHandler(SCHEME, self.assets)
        self.view = QWebEngineView(self)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.page = Page(self.profile, self.view)
        self.page.destroyed.connect(self.profile.deleteLater)
        self.page.setBackgroundColor(QColor('#151618'))
        self.view.setPage(self.page)
        self.screen.addWidget(self.view)
        self.view.show()
        self.status.raise_()
        self.page.renderProcessTerminated.connect(self.render_error)
        self.view.loadFinished.connect(self.loaded)
        self.view.load(URL)

    def loaded(self, ok):
        if self.sender() is self.view and not ok:
            self.failed()

    def render_error(self, *args):
        if self.view and self.sender() is self.page:
            self.failed(tr_msg('Не удалось загрузить модель из этого мода.'))

    def set_controls(self):
        previous = self.selector.currentData()
        self.selector.clear()
        self.controls = self.metadata['controls']
        for control in self.controls:
            name = tr_msg(control['name'])
            self.selector.addItem(f"{control['hot']}  ·  {name}", control['key'])
        self.selector.setCurrentIndex(max(0, self.selector.findData(previous)))
        self.bind_shortcuts()
        self.switch_panel.setVisible(bool(self.controls))
        self.unsupported.setVisible(self.metadata['skipped'])
        self.approximation.setVisible(any(t['fallback'] for t in self.metadata['textures']))
        self.notice.setText(tr_msg('Только в 3D'))

    def bind_shortcuts(self):
        for shortcut in self.shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self.shortcuts.clear()
        labels = [control['hot'] for control in self.controls]
        for index, hot in enumerate(labels):
            if not hot or labels.count(hot) != 1:
                continue
            sequence = QKeySequence.fromString(hot.replace(' + ', '+').replace('NUMPAD', 'Num+'))
            if sequence.isEmpty() or not sequence.toString() or sequence.count() != 1:
                continue
            shortcut = QShortcut(sequence, self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda i=index: self.activate(i))
            self.shortcuts.append(shortcut)

    def activate(self, index):
        if self.switch_panel.isVisible() and self.switch_panel.isEnabled() and self.reset.isEnabled():
            self.selector.setCurrentIndex(index)
            self.step(1)

    def finish_load(self):
        self.timeout.stop()
        self.state = self.pending
        self.known = [t['key'] for t in self.metadata['textures']]
        self.assets.data = None
        self.switch_panel.setEnabled(True)
        self.status.hide()

    def report(self, message):
        if self.closing:
            return
        if message == f'updated {self.generation}' and self.timeout.isActive():
            self.set_controls()
            self.finish_load()
        elif message == 'limit' and self.quality.currentIndex() > 0:
            self.quality.setCurrentIndex(self.quality.currentIndex() - 1)
            self.start_load()
        elif message.startswith('ready ') and self.timeout.isActive():
            self.finish_load()
            self.backend = message[6:]
            self.reset.setEnabled(True)
            self.reset.setToolTip(self.backend)
        elif message == 'gpu':
            self.failed(tr_msg('Для просмотра 3D нужен аппаратный WebGPU или WebGL 2.'))
        elif message == 'mesh':
            self.failed()

    def reset_view(self):
        self.page.runJavaScript('window.resetView()')

    def failed(self, message=None, *args):
        if self.closing:
            return
        self.timeout.stop()
        # A failed worker leaves the old scene intact. A failed renderer
        # can no longer guarantee the GPU texture set used by the next request.
        failed_worker = self.job is not None or (self.view and self.assets.data is None)
        self.cancel_job()
        if (failed_worker and self.view and self.reset.isEnabled() and self.pending is not self.state
                and not isinstance(message, str)):
            self.switch_panel.setEnabled(True)
            self.notice.setText(tr_msg('Не удалось показать этот вариант.'))
            return
        self.reset.setEnabled(False)
        self.discard()
        self.switch_panel.hide()
        self.unsupported.hide()
        self.status.setText(message if isinstance(message, str)
                            else tr_msg('Не удалось загрузить модель из этого мода.'))
        self.status.show()
        self.status.raise_()

    def cancel_job(self):
        if self.job:
            self.job.finished.disconnect(self.prepared)
            self.job.errorOccurred.disconnect(self.process_error)
            self.job.kill()
            self.job = None

    def discard(self):
        self.cancel_job()
        if self.view:
            # Release the previous page independently of the next quality request.
            view, self.view = self.view, None
            view.hide()
            self.screen.removeWidget(view)
            view.setParent(None)
            self.page.runJavaScript('window.disposeViewer?.()', lambda _: view.deleteLater())
            QTimer.singleShot(1000, view.deleteLater)

    def done(self, result):
        self.closing = True
        self.timeout.stop()
        self.discard()
        super().done(result)


def show_viewer(owner, path):
    Viewer(owner, path).open()
