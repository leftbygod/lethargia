"""Shared WuWa scene preparation. Buffers live until the scene is consumed."""
import array
import contextlib
from dataclasses import dataclass
import math
from pathlib import Path
import struct
import tempfile

import library
import modelcover as cover
import viewer_options
import viewer_forms as forms
import viewer_bindings as bindings
import viewer_rules as rules
from . import evaluate, ini, resources
from .state import switches
from .materials import color_inputs, surface_diagnostics


def binding_id(slots, command, alpha):
    component, bindings = slots[command]
    return [component, sorted([k,v] for k,v in bindings.items()), alpha.get(command, 1)]


def buffer_signature(result):
    return {d.key: list(map(list, d.buffers)) for d in result.draws}


def companion_names(root, mesh, source, result):
    # A companion INI may reuse the main document's identifiers for
    # different images. Resolve by its own declaration in the safe catalog.
    files = {path.relative_to(root): path for path in mesh.images if path.is_relative_to(root)}
    relative = Path(source.file).parent.relative_to(root)
    names = {}
    aliases = {path: name for name, path in mesh.refs.items()}
    for section in ini.own(source):
        if section.name not in result.refs or 'filename' not in section.fields:
            continue
        path = resources.asset_lookup(files, relative, section.fields['filename'])
        if mesh.refs.get(section.name) == path:
            continue
        if path is None:
            result.diagnostics.add('unresolved companion resource: ' + section.name)
            names[section.name] = 'unresolved:' + section.name
        else:
            if path not in aliases:
                aliases[path] = 'companion:' + str(path.relative_to(root))
                mesh.refs[aliases[path]] = path
            names[section.name] = aliases[path]
    return names


def manifest(source, values, controls, slots, opacity, active):
    if len(source) > 700_000:
        return None
    program = ini.encode(source)
    if len(repr(program)) > 700_000:
        return None
    used = rules.dependencies(source)[1]
    inputs = dict(values)
    locked = {key for control in controls for key in control['key'].split(',')}
    result = evaluate.Evaluation(source, rules.context(source, values), locked=locked).run()
    return dict(program=program, values=inputs, used=sorted(used), refs=sorted(result.refs),
                overrides={key: sorted(names) for key, names in result.overrides.items()},
                channels={d.key: list(d.channels) for d in result.draws if d.channels},
                buffers=buffer_signature(result),
                slots={cmd: binding_id(slots, cmd, opacity) for cmd in slots},
                active=sorted(active))


def evaluate_plan(plan, controls, state, resident, offset=0):
    values = plan['values'].copy()
    for control in controls:
        key = control['key']
        if key in state:
            names = control.get('local', key).split(',')
            values.update(zip(names, map(float, control['states'][state[key]])))
    if plan.get('remapped'):
        # Packed offsets belong to this particular set of active draws.
        if any(values.get(k) != v for k, v in plan['values'].items()):
            return
        return [int(key.split()[0]) + offset for key in plan['active']]
    source = ini.decode(plan['program'])
    if any(values.get(k) != value for k, value in plan.get('material_inputs', {}).items()):
        return
    flags = plan.get('flags', {}) | plan.get('material_inputs', {})
    for control in controls:
        for key in control.get('local', control['key']).split(','):
            if key in values:
                flags[key] = values[key]
    values = rules.variables(source, values, set(plan['used']), plan.get('aliases'), flags)
    slots, opacity = {}, {}
    refs = set()
    result = evaluate.Evaluation(source, rules.context(source, values), locked=flags).run()
    evaluate.project(result, slots, refs, opacity)
    if plan.get('channels', {}) != {d.key: list(d.channels) for d in result.draws if d.channels}:
        return
    if sorted(refs) != plan['refs']:
        return
    if plan.get('overrides', {}) != {key: sorted(names) for key, names in result.overrides.items()}:
        return
    if any(d.base or (d.key in plan['buffers'] and plan['buffers'][d.key] != list(map(list, d.buffers)))
           for d in result.draws):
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
    if active is None:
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


def accessory_contact(primary, child, managed=False):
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
    if height < 90 or low < lo or high > hi + height * .15 or high - low > height * (.62 if managed else .4):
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
    return contacts >= len(sample) * (.10 if managed else .25)


