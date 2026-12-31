from language import tr_msg
import spf
from pathlib import Path as P
import re, json, os, shutil, time, uuid, subprocess, ctypes, stat, zipfile, tempfile, contextlib, threading
import psutil
import sys
BASE=P(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
if BASE.name=='src':BASE=BASE.parent
def prefs():return json.loads((BASE/'user.json').read_text('utf8')) if (BASE/'user.json').exists() else {}

WU=P(prefs().get('wu',str(BASE/'Mods/WuWa')))
XX=BASE/'Engines/XXMI'
AUR=BASE/'Engines/Aurora/Aurora.exe'
SANDBOX=(BASE/'isolated-test.flag').is_file()
CFG=BASE/'test-aurora.json' if SANDBOX else P(os.environ['APPDATA'])/'Aurora/UserData/config.json'
GAME=['Wuthering Waves','Silver Palace']
SP=P(prefs().get('sp',str(BASE/'Mods/SilverPalace')))
def gamepaths():
 global WIN,SIL,SPLINK
 data=prefs()
 SIL=P(data.get('silverPath') or BASE/'unconfigured/silver')
 SPLINK=SIL/'SilverPalace/Content/Paks/AuroraMods'
 WIN=P(data.get('wuPath') or BASE/'unconfigured/wuwa')/'Client/Binaries/Win64'
gamepaths()
def dump(path,d):
 path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_name(uuid.uuid4().hex+'.tmp')
 tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
 os.replace(tmp,path)
def read(p):
 b=p.read_bytes()
 for codec in ('utf-8-sig','gb18030','cp1251'):
  try:return b.decode(codec)
  except UnicodeError:pass
 return b.decode('utf8','replace')
def clean(p):return re.sub(r'^DISABLED[_ ]?','',p.name,flags=re.I)
def active(p):return not p.name.upper().startswith('DISABLED') if p.is_dir() else not p.name.lower().endswith('.disabled')
def safe(p,root):
 if not p.is_relative_to(root) or '..' in p.parts or p.resolve()!=p or not p.exists(): raise ValueError(tr_msg('Путь вне библиотеки или недоступен: ')+str(p))
 for a in [p,*p.parents]:
  if a.lstat().st_file_attributes&1024:raise ValueError(tr_msg('Ссылка в пути: ')+str(a))
  if a==root:break
def dirs(p):
 return sorted([i for i in p.iterdir() if i.is_dir() and not i.name.startswith('.') and not i.lstat().st_file_attributes&1024],key=lambda i:clean(i).lower()) if p.is_dir() else []
def title(p):
 if p.is_file():
  if p.is_relative_to(SP):
   config=spf_config(p)
   if config and (name:=spf.title(config)):return name
  for ancestor in [p.parent,p.parent.parent]:
   meta=ancestor/'mod.json'
   if ancestor!=SP and ancestor.is_relative_to(SP) and meta.is_file() and meta.stat().st_size<200000 and meta.resolve()==meta:
    try:
     data=json.loads(read(meta));name=data.get('name') or data.get('Name')
     if name:return str(name) if len(list(p.parent.glob('*.pak*')))==1 else str(name)+', '+p.name.split('.pak')[0]
    except (ValueError,AttributeError):pass
  return re.sub(r'(_P)?\.pak(\.disabled)?$','',p.name,flags=re.I)
 return clean(p)
def mod_dir(d):
 if (d/'.lethargia-mod').is_file():return True
 if (d/'.lethargia-group').is_file():return False
 with os.scandir(d) as files:
  return any(x.name.lower().endswith('.ini') and x.name.lower()!='desktop.ini' and not x.name.upper().startswith('DISABLED') and x.is_file(follow_symlinks=False) for x in files)

def wu_groups():
 # Only descend through containers. Assets below a mod belong to that mod.
 groups=[];loose=[]
 def visit(folder):
  children=dirs(folder)
  explicit=(folder/'.lethargia-group').is_file()
  items=[]
  for d in children:
   if mod_dir(d) or ((explicit or not active(d)) and next(inis(d),None)):
    if folder==WU:loose.append((clean(d),WU,[d]))
    else:items.append(d)
   elif active(d):visit(d)
  if folder!=WU and (items or explicit or (not children and not any(folder.iterdir()))):
   groups.append((' / '.join(folder.relative_to(WU).parts),folder,items))
 visit(WU)
 return sorted(groups,key=lambda g:g[0].casefold())+loose
def character_folder(d):
 return d!=WU and d.is_relative_to(WU) and d.is_dir() and ((d/'.lethargia-group').is_file() or any(g==d for _,g,_ in wu_groups()))
def silver_packages(folder):
 packages=[];configs=[]
 for root,dirs_,files in os.walk(folder):
  d=P(root)
  dirs_[:]=[name for name in dirs_ if not name.startswith('.') and name.lower()!='_spf' and not (d/name).lstat().st_file_attributes&1024]
  for name in files:
   item=d/name
   if not item.is_file() or item.lstat().st_file_attributes&1024 or item.resolve()!=item:continue
   if name.lower().endswith(('.pak','.pak.disabled')):packages.append(item)
   elif spf.manifest(item) and spf.read(item):configs.append(item)
 attached={spf_config(p,packages) for p in packages} if configs else set()
 return sorted(packages+[f for f in configs if f not in attached])

def spf_config(p,packages=None):
 if spf.manifest(p):return p
 if not p.name.lower().endswith(('.pak','.pak.disabled')):return None
 base=p.name[:-9] if not active(p) else p.name
 base=base[:-4]
 for folder in (p.parent,p.parent.parent):
  if not folder.is_relative_to(SP):break
  if folder!=p.parent and not (folder/'.lethargia-mod').is_file():break
  for name in (base+'.spf','mod'):
   for suffix in ('.ini','.ini.disabled'):
    if folder==SP and name=='mod':continue
    f=folder/(name+suffix)
    if not f.is_file() or f.resolve()!=f or not spf.read(f):continue
    if name=='mod' or folder!=p.parent:
     # A parent declaration cannot be assigned to multiple packages.
     candidates=packages if packages is not None else folder.rglob('*')
     owners=[q for q in candidates if q.is_relative_to(folder) and q.name.lower().endswith(('.pak','.pak.disabled'))]
     if name!='mod':
      owners=[q for q in owners if q.parent==folder or q.parent.parent==folder]
      owners=[q for q in owners if q.name.lower().removesuffix('.disabled')==base.lower()+'.pak']
     if len(owners)!=1:continue
    return f
 return None

def scan(game=0):
 if game:
  mods=silver_packages(SP) if SP.exists() else []
  groups={}
  for d in dirs(SP):
   if d.name.lower()=='_spf':continue
   explicit=(d/'.lethargia-group').is_file()
   standalone=(d/'.lethargia-mod').is_file() or (d/'mod.json').is_file() or any(p.parent==d for p in mods)
   if explicit or not standalone:groups[d]=[]
  other=[]
  for p in mods:
   groups.get(SP/p.relative_to(SP).parts[0],other).append(p)
  return [(d.name,d,items) for d,items in groups.items()]+([(tr_msg('Общие'),SP,other)] if other else [])
 return wu_groups()
def pictures(p):
 if not p.is_dir():p=p.parent
 found=[]
 for folder,subs,files in os.walk(p):
  d=P(folder)
  subs[:]=[v for v in subs if len(d.relative_to(p).parts)<4 and not re.search('texture|buffer|shader|meshes|^gui$|^ui$',v,re.I) and not (d/v).lstat().st_file_attributes&1024]
  for name in files:
   a=d/name
   if a.suffix.lower() not in ('.jpg','.png','.jpeg','.webp','.bmp','.gif','.avif') or re.search('normal|light|material|diffuse|mask|ps-t|specular|texcoord|button_',name,re.I):continue
   if a.lstat().st_file_attributes&1024 or a.stat().st_size>24000000:continue
   score=next((i for i,x in enumerate(('preview','jasm_cover','cover','icon','screenshot','picture')) if x in name.lower()),6)
   if score<6 or d==p or d.name.lower() in ('preview','previews','picture','pictures','screenshots','images','gallery','covers','photo','展示','预览'):found.append((score,len(a.parts),a))
 return [v[-1] for v in sorted(found)[:40]]
def picture(p,group):
 return next(iter(pictures(p)),None)
# Observed object IDs are hints for artwork only, never installation targets.
PORTRAITS={
 'Aemeath':[282999],'Anna':[270546],'Augusta':[252186],'Camellya':[170961],'Cantarella':[216714],
 'Carlotta':[174510,44169],'Cartethyia':[211575],'Chisa':[287358],'Ciaccona':[250749],
 'Danjin':[120393],'Denia':[301620],'Evelyn':[114942],'Fleurdelys':[255876],
 'Hiyuki':[347325],'Hsin':[355443,306723],'Iuno':[297990],'Jinhsi':[241500,169449],
 'Lily':[273786],'Lucilla':[264861],'Lucy':[162915],'Lupa':[221175],'Lynae':[310422],
 'Mornye':[273777],'Phoebe':[196860],'Phrolova':[254601],'Qingxiao':[296013],
 'Suisui':[276291],'Yinlin':[197598],'Zani':[117876],'Zhezhi':[260355],'Changli':[278643,286611]}
ID_NAME={id_:name for name,ids in PORTRAITS.items() for id_ in ids}
def group_token(g):
 return str(g[1]/g[0]) if g[1] in (WU,SP) else str(g[1])
def guess_portrait(g):
 name,d,items=g
 if d==SP or d.is_relative_to(SP):return None
 byname=next((x for x in PORTRAITS if re.search(r'(?i)(?<![a-z])'+x+r'(?![a-z])',name)),None)
 if byname:return byname
 matches=set()
 for p in items:
  for f in inis(p):
   if f.parent.name=='LethargiaPanel':continue
   try:
    with f.open('rb') as handle:part=handle.read(98304)
   except OSError:continue
   for id_ in re.findall(rb'(?im)^[ \t]*global[ \t]+\$object_guid\s*=\s*(\d{1,9})\b',part):
    if int(id_) in ID_NAME:matches.add(ID_NAME[int(id_)])
   if len(matches)>1:return None
 return next(iter(matches),None)
def portrait_name(name):
 # Category names become filenames. Only accept simple single-component names.
 return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9 _.'-]{0,62}",name) and name==name.strip()
             and not name.endswith('.') and not os.path.isreserved(name+'.png'))

