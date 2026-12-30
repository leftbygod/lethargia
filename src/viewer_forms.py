"""Resolve form alternatives within one mod, using only declarative INI data."""
import array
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
