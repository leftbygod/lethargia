from library import *
import hashlib,struct,array,mmap
from PySide6.QtCore import Qt
RENDERER=BASE/'Engines/ModelCover.exe'
# Renderer revisions only. Keep these stable across application upgrades.
VERSION='model-HD4'
COLOR_VERSION='color13'

def enabled(cond,values):
 cond=cond.strip()
 if '(' in cond and ')' in cond and len(cond)<2048:
  # Resolve nested groups before splitting by OR. No evaluation of INI code.
  for _ in range(16):
   replaced=re.sub(r'\(([^()]*)\)',lambda m:'1' if enabled(m[1],values) else '0',cond)
   if replaced==cond:break
   cond=replaced
 if cond in ('0','1'):return cond=='1'
 if '||' in cond:return any(enabled(s,values) for s in cond.split('||'))
 if '&&' in cond:return all(enabled(s,values) for s in cond.split('&&'))
 m=re.fullmatch(r'(!?)\s*\$([\w\\]+)\s*(?:(==|!=|>=|<=|>|<)\s*(-?\d+(?:\.\d+)?))?',cond.strip('() '))
 if not m:return True
 key=m[2].split('\\')[-1]
 if key not in values or key.startswith(('mod_','managed','merge','state','object_')) or '_val_' in key:return True
 a=values[key];b=float(m[4] or 0)
 v={'==':a==b,'!=':a!=b,'>':a>b,'<':a<b,'>=':a>=b,'<=':a<=b,None:bool(a)}[m[3]]
 return not v if m[1] else v

def derived_values(s,vals):
 # WWMI exporters may default every mesh to enabled, then calculate
 # visibility from a preset in a command list. Only parse declarative tests.
 out=vals.copy()
 # Static presets may copy per-form defaults into the working switches.
 if vals.get('form') in (1,2):
  suffix='_f'+str(int(vals['form']))
  for k in re.findall(r'(?m)^\s*\$(\w+)\s*=\s*\$\1'+suffix+r'\s*(?:;|$)',s):
   if k+suffix in vals:out[k]=vals[k+suffix]
 for m in re.finditer(r'(?m)^\s*\$(draw_\w+)\s*=\s*([^;\r\n]+)',s):
  expr=m[2].strip()
  if not re.fullmatch(r'\(?\s*\$\w+\s*(?:==|!=|>=|<=|>|<)\s*-?\d+(?:\.\d+)?\s*\)?(?:\s*(?:\|\||&&)\s*\(?\s*\$\w+\s*(?:==|!=|>=|<=|>|<)\s*-?\d+(?:\.\d+)?\s*\)?)*',expr):continue
  if all(k in out for k in re.findall(r'\$(\w+)',expr)):out[m[1]]=int(enabled(expr,out))
 return out

FILTER_ROLE=re.compile(r'filter(?:_c\d+)?_([dlmn])(?:_|$)')

def srgb_filters(s):
 # The fixer names diffuse bindings explicitly or identifies the original
 # texture by its sRGB format. The replacement DDS may itself be linear.
 filters=set()
 for section in re.finditer(r'(?m)^[ \t]*\[(filter[^\]\s;]*)\][^\n]*\n([\s\S]*?)(?=^[ \t]*\[|\Z)',s):
  name,body=section.groups()
  if not FILTER_ROLE.match(name) and re.search(r'(?m)^[ \t]*match_format\s*=\s*\w+_srgb\b',body):
   filters.add(name)
 return filters

def bind_texture(bindings,slot,resource):
 # Reassigning an existing slot must move it to the end of the draw state.
 bindings.pop(slot,None)
 if resource!='null':bindings[slot]=resource

def transparent_draws(s):
 # Read only literal blend factors and index ranges, never shader code.
 result={}
 for match in re.finditer(r'(?m)^[ \t]*\[(customshader[\w\\]+)\][^\n]*\n([\s\S]*?)(?=^[ \t]*\[|\Z)',s):
  name,body=match.groups()
  if not re.search(r'(?m)^\s*blend\s*=\s*add\s+blend_factor\s+inv_blend_factor\s*$',body):continue
  factors=re.findall(r'(?m)^\s*blend_factor\[([012])\]\s*=\s*(\d*\.?\d+)\s*$',body)
  if {x[0] for x in factors}!={'0','1','2'} or len(factors)!=3 or len({float(x[1]) for x in factors})!=1:continue
  value=float(factors[0][1])
  draw=re.search(r'(?m)^\s*drawindexed\s*=\s*(\d+)\s*,\s*(\d+)\s*,\s*0\s*$',body)
  if draw and 0<value<1:result[name]=(draw[2]+' '+draw[1],value)
 return result