def portrait_shape(width,height):
 return width>0 and height>0 and max(width,height)<=1.4*min(width,height)

SP_CACHE=BASE/'Browser/sp-portraits'
def silver_catalog():
 f=SP_CACHE/'categories.json'
 try:return json.loads(read(f)) if f.is_file() else {}
 except (ValueError,OSError):return {}
def silver_name(g,catalog):
 name,d,items=g
 def find(text):
  return {key for key in catalog if re.search(r'(?<![a-z])'+r'[\W_]*'.join(map(re.escape,key.split()))+r'(?![a-z])',text,re.I)}
 matches=find(name)
 if not matches:
  for p in items:
   matches.update(find(p.name+' '+title(p)))
   if not matches:
    toc=(p.with_suffix('') if p.name.lower().endswith('.disabled') else p).with_suffix('.utoc')
    if toc.is_file() and toc.resolve()==toc and toc.stat().st_size<=2000000:
     with toc.open('rb') as f:
      names=re.findall(rb'SK_([a-zA-Z0-9_]{2,96})\.uasset',f.read(2000000))
     for entry in names[:64]:matches.update(find(entry.decode('ascii').replace('Default_','_')))
   if len(matches)>1:return
 return next(iter(matches)) if len(matches)==1 else None
def portrait(g):
 name,d,items=g
 data=prefs()
 custom=data.get('folderIcons',{}).get(group_token(g),'')
 options=[BASE/'covers/icons'/custom] if custom and P(custom).name==custom else []
 if d==WU and items:d=items[0]
 options+=[d/'icon.png',d/'icon.webp',d/'portrait.png',d/'portrait.webp']
 for a in options:
  if a.is_file() and a.resolve()==a:return a
 if d.is_relative_to(SP):
  catalog=silver_catalog()
  category=silver_name(g,catalog)
  if category and str(catalog[category][0]).isdigit():
   icon=SP_CACHE/(str(catalog[category][0])+'.png')
   if icon.is_file() and icon.resolve()==icon:return icon
  return picture(items[0],d) if items else None
 guess=guess_portrait(g)
 if not guess and portrait_name(name):
  guess=name
 if guess:
  for a in [BASE/'portraits'/(guess+'.png'),BASE/'Browser/portraits'/(guess+'.png')]:
   if a.is_file() and a.resolve()==a:return a
 # Mod screenshots belong on cards. A folder with no confirmed artwork
 # uses the neutral initials already drawn by the tile and list widgets.
 return None

