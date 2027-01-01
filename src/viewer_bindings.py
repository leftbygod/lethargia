"""Resolve authored material passes for the viewer without running mod commands."""
import array
import hashlib
import re
from collections import defaultdict

import library
import modelcover as cover
import viewer_rules as rules
from wuwa import evaluate, ini

FORMAT = re.compile(r'ps-t(\d+)->format\s*==\s*(\d+)\b')
def labels(source, flags):
    result = {}
    for key in flags:
        matches = []
        for section in ini.own(source):
            for command, guards in ini.guarded(source, section):
                if command.op != '$' + key or not command.arg.isdecimal():
                    continue
                for guard in guards:
                    match = re.fullmatch(r'\$(\w+)_detected', guard)
                    if match:
                        matches.append((match[1], int(command.arg)))
        if len({v for _, v in matches}) >= 2:
            result.update((name, value == flags[key]) for name, value in matches)
    return result


def surface_layout(operations, signals):
    """Require complementary main passes and explicit form detection."""
    layouts = defaultdict(set)
    marked = set()
    for command, guards in operations:
        tests = {k: v for guard in guards if '||' not in guard for k, v in FORMAT.findall(guard)}
        if tests.get('0') != '98' or tests.get('1') != '77' or '2' not in tests:
            continue
        signature = tests['2']
        if re.fullmatch(r'ps-t\d+', command.op):
            layouts[signature].add(command.op[4:])
        if command.op.endswith('_pass') and command.arg == '1':
            for name, active in signals.items():
                if name in command.op[1:-5].split('_'):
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


def binding_inputs(operations, profile):
    used = set()
    definitions = defaultdict(set)
    for command, guards in operations:
        dependencies = {name for guard in guards for name in rules.VAR.findall(guard)}
        if command.op.startswith(('resource', 'ps-t')):
            used.update(dependencies)
        elif command.op.startswith('local $'):
            definitions[command.op[7:]].update(rules.VAR.findall(command.arg))
            definitions[command.op[7:]].update(dependencies)
    for _ in range(8):
        before = len(used)
        used.update(*(definitions[key] for key in list(used) if key in definitions))
        if before == len(used):
            break
    return {profile.aliases.get(k, k) for k in used}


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


