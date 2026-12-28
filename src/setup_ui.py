from language import EN,tr_msg
from flatui import *
import releases,library,_winapi,recovery
def readcfg(p):
 return json.loads(read(p)) if p.is_file() else {}

def find_loader(i,raw):
 if not raw:return None
 folder=P(str(raw).strip().strip('"'))
 if not folder.is_absolute():return None
 exe=P(LOADER_EXES[i])
 if folder.name==exe.name:folder=folder.parent
 if not i and folder.name.lower()=='bin' and folder.parent.name.lower()=='resources':
  folder=folder.parents[1]
 if (folder/exe).is_file():return folder.resolve()
 return None

def nearby_engines(base):
 # Inspect one level only. Mod libraries and junctions are never traversed.
 try:
  with os.scandir(base) as entries:
   for entry in entries:
    if not entry.is_dir(follow_symlinks=False) or entry.is_junction():continue
    hub=P(entry.path)
    if (hub/'Lethargia.exe').is_file() and (hub/'version.txt').is_file():
     yield hub/'Engines'
 except OSError:return

def loader_candidates(i):
 import winreg
 try:location=readcfg(CFG).get('app_location')
 except (OSError,ValueError,AttributeError):location=None
 if i:yield location
 elif location:
  aurora=find_loader(1,location)
  if aurora and aurora.parent.name.lower()=='engines':
   yield aurora.parent/'XXMI'
 if SANDBOX:return
 names=['Aurora','AuroraPortable'] if i else ['XXMI Launcher','XXMI','XXMI-Launcher']
 bases=[P(os.environ['APPDATA']),P(os.environ['LOCALAPPDATA']),P(os.environ['LOCALAPPDATA'])/'Programs',P.home()/'Downloads',P.home()/'Desktop']
 for drive in QDir.drives():
  bases.extend(P(drive.absoluteFilePath())/sub for sub in ('','Program Files','Program Files (x86)','Games','Tools'))
 for base in bases:
  for name in names:yield base/name
 for base in bases:
  for engines in nearby_engines(base):
   yield engines/('Aurora' if i else 'XXMI')
 for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
  try:
   with winreg.OpenKey(hive,r'Software\Microsoft\Windows\CurrentVersion\Uninstall') as keys:
    for index in range(winreg.QueryInfoKey(keys)[0]):
     try:
      with winreg.OpenKey(keys,winreg.EnumKey(keys,index)) as key:
       name=winreg.QueryValueEx(key,'DisplayName')[0].lower()
       if ('aurora' if i else 'xxmi') in name:yield winreg.QueryValueEx(key,'InstallLocation')[0]
     except (OSError,AttributeError):continue
  except OSError:continue

def detect_loader(i,data):
 root=loader_root(i,data)
 if (root/LOADER_EXES[i]).is_file():return root
 fallback=None
 for candidate in loader_candidates(i):
  found=find_loader(i,candidate)
  if not found or found.is_relative_to(BASE):continue
  if i:return found
  try:
   if (wwmi_dir(found)/'Mods').is_dir():return found
  except (OSError,ValueError,TypeError,KeyError,AttributeError):pass
  if fallback is None:fallback=found
 return fallback

def steam_libraries():
 import winreg
 try:
  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as key:
   steam=P(winreg.QueryValueEx(key,'SteamPath')[0])
  if not steam.is_absolute():return
  yield steam
  text=read(steam/'steamapps/libraryfolders.vdf')
  for path in re.findall(r'(?i)"path"\s+"([^"]+)"',text):
   root=P(path.replace('\\\\','\\'))
   if root.is_absolute():yield root
 except (OSError,ValueError,TypeError):return

