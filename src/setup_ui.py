from language import EN,tr_msg
from flatui import *
import releases,library,_winapi,recovery
XC=XX/'XXMI Launcher Config.json'
def readcfg(p):
 return json.loads(read(p)) if p.is_file() else {}
def detect(data):
 x=readcfg(XC).get('Importers',{}).get('WWMI',{}).get('Importer',{})
 a=readcfg(CFG).get('games',{}).get('sp',{})
 wu=[data.get('wuPath'),x.get('game_folder')];sp=[data.get('silverPath'),a.get('game_path')]
 for drive in QDir.drives():
  root=P(drive.absoluteFilePath())
  for sub in ['','Program Files','Program Files (x86)']:
   base=root/sub
   wu.extend([base/'Wuthering Waves',base/'Steam/steamapps/common/Wuthering Waves',base/'SteamLibrary/steamapps/common/Wuthering Waves'])
   sp.append(base/'SiPa/SilverPalaceLauncherGlobal/Silver Palace')
 return next((str(g) for p in wu if p for g in (P(p),P(p)/'Wuthering Waves Game') if (g/'Client/Binaries/Win64/Client-Win64-Shipping.exe').is_file()),''),next((str(P(p)) for p in sp if p and (P(p)/'SilverPalaceClient.exe').is_file()),'')
def backup(p):
 if p.exists():
  dest=BASE/'backups'/('settings-'+uuid.uuid4().hex)
  dest.mkdir(parents=True);shutil.copy2(p,dest/p.name)