def inis(p):
 if not p.is_dir():return
 for a,subs,fs in os.walk(p):
  subs[:]=[d for d in subs if not d.upper().startswith('DISABLED') and not (P(a)/d).lstat().st_file_attributes&1024]
  for f in sorted(fs):
   q=P(a)/f
   if f.lower().endswith('.ini') and f.lower()!='desktop.ini' and not f.upper().startswith('DISABLED') and not q.lstat().st_file_attributes&1024 and q.stat().st_size<15_000_000:yield q
LABEL={'cuffs':tr_msg('Мех на рукавах'),'ear':tr_msg('Уши'),'cloth':tr_msg('Одежда'),'shoe':tr_msg('Обувь'),'leg':tr_msg('Ноги'),'hand':tr_msg('Руки'),'head':tr_msg('Голова'),'face':tr_msg('Лицо'),'cloak':tr_msg('Плащ'),'neck':tr_msg('Шея'),'haircolor':tr_msg('Цвет волос'),'bracelet':tr_msg('Браслет'),'help':tr_msg('Подсказка'),'shoes':tr_msg('Обувь'),'xiezi':tr_msg('Обувь'),'siwa':tr_msg('Чулки'),'glasses':tr_msg('Очки'),'toushi':tr_msg('Головной убор'),'hair':tr_msg('Волосы'),'hat':tr_msg('Шляпа'),'dress':tr_msg('Платье'),'stockings':tr_msg('Чулки'),'skirt':tr_msg('Юбка'),'mask':tr_msg('Маска'),'qunbai':tr_msg('Подол'),'bozi':tr_msg('Шея'),'jiaohuan':tr_msg('Смена варианта'),'ears':tr_msg('Ушки')}