def detect(data,roots=None):
 if roots is None:roots=[detect_loader(i,data) for i in range(2)]
 wu=[data.get('wuPath')];sp=[data.get('silverPath')]
 if roots[0]:
  try:wu.append(readcfg(roots[0]/XX_CONFIG)['Importers']['WWMI']['Importer']['game_folder'])
  except (OSError,ValueError,TypeError,KeyError):pass
 try:sp.append(readcfg(CFG)['games']['sp']['game_path'])
 except (OSError,ValueError,TypeError,KeyError):pass
 if not SANDBOX:
  for root in steam_libraries():
   wu.append(root/'steamapps/common/Wuthering Waves')
   sp.append(root/'steamapps/common/Silver Palace')
  for drive in QDir.drives():
   root=P(drive.absoluteFilePath())
   for sub in ['','Program Files','Program Files (x86)','Games']:
    base=root/sub
    wu.extend([base/'Wuthering Waves',base/'Steam/steamapps/common/Wuthering Waves',base/'SteamLibrary/steamapps/common/Wuthering Waves'])
    sp.extend([base/'SiPa/SilverPalaceLauncherGlobal/Silver Palace',base/'SilverPalaceLauncherGlobal/Silver Palace',base/'Silver Palace',base/'Steam/steamapps/common/Silver Palace',base/'SteamLibrary/steamapps/common/Silver Palace'])
 def first(paths,i):
  for path in paths:
   if not isinstance(path,(str,P)) or not path:continue
   try:return game_dir(str(path),i)
   except (ValueError,OSError):continue
  return ''
 return first(wu,0),first(sp,1)

def backup(p):
 if p.exists():
  dest=BASE/'backups'/('settings-'+uuid.uuid4().hex)
  dest.mkdir(parents=True);shutil.copy2(p,dest/p.name)
