"""Interpret only the numeric, binding and draw subset of WWMI declarations."""
from dataclasses import dataclass
import operator
import re

from . import ini

FILTER_ROLE = re.compile(r'filter(?:_c\d+)?_([dlmn])(?:_|$)')
COMPARE = {'==': operator.eq, '!=': operator.ne, '>': operator.gt,
           '<': operator.lt, '>=': operator.ge, '<=': operator.le}
TOKEN = re.compile(r'\s*(\$\w[\w\\]*|\$\\[\w\\]+|ps-t\d+->hammingdistance\(filter[\w\\.-]+\)|'
                   r'(?:ps-t|o)\d+->(?:format|width|height)|ps->srv_type\(\d+\)|'
                   r'ps-t\d+|o\d+|ps\b|resource[\w\\.-]+|null|[-+]?(?:\d+(?:\.\d*)?|\.\d+)|'
                   r'===|!==|==|!=|>=|<=|&&|\|\||[!<>()])')
PRESENT = object()
FORMAT_TEST = re.compile(r'((?:ps-t|o)\d+)->format\s*={2,3}\s*(\d+)\b')
POOL = re.compile(r'#poolmergedskeleton\[\$draw_instance_id\]\s*(==|!==|!=)\s*-1')


def expression(text, values, scope='', slots=None, formats=None, root=None):
    """Unknown engine inputs propagate through three-valued boolean logic."""
    # A preview has one initialized skeleton, irrespective of the GPU pool.
    pool = POOL.fullmatch(text)
    if pool:
        return pool[1] != '=='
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
            if root is not None:
                return values.get(ini.variable(key, scope, root))
            if key in values:
                return values[key]
            if key.startswith('\\') and key.rpartition('\\')[0].strip('\\') == scope:
                key = key.rpartition('\\')[2]
            return values.get(key)
        if '->hammingdistance(' in token:
            return (slots or {}).get(token)
        if token.endswith('->format'):
            slot = token[:-8].removeprefix('ps-t')
            value = (formats or {}).get(slot)
            if value is None and formats:
                return 0
            return int(value) if value is not None else None
        if token.endswith(('->width', '->height')):
            return 1024 if formats else None
        if token.startswith('ps->srv_type'):
            return int('ps-t' + token[13:-1] in slots) if slots is not None else None
        if token == 'ps':
            return 0 if formats else None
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
    color_slot: str | None = None
    channels: tuple = ()

    @property
    def key(self):
        return f'{self.first} {self.count}'


def filters(source):
    return {s.name for s in ini.own(source) if s.name.startswith('filter')
            and not FILTER_ROLE.match(s.name) and any(
                c.op == 'match_format' and c.arg.endswith('_srgb') for c in s.commands)}


def bind(target, key, value):
    if key == 'diffuse':
        target.pop('lookup', None)
    target.pop(key, None)
    if value and value != 'null':
        target[key] = value


def pass_layouts(source, section):
    """Bounded surface candidates from the predicates reachable by this draw.

    Keep each signature intact. A user condition is evaluated by execute()
    with the actual state, including in calls and local predicate aliases.
    """
    layouts = {}
    predicates = set()
    for command, guards in ini.guarded(source, section):
        predicates.update(guards)
        if command.op.startswith(('$', 'local $')):
            predicates.add(command.arg)
    for predicate in sorted(predicates):
        # Expand a parenthesized alternative while retaining the surrounding
        # conjunction. In particular a PS slot can have two valid formats.
        clauses = [predicate]
        for _ in range(4):
            expanded = []
            for clause in clauses:
                group = re.search(r'\(([^()]*\|\|[^()]*)\)', clause)
                if group:
                    expanded.extend(clause[:group.start()] + item + clause[group.end():]
                                    for item in group[1].split('||')[:4])
                else:
                    expanded.append(clause)
            if expanded == clauses:
                break
            clauses = expanded[:8]
        for clause in (item for group in clauses for item in group.split('||')):
            tests = {slot.removeprefix('ps-t'): code for slot, code in FORMAT_TEST.findall(clause)}
            if not tests:
                continue
            layouts[tuple(sorted(tests.items()))] = tests
    # Prefer the surface pass over single-slot outline and effect passes.
    ranked = sorted(layouts.values(), key=lambda layout: (
        '99' in layout.values(), layout.get('0') != '91', layout.get('3') == '99',
        sum(key.isdigit() and int(key) < 4 for key in layout), -len(layout)), reverse=True)
    for layout in ranked[:8]:
        yield layout


