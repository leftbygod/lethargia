"""On-demand WuWa viewport with an isolated, local-only WebEngine profile."""
import json
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QBuffer, QEvent, QFile, QFileSystemWatcher, QIODevice, QProcess, QTimer, QUrl, Qt
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestJob,
                                   QWebEngineUrlScheme, QWebEngineUrlSchemeHandler)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QPainter
from PySide6.QtWidgets import QApplication, QLabel, QStackedLayout, QWidget, QCheckBox, QFrame, QScrollArea

from language import tr_msg
from flatui import CenterCombo, ResizeFrame
from library import BASE, clean, title
from viewer_model import resident_selection
from widgets import QDialog, area, btn, clear, label, row, stack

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


class ModelProcess(QProcess):
    """Keep the worker's scratch files until this process has actually stopped."""
    def __init__(self):
        super().__init__(QApplication.instance())
        workspace = tempfile.TemporaryDirectory(prefix='lethargia-view-', ignore_cleanup_errors=True)
        self.workspace = workspace
        self.finished.connect(self.release)
        self.errorOccurred.connect(self.start_error)
        self.destroyed.connect(lambda: workspace.cleanup())

    def release(self):
        self.workspace.cleanup()
        self.deleteLater()

    def start_error(self, error):
        if error == QProcess.FailedToStart:
            self.release()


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


class Switch(QCheckBox):
    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(38, 24)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        on = self.isChecked()
        painter.setBrush(QColor('#a9c1f3' if on else '#464a53'))
        painter.drawRoundedRect(1, 2, 36, 20, 10, 10)
        painter.setBrush(QColor('#1e2635' if on else '#d3d5dc'))
        painter.drawEllipse(19 if on else 5, 6, 12, 12)
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QColor('#d2def7'))
            painter.drawRoundedRect(0, 1, 37, 22, 11, 11)


class VariantCombo(CenterCombo):
    def wheelEvent(self, event):
        # The menu handles its own scrolling. A closed control must never
        # change the outfit, even when it still has keyboard focus.
        parent = self.parentWidget()
        while parent and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent:
            QApplication.sendEvent(parent.viewport(), event)
        else:
            event.ignore()


class Option(QFrame):
    def __init__(self, control, select):
        super().__init__()
        self.setStyleSheet('Option { background:#202226; border-radius:7px; }')
        layout = stack(self, 10, 5)
        heading = row(layout)
        name = tr_msg(control['name'])
        label(heading, name, 'strong', True, 1)
        label(heading, control['hot'], 'dim')
        self.labels = [tr_msg(value) for value in control['options']]
        if not self.labels:
            self.labels = [tr_msg('Вариант {number}', number=i+1) for i in range(control['count'])]
        self.on = control['on']
        if self.on is not None:
            line = row(layout)
            self.caption = label(line, '', 'dim', False, 1)
            self.field = Switch()
            self.field.setAccessibleName(name)
            line.addWidget(self.field)
            self.field.clicked.connect(lambda checked: select(self.on if checked else 1 - self.on))
        else:
            self.field = VariantCombo()
            self.field.setMinimumWidth(0)
            self.field.addItems(self.labels)
            self.field.setAccessibleName(name)
            layout.addWidget(self.field)
            self.field.activated.connect(select)
        self.update_state(control['current'])

    def update_state(self, index):
        self.field.setToolTip(self.labels[index] if index >= 0 else '–')
        if self.on is None:
            self.field.setCurrentIndex(index)
        else:
            self.field.setChecked(index == self.on)
            self.caption.setText(self.field.toolTip())


