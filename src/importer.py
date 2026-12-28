from language import EN,tr_msg
from library import *
from pathlib import PureWindowsPath as WP
LIMIT=12*1024**3
def valid(s):
 p=WP(s)
 if not p.parts or p.anchor or any(a in ('..','.') or os.path.isreserved(a) or a.endswith(('.', ' ')) or ':' in a for a in p.parts):
  raise ValueError(tr_msg('Некорректное имя в архиве'))
 return P(*p.parts)
def unpack(src,d,game=0):
 if src.suffix.lower()=='.pak' or (game and src.suffix.lower()=='.ini' and spf.manifest(src) and spf.read(src)):
  shutil.copyfile(src,d/valid(src.name));return
 def check(entries):
  if not entries or len(entries)>25000:raise ValueError(tr_msg('Пустой или слишком большой архив'))
  seen=set();size=0
  for s,n,bad in entries:
   p=valid(s)
   if bad or p in seen or n<0:raise ValueError(tr_msg('Ссылка или повтор пути: ')+s)
   seen.add(p);size+=n
  if size>min(LIMIT,shutil.disk_usage(d).free-2*1024**3):raise ValueError(tr_msg('Слишком большой объём распаковки'))
 if zipfile.is_zipfile(src):
  with zipfile.ZipFile(src) as z:
   check([(a.filename,a.file_size,stat.S_ISLNK(a.external_attr>>16)) for a in z.infolist()])
   for a in z.infolist():
    if a.is_dir():continue
    dest=d/valid(a.filename);dest.parent.mkdir(exist_ok=True,parents=True)
    with z.open(a) as r,dest.open('xb') as w:shutil.copyfileobj(r,w,1024**2)
 elif src.suffix.lower()=='.7z':
  import py7zr
  with py7zr.SevenZipFile(src) as z:
   check([(a.filename,a.uncompressed or 0,a.is_symlink or a.is_junction or getattr(a,'is_socket',False)) for a in z.files])
   z.extractall(path=d)
 elif src.suffix.lower()=='.rar':
  import rarfile
  with rarfile.RarFile(src) as z:
   check([(a.filename,a.file_size,a.is_symlink() or getattr(a,'file_redir',None)) for a in z.infolist()])
  tool=P(os.environ['WINDIR'])/'System32/tar.exe'
  result=subprocess.run([tool,'-xf',src,'-C',d],capture_output=True,creationflags=0x08000000)
  if result.returncode:raise ValueError(tr_msg('Windows не распаковала RAR. Попробуй ZIP.'))
 else:raise ValueError(tr_msg('Поддерживаются ZIP, 7z, RAR и PAK'))
def install(src,group,name,game):
 name=name.strip()
 if len(valid(name).parts)!=1 or name.startswith('.') or name.upper().startswith('DISABLED') or len(name)>100:raise ValueError(tr_msg('Выбери другое имя'))
 root=SP if game else WU
 safe(group,root)
 if game and root!=group and (group.parent!=SP or not any(d==group for _,d,_ in scan(1))) or not game and group!=WU and not character_folder(group):raise ValueError(tr_msg('Неизвестная папка'))
 dest=group/(name if game else 'DISABLED_'+name)
 if any(clean(p).casefold()==name.casefold() for p in dirs(group)) or os.path.lexists(dest):raise ValueError(tr_msg('Такое имя уже существует'))
 tmp=BASE/'staging';tmp.mkdir(exist_ok=True)
 with tempfile.TemporaryDirectory(dir=tmp if tmp.drive.lower()==group.drive.lower() else group,prefix='.lethargia-install-') as path:
  stage=P(path);unpack(src,stage,game)
  payload=stage/('payload-'+uuid.uuid4().hex);payload.mkdir()
  count=0
  for f in list(stage.rglob('*')):
   safe(f,stage)
   if not f.is_file():continue
   rel=f.relative_to(stage)
   if any(x.lower()=='__macosx' for x in rel.parts):continue
   ext=f.suffix.lower()
   config=game and ext=='.ini' and bool(spf.read(f))
   if not config and ext not in (('.pak','.ucas','.utoc','.json','.png','.jpg','.webp','.txt','.md','.nfo') if game else ('.ini','.dds','.buf','.bin','.hlsl','.hlsli','.txt','.md','.nfo','.png','.jpg','.jpeg','.json','.webp','.fx','.fxh','.wav','.ttf','.ib','.vb')):continue
   if not game and ext=='.ini':
    for val in re.findall(r'(?im)^\s*(?:filename|include|include_recursive|vs|ps|cs|gs|hs|ds)\s*=\s*([^;\r\n]+)',read(f)):
     val=val.strip().strip('"')
     if not (f.parent/val).resolve().is_relative_to(stage):raise ValueError(tr_msg('Внешняя ссылка в INI: ')+val)
   if config or ext==('.pak' if game else '.ini'):count+=1
   target=payload/rel;target.parent.mkdir(parents=True,exist_ok=True)
   if game and (ext=='.pak' or config):target=target.with_name(target.name+'.disabled')
   f.rename(target)
  if not count:raise ValueError(tr_msg('В архиве нет ')+(tr_msg('пакетов PAK или конфигураций SPF') if game else tr_msg('INI для WWMI')))
  safe(group,root)
  if os.path.lexists(dest):raise FileExistsError(dest)
  (payload/'.lethargia-mod').touch(exist_ok=False)
  payload.rename(dest)
 return dest
