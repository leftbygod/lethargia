"""Resolve authored material passes for the viewer without running mod commands."""
import array
import hashlib
from functools import lru_cache
import re
from collections import Counter, defaultdict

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
        sheets = defaultdict(set)
        pending = []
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
                sheet = tuple(bound.get(str(i)) for i in range(4))
                if all(sheet):
                    if name:
                        sheets[sheet].add(name)
                    else:
                        pending.append((command, sheet, bound))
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
        # A small grayscale island can be part of a coloured sheet. Require
        # an identical active bundle and an unambiguous sibling draw.
        for command, sheet, bound in pending:
            if len(sheets[sheet]) == 1:
                slots[command] = comp, dict(bound, diffuse=next(iter(sheets[sheet])))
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


def uv_triangles(data):
    # Vertex rotation preserves winding. Count repeated triangles so that
    # a subset of a draw cannot claim an unrelated UV island.
    if not data or len(data) % 12:
        return Counter()
    return Counter(min(t, t[4:]+t[:4], t[8:]+t[:8])
                   for i in range(0, len(data), 12) for t in (data[i:i+12],))


def color_hashes(source):
    return {s.fields['match_dhash'] for s in ini.own(source)
            if s.name.startswith('filter') and s.fields.get('match_format','').endswith('_srgb')
            and re.fullmatch('[a-f0-9]{16}', s.fields.get('match_dhash',''))}


@lru_cache(maxsize=256)
def texture_digest(path, size, stamp):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def fingerprint(path):
    info = path.stat()
    return texture_digest(path, info.st_size, info.st_mtime_ns)


def same_file_content(a, b):
    if a.stat().st_size != b.stat().st_size:
        return False
    return fingerprint(a) == fingerprint(b)


def matching_sheet(mesh, source, other, text):
    """Corroborate a donor with another byte-identical local colour atlas
    assigned by the same native filter in both packages."""
    def sheets(obj, program):
        sections = ini.own(program)
        filters = color_hashes(program)
        hashes = {s.name: s.fields.get('match_dhash') for s in sections}
        for section in sections:
            for cmd in section.commands:
                if not cmd.op.startswith('ps-t[filter'):
                    continue
                digest = hashes.get(cmd.op[5:-1])
                path = obj.refs.get(cmd.arg.removeprefix('ref '))
                if digest in filters and path and path.parent == obj.parent / 'Textures':
                    yield digest, path
    donor = defaultdict(set)
    for digest, path in sheets(other, text):
        donor[digest].add(path)
    for digest, path in sheets(mesh, source):
        if digest not in donor:
            continue
        record = cover.dds_record(path, mesh.parent)
        if record and min(record[:2]) >= 1024:
            if any(same_file_content(path, p) for p in donor[digest]):
                return True
    return False


def whole_draw(keys, native):
    """Join split draws only if they tile the native index interval exactly."""
    if len(keys) == 1:
        return keys[0]
    if not native:
        return
    first, count = map(int, native)
    cursor = first
    for start, size in sorted(tuple(map(int, key.split())) for key in keys):
        if start != cursor or size <= 0:
            return
        cursor += size
    if cursor == first + count:
        return f'{first} {count}'


