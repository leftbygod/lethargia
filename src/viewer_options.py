"""Read mod-authored display labels without evaluating GUI or INI code."""
import re
import unicodedata

import library
import modelcover as cover

NAMES = {
    'toufa': 'Волосы', 'maozi': 'Шляпа', 'shangyi': 'Верх', 'qunzi': 'Юбка',
    'xiuzi': 'Рукава', 'fashi': 'Украшения для волос', 'toujin': 'Платок',
    'xianglian': 'Ожерелье', 'erhuan': 'Серьги', 'faxing': 'Причёска',
    'shoulian': 'Браслет', 'miansha': 'Вуаль', 'color': 'Цвет',
    'xiongshi': 'Украшения на груди', 'qianbai': 'Передний подол',
}
PAIRS = (('Shown', 'Hidden'), ('On', 'Off'), ('Enabled', 'Disabled'),
         ('Показано', 'Скрыто'), ('Вкл', 'Выкл'), ('Включено', 'Выключено'))


def metadata_file(path):
    file = path / 'GUI' / 'texts.txt'
    try:
        if not file.is_file() or file.stat().st_size > 256 * 1024:
            return
        library.safe(file, path)
        return file
    except (ValueError, OSError):
        return


def parts(path):
    file = metadata_file(path)
    if not file:
        return {}
    result = {}
    section = ''
    for line in library.read(file).splitlines():
        line = line.strip()
        if line.startswith('['):
            section = line.lower()
        if section != '[parts]' or line.startswith(('#', ';')):
            continue
        fields = [field.strip() for field in line.split('|')]
        if len(fields) != 7:
            continue
        _, name, variable, _, _, variants, hidden = fields
        variable = variable.lstrip('$').lower()
        labels = [value.strip() for value in variants.split(',')]
        if (not re.fullmatch(r'\w+', variable) or not name or len(name) > 80 or
                any(not value or len(value) > 80 for value in labels)):
            continue
        if hidden:
            if not hidden.isdecimal() or len(hidden) > 3 or int(hidden) >= len(labels):
                continue
            if 'Hidden' in labels and labels[int(hidden)] != 'Hidden':
                continue
        if variable in result:
            result[variable] = None
        else:
            result[variable] = name, labels
    return result


def key_hint(path, hot):
    """Read an explicit key/label pair for a supported generic toggle."""
    if len(hot) != 1:
        return
    for filename in ('read.txt', '读.txt'):
        file = path / filename
        if file.is_symlink() or not file.is_file() or file.stat().st_size > 64 * 1024:
            continue
        library.safe(file, path)
        text = unicodedata.normalize('NFKC', library.read(file))
        for line in text.splitlines():
            match = re.fullmatch(r'(.?)\s*~\s*([\w -]{1,48})', line.strip())
            if match and match[1].casefold() == hot.casefold():
                return {'帽子': 'Шляпа'}.get(match[2], match[2])


def visibility(source, values, names, states):
    """Infer a visibility switch only if one state adds draws and nothing else."""
    if len(states) != 2 or len(names) != 1:
        return
    results = []
    for state in states:
        slots, opacity = {}, {}
        cover.draw_batches(source, dict(values, **{names[0]: float(state[0])}), slots, opacity)
        results.append((slots, opacity))
    for on, off in ((0, 1), (1, 0)):
        visible, blend = results[on]
        hidden, other = results[off]
        if (hidden.keys() < visible.keys() and
                all(visible[k] == hidden[k] and blend.get(k) == other.get(k) for k in hidden)):
            return on


def describe(source, values, names, states, name, note, authored):
    name = name.strip().lstrip('$').strip()
    target = re.sub(r'_f[12]$', '', names[0])
    entry = authored.get(names[0]) or authored.get(target)
    options = []
    if entry and len(names) == 1:
        title, labels = entry
        if (len(labels) == len(states) and
                all(float(row[0]) == i for i, row in enumerate(states))):
            name, options = title, labels
    if not options:
        comment, variants = note
        if re.fullmatch(r'[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё 0-9_-]{1,60}', comment):
            name = comment
        elif target in NAMES:
            name = NAMES[target]
        elif target in library.LABEL:
            name = library.LABEL[target]
        labels = [label.strip() for label in variants.split(',')]
        if len(labels) == len(states) and all(re.fullmatch(r'[\w -]{1,48}', x) for x in labels):
            options = labels
    on = None
    if len(states) == 2:
        for positive, negative in PAIRS:
            if set(map(str.casefold, options)) == {positive.casefold(), negative.casefold()}:
                on = [value.casefold() for value in options].index(positive.casefold())
                options = [positive if i == on else negative for i in range(2)]
                break
        if not options:
            on = visibility(source, values, names, states)
            if on is not None:
                options = ['Shown' if index == on else 'Hidden' for index in range(2)]
    return dict(name=name, options=options, on=on)
