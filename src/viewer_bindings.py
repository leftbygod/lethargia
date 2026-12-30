"""Resolve authored material passes for the viewer without running mod commands."""
import array
import hashlib
import re
from collections import defaultdict

import library
import modelcover as cover
import viewer_rules as rules

FORMAT = re.compile(r'ps-t(\d+)->format\s*==\s*(\d+)\b')
ALIAS = re.compile(r'(resource[\w.-]+)\s*=\s*ref\s+(resource[\w.-]+)$')
BIND = re.compile(r'ps-t(\d+)\s*=\s*(?:ref\s+)?(resource[\w.-]+)$')
FILTER = re.compile(r'ps-t\[filter(?:_c\d+)?_d(?:_[\w.-]+)?\]\s*=\s*(?:ref\s+)?(resource[\w.-]+)$')
DRAW = re.compile(r'drawindexed\s*=\s*(\d+)\s*,\s*(\d+)\s*,\s*0$')


def labels(source, flags):
    """Match a selector to named detection signals, not to an assumed order."""
    result = {}
    for key in flags:
        matches = re.findall(r'(?m)^[ \t]*(?:if|else if|elif)\s+\$(\w+)_detected\s*'
                             r'\$\s*' + key + r'\s*=\s*(\d+)\b', source)
        if len({v for _, v in matches}) >= 2:
            result.update((name, int(v) == flags[key]) for name, v in matches)
    return result


def surface_layout(lines, signals):
    """Find complementary main passes living in the same component.

    A single format test is insufficient. A named pass must be tied to a
    detected form, and both layouts must bind full sets of texture slots.
    """
    layouts = defaultdict(set)
    marked = set()
    stack = []
    for line in lines:
        if line.startswith(('if ', 'elif ', 'else if ')):
            if not line.startswith('if ') and stack:
                stack.pop()
            stack.append(dict(FORMAT.findall(line)) if '||' not in line else {})
        elif line == 'else' and stack:
            stack[-1] = {}
        elif line == 'endif' and stack:
            stack.pop()
        elif stack:
            tests = {k: v for branch in stack for k, v in branch.items()}
            if tests.get('0') != '98' or tests.get('1') != '77' or '2' not in tests:
                continue
            signature = tests['2']
            binding = BIND.fullmatch(line)
            if binding:
                layouts[signature].add(binding[1])
            flag = re.fullmatch(r'\$(\w+)_pass\s*=\s*1', line)
            if flag:
                for name, active in signals.items():
                    if name in flag[1].split('_'):
                        marked.add((signature, active))
    choices = {k for k, slots in layouts.items() if {'0', '1', '2', '3'} <= slots}
    if len(choices) < 2:
        return {}
    if len(choices) != 2 or not marked:
        return None
    for value, active in marked:
        choices = choices & {value} if active else choices - {value}
    if len(choices) != 1:
        return None
    return {'0': '98', '1': '77', '2': choices.pop()}


def condition(expr, values, layout):
    """Unknown runtime tests have no preview branch, including their else."""
    if '->format' in expr:
        if not layout:
            return None
        def compare(match):
            slot, expected = match.groups()
            if slot not in layout:
                return match[0]
            return '$preview_true' if layout[slot] == expected else '$preview_false'
        expr = FORMAT.sub(compare, expr)
        values = dict(values, preview_true=1, preview_false=0)
    if '->' in expr or '@' in expr:
        return None
    expr = re.sub(r'&&\s*1\s*$', '', expr).strip()
    if not rules.valid_expression(expr) or not set(rules.VAR.findall(expr)) <= values.keys():
        return None
    return cover.enabled(expr, values)


def alias_layout(lines):
    """Only material layouts declared by a local main-pass predicate."""
    for line in lines:
        if not line.startswith('local $') or '->format' not in line:
            continue
        tests = dict(FORMAT.findall(line))
        if tests.get('0') == '77' and tests.get('1') == '99':
            return {'0': '77', '1': '99'}
        if tests.get('0') == '98' and tests.get('2') == '61' and tests.get('3') == '99':
            return {'0': '98', '1': '77', '2': '61', '3': '99'}
    return {}


