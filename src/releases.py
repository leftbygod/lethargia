from language import tr_msg
from library import *
import hashlib, urllib.request, concurrent.futures
FIX='WuWa Mod Fixer'
FIXDIR=BASE/'Engines/WuWaFixer'
def fixer():
 meta=json.loads(read(FIXDIR/'manifest.json'))
 v=meta['version'];version(v)
 exe=FIXDIR/'wuwa-mod-cli.exe'
 return v,exe,meta['sha256']
repos={FIX:'Moonholder/Wuwa_Mod_Fixer','Aurora':'Daturaxoxo/Aurora','XXMI':'SpectrumQT/XXMI-Launcher'}
def version(s):
 if not re.fullmatch(r'v?\d+(?:\.\d+){1,3}',s):raise ValueError(tr_msg('Неизвестный формат версии'))
 return tuple(map(int,s.lstrip('v').split('.')))
def local(name):
 try:return installed(name)
 except FileNotFoundError:return '0.0'
def display(name):
 if name=='Aurora' and loader_root(1)!=AUR.parent:
  try:return json.loads(read(loader_root(1)/'manifest.json'))['version'].lstrip('v')
  except (OSError,ValueError,TypeError,KeyError,AttributeError):return '—'
 v=local(name)
 return '—' if v=='0.0' else v
def installed(name):
 if name==FIX:return fixer()[0]
 if name=='Aurora':return json.loads(read(AUR.parent/'manifest.json'))['version'].lstrip('v')
 return json.loads(read(XX/'Resources/Packages/Launcher/Manifest.json'))['version'].lstrip('v')
def remote(name):
 url='https://api.github.com/repos/'+repos[name]+'/releases/latest'
 req=urllib.request.Request(url,headers={'User-Agent':'Lethargia-desktop','Accept':'application/vnd.github+json'})
 with urllib.request.urlopen(req,timeout=6) as res:release=json.loads(res.read(3000000))
 tag=release['tag_name'];current=local(name)
 if version(tag)<=version(current):return None
 filename='AuroraPortable.zip' if name=='Aurora' else 'XXMI-Launcher-Portable-'+tag+'.zip'
 if name==FIX:filename='wuwa-mod-cli_v'+tag.lstrip('v')+'.exe'
 file=next((x for x in release['assets'] if x['name']==filename),None)
 if not file or file['browser_download_url']!='https://github.com/'+repos[name]+'/releases/download/'+tag+'/'+filename or not re.fullmatch('sha256:[0-9a-f]{64}',file.get('digest') or ''):raise ValueError(tr_msg('Нет файла с контрольной суммой'))
 if name=='XXMI':
  sig=re.search(r'## Signature Extra\s+- ([a-zA-Z0-9+/=]+)',release['body'])
  if not sig:raise ValueError(tr_msg('Нет подписи XXMI Portable'))
  file['portable_signature']=sig[1]
 return name,current,tag.lstrip('v'),file
def check():
 updates=[];errors=[]
 with concurrent.futures.ThreadPoolExecutor(3) as pool:
  data=prefs()
  managed=[FIX]+[name for i,name in enumerate(('XXMI','Aurora')) if not data.get(LOADER_KEYS[i])]
  jobs={name:pool.submit(remote,name) for name in managed if {'Aurora':AUR,'XXMI':XX/'Resources/Bin/XXMI Launcher.exe',FIX:FIXDIR/'manifest.json'}[name].is_file()}
  for name,job in jobs.items():
   try:
    info=job.result()
    if info:updates.append(info)
   except Exception as e:errors.append(name+' — '+str(e))
 return updates,errors
def ready():
 if running(0) or running(1) or any((p.info['name'] or '').lower() in ('aurora.exe','xxmi launcher.exe','xxmi updater.exe') for p in psutil.process_iter(['name'])):raise ValueError(tr_msg('Перед обновлением закрой игры и загрузчики.'))