_SP_KEY=r'(?:(?:ctrl|control|shift|alt)\s*\+\s*){0,3}(?:[/\\;.,\[\]]|[0-9]\s*[-–—]\s*[0-9]|F(?:[1-9]|1[0-9]|2[0-4])|Num(?:pad)?\s*[0-9]|[A-Z0-9]|Tab|Space|Home|End|Insert|Delete|Backspace|Enter|Up|Down|Left|Right|Esc|Mouse[1-5])'
def silver_keys(p, deferred=None):
 keys=[];seen=set()
 base=p.with_suffix('') if p.name.lower().endswith('.disabled') else p
 def add(key,action,source,example,panel=False):
  if not isinstance(key,str) or not isinstance(action,str):return
  key=key.strip()
  if key.startswith('[') and key.endswith(']') and len(key)>2:key=key[1:-1].strip()
  action=action.strip(' *#-:[]\t')
  if not action or len(action)>72 or not re.search(r'[^\W\d_]',action):return
  if not panel:
   if not re.fullmatch(_SP_KEY,key,re.I):return
   key=re.sub(r'\s*[-–—]\s*','–',key.upper())
   key=re.sub(r'\s*\+\s*',' + ',key)
  token=(key.casefold(),action.casefold())
  if token in seen or len(keys)>=64:return
  seen.add(token)
  keys.append((0 if panel else 2,key,action,source.name,str(example)[:320]))
 def binding(source,text):
  add('Map Button', tr_msg('Назначить клавишу меню в игре'),source,text,True)
 def parse(text,source,explicit=False):
  if not isinstance(text,str):return
  if re.search(r'(?i)\bMap Button\s*\[\s*None\s*\]',text):binding(source,text)
  for raw in text.splitlines()[:1000]:
   if len(raw)>2048:continue
   line=raw.strip(' *#•\t-')
   menu_key=r'''["'\x60\[]?('''+_SP_KEY+r'''|\x60)["'\x60\]]?'''
   hint=re.search(r'(?i)\bpress\s+'+menu_key+r'(?:\s*(?:\(\s*or\s+|or\s+)'+menu_key+r'\s*\)?)?\s+to\s+(?:open|toggle|show|close)\b.{0,32}\b(?:menu|panel|wardrobe)\b',line)
   if hint:
    for key in hint.groups():
     if key:add(key.upper(),tr_msg('Панель мода'),source,raw,True)
    continue
   key_line=re.fullmatch(r'''(?i)(?:hotkey|key|toggle key)\s*[:=]?\s*["'\x60]?('''+_SP_KEY+r''')["'\x60]?''',line)
   if key_line:
    add(key_line[1], tr_msg('Клавиша мода'),source,raw);continue
   for m in re.finditer(r'(?i)(?:^|[,;.!]\s*)(?:and\s+)?([^.,;!?()\[\]]{1,72}?)\s*[\[(]('+_SP_KEY+r')[\])]',line):
    if explicit or m[2].isupper() or m[2][0].isdigit():add(m[2],m[1],source,raw)
   m=re.fullmatch(r'(?i)(?:press\s+)?\[?('+_SP_KEY+r')\]?\s*(?::|=|[-–—]|\s+to\s+)\s*(.{1,72})',line)
   if m:
    if explicit or not line[0].isdigit() or re.search(r'(?i)toggle|switch|change|show|hide',line):add(m[1],m[2],source,raw)
    continue
   m=re.fullmatch(r'(?i)(.{1,72}?)\s*[:=]\s*\[?('+_SP_KEY+r')\]?',line)
   if m and (explicit or m[2].isupper()):add(m[2],m[1],source,raw)
 def structured(obj,f):
  if isinstance(obj,dict):
   fields={k.lower():v for k,v in obj.items()}
   if 'key' in fields and ('action' in fields or 'name' in fields):
    add(fields['key'],fields.get('action') or fields.get('name'),f,obj)
   else:
    for k,v in obj.items():
     if re.fullmatch(_SP_KEY,k,re.I):add(k,v,f,obj)
     else:add(v,k,f,obj)
  elif isinstance(obj,str):parse(obj,f,True)
 try:
  safe(p,SP)
  config=spf_config(p)
  if config:
   keys.extend(spf.controls(config))
   settings=SP/'_SPF'/'spf.ini'
   if settings.is_file() and settings.resolve()==settings:keys.extend(spf.global_keys(settings))
   if spf.manifest(p):return sorted(keys,key=lambda k:k[0])
  for d in (p.parent,p.parent.parent):
   if d==SP or not d.is_relative_to(SP) or (d/'.lethargia-group').exists():break
   if d!=p.parent and not (d/'.lethargia-mod').is_file():break
   for name in ['mod.json','hotkeys.json','keybinds.json','readme.txt','readme.md','hotkeys.txt','controls.txt','keybinds.ini','hotkeys.ini']:
    f=d/name
    if not f.is_file() or f.resolve()!=f or f.stat().st_size>200000:continue
    if f.suffix!='.json':
     parse(read(f),f,not name.startswith('readme'));continue
    try:data=json.loads(read(f))
    except (ValueError,RecursionError):continue
    if name!='mod.json':structured(data,f)
    if not isinstance(data,dict):continue
    for field,obj in data.items():
     if field.lower() in ('description','instructions'):parse(obj,f)
     if field.lower() in ('hotkeys','keys','keybinds','bindings','controls','shortcuts','toggles'):
      for entry in (obj if isinstance(obj,list) else [obj])[:128]:structured(entry,f)
   if (d/'.lethargia-mod').is_file():break
  if not any(k[0]==0 and not k[4].startswith('SPF ·') for k in keys):
   f=base.with_suffix('.ucas')
   if f.is_file() and f.resolve()==f:
    toc=f.with_suffix('.utoc')
    stamp=f.stat().st_mtime_ns
    tocstamp=toc.stat().st_mtime_ns if toc.is_file() and toc.resolve()==toc else 0
    custom,found=_cached_input(f,stamp,tocstamp,deferred)
    if custom:binding(f,'Map Button [ None ]')
    else:
     for key,is_menu in found:
      if is_menu:
       keys[:]=[row for row in keys if row[1]!=key or row[0]==0 or row[4].startswith('SPF ·')]
      if not any(row[1]==key for row in keys):
       action=tr_msg('Панель мода') if is_menu else tr_msg('Клавиша мода')
       add(key,action,f,'Blueprint / InputKey',is_menu)
 except OSError:pass
 return sorted(keys,key=lambda k:k[0])

