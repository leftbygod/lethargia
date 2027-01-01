from library import *
import hashlib,struct,array,mmap
from PySide6.QtCore import Qt
RENDERER=BASE/'Engines/ModelCover.exe'
# Renderer revisions only. Keep these stable across application upgrades.
VERSION='model-HD4'
COLOR_VERSION='color13'

from wuwa import ini, evaluate

def enabled(cond,values):
 return bool(evaluate.expression(cond,values))

def derived_values(s,vals):
 out=vals.copy()
 if vals.get('form') in (1,2):
  suffix='_f'+str(int(vals['form']))
  for section in ini.own(s):
   for command in section.commands:
    key=command.op.removeprefix('$')
    if command.arg=='$'+key+suffix and key+suffix in vals:
     out[key]=vals[key+suffix]
 return out

srgb_filters=evaluate.filters

def batches(s,vals,slots=None,active_refs=None,opacity=None,all_ranges=False):
 from viewer_rules import context
 result=evaluate.Evaluation(s,context(s,derived_values(s,vals)),all_ranges=all_ranges).run()
 return evaluate.project(result,slots,active_refs,opacity)

from wuwa.resources import ASSET_EXTENSIONS, asset_catalog, asset_lookup, resources, MeshFiles, mesh_options

def texture_files(d,p):
 if isinstance(d,MeshFiles):
  yield from d.images
  return
 for folder in d.parent.glob('Textures*'):
  if folder.is_dir() and folder.is_relative_to(p) and folder.resolve()==folder:
   safe(folder,p)
   yield from folder.glob('*.dds')

def material_hint(f,aliases):
 # WWMI often keeps the original descriptor in the INI identifier even
 # when an exporter renames the backing files, e.g. to BaseColor.dds.
 name=f.stem.lower()
 if re.match(r'components?-\d',name):return name
 for alias in aliases:
  label=re.sub(r'^resource(?:texture)?','',alias)
  if re.fullmatch(r'components?-[\d-]+_t_[a-f0-9]{8}.*',label):
   return label.replace('_t_',' t=',1)
  if re.fullmatch(r'(?:face|iris|eyes?|ha|hb|f|e|hair)\d*|c\d+_diffusemap.*',label):
   return label
 return name

def component_id(s):
 ids={section.fields['hash'] for section in ini.components(s) if section.fields.get('hash')}
 if len(ids)==1:
  value=next(iter(ids))
  if re.fullmatch(r'[0-9a-f]{8}',value):return value

def local_materials(p,options):
 # Match the character buffer, never a translated character / directory name.
 # Only consider conventional character textures, not sibling INI commands.
 ids={component_id(s) for _,_,s in options}-{None}
 return shared_materials(p,ids)

def shared_materials(p,ids):
 import itertools
 if not ids:return {}
 found={}
 for sibling in dirs(p.parent)[:32]:
  if sibling==p:continue
  try:
   safe(sibling,WU)
   for document in itertools.islice(inis(sibling),16):
    if document.stat().st_size>1500000:continue
    safe(document,sibling)
    info=document.stat();source=read_declarations(document,info.st_size,info.st_mtime_ns)
    key=component_id(source)
    if key not in ids:continue
    texture_dir=document.parent/'Textures'
    maps={}
    if texture_dir.is_dir():
     safe(texture_dir,sibling)
     maps.update(dict.fromkeys(itertools.islice(texture_dir.glob('*.dds'),256)))
    if not maps or any(c.op=='filename' and not c.arg.strip('"').startswith(('textures/','textures\\'))
                       and c.arg.strip('"').endswith('.dds') for section in ini.own(source) for c in section.commands):
     for f,_ in resources(source,asset_catalog(sibling),document.parent.relative_to(sibling)).values():
      if f.suffix.lower()=='.dds':maps[f]=None
    for f in itertools.islice(maps,512):
     if not re.fullmatch(r'(?:components?-(?:[0125678]|0-2) t=[0-9a-f]{8}(?:\.\d+)?|c=\d+ f=bc[137]_unorm_srgb t=[0-9a-f]{8} d=[0-9a-f]{16})\.dds',f.name,re.I):continue
     safe(f,sibling)
     found.setdefault(key,[]).append(f)
  except (OSError,ValueError):continue
 return found

def override_candidates(source):
 filters=srgb_filters(source)
 matches={}
 result={}
 for section in ini.own(source):
  if section.name.startswith('textureoverridetexture'):
   ident=section.fields.get('hash','')
   for command in section.commands:
    if command.op=='this':matches[command.arg.removeprefix('ref ')]=ident
 for section in ini.own(source):
  if not section.name.startswith('resource'):continue
  filename=section.fields.get('filename','')
  leaf=filename.strip().strip('"').replace('\\','/').split('/')[-1]
  asset=re.fullmatch(r'components?-(\d+) t=([0-9a-f]{8})\.dds',leaf)
  if asset and matches.get(section.name)==asset[2]:
   result.setdefault(asset[1],set()).add(section.name)
 for section in ini.components(source):
  bound={c.op[5:-1].strip() for c,_ in ini.guarded(source,section) if c.op.startswith('ps-t[filtertexture')}
  if len(bound & filters)<2:result.pop(section.component,None)
 return result