def prepare(update,folder,progress=None):
 name,old,new,asset=update
 if local(name)!=old:raise ValueError(tr_msg('Версия изменилась. Повтори проверку.'))
 folder.mkdir(parents=True)
 path=folder/'release.zip';digest=hashlib.sha256()
 if progress:progress(name,0,asset['size'])
 with urllib.request.urlopen(asset['browser_download_url'],timeout=35) as res,path.open('xb') as f:
  if not res.url.startswith('https://'):raise ValueError(tr_msg('Небезопасный адрес'))
  while chunk:=res.read(1024**2):
   if f.tell()+len(chunk)>min(asset['size'],1024**3):raise ValueError(tr_msg('Размер архива не совпал'))
   digest.update(chunk);f.write(chunk)
   if progress:progress(name,f.tell(),asset['size'])
 if 'sha256:'+digest.hexdigest()!=asset['digest'] or path.stat().st_size!=asset['size']:raise ValueError(name+tr_msg(' — ошибка проверки SHA256'))
 stage=folder/'new'
 if name==FIX:
  if path.read_bytes()[:2]!=b'MZ':raise ValueError(tr_msg('Некорректный EXE фиксера'))
  stage.mkdir();path.rename(stage/'wuwa-mod-cli.exe')
  dump(stage/'manifest.json',dict(version=new,sha256=digest.hexdigest()))
  return [(stage,FIXDIR)]
 with zipfile.ZipFile(path) as z:
  if sum(i.file_size for i in z.infolist())>3*1024**3:raise ValueError(tr_msg('Архив слишком большой'))
  for i in z.infolist():
   if not (stage/i.filename).resolve().is_relative_to(stage) or ':' in i.filename or '..' in P(i.filename).parts:raise ValueError(tr_msg('Недопустимый путь'))
  z.extractall(stage)
 if name=='Aurora':
  if not (stage/'Aurora.exe').is_file() or version(json.loads(read(stage/'manifest.json'))['version'])!=version(new):raise ValueError(tr_msg('Проверь формат AuroraPortable'))
  return [(stage,AUR.parent)]
 if not (stage/'Resources/Bin/XXMI Launcher.exe').is_file():raise ValueError(tr_msg('Проверь формат XXMI Portable'))
 if old=='0.0':
  if XX.exists():raise ValueError(tr_msg('Папка XXMI уже существует. Проверь установку перед продолжением.'))
  init_xxmi(stage,asset,new,folder,progress)
  return [(stage,XX)]
 # Keep package files, security, WWMI and its Mods junction outside the swap.
 manifest=XX/'Resources/Packages/Launcher/Manifest.json'
 meta=json.loads(read(manifest));meta['version']=new;meta['signatures']={asset['name']:asset['portable_signature']};dump(folder/'launcher.json',meta)
 cfg=XX/'XXMI Launcher Config.json';data=json.loads(read(cfg));data['Packages']['packages']['Launcher']['deployed_version']=new;dump(folder/'config.json',data)
 return [(stage/k,XX/k) for k in ('Resources/Bin','Locale','Themes')]+[(folder/'launcher.json',manifest),(folder/'config.json',cfg)]
def swap(plan,folder):
 done=[]
 try:
  for i,(new,dest) in enumerate(plan):
   if dest.resolve()!=dest or not new.exists() or (not dest.exists() and dest not in (FIXDIR,XX,AUR.parent)):raise ValueError(tr_msg('Неожиданный путь ')+str(dest))
   old=folder/('previous-'+str(i)) if dest.exists() else None
   if old:dest.rename(old)
   done.append((new,dest,old));new.rename(dest)
 except Exception:
  for new,dest,old in reversed(done):
   if dest.exists():dest.rename(new)
   if old:old.rename(dest)
  raise
def install_all(updates,progress=None):
 ready();folder=BASE/'backups'/('update-'+uuid.uuid4().hex)
 plan=[]
 for info in updates:plan.extend(prepare(info,folder/info[0],progress))
 dump(folder/'plan.json',[(str(src),str(dst)) for src,dst in plan]);ready();swap(plan,folder)
 dump(folder/'completed.json',dict(time=time.time()))
 if not prefs().get('keepBackups',True):
  import recovery
  recovery.purge(folder)
 return ', '.join(n+' '+v for n,_,v,_ in updates)