from functools import lru_cache
import struct
def silver_names(b):
 # Zen name batch: version marker, hashes, big-endian lengths, string data.
 pos=b.find(b'\x00\x00\x64\xc1\x00\x00\x00\x00',8,65536)
 if pos<8:return [],0
 count,length=struct.unpack_from('<II',b,pos-8)
 a=pos+8+8*count;start=a+2*count
 if not 1<=count<=30000 or start+length>len(b):return [],0
 table=[];cur=start
 for size, in struct.iter_unpack('>H',b[a:start]):
  end=cur+(size&32767)*(2 if size&32768 else 1)
  if end>start+length:return [],0
  table.append(b[cur:end].decode('ascii','ignore'));cur=end
 if cur!=start+length:return [],0
 return table,cur

def input_record(f,stamp,tocstamp):
 import hashlib
 key=hashlib.sha256(repr(('input1',str(f),f.stat().st_size,stamp,tocstamp)).encode()).hexdigest()
 return BASE/'covers/models'/(key+'.keys')

def read_input(record):
 if record.is_file() and record.stat().st_size<16384:
  custom,found=json.loads(record.read_text('utf8'))
  if isinstance(custom,bool) and isinstance(found,list) and all(isinstance(row,list) and len(row)==2 and isinstance(row[0],str) and isinstance(row[1],bool) for row in found):
   return custom,found

def _cached_input(f,stamp,tocstamp,deferred):
 record=input_record(f,stamp,tocstamp)
 try:
  cached=read_input(record)
  if cached:return cached
 except (OSError,ValueError,TypeError):pass
 if deferred is not None:
  deferred.append(f)
  return False,[]
 result=_silver_input(f,stamp,tocstamp)
 try:dump(record,result)
 except OSError:pass
 return result

@lru_cache(maxsize=256)
def _silver_input(f,stamp,tocstamp):
 # Only look at uncompressed IoStore export bundles, never texture/bulk chunks.
 toc=f.with_suffix('.utoc')
 names={'Slash':'/','Backslash':'\\','Period':'.','Comma':',','Semicolon':';','LeftBracket':'[','RightBracket':']','SpaceBar':'Space','Tab':'Tab','Home':'Home','Insert':'Insert','End':'End'}
 names.update({k:str(i) for i,k in enumerate('Zero One Two Three Four Five Six Seven Eight Nine'.split())})
 bindings=[];custom=False
 def scan_block(b):
  nonlocal custom
  if re.search(rb'Map Button\s*\[\s*None\s*\]',b) or 'Map Button [ None ]'.encode('utf-16le') in b:custom=True
  if b'WasInputKeyJustPressed' not in b and b'IsInputKeyDown' not in b:return
  table,cur=silver_names(b)
  if not table:return
  panel=any(re.search(r'(?i)toggle_?(menu|panel|ui)|open_?(menu|panel)|request_?close_?panel',n) for n in table)
  panel=panel or (b'OnButtonClickedEvent' in b and any(n.lower() in ('panelshown','bpanelopen','wardrobepanel') for n in table))
  local=[]
  # Key struct with a literal FName argument, not every name in the table.
  for m in re.finditer(rb'\x1c....\x2f....\x20\0\0\0\x21(....)\0\0\0\0\x30\x16',b[cur:],re.S):
   index=int.from_bytes(m[1],'little')
   if index>=len(table):continue
   name=table[index]
   key=names.get(name,name if re.fullmatch(r'[A-Z]|F(?:[1-9]|1\d|2[0-4])',name) else '')
   if key and key not in local:local.append(key)
  panel=panel and (len(local)==1 or (len(local)==2 and (b'BooleanOR' in b or b'IsInputKeyDown' in b)))
  for key in local:
   if (key,panel) not in bindings:bindings.append((key,panel))
 with f.open('rb') as handle:
  if not tocstamp or toc.stat().st_size>16*1024**2:
   scan_block(handle.read(8*1024**2));return custom,bindings
  d=toc.read_bytes()
  if len(d)<144 or d[:16]!=b'-==--==--==--==-':return False,[]
  h,n,m,width,_,_,block=struct.unpack_from('<7I',d,20)
  off=h+n*22+4*sum(struct.unpack_from('<I',d,j)[0] for j in (84,96))
  if not block or width!=12 or off+m*width>len(d) or n>100000 or d[80]&2:return False,[]
  budget=64*1024**2
  for i in range(n):
   if d[h+12*i+11]!=1:continue
   j=h+12*n+i*10
   loc=int.from_bytes(d[j:j+5],'big');size=int.from_bytes(d[j+5:j+10],'big')
   if not 0<size<=min(budget,32*1024**2) or loc%block:continue
   first=loc//block;last=first+(size+block-1)//block
   if last>m or last-first>1024:continue
   data=bytearray()
   for k in range(first,last):
    entry=d[off+k*12:off+k*12+12]
    take=min(block,size-len(data))
    if entry[11] or int.from_bytes(entry[5:8],'little')<take:break
    handle.seek(int.from_bytes(entry[:5],'little'))
    if k==first:
     header=handle.read(min(take,65536))
     if not any(marker in header for marker in (b'InputKey',b'Map Button','Map Button'.encode('utf-16le'))):break
     data.extend(header)
     take-=len(header)
    data.extend(handle.read(take))
    budget-=take
   if len(data)==size:scan_block(bytes(data))
 return custom,bindings

