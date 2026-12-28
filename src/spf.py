"""Read-only display of SPF v1 declarations. No commands or expressions are evaluated."""
import re

from language import EN


def manifest(path):
    name = path.name.lower().removesuffix('.disabled')
    return name == 'mod.ini' or name.endswith('.spf.ini')


def read(path, global_config=False):
    if not global_config and not manifest(path):
        return {}
    try:
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 512 * 1024:
            return {}
        with path.open('rb') as stream:
            raw = stream.read(512 * 1024 + 1)
        if len(raw) > 512 * 1024 or b'\0' in raw:
            return {}
        text = raw.decode('utf-8-sig')
    except (OSError, UnicodeError):
        return {}
    sections = {}
    current = None
    block_indent = None
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip())
        line = line.strip()
        if not line or line.startswith(('#', ';')) or len(line) > 4096:
            continue
        if block_indent is not None and indent > block_indent:
            if block_key in ('meshes', 'mesh_names'):
                current[block_key] += ',' + line.partition(';')[0]
            continue
        block_indent = None
        if line.startswith('['):
            match = re.fullmatch(r'\[([^\[\]]{1,128})\]\s*(?:;.*)?', line)
            current = sections.setdefault(match[1].strip().lower(), {}) if match else None
        elif current is not None and '=' in line:
            key, value = line.split('=', 1)
            key = key.strip().lower()
            if not value.strip():
                block_indent = indent
                block_key = key
            if not (re.fullmatch(r'state\.\d{1,4}\.(?:label(?:\.[a-z-]+)?|hide)', key)
                    or key.startswith(('$', 'label.', 'name.')) or key in {
                'id', 'format', 'type', 'name', 'label', 'variable', 'public', 'default', 'value',
                'ui.min', 'ui.max', 'min', 'max', 'key', 'modifier', 'action', 'trigger', 'on',
                'meshes', 'mesh_names', 'toggle_panel', 'force_asi_panel', 'reload_controls',
                'toggle_global_pause',
            }):
                continue
            if value.lstrip().startswith('"'):
                value = value.lstrip().split('"', 2)[1]
            elif key != 'key' or value.strip() != ';':
                value = value.partition(';')[0]
            current.setdefault(key, value.strip())
    if global_config:
        return sections
    mod = sections.get('mod', {})
    if not mod.get('id') or mod.get('format', '1') != '1':
        return {}
    if mod.get('type', 'mod').lower() not in ('mod', 'logic', 'ui_shell'):
        return {}
    return sections


def localized(fields, key, fallback=''):
    lang = 'en' if EN else 'ru'
    value = fields.get(key + '.' + lang) or fields.get(key) or fields.get(key + '.en') or fallback
    return ''.join(c for c in value if c.isprintable())[:100]


def title(path):
    fields = read(path).get('mod', {})
    return localized(fields, 'name', fields.get('id', ''))


def preview_targets(path):
    """Only explicit mesh names and literal default visibility are usable offline."""
    data = read(path)
    if not data:
        return set(), set()
    targets = set()
    hidden = set()
    for section, fields in data.items():
        if section.startswith('target'):
            for key in ('meshes', 'mesh_names'):
                for item in fields.get(key, '').split(','):
                    name = item.strip().split('/')[-1].split('.')[0].lower()
                    if re.fullmatch(r'sk_[a-z0-9_]{1,128}', name):
                        targets.add(name.encode('ascii'))
        if section.startswith('togglegroup'):
            default = fields.get('default', '0')
            if not re.fullmatch(r'\d{1,4}', default):
                continue
            slots = fields.get('state.' + default + '.hide', '')
            if re.fullmatch(r'\d{1,3}(?:\s*,\s*\d{1,3})*', slots):
                hidden.update(int(s) for s in slots.split(','))
    return targets, hidden


