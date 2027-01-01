"""Select proven diffuse bindings and preserve untextured ranges."""
import re
from collections import defaultdict
import modelcover as cover
from . import ini
from .resources import MeshFiles


def descriptor(path):
    match = re.match(r'(?:d-)?(?:components?-|c=)(\d+(?:-\d+)*)\s', path.stem.lower())
    return match[1].split('-') if match else []


def auxiliary(name):
    return bool(re.search(r'(?:shine|gloss|specular|glow|emissive|normal(?:map)?|light(?:map)?|'
                          r'mask|roughness|metallic|materialmap|_n|_l|_m|_s|_ao|_fx)$', name))


def apply_overrides(source, mesh, slots, evaluation):
    """Match active replacements to native texture IDs. A filter's dHash
    can identify the native ID only through an unambiguous local declaration."""
    if not evaluation or not evaluation.overrides:
        return
    filters = {ini.qualified(s): s.fields for s in ini.program(source) if s.name.startswith('filter')}
    filters.update({s.name: s.fields for s in ini.own(source) if s.name.startswith('filter')})
    native = defaultdict(set)
    for path in mesh.images:
        match = re.search(r'\bt=([0-9a-f]{8})\s+d=([0-9a-f]{16})\b', path.stem.lower())
        if match and path.parent == mesh.parent / 'Textures':
            native[match[2]].add(match[1])
    for _, bound in slots.values():
        for slot, name in list(bound.items()):
            path = mesh.refs.get(name)
            match = re.search(r'\bt=([0-9a-f]{8})\b', path.stem.lower()) if path else None
            hashes = {match[1]} if match else native.get(filters.get(slot, {}).get('match_dhash'), set())
            if len(hashes) != 1:
                continue
            replacements = evaluation.overrides.get(next(iter(hashes)))
            if not replacements:
                continue
            if len(replacements) == 1:
                bound[slot] = next(iter(replacements))
            else:
                bound['unresolved'] = ''
                evaluation.diagnostics.add('competing texture overrides')