class BindingSource(str):
 pass

def pretty_key(raw):
 mapping={'OEM_1':';','OEM_2':'/','OEM_3':'\x60','OEM_4':'[','OEM_5':'\\','OEM_6':']','OEM_7':"'",'OEM_PLUS':'=','OEM_MINUS':'-','OEM_PERIOD':'.','OEM_COMMA':','}
 return ' + '.join(mapping.get(x,x) for x in raw.upper().replace('VK_','').split() if not x.startswith('NO_'))

def replace_binding(p,src,new):
 import hashlib
 safe(p,WU)
 f=p/src.rel;safe(f,p)
 if not f.is_file() or f.suffix.lower()!='.ini' or f.stat().st_size>15000000:raise ValueError(str(f))
 data=f.read_bytes()
 stale=tr_msg('Файл изменился. Обнови библиотеку.')
 if hashlib.sha256(data).digest()!=src.digest:raise ValueError(stale)
 lines=data.split(b'\n');line=lines[src.line]
 m=re.match(rb'(?i)([ \t]*(?:key|back|k\d+)[ \t]*=[ \t]*)(;|[^;\r\n]+?)([ \t]*(?:;.*)?\r?)$',line)
 if not m or m[2].strip()!=src.raw.encode('ascii'):raise ValueError(stale)
 if not re.fullmatch(r'(?:(?:CTRL|ALT|SHIFT) )*(?:[A-Z0-9]|VK_[A-Z0-9_]+)',new):raise ValueError(new)
 mods=new.split()[:-1];negative=[]
 for k in src.raw.upper().split():
  if k=='NO_MODIFIERS':
   negative.extend(['NO_'+x for x in ('CTRL','ALT','SHIFT') if x not in mods] if mods else [k])
  elif k.startswith('NO_') and k[3:] not in mods:negative.append(k)
 lines[src.line]=m[1]+(' '.join(negative+[new])).encode('ascii')+m[3]
 result=b'\n'.join(lines)
 if result==data:return
 if prefs().get('keepBackups',True):
  folder=BASE/'backups/keybinds'/uuid.uuid4().hex
  dest=folder/f.relative_to(WU)
  if dest.resolve()!=dest:raise ValueError(str(dest))
  dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
  dump(folder/'binding.json',dict(time=time.time(),ini=str(f.relative_to(WU))))
 with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as tmp:
  tmp.write(result);tmp.flush();os.fsync(tmp.fileno())
 try:
  if f.read_bytes()!=data:raise ValueError(stale)
  os.replace(tmp.name,f)
 finally:
  if os.path.exists(tmp.name):os.unlink(tmp.name)


def info(p):
 if p.is_file() and p.is_relative_to(SP):return 0,silver_keys(p)
 keys=[];slot=0;seen=set()
 for f in inis(p):
  if f.parent.name=='LethargiaPanel':continue
  import hashlib
  raw=f.read_bytes();digest=hashlib.sha256(raw).digest()
  for codec in ('utf-8-sig','gb18030','cp1251','latin1'):
   try:s=raw.decode(codec);break
   except UnicodeError:pass
  offset=0;number=0
  if not slot and (m:=re.search(r'(?im)^\s*global\s+(?:persist\s+)?\$managed_slot_id\s*=\s*(\d+)',s)):slot=int(m[1])
  for match in re.finditer(r'(?ims)^[ \t]*\[key([^\]\r\n]*)\][^\n]*\n(.*?)(?=^[ \t]*\[|\Z)',s):
   name,body=match.groups()
   body=re.sub('(?m);.*','',body)
   var=re.findall(r'(?im)^\s*\$([^=\r\n ]+)\s*=',body)
   panel=bool(re.search(r'menu|panel|toggleui|(?:^|_)ui$|gui|showui|openglobal|菜单',name+' '+' '.join(var),re.I) or name.lower()=='ui' or 'ui' in var)
   if re.search('reset|position|move|scale|color',name,re.I):panel=False
   label=tr_msg('Панель мода') if panel else LABEL.get(name.lower(),re.sub('([a-z])([A-Z])',r'\1 \2',name) or tr_msg('Переключатель'))
   if f.name.lower()=='toggle-viewer.ini':panel=True;label=tr_msg('Список клавиш')
   if 'keylist' in f.name.lower():panel=True;label=tr_msg('Список клавиш')
   number+=s.count('\n',offset,match.start(2));offset=match.start(2)
   for j,line in enumerate(match[2].split('\n')):
    m=re.match(r'(?i)^[ \t]*(key|back|k\d+)[ \t]*=[ \t]*(.*)',line)
    if not m:continue
    k,v=m.groups();v=v.strip()
    v=';' if v==';' else v.partition(';')[0].strip()
    hot=pretty_key(v)
    if not hot:continue
    source=BindingSource(match.group(0)[:480])
    source.rel=f.relative_to(p);source.line=number+j;source.digest=digest;source.raw=v
    text=label+(tr_msg(', назад') if k.lower()=='back' else '')
    keys.append((0 if panel else 1 if name.lower()=='help' else 2,hot,text,str(source.rel),source))
 return slot,sorted(keys,key=lambda x:x[0])
