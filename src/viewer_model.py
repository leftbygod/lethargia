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


def prepare(path, quality=4096):
    options, values, _ = cover.wuwa_inputs(path)
    extras = cover.local_materials(path, options)
    with contextlib.ExitStack() as stack:
        for _, mesh, _ in options:
            if mesh.short:
                mesh.expand_indices(Path(stack.enter_context(tempfile.TemporaryDirectory())))
        for _, mesh, source in cover.ordered_meshes(options):
            slots = {}
            body = cover.draw_batches(source, values, slots)
            if not body:
                continue
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                color = bool(mesh / 'TexCoord.buf')
                materials = {}
                commands = cover.color_inputs(path, mesh, source, body, folder, slots,
                                              values, partial=True, materials=materials,
                                              extras=extras.get(cover.component_id(source), ())) if color else None
                if not commands:
                    color = False
                    commands = body
                parts = {tuple(map(int, key.split())): component
                         for key, (component, _) in slots.items()}
                buffers, commands = cover.attach_mesh(path, mesh, options, values, commands,
                                                      folder, color, parts, materials, extras)
                try:
                    return pack(buffers, commands, parts, materials, color, quality)
                except (ValueError, struct.error):
                    continue
    raise ValueError('No usable WWMI mesh')


def pack(buffers, commands, parts, materials, color, quality):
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
        ranges[start, count] = (material, 'lens' in fields)
    if not ranges or len(ranges) > 4096:
        raise ValueError('Draw count')
    draws = []
    selected = array.array('I')
    for (start, count), (material, lens) in ranges.items():
        draw = indices[start:start + count]
        if max(draw) >= vertices or len(selected) + count > 12000000:
            raise ValueError('Index range')
        draws.append(dict(component=parts.get((start, count)), first=len(selected),
                          count=count, material=material, lens=lens))
        selected.extend(draw)
    textures = []
    blocks = [positions, uv.tobytes(), selected.tobytes()]
    size = sum(map(len, blocks))
    for index, (width, height) in texture_sizes(materials, draws, quality, size).items():
        path, record, role = materials[index]
        data = read_pixels(path, record, (width, height)) if path else cover.neutral_material(role)
        if not data or len(data) != width * height * 4:
            raise ValueError('Texture size')
        textures.append(dict(id=index, width=width, height=height, clip=cover.material_mode(data, bool(path)),
                             fallback=role if not path else None))
        blocks.append(data)
    header = json.dumps(dict(vertices=vertices, uv=color, indices=len(selected),
                             parts=draws, textures=textures), separators=(',', ':')).encode()
    if len(header) + 8 + sum(map(len, blocks)) > MAX_BYTES:
        raise ValueError('Model size')
    return b''.join([struct.pack('<I', len(header)), header, bytes(-len(header) % 4), *blocks])


def load(path, cached='', quality=4096):
    if quality not in (1024, 2048, 4096):
        raise ValueError('Texture quality')
    library.safe(path, library.WU)
    if not path.is_dir() or path == library.WU:
        raise ValueError('WWMI folder')

    def fingerprint():
        return hashlib.sha256(f'{quality}:{cover.preview_stamp(path, True)}'.encode()).hexdigest()

    stamp = fingerprint()
    payload = b'' if stamp == cached else prepare(path, quality)
    if payload and fingerprint() != stamp:
        raise ValueError('Model changed')
    return stamp, payload


def run():
    stamp, data = load(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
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
