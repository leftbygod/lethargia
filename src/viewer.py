"""On-demand WuWa viewport with an isolated, local-only WebEngine profile."""
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QFile, QIODevice, QProcess, QTimer, QUrl, Qt
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestJob,
                                   QWebEngineUrlScheme, QWebEngineUrlSchemeHandler)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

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

    def requestStarted(self, job):
        url = job.requestUrl()
        path = url.path()
        if job.requestMethod() != b'GET' or url.host() != 'local' or url.hasQuery():
            return job.fail(QWebEngineUrlRequestJob.RequestDenied)
        if path == '/model.bin':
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
            if isinstance(window, Viewer):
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
        self.screen = stack()
        layout.addLayout(self.screen, 1)
        self.status = label(self.screen, tr_msg('Подготовка модели…'), 'dim', True)
        self.status.setAlignment(Qt.AlignCenter)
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
        self.approximation = label(layout, tr_msg('Текстуры лица или глаз отсутствуют. Показан условный материал.'), 'dim', True)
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
        self.reset.setEnabled(False)
        self.status.setText(tr_msg('Подготовка модели…'))
        self.status.show()
        self.status.setMaximumHeight(28)
        self.approximation.hide()
        self.timeout.start(45000)
        owner = self.parent()
        owner.viewer_quality = self.quality.currentIndex()
        quality = (1024, 2048, 4096)[owner.viewer_quality]
        cache = getattr(owner, 'viewer_cache', None)
        self.cached = cache if cache and cache[0] == self.key else None
        self.job = QProcess(QApplication.instance())
        self.job.finished.connect(self.prepared)
        self.job.finished.connect(self.job.deleteLater)
        self.job.errorOccurred.connect(self.process_error)
        args = [] if getattr(sys, 'frozen', False) else [str(Path(__file__).with_name('hub.py'))]
        cached_stamp = self.cached[1] if self.cached else '-'
        self.job.start(sys.executable, args + ['--viewer-model', str(self.path), cached_stamp, str(quality)])

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.job.deleteLater()
            self.job = None
            self.failed()

    def prepared(self, code, status):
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
            self.parent().viewer_cache = (self.key, stamp, data)
        self.profile = QWebEngineProfile(QApplication.instance())
        self.profile.setHttpCacheType(QWebEngineProfile.NoCache)
        self.profile.installUrlSchemeHandler(SCHEME, Assets(self.profile, data))
        self.view = QWebEngineView(self)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.page = Page(self.profile, self.view)
        self.page.destroyed.connect(self.profile.deleteLater)
        self.page.setBackgroundColor(Qt.transparent)
        self.view.setPage(self.page)
        self.screen.addWidget(self.view, 1)
        self.view.show()
        self.page.renderProcessTerminated.connect(self.failed)
        self.view.loadFinished.connect(lambda ok: None if ok else self.failed())
        self.view.load(URL)

    def report(self, message):
        if self.closing:
            return
        if message == 'approximate':
            self.approximation.show()
        elif message == 'limit' and self.quality.currentIndex() > 0:
            self.quality.setCurrentIndex(self.quality.currentIndex() - 1)
            self.start_load()
        elif message.startswith('ready ') and self.timeout.isActive():
            self.timeout.stop()
            self.backend = message[6:]
            self.status.hide()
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
        if self.job:
            self.job.kill()
        self.reset.setEnabled(False)
        if self.view:
            self.view.hide()
            self.page.runJavaScript('window.disposeViewer?.()')
        self.status.setMaximumHeight(16777215)
        self.status.setText(message if isinstance(message, str)
                            else tr_msg('Не удалось загрузить модель из этого мода.'))
        self.status.show()

    def discard(self):
        if self.job:
            self.job.finished.disconnect(self.prepared)
            self.job.errorOccurred.disconnect(self.process_error)
            self.job.kill()
            self.job = None
        if self.view:
            # Release the previous page independently of the next quality request.
            view, self.view = self.view, None
            view.hide()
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