def running(game):
 name=['client-win64-shipping','silverpalaceclient'][game]
 return any((p.info['name'] or '').lower().startswith(name) for p in psutil.process_iter(['name']))
def silver_moves(p,want):
 config=spf_config(p)
 files=[p]+([config] if config and config!=p else [])
 return [(f,f.with_name(f.name[:-9] if want else f.name+'.disabled')) for f in files if active(f)!=want]

def switch(p):
 game=int(p.is_relative_to(SP));root=SP if game else WU
 safe(p,root)
 if p==root:raise ValueError(tr_msg('Защищённая папка'))
 if not game:
  siblings=next((items for _,_,items in wu_groups() if p in items),None)
  if siblings is None:raise ValueError(tr_msg('Неизвестная группа'))
 on=active(p);plan=[]
 if game:plan=silver_moves(p,not on)
 else:
  if not on and p.parent!=WU:
   for q in siblings:
    if active(q):plan.append((q,q.with_name('DISABLED_'+q.name)))
  plan.append((p,p.with_name('DISABLED_'+p.name if on else clean(p))))
 for a,b in plan:
  safe(a,root)
  if os.path.lexists(b) or a.parent!=b.parent:raise ValueError(tr_msg('Совпадение имён: ')+str(b))
 record=BASE/'history'/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+'.json')
 meta=dict(moves=[(str(a),str(b)) for a,b in plan],index='',before=None,after=None,status='pending')
 dump(record,meta);done=[]
 try:
  for a,b in plan:a.rename(b);done.append((a,b))
 except Exception:
  for a,b in reversed(done):b.rename(a)
  raise
 meta['status']='done';dump(record,meta)
 return plan[0 if game else -1][1]
LOADER_KEYS=('xxmiPath','auroraPath')
LOADER_EXES=('Resources/Bin/XXMI Launcher.exe','Aurora.exe')
XX_CONFIG='XXMI Launcher Config.json'

def loader_root(game,data=None):
 data=prefs() if data is None else data
 raw=data.get(LOADER_KEYS[game])
 if not raw:return AUR.parent if game else XX
 root=P(raw)
 if not root.is_absolute():raise ValueError(str(root))
 return root

def wwmi_dir(root,config=None):
 if config is None:config=json.loads(read(root/XX_CONFIG))
 imp=config['Importers']['WWMI']['Importer']
 folder=root/(imp.get('importer_folder') or 'WWMI')
 if not all((folder/f).is_file() for f in ('d3d11.dll','Core/WWMI/WuWa-Model-Importer.ini')):
  raise ValueError('WWMI: '+str(folder))
 return folder.resolve()

def game_exe(game):
 return SIL/'SilverPalaceClient.exe' if game else WIN/'Client-Win64-Shipping.exe'

def play_ready(game,data,clean=False):
 if SANDBOX:return False
 try:
  raw=data.get('silverPath' if game else 'wuPath')
  if not raw or not P(raw).is_absolute():return False
  if (P(raw) if game else P(raw)/'Client/Binaries/Win64')!=(SIL if game else WIN):return False
  if not game_exe(game).is_file():return False
  if clean:return True
  root=loader_root(game,data)
  if not (root/LOADER_EXES[game]).is_file():return False
  if game:return CFG.is_file() and SPLINK.resolve()==SP and SP.is_dir()
  return (wwmi_dir(root)/'Mods').resolve()==WU and WU.is_dir()
 except (ValueError,OSError,RuntimeError,TypeError,KeyError,AttributeError):return False

def launch(game,clean=False):
 if SANDBOX:raise ValueError(tr_msg('Тестовый профиль'))
 if running(game):raise ValueError(tr_msg('Игра уже запущена'))
 exe=game_exe(game)
 if not exe.is_file():raise ValueError(str(exe))
 if not game and any((WIN/x).exists() for x in ('overtone.settings.json','wwmi_dx12.addon64','dxgi.dll','d3d11.dll')):
  raise ValueError(tr_msg('В папке игры найден дополнительный загрузчик. Проверь DX12.'))
 if clean:
  if not game:
   folder=WIN.parents[2]
   if (folder/'Wuthering Waves.exe').is_file():exe=folder/'Wuthering Waves.exe'
  return exe,[],exe.parent
 root=loader_root(game)
 if game:
  if SPLINK.resolve()!=SP:raise ValueError(tr_msg('Папка AuroraMods не связана с библиотекой'))
  config=json.loads(read(CFG))
  aurora=root/LOADER_EXES[game]
  if config.get('selected_game')!='sp' or P(config['games']['sp']['game_path'])!=SIL or P(config.get('app_location') or aurora)!=aurora:
   raise ValueError(tr_msg('Проверь профиль Silver Palace в Aurora'))
  return aurora,['--quick-start','--skip-update-check'],root
 config=json.loads(read(root/XX_CONFIG))
 imp=config['Importers']['WWMI']['Importer']
 folder=WIN.parents[2]
 if P(imp.get('game_folder') or '.') not in (folder,folder.parent if folder.name.lower()=='wuthering waves game' else folder):
  raise ValueError(tr_msg('Проверь папку игры в XXMI'))
 if (wwmi_dir(root,config)/'Mods').resolve()!=WU:raise ValueError(tr_msg('XXMI использует другую библиотеку'))
 return root/LOADER_EXES[game],['--nogui','--xxmi','WWMI'],root

