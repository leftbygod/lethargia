"""Select proven diffuse bindings and preserve untextured ranges."""
import modelcover as cover
from library import safe
from .resources import MeshFiles


def color_inputs(p,d,s,body,slots,vals,materials,first=0,extras=()):
    tex=d/'TexCoord.buf'
    if not tex:return
    safe(tex,p)
    if tex.stat().st_size*3!=(d/'Position.buf').stat().st_size*4:return
    if len(slots)>4096:return
    ranges={} if isinstance(d,MeshFiles) and cover.override_candidates(s) else None
    samples=cover.geometry_samples(d,slots,ranges)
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
            for c in f.stem.split(' ')[0].split('-')[1:]:fallback.setdefault(c,[]).append(f)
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
    # Prioritise the face and eyes before the bounded material budget fills
    # on heavily accessorised outfits. Keep triangle order in the final stream.
    # A component can bind several sRGB textures, including small detail maps.
    # Try the largest first, after any explicitly named diffuse map.
    def filter_size(resource):
        width,height,_=records.get(refs.get(resource),(0,0,0))
        return width*height
    ordered=body.splitlines()
    cmds={}
    for command in sorted(ordered,key=lambda c:roles.get(slots[c][0]) not in ('face','eye')):
        comp,bindings=slots[command];path=None
        filtered=[slot for slot in bindings if slot.startswith('filter')]
        filtered.reverse()
        filtered.sort(key=lambda slot:filter_size(bindings[slot]),reverse=True)
        # A newer explicit diffuse assignment wins over stale bindings. For
        # consecutive unnamed sRGB filters, prefer the largest usable map.
        explicit_slots=[slot for slot in reversed(bindings) if slot in ('3','diffuse')]
        latest=next((slot for slot in reversed(bindings) if slot in ('3','diffuse') or slot.startswith('filter')),None)
        order=filtered+explicit_slots if latest in filtered else explicit_slots+filtered
        for slot in [*order,'2','0']:
            f=paths.get(refs.get(bindings.get(slot)))
            if f and classify(f)[0]!='invalid' and not (classify(f)[0]=='iris' and roles.get(comp) in ('0','1','face')):
                path=f;break
        if not path and not bindings and comp in fallback and len(fallback[comp])==1:
            path=fallback[comp][0]
        if 'unresolved' in bindings:path=None
        if path and path not in maps and first+len(maps)<192:
            idx=first+len(maps)+1
            materials[idx]=(path,records[path],roles.get(comp))
            maps[path]=idx
        idx=maps.get(path,0)
        cmds[command]=command+' '+str(idx)
    return '\n'.join(cmds[k] for k in ordered)