class Viewer(ResizeFrame, QDialog):
    def __init__(self, owner, path):
        super().__init__(owner)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('3D  /  ' + title(path))
        self.setMinimumSize(760, 480)
        self.setSizeGripEnabled(True)
        self.limit_screen(owner.screen())
        self.resize(1120, 760)
        self.view = None
        self.profile = None
        self.closing = False
        self.path = path
        self.key = path.parent / clean(path)
        self.job = None
        layout = stack(self, 12, 8)
        self.state = {}
        self.form_index = 0
        self.form_states = {}
        self.controls = []
        self.known = {}
        self.shortcuts = []
        self.generation = 0
        self.pending_paint = None
        self.desired = {}
        self.variants = {}
        self.restoring = None
        self.dirty = False
        self.watch = QFileSystemWatcher(self)
        self.watch.fileChanged.connect(self.invalidate)
        self.watch.directoryChanged.connect(self.invalidate)
        self.applying = False
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.apply_selection)
        self.screen = QStackedLayout()
        self.screen.setStackingMode(QStackedLayout.StackAll)
        viewport = row(layout)
        viewport.addLayout(self.screen, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setObjectName('dim')
        self.status.setWordWrap(True)
        self.screen.addWidget(self.status)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setStyleSheet('background:#151618')
        self.switch_panel = QWidget()
        self.switch_panel.setFixedWidth(258)
        viewport.addWidget(self.switch_panel)
        self.items = {}
        switches = stack(self.switch_panel, space=7)
        heading = row(switches)
        label(heading, tr_msg('Переключатели'), 'strong', False, 1)
        self.notice = label(heading, tr_msg('Только в 3D'), 'dim')
        self.options = area(switches, 6)
        self.switch_panel.hide()
        self.unsupported = label(layout, tr_msg('Часть переключателей зависит от игры или не поддерживается.'),
                                 'dim', True)
        self.unsupported.hide()
        actions = row(layout)
        self.panel_button = btn(actions, tr_msg('Переключатели'), self.toggle_panel, '', True)
        self.panel_button.setChecked(True)
        self.panel_button.hide()
        self.highlight = btn(actions, tr_msg('Подсветка изменений'), self.toggle_highlight, '', True)
        for button in (self.panel_button, self.highlight):
            button.setStyleSheet('QPushButton:checked {color:#dae2ff;background:#2c3445;border-color:#53617c;}')
        self.highlight.setChecked(getattr(owner, 'viewer_highlight', False))
        self.highlight.setToolTip(tr_msg('Кратко подсвечивать изменившиеся части модели'))
        self.highlight.hide()
        label(actions, tr_msg('ЛКМ — вращение   ·   Колесо — масштаб   ·   ПКМ — перемещение'),
              'dim', True, 1)
        self.form = VariantCombo()
        self.form.setToolTip(tr_msg('Форма персонажа'))
        self.form.activated.connect(self.change_form)
        self.form.hide()
        actions.addWidget(self.form)
        self.quality = VariantCombo()
        self.quality.addItems(['1K', '2K', '4K'])
        self.quality.setFixedWidth(78)
        self.quality.setToolTip(tr_msg('Качество текстур. Максимум зависит от доступной памяти.'))
        self.quality.setCurrentIndex(getattr(owner, 'viewer_quality', 2))
        self.quality.activated.connect(self.start_load)
        actions.addWidget(self.quality)
        self.approximation = label(actions, 'ⓘ', 'dim')
        self.approximation.setStyleSheet('font-size:18px')
        self.approximation.hide()
        self.reset = btn(actions, tr_msg('Сбросить вид'), self.reset_view)
        self.reset.setEnabled(False)
        btn(actions, tr_msg('Закрыть'), self.reject)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.failed)
        self.start_load()

    def limit_screen(self, screen):
        if screen:
            self.setMaximumSize(screen.availableGeometry().size())

    def showEvent(self, event):
        super().showEvent(event)
        self.windowHandle().screenChanged.connect(self.limit_screen, Qt.UniqueConnection)
        if self.view and not self.status.isVisible():
            self.present_frame()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and getattr(self, 'view', None):
            paused = 'true' if self.isMinimized() else 'false'
            self.page.runJavaScript(f'window.pauseViewer?.({paused})')
            if not self.isMinimized() and self.status.isHidden():
                self.present_frame()

    def invalidate(self, path):
        self.dirty = True
        self.variants.clear()
        if self.form.isEnabled() and self.view and self.reset.isEnabled() and not self.applying:
            self.cancel_job()
            self.timeout.start(45000)
            self.debounce.start(250)

    def change_form(self, index):
        if index == self.form_index:
            return
        if not self.view or self.applying or not self.reset.isEnabled():
            self.form.setCurrentIndex(self.form_index)
            return
        self.cancel_job()
        self.form_states[self.form_index] = self.desired.copy()
        self.debounce.stop()
        self.restoring = None
        self.form.setEnabled(False)
        self.switch_panel.setEnabled(False)
        self.status.setText(tr_msg('Подготовка модели…'))
        self.status.show()
        self.status.raise_()
        self.desired = self.form_states.get(index, {}).copy()
        self.pending_form = index
        if not self.dirty and self.restore_variant(self.desired):
            return
        self.request(self.desired, index)

    def start_load(self):
        self.form.setEnabled(False)
        self.form.setCurrentIndex(self.form_index)
        self.debounce.stop()
        self.variants.clear()
        self.restoring = None
        self.dirty = False
        watched = self.watch.files() + self.watch.directories()
        if watched:
            self.watch.removePaths(watched)
        self.applying = False
        self.desired = self.state.copy()
        self.discard()
        self.known = {}
        self.switch_panel.hide()
        self.panel_button.hide()
        self.highlight.hide()
        self.unsupported.hide()
        self.reset.setEnabled(False)
        self.status.setText(tr_msg('Подготовка модели…'))
        self.status.show()
        self.status.raise_()
        self.approximation.hide()
        self.request(self.state)

    def toggle_panel(self):
        expanded = self.panel_button.isChecked()
        self.switch_panel.setVisible(expanded and bool(self.controls))
        self.panel_button.setToolTip(tr_msg('Скрыть переключатели' if expanded else 'Показать переключатели'))

    def toggle_highlight(self):
        self.parent().viewer_highlight = self.highlight.isChecked()
        if self.view and not self.highlight.isChecked():
            self.page.runJavaScript('window.clearHighlight()')

    def select(self, index, value):
        if not self.view or not self.reset.isEnabled() or not self.form.isEnabled():
            return
        control = self.controls[index]
        self.desired[control['key']] = value
        self.items[control['key']].update_state(value)
        self.notice.setText(tr_msg('Смена варианта…'))
        if self.job:
            self.cancel_job()
            self.timeout.stop()
        if not self.applying:
            self.timeout.start(45000)
            self.debounce.start(16)

    def apply_selection(self):
        if self.closing or self.applying or not self.view:
            return
        state = self.desired.copy()
        if self.dirty:
            self.dirty = False
            self.request(state)
            return
        active = resident_selection(self.metadata, state)
        if active is None:
            if not self.restore_variant(state):
                self.request(state)
            return
        self.pending_visible = set(active)
        self.generation += 1
        self.pending = state
        self.applying = True
        self.timeout.start(45000)
        highlight = 'true' if self.highlight.isChecked() else 'false'
        self.page.runJavaScript(f'window.applyVisibility({self.generation}, {json.dumps(active)}, {highlight})')

    def restore_variant(self, state):
        for candidate in reversed(self.variants.values()):
            if (candidate is self.metadata or candidate['form_index'] != self.pending_form or
                    candidate['geometry'] != self.metadata['geometry']):
                continue
            visible = resident_selection(candidate, state)
            if visible is None:
                continue
            self.restoring = candidate
            self.pending_visible = set(visible)
            self.generation += 1
            self.pending = state
            self.applying = True
            self.timeout.start(45000)
            variant = {key: candidate[key] for key in ('textures', 'geometry')}
            variant['parts'] = [dict(p, visible=p['start'] in visible) for p in candidate['parts']]
            highlight = 'true' if self.pending_form == self.form_index and self.highlight.isChecked() else 'false'
            self.page.runJavaScript(f'window.restoreVariant({self.generation}, {json.dumps(variant)}, {highlight})')
            return True
        return False

    def request(self, state, form=None):
        self.pending_form = self.form_index if form is None else form
        self.generation += 1
        self.pending = state
        self.timeout.start(45000)
        owner = self.parent()
        owner.viewer_quality = self.quality.currentIndex()
        quality = (1024, 2048, 4096)[owner.viewer_quality]
        cache = getattr(owner, 'viewer_cache', None)
        self.cached = cache if not self.view and not state and cache and cache[0] == self.key else None
        try:
            self.job = ModelProcess()
        except OSError:
            return self.failed()
        self.job.finished.connect(self.prepared)
        self.job.errorOccurred.connect(self.process_error)
        args = [] if getattr(sys, 'frozen', False) else [str(Path(__file__).with_name('hub.py'))]
        cached_stamp = self.cached[1] if self.cached else '-'
        geometry = self.metadata['geometry'] if self.view else ''
        request = json.dumps(dict(state=state, known=self.known, live=True, geometry=geometry,
                                  form=self.pending_form, workspace=self.job.workspace.name),
                             separators=(',', ':'))
        self.job.start(sys.executable, args + ['--viewer-model', str(self.path), cached_stamp,
                                               str(quality), request])

    def process_error(self, error):
        if self.sender() is self.job and error == QProcess.FailedToStart:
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
        try:
            stamp = bytes(data[:64]).decode('ascii')
        except UnicodeError:
            return self.failed()
        if data.size() == 64:
            if not self.cached or self.cached[1] != stamp:
                return self.failed()
            data = self.cached[2]
        else:
            data.remove(0, 64)
        length = int.from_bytes(bytes(data[:4]), 'little')
        try:
            metadata = json.loads(bytes(data[4:4+length]))
        except (ValueError, RecursionError):
            return self.failed()
        if (not isinstance(metadata, dict) or length + 4 > data.size()
                or not {'geometry', 'parts', 'controls', 'textures'} <= metadata.keys()):
            return self.failed()
        self.metadata = metadata
        if not self.view and not self.pending:
            self.parent().viewer_cache = (self.key, stamp, data) if data.size() <= 48 * 1024**2 else None
        self.metadata['form_index'] = self.pending_form
        count = self.metadata.get('forms', 1)
        if self.form.count() != count:
            self.form.clear()
            if count > 1:
                self.form.addItems([tr_msg('Форма {number}', number=i+1) for i in range(count)])
        self.form.setCurrentIndex(self.pending_form)
        self.form.setVisible(count > 1)
        self.form.setToolTip(tr_msg('У форм разные текстуры только для части модели.')
                             if self.metadata.get('partial_forms') else tr_msg('Форма персонажа'))
        plan = self.metadata.get('plan')
        if plan:
            files = plan['files']
            paths = set(files) | {str(Path(f).parent) for f in files} | {str(self.path)}
            missing = paths.difference(self.watch.files() + self.watch.directories())
            if missing:
                self.watch.addPaths(sorted(missing))
        if self.view:
            self.applying = True
            self.assets.path = f'/model-{self.generation}.bin'
            self.assets.data = data
            highlight = 'true' if self.pending_form == self.form_index and self.highlight.isChecked() else 'false'
            self.page.runJavaScript(f'window.updateModel({self.generation}, {highlight})')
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
        controls = self.metadata['controls']
        layout_changed = ([{k: v for k, v in c.items() if k != 'current'} for c in controls] !=
                          [{k: v for k, v in c.items() if k != 'current'} for c in self.controls])
        self.controls = controls
        if layout_changed:
            clear(self.options)
            self.items.clear()
            for index, control in enumerate(controls):
                item = Option(control, lambda value, i=index: self.select(i, value))
                self.items[control['key']] = item
                self.options.addWidget(item)
            self.options.addStretch()
            self.bind_shortcuts()
        for control in controls:
            self.items[control['key']].update_state(self.desired.get(control['key'], control['current']))
        self.panel_button.setVisible(bool(controls))
        self.highlight.setVisible(bool(controls))
        self.toggle_panel()
        self.unsupported.setVisible(self.metadata['skipped'])
        self.update_diagnostics()
        self.notice.setText(tr_msg('Только в 3D'))

    def update_diagnostics(self):
        messages = {
            'unbound': tr_msg('Нет собственной цветовой привязки'),
            'ambiguous': tr_msg('Есть данные, привязка неоднозначна или не поддерживается'),
            'approximate': tr_msg('Показан условный материал'),
            'unknown': tr_msg('Назначение текстуры неизвестно'),
        }
        issues = {}
        for part in self.metadata['parts']:
            if part['visible'] and part.get('issue') in messages:
                component = part['component'] or '—'
                issues.setdefault(part['issue'], set()).add(component)
        self.approximation.setToolTip('\n'.join(
            tr_msg('Компоненты {parts} — {reason}', parts=', '.join(sorted(parts)), reason=messages[key])
            for key, parts in issues.items()))
        self.approximation.setVisible(bool(issues))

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
        if self.switch_panel.isEnabled() and self.reset.isEnabled():
            control = self.controls[index]
            current = self.desired.get(control['key'], control['current'])
            self.select(index, (current + 1) % control['count'])

    def finish_load(self):
        self.timeout.stop()
        self.state = self.pending
        self.form_index = self.pending_form
        self.form.setEnabled(True)
        self.applying = False
        if not self.dirty and (self.assets.data is not None or self.restoring):
            self.variants.pop(id(self.metadata), None)
            self.variants[id(self.metadata)] = self.metadata
            if len(self.variants) > 4:
                self.variants.pop(next(iter(self.variants)))
        self.restoring = None
        for control in self.controls:
            control['current'] = self.state.get(control['key'], control['current'])
        if self.desired != self.state or self.dirty:
            self.timeout.start(45000)
            self.debounce.start(0)
        else:
            self.notice.setText(tr_msg('Только в 3D'))
        self.known = {t['key']: t['regions'] for t in self.metadata['textures']}
        self.assets.data = None
        self.switch_panel.setEnabled(True)
        reveal = not self.status.isHidden()
        self.status.hide()
        if reveal:
            self.present_frame()

    def present_frame(self):
        # A zero timer alone can run before Qt paints the newly exposed view.
        # Request one paint and dispatch after its event has been handled.
        view = self.view
        if not view or self.closing or self.isMinimized() or not view.isVisible():
            return
        self.pending_paint = (view, self.generation)
        view.installEventFilter(self)
        view.update()
        proxy = view.focusProxy()
        if proxy:
            proxy.installEventFilter(self)
            proxy.update()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Paint and getattr(self, 'pending_paint', None):
            view, generation = self.pending_paint
            if watched is view or watched is view.focusProxy():
                self.pending_paint = None
                QTimer.singleShot(0, self, lambda: self.submit_frame(view, generation))
        return super().eventFilter(watched, event)

    def submit_frame(self, view, generation):
        if (not self.closing and self.generation == generation and self.view is view
                and self.status.isHidden() and view.isVisible() and not self.isMinimized()):
            self.page.runJavaScript('window.presentFrame?.()')

    def report(self, message):
        if self.closing:
            return
        if message == f'miss {self.generation}' and self.timeout.isActive():
            self.restoring = None
            self.applying = False
            self.request(self.desired.copy(), self.pending_form)
        elif message == f'updated {self.generation}' and self.timeout.isActive():
            if self.restoring:
                self.metadata = self.restoring
                for part in self.metadata['parts']:
                    part['visible'] = part['start'] in self.pending_visible
                self.set_controls()
            elif self.assets.data is not None:
                self.set_controls()
            else:
                for part in self.metadata['parts']:
                    part['visible'] = part['start'] in self.pending_visible
                self.update_diagnostics()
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
        self.debounce.stop()
        self.restoring = None
        self.applying = False
        # A failed worker leaves the old scene intact. A failed renderer
        # can no longer guarantee the GPU texture set used by the next request.
        failed_worker = self.job is not None or (self.view and self.assets.data is None)
        self.cancel_job()
        self.pending_form = self.form_index
        self.form.setCurrentIndex(self.form_index)
        self.form.setEnabled(True)
        if (failed_worker and self.view and self.reset.isEnabled() and self.pending is not self.state
                and not isinstance(message, str)):
            self.status.hide()
            self.switch_panel.setEnabled(True)
            self.desired = self.state.copy()
            for control in self.controls:
                self.items[control['key']].update_state(control['current'])
            self.notice.setText(tr_msg('Не удалось показать этот вариант.'))
            return
        self.reset.setEnabled(False)
        self.form.hide()
        self.discard()
        self.switch_panel.hide()
        self.panel_button.hide()
        self.highlight.hide()
        self.unsupported.hide()
        self.approximation.hide()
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
        self.pending_paint = None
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
        self.variants.clear()
        self.debounce.stop()
        self.timeout.stop()
        self.discard()
        super().done(result)


def show_viewer(owner, path):
    Viewer(owner, path).open()
