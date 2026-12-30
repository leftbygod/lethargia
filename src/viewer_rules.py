"""Small, data-only WWMI preview rules. Nothing here invokes an INI command."""
import re
from collections import defaultdict

import library
import modelcover as cover

VAR = re.compile(r'\$(\w+)')
TERM = r'!?\s*\$\w+(?:\s*(?:==|!=|>=|<=|>|<)\s*-?\d+(?:\.\d+)?)?'
ASSIGN = re.compile(r'(?m)^[ \t]*\$(\w+)\s*=\s*([^;\r\n]+)')
RUNTIME = {'active', 'activecharacter', 'object_detected', 'mod_enabled', 'modactive'}


def namespace(source):
    match = re.search(r'(?m)^[ \t]*namespace\s*=\s*([^;\s]+)', source)
    return match[1].lower().strip('\\') if match else ''


def local_values(source, values):
    result = values.copy()
    for key, value in re.findall(
            r'(?m)^[ \t]*(?:persist\s+global|global(?:\s+persist)?)\s+\$(\w+)\s*=\s*(-?\d+(?:\.\d+)?)',
            source):
        result[key] = float(value)
    return result


def context(source, values):
    flags = dict.fromkeys(RUNTIME, 1)
    for name in re.findall(r'(?m)^[ \t]*global\s+\$(active\d+)\b', source):
        if re.search(r'(?m)^[ \t]*\$' + name + r'\s*=\s*1\b', source):
            flags[name] = 1
    return dict(values, **flags)


def guard(condition, values, scope):
    if not condition:
        return True
    def resolve(match):
        if match[1].lower() != scope:
            return '$unknown_scope'
        return '$' + match[2]
    condition = re.sub(r'\$\\([\w\\]+)\\(\w+)', resolve, condition)
    if not set(VAR.findall(condition)) <= values.keys():
        return False
    if not valid_expression(condition):
        return False
    # The static reader deliberately ignores live guards. In the viewer
    # a numeric slot declared in the selected mesh is actually known.
    return cover.enabled(condition.replace('$managed_slot_id', '$preview_slot'),
                         dict(values, preview_slot=values.get('managed_slot_id')))


def valid_expression(expression):
    if len(expression) > 2048:
        return False
    plain = expression.replace('(', '').replace(')', '')
    return bool(re.fullmatch(r'\s*' + TERM + r'(?:\s*(?:\|\||&&)\s*' + TERM + r')*\s*', plain))


def conditional_values(source):
    """Recognize complete literal if/else pairs, never imperative menu code."""
    pattern = re.compile(
        r'(?m)^[ \t]*if\s+([^;\r\n]+)\s*\n[ \t]*\$(\w+)\s*=\s*(-?\d+(?:\.\d+)?)\s*\n'
        r'[ \t]*else\s*\n[ \t]*\$\2\s*=\s*(-?\d+(?:\.\d+)?)\s*\n[ \t]*endif\b')
    for test, name, yes, no in pattern.findall(source):
        if valid_expression(test) and name not in VAR.findall(test):
            yield name, test, float(yes), float(no)


def dependencies(source):
    """Trace only assignments referenced by actual draw or texture conditions."""
    used = set()
    guards = []
    deps = defaultdict(set)
    for raw in source.splitlines():
        line = raw.partition(';')[0].strip()
        if line.startswith('['):
            guards.clear()
        elif line.startswith('if '):
            guards.append(set(VAR.findall(line)))
        elif line.startswith(('else if ', 'elif ')) and guards:
            guards[-1].update(VAR.findall(line))
        elif line == 'endif' and guards:
            guards.pop()
        elif line.startswith(('drawindexed', 'ps-t', 'this =', 'resource\\rabbitfx\\diffuse',
                              'run = customshader', 'run = commandlist\\siblingdhash')):
            used.update(*guards)
        elif line.startswith('$'):
            match = ASSIGN.match(line)
            if match:
                key, expr = match.groups()
                if valid_expression(expr):
                    deps[key].update(VAR.findall(expr))
    for name, test, _, _ in conditional_values(source):
        deps[name].update(VAR.findall(test))
    direct = set(used)
    for _ in range(16):
        previous = len(used)
        used.update(*(deps[key] for key in list(used) if key in deps))
        if len(used) == previous:
            break
    return direct, used


def variables(source, values, used, aliases=None, flags=None):
    """Resolve unambiguous aliases and numeric boolean assignments in dependency order."""
    result = cover.derived_values(source, values)
    definitions = defaultdict(set)
    for key, expr in ASSIGN.findall(source):
        if key in used and valid_expression(expr) and key not in VAR.findall(expr):
            definitions[key].add(expr.strip())
    conditional = defaultdict(list)
    for name, test, yes, no in conditional_values(source):
        if name in used:
            conditional[name].append((test, yes, no))
    for key in flags or {}:
        definitions.pop(key, None)
        conditional.pop(key, None)
        result[key] = flags[key]
    for key, name in (aliases or {}).items():
        definitions[key] = {'$' + name}
    for _ in range(12):
        changed = False
        for key, branches in conditional.items():
            if len(branches) != 1 or key in definitions:
                continue
            test, yes, no = branches[0]
            if not set(VAR.findall(test)) <= result.keys():
                continue
            value = yes if cover.enabled(test, result) else no
            if result.get(key) != value:
                result[key] = value
                changed = True
        for key, expressions in definitions.items():
            if len(expressions) != 1:
                continue
            expr = next(iter(expressions))
            if not set(VAR.findall(expr)) <= result.keys():
                continue
            if re.fullmatch(r'\$\w+', expr):
                value = result[expr[1:]]
            else:
                value = int(cover.enabled(expr, result))
            if result.get(key) != value:
                result[key] = value
                changed = True
        if not changed:
            break
    return result


