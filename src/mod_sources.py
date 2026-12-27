import json
import os
import re

from widgets import (BASE, EN, QDialog, QDesktopServices, QLineEdit, QUrl,
                     Qt, btn, clean, dump, label, read, row, safe, stack, title)

SITES = {
    'gamebanana.com': 'GameBanana', 'patreon.com': 'Patreon',
    'drive.google.com': 'Google Drive', 'afdian.com': 'Afdian',
    'afdian.net': 'Afdian', 'caimogu.cc': 'Caimogu', 'caimogu.org': 'Caimogu',
    'nexusmods.com': 'Nexus Mods',
    'github.com': 'GitHub', 'nahida.live': 'Nahida', 'ko-fi.com': 'Ko-fi',
    'arca.live': 'Arca Live', 'pixiv.net': 'Pixiv', 'bilibili.com': 'Bilibili',
    'boosty.to': 'Boosty', 'mega.nz': 'MEGA', 'gofile.io': 'GoFile'
}
FIELDS = ('author', 'url', 'resource')


def source_key(path):
    if path.is_file():
        return str(path.parent / re.sub(r'\.disabled$', '', path.name, flags=re.I))
    return str(path.parent / clean(path))


def valid_url(value):
    if not value or len(value) > 8192 or re.search(r'[\s\\]', value):
        return ''
    if '://' not in value:
        value = 'https://' + value
    url = QUrl(value, QUrl.StrictMode)
    if not url.isValid() or url.scheme() not in ('http', 'https') or not url.host() or url.userInfo():
        return ''
    return url.toString(QUrl.FullyEncoded)


def site_name(url):
    host = QUrl(url).host().lower().removeprefix('www.')
    return next((name for domain, name in SITES.items()
                 if host == domain or host.endswith('.' + domain)), host)


def short_url(url):
    address = QUrl(url)
    host = address.host()
    path = address.path().rstrip('/')
    if len(path) > 30:
        path = path[:13] + '…' + path[-12:]
    return host + path + ('…' if address.hasQuery() or address.hasFragment() else '')


def documents(path):
    root = path if path.is_dir() else path.parent
    if path.is_file():
        for parent in (root, root.parent):
            if (parent / '.lethargia-mod').is_file():
                root = parent
                break
    files = []
    for folder, dirs, names in os.walk(root):
        base = root.__class__(folder)
        dirs[:] = [d for d in dirs if not d.startswith('.') and
                   not (base / d).is_symlink() and not (base / d).is_junction()]
        for name in names:
            lower = name.lower()
            if lower in ('mod.json', 'manifest.json'):
                priority = 0
            elif re.search(r'read[ _-]?me|description|credits?|说明|作者|описание', lower) or lower == 'texts.txt':
                priority = 1
            elif lower.endswith(('.txt', '.md', '.nfo')) and lower != 'backup.txt':
                priority = 2
            elif lower.endswith('.ini'):
                priority = 3
            else:
                continue
            files.append((priority, len(base.parts), base / name))
    for _, _, file in sorted(files)[:48]:
        try:
            safe(file, root)
            if file.stat().st_size <= 512 * 1024:
                yield file, read(file)
        except (ValueError, OSError):
            continue