def component_maps(source, mesh, active, slots, visible, evaluation):
    """A shared atlas needs an active color binding on this object. A filename
    or a different object's filter is insufficient evidence on its own."""
    declared = set()
    for section in ini.program(source):
        for command in section.commands:
            if command.op == 'this' or command.op.startswith(('ps-t', 'resource')):
                name = command.arg.removeprefix('ref ')
                if (name.startswith('resource') and section.scope
                        and section.file != getattr(source, 'file', '') and '\\' not in name):
                    name = 'resource\\' + section.scope + '\\' + name[8:]
                if name in mesh.refs:
                    declared.add(mesh.refs[name])
    confirmed = set()
    owned = {mesh.refs[s.name] for s in ini.own(source)
             if s.name.startswith('resource') and s.name in mesh.refs}
    external = {mesh.refs[ini.qualified(s)] for s in ini.program(source)
                if s.file != getattr(source, 'file', '') and s.name.startswith('resource')
                and ini.qualified(s) in mesh.refs} - owned
    replacements = defaultdict(set)
    if evaluation:
        for digest, names in evaluation.overrides.items():
            if len(names) == 1:
                path = mesh.refs.get(next(iter(names)))
                if path:
                    replacements[path].add(digest)
                if path and re.search(r'\bt=' + re.escape(digest) + r'\b', path.stem.lower()):
                    confirmed.add(path)
    # Remapped native IDs can all point at one texture in a companion
    # override file. Require repeated active, unambiguous replacements.
    confirmed.update(path for path, hashes in replacements.items()
                     if len(hashes) > 1 and path.parent == mesh.parent / 'Textures')
    # Remapped tags can be different from the exported texture IDs. A
    # companion channel with a matching ID anchors the same component.
    anchored = {tuple(descriptor(p)) for p in confirmed}
    remapped = defaultdict(list)
    for path in replacements:
        parts = descriptor(path)
        if (len(parts) == 1 and tuple(parts) in anchored and path in owned
                and path.parent == mesh.parent / 'Textures'):
            remapped[parts[0]].append(path)
    for group in remapped.values():
        sizes = [(min(record[:2]), path) for path in group
                 if (record := cover.dds_record(path,mesh.parent))]
        sizes.sort(reverse=True)
        if len(sizes)>1 and sizes[0][0] >= 2*sizes[1][0]:
            confirmed.add(sizes[0][1])
    linked = {mesh.refs[k] for k in active if k in mesh.refs}
    # A filter assigned on one draw does not bind every component in
    # the export label. Only propagate a whole, independently described
    # atlas set, never a lone colour resource.
    channels = {}
    if evaluation:
        for draw in evaluation.draws:
            channels.setdefault(draw.key, draw.channels)
    filtered = defaultdict(set)
    for key, (owner, bound) in slots.items():
        if visible is not None and key not in visible:
            continue
        atlases = {mesh.refs[name] for slot, name in bound.items()
                   if slot.startswith('filter') and name in mesh.refs}
        if bound.get('diffuse') in mesh.refs:
            atlases = {mesh.refs[bound['diffuse']]}
        if len(atlases) != 1:
            continue
        atlas = atlases.pop()
        parts = descriptor(atlas)
        if owner not in parts:
            continue
        # A second range of the same mesh can reuse its own active map.
        filtered[atlas].add(owner)
        if len(parts) == 1:
            continue
        for name in channels.get(key, ()):
            channel = mesh.refs.get(name)
            if not channel or channel == atlas or descriptor(channel) != parts:
                continue
            if channel.parent != atlas.parent or channel.parent != mesh.parent / 'Textures':
                continue
            color = cover.dds_record(atlas, mesh.parent)
            data = cover.dds_record(channel, mesh.parent, True)
            if color and data and color[:2] == data[:2]:
                filtered[atlas].update(parts)
                break
    candidates = defaultdict(dict)
    unused = []
    for path in mesh.images:
        if path in external and path not in linked and path not in filtered:
            continue
        if path.parent != mesh.parent / 'Textures' and path not in linked:
            continue
        if path in declared and path not in linked and path not in filtered:
            continue
        parts = descriptor(path)
        if parts and len(parts)>1 and path not in filtered and path not in confirmed:
            if path not in declared and path not in linked:
                unused.append(path)
            continue
        if not parts:
            continue
        if path in linked and path not in confirmed and path not in filtered:
            continue
        for component in parts:
            if path in filtered and component not in filtered[path]:
                continue
            candidates[component][path] = len(parts), path in confirmed
    # A complete, active replacement sheet can span the remaining body
    # ranges of this object. A filename by itself is not a binding.
    sheets = {path for path in confirmed if not descriptor(path)
              and surface_rank(path.stem.lower(), set()) == 1}
    channels = {path.stem.lower() for path in confirmed}
    sheet = next(iter(sheets)) if (len(sheets) == 1 and
            {'normalmap', 'lightmap', 'materialmap'} <= channels) else None
    return candidates, sheet, unused


def foreign_filters(source):
    """A global filter from a different mesh targets that mesh's native slots."""
    objects = defaultdict(set)
    for section in ini.program(source):
        if section.component is not None and section.fields.get('hash'):
            objects[section.file].add(section.fields['hash'])
    owner = objects.get(getattr(source, 'file', ''))
    if not owner:
        return set()
    return {ini.qualified(section) for section in ini.program(source)
            if section.name.startswith('resource') and section.scope
            and objects.get(section.file) and objects[section.file].isdisjoint(owner)}


def alternate_surface(source, refs):
    """Match a relocated set of shader inputs to the conventional surface
    layout in the same component. Never import an inactive resource."""
    layouts = defaultdict(lambda: defaultdict(set))
    for section in ini.components(source):
        for command, _ in ini.guarded(source, section):
            if re.fullmatch(r'ps-t\d+', command.op):
                name = command.arg.removeprefix('ref ')
                if name in refs:
                    layouts[section.component][command.op[4:]].add(name)
    return layouts


