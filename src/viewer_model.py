"""WuWa viewer payload. The static preview and viewer share the WWMI reader."""
import array
import contextlib
import hashlib
import json
import math
import os
import re
from pathlib import Path
import struct
import sys
import tempfile

import library
import modelcover as cover
import viewer_options
import viewer_forms as forms
import viewer_bindings as bindings
import viewer_rules as rules

MAX_BYTES = 192 * 1024**2


def image_size(width, height, maximum):
    scale = min(1, maximum / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def read_pixels(path, record, size):
    """Read the closest mip at or above the target. Avoid skipping BC blocks
    in single-level DDS files, which would discard fine detail across the atlas."""
    from PIL import Image
    width, height, kind = record
    block = 8 if kind == 1 else 16
    with path.open('rb') as stream:
        header = stream.read(148)
        levels = max(1, struct.unpack_from('<I', header, 28)[0])
        while levels > 1 and (width, height) != size:
            next_width, next_height = max(1, width // 2), max(1, height // 2)
            if next_width < size[0] or next_height < size[1]:
                break
            stream.seek(((width + 3) // 4) * ((height + 3) // 4) * block, os.SEEK_CUR)
            width, height = next_width, next_height
            levels -= 1
        stride = ((width + 3) // 4) * block
        if (width, height) == size:
            data = stream.read(stride * ((height + 3) // 4))
            return cover.decode_blocks(data, width, height, kind, None, True)
        # Decode strips so an 8K source never requires a 256 MiB RGBA allocation.
        output = bytearray(size[0] * size[1] * 4)
        for top in range(0, height, 256):
            rows = min(256, height - top)
            data = stream.read(stride * ((rows + 3) // 4))
            try:
                pixels = Image.frombytes('RGBA', (width, rows), data, 'bcn', (kind, 'BC' + str(kind)))
            except (OSError, ValueError) as error:
                raise ValueError('DDS data') from error
            start = round(top * size[1] / height)
            end = round((top + rows) * size[1] / height)
            if end == start:
                continue
            target = size[0], end - start
            # WWMI often stores opaque colours under zero alpha. Average each
            # channel independently, without premultiplying the RGB values.
            rgb = pixels.convert('RGBX').resize(target, Image.Resampling.BOX)
            alpha = pixels.getchannel(3).resize(target, Image.Resampling.BOX)
            tile = bytearray(rgb.tobytes())
            tile[3::4] = alpha.tobytes()
            output[start * size[0] * 4:end * size[0] * 4] = tile
        return output


def texture_sizes(materials, draws, quality, geometry_bytes):
    # Reserve room for metadata and mipmaps on the GPU. Start with a low
    # floor for every material, then upgrade important surfaces first.
    budget = min(MAX_BYTES - geometry_bytes - 1024**2, 144 * 1024**2)
    counts = {}
    for part in draws:
        key = part['material']
        if key:
            counts[key] = counts.get(key, 0) + part['count']
    order = sorted(counts, key=lambda i: (materials[i][2] not in ('face', 'eye'), -counts[i]))
    sizes = {}

    def dimensions(index, limit):
        record = materials[index][1]
        return image_size(*record[:2], limit) if record else (128, 128)

    for index in order:
        sizes[index] = dimensions(index, 256)
        budget -= math.prod(sizes[index]) * 4
    if budget < 0:
        raise ValueError('Model size')
    for limit in (512, 1024):
        for index in order:
            size = dimensions(index, limit)
            cost = (math.prod(size) - math.prod(sizes[index])) * 4
            if cost <= budget:
                sizes[index] = size
                budget -= cost
    for index in order:
        for limit in (4096, 2048):
            if limit > quality:
                continue
            size = dimensions(index, limit)
            cost = (math.prod(size) - math.prod(sizes[index])) * 4
            if cost <= budget:
                sizes[index] = size
                budget -= cost
                break
    return sizes


def switches(path, source, values, state, profile=None, origin=None):
    """Only numeric cycles that affect a draw or a texture in this mesh."""
    from menu_maker import cycles

    profile = profile or forms.Profile()
    _, used = rules.dependencies(source)
    scope = rules.namespace(source)
    context = rules.context(source, values)
    controls = []
    display_targets = {name: target for target, name in profile.aliases.items()}
    seen = set()
    unsupported = []
    comments = {}
    authored = viewer_options.parts(path)
    rows = cycles(path, preview=True, unsupported=unsupported, comments=comments)
    if origin is not None and not scope:
        rows = [row for row in rows if Path(row[4]).parent == origin.relative_to(path)]
    skipped = bool(unsupported)
    for row in forms.counters(source, profile):
        rows.append(row)
        comments[row[2]] = '', ''
    for key, states in rules.menu_values(path, source, values, used):
        keys = ('$' + key,)
        rows.append((key.replace('_', ' '), '', keys, states, scope, ''))
        comments[keys] = '', ''
    if len(rows) > 128:
        skipped = True
    for name, hot, keys, states, namespace, condition in rows[:128]:
        if scope and namespace.lower() != scope and not namespace.lower().endswith('.ini'):
            continue
        names = [key[1:] for key in keys]
        if profile.inactive.intersection(names) or profile.flags.keys() & set(names):
            continue
        targets = {re.sub(r'_f[12]$', '', key) for key in names}
        if not (targets | set(names)).intersection(used) or not set(names) <= values.keys():
            skipped = True
            continue
        if not rules.guard(condition, context, scope):
            skipped = True
            continue
        key = ','.join(names)
        if key in seen:
            skipped = True
            continue
        seen.add(key)
        current = next((i for i, row in enumerate(states)
                        if all(values.get(k) == float(v) for k, v in zip(names, row))), -1)
        if key in state:
            current = state[key]
            if type(current) is not int or not 0 <= current < len(states):
                raise ValueError('Switch state')
            values.update(zip(names, map(float, states[current])))
        display_names = [display_targets.get(key, key) for key in names]
        display = viewer_options.describe(source, values, display_names, states, name, comments[keys], authored)
        if display['name'] == name and re.fullmatch(r'swapvar_toggle_\d+', key):
            display['name'] = viewer_options.key_hint(path, hot) or name
        controls.append(dict(key=key, hot=hot, current=current, count=len(states),
                             states=states, **display))
    return controls, skipped


def is_stencil(image, uv, indices, part):
    """Sample interiors, since vertices alone mostly land on the transparent border."""
    width, height = image.size
    pixels = image.load()
    start, count = part['first'], part['count']
    low = high = blank = total = 0
    blue_min, blue_max = 255, 0
    for pos in range(start, start + count, 3 * max(1, count // 3072)):
        a, b, c = (i * 2 for i in indices[pos:pos + 3])
        for x, y, z in ((1, 1, 1), (4, 1, 1), (1, 4, 1), (1, 1, 4)):
            u = (uv[a] * x + uv[b] * y + uv[c] * z) / (x + y + z)
            v = (uv[a + 1] * x + uv[b + 1] * y + uv[c + 1] * z) / (x + y + z)
            r, g, blue = pixels[int(u % 1 * width), int(v % 1 * height)][:3]
            low += r <= 16
            high += r >= 239
            blank += r <= 16 and g <= 16
            blue_min = min(blue_min, blue)
            blue_max = max(blue_max, blue)
            total += 1
    return (min(low, high) >= total * .04 and low + high >= total * .78
            and blank >= low * .9 and blue_max - blue_min <= 40)


def coverage_mask(path, size, regions, uv, indices, known):
    """Use a bound light map's red channel only on UV ranges with a stencil.
    A single atlas may contain both solid fabric and cutout accessories."""
    from PIL import Image
    if not path or not uv:
        return None, {}
    ranges = {str(part['start']): part for part in regions}
    if known is not None and ranges.keys() <= known.keys():
        return None, known
    try:
        with Image.open(path) as image:
            if image.width * image.height > 4096**2 or len(image.getbands()) < 3:
                return None, {}
            if image.width * size[1] != image.height * size[0]:
                return None, {}
            red = image.getchannel(0)
            channels = image.getextrema()
            histogram = red.histogram()
            pixels = image.width * image.height
            flat = (all(hi - lo <= 8 for lo, hi in channels[1:]) and
                    min(histogram[0], histogram[255]) >= pixels * .05 and
                    histogram[0] + histogram[255] >= pixels * .8)
            matches = dict(known or {})
            for start, part in ranges.items():
                if start not in matches:
                    matches[start] = flat or is_stencil(image, uv, indices, part)
            if any(matches[start] for start in ranges):
                return red.resize(size, Image.Resampling.BOX).tobytes(), matches
            return None, matches
    except (OSError, ValueError, Image.DecompressionBombError):
        return None, {}


def paired_iris_atlas(rgb):
    """Require two distinct coloured centres with a dark gap resembling
    the outside border. A single shared iris uses the original UVs."""
    if not rgb or len(rgb) != 64 * 64 * 3:
        return False

    def brightness(left, right):
        total = 0
        for y in range(24, 41):
            row = y * 64 * 3
            total += sum(rgb[row + left*3:row + right*3])
        return total / (17 * (right-left) * 3)

    middle = brightness(30, 34)
    outer = max(brightness(0, 2), brightness(62, 64))
    centres = min(brightness(10, 22), brightness(42, 54))
    return centres >= 55 and max(middle, outer) < centres * .32


def eye_coordinates(uv, raw, positions, indices, start, count, atlas):
    """Some paired eyes use a full shared UV0 for motion and a split UV2
    for the iris atlas. Use only a distinct, authored split on both sides."""
    if count > 12000 or not paired_iris_atlas(atlas):
        return {}
    # Separate iris discs from lashes, sclera and other islands sharing
    # the draw. WWMI often duplicates coincident vertices at UV seams.
    groups = {}
    def point(index):
        return positions[index*12:index*12+12]
    for offset in range(start, start+count, 3):
        triangle = indices[offset:offset+3]
        adjacent = {id(groups[point(i)]): groups[point(i)] for i in triangle if point(i) in groups}
        if len(adjacent) == 1:
            group = next(iter(adjacent.values()))
            group.update(triangle)
        else:
            group = set(triangle).union(*adjacent.values())
            for i in group:
                groups[point(i)] = group
        for i in triangle:
            groups[point(i)] = group
    islands = []
    for group in {id(g):g for g in groups.values()}.values():
        if len(group) < 12:
            continue
        xs = [struct.unpack_from('<f', positions, i*12)[0] for i in group]
        if min(xs) <= 0 <= max(xs):
            continue
        primary = [uv[i*2] for i in group]
        alternate = [struct.unpack_from('<ee', raw, 16*i+8) for i in group]
        if not all(0 <= u <= 1 and 0 <= v <= 1 for u,v in alternate):
            continue
        lo, hi = min(u for u,v in alternate), max(u for u,v in alternate)
        if max(primary) - min(primary) < .65 or not .18 <= hi-lo <= .52:
            continue
        islands.append((group, min(xs)>0, lo, hi))
    replacements = {}
    for group, side, lo, hi in islands:
        if not any(other != side and min(hi, right)-max(lo, left) <= .025
                   for _, other, left, right in islands):
            continue
        for i in group:
            replacements[i] = struct.unpack_from('<ee', raw, 16*i+8)
    return replacements


def binding_id(slots, command, alpha):
    component, bindings = slots[command]
    return [component, sorted([k,v] for k,v in bindings.items()), alpha.get(command, 1)]


def manifest(source, values, controls, slots, opacity, active):
    # Keep only declarations the shared draw reader uses. No shader code,
    # input handlers, UI commands or unrelated mod data enter the live plan.
    if len(source) > 700_000:
        return None
    pattern = re.compile(r'^(?:\[|if |elif |else|endif|drawindexed|ps-t|this\s*=|'
                         r'resource\\rabbitfx\\diffuse|run\s*=\s*customshader|'
                         r'match_format|blend(?:_factor)?|\$\w+\s*=)')
    lines = [line for line in source.splitlines() if pattern.match(line.strip())]
    ruleset = '\n'.join(lines)
    used = rules.dependencies(source)[1]
    inputs = {k: v for k,v in values.items() if k in used or k in ('swapvar','form')}
    inputs.update({key: values[key] for control in controls for key in control['key'].split(',')})
    refs = set()
    if 'this' in ruleset:
        cover.batches(ruleset, values, active_refs=refs)
    return dict(source=ruleset, values=inputs, used=sorted(used), refs=sorted(refs),
                slots={cmd: binding_id(slots, cmd, opacity) for cmd in slots},
                active=sorted(active))


def evaluate_plan(plan, controls, state, resident, offset=0):
    values = plan['values'].copy()
    for control in controls:
        key = control['key']
        if key in state:
            names = control.get('local', key).split(',')
            values.update(zip(names, map(float, control['states'][state[key]])))
    source = plan['source']
    if any(values.get(k) != value for k, value in plan.get('material_inputs', {}).items()):
        return
    flags = plan.get('flags', {}) | plan.get('material_inputs', {})
    values = rules.variables(source, values, set(plan['used']), plan.get('aliases'), flags)
    slots, opacity = {}, {}
    cover.draw_batches(source, values, slots, opacity)
    refs = set()
    if 'this' in source:
        cover.batches(source, values, active_refs=refs)
    if sorted(refs) != plan['refs']:
        return
    active = []
    for command in slots:
        start, count = map(int, command.split())
        part = resident.get((start + offset, count))
        if not part or not part['resident']:
            return
        if plan['slots'].get(command) != binding_id(slots, command, opacity):
            return
        active.append(part['start'])
    return active


def resident_selection(metadata, state):
    """Evaluate the same declarative draw rules without reading a model or DDS."""
    plan = metadata.get('plan')
    if not plan:
        return
    resident = {(p['start'], p['count']): p for p in metadata['parts']}
    controls = metadata['controls']
    active = evaluate_plan(plan, [c for c in controls if 'local' not in c], state, resident)
    if not active:
        return
    for child in plan.get('children', ()):
        scoped = [c for c in controls if c.get('scope') == child['scope']]
        extra = evaluate_plan(child, scoped, state, resident, child['offset'])
        if extra is None:
            return
        active.extend(extra)
    active.extend(p['start'] for p in metadata['parts']
                  if f"{p['start']} {p['count']}" not in plan['slots'])
    return active


def accessory_contact(primary, child):
    """Prove a small unscoped mesh sits on this body's surface in bind pose."""
    def points(mesh):
        data = array.array('f', (mesh / 'Position.buf').read_bytes())
        return list(zip(data[::3], data[1::3], data[2::3]))

    body, detail = points(primary), points(child)
    if not body or not detail or not all(math.isfinite(x) for pts in (body, detail) for p in pts for x in p):
        return False
    lo, hi = min(p[2] for p in body), max(p[2] for p in body)
    height = hi - lo
    low, high = min(p[2] for p in detail), max(p[2] for p in detail)
    if height < 90 or low < lo or high > hi + height * .15 or high - low > height * .4:
        return False
    radius = height * .015
    grid = {}
    for point in body:
        if low - radius <= point[2] <= high + radius:
            cell = tuple(math.floor(n / radius) for n in point)
            grid.setdefault(cell, []).append(point)
    sample = detail[::max(1, len(detail) // 1024)]
    contacts = 0
    for point in sample:
        x, y, z = (math.floor(n / radius) for n in point)
        if any(math.dist(point, other) <= radius
               for i in range(x-1, x+2) for j in range(y-1, y+2) for k in range(z-1, z+2)
               for other in grid.get((i, j, k), ())):
            contacts += 1
    return contacts >= len(sample) * .25


def anonymous_attachment(path, primary, source, mesh, text):
    if primary.parent != path or mesh.parent == path or not mesh.parent.is_relative_to(path):
        return False
    if rules.namespace(text) or 'managed_slot_id' in text or 'managed_slot_id' in source:
        return False
    layouts = [forms.object_layout(s) for s in (source, text)]
    if not all(layouts) or layouts[0][1] == layouts[1][1]:
        return False
    for layout in layouts:
        if int(layout[1]) != sum(int(item[1]) for item in layout[2].values()):
            return False
    if len(layouts[0][2]) < 3 or len(layouts[1][2]) > 2:
        return False
    if not mesh.refs or not re.search(r'(?m)^[ \t]*\[key\w+\]', text):
        return False
    return accessory_contact(primary, mesh)


def linked_parts(path, options, primary, source, values):
    """Require a scoped link or a verified, physically attached local object."""
    scope = rules.namespace(source)
    if not (primary / 'TexCoord.buf'):
        return
    slot = values.get('managed_slot_id')
    declarations = set(re.findall(r'(?m)^[ \t]*\[commandlist(\w+)\]', source))
    size = (primary / 'Position.buf').stat().st_size
    for length, mesh, text in options:
        if mesh is primary or length > size * .25 or not (mesh / 'TexCoord.buf'):
            continue
        if not cover.component_id(text) or cover.component_id(text) == cover.component_id(source):
            continue
        if not scope:
            if anonymous_attachment(path, primary, source, mesh, text):
                yield mesh, text, rules.local_values(text, {})
            continue
        if slot is None or not re.search(r'(?m)^[ \t]*global\s+\$managed_slot_id\s*=', text):
            continue
        local = rules.local_values(text, values)
        if local.get('managed_slot_id') != slot:
            continue
        links = re.findall(r'(?m)^[ \t]*run\s*=\s*commandlist\\' + re.escape(scope) + r'\\(\w+)', text)
        if not declarations.intersection(links):
            continue
        if len(re.findall(r'(?m)^[ \t]*\[textureoverridecomponent\d+\]', text)) > 2:
            continue
        # Reject a second body, face, or a distant object in a different pose.
        with (mesh / 'Position.buf').open('rb') as stream:
            points = array.array('f', stream.read())
        heights = points[2::3]
        if not heights or min(heights) < 10 or max(heights) - min(heights) > 85:
            continue
        yield mesh, text, local


def attach_linked(path, linked, state, paired, folder, commands,
                  parts, materials, opacity, controls, plan):
    """Join verified draw ranges with separate index and material namespaces."""
    for child, text, local in linked:
        scope = rules.namespace(text) or child.relative_to(path).as_posix()
        prefix = scope + ':'
        changes = {key[len(prefix):]: value for key, value in state.items() if key.startswith(prefix)}
        child_controls, _ = switches(path, text, local, changes, origin=child.parent)
        if not rules.namespace(text) and not child_controls:
            continue
        local = rules.variables(text, local, rules.dependencies(text)[1])
        slots, fades = {}, {}
        cover.draw_batches(text, local, slots, fades)
        active = set(slots)
        catalog, catalog_fades = {}, {}
        cover.batches(text, local, catalog, opacity=catalog_fades, all_ranges=True)
        for command, item in catalog.items():
            if item[0] is not None and command not in slots:
                slots[command] = item
                if command in catalog_fades:
                    fades[command] = catalog_fades[command]
        if not slots:
            continue
        extra = {}
        rendered = cover.color_inputs(path, child, text, '\n'.join(slots), folder, slots, local,
                                      first=max(materials, default=0), partial=True, materials=extra)
        if not rendered or not extra:
            continue
        child_plan = manifest(text, local, child_controls, slots, fades, active)
        if not child_plan:
            continue
        base = (paired / 'Index.buf').stat().st_size // 4
        vertices = (paired / 'Position.buf').stat().st_size // 12
        indices = array.array('I', (child / 'Index.buf').read_bytes())
        if not indices or max(indices) >= (child / 'Position.buf').stat().st_size // 12:
            continue
        if base + len(indices) > 12000000 or vertices*12 + (child / 'Position.buf').stat().st_size > 24000000:
            continue
        # All buffer paths below belong to the worker's temporary folder.
        if paired != folder:
            for name in ('Position.buf', 'TexCoord.buf', 'Index.buf'):
                (folder / name).write_bytes((paired / name).read_bytes())
            paired = folder
        for name in ('Position.buf', 'TexCoord.buf'):
            with (folder / name).open('ab') as stream:
                stream.write((child / name).read_bytes())
        with (folder / 'Index.buf').open('ab') as stream:
            array.array('I', (index + vertices for index in indices)).tofile(stream)
        for line in rendered.splitlines():
            start, count, material = map(int, line.split()[:3])
            key = f'{start} {count}'
            if key not in slots:
                continue
            command = f'{start+base} {count}'
            commands += '\n' + command + ' ' + str(material)
            parts[start+base, count] = scope + ':' + str(slots[key][0])
            plan['slots'][command] = child_plan['slots'][key]
            if key in active:
                plan['active'].append(command)
            if key in fades:
                opacity[command] = fades[key]
        for control in child_controls:
            control['local'] = control['key']
            control['key'] = prefix + control['key']
            control['scope'] = scope
        child_plan.update(scope=scope, offset=base)
        plan.setdefault('children', []).append(child_plan)
        controls.extend(child_controls)
        materials.update(extra)
        plan['files'].extend(str(f) for f in child.buffers.values() if f and f.is_relative_to(path))
    return paired, commands


def prepare(path, quality=4096, state=None, known=None, revision='', live=False, geometry='', stream=False, form=0):
    options, values, _ = cover.wuwa_inputs(path)
    ordered = cover.ordered_meshes(options)
    alternatives = forms.alternatives(ordered)
    profile = None
    if alternatives:
        if not 0 <= form < len(alternatives):
            raise ValueError('Form')
        chosen, profile = alternatives[form]
        excluded = {id(mesh) for mesh, _ in alternatives if mesh is not chosen}
        options = [item for item in options if id(item[1]) not in excluded]
        ordered = [item for item in ordered if item[1] is chosen]
    candidates = cover.local_materials(path, options)
    extras = {cover.component_id(source): bindings.referenced_extras(
        source, mesh, candidates.get(cover.component_id(source), ()))
        for _, mesh, source in options}
    with contextlib.ExitStack() as stack:
        for _, mesh, _ in options:
            if mesh.short:
                mesh.expand_indices(Path(stack.enter_context(tempfile.TemporaryDirectory())))
        for _, mesh, source in ordered:
            slots = {}
            selected = rules.local_values(source, values)
            profiles = forms.banks(source, selected) if not alternatives else []
            if profiles and form >= len(profiles):
                continue
            current = profile or (profiles[form] if profiles else forms.Profile())
            selected.update(current.flags)
            source = rules.sibling_bindings(path, mesh, source, selected)
            controls, skipped = switches(path, source, selected, state or {}, current, mesh.parent)
            inputs = {key for control in controls for key in control['key'].split(',')}
            flags = current.flags.copy()
            if flags:
                flags.update({key: selected[key] for key in inputs})
            selected = rules.variables(source, selected, rules.dependencies(source)[1],
                                       current.aliases, flags)
            opacity = {}
            body = cover.draw_batches(source, selected, slots, opacity)
            if not body:
                continue
            if not alternatives and not profiles:
                profiles = forms.hash_profiles(path, mesh, source, slots)
                if profiles and form < len(profiles):
                    current = profiles[form]
            count_forms = len(alternatives or profiles) or 1
            if form >= count_forms:
                continue
            active = set(slots)
            linked = list(linked_parts(path, options, mesh, source, selected)) if live else []
            plan = None
            if live and (controls or linked or count_forms > 1):
                catalog, fades = {}, {}
                cover.batches(source, selected, catalog, opacity=fades, all_ranges=True)
                for command, item in catalog.items():
                    if item[0] is not None and command not in slots:
                        slots[command] = item
                        if command in fades:
                            opacity[command] = fades[command]
                body = '\n'.join(slots)
                plan = manifest(source, selected, controls, slots, opacity, active)
                if plan is not None:
                    if count_forms > 1:
                        plan.update(aliases=current.aliases, flags=current.flags)
                    files = [f for f in library.inis(path)]
                    files.extend(mesh.images)
                    files.extend(mesh.buffers.values())
                    labels = viewer_options.metadata_file(path)
                    if labels:
                        files.append(labels)
                    plan['files'] = [str(f) for f in dict.fromkeys(files) if f and f.is_relative_to(path)]
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                color = bool(mesh / 'TexCoord.buf')
                materials = {}
                if color:
                    dependencies = bindings.resolve(path, mesh, source, selected, current, slots, options)
                    ident = cover.component_id(source)
                    if current.materials:
                        for component, bound in slots.values():
                            if component in current.materials and current.materials[component] in bound.values():
                                bound['diffuse'] = current.materials[component]
                    if not current.flags and not current.materials and candidates.get(ident):
                        extras[ident].extend(bindings.shared_atlases(
                            path, mesh, source, slots, candidates[ident]))
                    if plan and dependencies:
                        plan['material_inputs'] = {k: selected[k] for k in inputs & dependencies}
                commands = cover.color_inputs(path, mesh, source, body, folder, slots,
                                              selected, partial=True, materials=materials,
                                              extras=extras.get(cover.component_id(source), ())) if color else None
                if not commands:
                    color = False
                    commands = body
                elif any('unresolved' in bound for _, bound in slots.values()):
                    output = []
                    for line in commands.splitlines():
                        key = ' '.join(line.split()[:2])
                        output.append(key + ' 0' if 'unresolved' in slots[key][1] else line)
                    commands = '\n'.join(output)
                    skipped = True
                parts = {tuple(map(int, key.split())): component
                         for key, (component, _) in slots.items()}
                buffers, commands = cover.attach_mesh(path, mesh, options, selected, commands,
                                                      folder, color, parts, materials, extras)
                try:
                    if plan and color and buffers is mesh and linked:
                        buffers, commands = attach_linked(
                            path, linked, state or {}, buffers, folder,
                            commands, parts, materials, opacity, controls, plan)
                    masks = {}
                    for line in commands.splitlines() if color else ():
                        start, count, material = map(int, line.split()[:3])
                        if not material:
                            continue
                        diffuse = materials[material][0]
                        if not diffuse or not diffuse.stem.lower().endswith('_d'):
                            continue
                        resources = slots.get(f'{start} {count}', (None, {}))[1]
                        for name in resources.values():
                            light = mesh.refs.get(name)
                            if (light and diffuse.parent == light.parent and
                                    light.stem.lower() == diffuse.stem[:-2].lower() + '_l'):
                                masks.setdefault(material, {})[start] = light
                                break
                    return pack(buffers, commands, parts, materials, color, quality,
                                opacity, masks, controls, skipped, known or {}, revision,
                                plan, geometry, mesh.parent, stream, count_forms, current.partial)
                except (ValueError, struct.error):
                    continue
    raise ValueError('No usable WWMI mesh')


def pack(buffers, commands, parts, materials, color, quality, opacity, masks,
         controls, skipped, known, revision, plan=None, geometry='', origin=None, stream=False, count_forms=1, partial_forms=False):
    positions = (buffers / 'Position.buf').read_bytes()
    vertices = len(positions) // 12
    indices = array.array('I', (buffers / 'Index.buf').read_bytes())
    uv = array.array('f')
    if color:
        raw = (buffers / 'TexCoord.buf').read_bytes()
        if len(raw) != vertices * 16:
            raise ValueError('UV size')
        for u, v in struct.iter_unpack('<ee12x', raw):
            uv.extend((u, v) if abs(u) < 100 and abs(v) < 100 else (0, 0))

    # Keep only drawn ranges. A later draw of the same range replaces the earlier one.
    ranges = {}
    for line in commands.splitlines():
        fields = line.split()
        start, count = map(int, fields[:2])
        material = int(fields[2]) if color else 0
        if start < 0 or start % 3 or count % 3 or count <= 0 or start + count > len(indices):
            raise ValueError('Draw range')
        alpha = opacity.get(f'{start} {count}', 0.15 if 'lens' in fields else 1)
        ranges[start, count] = material, alpha
    if not ranges or len(ranges) > 4096:
        raise ValueError('Draw count')
    if plan:
        ranges = dict(sorted(ranges.items()))
    draws = []
    iris_atlases = {}
    selected = array.array('I')
    active = set(plan['active']) if plan else None
    for (start, count), (material, alpha) in ranges.items():
        draw = indices[start:start + count]
        if max(draw) >= vertices or len(selected) + count > 12000000:
            raise ValueError('Index range')
        if color and material and materials[material][2] == 'eye' and materials[material][0]:
            eye, record, _ = materials[material]
            if eye not in iris_atlases:
                iris_atlases[eye] = cover.decode_map(eye, record, 64)
            alternate = eye_coordinates(uv, raw, positions, indices, start, count, iris_atlases[eye])
            if alternate:
                # Duplicate only the iris vertices in this draw, so neither
                # shared vertices nor another material can inherit its UVs.
                positions = bytearray(positions)
                remap = {}
                for index, coords in sorted(alternate.items()):
                    remap[index] = vertices
                    vertices += 1
                    positions.extend(positions[index*12:index*12+12])
                    uv.extend(coords)
                draw = array.array('I', (remap.get(i, i) for i in draw))
        command = f'{start} {count}'
        visible = active is None or command in active or command not in plan['slots']
        draws.append(dict(component=parts.get((start, count)), start=start, first=len(selected),
                          visible=visible,
                          count=count, material=material, opacity=alpha))
        selected.extend(draw)
    textures = []
    identity = hashlib.sha256(repr((revision, origin, list(ranges), vertices, color)).encode())
    identity.update(uv)
    identity.update(selected)
    geometry_key = identity.hexdigest()
    size = len(positions) + len(uv)*4 + len(selected)*4
    blocks = [] if geometry == geometry_key else [positions, memoryview(uv).cast('B'), memoryview(selected).cast('B')]
    visible = [part for part in draws if part['visible']]
    sizes = texture_sizes(materials, visible, quality, size)
    for part in draws:
        part['resident'] = not part['material'] or part['material'] in sizes
    blended = {part['material'] for part in draws if part['opacity'] < 1}
    for index, (width, height) in sizes.items():
        path, record, role = materials[index]
        bound = masks.get(index, {})
        mask = next(iter(bound.values()), None)
        source = hashlib.sha256(repr((revision, path or role)).encode()).hexdigest()
        identity = (source, mask, width, height, index in blended)
        key = hashlib.sha256(repr(identity).encode()).hexdigest()
        regions = [part for part in draws if part['material'] == index and part['start'] in bound]
        coverage, matches = coverage_mask(mask, (width, height), regions, uv, selected, known.get(key))
        for part in regions:
            part['masked'] = matches.get(str(part['start']), False)
        info = dict(id=index, width=width, height=height, key=key, fallback=role if not path else None,
                    regions=matches, source=source)
        textures.append(info)
        # A newly visible range can require coverage in an atlas which
        # previously contained only opaque draws. Refresh that texture once.
        old_regions = known.get(key)
        if key in known and (not matches or (old_regions is not None and
                                             any(matches.values()) == any(old_regions.values()))):
            info['reuse'] = True
            continue
        data = read_pixels(path, record, (width, height)) if path else cover.neutral_material(role)
        if not data or len(data) != width * height * 4:
            raise ValueError('Texture size')
        if coverage:
            data = bytearray(data)
            data[3::4] = coverage
            info['clip'] = 3
        else:
            info['clip'] = cover.material_mode(data, bool(path))
        blocks.append(data)
    header = json.dumps(dict(vertices=vertices, uv=color, indices=len(selected),
                             parts=draws, textures=textures, controls=controls,
                             skipped=skipped, geometry=geometry_key, delta=geometry == geometry_key,
                             plan=plan, forms=count_forms, partial_forms=partial_forms), separators=(',', ':')).encode()
    if len(header) + 8 + sum(map(len, blocks)) > MAX_BYTES:
        raise ValueError('Model size')
    chunks = [struct.pack('<I', len(header)), header, bytes(-len(header) % 4), *blocks]
    # The worker writes decoded blocks directly to the pipe without a
    # second contiguous copy of the complete high-resolution payload.
    return chunks if stream else b''.join(chunks)


def load(path, cached='', quality=4096, state=None, known=(), live=False, geometry='', stream=False, form=0):
    if type(form) is not int or not 0 <= form < 8:
        raise ValueError('Form')
    if quality not in (1024, 2048, 4096):
        raise ValueError('Texture quality')
    library.safe(path, library.WU)
    if not path.is_dir() or path == library.WU:
        raise ValueError('WWMI folder')

    def fingerprint():
        labels = viewer_options.metadata_file(path)
        stamp = labels.stat().st_mtime_ns if labels else 0
        metadata = [(str(ini), ini.stat().st_mtime_ns) for ini in forms.metadata_files(path)]
        for file in (path / 'read.txt', path / '读.txt'):
            if file.is_file() and not file.is_symlink():
                metadata.append((file.name, file.stat().st_mtime_ns))
        return hashlib.sha256(f'{quality}:{cover.preview_stamp(path, True)}:{stamp}:{metadata}'.encode()).hexdigest()

    revision = fingerprint()
    variant = json.dumps([form, state or {}], sort_keys=True)
    stamp = hashlib.sha256((revision + str(live) + variant).encode()).hexdigest()
    if not isinstance(known, dict):
        known = dict.fromkeys(known)
    if stamp == cached:
        return stamp, b''
    payload = prepare(path, quality, state, known, revision, live, geometry, stream, form)
    if fingerprint() != revision:
        raise ValueError('Model changed')
    return stamp, payload


def run():
    request = json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}
    stamp, data = load(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]),
                       request.get('state'), request.get('known', ()),
                       request.get('live', False), request.get('geometry', ''), stream=True, form=request.get('form', 0))
    # PyInstaller's windowed executable has no sys.stdout, but QProcess supplies
    # a pipe as the Windows standard output handle.
    if sys.stdout is None:
        import ctypes
        import msvcrt
        get_handle = ctypes.windll.kernel32.GetStdHandle
        get_handle.restype = ctypes.c_void_p
        output = os.fdopen(msvcrt.open_osfhandle(get_handle(-11), os.O_BINARY), 'wb')
    else:
        output = sys.stdout.buffer
    output.write(stamp.encode('ascii'))
    for block in data:
        output.write(block)
    output.flush()