def binding_inputs(lines, profile):
    """Trace guards of resource assignments, excluding draw-only toggles."""
    stack = []
    used = set()
    definitions = defaultdict(set)
    for line in lines:
        if line.startswith('if '):
            stack.append(set(rules.VAR.findall(line)))
        elif line.startswith(('elif ', 'else if ')) and stack:
            stack[-1].update(rules.VAR.findall(line))
        elif line == 'endif' and stack:
            stack.pop()
        elif ALIAS.fullmatch(line) or BIND.fullmatch(line) or FILTER.fullmatch(line):
            used.update(*stack)
        elif line.startswith('local $'):
            match = re.match(r'local\s+\$(\w+)\s*=\s*(.*)', line)
            if match:
                definitions[match[1]].update(rules.VAR.findall(match[2]))
                definitions[match[1]].update(*stack)
    for _ in range(8):
        before = len(used)
        used.update(*(definitions[key] for key in list(used) if key in definitions))
        if before == len(used):
            break
    return {profile.aliases.get(k, k) for k in used}


def draw_bindings(lines, values, flags, layout):
    """Follow local scalar and resource assignments up to each draw."""
    aliases = {}
    slots = {}
    stack = []
    enabled = True
    for line in lines:
        if line.startswith(('if ', 'elif ', 'else if ')) or line == 'else':
            if line.startswith('if '):
                parent, available = enabled, True
            elif stack:
                parent, available = stack.pop()
            else:
                continue
            expr = line.removeprefix('else ').removeprefix('elif ').removeprefix('if ')
            test = True if line == 'else' else condition(expr, values, layout)
            enabled = parent and available and test is True
            stack.append((parent, available and test is False))
            if len(stack) > 48:
                return
        elif line == 'endif' and stack:
            enabled = stack.pop()[0]
        elif enabled:
            scalar = re.fullmatch(r'(?:local\s+)?\$(\w+)\s*=\s*(.+)', line)
            if scalar and scalar[1] not in flags:
                key, value = scalar.groups()
                if re.fullmatch(r'-?\d+(?:\.\d+)?', value):
                    values[key] = float(value)
                elif re.fullmatch(r'\$\w+', value) and value[1:] in values:
                    values[key] = values[value[1:]]
                elif line.startswith('local ') and layout and layout.get('1') == '99' and (
                        dict(FORMAT.findall(value)) == layout and '||' not in value):
                    values[key] = 1
                else:
                    result = condition(value, values, layout)
                    if result is not None:
                        values[key] = int(result)
            alias = ALIAS.fullmatch(line)
            if alias:
                aliases[alias[1]] = aliases.get(alias[2], alias[2])
            bind = BIND.fullmatch(line)
            if bind:
                slots[bind[1]] = aliases.get(bind[2], bind[2])
            filtered = FILTER.fullmatch(line)
            if filtered:
                slots['diffuse'] = aliases.get(filtered[1], filtered[1])
        draw = DRAW.fullmatch(line)
        if draw:
            yield draw[2] + ' ' + draw[1], slots.copy()


def diffuse(mesh, root, slots, points, decoded):
    """Distinguish a colour atlas from a grayscale mask on the actual UVs."""
    choices = []
    for slot in ('2', '3'):
        name = slots.get(slot)
        path = mesh.refs.get(name)
        if not path:
            continue
        if path not in decoded:
            record = cover.dds_record(path, root, True)
            rgb = cover.decode_map(path, record, 64) if record else None
            decoded[path] = rgb if cover.classify_map(rgb) != 'invalid' else None
        rgb = decoded[path]
        if not rgb or not points:
            continue
        pixels = [rgb[index:index+3] for _, index in points]
        if sum(max(px) - min(px) > 8 for px in pixels) >= len(pixels) * .05:
            choices.append(name)
    return choices[0] if len(choices) == 1 else None