def shared_atlases(root, mesh, source, slots, candidates, visible=None, profiles=False):
    """Require matching object layout, native filter evidence and triangle UVs."""
    if not candidates or not isinstance(mesh, cover.MeshFiles):
        return {}
    ident = cover.component_id(source)
    guid = rules.local_values(source, {}).get('object_guid')
    if not ident or guid is None:
        return {}
    ranges = defaultdict(list)
    for key, (component, bound) in slots.items():
        if not bound and component is not None and (visible is None or key in visible):
            ranges[component].append(key)
    from viewer_forms import object_layout
    layout = object_layout(source)
    if not layout:
        return {}
    missing = {c: key for c, keys in ranges.items() if (key := whole_draw(keys, layout[2].get(c)))}
    from wuwa.materials import descriptor
    native_filters = color_hashes(source)
    local = {p.name.lower(): p for p in mesh.images if p.parent == mesh.parent / 'Textures'
             and len(descriptor(p)) > 1 and set(descriptor(p)) & ranges.keys()}
    multiple = {comp: keys for comp, keys in ranges.items() if 1 < len(keys) <= 64
                and any(comp in descriptor(path) for path in local.values())}
    if not missing and not multiple:
        return {}
    files = set(candidates)
    groups = defaultdict(list)
    donors = {}
    local_matches = defaultdict(set)
    @lru_cache(maxsize=16)
    def target_uv(command):
        return indexed_uv(mesh, command)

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
                hashes = color_hashes(text)
                related = len(native_filters & hashes) >= 2
                if related:
                    donors[other] = text
                if related and local and (multiple or missing.keys() - {comp for comp,_ in draws.values()}):
                    catalog = {}
                    cover.batches(text, rules.local_values(text,values), catalog, all_ranges=True)
                    for key,(comp,bound) in catalog.items():
                        if comp not in multiple and comp not in missing:
                            continue
                        for slot, name in bound.items():
                            donor = other.refs.get(name)
                            own = local.get(donor.name.lower()) if donor else None
                            fields = filters.get(slot, {})
                            if (not own or comp not in descriptor(own)
                                    or fields.get('match_dhash') not in hashes):
                                continue
                            for command in ranges[comp]:
                                if key.split()[1] != command.split()[1]:
                                    continue
                                uv = indexed_uv(other, key)
                                if uv and uv == target_uv(command) and same_file_content(own, donor):
                                    local_matches[command].add(own)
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
                            groups[comp, digest].append((sibling, other, command, path, related))
        except (OSError, ValueError):
            continue
    verified = defaultdict(list)
    for comp, keys in ranges.items():
        matches = local_matches[keys[0]]
        if len(matches)==1 and all(local_matches[key]==matches for key in keys):
            path = next(iter(matches))
            if cover.dds_record(path, root):
                verified[comp].append(path)
    exact = defaultdict(dict)
    for (comp, native), group in groups.items():
        target = target_uv(missing[comp])
        if not target:
            continue
        identical = defaultdict(dict)
        triangles = None
        for sibling, other, command, path, related in group:
            data = indexed_uv(other, command)
            # A self-describing face atlas carries the native filter dHash.
            # Require identical ordered UVs, not just overlapping samples.
            if (not profiles and data == target and path.stem.lower().endswith(' d='+native)
                    and re.fullmatch(r'c='+comp+r' f=bc[137]_unorm_srgb t=[0-9a-f]{8} d=[0-9a-f]{16}',path.stem.lower())):
                record = cover.dds_record(path, sibling)
                if record and cover.classify_map(cover.decode_map(path, record, 64)) == 'face':
                    verified[comp].append(path)
            if not data or len(data) < len(target):
                continue
            if data != target:
                if triangles is None:
                    triangles = uv_triangles(target)
                if not triangles or not triangles <= uv_triangles(data):
                    continue
            if (related and len(data) == len(target) and descriptor(path) == [comp]
                    and min(cover.dds_record(path, sibling)[:2]) >= 1024):
                exact[comp][path] = other
            own = local.get(path.name.lower())
            if (own and comp in descriptor(own) and data == target and related
                    and same_file_content(own, path)):
                verified[comp].append(own)
            if not profiles and len(group)>1:
                identical[fingerprint(path)][sibling] = path
        for copies in identical.values():
            if not profiles and len(copies) >= 2:
                verified[comp].append(min(copies.values(), key=lambda p: len(p.name)))
    for comp, paths in exact.items():
        # A specific atlas from a matching object must not be displaced
        # by a small, identical lookup shared by several recolours.
        if len(paths) == 1 and not verified.get(comp):
            verified[comp] = list(paths)
        elif len(paths) > 1 and verified.get(comp) and all(
                min(cover.dds_record(p, cover.WU)[:2]) <= 512 for p in verified[comp]):
            verified[comp] = [p for p, other in paths.items()
                              if matching_sheet(mesh, source, other, donors[other])]
    return {comp: paths[0] for comp, paths in verified.items() if len(set(paths)) == 1}
