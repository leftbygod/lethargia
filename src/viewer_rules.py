"""Small, data-only WWMI preview rules. Nothing here invokes an INI command."""
import re
from dataclasses import replace
from collections import defaultdict

import library
import modelcover as cover
from wuwa import ini, evaluate

VAR = re.compile(r'\$(\w+|\\\w+(?:\\\w+)+)')
TERM = r'!?\s*\$(?:\w+|\\\w+(?:\\\w+)+)(?:\s*(?:==|!=|>=|<=|>|<)\s*-?\d+(?:\.\d+)?)?'
RUNTIME = {'active', 'activecharacter', 'object_detected', 'mod_enabled', 'modactive'}


def namespace(source):
    return next((section.scope for section in ini.own(source) if section.scope), '')


def local_values(source, values):
    result = values.copy()
    scope = namespace(source)
    if scope:
        for key, value in values.items():
            if key.startswith('\\'+scope+'\\') and key.rpartition('\\')[0][1:] == scope:
                result[key.rpartition('\\')[2]] = value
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


def dependencies(source, appearance=False):
    """Trace guards and scalar dependencies through reachable command lists."""
    used = set()
    deps = defaultdict(set)
    sections = ini.program(source)
    seen = set()
    root = namespace(source)
    if appearance:
        from wuwa.materials import surface_slots
        # A shader-only pass may use texture slots as temporary inputs.
        # Its guards aren't visibility controls for the bind pose.
        pending = [s for s in ini.own(source) if s.name.startswith('textureoverride')]
        assets = {key: library.P(s.fields['filename']) for s in sections
                  if s.name.startswith('resource') and s.fields.get('filename')
                  for key in (s.name, ini.qualified(s))}
        for _ in range(8):
            before = len(assets)
            assets.update({c.op: assets[c.arg.removeprefix('ref ')] for s in sections for c in s.commands
                           if c.op.startswith('resource') and c.arg.removeprefix('ref ') in assets})
            if before == len(assets):
                break
    else:
        pending = [s for s in ini.own(source) if not s.name.startswith(
            ('key', 'constants', 'resource', 'customshader', 'present', 'shaderoverride'))]
    calls = defaultdict(set)
    surfaces = set()
    while pending:
        section = pending.pop()
        if section in seen:
            continue
        seen.add(section)
        guards = []
        effects = set()
        blocked = []
        local = {c.op[7:]: (section, c.op[7:]) for c in section.commands
                 if c.op.startswith('local $')}
        if appearance:
            if (any(c.op == 'run' and c.arg.startswith('customshader') for c in section.commands)
                    and not any(c.op == 'drawindexed' or
                                (c.op == 'run' and c.arg.startswith('commandlist'))
                                for c in section.commands)):
                # Bindings used exclusively by a shader have no preview draw.
                continue
            stack = []
            draws = set()
            for item in section.commands:
                if item.op == 'if':
                    stack.append(item)
                elif item.op in ('elif','else') and stack:
                    stack[-1] = item
                elif item.op == 'endif' and stack:
                    stack.pop()
                elif item.op == 'run' and item.arg.startswith('customshader') and stack:
                    effects.add(stack[-1])
                elif item.op == 'drawindexed':
                    draws.update(stack)
            effects -= draws
        def references(text):
            return {local.get(key, ini.variable(key, section.scope, root)) for key in VAR.findall(text)}
        for command in section.commands:
            op, arg = command.op, command.arg
            if op == 'if':
                guards.append(set() if command in effects else references(arg))
                blocked.append(appearance and '->size' in arg and '||' not in arg)
            elif op == 'elif' and guards:
                if command not in effects:
                    guards[-1].update(references(arg))
                blocked[-1] = appearance and '->size' in arg and '||' not in arg
            elif op == 'else' and blocked:
                blocked[-1] = False
            elif op == 'endif' and guards:
                guards.pop()
                blocked.pop()
            elif any(blocked):
                # The preview cannot read the size of an engine-generated
                # buffer. A mandatory size test cannot enable this path.
                continue
            elif op.startswith(('drawindexed', 'ps-t', 'vb', 'ib', 'this')):
                if appearance and op.startswith(('vb','ib','ps-t')) and arg.removeprefix('ref ') not in assets:
                    continue
                if appearance and re.fullmatch(r'ps-t\d+', op):
                    name = arg.removeprefix('ref ')
                    if op[4:] != '3' and op[4:] not in surface_slots({op[4:]: name}, assets):
                        continue
                surfaces.add(section)
                used.update(*guards)
                if op.startswith('ps-t') and arg.removeprefix('ref ').startswith('resource'):
                    used.add(arg.removeprefix('ref '))
            elif op == 'run' and arg.startswith('commandlist'):
                target = ini.lookup(source, section, arg)
                if target:
                    pending.append(target)
                    if appearance:
                        calls[target].add((section, frozenset().union(*guards)))
                    else:
                        used.update(*guards)
            elif op.startswith('resource'):
                deps[op].update(*guards)
                deps[op].add(arg.removeprefix('ref '))
            elif op.startswith(('$', 'local $')) and not section.name.startswith('key'):
                key = op.split('$', 1)[1]
                name = local.get(key, ini.variable(key, section.scope, root))
                if appearance and ('[' in key or '[' in arg):
                    continue
                deps[name].update(references(arg))
                deps[name].update(*guards)
    while surfaces:
        target = surfaces.pop()
        for caller, guards in calls.pop(target, ()):
            used.update(guards)
            surfaces.add(caller)
    direct = set(used)
    for _ in range(16):
        previous = len(used)
        used.update(*(deps[key] for key in list(used) if key in deps))
        if len(used) == previous:
            break
    return ({k for k in direct if isinstance(k, str) and not k.startswith('resource')},
            {k for k in used if isinstance(k, str) and not k.startswith('resource')})


def variables(source, values, used, aliases=None, flags=None):
    """Resolve unambiguous aliases and numeric boolean assignments in dependency order."""
    result = cover.derived_values(source, values)
    definitions = defaultdict(set)
    root = namespace(source)
    for key, expr in ((ini.variable(c.op[1:], section.scope, root), c.arg) for section in ini.own(source)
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
            if not {ini.variable(k, root, root) for k in VAR.findall(expr)} <= result.keys():
                continue
            value = evaluate.expression(expr, result, root, root=root)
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
