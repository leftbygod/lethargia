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
            pixels = cover.decode_blocks(data, width, rows, kind, None, True)
            if not pixels:
                raise ValueError('DDS data')
            start = round(top * size[1] / height)
            end = round((top + rows) * size[1] / height)
            if end == start:
                continue
            target = size[0], end - start
            # WWMI often stores opaque colours under zero alpha. Average each
            # channel independently, without premultiplying the RGB values.
            rgb = Image.frombytes('RGBX', (width, rows), bytes(pixels)).resize(target, Image.Resampling.BOX)
            alpha = Image.frombytes('L', (width, rows), bytes(pixels[3::4])).resize(target, Image.Resampling.BOX)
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


def switches(path, source, values, state):
    """Only numeric cycles that affect a draw or a texture in this mesh."""
    from menu_maker import cycles

    conditions = re.findall(r'(?m)^[ \t]*(?:else\s+)?if\s+([^;\r\n]+)', source)
    used = set(re.findall(r'\$(\w+)', ' '.join(conditions)))
    runtime = {'active', 'activecharacter', 'object_detected', 'mod_enabled', 'modactive'}
    context = dict(values, **dict.fromkeys(runtime, 1))
    # The static preview ignores live WWMI guards. Only a declared slot ID
    # can be checked here, using a local alias that is never written to disk.
    if 'managed_slot_id' in context:
        context['preview_slot'] = context['managed_slot_id']
    controls = []
    seen = set()
    unsupported = []
    comments = {}
    authored = viewer_options.parts(path)
    rows = cycles(path, preview=True, unsupported=unsupported, comments=comments)
    skipped = bool(unsupported)
    if len(rows) > 128:
        skipped = True
    for name, hot, keys, states, _, condition in rows[:128]:
        names = [key[1:] for key in keys]
        targets = {re.sub(r'_f[12]$', '', key) for key in names}
        if not targets.intersection(used) or not set(names) <= values.keys():
            skipped = True
            continue
        variables = set(re.findall(r'\$(\w+)', condition))
        if (not variables <= context.keys() or
                re.sub(r'\$\w+|[ ()<>=!&|.\d-]', '', condition)):
            skipped = True
            continue
        if condition and not cover.enabled(condition.replace('$managed_slot_id', '$preview_slot'), context):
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
        display = viewer_options.describe(source, values, names, states, name, comments[keys], authored)
        controls.append(dict(key=key, hot=hot, current=current, count=len(states), **display))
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


def prepare(path, quality=4096, state=None, known=None, revision=''):
    options, values, _ = cover.wuwa_inputs(path)
    extras = cover.local_materials(path, options)
    with contextlib.ExitStack() as stack:
        for _, mesh, _ in options:
            if mesh.short:
                mesh.expand_indices(Path(stack.enter_context(tempfile.TemporaryDirectory())))
        for _, mesh, source in cover.ordered_meshes(options):
            slots = {}
            selected = values.copy()
            controls, skipped = switches(path, source, selected, state or {})
            opacity = {}
            body = cover.draw_batches(source, selected, slots, opacity)
            if not body:
                continue
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                color = bool(mesh / 'TexCoord.buf')
                materials = {}
                commands = cover.color_inputs(path, mesh, source, body, folder, slots,
                                              selected, partial=True, materials=materials,
                                              extras=extras.get(cover.component_id(source), ())) if color else None
                if not commands:
                    color = False
                    commands = body
                parts = {tuple(map(int, key.split())): component
                         for key, (component, _) in slots.items()}
                buffers, commands = cover.attach_mesh(path, mesh, options, selected, commands,
                                                      folder, color, parts, materials, extras)
                try:
                    masks = {}
                    for line in commands.splitlines() if color else ():
                        start, count, material = map(int, line.split()[:3])
                        if not material:
                            continue
                        diffuse = materials[material][0]
                        if not diffuse or not diffuse.stem.lower().endswith('_d'):
                            continue
                        bindings = slots.get(f'{start} {count}', (None, {}))[1]
                        for name in bindings.values():
                            light = mesh.refs.get(name)
                            if (light and diffuse.parent == light.parent and
                                    light.stem.lower() == diffuse.stem[:-2].lower() + '_l'):
                                masks.setdefault(material, {})[start] = light
                                break
                    return pack(buffers, commands, parts, materials, color, quality,
                                opacity, masks, controls, skipped, known or {}, revision)
                except (ValueError, struct.error):
                    continue
    raise ValueError('No usable WWMI mesh')


def pack(buffers, commands, parts, materials, color, quality, opacity, masks,
         controls, skipped, known, revision):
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
    draws = []
    selected = array.array('I')
    for (start, count), (material, alpha) in ranges.items():
        draw = indices[start:start + count]
        if max(draw) >= vertices or len(selected) + count > 12000000:
            raise ValueError('Index range')
        draws.append(dict(component=parts.get((start, count)), start=start, first=len(selected),
                          count=count, material=material, opacity=alpha))
        selected.extend(draw)
    textures = []
    blocks = [positions, uv.tobytes(), selected.tobytes()]
    size = sum(map(len, blocks))
    blended = {part['material'] for part in draws if part['opacity'] < 1}
    for index, (width, height) in texture_sizes(materials, draws, quality, size).items():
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
                             skipped=skipped), separators=(',', ':')).encode()
    if len(header) + 8 + sum(map(len, blocks)) > MAX_BYTES:
        raise ValueError('Model size')
    return b''.join([struct.pack('<I', len(header)), header, bytes(-len(header) % 4), *blocks])


def load(path, cached='', quality=4096, state=None, known=()):
    if quality not in (1024, 2048, 4096):
        raise ValueError('Texture quality')
    library.safe(path, library.WU)
    if not path.is_dir() or path == library.WU:
        raise ValueError('WWMI folder')

    def fingerprint():
        labels = viewer_options.metadata_file(path)
        stamp = labels.stat().st_mtime_ns if labels else 0
        return hashlib.sha256(f'{quality}:{cover.preview_stamp(path, True)}:{stamp}'.encode()).hexdigest()

    revision = fingerprint()
    stamp = hashlib.sha256((revision + json.dumps(state or {}, sort_keys=True)).encode()).hexdigest()
    if not isinstance(known, dict):
        known = dict.fromkeys(known)
    payload = b'' if stamp == cached else prepare(path, quality, state, known, revision)
    if payload and fingerprint() != revision:
        raise ValueError('Model changed')
    return stamp, payload


def run():
    request = json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}
    stamp, data = load(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]),
                       request.get('state'), request.get('known', ()))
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
    output.write(data)
    output.flush()