class Evaluation:
    def __init__(self, source, values, formats=None, all_ranges=False, locked=()):
        self.source = source
        self.sections = ini.program(source)
        self.roots = ini.own(source)
        self.scope = next((s.scope for s in self.roots if s.scope), '')
        self.values = dict(values)
        self.formats = formats or {}
        self.color_slot = None
        self.locked = set(locked)
        self.all_ranges = all_ranges
        self.draws = []
        self.refs = set()
        self.overrides = {}
        self.texture_hashes = {}
        self.filter_index = {}
        self.diagnostics = set()
        self.diagnostics.update('malformed declaration: ' + name for name, _ in ini.preview_initializers(source))
        self.steps = 0
        self.calls = {}
        # A generated buffer declared as a copy is available in the bind pose.
        self.generated = {c.op: PRESENT for s in self.roots for c in s.commands
                          if c.op.startswith('resource') and c.arg.startswith('copy resource')}
        for section in self.sections:
            if section.name.startswith('filter'):
                self.filter_index.setdefault(section.name, []).append(section)
                if ini.qualified(section) != section.name:
                    self.filter_index.setdefault(ini.qualified(section), []).append(section)
            if section.name.startswith('resource'):
                digest = re.search(r'\bd=([0-9a-f]{16})\b', section.fields.get('filename', ''))
                if digest:
                    self.texture_hashes[ini.qualified(section)] = int(digest[1], 16)
                    if section.file == getattr(source, 'file', ''):
                        self.texture_hashes[section.name] = int(digest[1], 16)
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
            if self.formats or not section.name.startswith('textureoverride'):
                self.execute_root(section)
                continue
            layouts = list(pass_layouts(self.source, section))
            if not layouts:
                self.execute_root(section)
                continue
            initial = self.values.copy()
            start = len(self.draws)
            best = None
            prior_refs = self.refs.copy()
            prior_overrides = self.overrides.copy()
            # Select one coherent execution, never splice bindings from two passes.
            for layout in layouts:
                self.formats = layout
                self.values = initial.copy()
                self.refs = prior_refs.copy()
                self.overrides = prior_overrides.copy()
                self.execute_root(section)
                draws = self.draws[start:]
                del self.draws[start:]
                score = (sum(d.count for d in draws if d.bindings),
                         sum(d.count for d in draws), len(self.refs))
                if best is None or score > best[0]:
                    best = score, draws, self.values, self.refs, self.overrides
            self.formats = {}
            self.draws.extend(best[1])
            self.values = best[2]
            self.refs = best[3]
            self.overrides = best[4]
            self.diagnostics.add('inferred surface pass')
        return self

    def execute_root(self, section):
        self.component = section.component
        self.root_section = section
        color_slots = [slot for slot, code in self.formats.items() if slot.isdecimal() and code == '99']
        self.color_slot = color_slots[0] if len(color_slots) == 1 else None
        self.slots = {key: PRESENT for key in ('o0', 'o1', 'o2', 'ps-t0', 'ps-t1', 'ps-t2', 'ps-t3')}
        self.slots.update(self.generated)
        self.initial = self.slots.copy()
        self.initial_bindings = {}
        self.aliases = {}
        self.bindings = {}
        self.execute(section, (), (), 1.0)

    def execute(self, section, stack, trace, opacity):
        if len(stack) >= 24 or section in stack:
            self.diagnostics.add('recursive call')
            return
        stack = stack + (section,)
        conditions = []
        enabled = True
        local = {ini.variable(c.op[7:], section.scope, self.scope): None
                 for c in section.commands if c.op.startswith('local $')}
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
                if '->hammingdistance(' in arg:
                    self.distances(section, arg)
                test = True if op == 'else' else expression(
                    arg, self.values | local, section.scope, self.slots, self.formats, self.scope)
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
                    targets = self.calls.get(arg, ())
                    local_targets = [s for s in targets if s.file == section.file and s.name == arg]
                    if not local_targets:
                        local_targets = [s for s in targets if ini.qualified(s) == arg or s.scope == section.scope]
                    if len(local_targets) != 1:
                        self.diagnostics.add(arg)
                        continue
                    target = local_targets[0]
                    if arg.startswith('commandlist\\siblingdhash\\'):
                        if enabled:
                            self.lookup_material(target, stack, origin)
                        continue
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
                    buffers = tuple((k, self.slots[k]) for k in ('ib', 'vb0', 'vb2')
                                    if k in self.slots and self.slots[k] is not PRESENT)
                    channels = tuple(v for k,v in self.slots.items() if k.startswith('channel:'))
                    self.draws.append(Draw(origin, self.component, start, count, base,
                                           tuple(self.bindings.items()), opacity, buffers, self.color_slot, channels))
            elif op.startswith(('$', 'local $')):
                key = ini.variable(op.split('$', 1)[1], section.scope, self.scope)
                if key not in self.locked:
                    if '->hammingdistance(' in arg:
                        self.distances(section, arg)
                    result = expression(arg, self.values | local, section.scope, self.slots, self.formats, self.scope)
                    if result is not None:
                        (local if key in local else self.values)[key] = result
            elif op.startswith(('resource', 'ps-t', 'vb', 'ib', 'this')):
                self.assign(section, op, arg)
        if conditions:
            self.diagnostics.add('missing endif')

    def lookup_material(self, target, stack, origin):
        """Resolve a sibling lookup at its call site, isolating its temporary
        slots and draw commands from the owning mesh."""
        saved = (self.slots, self.bindings, self.aliases, self.values,
                 self.initial, self.initial_bindings, self.refs, self.overrides)
        self.slots, self.bindings, self.aliases = {}, {}, {}
        self.initial, self.initial_bindings, self.refs, self.overrides = {}, {}, set(), {}
        self.values = self.values.copy()
        start = len(self.draws)
        self.execute(target, stack, origin, 1.0)
        del self.draws[start:]
        candidates = {name for slot, name in self.bindings.items()
                      if slot == 'diffuse' or slot.startswith('filter')}
        (self.slots, self.bindings, self.aliases, self.values,
         self.initial, self.initial_bindings, self.refs, self.overrides) = saved
        if len(candidates) == 1:
            resource = candidates.pop()
            bind(self.bindings, 'diffuse', resource)
            # Provenance travels with this binding through save/restore and
            # is cleared by any subsequent diffuse assignment.
            bind(self.bindings, 'lookup', resource)
        else:
            self.diagnostics.add('ambiguous lookup: ' + target.name)

    def filter_for(self, section, name):
        declarations = self.filter_index.get(name, ())
        local = [s for s in declarations if s.file == section.file]
        if not local:
            local = [s for s in declarations if s.scope == section.scope or ini.qualified(s) == name]
        return local[0] if len(local) == 1 else None

    def distances(self, section, arg):
        for token in re.findall(r'ps-t\d+->hammingdistance\(filter[\w\\.-]+\)', arg):
            slot, name = token[:-1].split('->hammingdistance(')
            self.slots.pop(token, None)
            source = self.texture_hashes.get(self.slots.get(slot))
            target = self.filter_for(section, name)
            if target and source is not None:
                digest = target.fields.get('match_dhash', '')
                if re.fullmatch(r'[0-9a-f]{16}', digest):
                    self.slots[token] = (source ^ int(digest, 16)).bit_count()

    def assign(self, section, op, arg):
        name = arg.removeprefix('ref ').strip()
        value = self.aliases.get(name, self.slots.get(name, name))
        if name.startswith(('ps-t', 'vb', 'ib')) and name not in self.slots:
            value = None
        if (name.startswith('resource') and section.scope and section.file != self.roots[0].file
                and '\\' not in name):
            qualified = 'resource\\' + section.scope + '\\' + name[8:]
            value = self.aliases.get(qualified, self.slots.get(qualified, qualified))
        if op == 'this':
            if isinstance(value, str) and value.startswith('resource'):
                self.refs.add(value)
                digest = getattr(self, 'root_section', section).fields.get('hash', '')
                if re.fullmatch(r'[0-9a-f]{8}', digest):
                    self.overrides[digest] = self.overrides.get(digest, frozenset()) | {value}
            return
        if op.startswith('resource') and op != 'resource\\rabbitfx\\diffuse':
            if section.scope and section.file != self.roots[0].file and '\\' not in op:
                op = 'resource\\' + section.scope + '\\' + op[8:]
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
            elif not role:
                declaration = self.filter_for(section, name)
                if not declaration:
                    return
                fields = declaration.fields
                digest = fields.get('match_dhash')
                if digest and not re.fullmatch(r'[a-f0-9]{16}', digest):
                    self.diagnostics.add('invalid dHash: ' + name)
                    return
                if fields.get('match_format', '').endswith('_srgb') or (
                        digest and not fields.get('match_format')):
                    key = declaration.name if declaration.file == self.roots[0].file else ini.qualified(declaration)
                    bind(self.bindings, key, value if isinstance(value, str) else None)
                elif digest and fields.get('match_format', '').endswith('_unorm'):
                    # Keep non-colour channels out of the diffuse candidates.
                    # They follow snapshot/restore and the selected pass.
                    bind(self.slots, 'channel:' + ini.qualified(declaration),
                         value if isinstance(value, str) else None)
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