def resolve(root, mesh, source, values, profile, slots, options=(), ranges=None, evaluation=None):
    """Replace only proven bindings; retain the shared draw and UV reader."""
    if len(source) > 700_000:
        return set()
    signals = labels(source, profile.flags)
    decoded = {}
    samples = None
    dependencies = set()
    for section in ini.components(source):
        comp = section.component
        operations = list(ini.guarded(source, section))
        # A saved engine slot restored after a draw is not a material alias.
        aliases = {c.op for c, _ in operations if c.op.startswith('resource')
                   and c.arg.removeprefix('ref ') in mesh.refs}
        for _ in range(8):
            previous = len(aliases)
            aliases.update(c.op for c, _ in operations if c.op.startswith('resource')
                           and c.arg.removeprefix('ref ') in aliases)
            if len(aliases) == previous:
                break
        layout = surface_layout(operations, signals)
        if layout is None:
            for command, (component, _) in slots.items():
                if component == comp:
                    slots[command] = comp, {'unresolved': ''}
            continue
        multi_pass = bool(layout)
        indirect = False
        if not multi_pass:
            explicit = any(c.op.startswith('ps-t[filter') and
                           re.match(r'filter(?:_c\d+)?_d(?:_|\])', c.op[5:]) for c, _ in operations)
            indirect = any(c.arg.removeprefix('ref ') in aliases for c, _ in operations
                           if c.op.startswith('ps-t'))
            if not indirect and not explicit and not any(
                    c.op.startswith('ps-t') and '->format' in guard
                    for c, guards in operations for guard in guards):
                continue
            # The common evaluator already selected the surface signature.
            # Replaying with a partial layout can remove an active binding.
            dependencies.update(binding_inputs(operations, profile))
            if not indirect and evaluation is None:
                continue
        context = rules.context(source, values)
        affected = False
        locked = profile.flags.keys() - profile.adjustable
        if multi_pass or evaluation is None:
            result = evaluate.Evaluation(source, context, formats=layout, locked=locked).run()
        else:
            result = evaluation
        for draw in result.draws:
            command = ranges.get(draw.origin) if ranges is not None else draw.key
            bound = dict(draw.bindings)
            if command not in slots or slots[command][0] != comp or draw.component != comp:
                continue
            if multi_pass:
                if samples is None:
                    samples = {}
                    cover.geometry_samples(mesh, slots, samples)
                name = diffuse(mesh, root, bound, samples.get(command), decoded)
            else:
                # A draw can install native filters for other forms at the
                # same time as the active surface receives its own alias.
                if draw.color_slot is None and not indirect:
                    continue
                slot = draw.color_slot or '3'
                name = bound.get(slot)
                if name not in mesh.refs or slots[command][1].get(slot) != name:
                    continue
            if name:
                slots[command] = comp, dict(bound, diffuse=name)
            elif multi_pass:
                slots[command] = comp, {'unresolved': ''}
            else:
                continue
            affected = True
        if affected and multi_pass:
            dependencies.update(binding_inputs(operations, profile))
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
    for section in ini.own(source):
        if not section.name.startswith('textureoverride'):
            continue
        ident = section.fields.get('hash', '')
        if re.fullmatch(r'[a-f0-9]{8}', ident) and any(
                section.fields.get('$' + name + '_detected') == '1'
                for name, active in signals.items() if active):
            ids.add(ident)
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
    references = {c.arg[4:] for s in ini.own(source) for c in s.commands if c.arg.startswith('ref ')}
    for section in ini.own(source):
        key = section.name
        filename = section.fields.get('filename')
        if not filename or key in mesh.refs or key not in references:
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
    guid = rules.local_values(source, {}).get('object_guid')
    if not ident or guid is None:
        return []
    ranges = defaultdict(list)
    for key, (component, bound) in slots.items():
        if not bound and component is not None:
            ranges[component].append(key)
    missing = {c: keys[0] for c, keys in ranges.items() if len(keys) == 1}
    if not missing:
        return []
    from viewer_forms import object_layout
    layout = object_layout(source)
    if not layout:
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
                if rules.local_values(text, {}).get('object_guid') != guid or object_layout(text) != layout:
                    continue
                filters = {s.name: s.fields for s in ini.own(text) if s.name.startswith('filter')}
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
                        fields = filters.get(slot, {})
                        digest = fields.get('match_dhash', '')
                        if fields.get('match_format', '').endswith('_srgb') and re.fullmatch(r'[a-f0-9]{16}', digest):
                            groups[comp, digest].append((sibling, other, command, path))
        except (OSError, ValueError):
            continue
    verified = defaultdict(list)
    for (comp, native), group in groups.items():
        target = indexed_uv(mesh, missing[comp])
        if not target:
            continue
        identical = defaultdict(dict)
        for sibling, other, command, path in group:
            data = indexed_uv(other, command)
            # A self-describing face atlas carries the native filter dHash.
            # Require identical ordered UVs, not just overlapping samples.
            if (data == target and path.stem.lower().endswith(' d='+native)
                    and re.fullmatch(r'c='+comp+r' f=bc[137]_unorm_srgb t=[0-9a-f]{8} d=[0-9a-f]{16}',path.stem.lower())):
                record = cover.dds_record(path, sibling)
                if record and cover.classify_map(cover.decode_map(path, record, 64)) == 'face':
                    verified[comp].append(path)
            if data != target:
                continue
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').digest()
            identical[digest][sibling] = path
        for copies in identical.values():
            if len(copies) >= 2:
                verified[comp].append(min(copies.values(), key=lambda p: len(p.name)))
    return [paths[0] for paths in verified.values() if len(set(paths)) == 1]