def resolve(root, mesh, source, values, profile, slots, options=()):
    """Replace only proven bindings; retain the shared draw and UV reader."""
    if not profile.flags or len(source) > 700_000:
        return set()
    signals = labels(source, profile.flags)
    decoded = {}
    samples = None
    dependencies = set()
    for comp, body in re.findall(r'(?ms)^[ \t]*\[textureoverridecomponent(\d+)\]'
                                 r'([^\n]*\n.*?)(?=^[ \t]*\[|\Z)', source):
        lines = [line.partition(';')[0].strip() for line in body.splitlines()]
        aliases = {m[1] for line in lines if (m := ALIAS.fullmatch(line))}
        layout = surface_layout(lines, signals)
        if layout is None:
            for command, (component, _) in slots.items():
                if component == comp:
                    slots[command] = comp, {'unresolved': ''}
            continue
        multi_pass = bool(layout)
        indirect = False
        if not multi_pass:
            explicit = any(FILTER.fullmatch(line) for line in lines)
            indirect = any(m[2] in aliases for line in lines if (m := BIND.fullmatch(line)))
            if not indirect and not explicit:
                continue
            layout = alias_layout(lines)
            if not layout and explicit and not indirect:
                # A diffuse dHash filter is explicit evidence of the map role.
                # Only allow the format check surrounding that filter.
                layout = {slot: code for slot, code in FORMAT.findall(body) if code == '99'}
        context = rules.context(source, values)
        affected = False
        for command, bound in draw_bindings(lines, context, profile.flags, layout):
            if command not in slots or slots[command][0] != comp:
                continue
            if multi_pass:
                if samples is None:
                    samples = cover.geometry_samples(mesh, slots)
                name = diffuse(mesh, root, bound, samples.get(comp), decoded)
            else:
                name = next((bound[k] for k in ('diffuse', '3', '1', '0')
                             if k in bound and bound[k] in mesh.refs), None)
            if name:
                slots[command] = comp, dict(bound, diffuse=name)
            elif multi_pass or indirect:
                slots[command] = comp, {'unresolved': ''}
            else:
                continue
            affected = True
        if affected:
            dependencies.update(binding_inputs(lines, profile))
    if signals:
        matched_surfaces(mesh, source, options, signals, values, slots)
    return dependencies


def indexed_uv(mesh, command):
    start, count = map(int, command.split())
    if not 0 < count <= 100_000 or not (mesh / 'TexCoord.buf'):
        return
    with (mesh / 'Index.buf').open('rb') as stream:
        stream.seek(4 * start)
        indices = array.array('I', stream.read(4 * count))
    if len(indices) != count:
        return
    uv = (mesh / 'TexCoord.buf').read_bytes()
    if max(indices) * 16 + 4 <= len(uv):
        return b''.join(uv[i*16:i*16+4] for i in indices)


def matched_surfaces(mesh, source, options, signals, values, slots):
    """Use a form-specific object from this package only for identical UV draws."""
    ids = set()
    for block in re.findall(r'(?ms)^[ \t]*\[textureoverride[^\]]+\]([^\n]*\n.*?)(?=^[ \t]*\[|\Z)', source):
        ident = re.search(r'(?m)^\s*hash\s*=\s*([a-f0-9]{8})\b', block)
        if ident and any(re.search(r'\$' + name + r'_detected\s*=\s*1\b', block)
                         for name, active in signals.items() if active):
            ids.add(ident[1])
    ids.discard(cover.component_id(source))
    if len(ids) != 1:
        return
    matches = [(other, text) for _, other, text in options if cover.component_id(text) in ids]
    if len(matches) != 1:
        return
    other, text = matches[0]
    sibling = {}
    cover.draw_batches(text, rules.local_values(text, values), sibling)
    for command, (_, bound) in sibling.items():
        paths = {other.refs[name] for key, name in bound.items()
                 if (key == 'diffuse' or key.startswith('filter')) and name in other.refs}
        if len(paths) != 1:
            continue
        count = command.split()[1]
        possible = [key for key, (_, bind) in slots.items()
                    if key.split()[1] == count and any(k.startswith('filter') for k in bind)]
        if len(possible) != 1:
            continue
        key = possible[0]
        uv = indexed_uv(other, command)
        if not uv or indexed_uv(mesh, key) != uv:
            continue
        path = paths.pop()
        name = 'resourcepreview_' + command.replace(' ', '_')
        mesh.refs[name] = path
        if path not in mesh.images:
            mesh.images.append(path)
        slots[key] = slots[key][0], {'diffuse': name}


