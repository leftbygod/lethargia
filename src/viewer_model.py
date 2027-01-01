"""WuWa viewer payload. The static preview and viewer share the WWMI reader."""
import array
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile

import library
import modelcover as cover
import viewer_options
import viewer_forms as forms
from wuwa.scene import resident_selection

MAX_BYTES = 192 * 1024**2


def image_size(width, height, maximum):
    scale = min(1, maximum / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def read_pixels(path, record, size):
    """Read the closest mip at or above the target. Avoid skipping BC blocks
    in single-level DDS files, which would discard fine detail across the atlas."""
    from PIL import Image
    width, height, kind = record
    if kind == 0:
        with path.open('rb') as stream:
            stream.seek(148)
            pixels = stream.read(width * height * 4)
        if len(pixels) != width * height * 4:
            raise ValueError('DDS data')
        if (width, height) == size:
            return pixels
        image = Image.frombytes('RGBA', (width, height), pixels)
        rgb = image.convert('RGBX').resize(size, Image.Resampling.BOX)
        alpha = image.getchannel('A').resize(size, Image.Resampling.BOX)
        data = bytearray(rgb.tobytes())
        data[3::4] = alpha.tobytes()
        return data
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


def prepare(path, quality=4096, state=None, known=None, revision='', live=False, geometry='', stream=False, form=0):
    from wuwa.scene import scenes
    with contextlib.closing(scenes(path, state=state, live=live, form=form)) as candidates:
        for scene in candidates:
            try:
                return pack(scene.buffers, scene.commands, scene.parts, scene.materials,
                            scene.color, quality, scene.opacity, scene.masks, scene.controls,
                            scene.skipped, known or {}, revision, scene.plan, geometry,
                            scene.origin, stream, scene.count_forms, scene.partial, scene.issues)
            except (ValueError, struct.error):
                continue
    raise ValueError('No usable WWMI mesh')


def pack(buffers, commands, parts, materials, color, quality, opacity, masks,
         controls, skipped, known, revision, plan=None, geometry='', origin=None, stream=False,
         count_forms=1, partial_forms=False, issues=None):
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
        if issues and (start, count) in issues:
            draws[-1]['issue'] = issues[start, count]
        elif not material:
            draws[-1]['issue'] = 'unknown'
        selected.extend(draw)
    textures = []
    identity = hashlib.sha256(repr((origin, list(ranges), vertices, color)).encode())
    identity.update(positions)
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
        stat = path.stat() if path else None
        source = hashlib.sha256(repr((path, stat.st_size, stat.st_mtime_ns) if stat else role).encode()).hexdigest()
        mask_info = mask.stat() if mask else None
        identity = (source, mask, mask_info.st_mtime_ns if mask_info else None,
                    width, height, index in blended)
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
    if 'workspace' in request:
        tempfile.tempdir = request['workspace']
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
