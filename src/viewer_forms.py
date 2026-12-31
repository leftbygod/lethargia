"""Resolve form alternatives within one mod, using only declarative INI data."""
import array
import itertools
import re
from collections import defaultdict
from dataclasses import dataclass, field

import library
import modelcover as cover
import viewer_rules as rules
from wuwa import ini


@dataclass
class Profile:
    flags: dict = field(default_factory=dict)
    aliases: dict = field(default_factory=dict)
    inactive: set = field(default_factory=set)
    materials: dict = field(default_factory=dict)
    partial: bool = False
    adjustable: set = field(default_factory=set)


def bank_branches(source):
    for section in ini.own(source):
        commands = section.commands
        for index, command in enumerate(commands):
            if command.op != 'if':
                continue
            selector = re.fullmatch(r'\$(\w+)\s*==\s*([012])', command.arg)
            if not selector:
                continue
            branches = [{}, {}]
            side = 0
            for item in commands[index+1:]:
                if item.op == 'else' and not side:
                    side = 1
                elif item.op == 'endif' and side:
                    yield *selector.groups(), *branches
                    break
                elif item.op.startswith('$') and re.fullmatch(r'\$\w+', item.arg):
                    branches[side][item.op[1:]] = item.arg[1:]
                else:
                    break


def exchanged_banks(source, values, used):
    """Recognize a two-way scalar exchange and its matched save/restore route."""
    scope = rules.namespace(source)
    if not scope:
        return []
    sections = [s for s in ini.program(source) if s.scope == scope]
    for exchange in sections:
        if not exchange.name.startswith('commandlist'):
            continue
        commands = exchange.commands
        pairs = {}
        selector = None
        for i, item in enumerate(commands):
            key = item.op[1:]
            if item.op.startswith('$') and item.arg.replace(' ', '') == '3-'+item.op:
                selector = key
            if i < 2:
                continue
            save, copy = commands[i-2:i]
            if (save.op.startswith('$') and copy.op.startswith('$') and item.op.startswith('$')
                    and copy.op[1:] in used and save.arg == copy.op and copy.arg == item.op
                    and item.arg == save.op and {key, copy.op[1:]} <= values.keys()):
                pairs[copy.op[1:]] = key
        if len(pairs) < 2 or values.get(selector) not in (1, 2):
            continue
        if any(target == spare for target, spare in pairs.items()):
            continue
        # A temporary draw override must save the active value before loading
        # the other bank and restore it from the very same array element.
        saves = {}
        restores = set()
        for block in sections:
            if not block.name.startswith('commandlist'):
                continue
            for item in block.commands:
                if item.op[1:] in pairs and '[' in item.arg:
                    restores.add((item.op, item.arg))
            for prev, item in zip(block.commands, block.commands[1:]):
                if (item.op[1:] in pairs and item.arg == '$'+pairs[item.op[1:]]
                        and prev.arg == item.op and re.fullmatch(r'\$\w+\[\d+\]', prev.op)):
                    saves[item.op] = prev.op
        if sum((key, slot) in restores for key, slot in saves.items()) < 2:
            continue
        gates = set()
        for block in sections:
            if not any(c.op == 'run' and c.arg == exchange.name for c in block.commands):
                continue
            writes = {(c.op[1:], c.arg) for c in block.commands if c.op.startswith('$')}
            gates.update(k for k, v in writes if v == '1' and (k, '0') in writes
                         and values.get(k) == 0 and k not in used)
        gates &= {k for s in sections if s.name.startswith('key')
                  for k in rules.VAR.findall(s.fields.get('condition', ''))}
        if len(gates) != 1:
            continue
        gate = gates.pop()
        # Preview one chosen bank. The game selects it by observing multiple
        # frames, which is unavailable in the bind pose.
        return [Profile({selector: index, gate: 1, **{
            target: values[spare] for target, spare in pairs.items() if index != values[selector]
        }}, adjustable=set(pairs)) for index in (1, 2)]
    return []