def batches(s,vals,slots=None,active_refs=None,opacity=None,all_ranges=False):
 # A shader-specific pass can use its own index buffer. Prefer the
 # explicit base-buffer fallback, without running any mod commands.
 s=re.sub(r'(?im)^[ \t]*if [^\n;]*->format[^\n]*\s+run\s*=\s*commandlist[\w\\]+\s+else\s+(?=drawindexed\s*=)', 'if $hub_skip_shader_pass\nelse\n',s)
 vals=derived_values(s,dict(vals,hub_skip_shader_pass=0))
 filters=srgb_filters(s) if slots is not None and 'ps-t[' in s else set()
 transparent=transparent_draws(s) if opacity is not None else {}
 stack=[];out=[];comp=None;bindings={}
 for raw in s.splitlines():
  line=raw.partition(';')[0].strip()
  if not line:continue
  if line.startswith('elif '):line='else if '+line[5:]
  if line.startswith('['):
   stack=[];bindings={}
   if opacity is not None and line.startswith('[customshader'):stack=[[False,False]]
   match=re.match(r'\[textureoverridecomponent(\d+)',line)
   comp=match[1] if match else None
  elif line.startswith('if '):stack.append([enabled(line[3:],vals),False])
  elif line.startswith('else') and stack:
   now,prev=stack.pop();stack.append([not(now or prev) and (line=='else' or enabled(line[8:],vals)),now or prev])
  elif line=='endif' and stack:stack.pop()
  elif active_refs is not None and line.startswith('this') and all(x[0] for x in stack):
   ref=re.fullmatch(r'this\s*=\s*(?:ref\s+)?(resource[^\s;]+)',line)
   if ref:active_refs.add(ref[1])
  elif slots is not None and line.startswith('resource\\rabbitfx\\diffuse') and all(x[0] for x in stack):
   bind=re.match(r'resource\\rabbitfx\\diffuse\s*=\s*(?:ref\s+)?(\S+)',line)
   if bind:bind_texture(bindings,'diffuse',bind[1])
  elif slots is not None and line.startswith('ps-t') and all(x[0] for x in stack):
   filtered=re.match(r'ps-t\[\s*(filter[^\]\s;]*)\s*\]\s*=\s*(?:ref\s+)?(\S+)',line)
   if filtered:
    name,resource=filtered.groups()
    role=FILTER_ROLE.match(name)
    if role and role[1]=='d':
     bind_texture(bindings,'diffuse',resource)
    elif opacity is not None and role and role[1]=='l':
     bind_texture(bindings,'lightmap',resource)
    elif name in filters:
     bind_texture(bindings,name,resource)
    continue
   bind=re.match(r'ps-t([0-39])\s*=\s*(?:ref\s+)?(\S+)',line)
   if bind:
    bind_texture(bindings,bind[1],bind[2])
    # Alternate forward passes bind the base colour to t0, leaving the
    # previous accessory's t3 in the simulated state.
    if bind[1]=='0' and re.search(r'_d\d*$',bind[2]):bind_texture(bindings,'3',bind[2])
  elif opacity is not None and line.startswith('run') and (all_ranges or all(x[0] for x in stack)):
   run=re.fullmatch(r'run\s*=\s*(customshader[\w\\]+)',line)
   if run and run[1] in transparent:
    draw,alpha=transparent[run[1]]
    out.append(draw);opacity[draw]=alpha
    if slots is not None:slots[draw]=(comp,bindings.copy())
  elif line.startswith('drawindexed') and (all_ranges or all(x[0] for x in stack)):
   m=re.fullmatch(r'drawindexed\s*=\s*(\d+)\s*,\s*(\d+)\s*,\s*0',line)
   if m and int(m[1]):
    out.append(m[2]+' '+m[1])
    if slots is not None and (comp is not None or out[-1] not in slots):slots[out[-1]]=(comp,bindings.copy())
 return '\n'.join(out)

ASSET_EXTENSIONS=('.dds','.buf','.ib','.vb','.bin','.buffer','.dat','.raw')

def asset_catalog(p):
 # Index real files only. INI values are lookup keys, never paths to open.
 files={}
 for folder,subs,names in os.walk(p):
  base=P(folder)
  subs[:]=[n for n in subs if not n.upper().startswith('DISABLED') and not (base/n).lstat().st_file_attributes&1024]
  for name in names:
   if not name.lower().endswith(ASSET_EXTENSIONS):continue
   f=base/name
   if f.lstat().st_file_attributes&1024:continue
   files[f.relative_to(p)]=f
 return files

def asset_lookup(files,relative,value):
 value=value.strip().strip('"').strip()
 if not value or ':' in value or '\x00' in value or value.startswith(('/','\\')):return
 parts=list(relative.parts)
 for part in P(value).parts:
  if part=='..':
   if not parts:return
   parts.pop()
  else:parts.append(part)
 return files.get(P(*parts))

def resources(s,files,relative):
 entries={}
 for m in re.finditer(r'(?m)^[ \t]*\[(resource[^\]\r\n]*)\][^\n]*\n([\s\S]*?)(?=^[ \t]*\[|\Z)',s):
  name=m[1].strip()
  fn=re.search(r'(?m)^[ \t]*filename[ \t]*=[ \t]*([^;\r\n]+)',m[2])
  if fn:
   f=asset_lookup(files,relative,fn[1])
   if f:entries[name]=(f,m[2])
 return entries

