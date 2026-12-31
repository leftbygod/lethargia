"""Interpret only the numeric, binding and draw subset of WWMI declarations."""
from dataclasses import dataclass
import operator
import re

from . import ini

FILTER_ROLE = re.compile(r'filter(?:_c\d+)?_([dlmn])(?:_|$)')
COMPARE = {'==': operator.eq, '!=': operator.ne, '>': operator.gt,
           '<': operator.lt, '>=': operator.ge, '<=': operator.le}
TOKEN = re.compile(r'\s*(\$\w[\w\\]*|\$\\[\w\\]+|ps-t\d+->format|ps->srv_type\(\d+\)|'
                   r'ps-t\d+|o\d+|resource[\w\\.-]+|null|[-+]?(?:\d+(?:\.\d*)?|\.\d+)|'
                   r'===|!==|==|!=|>=|<=|&&|\|\||[!<>()])')
PRESENT = object()


def expression(text, values, scope='', slots=None, formats=None):
    """Unknown engine inputs propagate through three-valued boolean logic."""
    if len(text) > 2048:
        return None
    tokens = []
    pos = 0
    while pos < len(text):
        match = TOKEN.match(text, pos)
        if not match:
            return None
        tokens.append(match[1])
        pos = match.end()
    if len(tokens) > 192:
        return None
    tokens.reverse()

    def atom():
        token = tokens.pop()
        if token == '(':
            value = logical_or()
            if tokens.pop() != ')':
                raise ValueError
            return value
        if token == '!':
            value = atom()
            return None if value is None else not value
        if token.startswith('$'):
            key = token[1:]
            if key in values:
                return values[key]
            if key.startswith('\\') and key.rpartition('\\')[0].strip('\\') == scope:
                key = key.rpartition('\\')[2]
            return values.get(key)
        if token.endswith('->format'):
            value = (formats or {}).get(token[4:-8])
            return int(value) if value is not None else None
        if token.startswith('ps->srv_type'):
            return int('ps-t' + token[13:-1] in slots) if slots is not None else None
        if token == 'null':
            return False
        if token.startswith(('ps-t', 'o', 'resource')):
            return token in slots if slots is not None else None
        return float(token)

    def comparison():
        left = atom()
        if tokens and tokens[-1] in (*COMPARE, '===', '!=='):
            op = tokens.pop()
            right = atom()
            if left is None or right is None:
                return None
            return COMPARE[op[:2]](left, right)
        return left

    def logical_and():
        value = comparison()
        while tokens and tokens[-1] == '&&':
            tokens.pop()
            other = comparison()
            value = False if value == 0 or other == 0 else (
                None if value is None or other is None else True)
        return value

    def logical_or():
        value = logical_and()
        while tokens and tokens[-1] == '||':
            tokens.pop()
            other = logical_and()
            value = True if value or other else (None if value is None or other is None else False)
        return value

    try:
        result = logical_or()
        return None if tokens else result
    except (IndexError, ValueError, TypeError, RecursionError):
        return None


@dataclass(frozen=True)
class Draw:
    origin: tuple
    component: str | None
    first: int
    count: int
    base: int
    bindings: tuple
    opacity: float
    buffers: tuple

    @property
    def key(self):
        return f'{self.first} {self.count}'

    @property
    def geometry(self):
        return self.buffers, self.first, self.count, self.base


def filters(source):
    return {s.name for s in ini.own(source) if s.name.startswith('filter')
            and not FILTER_ROLE.match(s.name) and any(
                c.op == 'match_format' and c.arg.endswith('_srgb') for c in s.commands)}


def bind(target, key, value):
    target.pop(key, None)
    if value and value != 'null':
        target[key] = value