def banks(source, values):
    """Match two outfits copied into the same set of active draw variables."""
    used = rules.dependencies(source)[1]
    sections = ini.own(source)
    for selector, number, first, second in bank_branches(source):
        base = 0 if number == '0' else 1
        if values.get(selector) not in (base, base + 1):
            continue
        if number == '2':
            first, second = second, first
        pairs = {}
        for target in first.keys() & second.keys() & used:
            left, right = first[target], second[target]
            if left != right and {left, right} <= values.keys():
                pairs[target] = (left, right)
        if len(pairs) < 2:
            continue
        flags = {selector}
        keys = defaultdict(set)
        members = {name: index for pair in pairs.values() for index, name in enumerate(pair)}
        for section in sections:
            if not section.name.startswith('key'):
                continue
            targets = {c.op[1:] for c in section.commands if c.op.startswith('$')}
            for flag, value in re.findall(r'\$(\w+)\s*==\s*([012])\b', section.fields.get('condition', '')):
                for name in targets & members.keys():
                    if int(value) == base + members[name]:
                        keys[flag].add(members[name])
        flags.update(k for k, seen in keys.items() if len(seen) == 2)
        copies = [(c.op[1:], c.arg[1:]) for s in sections for c in s.commands
                  if c.op.startswith('$') and re.fullmatch(r'\$\w+', c.arg)]
        selectors = {k for s in sections for c in s.commands if c.op == 'if'
                     for k, n in re.findall(r'\$(\w+)\s*==\s*(\d+)\b', c.arg) if int(n) == base + 1}
        for _ in range(4):
            flags.update(b for a, b in copies if a in flags and b in values and b in selectors)
        return [Profile(dict.fromkeys(flags, base + i),
                        {k: v[i] for k, v in pairs.items()},
                        {v[1-i] for v in pairs.values()}) for i in range(2)]
    return exchanged_banks(source, values, used)


def counters(source, profile):
    """Recognize bounded increment/reset pairs referenced by a key."""
    if not profile.aliases:
        return
    for section in ini.own(source):
        if not section.name.startswith('key'):
            continue
        fields = section.fields
        if 'run' not in fields or 'key' not in fields:
            continue
        target = ini.lookup(source, section, fields['run'])
        if not target:
            continue
        commands = target.commands
        for name, variable in profile.aliases.items():
            key = '$' + variable
            for index in range(len(commands)-3):
                inc, test, reset, end = commands[index:index+4]
                if (inc.op != key or inc.arg.replace(' ', '') != key+'+1' or test.op != 'if'
                        or reset.op != key or reset.arg != '0' or end.op != 'endif'):
                    continue
                match = re.fullmatch(re.escape(key) + r'\s*>\s*(\d{1,2})', test.arg)
                if match and int(match[1]) > 0:
                    states = [(str(i),) for i in range(int(match[1]) + 1)]
                    yield name, library.pretty_key(fields['key']), (key,), states, section.scope, ''


def mesh_guard(source):
    """A whole body must be gated by one common selector, including nested draws."""
    common = None
    for section in ini.components(source):
        for command, guards in ini.guarded(source, section):
            if command.op != 'drawindexed':
                continue
            active = {pair for guard in guards if '||' not in guard
                      for pair in re.findall(r'\$([\w\\]+)\s*==\s*(\d+)\b', guard)}
            common = active if common is None else common & active
            if not common:
                return
    return common


def alternatives(options):
    """Only separate complete bodies with distinct object IDs and exclusive guards."""
    if len(options) < 2:
        return []
    groups = defaultdict(dict)
    for size, mesh, source in options:
        ident = cover.component_id(source)
        if not ident or size < options[0][0] * .4 or len(ini.components(source)) < 2:
            continue
        guards = mesh_guard(source)
        if not guards:
            continue
        for key, value in guards:
            if '\\' not in key and not rules.namespace(source):
                continue
            scope = key if '\\' in key else (rules.namespace(source), key)
            group = groups[scope]
            number = int(value)
            if number in group:
                group[number] = None
            else:
                group[number] = (mesh, ident, key)
    for group in groups.values():
        if not 2 <= len(group) <= 8 or not all(group.values()):
            continue
        if not any(item[0] is options[0][1] for item in group.values()):
            continue
        if len({item[1] for item in group.values()}) != len(group):
            # Two bodies can replace the same object under a shared external selector.
            selector = next(iter(group.values()))[2]
            if not selector.startswith('\\') or len({item[0] / 'Position.buf' for item in group.values()}) != len(group):
                continue
            if not any(section.scope == selector.rpartition('\\')[0].strip('\\')
                       and any(c.op.endswith('$' + selector.rpartition('\\')[2]) and c.op.startswith('global')
                               for c in section.commands)
                       for section in ini.program(options[0][2])):
                continue
        # A weapon or a head attachment can have its own object hash and
        # conditional draws. Require the extent of a complete body as well.
        for mesh, _, _ in group.values():
            positions = array.array('f', (mesh / 'Position.buf').read_bytes())
            heights = positions[2::3]
            if not heights or min(heights) > 20 or max(heights) - min(heights) < 90:
                break
        else:
            return [(mesh, Profile({key: value})) for value, (mesh, _, key) in sorted(group.items())]
    return []