def surface_overrides(p,mesh,source,slots,values,samples=None,active=None):
 """Distinguish a base atlas from auxiliary passes using the active UV range.
 Alpha alone is not a transparency test: WWMI also stores material data there.
 """
 candidates=override_candidates(source)
 if not candidates or not (mesh/'TexCoord.buf'):return {}
 if active is None:
  active=set()
  batches(source,values,active_refs=active)
 refs=mesh.refs
 coverage={}
 def signal(name,points):
  path=refs.get(name)
  if not path or not points:return None
  if path not in coverage:
   record=dds_record(path,p)
   data=decode_map(path,record,64,True) if record else None
   if data:
    rgb=bytearray(3*(len(data)//4))
    for channel in range(3):rgb[channel::3]=data[channel::4]
    if classify_map(rgb)=='invalid':data=None
   coverage[path]=data
  image=coverage[path]
  if image is None:return None
  return sum(16<image[j//3*4+3]<240 for _,j in points)/len(points)
 result={}
 for cmd,(comp,bindings) in slots.items():
  if comp not in candidates or len(bindings)<2 or not all(k.startswith('filtertexture') for k in bindings):continue
  choices=[name for name in set(active) & candidates.get(comp,set())
           if name in refs and dds_record(refs[name],p)]
  if len(choices)!=1:continue
  name=choices[0]
  if name in bindings.values():continue
  points=samples[cmd] if samples is not None else geometry_samples(mesh,{cmd:(comp,bindings)}).get(comp,())
  if len(points)<32:continue
  scores=[signal(key,points) for key in bindings.values()]
  if any(x is None or x>.05 for x in scores):continue
  score=signal(name,points)
  if score is not None and score>=.8:result[cmd]=name
 return result

@lru_cache(maxsize=64)
def corrected_materials(path,stamp):
 # Only the small set of potentially affected mods needs a UV check. Return
 # a stable signature only when an actual draw will change in the preview.
 options,values,_=wuwa_inputs(path)
 result=[]
 for _,mesh,source in ordered_meshes(options):
  if mesh.short or not override_candidates(source):continue
  slots={}
  draw_batches(source,values,slots)
  result.extend(sorted(surface_overrides(path,mesh,source,slots,values).items()))
 return tuple(result)

@lru_cache(maxsize=1024)
def preview_component(path,size,stamp):
 if size>5000000:return None,False
 source=read_declarations(path,size,stamp)
 return component_id(source),bool(override_candidates(source))

@lru_cache(maxsize=1024)
def migration_needed(path,size,stamp):
 if size>5000000:return False
 source=read_declarations(path,size,stamp)
 sections=ini.own(source)
 calls={c.arg for section in sections for c in section.commands
        if c.op=='run' and c.arg.startswith('commandlist')}
 return any(s.name in calls and any(c.op.startswith(('ps-t','drawindexed','resource\\rabbitfx')) for c in s.commands)
            for s in sections) or any(c.startswith('commandlist\\siblingdhash\\') for c in calls)

@lru_cache(maxsize=1024)
def geometry_migration_needed(path,size,stamp):
 if size>5000000:return False
 sections=ini.own(read_declarations(path,size,stamp))
 buffers={}
 for section in sections:
  for command in section.commands:
   if command.op=='drawindexed':
    fields=command.arg.split(',')
    if len(fields)==3 and fields[2].strip().lstrip('-').isdecimal() and int(fields[2]):return True
   elif command.op in ('ib','vb0','vb2') and command.arg.startswith(('resource','ref resource')):
    name=command.arg.removeprefix('ref ')
    if name.startswith('resourcebypass'):continue
    buffers.setdefault(command.op,set()).add(name)
 return any(len(names)>1 for names in buffers.values())

@lru_cache(maxsize=1024)
def material_migration_needed(path,size,stamp,color,schema):
 # Earlier records have no per-draw provenance. Check only the declarations
 # that can change the selected surface or an explicitly initialized range.
 if size>5000000:return False
 source=read_declarations(path,size,stamp)
 if schema<4 and any(ini.preview_initializers(source)):return True
 if not color:return False
 sections=ini.own(source)
 if any('->hammingdistance(' in c.arg for s in sections for c in s.commands) and any(
          ' d=' in s.fields.get('filename','') for s in sections):return True
 if any(s.name.startswith('filter') and 'match_dhash' in s.fields and not s.fields.get('match_format')
        for s in sections):return True
 for component in ini.components(source):
  operations=[c for c,_ in ini.guarded(source,component)]
  filters={c.arg.removeprefix('ref ') for c in operations if c.op.startswith('ps-t[filter')}
  direct={c.arg.removeprefix('ref ') for c in operations if c.op=='ps-t3'}
  if filters and direct and filters!=direct:return True
  if schema<4 and not filters and not direct and any(c.op=='drawindexed' for c in operations):
   if any(s.name.startswith('resource') and ' t=' in s.fields.get('filename','') for s in sections):
    return True
 return False

def preview_stamp(p, color, legacy=False):
 # Use only directory metadata in the common path. Rename on enable/
 # disable is deliberately excluded from the identity of the mod.
 entries=[]
 def collect(root, prefix):
  pending=[root]
  while pending:
   folder=pending.pop()
   with os.scandir(folder) as listing:
    for item in listing:
     if item.is_dir(follow_symlinks=False):
      if not item.name.upper().startswith('DISABLED') and not item.is_junction():
       pending.append(P(item.path))
      continue
     if not legacy and not item.name.lower().endswith(ASSET_EXTENSIONS+('.ini','.hlsl','.hlsli')):continue
     info=item.stat(follow_symlinks=False)
     if info.st_file_attributes&1024:continue
     entries.append((prefix,os.path.relpath(item.path,root),info.st_size,info.st_mtime_ns))
 collect(p,'')
 if color:
  ids=set();check=False
  for ini in inis(p):
   stat=ini.stat()
   ident,possible=preview_component(ini,stat.st_size,stat.st_mtime_ns)
   if ident:ids.add(ident)
   check=check or possible
  if legacy:
   for sibling in dirs(p.parent)[:32]:
    if sibling!=p:collect(sibling,clean(sibling))
  else:
   for ident,files in shared_materials(p,ids).items():
    for file in files:
     stat=file.stat()
     entries.append((ident,file.name,stat.st_size,stat.st_mtime_ns))
 stamp=hashlib.sha256(repr(sorted(entries)).encode()).hexdigest()
 if color and check:
  changes=corrected_materials(p,stamp)
  if changes:stamp=hashlib.sha256(repr((stamp,changes)).encode()).hexdigest()
 return stamp

def build(p,color=False):
 if p.is_file() and p.is_relative_to(SP):return silver_build(p,color) if p.name.lower().endswith(('.pak','.pak.disabled')) else None
 # A switch can rename a folder while its preview is queued or rendering.
 # Only follow the matching enabled/disabled name within the same group.
 for attempt in range(2):
  if not p.is_dir():
   if not p.is_relative_to(WU) or not p.parent.is_dir():return
   safe(p.parent,WU)
   candidates=[d for d in dirs(p.parent) if clean(d).casefold()==clean(p).casefold()]
   if len(candidates)!=1:return
   p=candidates[0]
  try:
   safe(p,WU)
   stamp=preview_stamp(p,color)
   image=build_preview(p,color,stamp)
   if p.is_dir() and preview_stamp(p,color)==stamp:return image
  except (FileNotFoundError,NotADirectoryError):
   continue
  except ValueError:
   if p.is_dir():raise

def preview_record(p,color):
 root=BASE/'covers/models'
 identity=hashlib.sha256((str(p.parent/clean(p))+VERSION+'-layout3'+(COLOR_VERSION if color else 'False')).encode()).hexdigest()
 return root/(identity+'.json')

def cached_wuwa(p,color,stamp):
 record=preview_record(p,color)
 try:
  if record.is_file() and record.stat().st_size<1024:
   cached=json.loads(record.read_text('utf8'))
   if cached['stamp']==stamp or ('schema' not in cached and cached['stamp']==preview_stamp(p,color,True)):
    schema=cached.get('schema',0)
    if schema<5:
     for source in inis(p):
      info=source.stat()
      args=source,info.st_size,info.st_mtime_ns
      if schema<3 and (geometry_migration_needed(*args) or (color and migration_needed(*args))):return
      if material_migration_needed(*args,color,schema):return
    name=cached['name']
    if name and re.fullmatch(r'[a-f0-9]{64}(?:-color)?\.png',name) and name.endswith('-color.png')==color:
     image=record.parent/name
     if image.is_file() and image.stat().st_size>8:
      if cached['stamp']!=stamp or schema<5:dump(record,dict(stamp=stamp,name=name,schema=5))
      return image
 except (OSError,ValueError,TypeError,KeyError):pass

def build_preview(p,color,stamp):
 record=preview_record(p,color)
 image=cached_wuwa(p,color,stamp)
 if image:return image
 image=build_wuwa(p,color,stamp)
 if image and p.is_dir() and preview_stamp(p,color)==stamp:
  try:
   record.parent.mkdir(parents=True,exist_ok=True)
   dump(record,dict(stamp=stamp,name=image.name,schema=5))
  except OSError:pass
 return image

@lru_cache(maxsize=24)
def read_declarations(path,size,mtime):
 return read(path)

def wuwa_inputs(p):
 docs=[];vals={};stamp=[]
 for f in inis(p):
  if f.stat().st_size>5000000:continue
  safe(f,p);info=f.stat();s=read_declarations(f,info.st_size,info.st_mtime_ns)
  stamp.append(str(f.relative_to(p))+str(info.st_mtime_ns))
  docs.append((f,s))
 from viewer_rules import local_values
 documents=ini.link(docs)
 for _,source in documents:
  scope=next((section.scope for section in ini.own(source) if section.scope),'')
  for k,v in local_values(source,{}).items():
   vals.setdefault(k,v)
   if scope:vals.setdefault(ini.variable(k,scope,''),v)
 options=list(mesh_options(p,documents,asset_catalog(p)))
 return options,vals,stamp

def build_wuwa(p,color,preview=None):
 options,vals,stamp=wuwa_inputs(p)
 for _,d,_ in options:
  for name in ('Index.buf','Position.buf'):
   buf=d/name
   stamp.append(str(buf.relative_to(p))+str(buf.stat().st_mtime_ns))
 if not options:return
 key=hashlib.sha256((str(p.parent/clean(p))+VERSION+'-layout3|'+','.join(sorted(stamp))).encode()).hexdigest()
 if color:
  files=[]
  extras=local_materials(p,options)
  for ident,paths in extras.items():
   for f in paths:
    try:info=f.stat()
    except OSError:continue
    files.append((ident+'/'+f.name.lower(),info.st_mtime_ns,info.st_size))
  for _,d,_ in options:
   for file in [d/'TexCoord.buf',*texture_files(d,p)]:
    if file and file.is_file() and file.resolve()==file:files.append((str(file.relative_to(p)).lower(),file.stat().st_mtime_ns,file.stat().st_size))
  key=hashlib.sha256((key+COLOR_VERSION+repr(sorted(files))).encode()).hexdigest()+'-color'
 root=BASE/'covers/models';root.mkdir(parents=True,exist_ok=True)
 dest=root/(key+'.png')
 # Older image names did not include all local mesh and texture inputs.
 # Never reuse the same PNG after its validated input stamp changed.
 if preview:
  record=preview_record(p,color)
  try:
   previous=json.loads(record.read_text('utf8')) if record.stat().st_size<1024 else {}
   if isinstance(previous,dict) and (previous.get('stamp')!=preview or previous.get('schema',0)<5):
    dest=root/(hashlib.sha256((key+preview+'-surface5').encode()).hexdigest()+('-color' if color else '')+'.png')
  except (OSError,ValueError,TypeError):pass
 if dest.is_file() and dest.stat().st_size>8:return dest
 return render_options(p,color,options,vals,root,dest,preview)

def ordered_meshes(options):
 # Prefer a complete portrait variant to a slightly larger body-only package.
 def rank(o):
  size,d,s=o
  components=ini.components(s)
  head=any(c.component in ('6','7') for c in components)
  # A directly bound body surface is stronger evidence than a slightly
  # larger alternate mesh with only unrelated standalone overrides.
  bound=sum(any(c.op.startswith('ps-t') and c.arg.removeprefix('ref ') in d.refs
                for c in section.commands) for section in components)
  return size*(1.12 if head else 1)*(1.12 if bound>=3 else 1)
 return sorted(options,key=rank,reverse=True)[:12]

def draw_batches(s,vals,slots,opacity=None):
 body=batches(s,vals,slots,opacity=opacity)
 if not body and vals.get('swapvar')==0 and any('master\\swapvar' in c.arg for section in ini.own(s) for c in section.commands):
  body=batches(s,dict(vals,swapvar=1),slots,opacity=opacity)
 return body

def render_options(p,color,options,vals,root,dest,preview=None):
 from wuwa.scene import scenes
 with contextlib.closing(scenes(p,inputs=(options,vals,None),color=color)) as candidates:
  for scene in candidates:
   try:
    with tempfile.TemporaryDirectory() as tmp:
     folder=P(tmp)
     render_dir=scene.buffers
     if isinstance(render_dir,MeshFiles):render_dir=render_dir.stage(folder,scene.color)
     if scene.color:
      for index,(path,record,role) in scene.materials.items():
       if not path:
        if not write_material(folder,index,neutral_material(role)):raise ValueError('Material')
        continue
       side=min(1<<(max(record[:2])-1).bit_length(),2048 if max(record[:2])>=4096 and index<=6 else 1024 if index<=16 else 512 if index<=96 else 256)
       if not write_material(folder,index,decode_map(path,record,side,True),True):raise ValueError('Material')
     for args in ([['--color',tmp,'--parts']] if scene.color else [[],['--parts']]):
      res=subprocess.run([str(RENDERER),str(render_dir),*args],input=scene.commands.encode(),capture_output=True,timeout=32,creationflags=subprocess.CREATE_NO_WINDOW)
      if not res.returncode and res.stdout.startswith(b'\x89PNG'):
       if preview is not None and (not p.is_dir() or preview_stamp(p,color)!=preview):return
       tmp=root/(uuid.uuid4().hex+'.tmp');tmp.write_bytes(res.stdout);os.replace(tmp,dest);return dest
   except (OSError,ValueError,RuntimeError,struct.error,subprocess.TimeoutExpired):continue


def silver_meshes(data,start_at=0,stop_at=None):
 # Contiguous UE skeletal index buffer followed by a float3 position buffer.
 limit=len(data) if stop_at is None else stop_at
 for m in re.compile(rb'(?:\x02\x02|\x04\x04)\0\0\0').finditer(data,start_at,limit):
  start=m.end()+4
  if start>limit:break
  width=data[m.start()];count=struct.unpack_from('<I',data,start-4)[0]
  if count%3 or not 300<=count<=12000000:continue
  end=start+width*count
  if end+16>limit:continue
  stride,n,size,num=struct.unpack_from('<4I',data,end)
  if stride!=12 or size!=12 or n!=num or not 100<=n<=1000000 or end+16+n*12>limit:continue
  yield n,start,end,width,count

def silver_chunks(toc,data,expanded=None,physical=None):
 # IoStore chunks use logical block offsets. Keep contiguous data zero-copy.
 if not 144<=toc.stat().st_size<=40*1024**2:return {}
 with toc.open('rb') as handle,mmap.mmap(handle.fileno(),0,access=mmap.ACCESS_READ) as table:
  return silver_table(table,data,expanded,physical)

def silver_table(d,data,expanded,physical):
 if len(d)<144 or d[:16]!=b'-==--==--==--==-':return {}
 hdr,n,m,width,methods,method_width,block=struct.unpack_from('<7I',d,20)
 off=hdr+n*22+4*sum(struct.unpack_from('<I',d,j)[0] for j in (84,96))
 if not 144<=hdr<=4096 or n>8192 or m>3000000 or width!=12 or block not in (16384,32768,65536,131072,262144,524288,1048576) or off+width*m>len(d) or d[80]&2:return {}
 if methods>32 or method_width>128 or off+width*m+methods*method_width>len(d):return {}
 codecs=[b'']
 for i in range(methods):
  start=off+width*m+i*method_width
  codecs.append(d[start:start+method_width].split(b'\0')[0].lower())
 result={};budget=min(m,3000000);shared=set()
 for i in range(n):
  row=hdr+12*i;kind=d[row+11]
  if kind not in (1,2):continue
  j=hdr+12*n+i*10;first=int.from_bytes(d[j:j+5],'big');size=int.from_bytes(d[j+5:j+10],'big')
  index,r=divmod(first,block);end=(first+size+block-1)//block
  if not size or end>m or end-index>budget or size>512*1024**2:continue
  budget-=end-index
  # Alternative skeletal exports may share every block after their name table.
  # Keep a representative per verified tail, without expanding gigabytes of copies.
  signature=None
  if kind==1 and end-index>1 and not r:
   start=off+index*width
   pos=int.from_bytes(d[start:start+5],'little')
   if not d[start+11] and pos+block<=len(data) and b'SkeletalMesh' in data[pos:pos+min(block,16384)]:
    signature=(size,hashlib.sha256(d[start+width:off+end*width]).digest())
    if signature in shared:continue
  blocks=[]
  for k in range(index,end):
   j=off+k*width
   pos=int.from_bytes(d[j:j+5],'little')
   packed=int.from_bytes(d[j+5:j+8],'little')
   length=int.from_bytes(d[j+8:j+11],'little')
   method=d[j+11]
   if method>=len(codecs) or not 0<length<=block or not 0<packed<=block+65536 or pos+packed>len(data):break
   if length<min(block,first+size-k*block) or (not method and packed!=length):break
   blocks.append((pos,packed,length,method))
  else:
   if physical is not None:physical[d[row:row+8],kind]=blocks[0][0]+r
   if all(not method and pos==blocks[0][0]+i*block for i,(pos,_,_,method) in enumerate(blocks)):
    result[d[row:row+8],kind]=(blocks[0][0]+r,size)
   elif expanded is not None and expanded.tell()+size<=512*1024**2:
    import zlib
    offset=expanded.tell()
    remaining=size
    for pos,packed,length,method in blocks:
     segment=data[pos:pos+packed]
     if method:
      if codecs[method] not in (b'zlib',b'gzip'):break
      try:
       decoder=zlib.decompressobj(31 if codecs[method]==b'gzip' else 15)
       segment=decoder.decompress(segment,length+1)
       if len(segment)!=length or not decoder.eof:break
      except zlib.error:break
     segment=segment[r:r+remaining]
     expanded.write(segment)
     remaining-=len(segment)
     r=0
    if not remaining:result[d[row:row+8],kind]=(-offset-1,size)
    else:
     expanded.seek(offset)
     expanded.truncate()
   if signature is not None and (d[row:row+8],kind) in result:shared.add(signature)
 return result

def silver_materials(raw,num):
 head=struct.unpack_from('<I',raw,4)[0]
 start,end=struct.unpack_from('<II',raw,28);names=struct.unpack_from('<I',raw,48)[0]
 if not 1<=num<=256 or not 52<=start<end<=names<head<len(raw) or (end-start)%8:return {}
 packages=re.split(rb'(?=/Game/)',raw[names:head].rstrip(b'\0'))[1:]
 imports={}
 for i,(ref,) in enumerate(struct.iter_unpack('<Q',raw[start:end])):
  index=(ref>>32)&0x3fffffff
  if ref>>62==2 and index<len(packages):imports[-1-i]=packages[index].split(b'/')[-1].lower()
 # Cooked skeletal material entries carry a signed package reference.
 for count in (num,num+1):
  for match in re.compile(re.escape(struct.pack('<I',count))+rb'.\xff\xff\xff',re.S).finditer(raw,head):
   j=match.start()+4
   if j+count*40>len(raw):break
   slots={i:imports.get(struct.unpack_from('<i',raw,j+i*40)[0],b'') for i in range(num)}
   if all(slots.values()) and any(v.startswith((b'mi_',b'm_',b'mat_')) for v in slots.values()):
    return slots
 return {}

def silver_sections(raw,count):
 sections=[];cursor=declared=0
 # Verify a full, ordered LOD. Reject partial matches or other LODs.
 for m in re.finditer(rb'\x05[\x00\x01].\x00.{8}\x00\x00\x00\x00[\x00-\x03][\x00\x01]\x00\x00\x00[\x00\x01]\x00\x00\x00',raw,re.S):
  mid,first,tris=struct.unpack_from('<HII',raw,m.start()+2)
  if not first:
   sections=[];cursor=0
   declared=struct.unpack_from('<I',raw,m.start()-4)[0] if m.start()>=4 else 0
  if first<cursor or first%3 or not tris or first+tris*3>count or len(sections)>=256:continue
  sections.append((mid,first,tris*3));cursor=first+tris*3
 if not sections:return [],{}
 slots=silver_materials(raw,max(s[0] for s in sections)+1)
 if sum(s[2] for s in sections)!=count:
  # Some exports retain unused indices between sections. Require the complete
  # declared section list before omitting those ranges.
  if not slots or declared!=len(sections) or [s[0] for s in sections]!=list(range(len(slots))):return [],{}
 return sections,slots

def silver_textures(data,chunks):
 textures={};aliases={}
 for (key,kind),(pos,size) in chunks.items():
  if kind!=1:continue
  h=data[pos:pos+min(size,8192)].lower()
  names=re.findall(rb'/(\w+_(?:d|diffuse|basecolor|albedo|bc|color))\b',h)
  if not names:continue
  matches=re.findall(rb'/((?:mi_|m_|mat_)\w+)\b',h)
  if matches and len(set(names))==1:aliases.setdefault(matches[0],names[0])
  tag=re.search(rb'pf_(bc7|dxt5|dxt1)\x00',h)
  if not tag or tag.start()<16:continue
  w,ht,layers,length=struct.unpack_from('<4I',h,tag.start()-16)
  if any(x not in (64,128,256,512,1024,2048,4096,8192) for x in (w,ht)) or layers!=1 or length!=len(tag[0]):continue
  bulk=chunks.get((key,2))
  offset=pos+tag.end()+12
  loc,cap=bulk or (offset,pos+size-offset)
  # Streamed BC7 uses raw bulk mips. Inline DXT5 stores dimensions between levels.
  factor=2 if tag[1]==b'dxt1' else 1
  if bulk and tag.end()+20<=len(h):
   # Streamed textures may omit the highest resolution mips.
   skip,levels,_,bw,bh=struct.unpack_from('<5I',h,tag.end())
   if skip<=6 and levels>0 and (bw,bh)==(w>>skip,ht>>skip) and min(bw,bh)>=64:
    w,ht=bw,bh
  if bulk and min(w,ht)>=128 and cap<w*ht//factor and cap>=w*ht//(4*factor):
   w//=2;ht//=2
  while min(w,ht)>1024 and cap>=w*ht//factor+16:
   skip=w*ht//factor+(0 if bulk else 16)
   if not bulk and struct.unpack_from('<II',data,loc+w*ht//factor)!=(w,ht):break
   loc+=skip;cap-=skip;w//=2;ht//=2
  if min(w,ht)<=1024 and max(w,ht)<=2048 and cap>=w*ht//factor:
   textures[names[-1]]=(loc,{b'bc7':7,b'dxt5':3,b'dxt1':1}[tag[1]],w,ht)
 return textures,aliases

def silver_texture(data,folder,material,textures,aliases,maps,first=0):
 name=aliases.get(material)
 if name not in textures:
  # Standard role materials use MI_<character>_C_<part> and T_<character>_<part>_D.
  stem=re.sub(rb'([a-z])0[1-9]$',rb'\1',material[3:].replace(b'_c_',b'_'))
  name=next((b't_'+stem+b'_'+suffix for suffix in (b'd',b'diffuse',b'basecolor',b'albedo',b'bc',b'color') if b't_'+stem+b'_'+suffix in textures),None)
 if name in textures and name not in maps and len(maps)<32:
  loc,code,w,ht=textures[name]
  pixels=data[loc:loc+w*ht//(2 if code==1 else 1)]
  rgb=decode_blocks(pixels,w,ht,code,64)
  if rgb and classify_map(rgb)!='invalid':
   if write_material(folder,first+len(maps)+1,decode_blocks(pixels,w,ht,code,max(w,ht),True)):maps[name]=first+len(maps)+1
 return maps.get(name,0)

def silver_uv(data,mesh,limit=None):
 n,a,b,width,count=mesh
 k=b+16+n*12
 flags,channels,vertices,full,high,stride,total=struct.unpack_from('<H6I',data,k)
 if not (1<=channels<=8 and vertices==total==n and full in (0,1) and high in (0,1) and stride==8*(1+high)):return
 uv=k+26+n*stride
 uvsize=4*(1+full)
 if limit is not None and uv+8+n*channels*uvsize>limit:return
 if struct.unpack_from('<II',data,uv)!=(uvsize,n*channels):return
 coords=bytearray(n*16)
 if full:
  for j in range(n):
   u,v=struct.unpack_from('<ff',data,uv+8+j*channels*8)
   if not (-100<u<100 and -100<v<100):return
   struct.pack_into('<ee',coords,j*16,u,v)
 else:
  for i in range(4):coords[i::16]=data[uv+8+i:uv+8+4*channels*n:4*channels]
 return coords

def silver_outfit(data,chunks,sections):
 # A wardrobe can use one mesh for several outfits. Read consecutive
 # SetMaterial calls with literal slot numbers and a named material variable.
 # Only select a group when the alternatives share a base and cover the mesh.
 active={mid for mid,_,num in sections if num>6}
 if len(active)<2:return None
 for (_,kind),(pos,size) in chunks.items():
  if kind!=1 or size>4*1024**2:continue
  header=data[pos:pos+min(65536,size)]
  if b'SetMaterial' not in header or b'OnButtonClicked' not in header:continue
  names,cur=silver_names(header)
  if 'SetMaterial' not in names:continue
  call=struct.pack('<II',names.index('SetMaterial'),0)
  pattern=rb'\x1b'+re.escape(call)+rb'\x1d(....)\x01\x01\0\0\0(....)'
  groups=[];last=-1
  for match in re.finditer(pattern,data[pos+cur:pos+size],re.S):
   slot,variable=struct.unpack('<II',match[1]+match[2])
   if variable>=len(names) or slot not in active:continue
   if not groups or match.start()-last>256:groups.append(set())
   groups[-1].add(slot)
   last=match.end()
  if len(groups)==2 and groups[0]&groups[1] and groups[0]|groups[1]==active:
   return groups[0]
 return None

def silver_inputs(toc,data,mesh,folder,chunks=None,color=True,hidden=()):
 n,a,b,width,count=mesh
 if chunks is None:chunks=silver_chunks(toc,data)
 source=next(((pos,size) for (_,kind),(pos,size) in chunks.items() if kind==1 and pos<=a and b+16+n*12<=pos+size),None)
 if not source:return
 start=source[0]
 if a-start>32000000:return
 raw=data[start:a]
 sections,slots=silver_sections(raw,count)
 if not slots:return
 outfit=silver_outfit(data,chunks,sections)
 if outfit:sections=[s for s in sections if s[0] in outfit]
 if hidden:
  visible=[s for s in sections if s[0] not in hidden]
  if visible:sections=visible
 if not color:return '\n'.join(f'{first} {num}' for _,first,num in sections)
 coords=silver_uv(data,mesh,start+source[1])
 if not coords:return
 textures,aliases=silver_textures(data,chunks)
 if not textures:return
 maps={};commands=[];covered=0
 for mid,first,num in sections:
  index=silver_texture(data,folder,slots[mid],textures,aliases,maps)
  if index:covered+=num
  elif b'_skin' in slots[mid]:
   index=34
   if not (folder/'34.rgba').exists():write_material(folder,34,bytes((247,213,201,255))*16)
  commands.append(f'{first} {num} {index}')
 if covered<sum(s[2] for s in sections)*.15:return
 (folder/'TexCoord.buf').write_bytes(coords)
 return '\n'.join(commands)


@contextlib.contextmanager
def silver_data(toc,data):
 if not toc:
  yield data,{}
  return
 with tempfile.TemporaryFile() as staging:
  physical={}
  chunks=silver_chunks(toc,data,staging,physical)
  if not staging.tell():
   yield data,chunks
   return
  # A single logical view for mixed compressed and raw packages.
  merged={}
  for key,(offset,size) in chunks.items():
   if offset<0:
    merged[key]=(-offset-1,size)
   elif staging.tell()+size<=1024**3:
    merged[key]=(staging.tell(),size)
    for pos in range(offset,offset+size,1024**2):
     staging.write(data[pos:min(offset+size,pos+1024**2)])
  staging.flush()
  # Keep the original ranking of equal-size meshes after decompression.
  merged={k:merged[k] for k in sorted(merged,key=physical.get)}
  with mmap.mmap(staging.fileno(),0,access=mmap.ACCESS_READ) as logical:
   yield logical,merged

def silver_parts(data,chunks):
 # One mesh per exported asset. Different LODs are alternatives, not parts.
 parts={}
 for (_,kind),(pos,size) in chunks.items():
  if kind!=1 or size<1024:continue
  header=data[pos:pos+min(size,65536)]
  names,_=silver_names(header)
  paths=[item.encode('ascii') for item in names if item.startswith('/Game/')]
  if not paths:paths=[header]
  role=None
  for path in paths:
   role=re.search(rb'/game/[^\x00-\x20]{1,256}?/(sk_\w+_(body|hair|face|head|hat)(?:\d+|[a-z]\d+)?)\b',path.lower())
   if role:break
  if not role:continue
  skeleton=re.search(rb'/(SK_\w+_Skeleton)\b',header)
  parts[pos]=(role[2],skeleton[1].lower() if skeleton else None,role[1],pos+size)
 return parts

def silver_companion(data,chunks,skeleton,role,folder,color,offset):
 # A matching skeleton and the same authoring space are required. If the
 # package omits the game materials, keep the geometry with neutral colors.
 for pos,(kind,rig,name,end) in sorted(silver_parts(data,chunks).items(),key=lambda x:x[1][2]):
  if rig!=skeleton or not (kind==role or (role==b'face' and kind==b'head')):continue
  if end-pos>64*1024**2:continue
  for n,a,b,width,count in silver_meshes(data,pos,end):
   if n>150000 or count>1000000 or a-pos>16000000:continue
   vertices=data[b+16:b+16+n*12]
   heights=memoryview(vertices).cast('f')[2::3]
   if not 15<=min(heights)<=max(heights)<=260:continue
   if role in (b'face',b'head') and max(heights)-min(heights)>45:continue
   ids=array.array('H' if width==2 else 'I',data[a:b])
   if max(ids)>=n:continue
   sections,slots=silver_sections(data[pos:a],count)
   if not slots:continue
   commands=[]
   if color:
    coords=silver_uv(data,(n,a,b,width,count),end)
    if not coords:continue
    textures,aliases=silver_textures(data,chunks)
    maps={}
   for mid,first,num in sections:
    material=slots[mid]
    tint=0
    if color:
     if b'cornea' in material:continue
     tint=silver_texture(data,folder,material,textures,aliases,maps,{b'hair':36,b'face':68,b'hat':100}[role])
     if not tint:
      if role in (b'hair',b'hat'):tint=33
      elif b'pupil' in material or b'iris' in material:tint=35
      elif b'lash' in material:tint=36
      else:tint=34
    commands.append(f'{offset+first} {num} {tint}')
   if not commands:continue
   base=(folder/'Position.buf').stat().st_size//12
   if base+n>2000000 or offset+count>12000000:continue
   with (folder/'Position.buf').open('ab') as stream:stream.write(vertices)
   with (folder/'Index.buf').open('ab') as stream:
    array.array('I',(base+i for i in ids)).tofile(stream)
   if color:
    with (folder/'TexCoord.buf').open('ab') as stream:stream.write(coords)
    for i,shade in enumerate(((201,197,211),(247,213,201),(69,61,83),(83,58,68)),33):
     if not (folder/f'{i}.rgba').exists():write_material(folder,i,bytes((*shade,255))*16)
   return '\n'.join(commands)
 return ''

def silver_add_parts(data,chunks,mesh,folder,color,others,used=None):
 parts=silver_parts(data,chunks)
 body=next((v for pos,v in parts.items() if pos<=mesh[1]<v[3]),None)
 if not body or body[0]!=b'body' or not body[1]:return ''
 rig=body[1]
 commands=[]
 for role in (b'hair',b'face',b'hat'):
  offset=(folder/'Index.buf').stat().st_size//4
  try:extra=silver_companion(data,chunks,rig,role,folder,color,offset)
  except (ValueError,struct.error,OverflowError):extra=''
  if not extra and role==b'face':
   for src,toc in others:
    try:
     with src.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as other,silver_data(toc,other) as (view,entries):
      extra=silver_companion(view,entries,rig,role,folder,color,offset)
    except (OSError,ValueError,struct.error,OverflowError):continue
    if extra:
     if used is not None:used.append((src,toc))
     break
  if extra:commands.append(extra)
 return '\n'.join(commands)

def silver_neighbors(p,src):
 group=SP/p.relative_to(SP).parts[0]
 if not group.is_dir() or not (group/'.lethargia-group').is_file():return []
 safe(group,SP)
 result=[]
 for root,dirs,files in os.walk(group):
  dirs[:]=[d for d in dirs if not (P(root)/d).lstat().st_file_attributes&1024]
  for name in sorted(files):
   if not name.lower().endswith('.ucas'):continue
   other=P(root)/name
   toc=other.with_suffix('.utoc')
   if other==src or not toc.is_file():continue
   try:
    safe(other,SP);safe(toc,SP)
    if 1024<=other.stat().st_size<=2*1024**3:result.append((other,toc))
   except (ValueError,OSError):continue
   if len(result)>=12:return result
 return result

def silver_cache(p,color=False,dependencies=None):
 safe(p,SP)
 base=p.with_suffix('') if p.name.lower().endswith('.disabled') else p
 src=base.with_suffix('.ucas')
 if not src.is_file():return
 safe(src,SP)
 st=src.stat()
 if not 1024<=st.st_size<=2*1024**3:return
 root=BASE/'covers/models'
 toc=base.with_suffix('.utoc')
 if toc.is_file():
  safe(toc,SP)
  toc_version=(toc.stat().st_size,toc.stat().st_mtime_ns)
 else:
  if color:return
  toc=None
  toc_version=None
 others=silver_neighbors(p,src) if toc else []
 config=spf_config(p)
 targets,hidden=spf.preview_targets(config) if config else (set(),set())
 settings=(sorted(targets),sorted(hidden))
 # A complete local model does not depend on other costumes in its group.
 identity=f'{VERSION}|sp24|{src}|{st.st_size}|{st.st_mtime_ns}|{toc_version}|{settings}'
 record=root/(hashlib.sha256(identity.encode()).hexdigest()+'.deps')
 if dependencies is None and record.is_file() and record.stat().st_size<16384:
  try:
   required=json.loads(record.read_text('utf8'))
   selected=[pair for pair in others if str(pair[0]) in required]
   if isinstance(required,list) and len(selected)==len(required):dependencies=selected
  except (OSError,ValueError,TypeError):pass
 siblings=[(str(f),f.stat().st_size,f.stat().st_mtime_ns) for pair in (others if dependencies is None else dependencies) for f in pair]
 key=hashlib.sha256(f'{VERSION}|sp24|{src}|{st.st_size}|{st.st_mtime_ns}|{toc_version}|{siblings}|{settings}'.encode()).hexdigest()
 if color:key+='-color'
 dest=root/(key+'.png')
 return dest,src,toc,others,targets,hidden,record

def cached_preview(p,color):
 if p.is_relative_to(SP):
  if not p.name.lower().endswith(('.pak','.pak.disabled')):return None
  state=silver_cache(p,color)
  if state and state[0].is_file() and state[0].stat().st_size>8:return state[0]
  if color and not state:return cached_preview(p,False)
 elif p.is_dir() and p.is_relative_to(WU):
  safe(p,WU)
  return cached_wuwa(p,color,preview_stamp(p,color))

def silver_build(p,color=False):
 state=silver_cache(p,color)
 if not state:return
 dest,src,toc,others,targets,hidden,record=state
 root=dest.parent;root.mkdir(parents=True,exist_ok=True)
 if dest.is_file():return dest
 missing=dest.with_suffix('.empty')
 if not color and missing.is_file():return
 with src.open('rb') as f,mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as original,silver_data(toc,original) as (data,chunks):
  import itertools
  choices=list(itertools.islice(silver_meshes(data),1024))
  offsets=[(pos,pos+size,i) for i,(pos,size) in enumerate(chunks.values())]
  parts=silver_parts(data,chunks)
  def priority(mesh):
   n,start=mesh[:2]
   role,_,name,_=next((v for pos,v in parts.items() if pos<=start<v[3]),(None,None,None,None))
   rank=next((i for pos,end,i in offsets if pos<=start<end),-1)
   # Equal meshes in one export can be repeated after the material table.
   return (3 if role==b"body" and name in targets else 2 if role==b"body" else 0 if role in (b"face",b"hair",b"head",b"hat") else 1),n,rank,-start
  # Never substitute a detached head or hair for an available body.
  choices.sort(key=priority,reverse=True)
  if choices and priority(choices[0])[0]>=2:
   choices=[mesh for mesh in choices if priority(mesh)[0]>=2]
  else:
   choices=[mesh for mesh in choices if priority(mesh)[0]==1]
  seen=set()
  for n,a,b,width,count in choices:
   signature=(n,count,data[a:a+64],data[b+16:b+80])
   if signature in seen:continue
   seen.add(signature)
   if len(seen)>24:break
   idx=array.array('H' if width==2 else 'I',data[a:b])
   if max(idx)>=n:continue
   vertices=data[b+16:b+16+n*12]
   heights=memoryview(vertices).cast('f')[2::3]
   if not 60<=max(heights)-min(heights)<=260:continue
   if priority((n,a,b,width,count))[0]==1 and (min(heights)>45 or max(heights)<90):continue
   with tempfile.TemporaryDirectory() as tmp:
    folder=P(tmp)
    (folder/'Index.buf').write_bytes(array.array('I',idx).tobytes())
    (folder/'Position.buf').write_bytes(vertices)
    use_hidden=hidden if priority((n,a,b,width,count))[0]==3 else ()
    try:cmd=silver_inputs(toc,data,(n,a,b,width,count),folder,chunks,color,use_hidden)
    except (ValueError,struct.error,OverflowError):continue
    if not cmd:
     if color:continue
     cmd=f'0 {count}'
    used=[]
    extra=silver_add_parts(data,chunks,(n,a,b,width,count),folder,color,others,used)
    if extra:cmd+='\n'+extra
    res=subprocess.run([str(RENDERER),tmp,*(['--color',tmp] if color else []),'--parts'],input=cmd.encode(),capture_output=True,timeout=32,creationflags=subprocess.CREATE_NO_WINDOW)
    if not res.returncode and res.stdout.startswith(b'\x89PNG'):
     current=silver_cache(p,color)
     if not current or current[0]!=dest:return
     # Keep the full dependency set when a missing companion could appear later.
     if used or any(role==b'face' and rig for role,rig,_,_ in parts.values()):
      selected=silver_cache(p,color,used)
      dest=selected[0]
      dump(record,[str(pair[0]) for pair in used])
     part=root/(uuid.uuid4().hex+'.tmp');part.write_bytes(res.stdout);os.replace(part,dest);return dest
 if not choices and not color:
  current=silver_cache(p,color)
  if current and current[0]==dest:missing.touch()



def dds_record(path,p,explicit=False):
 safe(path,p)
 with path.open('rb') as f:h=f.read(148)
 if len(h)<148 or h[:4]!=b'DDS ':return
 height,width=struct.unpack_from('<II',h,12)
 minimum=4 if explicit or path.stem.lower().endswith('_d') else 256
 if not all(minimum<=x<=8192 and x%4==0 for x in (height,width)):return
 if h[84:88]!=b'DX10':return
 code=struct.unpack_from('<I',h,128)[0]
 if explicit and code in (28,29) and width*height<=4194304:return width,height,0
 if explicit and code in (98,77,71):code+=1
 if code not in (99,78,72):return
 return width,height,{99:7,78:3,72:1}[code]

def decode_map(path,record,side=512,rgba=False):
 width,height,n=record
 if n==0:
  with path.open('rb') as f:
   f.seek(148)
   data=f.read(width*height*4)
  if len(data)!=width*height*4:return
  return scale_pixels(data,width,height,side,rgba)
 # Decimate whole BC blocks before decoding. Peak memory stays independent of source resolution.
 bs=8 if n==1 else 16
 stride=width//4*bs

 payload=bytearray()
 with path.open('rb') as f:
  f.seek(28);levels=struct.unpack('<I',f.read(4))[0];offset=148
  while levels>1 and min(width,height)>side*2 and width%8==height%8==0:
   offset+=stride*(height//4);levels-=1
   width//=2;height//=2;stride//=2
  dx=max(1,(width+side*2-1)//(side*2));dy=max(1,(height+side*2-1)//(side*2))
  while width%(4*dx):dx-=1
  while height%(4*dy):dy-=1
  if width//dx*(height//dy)>16777216:return
  for y in range(0,height//4,dy):
   f.seek(offset+y*stride);row=f.read(stride)
   if len(row)!=stride:return
   if dx==1:payload.extend(row)
   else:
    for x in range(0,stride,bs*dx):payload.extend(row[x:x+bs])
 w,h=width//dx,height//dy
 return decode_blocks(payload,w,h,n,side,rgba)

def decode_blocks(payload,w,h,n,side,rgba=False):
 from PIL import _imaging as core
 image=core.new('RGBA',(w,h));region=(0,0,w,h)
 decoder=core.bcn_decoder('RGBA',n,'BC'+str(n));decoder.setimage(image,region)
 if decoder.decode(bytes(payload))!=(-1,0):return
 encoder=core.raw_encoder('RGBA','RGBA' if rgba else 'RGB');encoder.setimage(image,region)
 channels=4 if rgba else 3
 rgb=encoder.encode(w*h*channels)[2]
 if len(rgb)!=w*h*channels:return
 return scale_pixels(rgb,w,h,side,rgba)

def scale_pixels(rgb,w,h,side,rgba):
 from PySide6.QtGui import QImage
 if not rgba:
  channels=len(rgb)//(w*h)
  source=QImage(rgb,w,h,w*channels,QImage.Format_RGBX8888 if channels==4 else QImage.Format_RGB888)
  small=source.scaled(side,side,Qt.IgnoreAspectRatio,Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888)
  return bytes(small.constBits())
 # Filter straight RGB separately: many WWMI diffuse textures store
 # valid colour in texels with zero alpha.
 if side is None or (w,h)==(side,side):return bytearray(rgb)
 source=QImage(rgb,w,h,w*4,QImage.Format_RGBX8888)
 small=source.scaled(side,side,Qt.IgnoreAspectRatio,Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBX8888)
 result=bytearray(small.constBits())
 alpha=rgb[3::4]
 mask=QImage(alpha,w,h,w,QImage.Format_Grayscale8).scaled(side,side,Qt.IgnoreAspectRatio,Qt.SmoothTransformation).convertToFormat(QImage.Format_Grayscale8)
 result[3::4]=bytes(mask.constBits())
 return result

def material_mode(image,cutout):
 alpha=image[3::4]
 # Mode is stored in a separate flag byte before the pixels.
 mode=0
 if cutout and len(alpha)*.002<alpha.count(0)<len(alpha)*.65:
  mode=1
  if alpha.count(255)<len(alpha)*.05 and len(alpha)>=1024*1024:
   sample=range(0,len(alpha),127)
   if sum(1 for i in sample if image[i*4]==0 and image[i*4+1]==0 and image[i*4+2]==0 and 30<alpha[i]<190)>.025*len(sample):mode=2
 return mode

def write_material(folder,index,image,cutout=False):
 if not image:return False
 mode=material_mode(image,cutout)
 with (folder/(str(index)+'.rgba')).open('wb') as stream:
  stream.write(bytes([mode]));stream.write(image)
 return True

def classify_map(rgb):
 # Measure channel-coded masks before filtering and lighting. Face atlases
 # generally have a symmetric warm central patch and darker ears below.
 if not rgb:return 'invalid'
 pixels=list(zip(rgb[::3],rgb[1::3],rgb[2::3]))
 primary=flat=packed=0
 for pix in pixels:
  lo,mid,hi=sorted(pix)
  primary+=hi>=225 and (mid<38 or mid>225 and lo<30)
  packed+=pix[0]>243 and 112<=pix[2]<=144
  flat+=hi<8 or lo>248
 if primary>.27*len(pixels) or flat>.94*len(pixels) or packed>.65*len(pixels):return 'invalid'
 # Shared eye maps include a pair of light sclera swatches in the lower
 # corners. Their component list can include bangs and the face as well.
 if max(pixels[0])<120 and min(pixels[-1])>175 and max(pixels[-1])-min(pixels[-1])<26 and all(
     sum(abs(a-b) for a,b in zip(pixels[-1],pixels[j]))<18 for j in (-64,-61,-4,-256,-253,-193)):
  return 'iris'
 skin=mirror=0
 for y in range(7,36):
  for x in range(8,32):
   r,g,b=pixels[y*64+x]
   skin+=r>167 and 9<r-g<92 and abs(g-b)<32
   mirror+=sum(abs(a-b) for a,b in zip((r,g,b),pixels[y*64+63-x]))<40
 if skin>560 and mirror>565 and sum(max(px)<165 for px in pixels[64*42:])>160:return 'face'
 return 'base'

def geometry_samples(d,slots,per_draw=None):
 # Sample the UVs and height of each drawn component, not unused variants.
 import mmap
 result={}
 with (d/'Index.buf').open('rb') as fi,(d/'Position.buf').open('rb') as fp,(d/'TexCoord.buf').open('rb') as ft, \
      mmap.mmap(fi.fileno(),0,access=mmap.ACCESS_READ) as ids,mmap.mmap(fp.fileno(),0,access=mmap.ACCESS_READ) as pos,mmap.mmap(ft.fileno(),0,access=mmap.ACCESS_READ) as uv:
  for command,(comp,_) in slots.items():
   first,num=map(int,command.split())
   if (first+num)*4>len(ids):raise ValueError('indices')
   samples=result.setdefault(comp,[])
   start=len(samples)
   for i in range(first,first+num,max(1,num//180)):
    j=struct.unpack_from('<I',ids,4*i)[0]
    if (j+1)*16>len(uv):raise ValueError('vertex')
    u,v=struct.unpack_from('<ee',uv,16*j)
    if not (-100<u<100 and -100<v<100):continue
    samples.append((struct.unpack_from('<f',pos,12*j+8)[0],3*(int(u%1*64)+64*int(v%1*64))))
   if per_draw is not None:per_draw[command]=samples[start:]
 return result

def neutral_material(role):
 # Neutral preview shading for standard WWMI UVs when the shader would
 # normally sample a game-only texture. Never written to the mod.
 import math
 size=128
 pixels=bytearray()
 for row in range(size):
  y=(row+.5)/size
  for col in range(size):
   x=(col+.5)/size
   if role=='eye':
    r=math.hypot((x-.5)*2.65,(y-.53)*2.42)
    dark=min(1,max(0,(1-r)*9))*min(1,max(0,(r-.19)*10))
    glow=dark*(.18+1.45*y*y)
    spec=max(0,1-((x-.385)**2+(y-.385)**2)*340)
    rgb=(29+116*glow+192*spec,22+125*glow+193*spec,40+155*glow+196*spec)
    if r>1.015:rgb=(184+67*y,168+69*y,166+71*y)
   else:
    cheek=math.exp(-((abs(x-.5)-.205)**2*58+(y-.365)**2*240))
    rgb=(251,217-27*cheek,207-13*cheek) if y<.66 or abs(x-.5)>.32 else (72,42,49)
   pixels.extend(min(255,int(c)) for c in rgb)
   pixels.append(255)
 return pixels
