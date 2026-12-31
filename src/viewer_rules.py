"""Small, data-only WWMI preview rules. Nothing here invokes an INI command."""
import re
from dataclasses import replace
from collections import defaultdict

import library
import modelcover as cover
from wuwa import ini, evaluate

VAR = re.compile(r'\$(\w+)')
TERM = r'!?\s*\$\w+(?:\s*(?:==|!=|>=|<=|>|<)\s*-?\d+(?:\.\d+)?)?'
RUNTIME = {'active', 'activecharacter', 'object_detected', 'mod_enabled', 'modactive'}


def namespace(source):
    return next((section.scope for section in ini.own(source) if section.scope), '')


def local_values(source, values):
    result = values.copy()
    for name, value in ini.declarations(source):
        if re.fullmatch(r'-?\d+(?:\.\d+)?', value):
            result[name] = float(value)
    return result


def context(source, values):
    flags = dict.fromkeys(RUNTIME, 1)
    # Preview the character in the world with neither of the game menus open.
    flags.update({r'\wwmiv1\enable_mods': 1, r'\wwmiv1\in_character_menu': 0,
                  r'\wwmiv1\in_dressing_room': 0})
    for section in ini.own(source):
        for command in section.commands:
            if re.fullmatch(r'\$active\d+', command.op) and command.arg == '1':
                flags[command.op[1:]] = 1
    return {**values, **flags}


def guard(condition, values, scope):
    return not condition or bool(evaluate.expression(condition, values, scope))


def valid_expression(expression):
    if len(expression) > 2048:
        return False
    plain = expression.replace('(', '').replace(')', '')
    return bool(re.fullmatch(r'\s*' + TERM + r'(?:\s*(?:\|\||&&)\s*' + TERM + r')*\s*', plain))


def conditional_values(source):
    for section in ini.own(source):
        commands = section.commands
        for index in range(len(commands)-4):
            test, yes, other, no, end = commands[index:index+5]
            if (test.op != 'if' or other.op != 'else' or end.op != 'endif'
                    or not yes.op.startswith('$') or yes.op != no.op):
                continue
            name = yes.op[1:]
            if not valid_expression(test.arg) or name in VAR.findall(test.arg):
                continue
            try:
                yield name, test.arg, float(yes.arg), float(no.arg)
            except ValueError:
                continue


def dependencies(source):
    """Trace guards and scalar dependencies through reachable command lists."""
    used = set()
    deps = defaultdict(set)
    sections = ini.program(source)
    seen = set()
    pending = list(ini.own(source))
    while pending:
        section = pending.pop()
        if section in seen:
            continue
        seen.add(section)
        guards = []
        for command in section.commands:
            op, arg = command.op, command.arg
            if op == 'if':
                guards.append(set(VAR.findall(arg)))
            elif op == 'elif' and guards:
                guards[-1].update(VAR.findall(arg))
            elif op == 'endif' and guards:
                guards.pop()
            elif op.startswith(('drawindexed', 'ps-t', 'vb', 'ib', 'this', 'resource', 'run')):
                used.update(*guards)
                if op == 'run':
                    target = ini.lookup(sections, section, arg)
                    if target:
                        pending.append(target)
            elif op.startswith(('$', 'local $')) and not section.name.startswith('key'):
                name = op.split('$', 1)[1]
                deps[name].update(VAR.findall(arg))
                deps[name].update(*guards)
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
    for key, expr in ((c.op[1:], c.arg) for section in ini.own(source)
                      if not section.name.startswith('key') for c in section.commands
                      if c.op.startswith('$')):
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
            value = evaluate.expression(expr, result)
            if value is None:
                continue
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
    if scope:
        prefix = '$\\' + scope + '\\'
        for section in ini.program(source):
            for command in section.commands:
                if not command.op.startswith(prefix) or not re.fullmatch(r'\$\w+', command.arg):
                    continue
                alias = command.arg
                if any(c.op == alias and c.arg.replace(' ', '') == '1-' + alias
                       for item in ini.program(source) if item.file == section.file for c in item.commands):
                    binary.add(command.op[len(prefix):])
    commands = [c for section in ini.own(source) for c in section.commands]
    for name in sorted(used):
        if name not in values or not re.fullmatch(r'\w+_key_\d+', name):
            continue
        if name in binary:
            yield name, [('0',), ('1',)]
            continue
        if not any(c.op == '$' + name and re.fullmatch(r'\$' + re.escape(name) + r'\s*\+\s*\$\w+', c.arg)
                   for c in commands):
            continue
        tests = [c.arg for c in commands if c.op in ('if', 'elif')]
        levels = {int(n) for test in tests for n in re.findall(r'\$' + re.escape(name) + r'\s*==\s*(\d+)\b', test)}
        limits = {int(n) for test in tests for n in re.findall(r'\$' + re.escape(name) + r'\s*>\s*(\d+)\b', test)}
        if not levels or len(limits) > 1:
            continue
        maximum = next(iter(limits), max(levels))
        if not 1 <= maximum < 32 or max(levels) > maximum or not 0 <= values[name] <= maximum:
            continue
        yield name, [(str(i),) for i in range(maximum+1)]


def sibling_bindings(path, mesh, source, values):
    """Only explicit sibling dHash calls may resolve a named diffuse declaration."""
    sections = ini.program(source)
    calls = {c.arg for section in ini.own(source) for c, _ in ini.guarded(source, section)
             if c.op == 'run' and c.arg.startswith('commandlist\\siblingdhash\\')}
    if not calls:
        return source
    replacements = {}
    for section in sections:
        if not section.scope.startswith('siblingdhash\\') or ini.qualified(section) not in calls:
            continue
        file = library.P(section.file)
        text = ini.Source('', sections, section.file)
        local = context(text, local_values(text, values))
        result = evaluate.Evaluation(text, local)
        result.slots, result.aliases, result.bindings = {}, {}, {}
        result.component = None
        result.initial = {}
        result.initial_bindings = {}
        result.execute(section, (), (), 1.0)
        names = {v for k, v in result.bindings.items() if k == 'diffuse' or k in result.filters}
        if len(names) != 1:
            continue
        resource = names.pop()
        entries = cover.resources(text, cover.asset_catalog(path), file.parent.relative_to(path))
        item = entries.get(resource)
        if not item or item[0].suffix.lower() != '.dds':
            continue
        alias = 'resource\\' + section.scope + '\\' + resource[8:]
        mesh.refs[alias] = item[0]
        if item[0] not in mesh.images:
            mesh.images.append(item[0])
        replacements[ini.qualified(section)] = alias
    if not replacements:
        return source
    linked = tuple(replace(s, commands=tuple(
        ini.Command(c.line, 'resource\\rabbitfx\\diffuse', replacements[c.arg])
        if c.op == 'run' and c.arg in replacements else c for c in s.commands))
        for s in sections)
    return ini.Source(source, linked, getattr(source, 'file', ''))
