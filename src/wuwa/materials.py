"""Select proven diffuse bindings and preserve untextured ranges."""
import re
from collections import defaultdict
import modelcover as cover
from . import ini
from .resources import MeshFiles


def component_maps(source, mesh, active):
    """Keep local candidates tied to their component and active overrides."""
    candidates = defaultdict(dict)
    declared = set()
    confirmed = set()
    for section in ini.program(source):
        for command in section.commands:
            if command.op == 'this' or command.op.startswith(('ps-t', 'resource')):
                name = command.arg.removeprefix('ref ')
                if name in mesh.refs:
                    declared.add(mesh.refs[name])
                    if command.op == 'this' and name in active:
                        confirmed.add(mesh.refs[name])
    linked = {mesh.refs[k] for k in active if k in mesh.refs}
    for path in mesh.images:
        if path.parent != mesh.parent / 'Textures' and path not in linked:
            continue
        if path in declared and path not in linked:
            continue
        match = re.fullmatch(r'components?-(\d+(?:-\d+)*) t=([0-9a-f]{8})(?:\.\d+|_\w+)?', path.stem.lower())
        if match:
            parts = match[1].split('-')
            for component in parts:
                candidates[component][path] = len(parts), path in confirmed
    return candidates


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


def color_inputs(p,d,s,body,slots,vals,materials,first=0,extras=(),active=(),visible=None):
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
        for command,name in cover.surface_overrides(p,d,s,slots,vals,ranges).items():
            comp,bindings=slots[command]
            slots[command]=comp,dict(bindings,diffuse=name)
    heights=[z for points in samples.values() for z,_ in points]
    if not heights:return
    top=max(heights);height=top-min(heights)
    records={};types={};maps={}
    # Keep full paths as keys. Different materials can both be named Base.dds.
    refs=d.refs
    used={refs.get(k) for _,bindings in slots.values() for k in bindings.values()}
    paths={};fallback={}
    local=component_maps(s,d,active)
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
        if comp=='1' and max(zs)>top-height*.2 and min(zs)>top-height*.80:return comp
        if min(zs)<top-height*.33:return
        extent=max(zs)-min(zs)
        if comp=='2' and 9<extent<20:return 'face'
        if comp in ('5','6','7','8') and 1.4<extent<4.2 and len(points)>=120:
            us=[j//3%64 for _,j in points];vs=[j//192 for _,j in points]
            if max(us)-min(us)>48 and max(vs)-min(vs)>48:return 'eye'
        if comp in ('0','1'):return comp
    roles={comp:role_for(comp) for comp in samples}
    choices={}
    diffuse={refs[k] for k in active if k in refs and refs[k].parent==d.parent/'Textures'
             and refs[k].stem.lower() in ('diffuse','diffusemap','body_diffuse','basecolor','albedo')}
    def local_diffuse(comp):
        if comp in choices:
            return choices[comp]
        choices[comp]=None
        ranked=[]
        points=samples.get(comp,())
        if not points:return
        for path,(shared,confirmed) in local.get(comp,{}).items():
            desc=cover.dds_record(path,p)
            if not desc:continue
            records[path]=desc
            kind,rgb=classify(path)
            if kind=='invalid' or (kind=='iris' and roles.get(comp) in ('0','1','face')):continue
            if kind=='face' and roles.get(comp)!='face':continue
            if roles.get(comp)=='face' and kind!='face':continue
            if shared>1 and kind!='iris' and max(desc[:2])<1024 and comp not in ('0','1'):continue
            blank=sum(max(rgb[i:i+3])<10 for _,i in points)/len(points)
            if blank>.78:continue
            score=(kind=='iris' and roles.get(comp)=='eye',-shared,confirmed,min(desc[:2]))
            ranked.append((score,path))
        if ranked:
            best=max(score for score,_ in ranked)
            matches=[path for score,path in ranked if score==best]
            if len(matches)==1:
                choices[comp]=matches[0]
        return choices[comp]
    # Prioritise the face and eyes before the bounded material budget fills
    # on heavily accessorised outfits. Keep triangle order in the final stream.
    # A component can bind several sRGB textures, including small detail maps.
    # Try the largest first, after any explicitly named diffuse map.
    def filter_size(resource):
        width,height,_=records.get(refs.get(resource),(0,0,0))
        return width*height
    ordered=body.splitlines()
    cmds={}
    targets=defaultdict(set)
    foreign=foreign_filters(s)
    for component,bound in slots.values():
        for slot,name in bound.items():
            if slot.startswith('filter'):
                targets[slot,name].add(component)
    for command in sorted(ordered,key=lambda c:(visible is not None and c not in visible,
                                                roles.get(slots[c][0]) not in ('face','eye'))):
        comp,bindings=slots[command];path=None
        filtered=[slot for slot in bindings if slot.startswith('filter')]
        filtered.reverse()
        filtered.sort(key=lambda slot:filter_size(bindings[slot]),reverse=True)
        # A newer explicit diffuse assignment wins over stale bindings. For
        # consecutive unnamed sRGB filters, prefer the largest usable map.
        explicit_slots=[slot for slot in reversed(bindings) if slot in ('3','diffuse')]
        latest=next((slot for slot in reversed(bindings) if slot in ('3','diffuse') or slot.startswith('filter')),None)
        order=filtered+explicit_slots if latest in filtered else explicit_slots+filtered
        for slot in [*order,*surface_slots(bindings,refs)]:
            f=paths.get(refs.get(bindings.get(slot)))
            if slot.startswith('filter') and bindings[slot] in foreign:
                continue
            if f and re.search(r'(?:shine|gloss|specular|glow|emissive|normalmap|lightmap|mask|roughness|metallic|_n|_l)$',f.stem.lower()):
                continue
            # A global filter can be installed on every draw for one native texture.
            if f and len(targets.get((slot,bindings.get(slot)),()))>1:
                match=re.match(r'(?:components?-|c=)(\d+(?:-\d+)*)\s',f.name.lower())
                if match and comp not in match[1].split('-'):
                    continue
            if f and roles.get(comp)=='eye' and classify(f)[0]=='face':
                continue
            if f and classify(f)[0]!='invalid' and not (classify(f)[0]=='iris' and roles.get(comp) in ('0','1','face')):
                path=f;break
        if not path and not bindings:
            path=local_diffuse(comp)
        if not path and not bindings and comp in fallback and len(fallback[comp])==1:
            path=fallback[comp][0]
        if not path and all('mask' in slot for slot in bindings) and comp not in ('0','1','2') and roles.get(comp)!='eye':
            # Only accept a single active, local, explicitly named body atlas.
            if len(diffuse)==1:
                shared=next(iter(diffuse))
                if shared not in records:records[shared]=cover.dds_record(shared,p,True)
                if records[shared] and classify(shared)[0]=='base':path=shared
        if 'unresolved' in bindings:
            cmds[command]=command+' 0'
            continue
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