def bind_silver(game,library_path):
 if SANDBOX:
  library_path.mkdir(exist_ok=True,parents=True);return
 link=game/'SilverPalace/Content/Paks/AuroraMods'
 if not link.parent.is_dir():raise ValueError(str(link.parent))
 if os.path.lexists(link):
  if link.resolve()!=library_path:raise ValueError('Existing AuroraMods: '+str(link.resolve()))
  return
 library_path.mkdir(exist_ok=True,parents=True)
 try:_winapi.CreateJunction(str(library_path),str(link))
 except OSError as e:
  if e.winerror!=5:raise
  # Only create a new junction in this game's Paks directory, no ACL changes.
  import base64
  quote=lambda x:"'"+str(x).replace("'","''")+"'"
  cmd="$ErrorActionPreference='Stop';New-Item -ItemType Junction -Path "+quote(link)+" -Target "+quote(library_path)
  args='-NoProfile -NonInteractive -EncodedCommand '+base64.b64encode(cmd.encode('utf-16le')).decode()
  result=ctypes.windll.shell32.ShellExecuteW(None,'runas',str(P(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),args,None,0)
  if result<=32:raise
  for i in range(60):
   if link.is_junction():break
   time.sleep(.2)
 if link.resolve()!=library_path:raise ValueError(str(link))
def phrase(ru,en):return en if EN else ru

def game_dir(raw,silver):
 raw=raw.strip().strip('"')
 if not raw:return ''
 folder=P(raw)
 if folder.is_absolute():
  child='Silver Palace' if silver else 'Wuthering Waves Game'
  marker='SilverPalaceClient.exe' if silver else 'Client/Binaries/Win64/Client-Win64-Shipping.exe'
  for path in (folder,folder/child):
   if (path/marker).is_file():return str(path.resolve())
 raise ValueError(phrase('Не найдена игра ','Game not found, ')+GAME[int(silver)]+phrase('. Выбери папку игры или очисти поле.','. Select the game folder or clear the field.'))

def game_launcher(raw,i):
 if not raw.strip():return None
 try:folder=P(game_dir(raw,i))
 except (ValueError,OSError):return None
 candidates=[folder/'Launcher.exe']
 if i or folder.name.lower()=='wuthering waves game':candidates.append(folder.parent/'Launcher.exe')
 return next((exe for exe in candidates if exe.is_file()),None)

def connected_library(current,linked):
 if (not linked.is_dir() or linked.parent==linked or BASE.is_relative_to(linked)
     or linked.is_relative_to(BASE/'backups') or linked.is_relative_to(BASE/'Engines')):
  raise ValueError(str(linked))
 if current!=linked and current.is_dir() and any(current.iterdir()):
  raise ValueError(phrase('Уже есть моды в другой библиотеке. Проверь папки.','Your current library already contains mods. Check both folders.')+'\n'+str(current)+'\n'+str(linked))
 return linked

def configure(options,progress=None):
 wu=game_dir(options['wuPath'],False)
 sp=game_dir(options['silverPath'],True)
 result=dict(wuPath=wu,silverPath=sp)
 enabled=[options['xxmi'],options['aurora']]
 names=[releases.FIX] if options['fix'] else []
 roots=[XX,AUR.parent]
 libraries=[WU,SP]
 if not (wu or sp or any(enabled) or names):raise ValueError(phrase('Укажи игру или выбери компонент','Choose a game or component'))
 releases.ready()
 for i,name in enumerate(('XXMI','Aurora')):
  if not enabled[i]:continue
  raw=options[LOADER_KEYS[i]]
  if raw:
   root=find_loader(i,raw)
   if not root or (root!=roots[i] and root.is_relative_to(BASE/'Engines')):
    raise ValueError(phrase('Не найден загрузчик ','Loader not found, ')+name+'\n'+raw)
   roots[i]=root
  else:names.append(name)
  result[LOADER_KEYS[i]]=str(roots[i]) if roots[i]!=(AUR.parent if i else XX) else ''
  if not i and raw:
   try:folder=wwmi_dir(roots[i])
   except (OSError,KeyError,ValueError,TypeError,AttributeError):
    raise ValueError(phrase('Установи WWMI в XXMI и сохрани настройки загрузчика.','Install WWMI in XXMI and save the loader settings.'))
   if roots[0]==XX and (folder/'Mods').resolve()!=WU:raise ValueError(tr_msg('Проверь связь XXMI с библиотекой'))
   libraries[0]=connected_library(WU,(folder/'Mods').resolve())
   if libraries[0]!=WU:result['wu']=str(libraries[0])
 if sp and enabled[1] and not SANDBOX:
  link=P(sp)/'SilverPalace/Content/Paks/AuroraMods'
  if os.path.lexists(link):
   libraries[1]=connected_library(SP,link.resolve())
   if libraries[1]!=SP:result['sp']=str(libraries[1])
 if libraries[0].is_relative_to(libraries[1]) or libraries[1].is_relative_to(libraries[0]):
  raise ValueError(phrase('Выбери отдельные библиотеки для игр.','Choose separate libraries for the games.'))
 missing=[n for n in names if releases.local(n)=='0.0']
 if missing:releases.install_missing(missing,progress)
 releases.ready()
 if wu and enabled[0]:
  xc=roots[0]/XX_CONFIG
  cfg=readcfg(xc);imp=cfg['Importers']['WWMI']['Importer']
  folder=wwmi_dir(roots[0],cfg)
  if (folder/'Mods').resolve()!=libraries[0]:raise ValueError('Check WWMI/Mods')
  root=P(wu)
  steam=imp.get('game_launch','STEAM' if 'steamapps' in wu.lower() else 'DIRECT')=='STEAM'
  game_folder=root.parent if steam and root.name.lower()=='wuthering waves game' else root
  if P(imp.get('game_folder') or '.')!=game_folder or 'game_launch' not in imp:
   imp.update(game_folder=game_folder.as_posix(),game_launch='STEAM' if steam else 'DIRECT')
   backup(xc);dump(xc,cfg)
 if sp and enabled[1]:
  cfg=readcfg(CFG);old=cfg.get('games',{}).get('sp',{})
  launcher=str(game_launcher(sp,1) or '')
  if P(old.get('game_path') or '.')==P(sp) and old.get('launcher_path') and P(old['launcher_path']).is_file():
   launcher=old['launcher_path']
  bind_silver(P(sp),libraries[1])
  if cfg.get('selected_game')!='sp' or cfg.get('app_location')!=str(roots[1]/'Aurora.exe') or old.get('game_path')!=sp:
   backup(CFG)
   cfg.update(selected_game='sp',app_location=str(roots[1]/'Aurora.exe'),language=cfg.get('language') or ('en' if EN else 'ru'))
   cfg.setdefault('games',{}).setdefault('sp',{}).update(game_path=sp,launcher_path=launcher)
   CFG.parent.mkdir(parents=True,exist_ok=True);dump(CFG,cfg)
 return result

class Setup(QDialog):
 transfer=Signal(str,int,int)
 def __init__(self,w):
  super().__init__(w);self.host=w;self.job=None
  self.setWindowTitle('Lethargia');self.setMinimumWidth(600);self.resize(680,596)
  self.setStyleSheet('QStackedWidget{border:0} QCheckBox{min-height:24px} QSpinBox{background:#20242c;border:1px solid #434955;border-radius:5px;padding:4px} #picked{color:#a7dfca} #plain{color:#a7b3c5} #step{font-size:19px;padding:0px}')
  l=stack(self,22,12)
  title=row(l);self.heading=label(title,phrase('Установка компонентов','Install components'),'h2',False,1)
  if SANDBOX:label(title,phrase('Тестовый профиль','Test profile'),'dim')
  self.wrap=QWidget();l.addWidget(self.wrap,1);form=stack(self.wrap,0,9)
  line=row(form)
  label(line,phrase('Укажи папки игр. Чтобы использовать готовый загрузчик, выбери его папку.','Choose your game folders. To reuse a loader, select its folder.'),'dim',True,1)
  btn(line,phrase('Автопоиск','Auto-detect'),self.autodetect)
  def tick(parent,title,on):
   b=Tick(title);b.ensurePolished();b.setMinimumWidth(b.sizeHint().width());b.setChecked(on);parent.addWidget(b);return b
  roots=[detect_loader(i,w.prefs) for i in range(2)]
  games=detect(w.prefs,roots)
  self.choices=[];self.fields=[];self.loaders=[];self.launchers=[];self.game_launchers=[];self.removers=[]
  for i,name in enumerate(('XXMI','Aurora')):
   line=row(form)
   choice=tick(line,name+phrase(' (для ',' (for ')+GAME[i]+')',bool(roots[i] or (games[i] and not w.prefs.get('setupDone'))))
   self.choices.append(choice);line.addStretch()
   self.launchers.append(btn(line,phrase('Открыть','Open')+' '+name,partial(self.open_loader,i),'quiet'))
   self.remove_button(line,i,(XX/'Resources/Bin/XXMI Launcher.exe' if not i else AUR).is_file())
   for loader in (False,True):
    r=row(form)
    caption=phrase('Загрузчик','Loader') if loader else phrase('Папка игры','Game folder')
    label(r,caption,'dim').setFixedWidth(99)
    value=str(roots[i] or '') if loader else games[i]
    e=QLineEdit(value);e.setClearButtonEnabled(True)
    e.setPlaceholderText(phrase('Установить в Lethargia','Install in Lethargia') if loader else phrase('Можно добавить позже','Optional, can be added later'))
    e.setCursorPosition(0);e.setToolTip(value);e.textChanged.connect(e.setToolTip);r.addWidget(e,1)
    if loader:e.textEdited.connect(lambda text,b=choice:b.setChecked(True))
    if not loader:
     button=btn(r,phrase('Лаунчер','Launcher'),partial(self.open_game_launcher,i),'quiet')
     self.game_launchers.append(button)
    btn(r,tr_msg('Выбрать'),partial(self.pick,i,loader,e))
    (self.loaders if loader else self.fields).append(e)
   form.addSpacing(5)
  line=row(form);hasfix=(releases.FIXDIR/'manifest.json').is_file()
  self.fix=tick(line,phrase('WuWa Mod Fixer (для исправления модов WuWa)','WuWa Mod Fixer (for WuWa mod repairs)'),bool(hasfix or (games[0] and not roots[0] and not w.prefs.get('setupDone'))));line.addStretch()
  self.remove_button(line,2,hasfix)
  form.addStretch()
  if SANDBOX:label(form,phrase('Тестовая установка не запускает игры и не меняет их папки.','Test mode does not start games or modify game folders.'),'dim',True)
  if not SANDBOX:label(form,phrase('Хаб подключит существующие библиотеки WWMI и AuroraMods. Если для Silver Palace нет ссылки AuroraMods, хаб создаст её.','Lethargia uses existing WWMI and AuroraMods libraries and creates the AuroraMods link for Silver Palace if needed.'),'dim',True)
  self.summary=label(l,'','dim',True);self.summary.setTextFormat(Qt.PlainText)
  line=row(l);line.addStretch()
  self.cancel=btn(line,tr_msg('Отмена'),self.reject);self.ok=btn(line,tr_msg('Установить и сохранить'),self.apply,'go')
  self.ok.setMinimumWidth(self.ok.sizeHint().width()+10)
  self.transfer.connect(self.show_progress)
  self.collect=lambda:dict(wuPath=self.fields[0].text(),silverPath=self.fields[1].text(),
   xxmiPath=self.loaders[0].text().strip(),auroraPath=self.loaders[1].text().strip(),
   xxmi=self.choices[0].isChecked(),aurora=self.choices[1].isChecked(),fix=self.fix.isChecked())
  for b in [self.fix,*self.choices]:b.toggled.connect(self.update_summary)
  for e in self.fields+self.loaders:e.textChanged.connect(self.update_summary)
  self.update_summary()
 def pick(self,i,loader,field):
  title=phrase('Папка загрузчика','Loader folder') if loader else phrase('Папка игры','Game folder')
  raw=QFileDialog.getExistingDirectory(self,title,field.text())
  if not raw:return
  try:
   path=find_loader(i,raw) if loader else game_dir(raw,i)
   if not path:raise ValueError(phrase('Загрузчик не найден','Loader not found'))
   field.setText(str(path));field.setCursorPosition(0)
   if loader:
    self.choices[i].setChecked(True)
    if not self.fields[i].text():
     roots=[None,None];roots[i]=path
     self.fields[i].setText(detect(self.host.prefs,roots)[i])
     self.fields[i].setCursorPosition(0)
  except ValueError as exc:self.summary.setText(str(exc))
 def autodetect(self):
  roots=[find_loader(i,e.text()) or detect_loader(i,self.host.prefs) for i,e in enumerate(self.loaders)]
  games=detect(self.host.prefs,roots)
  for i,root in enumerate(roots):
   if root and not self.loaders[i].text():
    self.loaders[i].setText(str(root));self.choices[i].setChecked(True)
   if games[i] and not self.fields[i].text():self.fields[i].setText(games[i])
  for e in self.loaders+self.fields:e.setCursorPosition(0)
  self.update_summary()
 def open_game_launcher(self,i):
  try:
   exe=game_launcher(self.fields[i].text(),i)
   if not exe:raise ValueError(phrase('Лаунчер игры не найден','Game launcher not found'))
   library.open_app(exe,[],exe.parent)
  except Exception as exc:alarm(self,exc)
 def open_loader(self,i):
  try:
   root=find_loader(i,self.loaders[i].text())
   if not root:raise ValueError(phrase('Загрузчик не найден','Loader not found'))
   library.open_loader(i,root)
  except Exception as exc:alarm(self,exc)
 def remove_button(self,line,i,installed):
  if not installed:return
  status=label(line,phrase('Установлено','Installed'),'picked')
  button=btn(line,phrase('Удалить','Uninstall'),lambda:self.remove_component(i,status,button),'quiet')
  if i<2:self.removers.append((i,status,button))
 def remove_component(self,i,status,button):
  name=['XXMI','Aurora',releases.FIX][i]
  keep=recovery.uninstall_choice(self,name)
  if keep is None:return
  try:
   recovery.idle(self.host)
   if self.host.checking or not self.host.games.isEnabled():raise ValueError(tr_msg('Дождись завершения проверки'))
   recovery.uninstall(name,keep)
   if i<2:
    self.removers.remove((i,status,button));self.loaders[i].clear()
   status.hide();button.hide();[*self.choices,self.fix][i].setChecked(False)
   self.update_summary();self.host.sync_play()
   notify_saved(self,phrase('Удалено, ','Uninstalled, ')+name)
  except Exception as e:alarm(self,e)
 def update_summary(self,*args):
  roots=[find_loader(i,e.text()) for i,e in enumerate(self.loaders)]
  for i,button in enumerate(self.game_launchers):
   exe=game_launcher(self.fields[i].text(),i)
   button.setVisible(bool(exe))
   button.setEnabled(not SANDBOX)
   button.setToolTip(str(exe or ''))
  for i,button in enumerate(self.launchers):
   button.setEnabled(bool(roots[i]) and not SANDBOX)
  for i,status,button in self.removers:
   visible=roots[i]==(XX if not i else AUR.parent)
   status.setVisible(visible);button.setVisible(visible)
  names=[name for b,name in zip([*self.choices,self.fix],['XXMI + WWMI','Aurora','WuWa Mod Fixer']) if b.isChecked()]
  valid=all(not b.isChecked() or not self.loaders[i].text().strip() or roots[i] for i,b in enumerate(self.choices))
  self.ok.setEnabled(valid and bool(names or any(e.text().strip() for e in self.fields)))
  missing=[name for i,name in enumerate(('XXMI + WWMI','Aurora')) if self.choices[i].isChecked() and not self.loaders[i].text().strip()]
  if self.fix.isChecked() and not (releases.FIXDIR/'manifest.json').is_file():missing.append('WuWa Mod Fixer')
  self.ok.setText(tr_msg('Установить и сохранить') if missing else tr_msg('Сохранить'))
  if not valid:text=phrase('Проверь папку загрузчика.','Check the loader folder.')
  elif missing:text=phrase('Будут установлены  —  ','Will install  —  ')+', '.join(missing)
  elif names:text=phrase('Выбрано','Selected components')+'  —  '+', '.join(names)
  else:text=phrase('Для запуска без загрузчиков отметь «Без модов».','Select “Without mods” to play without loaders.')
  self.summary.setText(text)
 def show_progress(self,name,done,total):
  if self.job is not None:
   self.summary.setText(phrase('Загрузка ','Downloading ')+name+f'    {done/1048576:.1f} / {total/1048576:.1f} MB')
 def reject(self):
  if self.job is None:super().reject()
 def apply(self):
  options=self.collect()
  self.ok.setEnabled(False);self.cancel.setEnabled(False);self.wrap.setEnabled(False);self.summary.setText(tr_msg('Установка компонентов…') if self.ok.text()!=tr_msg('Сохранить') else phrase('Сохранение…','Saving…'))
  self.job=WorkLocal(lambda:configure(options,self.transfer.emit));self.job.done.connect(self.finish);self.job.start()
 def finish(self,res):
  self.job.wait();self.job=None
  if isinstance(res,Exception):
   self.update_summary();self.summary.setText(str(res));self.ok.setEnabled(True);self.cancel.setEnabled(True);self.wrap.setEnabled(True);return
  updated=dict(self.host.prefs,**res,setupDone=True)
  dump(BASE/'user.json',updated);self.host.prefs.update(updated)
  library.gamepaths()
  self.host.sync_libraries()
  for mod in (sys.modules[self.host.__module__],sys.modules[__name__]):
   mod.WIN=library.WIN;mod.SIL=library.SIL;mod.SPLINK=library.SPLINK
  self.host.refresh();self.accept();notify_saved(self.host,tr_msg('Настройки сохранены'))


class LauncherSettings(QDialog):
 def __init__(self,parent,game):
  super().__init__(parent)
  self.setMinimumWidth(435);self.setWindowTitle('Lethargia')
  self.setStyleSheet('QCheckBox{min-height:26px} QSpinBox{background:#20242c;border:1px solid #434955;border-radius:5px;padding:4px} #step{font-size:19px;padding:0px}')
  extra=stack(self,22,14)
  name='Aurora' if game else 'XXMI'
  label(extra,phrase('Настройки ','Settings for ')+name,'h2')
  root=loader_root(game)
  if not (root/LOADER_EXES[game]).is_file():
   label(extra,phrase('Сначала установи загрузчик в разделе «Установка».','Install the loader first under Installation.'),'dim',True)
   btn(extra,'OK',self.reject);return
  def tick(l,title,on):
   b=Tick(title);b.setChecked(on);l.addWidget(b);return b
  path=CFG if game else root/XX_CONFIG
  x=readcfg(path)
  if not game:
   imp=x['Importers']['WWMI']['Importer']
   steam=tick(extra,phrase('Запускать через Steam','Launch via Steam'),imp.get('game_launch')=='STEAM')
   native=tick(extra,tr_msg('Обновлять компоненты WWMI через XXMI'),x.get('Launcher',{}).get('auto_update',True))
   fps=tick(extra,tr_msg('Снять ограничение FPS'),imp.get('unlock_fps',False))
   line=row(extra);label(line,tr_msg('Ожидание запуска, сек.'),'dim',False,1)
   timeout=QSpinBox();timeout.setRange(10,600);timeout.setValue(imp.get('process_timeout',60));timeout.setButtonSymbols(QAbstractSpinBox.NoButtons);timeout.setAlignment(Qt.AlignCenter);timeout.setFixedSize(72,34)
   minus=btn(line,'−',timeout.stepDown,'step');line.addWidget(timeout);plus=btn(line,'+',timeout.stepUp,'step')
   for b,text in [(minus,phrase('Уменьшить','Decrease')),(plus,phrase('Увеличить','Increase'))]:
    b.setFixedSize(34,34);b.setAutoRepeat(True);b.setAccessibleName(text);b.setToolTip(text)
  else:
   aur=x
   line=row(extra);label(line,tr_msg('Язык Aurora'),'dim',False,1);lang=CenterCombo();lang.addItems(list(dict.fromkeys([aur.get('language') or ('en' if EN else 'ru'),'en','ru'])));lang.setMinimumWidth(90);line.addWidget(lang)
  status=label(extra,phrase('Сохранение меняет только настройки загрузчика.','Saving changes only the loader settings.'),'dim',True)
  def save():
   try:
    releases.ready()
    data=readcfg(path)
    if game:
     data['language']=lang.currentText()
    else:
     imp=data['Importers']['WWMI']['Importer']
     if imp.get('game_folder') and steam.isChecked()!=(imp.get('game_launch')=='STEAM'):
      root=P(game_dir(imp['game_folder'],False))
      imp['game_folder']=(root.parent if steam.isChecked() and root.name.lower()=='wuthering waves game' else root).as_posix()
     imp.update(game_launch='STEAM' if steam.isChecked() else 'DIRECT',process_timeout=timeout.value(),unlock_fps=fps.isChecked())
     data['Launcher']['auto_update']=native.isChecked()
    backup(path);dump(path,data)
   except Exception as e:status.setText(str(e));return
   self.accept();notify_saved(parent,tr_msg('Настройки сохранены'))
  line=row(extra);line.addStretch();btn(line,tr_msg('Отмена'),self.reject);self.saveBtn=btn(line,tr_msg('Сохранить'),save,'go')
