"""Resolve form alternatives within one mod, using only declarative INI data."""
import array
import itertools
import re
from collections import defaultdict
from dataclasses import dataclass, field

import library
import modelcover as cover
import viewer_rules as rules


@dataclass
class Profile:
    flags: dict = field(default_factory=dict)
    aliases: dict = field(default_factory=dict)
    inactive: set = field(default_factory=set)
    materials: dict = field(default_factory=dict)
    partial: bool = False


def banks(source, values):
    """Match two outfits copied into the same set of active draw variables."""
    if 'else' not in source:
        return []
    used = rules.dependencies(source)[1]
    clean = re.sub(r'(?m)[ \t]*;.*$', '', source)
    assignments = r'((?:[ \t]*\$\w+[ \t]*=[ \t]*\$\w+[ \t]*\r?\n)+)'
    branches = (r'(?m)^[ \t]*if[ \t]+\$(\w+)[ \t]*==[ \t]*([012])[ \t]*\r?\n'
                + assignments + r'[ \t]*else[ \t]*\r?\n' + assignments + r'[ \t]*endif\b')
    for selector, number, yes, no in re.findall(branches, clean):
        base = 0 if number == '0' else 1
        if values.get(selector) not in (base, base + 1):
            continue
        first, second = (dict(re.findall(r'\$(\w+)\s*=\s*\$(\w+)', block))
                         for block in (yes, no))
        if number == '2':
            first, second = second, first
        pairs = {}
        for target in first:
            if target not in second or target not in used:
                continue
            left, right = first[target], second[target]
            if left == right or not {left, right} <= values.keys():
                continue
            if (right == re.sub(r'_f1$', '', left) + '_f2' or
                    (left.endswith('_' + target) and right.endswith('_' + target))):
                pairs[target] = (left, right)
        if len(pairs) < 2:
            continue
        # The edit key and the draw pass may refer to different copies of
        # the same selector. Require both key banks to agree on the mapping.
        flags = {selector}
        keys = defaultdict(set)
        members = {name: index for pair in pairs.values() for index, name in enumerate(pair)}
        for block in re.findall(r'(?ms)^[ \t]*\[key[^\]]*\](.*?)(?=^[ \t]*\[|\Z)', clean):
            targets = set(re.findall(r'(?m)^[ \t]*\$(\w+)\s*=', block))
            for flag, value in re.findall(r'\$(\w+)\s*==\s*([012])\b', block):
                for name in targets & members.keys():
                    if int(value) == base + members[name]:
                        keys[flag].add(members[name])
        flags.update(k for k, seen in keys.items() if len(seen) == 2)
        # Follow direct copies between the edit, draw and material selectors.
        copies = re.findall(r'(?m)^[ \t]*\$(\w+)\s*=\s*\$(\w+)[ \t]*\r?$', clean)
        for _ in range(4):
            flags.update(b for a, b in copies if a in flags and b in values and
                         re.search(r'\$' + b + r'\s*==\s*' + str(base + 1) + r'\b', clean))
        return [Profile(dict.fromkeys(flags, base + i),
                        {k: v[i] for k, v in pairs.items()},
                        {v[1-i] for v in pairs.values()}) for i in range(2)]
    return []


def counters(source, profile):
    """Recognize bounded increment/reset pairs referenced by a key."""
    if not profile.aliases:
        return
    sections = dict(re.findall(r'(?ms)^[ \t]*\[([^\]]+)\](.*?)(?=^[ \t]*\[|\Z)', source))
    for section, block in sections.items():
        if not section.startswith('key'):
            continue
        command = re.search(r'(?m)^[ \t]*run\s*=\s*(commandlist\w+)\s*$', block)
        key = re.search(r'(?m)^[ \t]*key\s*=\s*([^;\r\n]+)', block)
        if not command or not key:
            continue
        body = sections.get(command[1], '')
        for target, name in profile.aliases.items():
            match = re.search(r'\$' + name + r'\s*=\s*\$' + name + r'\s*\+\s*1\s*'
                              r'if\s+\$' + name + r'\s*>\s*(\d{1,2})\s*'
                              r'\$' + name + r'\s*=\s*0\s*endif\b', body)
            if match and int(match[1]) > 0:
                states = [(str(i),) for i in range(int(match[1]) + 1)]
                yield target, library.pretty_key(key[1]), ('$' + name,), states, rules.namespace(source), ''