def fetch_component(repo,filename,folder,stage,progress=None):
 req=urllib.request.Request('https://api.github.com/repos/SpectrumQT/'+repo+'/releases/latest',headers={'User-Agent':'Lethargia-desktop'})
 with urllib.request.urlopen(req,timeout=15) as res:release=json.loads(res.read(3000000))
 tag=release['tag_name'];version(tag)
 def download(name):
  a=next(x for x in release['assets'] if x['name']==name)
  url='https://github.com/SpectrumQT/'+repo+'/releases/download/'+tag+'/'+name
  if url!=a['browser_download_url'] or a['size']>150*1024**2:raise ValueError(name)
  with urllib.request.urlopen(url,timeout=45) as f:
   if not f.url.startswith('https://'):raise ValueError(url)
   raw=bytearray()
   if progress:progress(repo,0,a['size'])
   while len(raw)<=a['size']:
    chunk=f.read(min(1024**2,a['size']+1-len(raw)))
    if not chunk:break
    raw.extend(chunk)
    if progress:progress(repo,len(raw),a['size'])
  if len(raw)!=a['size'] or a.get('digest')!='sha256:'+hashlib.sha256(raw).hexdigest():raise ValueError('SHA256: '+name)
  return raw
 name=filename+tag+'.zip'
 path=folder/name;path.write_bytes(download(name))
 with zipfile.ZipFile(path) as z:
  if sum(i.file_size for i in z.infolist())>800*1024**2:raise ValueError(name)
  for i in z.infolist():
   if not (stage/i.filename).resolve().is_relative_to(stage) or ':' in i.filename or '..' in P(i.filename).parts:raise ValueError(name)
  z.extractall(stage)
 if repo=='XXMI-Libs-Package':
  manifest=json.loads(download('Manifest.json'))
  if version(manifest['version'])!=version(tag):raise ValueError(name)
  return manifest
 sig=re.search(r'## Signature\s+- ([a-zA-Z0-9+/=]+)',release['body'])
 if not sig:raise ValueError(tr_msg('Нет подписи: ')+name)
 return dict(version=tag.lstrip('v'),signatures={name:sig[1]})
def init_xxmi(stage,asset,new,folder,progress=None):
 import _winapi
 pkg=stage/'Resources/Packages'
 manifests={'Launcher':dict(version=new,signatures={asset['name']:asset['portable_signature']})}
 for key,repo,name,target in [('WWMI','WWMI-Package','WWMI-PACKAGE-',stage/'WWMI'),('XXMI','XXMI-Libs-Package','XXMI-PACKAGE-',pkg/'XXMI'),('Updater','XXMI-Updater-Package','XXMI-UPDATER-PACKAGE-',pkg/'Updater')]:
  manifests[key]=fetch_component(repo,name,folder,target,progress)
 for key,meta in manifests.items():
  (pkg/key).mkdir(parents=True,exist_ok=True);dump(pkg/key/'Manifest.json',meta)
 for name in ['d3d11.dll','d3dcompiler_47.dll']:shutil.copy2(pkg/'XXMI'/name,stage/'WWMI'/name)
 for file in [stage/'WWMI/Core/WWMI/WuWa-Model-Importer.ini',pkg/'Updater/XXMI Updater.exe',pkg/'XXMI/3dmloader.dll']:
  if not file.is_file():raise ValueError(str(file))
 mods=stage/'WWMI/Mods'
 if mods.exists():mods.rename(folder/'stock-mods')
 WU.mkdir(parents=True,exist_ok=True)
 _winapi.CreateJunction(str(WU),str(mods))
 if mods.resolve()!=WU:raise ValueError(str(mods))
 data=dict(Launcher=dict(active_importer='WWMI',enabled_importers=['WWMI'],auto_update=True),Importers=dict(WWMI=dict(Importer=dict(importer_folder=str(XX/'WWMI'),deployed_migoto_signatures={k:v for k,v in manifests['XXMI']['signatures'].items() if k!='3dmloader.dll'}))),Packages=dict(packages={key:dict(deployed_version=m['version']) for key,m in manifests.items()}))
 # Carry preferences across a fresh installation, never old binaries or signatures.
 for folder in [BASE/'preferences/XXMI',*sorted((BASE/'backups/uninstalled').glob('*/XXMI'),reverse=True)]:
  config=folder/'XXMI Launcher Config.json'
  if not config.is_file() or config.resolve()!=config:continue
  old=json.loads(read(config))
  prev=old.get('Importers',{}).get('WWMI',{}).get('Importer',{})
  for key in ('game_folder','game_launch','process_timeout','unlock_fps'):
   if key in prev:data['Importers']['WWMI']['Importer'][key]=prev[key]
  data['Launcher']['auto_update']=old.get('Launcher',{}).get('auto_update',True)
  saved=folder/'WWMI/d3dx_user.ini'
  if saved.is_file() and saved.resolve()==saved:shutil.copy2(saved,stage/'WWMI/d3dx_user.ini')
  break
 dump(stage/'XXMI Launcher Config.json',data)
def install_missing(names,progress=None):
 (BASE/'Engines').mkdir(exist_ok=True)
 updates=[]
 for n in names:
  if local(n)!='0.0':continue
  destination={FIX:FIXDIR,'XXMI':XX,'Aurora':AUR.parent}[n]
  if os.path.lexists(destination):raise ValueError(tr_msg('Неполная установка: ')+str(destination))
  updates.append(remote(n))
 if updates:install_all(updates,progress)
