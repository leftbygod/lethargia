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
        for section in sections:
            for command in section.commands:
                if command.op in ('vb0', 'ib', 'vb2'):
                    name = command.arg.removeprefix('ref ').strip()
                    if name in entries:
                        bound.setdefault(command.op, name)
        mesh = make_mesh(root, entries, bound)
        if not mesh:
            continue
        draws = [c for s in sections for c in s.commands if c.op == 'drawindexed']
        if len(draws) == 1 and draws[0].arg == 'auto':
            count = (mesh / 'Index.buf').stat().st_size // (2 if mesh.short else 4)
            linked = tuple(ini.Section(s.file, s.scope, s.name, tuple(
                ini.Command(c.line, c.op, f'{count}, 0, 0') if c is draws[0] else c
                for c in s.commands)) for s in ini.program(source))
            source = ini.Source(source, linked, source.file)
        yield (mesh / 'Position.buf').stat().st_size, mesh, source


def selected_mesh(root, mesh, draws):
    """Use the active pass's buffer bindings, including aliases and form switches."""
    bindings = [dict(draw.buffers) for draw in draws if draw.buffers]
    if not bindings:
        return mesh
    first = bindings[0]
    if any(item != first for item in bindings):
        raise ValueError('Different draw buffer sets')
    selected = make_mesh(root, mesh.catalog, mesh.defaults | first)
    if selected is None:
        raise ValueError('Missing draw buffer')
    if selected.buffers == mesh.buffers:
        return mesh
    selected.refs.update(mesh.refs)
    return selected