def anonymous_attachment(path, primary, source, mesh, text):
    if primary.parent != path or mesh.parent == path or not mesh.parent.is_relative_to(path):
        return False
    if rules.namespace(text) or any('managed_slot_id' in rules.local_values(s, {}) for s in (text, source)):
        return False
    layouts = [forms.object_layout(s) for s in (source, text)]
    if not all(layouts) or layouts[0][1] == layouts[1][1]:
        return False
    for layout in layouts:
        if int(layout[1]) != sum(int(item[1]) for item in layout[2].values()):
            return False
    if len(layouts[0][2]) < 3 or len(layouts[1][2]) > 2:
        return False
    if not mesh.refs:
        return False
    return accessory_contact(primary, mesh)


def linked_parts(path, options, primary, source, values):
    """Require a scoped link or a verified, physically attached local object."""
    scope = rules.namespace(source)
    if not (primary / 'TexCoord.buf'):
        return
    slot = values.get('managed_slot_id')
    declarations = {ini.qualified(s) for s in ini.own(source) if s.name.startswith('commandlist')}
    size = (primary / 'Position.buf').stat().st_size
    attached = set()
    limit = .35 if not scope and slot is not None else .25
    for length, mesh, text in options:
        if mesh is primary or text is source or length > size * limit or not (mesh / 'TexCoord.buf'):
            continue
        if not cover.component_id(text) or cover.component_id(text) == cover.component_id(source):
            continue
        if not scope and slot is None:
            if anonymous_attachment(path, primary, source, mesh, text):
                yield mesh, text, rules.local_values(text, {})
            continue
        if slot is None or 'managed_slot_id' not in rules.local_values(text, {}):
            continue
        local = rules.local_values(text, values)
        if local.get('managed_slot_id') != slot:
            continue
        links = {c.arg for s in ini.own(text) for c in s.commands if c.op == 'run'}
        if scope and not declarations.intersection(links):
            continue
        if len(ini.components(text)) > 2:
            continue
        # Reject a second body, face, or a distant object in a different pose.
        with (mesh / 'Position.buf').open('rb') as stream:
            points = array.array('f', stream.read())
        heights = points[2::3]
        if not heights or min(heights) < 10 or max(heights) - min(heights) > 85:
            continue
        if not scope:
            # A managed head attachment can have a separate object hash and
            # no command-list link. Exclude duplicate copies of the same mesh.
            if rules.namespace(text) or not mesh.parent.is_relative_to(path):
                continue
            if not accessory_contact(primary, mesh, managed=True):
                continue
            # A second object may reuse the same GUID with mismatched buffers.
            # Check its actual active ranges before reserving the attachment.
            draws = evaluate.Evaluation(text, rules.context(text, local)).run().draws
            indices = (mesh / 'Index.buf').stat().st_size // (2 if mesh.short else 4)
            if not draws or any(d.first + d.count > indices for d in draws):
                continue
            guid = local.get('object_guid')
            if guid is None or guid in attached:
                continue
            attached.add(guid)
        yield mesh, text, local


def attach_linked(path, linked, state, paired, folder, commands,
                  parts, materials, opacity, controls, plan, issues):
    """Join verified draw ranges with separate index and material namespaces."""
    for child, text, local in linked:
        scope = rules.namespace(text) or child.relative_to(path).as_posix()
        prefix = scope + ':'
        changes = {key[len(prefix):]: value for key, value in state.items() if key.startswith(prefix)}
        child_controls, _ = switches(path, text, local, changes, origin=child.parent)
        local = rules.variables(text, local, rules.dependencies(text)[1])
        slots, fades = {}, {}
        result = evaluate.Evaluation(text, rules.context(text, local)).run()
        workspace = folder / ('child-' + str(len(plan.get('children', ()))))
        workspace.mkdir(exist_ok=True)
        child, result.draws, remapped = resources.geometry(path, child, result.draws, workspace)
        evaluate.project(result, slots, opacity=fades)
        active = set(slots)
        catalog, catalog_fades = {}, {}
        if not remapped and child_controls:
            cover.batches(text, local, catalog, opacity=catalog_fades, all_ranges=True)
            limit = (child / 'Index.buf').stat().st_size // 4
            catalog = {key: value for key, value in catalog.items()
                       if sum(map(int, key.split())) <= limit}
        for command, item in catalog.items():
            if item[0] is not None and command not in slots:
                slots[command] = item
                if command in catalog_fades:
                    fades[command] = catalog_fades[command]
        if not slots:
            continue
        extra = {}
        rendered = color_inputs(path, child, text, '\n'.join(slots), slots, local, extra,
                                first=max(materials, default=0), active=result.refs, visible=active,
                                evaluation=result)
        if not rendered:
            continue
        child_plan = manifest(text, local, child_controls, slots, fades, active)
        if not child_plan:
            continue
        if remapped:
            child_plan['remapped'] = True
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
        child_issues = surface_diagnostics(text, child, slots, rendered, extra)
        issues.update({(start + base, count): issue for (start, count), issue in child_issues.items()})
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