def discover(path, origin=''):
    data = dict.fromkeys(FIELDS, '')
    urls = []
    for file, text in documents(path):
        if file.suffix.lower() == '.json':
            try:
                meta = json.loads(text)
                if isinstance(meta, dict):
                    values = {k.lower(): v for k, v in meta.items() if isinstance(v, str)}
                    data['author'] = data['author'] or values.get('author', values.get('creator', ''))
                    data['resource'] = data['resource'] or values.get('platform', '')
                    for key in ('url', 'source', 'homepage', 'website', 'modurl'):
                        if valid_url(values.get(key, '')):
                            urls.append((0, valid_url(values[key])))
            except ValueError:
                pass
            continue
        if file.name.lower() == 'texts.txt':
            for section, key in [('footer', 'author'), ('link', 'url')]:
                part = re.search(r'(?im)^\[' + section + r'\]\s*(.*?)(?=^\[|\Z)', text, re.S)
                if part:
                    entry = re.search(r'(?im)^\s*en\s*=\s*([^\r\n]+)', part[1])
                    if entry and key == 'author':
                        data['author'] = entry[1].strip()
                    if entry and key == 'url' and valid_url(entry[1].strip()):
                        urls.append((1, valid_url(entry[1].strip())))
            continue
        if not data['author']:
            match = re.search(r'(?im)^[ \t;#*_-]*(?:author|creator|автор|作者|mod by|made by|created by|by)[ \t]*(?:[:：=][ \t]*|[ \t]+)([^\r\n]{1,120})', text)
            if not match:
                match = re.search(r'(?i)\bby\s*[:：]\s*(.{1,120})$', file.stem)
            if match:
                value = re.split(r'\s+and (?:thanks|paid)\b', match[1], flags=re.I)[0].strip(' *;')
                if not value.startswith(('[', '$')) and '://' not in value and len(value.split())<=6:
                    data['author'] = value
        if not data['resource']:
            match = re.search(r'(?im)^[ \t;#*_-]*(?:platform|resource|ресурс|площадка|site)[ \t]*[:：=][ \t]*([^\r\n]{1,100})', text)
            if match:
                data['resource'] = match[1].strip()
        for line in text.splitlines():
            for match in re.finditer(r'https?://[^\s<>"\]，。]+', line, re.I):
                url = valid_url(match[0].rstrip('.,;!)）'))
                if not url:
                    continue
                host = QUrl(url).host().lower().removeprefix('www.')
                if host in ('w3.org', 'schemas.microsoft.com', 'microsoft.com', 'ns.adobe.com') or (
                        host == 'gamebanana.com' and QUrl(url).path().startswith('/tools/')):
                    continue
                if re.search(r'(?i)\b(?:xxmi|wwmi|rabbitfx|launcher|3dmigoto|fixer|requirement)\b', line) or 'patreon.com/SpectrumQT' in url:
                    continue
                if host in ('github.com', 'discord.gg', 'discord.com') and not re.search(r'source|источник|作者', line, re.I):
                    continue
                if re.search(r'gamebanana\.com/mods/|nexusmods\.com/.+/mods/|patreon\.com/posts/|drive\.google\.com/', url, re.I):
                    rank = 0
                elif re.search(r'источник|source|original|原址|发布地址', line, re.I):
                    rank = 1
                elif any(host == domain or host.endswith('.'+domain) for domain in SITES):
                    rank = 2
                elif file.suffix.lower() in ('.md', '.txt', '.nfo') and re.search(r'read[ _-]?me|description|credits?|说明|описание', file.stem, re.I):
                    rank = 3
                else:
                    continue
                urls.append((rank, url))
    page = valid_url(origin)
    if page and QUrl(page).host() in ('gamebanana.com', 'www.gamebanana.com'):
        if not re.match(r'^/mods/\d+', QUrl(page).path()):
            page = ''
    data['url'] = page or (min(urls, key=lambda x: x[0])[1] if urls else '')
    if data['url']:
        data['resource'] = site_name(data['url'])
    data['author'] = data['author'].strip().replace(' · ', ', ')[:160]
    return data


def save_source(owner, path, values):
    owner.prefs.setdefault('modSources', {})[source_key(path)] = values
    dump(BASE / 'user.json', owner.prefs)


def source_dialog(owner, path, values=None):
    if values is None:
        values = owner.prefs.get('modSources', {}).get(source_key(path))
    if values is None:
        values = discover(path)
    dialog = QDialog(owner)
    dialog.setWindowTitle('Mod source' if EN else 'Источник мода')
    dialog.setFixedWidth(490)
    layout = stack(dialog, 20, 10)
    label(layout, title(path), 'h2', True)
    fields = {}
    for key, name in zip(FIELDS, ('Author', 'Link', 'Source') if EN else ('Автор', 'Ссылка', 'Ресурс')):
        label(layout, name, 'cap')
        edit = QLineEdit(values.get(key, ''))
        edit.setMaxLength(8192 if key == 'url' else 160)
        edit.setCursorPosition(0)
        layout.addWidget(edit)
        fields[key] = edit
    link = fields['url']
    preview = row(layout)
    text = label(preview, '', 'dim', False, 1)
    open_button = btn(preview, 'Open' if EN else 'Открыть',
                      lambda: QDesktopServices.openUrl(QUrl(valid_url(link.text().strip()))))
    def update():
        url = valid_url(link.text().strip())
        text.setText(text.fontMetrics().elidedText(short_url(url), Qt.ElideMiddle, 295) if url else '')
        text.setToolTip(url)
        open_button.setEnabled(bool(url))
        open_button.setVisible(bool(url))
        text.setVisible(bool(url))
    link.textChanged.connect(update)
    update()
    message = label(layout, 'All fields are optional.' if EN else 'Все поля необязательны.', 'dim', True)
    actions = row(layout)
    skip = 'Skip' if EN else 'Пропустить'
    if source_key(path) in owner.prefs.get('modSources', {}) and any(values.values()):
        skip = 'Cancel' if EN else 'Отмена'
    btn(actions, skip, dialog.reject)
    def save():
        result = {key: field.text().strip() for key, field in fields.items()}
        if result['url']:
            result['url'] = valid_url(result['url'])
            if not result['url']:
                message.setText('Check the link.' if EN else 'Проверь ссылку.')
                return
        try:
            save_source(owner, path, result)
        except OSError as exc:
            message.setText(str(exc))
            return
        dialog.accept()
    btn(actions, 'Save' if EN else 'Сохранить', save, 'go')
    dialog.exec()