def referenced_extras(source, mesh, candidates):
    """Only a missing, explicitly named resource can use a sibling copy."""
    if not candidates:
        return ()
    names = defaultdict(list)
    for path in candidates:
        names[path.name.casefold()].append(path)
    missing = []
    for key, filename in re.findall(r'(?m)^[ \t]*\[(resource[^\]]+)\]\s*'
                                    r'filename\s*=\s*([^;\r\n]+)', source):
        if key in mesh.refs or not re.search(r'(?m)\bref\s+' + re.escape(key) + r'\s*(?:;|$)', source):
            continue
        name = filename.strip().strip('"').replace('\\', '/').split('/')[-1]
        paths = names.get(name.casefold(), ())
        if len(paths) == 1:
            missing.append(paths[0])
    return missing


def shared_atlases(root, mesh, source, slots, candidates):
    """For omitted maps, require independent agreement on the native dHash,
    actual DDS bytes and the indexed UVs of the same game object."""
    if not candidates or not isinstance(mesh, cover.MeshFiles):
        return []
    ident = cover.component_id(source)
    guid = re.search(r'(?m)^\s*global\s+\$object_guid\s*=\s*(\d+)', source)
    if not ident or not guid:
        return []
    missing = {c: key for key, (c, bound) in slots.items()
               if c in ('0', '1', '2', '5', '6', '7', '8') and not bound}
    if not missing:
        return []
    files = set(candidates)
    groups = defaultdict(list)
    for sibling in library.dirs(root.parent)[:32]:
        if sibling == root or not any(f.is_relative_to(sibling) for f in files):
            continue
        try:
            options, values, _ = cover.wuwa_inputs(sibling)
            for _, other, text in cover.ordered_meshes(options):
                if other.short or cover.component_id(text) != ident:
                    continue
                if not re.search(r'(?m)^\s*global\s+\$object_guid\s*=\s*' + guid[1] + r'\b', text):
                    continue
                draws = {}
                cover.draw_batches(text, rules.local_values(text, values), draws)
                for command, (comp, bound) in draws.items():
                    if comp not in missing:
                        continue
                    for slot, resource in bound.items():
                        path = other.refs.get(resource)
                        if not path or not path.is_relative_to(sibling) or not slot.startswith('filter'):
                            continue
                        if not cover.dds_record(path, sibling):
                            continue
                        section = re.search(r'(?ms)^[ \t]*\[' + re.escape(slot) +
                                            r'\]([^\n]*\n.*?)(?=^[ \t]*\[|\Z)', text)
                        if not section or '_srgb' not in section[1]:
                            continue
                        dhash = re.search(r'(?m)^\s*match_dhash\s*=\s*([a-f0-9]{16})\b', section[1])
                        if dhash:
                            groups[comp, dhash[1]].append((sibling, other, command, path))
        except (OSError, ValueError):
            continue
    verified = defaultdict(list)
    for (comp, _), group in groups.items():
        if len({item[0] for item in group}) < 2:
            continue
        target = indexed_uv(mesh, missing[comp])
        if not target:
            continue
        points = {target[i:i+4] for i in range(0, len(target), 4)}
        identical = defaultdict(dict)
        for sibling, other, command, path in group:
            data = indexed_uv(other, command)
            if not data or not points <= {data[i:i+4] for i in range(0, len(data), 4)}:
                continue
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').digest()
            identical[digest][sibling] = path
        for copies in identical.values():
            if len(copies) >= 2:
                verified[comp].append(min(copies.values(), key=lambda p: len(p.name)))
    return [paths[0] for paths in verified.values() if len(paths) == 1]