@dataclass
class Scene:
    buffers: object
    commands: str
    parts: dict
    materials: dict
    color: bool
    opacity: dict
    masks: dict
    controls: list
    skipped: bool
    plan: dict | None
    origin: Path
    count_forms: int
    partial: bool
    draws: tuple
    diagnostics: frozenset
    issues: dict


def scenes(path, state=None, live=False, form=0, inputs=None, color=True):
    options, values, _ = inputs or cover.wuwa_inputs(path)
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
            control_keys = {key for control in controls for key in control['key'].split(',')}
            flags = current.flags.copy()
            flags.update({key: selected[key] for key in control_keys})
            selected = rules.variables(source, selected, rules.dependencies(source)[1],
                                       current.aliases, flags)
            opacity = {}
            result = evaluate.Evaluation(source, rules.context(source, selected),
                                         locked=flags).run()
            # Texture-only documents in the same folder can bind the original
            # object's resources with standalone this overrides.
            for file in {s.file for s in ini.program(source) if s.file != source.file
                         and Path(s.file).parent == Path(source.file).parent
                         and s.name.startswith('textureoverride') and any(
                             c.op == 'this' for c, _ in ini.guarded(source, s))}:
                secondary = ini.Source('', ini.program(source), file)
                if ini.components(secondary) or (rules.namespace(secondary) and
                                                 rules.namespace(secondary) != rules.namespace(source)):
                    continue
                context = rules.context(secondary, rules.local_values(secondary, selected))
                overrides = evaluate.Evaluation(secondary, context).run()
                aliases = companion_names(path, mesh, secondary, overrides)
                result.diagnostics.update(overrides.diagnostics)
                result.refs.update(aliases.get(name, name) for name in overrides.refs)
                for digest, names in overrides.overrides.items():
                    names = frozenset(aliases.get(name, name) for name in names)
                    result.overrides[digest] = result.overrides.get(digest, frozenset()) | names
            original = tuple(result.draws)
            # With every part switched off, keep a checked geometry catalog
            # for the camera and controls, but leave the active set empty.
            hidden = not original and live and bool(controls)
            if hidden:
                catalog = evaluate.Evaluation(source, rules.context(source, selected),
                                              all_ranges=True, locked=flags).run()
                result.draws = [draw for draw in catalog.draws if draw.component is not None]
                if not result.draws:
                    continue
            try:
                mesh, result.draws, remapped = resources.geometry(
                    path, mesh, result.draws, Path(stack.enter_context(tempfile.TemporaryDirectory())))
            except (OSError, ValueError, OverflowError):
                continue
            body = evaluate.project(result, slots, opacity=opacity)
            if not body and not (live and controls):
                continue
            limit = (mesh / 'Index.buf').stat().st_size // 4
            if any(d.first + d.count > limit for d in result.draws):
                continue
            if not alternatives and not profiles:
                profiles = forms.hash_profiles(path, mesh, source, slots)
                if profiles and form < len(profiles):
                    current = profiles[form]
            count_forms = len(alternatives or profiles) or 1
            if form >= count_forms:
                continue
            active = set() if hidden else set(slots)
            linked = list(linked_parts(path, options, mesh, source, selected))
            plan = None
            if live and (controls or linked or count_forms > 1):
                catalog, fades = {}, {}
                if not remapped and original and len(source) <= 700_000:
                    all_draws = evaluate.Evaluation(source, rules.context(source, selected),
                                                    all_ranges=True, locked=flags).run()
                    evaluate.project(all_draws, catalog, opacity=fades)
                    for draw in all_draws.draws:
                        if draw.base or draw.buffers != original[0].buffers or draw.first + draw.count > limit:
                            catalog.pop(draw.key, None)
                for command, item in catalog.items():
                    if item[0] is not None and command not in slots:
                        slots[command] = item
                        if command in fades:
                            opacity[command] = fades[command]
                body = '\n'.join(slots)
                plan = manifest(source, selected, controls, slots, opacity, active)
                if hidden and plan is None:
                    continue
                if plan is not None:
                    if remapped or hidden:
                        # Rebuild on a state change so conditional buffer and
                        # texture assignments are evaluated in the real state.
                        plan['remapped'] = True
                    elif original:
                        plan['buffers'].update({key: list(map(list, original[0].buffers))
                                                for key in catalog if key not in active})
                    if count_forms > 1:
                        plan.update(aliases=current.aliases, flags={
                            k: v for k, v in current.flags.items() if k not in control_keys})
                    files = [f for f in library.inis(path)]
                    files.extend(mesh.images)
                    files.extend(mesh.buffers.values())
                    files.extend(path for path, _ in mesh.catalog.values())
                    labels = viewer_options.metadata_file(path)
                    if labels:
                        files.append(labels)
                    plan['files'] = [str(f) for f in dict.fromkeys(files) if f and f.is_relative_to(path)]
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                colored = color and bool(mesh / 'TexCoord.buf')
                materials = {}
                if colored:
                    dependencies = bindings.resolve(path, mesh, source, selected, current, slots, options,
                                                    {draw.origin: draw.key for draw in result.draws}, result)
                    ident = cover.component_id(source)
                    if current.materials:
                        for component, bound in slots.values():
                            if component in current.materials and current.materials[component] in bound.values():
                                bound['diffuse'] = current.materials[component]
                    shared = {}
                    if not current.materials and candidates.get(ident):
                        shared = bindings.shared_atlases(path, mesh, source, slots, candidates[ident], active, bool(current.flags))
                    if plan and dependencies:
                        plan['material_inputs'] = {k: selected[k] for k in control_keys & dependencies}
                    if plan and result.overrides:
                        plan['overrides'] = {key: sorted(names) for key, names in result.overrides.items()}
                commands = color_inputs(path, mesh, source, body, slots, selected, materials,
                                              extras=extras.get(cover.component_id(source), ()), shared_maps=shared,
                                              active=result.refs, visible=active, evaluation=result) if colored else None
                if not commands:
                    colored = False
                    commands = body
                elif any('unresolved' in bound for _, bound in slots.values()):
                    skipped = True
                parts = {tuple(map(int, key.split())): component
                         for key, (component, _) in slots.items()}
                issues = surface_diagnostics(source, mesh, slots, commands, materials) if colored else {}
                buffers = mesh
                try:
                    if colored and linked:
                        if plan is None:
                            plan = manifest(source, selected, controls, slots, opacity, active)
                            if plan is None:
                                continue
                            plan['files'] = []
                        buffers, commands = attach_linked(
                            path, linked, state or {}, buffers, folder,
                            commands, parts, materials, opacity, controls, plan, issues)
                    if not live:
                        plan = None
                    masks = {}
                    for line in commands.splitlines() if colored else ():
                        start, count, material = map(int, line.split()[:3])
                        if not material:
                            continue
                        diffuse = materials[material][0]
                        if not diffuse or not diffuse.stem.lower().endswith('_d'):
                            continue
                        bound = slots.get(f'{start} {count}', (None, {}))[1]
                        for name in bound.values():
                            light = mesh.refs.get(name)
                            if (light and diffuse.parent == light.parent and
                                    light.stem.lower() == diffuse.stem[:-2].lower() + '_l'):
                                masks.setdefault(material, {})[start] = light
                                break
                    yield Scene(buffers, commands, parts, materials, colored,
                                opacity, masks, controls, skipped, plan, mesh.parent,
                                count_forms, current.partial, original,
                                frozenset(result.diagnostics), issues)
                except (ValueError, struct.error):
                    continue