def hotkey(value, modifier=''):
    parts = [s.strip().lower() for s in value.split('+')]
    main = parts.pop()
    mods = set(parts + [s.strip().lower() for s in modifier.split('+')]) - {'', 'none'}
    if 'control' in mods:
        mods.remove('control')
        mods.add('ctrl')
    if not mods <= {'ctrl', 'alt', 'shift'}:
        return ''
    names = {'leftbracket': '[', 'rightbracket': ']', 'semicolon': ';', 'comma': ',',
             'period': '.', 'slash': '/', 'tilde': '\x60', 'spacebar': 'Space', 'space': 'Space',
             'insert': 'Insert', 'ins': 'Insert', 'delete': 'Delete', 'del': 'Delete',
             'home': 'Home', 'end': 'End', 'pageup': 'Page Up', 'pagedown': 'Page Down',
             'pgup': 'Page Up', 'pgdn': 'Page Down', 'tab': 'Tab', 'escape': 'Esc', 'esc': 'Esc',
             'thumbmousebutton': 'Mouse4', 'thumbmousebutton2': 'Mouse5',
             'xbutton1': 'Mouse4', 'xbutton2': 'Mouse5', 'mouse4': 'Mouse4', 'mouse5': 'Mouse5'}
    for digit, word in enumerate('zero one two three four five six seven eight nine'.split()):
        names[word] = str(digit)
        names['numpad' + word] = names['numpad' + str(digit)] = names['num' + str(digit)] = 'Num ' + str(digit)
    if re.fullmatch(r'vk_[0-9a-f]{1,2}', main):
        code = int(main[3:], 16)
        if not code:
            return ''
        if 0x60 <= code <= 0x69:
            main = 'num' + str(code - 0x60)
        elif 0x70 <= code <= 0x7b:
            main = 'f' + str(code - 0x6f)
        elif 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5a:
            main = chr(code).lower()
        else:
            main = 'vk_%02x' % code
    if main in names:
        key = names[main]
    elif re.fullmatch(r'[a-z0-9]|f(?:[1-9]|1[0-2])|vk_[0-9a-f]{2}|[\[\];,./\x60]', main):
        key = main.upper()
    else:
        return ''
    return ' + '.join([m.title() for m in ('ctrl', 'alt', 'shift') if m in mods] + [key])


def global_keys(path):
    settings = read(path, global_config=True).get('hotkeys', {})
    for field, english, russian in (
        ('toggle_panel', 'SPF panel', 'Панель SPF'),
        ('force_asi_panel', 'SPF overlay', 'Оверлей SPF'),
        ('reload_controls', 'Reload settings', 'Обновить настройки'),
        ('toggle_global_pause', 'Pause all mods', 'Приостановить все моды'),
    ):
        key = hotkey(settings.get(field, ''))
        if key:
            yield 0 if field == 'toggle_panel' else 2, key, english if EN else russian, path.name, 'SPF · [Hotkeys]'


def controls(path):
    sections = read(path)
    labels = {}
    for name, fields in sections.items():
        if name.startswith(('parameter', 'morph', 'action')):
            name_id = re.sub(r'^(?:parameter|morph|action)', '', name)
            label = localized(fields, 'label', name_id)
            labels[name_id] = label
            if fields.get('variable'):
                labels[fields['variable'].lower()] = label
    for name, fields in sections.items():
        match = re.match(r'^(togglegroup|key|event|animation|attach|uiwidget|parameter|morph|action|rule)(.*)', name)
        if not match:
            continue
        kind, suffix = match.groups()
        label = localized(fields, 'label', suffix)
        key = hotkey(fields.get('key', ''), fields.get('modifier', ''))
        details = ['SPF · [' + name + ']']
        if kind == 'rule':
            event = re.fullmatch(r'key\.(press|release)\(([^()]+)\)', fields.get('on', ''), re.I)
            if not event:
                continue
            key = hotkey(event[2])
            details.append(event[1])
        elif kind in ('key', 'event'):
            variable = next((k for k in fields if k.startswith('$')), '')
            action = fields.get('action', '').lower().removeprefix('action')
            if not fields.get('label') and not fields.get('label.en') and not fields.get('label.ru'):
                label = labels.get(variable) or labels.get(action) or label
            details.append(fields.get('trigger', fields.get('type', 'press')))
            if variable and re.fullmatch(r'[\d., +\-]{1,128}', fields[variable]):
                details.append(fields[variable])
        elif kind == 'togglegroup':
            states = sorted((int(m[1]), localized(fields, field, value))
                            for field, value in fields.items()
                            if (m := re.fullmatch(r'state\.(\d{1,4})\.label', field)))
            if states:
                details.extend(f'{index} · {state}' for index, state in states[:32])
                label += '\n' + ' / '.join(state for _, state in states[:8])
        elif kind in ('parameter', 'action', 'morph'):
            public = fields.get('public', 'false').lower() in ('true', '1', 'yes', 'on')
            if not public and (kind != 'morph' or 'value' in fields or 'label' not in fields):
                continue
            if 'value' in fields:
                details.append('Read only' if EN else 'Только чтение')
            key = ''
            low, high = fields.get('ui.min', fields.get('min')), fields.get('ui.max', fields.get('max'))
            if low is not None and high is not None:
                label += f' · {low[:16]}–{high[:16]}'
        elif kind == 'uiwidget' and not key:
            continue
        if not key and kind in ('event', 'key', 'rule'):
            continue
        if 'default' in fields:
            details.append(('Default ' if EN else 'По умолчанию ') + fields['default'][:32])
        if kind in ('parameter', 'morph') and 'default' in fields:
            label += ' · ' + ('Default ' if EN else 'По умолчанию ') + fields['default'][:16]
        if not label:
            label = 'Mod control' if EN else 'Управление модом'
        rank = 0 if kind == 'uiwidget' else 2 if key else 3
        yield rank, key or ('Panel' if EN else 'Панель'), label[:240], path.name, '\n'.join(details)[:1024]