def relocated_color(layout, bound, refs, root):
    numeric = {k: v for k, v in bound.items() if k.isdecimal() and v in refs}
    if '3' in numeric or len(numeric) < 3:
        return
    names = set(numeric.values())
    if sum(bool(names & layout.get(k, set())) for k in ('0','1','2')) < 2:
        return
    matches = names & layout.get('3', set())
    if len(matches) != 1:
        return
    name = matches.pop()
    record = cover.dds_record(refs[name], root)
    companions = names - {name}
    if (record and not any(cover.dds_record(refs[n], root) for n in companions)
            and sum(bool(cover.dds_record(refs[n], root, True)) for n in companions) >= 2):
        return refs[name]


def surface_rank(name, sheets):
    if name.endswith('d') and name[:-1] in sheets:
        return 0
    if re.search(r'(?:diffuse|albedo|basecolor|_d\d*)$', name):
        return 1
    return 2


def surface_slots(bindings, refs):
    """Use the active sheet's diffuse/normal pair before incidental shader inputs."""
    numeric = [slot for slot in bindings if slot.isdecimal()]
    names = {slot: refs[bindings[slot]].stem.lower() for slot in numeric if bindings[slot] in refs}
    sheets = {name[:-1] for name in names.values() if name.endswith('n')}
    def rank(slot):
        return surface_rank(names.get(slot, ''), sheets)
    preferred = ['9', '1', '2', '0']
    candidates = preferred + [slot for slot in numeric if slot not in preferred and rank(slot) < 2]
    return sorted(candidates, key=rank)


def surface_diagnostics(source, mesh, slots, commands, materials):
    """Report only evidence already available to the material resolver."""
    declared = defaultdict(list)
    for section in ini.own(source):
        if not section.name.startswith('resource'):
            continue
        filename = section.fields.get('filename', '').replace('\\','/').split('/')[-1]
        match = re.match(r'(?:c=|components?-)(\d+(?:-\d+)*)\s', filename)
        if match:
            for component in match[1].split('-'):
                declared[component].append(filename)
    issues = {}
    for line in commands.splitlines():
        start, count, material = map(int, line.split()[:3])
        key = start, count
        if material:
            if materials[material][0] is None:
                issues[key] = 'approximate'
            continue
        component, bound = slots[f'{start} {count}']
        names = declared[component]
        if not bound and not names:
            issues[key] = 'unbound' if component is not None else 'unknown'
        elif not bound and all(re.search(r'\bf=\w+_unorm\b', name) and not name.endswith('.dds')
                               for name in names):
            issues[key] = 'unbound'
        elif any(value in mesh.refs for value in bound.values()) or any(
                path.name.lower() in names for path in mesh.refs.values()):
            issues[key] = 'ambiguous'
        else:
            issues[key] = 'unknown'
    return issues


