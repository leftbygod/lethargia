"""Download retention for both libraries. Only explicit, successful installs are eligible."""
from widgets import *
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
        raise ValueError(ui_pair('Download changed. The file was kept.', 'Загрузка изменилась. Файл сохранён.'))
    if policy == 'removed':
        recovery.batch(path, [path], None, False)
    else:
        path.unlink()


def move_existing(owner, parent, folder):
    try:
        recovery.idle(owner)
        dialog = QDialog(parent)
        dialog.setWindowTitle(ui_pair('Move downloads to Removed mods', 'Перенести загрузки в «Удалённые моды»'))
        dialog.resize(560, 400)
        layout = stack(dialog, 18, 12)
        label(layout, ui_pair('Select files to move', 'Выбери файлы для переноса'), 'h2')
        items = QListWidget()
        layout.addWidget(items)
        choices = []
        for path, info in files(folder):
            stamp = identity(path, folder)
            if not stamp:
                continue
            item = QListWidgetItem(f'{path.name}   ·   {info.st_size / 1e6:.1f} MB')
            item.setCheckState(Qt.Unchecked)
            items.addItem(item)
            choices.append((item, path, stamp))
        actions = row(layout)
        actions.addStretch()
        btn(actions, tr_msg('Отмена'), dialog.reject)
        move = btn(actions, ui_pair('Move selected', 'Перенести выбранные'), dialog.accept, 'go')
        move.setEnabled(False)
        items.itemChanged.connect(lambda _: move.setEnabled(any(i.checkState() == Qt.Checked for i, _, _ in choices)))
        if not dialog.exec():
            return
        recovery.idle(owner)
        chosen = [(p, stamp) for i, p, stamp in choices if i.checkState() == Qt.Checked]
        if not chosen:
            return
        if recovery.roots(None)[0] != folder or any(identity(p, folder) != stamp for p, stamp in chosen):
            raise ValueError(ui_pair('A file changed. Refresh Downloads.', 'Файл изменился. Обнови загрузки.'))
        paths = [p for p, _ in chosen]
        recovery.batch(paths[0], paths, None, False)
        owner.listfiles()
        notify_saved(parent, ui_pair('Moved to Removed mods', 'Перенесено в «Удалённые моды»'))
    except (OSError, ValueError) as error:
        alarm(parent, error)


def options(owner, folder):
    dialog = QDialog(owner)
    dialog.setWindowTitle(ui_pair('Download settings', 'Настройки загрузок'))
    dialog.setFixedWidth(540)
    layout = stack(dialog, 16, 8)
    layout.setContentsMargins(16, 10, 16, 14)
    label(layout, ui_pair('After a successful install from Downloads in either game',
                          'После успешной установки из «Загрузок» в любой из игр'), 'dim').setFixedHeight(24)
    choices = QButtonGroup(dialog)
    selected = owner.prefs.get('downloadPolicy', 'keep')
    if selected not in POLICIES:
        selected = 'keep'
    days = owner.prefs.get('backupDays', 90)
    for policy, caption, detail in (
        ('keep', ui_pair('Never delete', 'Никогда не удалять'),
         ui_pair('Keep the file in Downloads.', 'Файл останется в «Загрузках».')),
        ('delete', ui_pair('Delete permanently', 'Удалять навсегда'),
         ui_pair('Delete the file immediately without a backup.',
                 'Сразу удалить файл без резервной копии.')),
        ('removed', ui_pair('Move to Removed mods', 'Переносить в «Удалённые моды»'),
         ui_pair(f'Restore in Settings → Removed mods. After {days} days, Lethargia asks before deleting the backup.',
                 f'Восстановление в «Настройки → Удалённые моды». Через {days} дней хаб предложит удалить копию с твоего согласия.')),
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
    existing = btn(actions, ui_pair('Move existing files…', 'Перенести скачанные…'),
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