def object_layout(source):
    guid = rules.local_values(source, {}).get('object_guid')
    ident = cover.component_id(source)
    if guid is None or not ident:
        return
    components = {}
    for section in ini.components(source):
        fields = section.fields
        index = fields.get('match_first_index', '')
        count = fields.get('match_index_count', '')
        if index.isdecimal() and count.isdecimal():
            components[section.component] = (index, count)
    if components:
        return ident, str(int(guid)), components


def diffuse_filters(source):
    result = {}
    for section in ini.own(source):
        name = section.name
        if not name.startswith('filter') or re.search(r'(?:lod\d*|mask|cutout|normal|lightmap|effect|_fx|_n_|_l_)', name):
            continue
        fields = section.fields
        digest = fields.get('match_dhash', '')
        if re.fullmatch(r'[a-f0-9]{16}', digest) and fields.get('match_format', '').endswith('_srgb'):
            result[name] = digest
    return result


def hash_roles(source, local=False):
    """Map original filter IDs to a form only when the two branches agree."""
    filters = diffuse_filters(source)
    roles = defaultdict(set)
    for section in ini.components(source):
        tests = defaultdict(dict)
        for command, guards in ini.guarded(source, section):
            if command.op.startswith('$') and command.arg in ('1', '2'):
                for guard in guards:
                    for name in re.findall(r'->hammingdistance\((filter\w+)\)\s*==\s*0\b', guard):
                        if name in filters:
                            tests[command.op][name] = int(command.arg) - 1
            if local and command.op.startswith('ps-t[') and command.arg.startswith('ref resource'):
                name = command.op[5:-1].strip()
                pair = re.fullmatch(r'(filter\w+?)(form[12]|first|second)(?:hd\d+)?', name)
                if pair and name in filters:
                    tests[pair[1]][name] = int(pair[2] in ('form2', 'second'))
        for group in tests.values():
            if set(group.values()) == {0, 1}:
                for name, index in group.items():
                    roles[section.component, filters[name]].add(index)
    return roles


def metadata_files(path):
    """Only inspect INI metadata, never sibling geometry or DDS files."""
    for sibling in library.dirs(path.parent)[:32]:
        if sibling == path:
            continue
        for ini in itertools.islice(library.inis(sibling), 16):
            if ini.stat().st_size <= 1_500_000:
                yield ini


def hash_profiles(path, mesh, source, slots):
    """Resolve colour pairs from the selected mod. Other INIs only identify the
    native hash, and only for the same object and original draw layout."""
    filters = diffuse_filters(source)
    if len(filters) < 2:
        return []
    used = {(comp, key, value) for comp, bound in slots.values()
            for key, value in bound.items() if key in filters and value in mesh.refs}
    components = defaultdict(set)
    for comp, key, _ in used:
        components[comp].add(filters[key])
    if not any(len(hashes) >= 2 for hashes in components.values()):
        return []
    roles = hash_roles(source, local=True)
    layout = object_layout(source)
    if layout:
        for file in metadata_files(path):
            library.safe(file, path.parent)
            info = file.stat()
            text = cover.read_declarations(file, info.st_size, info.st_mtime_ns)
            if cover.component_id(text) != layout[0] or object_layout(text) != layout:
                continue
            for key, values in hash_roles(text).items():
                roles[key].update(values)
    pairs = defaultdict(lambda: defaultdict(set))
    for comp, key, name in used:
        matches = roles.get((comp, filters[key]))
        if matches and len(matches) == 1:
            pairs[comp][next(iter(matches))].add(name)
    profiles = [Profile(), Profile()]
    for comp, group in pairs.items():
        if set(group) != {0, 1} or any(len(names) != 1 for names in group.values()):
            continue
        names = [next(iter(group[i])) for i in range(2)]
        if mesh.refs[names[0]] == mesh.refs[names[1]]:
            continue
        for name in names:
            file = mesh.refs[name]
            record = cover.dds_record(file, path)
            if not record or cover.classify_map(cover.decode_map(file, record, 64)) != 'base':
                break
        else:
            for index in range(2):
                profiles[index].materials[comp] = names[index]
    if not profiles[0].materials:
        return []
    for profile in profiles:
        profile.partial = bool(pairs.keys() - profile.materials.keys())
    return profiles