def color_inputs(p,d,s,body,slots,vals,materials,first=0,extras=(),active=(),visible=None,evaluation=None,shared_maps=None):
    tex=d/'TexCoord.buf'
    if not tex:return
    if tex.stat().st_size*3!=(d/'Position.buf').stat().st_size*4:return
    if len(slots)>4096:return
    ranges={} if visible is not None or (isinstance(d,MeshFiles) and cover.override_candidates(s)) else None
    samples=cover.geometry_samples(d,slots,ranges)
    if visible is not None:
        # The resident catalog includes hidden variants. Their positions and
        # UVs must not change the classification of an active surface.
        selected=defaultdict(list)
        for key,(component,_) in slots.items():
            if key in visible:selected[component].extend(ranges[key])
        samples.update(selected)
    if ranges:
        for command,name in cover.surface_overrides(p,d,s,slots,vals,ranges,active).items():
            comp,bindings=slots[command]
            slots[command]=comp,dict(bindings,diffuse=name)
    heights=[z for points in samples.values() for z,_ in points]
    if not heights:return
    top=max(heights);height=top-min(heights)
    records={};types={};maps={}
    # Keep full paths as keys. Different materials can both be named Base.dds.
    refs=d.refs
    apply_overrides(s,d,slots,evaluation)
    used={refs.get(k) for _,bindings in slots.values() for k in bindings.values()}
    paths={};fallback={}
    local,sheet,unused=component_maps(s,d,active,slots,visible,evaluation)
    for f in used-{None}:
        desc=cover.dds_record(f,p,True)
        if desc:
            paths[f]=f
            records[f]=desc
    for f in extras:
        try:
            desc=cover.dds_record(f,cover.WU)
            if not desc:continue
            records[f]=desc
            label=f.stem.split(' ')[0]
            for c in ([label[2:]] if label.startswith('c=') else label.split('-')[1:]):
                fallback.setdefault(c,[]).append(f)
        except (OSError,ValueError):continue
    for component, path in (shared_maps or {}).items():
        desc = cover.dds_record(path, cover.WU)
        if desc:
            records[path] = desc
            fallback.setdefault(component, []).append(path)
    def classify(f):
        if f not in types:
            if len(types)>=192:return 'invalid',None
            rgb=cover.decode_map(f,records[f],64)
            types[f]=cover.classify_map(rgb),rgb
        return types[f]
    def role_for(comp):
        points=samples.get(comp)
        if not points or height<60:return
        zs=[z for z,_ in points]
        if max(zs)>top-height*.2 and min(zs)>top-height*.80 and max(zs)-min(zs)>20:return 'hair'
        if min(zs)<top-height*.33:return
        extent=max(zs)-min(zs)
        if 9<extent<20:return 'face'
        if 1.4<extent<4.2 and len(points)>=120:
            us=[j//3%64 for _,j in points];vs=[j//192 for _,j in points]
            if max(us)-min(us)>48 and max(vs)-min(vs)>48:return 'eye'
    roles={comp:role_for(comp) for comp in samples}
    choices={}
    def local_diffuse(comp):
        if comp in choices:
            return choices[comp]
        choices[comp]=None
        ranked=[]
        points=samples.get(comp,())
        if not points:return
        entries = local.get(comp, {})
        for path,(shared,confirmed) in entries.items():
            desc=cover.dds_record(path,p)
            if not desc:continue
            records[path]=desc
            kind,rgb=classify(path)
            if kind=='invalid' or (kind=='iris' and roles.get(comp) != 'eye'):continue
            if kind=='face' and roles.get(comp)!='face':continue
            if roles.get(comp)=='face' and kind!='face' and not (confirmed and shared==1):continue
            if roles.get(comp)=='eye' and kind!='iris' and shared>1 and not confirmed:continue
            if shared>1 and kind!='iris' and max(desc[:2])<1024:
                if not confirmed or roles.get(comp)!='hair' or shared>=len(samples):continue
            if shared>1 and kind=='base' and not any(
                    max(rgb[i:i+3])-min(rgb[i:i+3])>12 for _,i in points):continue
            blank=sum(max(rgb[i:i+3])<10 for _,i in points)/len(points)
            if blank>.78:continue
            if confirmed and min(desc[:2]) < 512 and kind != 'iris':continue
            if roles.get(comp)=='eye' and kind=='base':
                if min(desc[:2]) < 512 or not any(max(rgb[i:i+3])-min(rgb[i:i+3])>12 for _,i in points):continue
            score=(kind=='iris' and roles.get(comp)=='eye',-shared,confirmed,
                   min(desc[:2]) if kind=='iris' else 0)
            ranked.append((score,path))
        if ranked:
            best=max(score for score,_ in ranked)
            matches=[path for score,path in ranked if score==best]
            if len(matches)>1 and all(entries[path]==(1,False) for path in matches):
                # A variant suffix without an active reference must not
                # compete with an unmodified native texture descriptor.
                native = [path for path in matches if re.search(r'\bt=[a-f0-9]{8}$',path.stem.lower())]
                if len(native)==1:matches=native
            if len(matches)==1:
                chosen=matches[0]
                # Some packages keep a more specific high-resolution local
                # export of the same active atlas. Check colour and coverage.
                if len(descriptor(chosen))>1 and entries[chosen][1]:
                    variants=[]
                    for other in unused:
                        if comp not in descriptor(other) or len(descriptor(other))>=len(descriptor(chosen)):
                            continue
                        rec=cover.dds_record(other,p)
                        if not rec or min(rec[:2])<=min(records[chosen][:2]):continue
                        records[other]=rec
                        kind,rgb=classify(other)
                        if kind!='base' or classify(chosen)[0]!='base':continue
                        original=classify(chosen)[1]
                        if (sum(abs(x-y) for x,y in zip(original,rgb)) <= 4*len(rgb)
                                and sum(abs(original[i]-rgb[i]) for _,i in points) <= 6*len(points)):
                            variants.append(other)
                    if len(variants)==1:chosen=variants[0]
                choices[comp]=chosen
        return choices[comp]
    # Prioritise the face and eyes before the bounded material budget fills
    # on heavily accessorised outfits. Keep triangle order in the final stream.
    ordered=body.splitlines()
    cmds={}
    targets=defaultdict(set)
    foreign=foreign_filters(s)
    authored = {refs.get(c.arg.removeprefix('ref ')) for sec in ini.own(s) for c in sec.commands
                if c.op.startswith('ps-t[filter') and re.match(r'filter(?:_c\d+)?_d_', c.op[5:])}
    layouts = alternate_surface(s, refs) if any(
        '3' not in b and sum(k.isdecimal() for k in b) >= 3 for _, b in slots.values()) else {}
    relocated = {}
    for command,(component,bound) in slots.items():
        if visible is not None and command not in visible:
            continue
        for slot,name in bound.items():
            if slot.startswith('filter'):
                targets[slot,name].add(component)

    def choose(command, comp, bindings):
        if 'unresolved' in bindings:
            return
        if not bindings or (sheet and all('mask' in slot for slot in bindings)):
            path = local_diffuse(comp)
            if comp in fallback and len(fallback[comp]) == 1:
                other = fallback[comp][0]
                if not path or (len(descriptor(path))>1 and not local[comp].get(path,(0,False))[1]
                                and descriptor(other)==[comp] and shared_maps and
                                sum(q.parent == other.parent for q in shared_maps.values()) > 1):
                    if classify(other)[0] != 'invalid':
                        return other
            if path or not sheet or roles.get(comp) in ('eye','face') or comp in local:
                return path
            points = samples.get(comp, ())
            if not points or min(z for z,_ in points) > top-height*.33:
                return path
            if sheet not in records:
                records[sheet] = cover.dds_record(sheet,p)
            if records[sheet] and classify(sheet)[0]=='base':
                return sheet
            return
        candidates = {}
        if comp in layouts:
            signature = (comp, tuple(bindings.items()))
            if signature not in relocated:
                relocated[signature] = relocated_color(layouts[comp], bindings, refs, p)
            surface = relocated[signature]
        else:
            surface = None
        paired = {refs[name].stem.lower()[:-1] for name in bindings.values()
                  if name in refs and refs[name].stem.lower().endswith('n')}
        explicit = next((key for key in reversed(bindings) if key in ('3', 'diffuse')), None)
        for slot, name in bindings.items():
            path = paths.get(refs.get(name))
            if not path or slot == 'lightmap' or auxiliary(path.stem.lower()):
                continue
            stem = path.stem.lower()
            if name in foreign and not (slot == 'diffuse' and bindings.get('lookup') == name):
                continue
            if slot.startswith('filter'):
                if re.search(r'normal|mask|cutout|lightmap|glow|effect|specular|roughness|metallic|materialmap', slot):
                    continue
                if len(targets[slot,name]) > 1 and descriptor(path) and comp not in descriptor(path):
                    continue
            elif path != surface and slot not in ('diffuse','0','1','2','3','9'):
                continue
            if re.search(r'\bf=\w+_unorm\b', stem):
                continue
            if path == surface or (slot == explicit and 'diffuse' in bindings):
                strength = 5
            elif slot == 'diffuse' or 'diffuse' in slot:
                strength = 4
            elif surface_rank(stem, paired) < 2:
                strength = 3
            elif slot.startswith('filter') or slot == '3':
                strength = 2
            elif slot in ('0','1','2') and (len(bindings) == 1 or any(
                    auxiliary(refs[v].stem.lower()) for v in bindings.values() if v in refs)):
                strength = 1
            else:
                continue
            kind, rgb = classify(path)
            if kind == 'invalid' and not (rgb and records[path][2] == 0 and slot in ('3','diffuse')):
                continue
            if kind == 'iris' and roles.get(comp) in ('hair','face'):
                continue
            if roles.get(comp) == 'eye' and kind == 'face':
                continue
            candidates[path] = max(strength, candidates.get(path, 0))
        if not candidates:
            return
        highest = max(candidates.values())
        choices = [path for path, rank in candidates.items() if rank == highest]
        if len(choices) == 1:
            return choices[0]
        if highest == 2 and '3' in bindings and all(bindings.get(k) in refs for k in ('0','1','2')):
            direct = refs.get(bindings['3'])
            if (direct in choices and cover.dds_record(direct,p)
                    and all(not cover.dds_record(refs[bindings[k]],p) for k in ('0','1','2'))):
                return direct
        if highest == 2:
            # A mask and a colour sheet can have identical dimensions. Only
            # prefer the latter if it is also an authored diffuse elsewhere.
            full = [path for path in choices if min(records[path][:2]) >= 1024]
            if len(full)>1:
                colored = [path for path in full if any(max(q)-min(q)>8 for q in
                           zip(*[classify(path)[1][j::3] for j in range(3)]))]
                if len(colored)==1 and colored[0] in authored:
                    return colored[0]
        if highest == 2 and all(comp in descriptor(path) for path in choices):
            # Two active native slots can contain the same colour sheet
            # with different alpha planes. Preserve the final assignment.
            colors = [classify(path)[1] for path in choices]
            if len(colors) == 2 and max(abs(x-y) for x,y in zip(*colors)) <= 4:
                return choices[-1]
            srgb = [path for path in choices if cover.dds_record(path,p)]
            if len(srgb) == 1 and len(choices) == 2 and all(
                    records[path][:2] == records[srgb[0]][:2] for path in choices):
                return srgb[0]
        # Distinguish a small lookup from a full atlas only when both are
        # active filters of the same mesh and the UVs support the atlas.
        sizes = sorted(choices, key=lambda p: min(records[p][:2]), reverse=True)
        if (highest == 2 and min(records[sizes[0]][:2]) >= 2*min(records[sizes[1]][:2])
                and all(comp in descriptor(path) for path in sizes)):
            points = ranges.get(command, ()) if ranges else samples.get(comp, ())
            rgb = classify(sizes[0])[1]
            if points and sum(max(rgb[i:i+3]) < 10 for _,i in points) < .78*len(points):
                return sizes[0]

    for command in sorted(ordered,key=lambda c:(visible is not None and c not in visible,
                                                roles.get(slots[c][0]) not in ('face','eye'))):
        comp,bindings=slots[command]
        path=choose(command, comp, bindings)
        if path and path not in maps and first+len(maps)<192:
            idx=first+len(maps)+1
            materials[idx]=(path,records[path],roles.get(comp))
            maps[path]=idx
        if not path and roles.get(comp)=='eye' and None not in maps:
            idx=first+len(maps)+1
            if idx<=192:
                materials[idx]=(None,None,'eye')
                maps[None]=idx
        idx=maps.get(path,0) if path or roles.get(comp)=='eye' else 0
        cmds[command]=command+' '+str(idx)
    return '\n'.join(cmds[k] for k in ordered)