def mesh_guard(source):
    """A whole body must be gated by one common selector, not a draw toggle."""
    stack = []
    common = None
    for raw in source.splitlines():
        line = raw.partition(';')[0].strip()
        if line.startswith('['):
            stack.clear()
        elif line.startswith('if '):
            stack.append(set(re.findall(r'\$([\w\\]+)\s*==\s*(\d+)\b', line)) if '||' not in line else set())
        elif line.startswith(('else', 'elif')) and stack:
            stack[-1].clear()
        elif line == 'endif' and stack:
            stack.pop()
        elif line.startswith('drawindexed'):
            active = set().union(*stack)
            common = active if common is None else common & active
            if not common:
                return
    if common:
        return common


def alternatives(options):
    """Only separate complete bodies with distinct object IDs and exclusive guards."""
    if len(options) < 2:
        return []
    groups = defaultdict(dict)
    for size, mesh, source in options:
        ident = cover.component_id(source)
        if not ident or size < options[0][0] * .4 or source.count('[textureoverridecomponent') < 2:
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
                group[number] = (mesh, ident, key.split('\\')[-1])
    for group in groups.values():
        if not 2 <= len(group) <= 8 or not all(group.values()):
            continue
        if not any(item[0] is options[0][1] for item in group.values()):
            continue
        if len({item[1] for item in group.values()}) != len(group):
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
    guid = re.search(r'(?m)^[ \t]*global\s+\$object_guid\s*=\s*(\d+)\b', source)
    ident = cover.component_id(source)
    if not guid or not ident:
        return
    components = {}
    for comp, body in re.findall(r'(?ms)^[ \t]*\[textureoverridecomponent(\d+)\]'
                                 r'([^\n]*\n.*?)(?=^[ \t]*\[|\Z)', source):
        index = re.search(r'(?m)^\s*match_first_index\s*=\s*(\d+)', body)
        count = re.search(r'(?m)^\s*match_index_count\s*=\s*(\d+)', body)
        if index and count:
            components[comp] = (index[1], count[1])
    if components:
        return ident, guid[1], components


def diffuse_filters(source):
    """Only original sRGB hash declarations. Exclude masks and non-colour passes."""
    result = {}
    for name, body in re.findall(r'(?ms)^[ \t]*\[(filter\w+)\]([^\n]*\n.*?)(?=^[ \t]*\[|\Z)', source):
        if re.search(r'(?:lod\d*|mask|cutout|normal|lightmap|effect|_fx|_n_|_l_)', name):
            continue
        match = re.search(r'(?m)^\s*match_dhash\s*=\s*([a-f0-9]{16})\b', body)
        if match and re.search(r'(?m)^\s*match_format\s*=\s*\w+_srgb\b', body):
            result[name] = match[1]
    return result


def hash_roles(source, local=False):
    """Map original filter IDs to a form only when the two branches agree."""
    filters = diffuse_filters(source)
    roles = defaultdict(set)
    for comp, body in re.findall(r'(?ms)^[ \t]*\[textureoverridecomponent(\d+)\]'
                                 r'([^\n]*\n.*?)(?=^[ \t]*\[|\Z)', source):
        tests = defaultdict(dict)
        for condition, target, value in re.findall(
                r'(?m)^[ \t]*(?:if|elif|else if)\s+([^\n;]*hammingdistance[^\n;]*)\s*\n'
                r'[ \t]*\$(\w+)\s*=\s*([12])\b', body):
            for name in re.findall(r'->hammingdistance\((filter\w+)\)\s*==\s*0\b', condition):
                if name in filters:
                    tests[target][name] = int(value) - 1
        if local:
            # Standalone exports can name their two bound form filters directly.
            names = re.findall(r'ps-t\[(filter\w+)\]\s*=\s*ref\s+resource', body)
            for name in names:
                pair = re.fullmatch(r'(filter\w+?)(form[12]|first|second)(?:hd\d+)?', name)
                if pair and name in filters:
                    tests[pair[1]][name] = int(pair[2] in ('form2', 'second'))
        for group in tests.values():
            if set(group.values()) != {0, 1}:
                continue
            for name, index in group.items():
                roles[comp, filters[name]].add(index)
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
        for ini in metadata_files(path):
            library.safe(ini, path.parent)
            text = library.read(ini).lower()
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