def menu_values(path, source, values, used):
    """A GUI-only switch may have no [Key]. Require a declared, bounded
    variable and an explicit increment in the author’s menu, never execute it."""
    scope = namespace(source)
    binary = set()
    if scope and any(re.fullmatch(r'\w+_key_\d+', k) for k in used):
        for file in library.inis(path):
            if file.stat().st_size > 5_000_000:
                continue
            text = library.read(file).lower()
            for key, alias in re.findall(
                    r'(?m)^[ \t]*\$\\' + re.escape(scope) + r'\\(\w+)\s*=\s*\$(\w+)\s*(?:;|$)', text):
                if re.search(r'(?m)^[ \t]*\$' + alias + r'\s*=\s*1\s*-\s*\$' + alias + r'\s*(?:;|$)', text):
                    binary.add(key)
    for name in sorted(used):
        if name not in values or not re.fullmatch(r'\w+_key_\d+', name):
            continue
        if name in binary:
            yield name, [('0',), ('1',)]
            continue
        if not re.search(r'(?m)^[ \t]*\$' + name + r'\s*=\s*\$' + name + r'\s*\+\s*\$\w+', source):
            continue
        levels = {int(n) for n in re.findall(r'\$' + name + r'\s*==\s*(\d+)\b', source)}
        limits = {int(n) for n in re.findall(r'\$' + name + r'\s*>\s*(\d+)\b', source)}
        if not levels or len(limits) > 1:
            continue
        maximum = next(iter(limits), max(levels))
        if not 1 <= maximum < 32 or max(levels) > maximum or not 0 <= values[name] <= maximum:
            continue
        yield name, [(str(i),) for i in range(maximum+1)]


def sibling_bindings(path, mesh, source, values):
    """Resolve only explicitly referenced sibling dHash diffuse declarations.
    This is a lookup of a named resource, not a command list interpreter."""
    if 'commandlist\\siblingdhash\\' not in source:
        return source
    bindings = {}
    for file in library.inis(path):
        if file.stat().st_size > 5_000_000:
            continue
        text = library.read(file).lower()
        scope = namespace(text)
        if not scope.startswith('siblingdhash\\'):
            continue
        local = context(text, local_values(text, values))
        filters = cover.srgb_filters(text)
        for match in re.finditer(r'(?m)^[ \t]*\[(commandlistsiblingdhash_\w+)\][^\n]*\n([\s\S]*?)(?=^[ \t]*\[|\Z)', text):
            section, body = match.groups()
            qualified = 'commandlist\\' + scope + '\\' + section[len('commandlist'):]
            stack = []
            result = []
            for raw in body.splitlines():
                line = raw.partition(';')[0].strip()
                if line.startswith('if '):
                    stack.append(guard(line[3:], local, scope))
                elif line.startswith(('elif ', 'else if ')) and stack:
                    stack[-1] = not stack[-1] and guard(line.split(' ', 1)[1].removeprefix('if '), local, scope)
                elif line == 'else' and stack:
                    stack[-1] = not stack[-1]
                elif line == 'endif' and stack:
                    stack.pop()
                elif all(stack):
                    bind = re.fullmatch(r'ps-t\[(filter\w+)\]\s*=\s*(?:ref\s+)?(resource\w+)', line)
                    if bind and (bind[1] in filters or re.match(r'filter(?:_c\d+)?_d_', bind[1])):
                        result.append(bind[2])
            if len(set(result)) == 1:
                bindings[qualified] = (file, text, result[0])
    if not bindings:
        return source
    catalog = cover.asset_catalog(path)
    resources = {}
    def replace(match):
        name = match[1]
        if name not in bindings:
            return match[0]
        file, text, resource = bindings[name]
        if file not in resources:
            resources[file] = cover.resources(text, catalog, file.parent.relative_to(path))
        item = resources[file].get(resource)
        if not item or item[0].suffix.lower() != '.dds':
            return match[0]
        alias = 'resource\\' + name[len('commandlist\\'):] + '\\' + resource
        mesh.refs[alias] = item[0]
        if item[0] not in mesh.images:
            mesh.images.append(item[0])
        return 'ps-t[filter_d_sibling] = ref ' + alias
    return re.sub(r'(?m)^[ \t]*run\s*=\s*(commandlist\\siblingdhash\\[\w\\]+)[ \t]*\r?$', replace, source)