class Evaluation:
    def __init__(self, source, values, formats=None, all_ranges=False, locked=()):
        self.sections = ini.program(source)
        self.roots = ini.own(source)
        self.values = dict(values)
        self.formats = formats or {}
        self.locked = set(locked)
        self.all_ranges = all_ranges
        self.filters = filters(source)
        self.draws = []
        self.refs = set()
        self.diagnostics = set()
        self.steps = 0
        self.calls = {}
        # A generated buffer declared as a copy is available in the bind pose.
        self.generated = {c.op: PRESENT for s in self.roots for c in s.commands
                          if c.op.startswith('resource') and c.arg.startswith('copy resource')}
        for section in self.sections:
            if section.name.startswith(('commandlist', 'customshader')):
                for name in {section.name, ini.qualified(section)}:
                    self.calls.setdefault(name, []).append(section)

    def run(self):
        for section in self.roots:
            if section.name.startswith(('resource', 'commandlist', 'customshader', 'key',
                                        'constants', 'filter', 'present', 'shaderoverride')):
                continue
            if not section.name.startswith('textureoverride') and not any(
                    c.op in ('drawindexed', 'run', 'this') for c in section.commands):
                continue
            match = re.match(r'textureoverridecomponent(\d+)', section.name)
            self.component = match[1] if match else None
            self.slots = {key: PRESENT for key in ('o0', 'o1', 'o2', 'ps-t0', 'ps-t1', 'ps-t2', 'ps-t3')}
            self.slots.update(self.generated)
            self.initial = self.slots.copy()
            self.initial_bindings = {}
            self.aliases = {}
            self.bindings = {}
            self.execute(section, (), (), 1.0)
        return self

    def execute(self, section, stack, trace, opacity):
        if len(stack) >= 24 or section in stack:
            self.diagnostics.add('recursive call')
            return
        stack = stack + (section,)
        conditions = []
        enabled = True
        local = {}
        for command in section.commands:
            self.steps += 1
            if self.steps > 250000 or len(self.draws) >= 8192:
                raise ValueError('Command limit')
            op, arg = command.op, command.arg
            if op in ('if', 'elif', 'else'):
                if op == 'if':
                    if len(conditions) >= 48:
                        raise ValueError('Condition depth')
                    parent, available = enabled, True
                elif conditions:
                    parent, available = conditions.pop()
                else:
                    self.diagnostics.add('orphan branch')
                    return
                test = True if op == 'else' else expression(
                    arg, self.values | local, section.scope, self.slots, self.formats)
                if test is None:
                    self.diagnostics.add(arg)
                enabled = parent and available and bool(test)
                conditions.append((parent, available and test is not None and not test))
                continue
            if op == 'endif':
                if not conditions:
                    self.diagnostics.add('orphan endif')
                    return
                enabled = conditions.pop()[0]
                continue
            if not enabled and not (self.all_ranges and op in ('drawindexed', 'run')):
                continue
            origin = trace + ((section.file, section.name, command.line),)
            if op == 'run':
                if arg == 'snapshotinitialtextures' and enabled:
                    self.initial = self.slots.copy()
                    self.initial_bindings = self.bindings.copy()
                elif arg == 'restoreinitialtextures' and enabled:
                    self.slots = self.initial.copy()
                    self.bindings = self.initial_bindings.copy()
                elif arg.startswith(('commandlist', 'customshader')):
                    if arg.startswith('commandlist\\siblingdhash\\'):
                        self.diagnostics.add(arg)
                        continue
                    targets = self.calls.get(arg, ())
                    local_targets = [s for s in targets if s.file == section.file and s.name == arg]
                    if not local_targets:
                        local_targets = [s for s in targets if ini.qualified(s) == arg or s.scope == section.scope]
                    if len(local_targets) != 1:
                        self.diagnostics.add(arg)
                        continue
                    target = local_targets[0]
                    if arg.startswith('customshader'):
                        fields = {c.op: c.arg for c in target.commands}
                        if fields.get('blend') != 'add blend_factor inv_blend_factor':
                            continue
                        try:
                            factors = {float(fields[f'blend_factor[{i}]']) for i in range(3)}
                        except (ValueError, KeyError):
                            continue
                        if len(factors) != 1 or not 0 < next(iter(factors)) < 1:
                            continue
                        shader_opacity = next(iter(factors))
                    else:
                        shader_opacity = opacity
                    if not enabled:
                        saved = (self.slots.copy(), self.bindings.copy(), self.aliases.copy(),
                                 self.values.copy(), self.initial, self.initial_bindings)
                    self.execute(target, stack, origin, shader_opacity)
                    if not enabled:
                        self.slots, self.bindings, self.aliases, self.values, self.initial, self.initial_bindings = saved
            elif op == 'drawindexed':
                match = re.fullmatch(r'(\d+)\s*,\s*(\d+)\s*,\s*(-?\d+)', arg)
                if match and int(match[1]):
                    count, start, base = map(int, match.groups())
                    buffers = tuple((k, v) for k, v in self.slots.items() if k in ('ib', 'vb0', 'vb2'))
                    self.draws.append(Draw(origin, self.component, start, count, base,
                                           tuple(self.bindings.items()), opacity, buffers))
            elif op.startswith(('$', 'local $')):
                key = op.split('$', 1)[1]
                if key not in self.locked:
                    result = expression(arg, self.values | local, section.scope, self.slots, self.formats)
                    if result is not None:
                        (local if op.startswith('local ') else self.values)[key] = result
            elif op.startswith(('resource', 'ps-t', 'vb', 'ib', 'this')):
                self.assign(section, op, arg)
        if conditions:
            self.diagnostics.add('missing endif')

    def assign(self, section, op, arg):
        name = arg.removeprefix('ref ').strip()
        value = self.aliases.get(name, self.slots.get(name, name))
        if name.startswith(('ps-t', 'vb', 'ib')) and name not in self.slots:
            value = None
        if (name.startswith('resource') and section.scope and section.file != self.roots[0].file
                and '\\' not in name and name not in self.aliases):
            value = 'resource\\' + section.scope + '\\' + name[8:] if section.scope else value
        if op == 'this':
            if isinstance(value, str) and value.startswith('resource'):
                self.refs.add(value)
            return
        if op.startswith('resource') and op != 'resource\\rabbitfx\\diffuse':
            self.aliases[op] = value
            bind(self.slots, op, value)
            return
        if op == 'resource\\rabbitfx\\diffuse':
            bind(self.bindings, 'diffuse', value if isinstance(value, str) else None)
            return
        if op.startswith(('vb', 'ib')):
            bind(self.slots, op, value)
            return
        filter_match = re.fullmatch(r'ps-t\[\s*(filter[^\]\s]*)\s*\]', op)
        if filter_match:
            name = filter_match[1]
            role = FILTER_ROLE.match(name)
            if role and role[1] in 'dl':
                bind(self.bindings, 'diffuse' if role[1] == 'd' else 'lightmap', value if isinstance(value, str) else None)
            elif name in self.filters:
                bind(self.bindings, name, value if isinstance(value, str) else None)
            return
        if re.fullmatch(r'ps-t\d+', op):
            bind(self.slots, op, value)
            bind(self.bindings, op[4:], value if isinstance(value, str) else None)
            if op == 'ps-t0' and '2' not in self.bindings and isinstance(value, str) and re.search(r'_d\d*$', value):
                bind(self.bindings, '3', value)


def project(result, slots=None, active_refs=None, opacity=None):
    """Project ordered passes to the single base pass supported by ModelCover."""
    if active_refs is not None:
        active_refs.update(result.refs)
    chosen = {}
    for draw in result.draws:
        old = chosen.get(draw.key)
        if old is None or (draw.component is not None and old.component is None):
            chosen[draw.key] = draw
        elif old.component == draw.component and old.bindings != draw.bindings:
            result.diagnostics.add('competing passes')
    for key, draw in chosen.items():
        if slots is not None:
            slots[key] = draw.component, dict(draw.bindings)
        if opacity is not None and draw.opacity != 1:
            opacity[key] = draw.opacity
    return '\n'.join(chosen)
