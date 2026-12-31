"""Resolve resource declarations inside the selected WuWa package."""
import os
import re
import shutil
from library import P, safe
from . import ini

ASSET_EXTENSIONS=('.dds','.buf','.ib','.vb','.bin','.buffer','.dat','.raw')

def asset_catalog(root):
    # INI values are lookup keys, never paths to open.
    files = {}
    for folder, subs, names in os.walk(root):
        base = P(folder)
        subs[:] = [n for n in subs if not n.upper().startswith('DISABLED')
                   and not (base / n).lstat().st_file_attributes & 1024]
        for name in names:
            if not name.lower().endswith(ASSET_EXTENSIONS):
                continue
            path = base / name
            if not path.lstat().st_file_attributes & 1024:
                files[path.relative_to(root)] = path
    return files


def asset_lookup(files, relative, value):
    value = value.strip().strip('"').strip()
    if not value or ':' in value or '\x00' in value or value.startswith(('/', '\\')):
        return
    parts = list(relative.parts)
    for part in P(value).parts:
        if part == '..':
            if not parts:
                return
            parts.pop()
        else:
            parts.append(part)
    return files.get(P(*parts))


def resources(source, files, relative):
    entries = {}
    for section in ini.own(source):
        if not section.name.startswith('resource'):
            continue
        fields = {c.op: c.arg for c in section.commands}
        if 'filename' not in fields:
            continue
        path = asset_lookup(files, relative, fields['filename'])
        if path:
            entries[section.name] = (path, fields.get('format', ''))
    return entries


class MeshFiles:
    def __init__(self, pos, idx, tex, images, refs, short=False):
        self.parent = pos.parent.parent
        self.buffers = {'Position.buf': pos, 'Index.buf': idx, 'TexCoord.buf': tex}
        self.refs = refs
        self.images = images
        self.short = short
        self.catalog = {}
        self.defaults = {}

    def __truediv__(self, key):
        return self.buffers[key]

    def relative_to(self, root):
        return self.buffers['Position.buf'].relative_to(root).parent

    def expand_indices(self, folder):
        import array
        expanded = folder / 'indices.bin'
        with self.buffers['Index.buf'].open('rb') as stream, expanded.open('wb') as dest:
            while data := stream.read(262144):
                dest.write(array.array('I', array.array('H', data)).tobytes())
        self.buffers['Index.buf'] = expanded
        self.short = False

    def stage(self, folder, color):
        position = self.buffers['Position.buf'].parent
        names = ['Position.buf', 'Index.buf'] + (['TexCoord.buf'] if color else [])
        if all(self.buffers[k] == position / k for k in names):
            return position
        for key in names:
            shutil.copyfile(self.buffers[key], folder / key)
        return folder


def make_mesh(root, entries, bound):
    """Check actual buffer layout before exposing a mesh to either renderer."""
    def role(slot, default):
        return entries.get(bound.get(slot, default))

    pos = role('vb0', 'resourcepositionbuffer')
    idx = role('ib', 'resourceindexbuffer')
    tex = role('vb2', 'resourcetexcoordbuffer')
    if not pos or not idx:
        return
    a, b = pos[0], idx[0]
    c = tex[0] if tex else None
    short = bool(re.search(r'\br16_uint\b|dxgi_format_r16_uint', idx[1]))
    if a == b or a.suffix.lower() == '.dds' or b.suffix.lower() == '.dds':
        return
    safe(a, root)
    safe(b, root)
    size, length = a.stat().st_size, b.stat().st_size
    if not 0 < size <= 24000000 or size % 12:
        return
    if not 0 < length <= (24000000 if short else 48000000) or length % (6 if short else 12):
        return
    if c:
        safe(c, root)
        if c.stat().st_size * 3 != size * 4:
            c = None
    refs = {k: v[0] for k, v in entries.items() if v[0].suffix.lower() == '.dds'}
    mesh = MeshFiles(a, b, c, list(dict.fromkeys(refs.values())), refs, short)
    mesh.catalog = entries
    mesh.defaults = bound
    return mesh