class MeshFiles:
 # A logical WWMI mesh. Buffers need not share a directory or extension.
 def __init__(self,pos,idx,tex,images,refs,short=False):
  self.parent=pos.parent.parent
  self.buffers={'Position.buf':pos,'Index.buf':idx,'TexCoord.buf':tex}
  self.refs=refs
  self.images=images
  self.short=short
 def __truediv__(self,key):
  return self.buffers[key]
 def relative_to(self,p):
  return self.buffers['Position.buf'].relative_to(p).parent
 def expand_indices(self,folder):
  import array
  src=self.buffers['Index.buf']
  expanded=folder/'indices.bin'
  with src.open('rb') as f,expanded.open('wb') as dest:
   while data:=f.read(262144):
    dest.write(array.array('I',array.array('H',data)).tobytes())
  self.buffers['Index.buf']=expanded
 def stage(self,folder,color):
  # Only the small binary renderer needs canonical filenames.
  position=self.buffers['Position.buf'].parent
  names=['Position.buf','Index.buf']+(['TexCoord.buf'] if color else [])
  if all(self.buffers[k]==position/k for k in names):return position
  for k in names:shutil.copyfile(self.buffers[k],folder/k)
  return folder

def mesh_options(p,docs,files):
 table=[];shared={};ambiguous=set();mesh_folders={}
 for ini,s in docs:
  rel=ini.parent.relative_to(p)
  entries=resources(s,files,rel)
  namespace=re.search(r'(?m)^[ \t]*namespace\s*=\s*([^\s;]+)',s)
  for k,v in entries.items():
   keys=[k]
   if namespace and '\\' not in k:
    keys.append('resource\\'+namespace[1].strip('\\')+'\\'+k[len('resource'):])
    if 'drawindexed' in s:mesh_folders[keys[-1]]=rel
   for key in keys:
    if key in shared and shared[key][0]!=v[0]:ambiguous.add(key)
    shared[key]=v
  table.append((rel,s,entries))
 for k in ambiguous:shared.pop(k)
 loose={f for rel,s,defs in table if 'drawindexed' not in s for f,_ in defs.values()
        if f.suffix.lower()=='.dds' and f.stem.lower() in ('diffuse','diffusemap','body_diffuse','basecolor','albedo','face','iris','eyes')}
 for rel,s,entries in table:
  if 'drawindexed' not in s:continue
  bound={}
  for slot,key in re.findall(r'(?m)^[ \t]*(ib|vb0|vb2)[ \t]*=[ \t]*(?:ref[ \t]+)?(resource[^\s;]+)',s):
   item=entries.get(key,shared.get(key))
   if item and item[0].suffix.lower()!='.dds':bound.setdefault(slot,item)
  # If resource declarations and draw commands are in separate includes,
  # accept only unambiguous declarations inside the current mod.
  for key in re.findall(r'(?m)^[ \t]*(?:ps-t(?:\d+|\[\s*filter[^\]\s;]*\s*\])|this|resource\\rabbitfx\\diffuse)[ \t]*=[ \t]*(?:ref[ \t]+)?(resource[^\s;]+)',s):
   # A shared shader pass may also bind textures for another mesh.
   if key in shared and mesh_folders.get(key,rel)==rel:entries.setdefault(key,shared[key])
  refs={k:v[0] for k,v in entries.items() if v[0].suffix.lower()=='.dds'}
  candidates=[]
  def role(slot,default):
   return bound.get(slot) or entries.get(default) or (shared.get(default) if bound else None)
  pos=role('vb0','resourcepositionbuffer')
  idx=role('ib','resourceindexbuffer')
  tex=role('vb2','resourcetexcoordbuffer')
  if pos and idx:
   short=bool(re.search(r'\br16_uint\b|dxgi_format_r16_uint',idx[1]))
   candidates.append((pos[0],idx[0],tex[0] if tex else None,short))
  for f,_ in entries.values():
   if f.name.lower()!='position.buf' or any(a[0]==f for a in candidates):continue
   side=f.parent.relative_to(p)
   candidates.append((f,files.get(side/'Index.buf'),files.get(side/'TexCoord.buf'),False))
  for a,b,c,short in candidates:
   if not a or not b or a==b or a.suffix.lower()=='.dds' or b.suffix.lower()=='.dds':continue
   safe(a,p);safe(b,p)
   size=a.stat().st_size;length=b.stat().st_size
   if not 0<size<=24000000 or size%12 or not 0<length<=(24000000 if short else 48000000) or length%(6 if short else 12):continue
   if c:
    safe(c,p)
    if c.stat().st_size*3!=size*4:c=None
   # Retain unreferenced companion maps from the same material folders.
   home=a.parent.parent
   names={f.parent for f in refs.values()}
   imgs=[f for f in files.values() if f.suffix.lower()=='.dds' and
         (f.parent in names or (f.parent.parent==home and f.parent.name.lower().startswith('textures')) or
          (f in loose and (f.is_relative_to(home) or len(table)==2)))]
   source=s
   if len(re.findall(r'(?m)^[ \t]*drawindexed\s*=',s))==1:
    source=re.sub(r'(?m)^([ \t]*drawindexed\s*=\s*)auto\b',lambda m:m[1]+str(length//(2 if short else 4))+', 0, 0',s)
   yield size,MeshFiles(a,b,c,imgs,refs,short),source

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
 match=re.search(r'(?m)^\s*\[textureoverridecomponent0\]\s*hash\s*=\s*([0-9a-f]{8})\b',s)
 return match[1] if match else None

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
   for ini in itertools.islice(inis(sibling),16):
    if ini.stat().st_size>1500000:continue
    safe(ini,sibling)
    source=read(ini).lower()
    key=component_id(source)
    if key not in ids:continue
    texture_dir=ini.parent/'Textures'
    maps={}
    if texture_dir.is_dir():
     safe(texture_dir,sibling)
     maps.update(dict.fromkeys(itertools.islice(texture_dir.glob('*.dds'),256)))
    if not maps or re.search(r'(?m)^[ \t]*filename\s*=\s*(?!textures[\\/])\S[^\r\n;]*\.dds',source):
     for f,_ in resources(source,asset_catalog(sibling),ini.parent.relative_to(sibling)).values():
      if f.suffix.lower()=='.dds':maps[f]=None
    for f in itertools.islice(maps,512):
     if not re.fullmatch(r'components?-(?:[0125678]|0-2) t=[0-9a-f]{8}(?:\.\d+)?\.dds',f.name,re.I):continue
     safe(f,sibling)
     found.setdefault(key,[]).append(f)
  except (OSError,ValueError):continue
 return found

def override_candidates(source):
 # A hash override must name the same exported component and texture hash.
 # Restrict this check to competing, unnamed sRGB filters on a single draw.
 if 'textureoverridetexture' not in source or 'filtertexture' not in source:return {}
 filters=srgb_filters(source)
 matches={}
 for block in re.findall(r'(?ms)^[ \t]*\[textureoverridetexture\w*\]([^\n]*\n.*?)(?=^[ \t]*\[|\Z)',source):
  ident=re.search(r'(?m)^\s*hash\s*=\s*([0-9a-f]{8})\b',block)
  asset=re.search(r'(?m)^\s*this\s*=\s*(?:ref\s+)?(resource[\w.-]+)',block)
  if ident and asset:matches[asset[1]]=ident[1]
 result={}
 for name,filename in re.findall(r'(?m)^[ \t]*\[(resource[^\]]+)\]\s*filename\s*=\s*([^;\r\n]+)',source):
  leaf=filename.strip().strip('"').replace('\\','/').split('/')[-1]
  asset=re.fullmatch(r'components?-(\d+) t=([0-9a-f]{8})\.dds',leaf)
  if asset and matches.get(name)==asset[2]:
   result.setdefault(asset[1],set()).add(name)
 for comp,body in re.findall(r'(?ms)^[ \t]*\[textureoverridecomponent(\d+)\]([^\n]*\n.*?)(?=^[ \t]*\[|\Z)',source):
  bound=set(re.findall(r'ps-t\[\s*(filtertexture\w+)\s*\]\s*=\s*(?:ref\s+)?resource',body))
  if len(bound & filters)<2:result.pop(comp,None)
 return result

def surface_overrides(p,mesh,source,slots,values,samples=None):
 """Distinguish a base atlas from auxiliary passes using the active UV range.
 Alpha alone is not a transparency test: WWMI also stores material data there.
 """
 candidates=override_candidates(source)
 if not candidates or not (mesh/'TexCoord.buf'):return {}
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
  choices=[name for name in active & candidates.get(comp,set())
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
 source=read(path).lower()
 return component_id(source),bool(override_candidates(source))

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
    name=cached['name']
    if name and re.fullmatch(r'[a-f0-9]{64}(?:-color)?\.png',name) and name.endswith('-color.png')==color:
     image=record.parent/name
     if image.is_file() and image.stat().st_size>8:
      if cached['stamp']!=stamp:dump(record,dict(stamp=stamp,name=name,schema=2))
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
   dump(record,dict(stamp=stamp,name=image.name,schema=2))
  except OSError:pass
 return image

def wuwa_inputs(p):
 docs=[];vals={};stamp=[]
 for f in inis(p):
  if f.stat().st_size>5000000:continue
  safe(f,p);s=read(f).lower()
  stamp.append(str(f.relative_to(p))+str(f.stat().st_mtime_ns))
  for k,v in re.findall(r'(?m)^\s*global\s+(?:persist\s+)?\$(\w+)\s*=\s*(-?\d+(?:\.\d+)?)',s):
   vals.setdefault(k,float(v))
  docs.append((f,s))
 options=list(mesh_options(p,docs,asset_catalog(p)))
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
  if not files:return
  key=hashlib.sha256((key+COLOR_VERSION+repr(sorted(files))).encode()).hexdigest()+'-color'
 root=BASE/'covers/models';root.mkdir(parents=True,exist_ok=True)
 dest=root/(key+'.png')
 # Older image names did not include all local mesh and texture inputs.
 # Never reuse the same PNG after its validated input stamp changed.
 if preview:
  record=preview_record(p,color)
  try:
   previous=json.loads(record.read_text('utf8')) if record.stat().st_size<1024 else {}
   if isinstance(previous,dict) and previous.get('schema')==2 and previous.get('stamp')!=preview:
    dest=root/(hashlib.sha256((key+preview).encode()).hexdigest()+('-color' if color else '')+'.png')
  except (OSError,ValueError,TypeError):pass
 if dest.is_file() and dest.stat().st_size>8:return dest
 with contextlib.ExitStack() as stack:
  for _,mesh,_ in options:
   if mesh.short:mesh.expand_indices(P(stack.enter_context(tempfile.TemporaryDirectory())))
  return render_options(p,color,options,vals,extras if color else {},root,dest,preview)

def ordered_meshes(options):
 # Prefer a complete portrait variant to a slightly larger body-only package.
 def rank(o):
  size,d,s=o
  return size*(1.12 if '[textureoverridecomponent6]' in s or '[textureoverridecomponent7]' in s else 1)
 return sorted(options,key=rank,reverse=True)[:12]

def draw_batches(s,vals,slots,opacity=None):
 body=batches(s,vals,slots,opacity=opacity)
 if not body and vals.get('swapvar')==0 and 'master\\swapvar' in s:
  body=batches(s,dict(vals,swapvar=1),slots,opacity=opacity)
 return body

def render_options(p,color,options,vals,extras,root,dest,preview=None):
 for args in ([],['--parts']):
  for size,d,s in ordered_meshes(options):
   slots={} if color else None
   body=draw_batches(s,vals,slots)
   if not body:continue
   try:
    with tempfile.TemporaryDirectory() as tmp:
     folder=P(tmp)
     cmd=color_inputs(p,d,s,body,folder,slots,vals,extras=extras.get(component_id(s),())) if color else body
     if not cmd:continue
     render_dir,cmd=attach_mesh(p,d,options,vals,cmd,folder,color)
     if isinstance(render_dir,MeshFiles):render_dir=render_dir.stage(folder,color)
     flags=['--color',tmp,'--parts'] if color else args
     res=subprocess.run([str(RENDERER),str(render_dir),*flags],input=cmd.encode(),capture_output=True,timeout=32,creationflags=subprocess.CREATE_NO_WINDOW)
   except (OSError,ValueError,RuntimeError,struct.error,subprocess.TimeoutExpired):continue
   if not res.returncode and res.stdout.startswith(b'\x89PNG'):
    if preview is not None and (not p.is_dir() or preview_stamp(p,color)!=preview):return
    tmp=root/(uuid.uuid4().hex+'.tmp');tmp.write_bytes(res.stdout);os.replace(tmp,dest);return dest
  if color:break


def attach_mesh(p,d,options,vals,cmd,folder,color,parts=None,materials=None,extras=None):
 # Join complementary mesh packages in the same WWMI coordinates.
 import array
 if len(options)<2:return d,cmd
 src=next(s for _,path,s in options if path==d)
 size=(d/'Position.buf').stat().st_size
 if not 120000<=size<=24000000:return d,cmd
 def bounds(path):
  v=array.array('f',(path/'Position.buf').read_bytes())
  return min(v[2::3]),max(v[2::3])
 lo,hi=bounds(d)
 upper=lo>40 and hi>110 and hi-lo>45
 if not upper and (hi-lo<90 or lo>20 or '[textureoverridecomponent5]' in src):return d,cmd
 companions=[];inferred=[]
 for length,path,s in options[:16]:
  if path==d or not 24000<length<min(size*(1.5 if upper else .65),2400000):continue
  if upper:
   # Split exports may pair a jacket/hair mesh with legs, face and eyes.
   low,high=bounds(path)
   named=re.search(r'(?:^|[\\/ _.-])(down|lower|legs|bottom|pants|下身|下半身)(?:$|[\\/ _.-])',str(path.relative_to(p)).lower())
   if -15<low<20 and lo+5<high<hi+12:
    if named or high<lo+35:companions.append((length,path,s))
    elif high>hi-24:
     # Some lower-body packages also contain disconnected eyes/face.
     levels={int(z) for z in array.array('f',(path/'Position.buf').read_bytes())[2::3]}
     if not any(z in levels for z in range(int(hi)-40,int(hi)-30)):
      inferred.append((length,path,s))
   continue
  hair=re.search(r'(?:hair|头发|頭髮|髪|волос|(?:^|[\\/])h[\\/])',str(path.relative_to(p)).lower()+' '+s[:250])
  if any(k in str(path.relative_to(p)).lower() for k in ('freeze','crystal','effect')):continue
  low,high=bounds(path)
  if low<lo+(hi-lo)*.28 or abs(high-hi)>18 or high-low<12:continue
  if hair:companions.append((length,path,s))
  elif low>lo+(hi-lo)*.40 and '[textureoverridecomponent1]' in s and '[textureoverridecomponent2]' not in s:
   inferred.append((length,path,s))
 if not companions and len(inferred)==1:companions=inferred
 for _,path,s in sorted(companions,key=lambda o:-o[0]):
  try:
   local=vals.copy()
   if upper:
    for k,v in re.findall(r'(?m)^\s*global\s+(?:persist\s+)?\$(\w+)\s*=\s*(-?\d+(?:\.\d+)?)',s):local[k]=float(v)
   slots={};body=batches(s,local,slots)
   if not body:continue
   first=max(int(x.split()[2]) for x in cmd.splitlines()) if color else 0
   extra=color_inputs(p,path,s,body,folder,slots,local,first,partial=parts is not None,
                      extras=(extras or {}).get(component_id(s),()),materials=materials) if color else body
   if not extra:continue
   base=(d/'Index.buf').stat().st_size
   if base+(path/'Index.buf').stat().st_size>48000000:continue
   idx=array.array('I',(path/'Index.buf').read_bytes())
   if max(idx)*12>=(path/'Position.buf').stat().st_size:continue
   add=array.array('I',(i+size//12 for i in idx))
   (folder/'Index.buf').write_bytes((d/'Index.buf').read_bytes()+add.tobytes())
   for name in (['Position.buf','TexCoord.buf'] if color else ['Position.buf']):
    (folder/name).write_bytes((d/name).read_bytes()+(path/name).read_bytes())
   lines=[str(int(line.split(' ',1)[0])+base//4)+' '+line.split(' ',1)[1] for line in extra.splitlines()]
   if parts is not None:
    for key,(component,_) in slots.items():
     offset,count=map(int,key.split())
     parts[offset+base//4,count]=component
   return folder,cmd+'\n'+'\n'.join(lines)
  except (ValueError,OSError,struct.error):continue
 return d,cmd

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
 minimum=4 if path.stem.lower().endswith('_d') else 256
 if not all(minimum<=x<=8192 and x%4==0 for x in (height,width)):return
 if h[84:88]!=b'DX10':return
 code=struct.unpack_from('<I',h,128)[0]
 if explicit and code in (98,77,71):code+=1
 if code not in (99,78,72):return
 return width,height,{99:7,78:3,72:1}[code]

def decode_map(path,record,side=512,rgba=False):
 width,height,n=record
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
 from PySide6.QtGui import QImage
 image=core.new('RGBA',(w,h));region=(0,0,w,h)
 decoder=core.bcn_decoder('RGBA',n,'BC'+str(n));decoder.setimage(image,region)
 if decoder.decode(bytes(payload))!=(-1,0):return
 encoder=core.raw_encoder('RGBA','RGBA' if rgba else 'RGB');encoder.setimage(image,region)
 channels=4 if rgba else 3
 rgb=encoder.encode(w*h*channels)[2]
 if len(rgb)!=w*h*channels:return
 if not rgba:
  source=QImage(rgb,w,h,w*3,QImage.Format_RGB888)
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

def color_inputs(p,d,s,body,folder,slots,vals=None,first=0,extras=(),partial=False,materials=None):
 vals=vals or {}
 tex=d/'TexCoord.buf'
 if not tex:return
 safe(tex,p)
 if tex.stat().st_size*3!=(d/'Position.buf').stat().st_size*4:return
 # Effect shaders can redraw the face/body with their own index buffer
 # starting at zero. They must not overwrite the base material assignments.
 if any(comp is not None for comp,_ in slots.values()):
  slots={k:v for k,v in slots.items() if v[0] is not None}
  body='\n'.join(slots)
 if len(slots)>4096:return
 ranges={} if isinstance(d,MeshFiles) and override_candidates(s) else None
 samples=geometry_samples(d,slots,ranges)
 if ranges:
  for command,name in surface_overrides(p,d,s,slots,vals,ranges).items():
   comp,bindings=slots[command]
   slots[command]=comp,dict(bindings,diffuse=name)
 heights=[z for points in samples.values() for z,_ in points]
 if not heights:return
 top=max(heights);height=top-min(heights)
 candidates={};records={};types={};maps={};choices={}
 # Keep full paths as keys. Different materials can both be named Base.dds.
 refs=d.refs if isinstance(d,MeshFiles) else {k:v[0] for k,v in resources(s,asset_catalog(p),d.parent.relative_to(p)).items()}
 # A runtime shader check may hide the bind during a static preview.
 # A unique diffuse reference in that same section is still usable.
 section_maps={}
 for m in re.finditer(r'(?m)^\s*\[textureoverridecomponent(\d+)\]([^\[]*)',s):
  names={refs.get(x) for x in re.findall(r'(?m)^\s*ps-t3\s*=\s*(?:ref\s+)?(resource[\w.-]+)',m[2])}
  section_maps.setdefault(m[1],set()).update(names-{None})
 explicit={refs.get(name) for _,bindings in slots.values() for slot,name in bindings.items()
           if slot=='diffuse' or slot.startswith('filter')}
 used={refs.get(k) for _,bindings in slots.values() for k in bindings.values()}
 for names in section_maps.values():used.update(names)
 paths={};alternate={};fallback={};unlabelled=[];aliases={};body_maps=[]
 for key,f in refs.items():aliases.setdefault(f,[]).append(key)
 # Some authors use TextureOverride/this instead of a ps-t binding.
 overrides=set(re.findall(r'(?m)^\s*this\s*=\s*(?:ref\s+)?(resource[\w.-]+)',s))
 replacements={refs[n] for n in overrides if n in refs}
 active_refs=set()
 if overrides:batches(s,vals,active_refs=active_refs)
 preferred={refs[n] for n in active_refs if n in refs}
 order={f:i for i,f in enumerate(aliases)}
 def preference(f):return (f in replacements and f not in preferred,order.get(f,len(order)),f.name.lower())
 for f in texture_files(d,p):
  label=material_hint(f,aliases.get(f,()))
  simple=re.fullmatch(r'(face|eyes?|iris|hair|ha|hb|f|e)(?:_?d)?(\d*)',label)
  role=None
  if simple and (len(simple[1])>2 or f in replacements):
   role={'f':'face','eyes':'eye','iris':'eye','e':'eye','ha':'0','hb':'1','hair':'0'}.get(simple[1],simple[1])
  named=re.fullmatch(r'c(\d+)_diffusemap(.*)',label)
  m=re.fullmatch(r'(?:[a-z]-?)?components?-(\d+(?:-\d+)*)\s+t=([a-f0-9]{8})(.*)',label)
  diffuse=label in ('diffuse','diffusemap','body_diffuse','basecolor','albedo') and f not in used and f not in replacements
  if not named and not m and not diffuse and not role and f not in used and f not in replacements:continue
  desc=dds_record(f,p,f in explicit or diffuse or bool(named))
  if not desc:continue
  paths[f]=f;records[f]=desc
  if role:alternate.setdefault(role,[]).append(f)
  if diffuse:body_maps.append(f)
  if not (role or named or m) and (diffuse or f in replacements):unlabelled.append(f)
  if named:
   suffix=named[2].lower()
   if 'wet' in suffix and not vals.get('wet'):continue
   if ('white' in suffix and vals.get('color')==0) or ('black' in suffix and vals.get('color')==1):continue
   for i in named[1]:candidates.setdefault(i,[]).append((f,1,False))
  if m:
   comps=m[1].split('-')
   for i in comps:candidates.setdefault(i,[]).append((f,len(comps),bool(m[3])))
 own_names={f.name.lower() for f in paths}
 for f in extras:
  if f.name.lower() in own_names:continue
  try:
   desc=dds_record(f,WU)
   if not desc:continue
   records[f]=desc
   for c in f.stem.split(' ')[0].split('-')[1:]:fallback.setdefault(c,[]).append(f)
  except (OSError,ValueError):continue
 def classify(f):
  if f not in types:
   if len(types)>=192:return 'invalid',None
   rgb=decode_map(f,records[f],64)
   types[f]=classify_map(rgb),rgb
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
 # A hash-only override can omit component numbers entirely. Use shape,
 # UV coverage and the atlas type as a last resort for these exports.
 if len(body_maps)==1:
  for c in samples:
   if c not in ('0','1','2') and roles[c]!='eye':candidates.setdefault(c,[]).append((body_maps[0],1,False))
 if not candidates and unlabelled and not any(b.get('diffuse') in refs for _,b in slots.values()):
  unlabelled.sort(key=preference)
  if preferred.intersection(unlabelled):
   unlabelled=[f for f in unlabelled if f not in replacements or f in preferred]
  for c,pts in samples.items():
   if not pts:continue
   z=[a for a,_ in pts];extent=max(z)-min(z)
   if height>60 and min(z)>top-height*.33:
    if 9<extent<19 and any(classify(f)[0]=='face' for f in unlabelled[:32]) and c=='0' and roles.get('2')!='face':
     roles[c]='face'
   if 1.4<extent<4.2 and len(pts)>=120 and min(z)>90 and max(j//192 for _,j in pts)-min(j//192 for _,j in pts)>48:
    roles[c]='eye'
   for f in unlabelled[:64]:
    kind,rgb=classify(f)
    if kind=='invalid':continue
    if roles[c] in ('face','eye'):
     if kind==('face' if roles[c]=='face' else 'iris'):candidates.setdefault(c,[]).append((f,1,False))
    elif kind=='base' and (records[f][0]>=1024 or len(unlabelled)==1):
     candidates.setdefault(c,[]).append((f,1,False))
  # With hash-only overrides the component number may be lost. Group
  # near-identical recolours before matching equally many large pieces in
  # export order. Do not assign accessories or guess across different sizes.
  pieces=[c for c,a in samples.items() if c and c.isdigit() and roles[c] not in ('face','eye')
          and a and max(z for z,_ in a)-min(z for z,_ in a)>24 and c in candidates]
  if 2<=len(pieces)<=8 and not any(b.get('3') in refs for _,b in slots.values()):
   atlas=[];signatures=[]
   for f,_,_ in candidates[pieces[0]]:
    if records[f][0]<2048:continue
    rgb=classify(f)[1]
    if not rgb:continue
    sig=rgb[::17]
    if any(sum(abs(a-b) for a,b in zip(sig,other))<len(sig)*7 for other in signatures):continue
    atlas.append(f);signatures.append(sig)
    if len(atlas)>len(pieces):break
   if len(atlas)==len(pieces) and len({records[f][:2] for f in atlas})==1:
    for c,f in zip(sorted(pieces,key=int),atlas):
     candidates[c]=[(x,n,x!=f) for x,n,_ in candidates[c]]
 def choose(comp):
  points=samples.get(comp)
  if not points:return None
  role=roles[comp]
  for f in sorted(alternate.get(role,()),key=preference):
   kind,_=classify(f)
   if kind!='invalid' and (role!='face' or kind=='face'):return f
  head=min(z for z,_ in points)>top-height*.28 and height>60
  best=-100;choice=None;shared_hair=None;has_iris=False
  for f,shared,variant in candidates.get(comp,[]):
   if shared>3 and not head and records[f][0]<2048:continue
   kind,rgb=classify(f)
   if kind=='invalid':continue
   if kind=='iris' and role not in ('eye',None):
    has_iris=True
    continue
   if role=='face' and kind!='face' and shared>1:continue
   if role in ('0','1') and shared>3:
    if kind=='base' and records[f][0]>=2048 and shared_hair is None and not variant:
     shared_hair=f
    continue
   face=kind=='face' and head and (comp=='2' or shared==1)
   if shared>3 and not face and (records[f][0]<2048 or head):continue
   # Compare the occupied UVs to the background of each candidate.
   blank=sum(max(rgb[j:j+3])<10 for _,j in points)/len(points)
   if blank>.78:continue
   score=30*face-5*(shared>3)+min(records[f][:2]).bit_length()-1.15*(shared>1)-variant-blank*10
   if role=='eye':
    # Iris atlases have a luminous lower arc and dark surround. Prefer
    # them over flat gray masks exported for the same draw.
    arc=sum(sum(rgb[j:j+3]) for j in (3*(y*64+x) for x in (20,28,36,44) for y in (40,44,48)))/36
    edge=sum(sum(rgb[j:j+3]) for j in (3*(y*64+x) for x in (3,60) for y in (12,24,36)))/18
    score+=max(-5,min(9,(arc-edge)/13))+15*(kind=='iris')
   if comp in ('0','1') and shared<=2 and kind!='face':
    if records[f][0]>=1024 and records[f][1]>=1024:score+=1
   if kind=='face' and not face and shared>1:score-=10
   if score>best:best=score;choice=f
  if role and (choice is None or role in ('0','1') and all(n>1 for _,n,_ in candidates.get(comp,()))):
   for f in sorted(fallback.get(comp,())):
    kind,rgb=classify(f)
    if kind=='invalid' or (kind=='face')!=(role=='face') or (kind=='iris' and role!='eye'):continue
    if role!='face' and f.stem.split(' ')[0].count('-')>1:continue
    if sum(max(rgb[j:j+3])<10 for _,j in points)<.72*len(points):return f
  return choice or (shared_hair if has_iris else None)
 count=total=0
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
  num=int(command.split()[1]);total+=num
  comp,bindings=slots[command];path=None
  filtered=[slot for slot in bindings if slot.startswith('filter')]
  filtered.reverse()
  filtered.sort(key=lambda slot:filter_size(bindings[slot]),reverse=True)
  # A newer explicit diffuse assignment wins over stale bindings. For
  # consecutive unnamed sRGB filters, prefer the largest usable map.
  explicit_slots=[slot for slot in reversed(bindings) if slot in ('3','diffuse')]
  latest=next((slot for slot in reversed(bindings) if slot in ('3','diffuse') or slot.startswith('filter')),None)
  order=filtered+explicit_slots if latest in filtered else explicit_slots+filtered
  for slot in [*order,'9','1','0','2']:
   f=paths.get(refs.get(bindings.get(slot)))
   if f and classify(f)[0]!='invalid' and not (classify(f)[0]=='iris' and roles.get(comp) in ('0','1','face')):
    path=f;break
  if not path and comp not in candidates:
   options=[paths[n] for n in section_maps.get(comp,()) if n in paths]
   if len(options)==1 and classify(options[0])[0]!='invalid':path=options[0]
  if not path:
   if comp not in choices:choices[comp]=choose(comp)
   path=choices[comp]
  if path and path not in maps and first+len(maps)<192:
   idx=first+len(maps)+1
   if materials is not None:
    materials[idx]=(path,records[path],roles.get(comp))
    maps[path]=idx
   else:
    side=min(1<<(max(records[path][:2])-1).bit_length(),2048 if max(records[path][:2])>=4096 and len(maps)<6 else 1024 if len(maps)<16 else 512 if len(maps)<96 else 256)
    if write_material(folder,idx,decode_map(path,records[path],side,True),True):maps[path]=idx
  idx=maps.get(path,0)
  if idx:count+=num
  elif (not partial or materials is not None) and roles.get(comp) in ('face','eye'):
   role=roles[comp]
   if role not in maps and first+len(maps)<192:
    idx=first+len(maps)+1
    if materials is not None:
     materials[idx]=(None,None,role)
     maps[role]=idx
    elif write_material(folder,idx,neutral_material(role)):maps[role]=idx
   idx=maps.get(role,0)
  # A textureless transparent lens sits directly over the iris. Require
  # both an eyewear declaration and matching geometry to avoid hiding masks.
  lens=False
  if not idx and comp in ('6','7','8','9') and re.search(r'glasses|eyewear|眼镜|眼鏡|очки',p.name+' '+s[:2048],re.I):
   zs=[z for z,_ in samples.get(comp,())]
   eyes=[z for c,a in samples.items() if roles[c]=='eye' for z,_ in a]
   lens=bool(zs and eyes and 2<max(zs)-min(zs)<6 and abs(max(zs)+min(zs)-max(eyes)-min(eyes))<3)
  cmds[command]=command+' '+str(idx)+(' lens' if lens else '')
 if partial or count>=total*.60:return '\n'.join(cmds[k] for k in ordered)