def open_app(exe,args,cwd):
 if SANDBOX:raise ValueError(tr_msg('Тестовый профиль'))
 if not exe.is_file():raise ValueError(str(exe))
 result=ctypes.windll.shell32.ShellExecuteW(None,'open',str(exe),' '.join(args) or None,str(cwd),0)
 if result==5:raise ValueError(tr_msg('Windows не дала разрешение на запуск.'))
 if result<=32:raise OSError(tr_msg('Windows не запустила приложение. Код ')+str(result))

def start(game,clean=False):
 open_app(*launch(game,clean))

def open_loader(game,root):
 open_app(root/LOADER_EXES[game],[],root)

def setup_sp():
 if not (SIL/'SilverPalaceClient.exe').exists():raise ValueError(tr_msg('Нет игры'))
 if not CFG.exists():dump(CFG,{'selected_game':'sp','games':{'sp':{'game_path':str(SIL),'launcher_path':str(SIL.parent/'Launcher.exe')}},'app_location':str(AUR)})
 SP.mkdir(exist_ok=True,parents=True)
def undo():
 for r in sorted((BASE/'history').glob('*.json'),key=lambda f:f.stat().st_mtime_ns,reverse=True):
  data=json.loads(read(r))
  if data['status']!='done':continue
  if data.get('batch'):
   from profiles_ui import undo_profile
   result=undo_profile(data);data['status']='undone';dump(r,data);return result
  moves=[(P(b),P(a)) for a,b in reversed(data['moves'])]
  root=SP if moves[0][0].is_relative_to(SP) else WU
  if root==SP and running(1):raise ValueError(tr_msg('Закрой Silver Palace'))
  for a,b in moves:
   safe(a,root)
   if a.parent!=b.parent or os.path.lexists(b) or (root==WU and clean(a)!=clean(b)) or (root==SP and a.name.removesuffix('.disabled')!=b.name.removesuffix('.disabled')):raise ValueError(tr_msg('Состав папки изменился'))
  idx=moves[0][0].parent/'selectedindex'
  if data['after'] is not None:
   safe(idx,root)
   if read(idx).strip()!=data['after']:raise ValueError(tr_msg('Профиль изменён извне'))
  done=[]
  try:
   for a,b in moves:a.rename(b);done.append((a,b))
   if data['after'] is not None:
    tmp=idx.with_name(uuid.uuid4().hex+'.tmp');tmp.write_text(data['before']);os.replace(tmp,idx)
  except Exception:
   for a,b in reversed(done):b.rename(a)
   raise
  data['status']='undone';dump(r,data)
  return moves[-1][1] if root==SP else moves[0][1]
 raise ValueError(tr_msg('Нет переключений для отмены'))


def engine_versions():
 xxmi=wwmi='—'
 try:
  folder=wwmi_dir(loader_root(0))
  path=str(folder/'d3d11.dll')
  dll=ctypes.windll.version
  size=dll.GetFileVersionInfoSizeW(path,None)
  if size:
   buf=ctypes.create_string_buffer(size);ptr=ctypes.c_void_p();length=ctypes.c_uint()
   if dll.GetFileVersionInfoW(path,0,size,buf) and dll.VerQueryValueW(buf,'\\',ctypes.byref(ptr),ctypes.byref(length)) and length.value>=16:
    fields=ctypes.cast(ptr,ctypes.POINTER(ctypes.c_uint32))
    if fields[0]==0xFEEF04BD:
     nums=[fields[2]>>16,fields[2]&65535,fields[3]>>16,fields[3]&65535]
     xxmi='.'.join(map(str,nums if nums[-1] else nums[:3]))
 except (ValueError,OSError,KeyError,TypeError,AttributeError):return xxmi,wwmi
 try:
  ini=read(folder/'Core/WWMI/WuWa-Model-Importer.ini')
  m=re.search(r'(?im)^\s*data\s*=\s*"WWMI\s+(\d+\.\d+\.\d+)',ini)
  if m:wwmi=m[1]
 except OSError:pass
 return xxmi,wwmi
def new_group(name,game=0):
 from importer import valid
 name=name.strip()
 if not name or len(valid(name).parts)!=1 or name.startswith('.') or name.upper().startswith('DISABLED') or '/' in name or '\\' in name:raise ValueError(tr_msg('Укажи название без пути и служебных префиксов.'))
 parent=root=SP if game else WU
 safe(parent,root)
 path=parent/name
 if os.path.lexists(path) or any(g[0].casefold()==name.casefold() for g in scan(game)) or (game and name.casefold() in ('общие','shared')):raise ValueError(tr_msg('Такое имя уже есть в библиотеке.'))
 path.mkdir();safe(path,root)
 (path/'.lethargia-group').touch(exist_ok=False)
 return path