def bind_silver(game):
 if SANDBOX:
  SP.mkdir(exist_ok=True,parents=True);return
 link=game/'SilverPalace/Content/Paks/AuroraMods'
 if not link.parent.is_dir():raise ValueError(str(link.parent))
 if os.path.lexists(link):
  if link.resolve()!=SP:raise ValueError('Existing AuroraMods: '+str(link.resolve()))
  return
 SP.mkdir(exist_ok=True,parents=True)
 try:_winapi.CreateJunction(str(SP),str(link))
 except OSError as e:
  if e.winerror!=5:raise
  # Only create a new junction in this game's Paks directory, no ACL changes.
  import base64
  quote=lambda x:"'"+str(x).replace("'","''")+"'"
  cmd="$ErrorActionPreference='Stop';New-Item -ItemType Junction -Path "+quote(link)+" -Target "+quote(SP)
  args='-NoProfile -NonInteractive -EncodedCommand '+base64.b64encode(cmd.encode('utf-16le')).decode()
  result=ctypes.windll.shell32.ShellExecuteW(None,'runas',str(P(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),args,None,0)
  if result<=32:raise
  for i in range(60):
   if link.is_junction():break
   time.sleep(.2)
 if link.resolve()!=SP:raise ValueError(str(link))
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

def configure(options,progress=None):
 wu=game_dir(options['wuPath'],False)
 sp=game_dir(options['silverPath'],True)
 names=[]
 if options.get('xxmi',bool(wu)):names.append('XXMI')
 else:wu=''
 if options.get('aurora',bool(sp)):names.append('Aurora')
 else:sp=''
 if options['fix']:names.append(releases.FIX)
 if not names:raise ValueError(phrase('Выбери хотя бы один компонент','Choose at least one component'))
 releases.ready()
 missing=[n for n in names if releases.local(n)=='0.0']
 if missing:releases.install_missing(missing,progress)
 releases.ready()
 if wu:
  cfg=readcfg(XC);imp=cfg['Importers']['WWMI']['Importer']
  if (XX/'WWMI/Mods').resolve()!=WU:raise ValueError('Check WWMI/Mods')
  root=P(wu)
  steam=imp.get('game_launch','STEAM' if 'steamapps' in wu.lower() else 'DIRECT')=='STEAM'
  folder=root.parent if steam and root.name.lower()=='wuthering waves game' else root
  imp.update(game_folder=folder.as_posix(),game_launch='STEAM' if steam else 'DIRECT',importer_folder=str(XX/'WWMI'))
  backup(XC);dump(XC,cfg)
 if sp:
  old=readcfg(CFG).get('games',{}).get('sp',{})
  candidates=[P(sp).parent/'Launcher.exe',P(sp)/'Launcher.exe']
  if P(old.get('game_path') or '.')==P(sp) and old.get('launcher_path'):candidates.insert(0,P(old['launcher_path']))
  launcher=next((str(a) for a in candidates if a.is_file()),'')
  bind_silver(P(sp));cfg=readcfg(CFG);backup(CFG)
  cfg.update(selected_game='sp',app_location=str(AUR),language=cfg.get('language') or ('en' if EN else 'ru'))
  cfg.setdefault('games',{}).setdefault('sp',{}).update(game_path=sp,launcher_path=launcher)
  CFG.parent.mkdir(parents=True,exist_ok=True);dump(CFG,cfg)
 return {k:v for k,v in [('wuPath',wu),('silverPath',sp)] if v}

class Setup(QDialog):
 transfer=Signal(str,int,int)
 def __init__(self,w):
  super().__init__(w);self.host=w;self.job=None
  self.setWindowTitle('Lethargia');self.setMinimumWidth(600);self.resize(660,532)
  self.setStyleSheet('QStackedWidget{border:0} QCheckBox{min-height:24px} QSpinBox{background:#20242c;border:1px solid #434955;border-radius:5px;padding:4px} #picked{color:#a7dfca} #plain{color:#a7b3c5} #step{font-size:19px;padding:0px}')
  l=stack(self,22,12)
  title=row(l);self.heading=label(title,phrase('Установка компонентов','Install components'),'h2',False,1)
  if SANDBOX:label(title,phrase('Тестовый профиль','Test profile'),'dim')
  self.wrap=QWidget();l.addWidget(self.wrap,1);form=stack(self.wrap,0,9)
  location=label(form,phrase('Загрузчики и фиксер устанавливаются в папку хаба','Loaders and the fixer are installed inside Lethargia')+'\n'+str(BASE/'Engines'),'picked',True)
  location.setTextInteractionFlags(Qt.TextSelectableByMouse)
  label(form,phrase('Отметь нужные компоненты. Хаб скачает и установит их, даже если папки игр не указаны.','Select the components to download and install. Game folders are optional.'),'dim',True)
  def tick(parent,title,on):
   b=Tick(title);b.ensurePolished();b.setMinimumWidth(b.sizeHint().width());b.setChecked(on);parent.addWidget(b);return b
  wu,sp=detect(w.prefs)
  self.choices=[];self.fields=[];self.controls=[];self.removers=[]
  def game_row(i,value,name,installed):
   line=row(form);choice=tick(line,name+phrase(' (для ',' (for ')+GAME[i]+')',bool(installed or (value and not w.prefs.get('setupDone'))));line.addStretch()
   self.remove_button(line,i,installed)
   controls=QWidget();r=stack(controls,0,7,True);form.addWidget(controls)
   label(r,phrase('Папка игры','Game folder'),'dim')
   e=QLineEdit(value);e.setClearButtonEnabled(True);e.setPlaceholderText(phrase('Можно оставить пустым','Optional, can be added later'))
   e.setCursorPosition(0);e.setToolTip(value);e.textChanged.connect(e.setToolTip);r.addWidget(e,1)
   def pick():
    result=QFileDialog.getExistingDirectory(self,phrase('Папка игры ','Game folder for ')+GAME[i],e.text())
    if not result:return
    try:e.setText(game_dir(result,i));e.setCursorPosition(0);self.update_summary()
    except ValueError as exc:self.summary.setText(str(exc))
   btn(r,tr_msg('Выбрать'),pick)
   self.choices.append(choice);self.fields.append(e);self.controls.append(controls)
  game_row(0,wu,'XXMI Loader',(XX/'Resources/Bin/XXMI Launcher.exe').is_file())
  game_row(1,sp,'Aurora',AUR.is_file())
  line=row(form);hasfix=(releases.FIXDIR/'manifest.json').is_file()
  self.fix=tick(line,phrase('WuWa Mod Fixer (для исправления модов WuWa)','WuWa Mod Fixer (for WuWa mod repairs)'),bool(hasfix or (wu and not w.prefs.get('setupDone'))));line.addStretch()
  self.remove_button(line,2,hasfix)
  form.addStretch()
  if SANDBOX:label(form,phrase('Тестовая установка не запускает игры и не меняет их папки.','Test mode does not start games or modify game folders.'),'dim',True)
  if not SANDBOX:label(form,phrase('Для Silver Palace хаб создаст в игре ссылку AuroraMods на папку модов.','For Silver Palace, Lethargia adds an AuroraMods link to your mods folder inside the game.'),'dim',True)
  self.summary=label(l,'','dim',True);self.summary.setTextFormat(Qt.PlainText)
  line=row(l);line.addStretch()
  self.cancel=btn(line,tr_msg('Отмена'),self.reject);self.ok=btn(line,tr_msg('Установить и сохранить'),self.apply,'go')
  self.ok.setMinimumWidth(self.ok.sizeHint().width()+10)
  self.transfer.connect(self.show_progress)
  self.collect=lambda:dict(wuPath=self.selected_path(0),silverPath=self.selected_path(1),xxmi=self.choices[0].isChecked(),aurora=self.choices[1].isChecked(),fix=self.fix.isChecked())
  for b in [self.fix,*self.choices]:b.toggled.connect(self.update_summary)
  for e in self.fields:e.textChanged.connect(self.update_summary)
  self.update_summary()
 def remove_button(self,line,i,installed):
  if not installed:return
  status=label(line,phrase('Установлено','Installed'),'picked')
  button=btn(line,phrase('Удалить','Uninstall'),lambda:self.remove_component(i,status,button),'quiet')
 def remove_component(self,i,status,button):
  name=['XXMI','Aurora',releases.FIX][i]
  keep=recovery.uninstall_choice(self,name)
  if keep is None:return
  try:
   recovery.idle(self.host)
   if self.host.checking or not self.host.games.isEnabled():raise ValueError(tr_msg('Дождись завершения проверки'))
   recovery.uninstall(name,keep)
   status.hide();button.hide();[*self.choices,self.fix][i].setChecked(False)
   self.update_summary();self.host.sync_play()
   notify_saved(self,phrase('Удалено, ','Uninstalled, ')+name)
  except Exception as e:alarm(self,e)
 def selected_path(self,i):
  return self.fields[i].text().strip() if self.choices[i].isChecked() else ''
 def update_summary(self,*args):
  for i,control in enumerate(self.controls):
   control.setEnabled(self.choices[i].isChecked())
  names=[name for b,name in zip([*self.choices,self.fix],['XXMI + WWMI','Aurora','WuWa Mod Fixer']) if b.isChecked()]
  self.ok.setEnabled(bool(names))
  present=[(XX/'Resources/Bin/XXMI Launcher.exe').is_file(),AUR.is_file(),(releases.FIXDIR/'manifest.json').is_file()]
  missing=[n for n,b,installed in zip(['XXMI + WWMI','Aurora','WuWa Mod Fixer'],[*self.choices,self.fix],present) if b.isChecked() and not installed]
  self.ok.setText(tr_msg('Установить и сохранить') if missing else tr_msg('Сохранить'))
  if not names:text=phrase('Выбери хотя бы один компонент.','Choose at least one component.')
  elif missing:text=phrase('Будут установлены  —  ','Will install  —  ')+', '.join(missing)
  else:text=phrase('Выбрано','Selected components')+'  —  '+', '.join(names)
  if not SANDBOX and self.selected_path(1) and not os.path.lexists(P(self.selected_path(1))/'SilverPalace/Content/Paks/AuroraMods'):text+=phrase('. Windows может запросить разрешение для AuroraMods.','. Windows may request permission for AuroraMods.')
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
  self.host.prefs.update(res,setupDone=True);dump(BASE/'user.json',self.host.prefs)
  library.gamepaths()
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
  if not (AUR if game else XX/'Resources/Bin/XXMI Launcher.exe').is_file():
   label(extra,phrase('Сначала установи загрузчик в разделе «Установка».','Install the loader first under Installation.'),'dim',True)
   btn(extra,'OK',self.reject);return
  def tick(l,title,on):
   b=Tick(title);b.setChecked(on);l.addWidget(b);return b
  path=CFG if game else XC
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