def mesh_options(root, docs, files):
    """Resolve unqualified references in the declaring document first."""
    shared = {}
    ambiguous = set()
    table = []
    for path, source in docs:
        entries = resources(source, files, path.parent.relative_to(root))
        for section in ini.own(source):
            if section.name not in entries:
                continue
            for key in {section.name, ini.qualified(section)}:
                if key in shared and shared[key] != entries[section.name]:
                    ambiguous.add(key)
                shared[key] = entries[section.name]
        table.append((source, entries))
    for key in ambiguous:
        shared.pop(key)

    for source, local in table:
        sections = ini.own(source)
        if not any(s.name.startswith('textureoverride') and
                   any(c.op in ('drawindexed', 'run') for c in s.commands) for s in sections):
            continue
        entries = shared | local
        bound = {}
        # A standalone buffer list supplies the document defaults. Active draws
        # can then override individual slots through any nested command.
        commands = [c for section in sections for c in section.commands]
        commands.extend(c for section in sections if section.name.startswith('textureoverride')
                        for c, _ in ini.guarded(source, section))
        for command in commands:
            if command.op in ('vb0', 'ib', 'vb2'):
                name = command.arg.removeprefix('ref ').strip()
                if name in entries:
                    bound.setdefault(command.op, name)
        mesh = make_mesh(root, entries, bound)
        if not mesh:
            continue
        # Some exporters leave original atlases in Textures but omit the
        # Resource declaration. Index only the mesh's own texture directory.
        texture_dir = mesh.parent / 'Textures'
        declared = set(mesh.images)
        mesh.images.extend(path for path in files.values()
                           if path.parent == texture_dir and path.suffix.lower() == '.dds'
                           and path not in declared)
        draws = [c for s in sections for c in s.commands if c.op == 'drawindexed']
        if len(draws) == 1 and draws[0].arg == 'auto':
            count = (mesh / 'Index.buf').stat().st_size // (2 if mesh.short else 4)
            from dataclasses import replace
            linked = tuple(replace(s, commands=tuple(
                ini.Command(c.line, c.op, f'{count}, 0, 0') if c is draws[0] else c
                for c in s.commands)) for s in ini.program(source))
            source = ini.Source(source, linked, source.file)
        yield (mesh / 'Position.buf').stat().st_size, mesh, source


def draw_mesh(root, mesh, draw, cache):
    """Resolve each draw against the defaults of its own document."""
    # Shape-keyed RW copies have no on-disk buffer. Use the authored bind pose.
    bindings = mesh.defaults | dict(draw.buffers)
    key = tuple(bindings.get(slot) for slot in ('vb0', 'ib', 'vb2'))
    if key not in cache:
        selected = make_mesh(root, mesh.catalog, bindings)
        if selected is None:
            raise ValueError('Missing draw buffer')
        selected.refs.update(mesh.refs)
        selected.images = mesh.images
        cache[key] = selected
    return cache[key]


def geometry(root, mesh, draws, folder):
    """Normalize signed base vertices and overlapping index ranges for both engines."""
    import array
    from dataclasses import replace

    cache = {}
    sources = [draw_mesh(root, mesh, draw, cache) for draw in draws]
    if not sources:
        return mesh, draws, False
    if len(cache) == 1 and all(not d.base and d.first % 3 == 0 for d in draws):
        selected = sources[0]
        if selected.short:
            selected.expand_indices(folder)
        return selected, draws, False

    position = folder / 'Position.buf'
    uv = folder / 'TexCoord.buf'
    index = folder / 'Index.buf'
    offsets = {}
    remapped = []
    vertex_count = index_count = 0
    has_uv = any(item / 'TexCoord.buf' for item in sources)
    with position.open('wb') as positions, uv.open('wb') as coords, index.open('wb') as indices:
        for draw, item in zip(draws, sources):
            pos = item / 'Position.buf'
            tex = item / 'TexCoord.buf'
            key = pos, tex
            vertices = pos.stat().st_size // 12
            if key not in offsets:
                if vertex_count + vertices > 2000000:
                    raise ValueError('Vertex limit')
                offsets[key] = vertex_count
                vertex_count += vertices
                with pos.open('rb') as stream:
                    shutil.copyfileobj(stream, positions)
                if tex:
                    with tex.open('rb') as stream:
                        shutil.copyfileobj(stream, coords)
                elif has_uv:
                    coords.write(bytes(16 * vertices))
            width = 2 if item.short else 4
            if draw.count % 3 or index_count + draw.count > 12000000:
                raise ValueError('Draw range')
            with (item / 'Index.buf').open('rb') as stream:
                stream.seek(draw.first * width)
                data = stream.read(draw.count * width)
            if len(data) != draw.count * width:
                raise ValueError('Index range')
            raw = array.array('H' if item.short else 'I', data)
            if min(raw) + draw.base < 0 or max(raw) + draw.base >= vertices:
                raise ValueError('Vertex range')
            shift = offsets[key] + draw.base
            array.array('I', (i + shift for i in raw)).tofile(indices)
            remapped.append(replace(draw, first=index_count, base=0,
                                    bindings=draw.bindings if tex else ()))
            index_count += draw.count
    combined = MeshFiles(position, index, uv if has_uv else None, mesh.images, mesh.refs)
    combined.parent = mesh.parent
    combined.catalog = mesh.catalog
    return combined, remapped, True
