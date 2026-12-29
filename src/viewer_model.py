"""WuWa viewer payload. The static preview and viewer share the WWMI reader."""
import array
import contextlib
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


def prepare(path):
    options, values, _ = cover.wuwa_inputs(path)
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
                commands = cover.color_inputs(path, mesh, source, body, folder, slots,
                                              values, partial=True) if color else None
                if not commands:
                    color = False
                    commands = body
                parts = {tuple(map(int, key.split())): component
                         for key, (component, _) in slots.items()}
                buffers, commands = cover.attach_mesh(path, mesh, options, values, commands,
                                                      folder, color, parts)
                try:
                    return pack(buffers, commands, parts, folder, color)
                except (ValueError, struct.error):
                    continue
    raise ValueError('No usable WWMI mesh')


def pack(buffers, commands, parts, folder, color):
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
    for index in sorted({draw['material'] for draw in draws} - {0}):
        file = folder / f'{index}.rgba'
        size += file.stat().st_size
        if size > MAX_BYTES:
            raise ValueError('Model size')
        data = file.read_bytes()
        side = math.isqrt((len(data) - 1) // 4)
        if side * side * 4 + 1 != len(data):
            raise ValueError('Texture size')
        textures.append(dict(id=index, side=side, clip=data[0]))
        blocks.append(data[1:])
    header = json.dumps(dict(vertices=vertices, uv=color, indices=len(selected),
                             parts=draws, textures=textures), separators=(',', ':')).encode()
    return b''.join([struct.pack('<I', len(header)), header, bytes(-len(header) % 4), *blocks])


def load(path, cached=''):
    library.safe(path, library.WU)
    if not path.is_dir() or path == library.WU:
        raise ValueError('WWMI folder')
    stamp = cover.preview_stamp(path, False)
    payload = b'' if stamp == cached else prepare(path)
    if payload and cover.preview_stamp(path, False) != stamp:
        raise ValueError('Model changed')
    return stamp, payload


def run():
    stamp, data = load(Path(sys.argv[2]), sys.argv[3])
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
    output.write(stamp.encode('ascii') + data)
    output.flush()
