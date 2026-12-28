from pathlib import Path
import sys,os,traceback
ROOT=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().parent
if ROOT.name=='src':ROOT=ROOT.parent
os.chdir(ROOT)
if __name__=='__main__' and '--preview-worker' in sys.argv:
 import preview_worker
 preview_worker.run()
 sys.exit()
if __name__=='__main__' and '--mcp' in sys.argv:
 from bridge import serve
 serve();sys.exit()
from widgets import *
from language import EN,tr_msg
from setup_ui import Setup,LauncherSettings
import recovery, downloads
from bookmarks_ui import Bookmarks
from fixer_ui import Fixer,FixTask
from profiles_ui import Profiles
from flatui import *
from compare import Entry,Compare
from feed import Feed,Shield
from importer import install
import mod_sources, map_ui
from PySide6.QtWebEngineCore import QWebEngineProfile,QWebEnginePage,QWebEngineDownloadRequest
from PySide6.QtWebEngineWidgets import QWebEngineView
def logerror(*args):
 with open(BASE/'errors.log','a',encoding='utf8') as f:traceback.print_exception(*args,file=f)
sys.excepthook=logerror
PREF=BASE/'user.json'
DOWNLOADS=P(prefs().get('downloads',str(BASE/'Downloads')))
class Work(QThread):
 result=Signal(object)
 def __init__(self,fn):super().__init__();self.fn=fn
 def run(self):
  try:self.result.emit(self.fn())
  except Exception as e:self.result.emit(e)
class Overlay(QWidget):
 def __init__(self,owner):
  super().__init__(None,Qt.Tool|Qt.WindowStaysOnTopHint|Qt.FramelessWindowHint)
  self.setObjectName('overlay');self.host=owner
  l=stack(self,8,7);r=row(l);handle=label(r,'Lethargia     Alt + Shift + M','mint',False,1);handle.setCursor(Qt.SizeAllCursor);handle.mousePressEvent=lambda e:self.drag(e);btn(r,'×',self.hide,'quiet')
  self.choice=QComboBox();l.addWidget(self.choice);self.choice.activated.connect(self.select)
  self.detail=Detail(owner,True);l.addWidget(self.detail,1)
  self.tip=label(l,tr_msg('Закрой панель и нажми F10 в игре'),'dim',True)
  self.setFixedWidth(391)
 def drag(self,e):
  if e.button()==Qt.LeftButton:self.windowHandle().startSystemMove();e.accept()
 def select(self,i):self.host.select(self.host.groups[i])
 def sync(self):
  self.choice.clear();self.choice.addItems([g[0] for g in self.host.groups])
  if self.host.g:self.choice.setCurrentIndex(self.host.groups.index(self.host.g))
  self.detail.fill(self.host.g,self.host.p)
 def toggle(self):
  if self.isVisible():self.hide();return
  self.host.refresh();self.sync()
  a=QGuiApplication.screenAt(QCursor.pos()).availableGeometry()
  self.setFixedHeight(min(750,a.height()-30));pos=self.host.prefs.get('overlay')
  if pos and QGuiApplication.screenAt(QPoint(*pos)):self.move(*pos)
  else:self.move(a.right()-self.width()-18,a.top()+(a.height()-self.height())//2)
  self.tip.setText(tr_msg('Закрой панель и нажми F10 в игре') if not self.host.game else ('Changes may require a game restart' if EN else 'Может потребоваться перезапуск игры'))
  self.show();self.raise_();self.activateWindow()
 def hideEvent(self,e):
  self.host.prefs['overlay']=[self.x(),self.y()];dump(PREF,self.host.prefs);super().hideEvent(e)
 def keyPressEvent(self,e):
  if e.key()==Qt.Key_Escape:self.hide()
  else:super().keyPressEvent(e)
class GlobalKey(QAbstractNativeEventFilter):
 def nativeEventFilter(self,t,m):
  from ctypes.wintypes import MSG
  if bytes(t).startswith(b'windows'):
   msg=MSG.from_address(int(m))
   if msg.message==0x8000+317:
    QTimer.singleShot(0,self.overlay.host.restoreTray);return True
   if msg.message==0x312 and msg.wParam in (317,318):
    action=self.overlay.toggle if msg.wParam==317 else self.overlay.host.map_overlay.toggle
    QTimer.singleShot(0,action);return True
  return False
class SitePage(QWebEnginePage):
 def acceptNavigationRequest(self,url,kind,main):
  return url.scheme() in ('https','about','blob','data') and not (main and url.scheme()=='data')
 def createWindow(self,t):return self
class Main(Chrome,ReleaseUI,QMainWindow):
 def __init__(self):
  super().__init__();palette_init();self.checking=self.updating=False;self.setWindowFlag(Qt.FramelessWindowHint);self.setAttribute(Qt.WA_TranslucentBackground);self.setWindowTitle('Lethargia');self.setWindowIcon(QIcon(str(BASE/'rounded.ico')))
  self.resize(1440,900);self.setMinimumSize(1080,680)
  self.prefs=json.loads(read(PREF)) if PREF.exists() else {}
  self.prefs.setdefault('favorites',[])
  self.prefs.setdefault('autoInstall',False)
  (BASE/'Browser').mkdir(exist_ok=True)
  for folder in (SP,WU,BASE/'history',BASE/'backups'):folder.mkdir(exist_ok=True,parents=True)
  self.prefs.setdefault('links',[])
  dump(PREF,self.prefs);DOWNLOADS.mkdir(parents=True,exist_ok=True)
  self.game=0;self.groups=[];self.g=self.p=None;self.tiles=[];self.filter=0;self.page=0;self.browser=None;self.worker=None;self.pending_imports=[];self.locked=False
  root=MatteRoot();root.setObjectName("matte");root.setAttribute(Qt.WA_StyledBackground);self.setCentralWidget(root);vertical=stack(root,0,0);self.barTop=Bar(self);vertical.addWidget(self.barTop);l=row(vertical,0)
  if SANDBOX:self.setWindowTitle('Lethargia Test')
  self.hint=self.barTop.status;self.games=self.barTop.game;self.play=self.barTop.play;self.mode=self.barTop.mode
  side=panel(l,'sidebar',8,8);side.parentWidget().setFixedWidth(54);side.addStretch()
  self.nav=[]
  for i,(name,tip) in enumerate([('dashboard',tr_msg('Библиотека')),('banana','GameBanana'),('file_download',tr_msg('Загрузки')),('link',tr_msg('Ссылки'))]):
   self.nav.append(iconbtn(side,name,tip,partial(self.showpage,(0,2,3,4)[i]),True,23))
  self.map_button=iconbtn(side,'','Map' if EN else 'Карта',partial(self.showpage,6),True,23)
  self.map_button.setIcon(map_ui.map_icon())
  self.maps=None
  self.map_overlay=map_ui.MapOverlay(self)
  self.map_slot=None
  side.addStretch()
  iconbtn(side,'library_books',tr_msg('Пресеты модов'),self.profiles)
  self.fixbtn=iconbtn(side,'build',tr_msg('Исправить моды WuWa'),self.open_fixer)
  iconbtn(side,'folder',tr_msg('Папка модов'),lambda:shell([WU,SP][self.game]))
  iconbtn(side,'keyboard',tr_msg('Быстрая панель, Alt + Shift + M'),lambda:self.overlay.toggle())
  iconbtn(side,'account_circle','About and credits' if EN else 'О программе и авторах',self.credits)
  iconbtn(side,'settings',tr_msg('Настройки'),self.settings)
  self.center=QStackedWidget();self.center.setObjectName("workspace");l.addWidget(self.center,1)
  self.home=QWidget();self.center.addWidget(self.home);h=stack(self.home,0,0,True)
  mid=panel(h,'sideList',11,9);mid.parentWidget().setFixedWidth(250);line=row(mid)
  label(line,tr_msg('Персонажи'),'h2',False,1);self.createFolder=iconbtn(line,'add',tr_msg('Создать папку персонажа'),self.make_folder,size=21);iconbtn(line,'refresh',tr_msg('Обновить библиотеку'),self.refresh,size=19)
  self.stats=label(mid,'','dim',True)
  self.search=QLineEdit();self.search.setPlaceholderText(tr_msg('Персонаж или мод'));self.search.setClearButtonEnabled(True);self.search.textChanged.connect(self.render);mid.addWidget(self.search)
  self.filterbtn=[];self.filters=QComboBox();self.filters.addItems([tr_msg('Все персонажи'),tr_msg('Активные'),tr_msg('Избранное'),tr_msg('Конфликты')]);self.filters.activated.connect(self.filterby);mid.addWidget(self.filters)
  self.sc=QScrollArea();self.sc.setWidgetResizable(True);self.sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);mid.addWidget(self.sc,1)
  self.content=QWidget();self.grid=QGridLayout(self.content);self.grid.setAlignment(Qt.AlignTop);self.grid.setSpacing(1);self.grid.setContentsMargins(0,0,7,0);self.sc.setWidget(self.content)
  self.detail=Compare(self);h.addWidget(self.detail,1)
  self.web=QWidget();self.center.addWidget(self.web);self.webl=stack(self.web,14,7)
  self.downloads=QWidget();self.center.addWidget(self.downloads);self.dl=stack(self.downloads,24,12)
  self.feed=Feed(self);self.center.addWidget(self.feed)
  self.overlay=Overlay(self);self.hot=GlobalKey();self.hot.overlay=self.overlay;QApplication.instance().installNativeEventFilter(self.hot)
  self.registered=not SANDBOX and ctypes.windll.user32.RegisterHotKey(None,317,0x4005,ord('M'))
  self.map_registered=not SANDBOX and ctypes.windll.user32.RegisterHotKey(None,318,0x4005,ord('K'))
  self.map_tip=('Map overlay' if EN else 'Карта поверх игры')+' — Alt + Shift + K'
  if not self.map_registered and not SANDBOX:self.map_tip+=' ('+('shortcut in use' if EN else 'сочетание занято')+')'
  self.map_button.setToolTip(self.map_tip)
  self.hint.setText('TEST' if SANDBOX else '' if self.registered else tr_msg('Alt + Shift + M занято'))

  self.reflow=QTimer(self);self.reflow.setSingleShot(True);self.reflow.timeout.connect(self.layoutgrid)
  self.change(0);self.showpage(0);QTimer.singleShot(100,self.layoutgrid)
  QShortcut(QKeySequence('Ctrl+F'),self,activated=self.search.setFocus)
  QShortcut(QKeySequence('Ctrl+R'),self,activated=self.refresh)
 def change(self,i,want=None):
  self.map_overlay.hide()
  self.games.setCurrentIndex(i);self.game=i;self.g=self.p=None;self.overlay.hide();self.search.clear();self.filter=0
  self.fixbtn.setVisible(i==0)
  self.barTop.clean.setChecked(False)
  self.mode.clear();self.mode.addItems(['Aurora'] if i else ['DX11, XXMI',tr_msg('DX12, Позже')])
  if not i:self.mode.model().item(1).setEnabled(False)
  self.refresh(want);self.showpage(0)
 def profiles(self):
  if self.validating() or self.worker and self.worker.isRunning() or self.jobs_busy():return alarm(self,tr_msg('Дождись завершения установки'))
  self.refresh()
  try:
   d=Profiles(self)
   if d.exec():self.refresh();self.status.setText(tr_msg('Пресет применён. Для возврата нажми «Отменить».'))
   d.deleteLater()
  except Exception as e:alarm(self,e)
 def open_fixer(self):
  if self.game:return
  if self.validating() or self.worker and self.worker.isRunning() or self.jobs_busy():return alarm(self,tr_msg('Дождись завершения установки'))
  self.refresh()
  if self.updating or self.checking or self.validating():return alarm(self,tr_msg('Дождись завершения проверки'))
  if not (BASE/"Engines/WuWaFixer/manifest.json").is_file():return self.setup_ui()
  dialog=Fixer(self);dialog.exec();dialog.deleteLater()
  self.refresh()
 def jobs_busy(self):
  return bool(getattr(self,'jobs',{}) or self.pending_imports or self.worker is not None)
 def make_folder(self):
  name,ok=QInputDialog.getText(self,tr_msg('Новая папка'),tr_msg('Имя персонажа или группы'))
  if not ok:return
  try:
   folder=new_group(name,self.game)
   self.search.clear();self.filter=0;self.prefs['last']=folder.name;self.p=None;self.refresh()
   dump(PREF,self.prefs);self.status.setText(tr_msg('Папка создана'))
  except Exception as e:alarm(self,e)
 def fav(self,g):return str(g[1]/g[0]) in self.prefs['favorites']
 def star(self,g):
  f=self.prefs['favorites'];v=str(g[1]/g[0]);f.remove(v) if v in f else f.append(v);dump(PREF,self.prefs);self.render();self.detail.fill(g,self.p);QTimer.singleShot(0,self.scrollto)
 def sync_libraries(self):
  global WU,SP
  WU=P(self.prefs.get('wu',str(BASE/'Mods/WuWa')))
  SP=P(self.prefs.get('sp',str(BASE/'Mods/SilverPalace')))
  for name in ('library','widgets','importer','compare','profiles_ui','fixer_ui','menu_maker','modelcover','flatui','releases','setup_ui'):
   if name in sys.modules:
    sys.modules[name].WU=WU;sys.modules[name].SP=SP
 def sync_play(self):
  clean=self.barTop.clean.isChecked()
  self.mode.setEnabled(not clean)
  self.barTop.clean.setEnabled(self.games.isEnabled() and not self.updating)
  ready=play_ready(self.game,self.prefs,clean)
  self.play.setEnabled(ready and self.games.isEnabled() and not self.updating and self.mode.currentIndex()==0)
  tip=''
  if SANDBOX:tip='Game launch is disabled in this test profile.' if EN else 'Запуск отключён в тестовом профиле.'
  elif not ready and clean:tip='Select the game folder in Settings → Installation.' if EN else 'Укажи папку игры в разделе «Настройки → Установка».'
  elif not ready:tip='Open Settings → Installation to connect the game and its loader.' if EN else 'Подключи игру и загрузчик в разделе «Настройки → Установка».'
  self.play.setToolTip(tip)
 def refresh(self,want=None):
  self.sync_play()
  want=want or self.p;self.groups=scan(self.game)
  g=next((x for x in self.groups if want in x[2]),None)
  if not g:g=next((x for x in self.groups if x[0]==self.prefs.get('last','')),self.groups[0] if self.groups else None)
  self.g=g;self.p=want if g and want in g[2] else (next((p for p in g[2] if active(p)),g[2][0] if g[2] else None) if g else None)
  count=sum(len(x[2]) for x in self.groups);on=sum(active(p) for x in self.groups for p in x[2]);conf=sum(self.conflict(g) for g in self.groups)
  self.stats.setText((f'{count} mods, {on} enabled' if EN else f'Модов {count}, активно {on}')+((f'\nGroups with conflicts, {conf}' if EN else f'\nКонфликты в группах: {conf}') if conf else ''))
  self.render();self.detail.fill(g,self.p);QTimer.singleShot(0,self.scrollto)
  if self.game and self.prefs.get('showIcons',True):self.feed.silver_icons()
  if self.overlay.isVisible():self.overlay.sync()
 def scrollto(self):
  for x in self.tiles:
   if getattr(x,'g',None)==self.g:self.sc.ensureWidgetVisible(x)
 def conflict(self,g):return not self.game and g[1] not in (WU,SP) and sum(active(a) for a in g[2])>1
 def select(self,g,p=None):
  self.prefs["last"]=g[0];dump(PREF,self.prefs)
  self.g=g;self.p=p or next((p for p in g[2] if active(p)),g[2][0] if g[2] else None);self.detail.fill(g,self.p)
  for t in self.tiles:
   if isinstance(t,Entry):t.picked=t.g==g;t.update()
  if self.overlay.isVisible():self.overlay.sync()
 def filterby(self,i):self.filter=i;self.render()
 def render(self,*args):
  self.filters.setCurrentIndex(self.filter)
  clear(self.grid);self.tiles=[];q=self.search.text().lower().strip()
  for g in self.groups:
   n,d,items=g
   if q not in (' '.join([n,d.name]+[title(p) for p in items])).lower():continue
   if self.filter==1 and not any(active(p) for p in items) or self.filter==2 and not self.fav(g) or self.filter==3 and not self.conflict(g):continue
   tile=Entry(g,self.g==g,self.fav(g));tile.setContextMenuPolicy(Qt.CustomContextMenu);tile.customContextMenuRequested.connect(lambda pos,t=tile,a=g:self.icon_menu(t,a,pos));tile.clicked.connect(lambda _,a=g:self.select(a));self.tiles.append(tile)

  if not self.tiles:
   w=QLabel(tr_msg('Нет совпадений') if self.groups else tr_msg('Нет модов'));w.setObjectName('dim');w.setWordWrap(True);self.tiles=[w]
  self.layoutgrid();self.sc.verticalScrollBar().setValue(0)
 def icon_menu(self,t,g,pos):
  m=QMenu(self);choose=m.addAction('Choose folder icon' if EN else 'Выбрать иконку папки')
  reset=m.addAction('Automatic icon' if EN else 'Подобрать автоматически')
  token=group_token(g);icons=self.prefs.setdefault('folderIcons',{});reset.setEnabled(token in icons)
  remove=None
  if g[1] not in (WU,SP):
   m.addSeparator();remove=m.addAction('Remove folder' if EN else 'Удалить папку')
  action=m.exec(t.mapToGlobal(pos))
  if remove is not None and action==remove:return recovery.remove_ui(self,g[1],True)
  if not action:return
  if action==choose:
   file=QFileDialog.getOpenFileName(self,choose.text(),'','Images (*.png *.webp *.jpg *.jpeg *.ico)')[0]
   if not file:return
   try:
    if P(file).stat().st_size>16000000 or QImageReader(file).read().isNull():raise ValueError('Invalid image' if EN else 'Ошибка изображения')
    dest=BASE/'covers/icons'/(uuid.uuid4().hex+P(file).suffix.lower());dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(file,dest);icons[token]=dest.name
   except Exception as exc:return alarm(self,exc)
  else:icons.pop(token,None)
  dump(PREF,self.prefs);self.render()
 def resizeEvent(self,e):
  if hasattr(self,'reflow'):self.reflow.start(80)
  super().resizeEvent(e)
 def layoutgrid(self):
  while self.grid.count():self.grid.takeAt(0)
  for i,w in enumerate(self.tiles):self.grid.addWidget(w,i,0)
  self.detail.arrange()
 def toggle(self,p):
  try:
   if p.parent==WU and active(p) and QMessageBox.question(self,tr_msg('Общий мод'),tr_msg('Отключить ')+title(p)+tr_msg('? От него могут зависеть другие моды.'))!=QMessageBox.Yes:return
   dest=switch(p);self.refresh(dest);self.status.setText((tr_msg('Включено, ') if active(dest) else tr_msg('Выключено, '))+title(dest)+(tr_msg('   /   В игре нажми F10') if not self.game else (('   /   Restart Silver Palace if the change is not visible.' if EN else '   /   Если мод не появился, перезапусти Silver Palace.') if running(1) else '')))
  except Exception as e:alarm(self.overlay if self.overlay.isVisible() else self,e)
 def revert(self):
  try:self.refresh(undo());self.status.setText(tr_msg('Переключение отменено'))
  except Exception as e:alarm(self,e)
 def launch(self):
  try:
   self.refresh()
   if self.mode.currentIndex()!=0:return
   if not self.play.isEnabled():return
   clean=self.barTop.clean.isChecked()
   if not clean and any(self.conflict(g) for g in self.groups) and QMessageBox.question(self,tr_msg('Конфликт модов'),tr_msg('В одной группе включены несколько скинов. Запустить как есть?'))!=QMessageBox.Yes:return
   start(self.game,clean);self.play.setEnabled(False);self.games.setEnabled(False);self.barTop.clean.setEnabled(False);self.play.setText(tr_msg('Запуск…'));self.deadline=time.monotonic()+120;QTimer.singleShot(2000,self.checkrun)
  except Exception as e:alarm(self,e)
 def checkrun(self):
  if running(self.game):
   self.deadline=0;self.play.setText(tr_msg('Игра запущена'));QTimer.singleShot(3000,self.checkrun)
  elif time.monotonic()<self.deadline:QTimer.singleShot(2000,self.checkrun)
  else:
   if self.deadline:
    self.hint.setText(('Check the game launcher' if EN else 'Проверь лаунчер игры') if self.barTop.clean.isChecked() else tr_msg('Запуск не подтверждён. Проверь Steam и журнал загрузчика.'))
   self.play.setText(tr_msg('Играть'));self.games.setEnabled(True);self.sync_play()
 def setup_ui(self):
  if self.updating or self.checking or self.jobs_busy() or self.validating() or self.worker and self.worker.isRunning():return alarm(self,tr_msg('Дождись завершения проверки'))
  try:Setup(self).exec()
  except Exception as e:alarm(self,e)
 def credits(self):
  import hub_update
  dialog=QDialog(self)
  dialog.setWindowTitle('About Lethargia' if EN else 'О Lethargia')
  dialog.setMinimumWidth(540)
  layout=stack(dialog,20,12)
  title=row(layout)
  label(title,'Lethargia','title',False,1)
  label(title,hub_update.installed(),'dim')
  label(layout,'Created by leftbygod' if EN else 'Автор проекта — leftbygod','strong')
  repo='https://github.com/'+hub_update.REPO
  links=row(layout)
  for text,url in [('GitHub · leftbygod','https://github.com/leftbygod'),
                   ('Source code' if EN else 'Исходный код',repo),
                   ('Releases' if EN else 'Релизы',repo+'/releases'),
                   ('Report a bug' if EN else 'Сообщить об ошибке',repo+'/issues')]:
   btn(links,text,lambda url=url:QDesktopServices.openUrl(QUrl(url)))
  label(layout,'Credits' if EN else 'Авторы и источники','cap')
  for subject,credit in [
   ('XXMI · WWMI · XXMI Updater','SpectrumQT'),
   ('Aurora','Daturaxoxo · Aurora Team'),
   ('WuWa Mod Fixer','Moonholder'),
   ('3DMigoto · Deviare-InProcess','3DMigoto contributors · Nektra'),
   ('Interface and preview inspiration' if EN else 'Идеи интерфейса и превью','Nahida Desktop · myparsleycat'),
   ('Maps' if EN else 'Карты','WuWaBase · Silver Palace Interactive Map'),
   ('Mod catalog' if EN else 'Каталог модов','GameBanana'),
   ('Icons and fonts' if EN else 'Иконки и шрифты','Google Material Icons · Twemoji · Nunito · Great Vibes')]:
   line=row(layout)
   label(line,subject,'dim',False,1)
   label(line,credit,'',True,2)
  actions=row(layout)
  btn(actions,'Full credits' if EN else 'Полный список авторов',
      lambda:QDesktopServices.openUrl(QUrl(repo+'/blob/main/THIRD_PARTY_NOTICES.md')))
  if (BASE/'Licenses').is_dir():
   btn(actions,'Licenses' if EN else 'Лицензии',lambda:shell(BASE/'Licenses'))
  actions.addStretch()
  btn(actions,tr_msg('Закрыть'),dialog.accept)
  dialog.exec()
  dialog.deleteLater()
 def settings(self):
  global DOWNLOADS
  import library,widgets,importer,_winapi
  d=QDialog(self);d.setWindowTitle(tr_msg('Настройки'));d.setMinimumWidth(615);l=stack(d,18,8)
  r=row(l);label(r,GAME[self.game],'h2',False,1)
  helptext=(tr_msg('Папка модов Silver Palace. Связь с игрой настраивается в мастере.') if self.game else ('Choose the WuWa mods folder. New character folders are created directly inside it.' if EN else 'Выбери папку модов WuWa. Новые папки персонажей создаются прямо в ней.'))+'\n'+str(SP if self.game else WU)
  iconbtn(r,'help',helptext,lambda:QMessageBox.information(d,tr_msg('Папки модов'),helptext),size=19)
  def preferences():
   if self.updating or self.checking or self.jobs_busy() or self.validating() or self.worker and self.worker.isRunning():return alarm(d,tr_msg('Дождись завершения проверки'))
   try:LauncherSettings(d,self.game).exec()
   except Exception as e:alarm(d,e)
  r=row(l);btn(r,'Installation' if EN else 'Установка',lambda:(d.reject(),self.setup_ui()))
  btn(r,('Settings for ' if EN else 'Настройки ')+('Aurora' if self.game else 'XXMI'),preferences)
  r.addStretch();language=CenterCombo();language.setMinimumWidth(132);language.addItems(['Русский','English']);language.setCurrentIndex(int(self.prefs.get('language','en')=='en'));r.addWidget(language)
  language.setToolTip(tr_msg('Язык изменится после перезапуска'))
  paths=[]
  for name,path in [(tr_msg('Папка модов'),SP if self.game else WU),(tr_msg('Загрузки'),DOWNLOADS)]:
   label(l,name,'cap');r=row(l);edit=QLineEdit(str(path));paths.append(edit);r.addWidget(edit,1)
   def pick(edit=edit):
    val=QFileDialog.getExistingDirectory(d,tr_msg('Выбор папки'),edit.text())
    if val:edit.setText(val)
   btn(r,tr_msg('Выбрать'),pick)
  def detect():
   if SANDBOX:return
   if self.game:candidates=[SPLINK.resolve(),BASE/'Mods/SilverPalace']
   else:
    candidates=[WU,BASE/'Mods/WuWa']
    try:candidates.insert(0,(wwmi_dir(loader_root(0))/'Mods').resolve())
    except (OSError,ValueError,KeyError,AttributeError,TypeError):pass
    for drive in QDir.drives():
     root=P(drive.absoluteFilePath())
     candidates.extend([root/'XXMI/Mods',root/'XXMI/WWMI/Mods',root/'WWMI/Mods'])
    for config in [P(os.getenv('APPDATA'))/'XXMI Launcher/XXMI Launcher Config.json',*[(P(x.absoluteFilePath())/'XXMI Launcher/XXMI Launcher Config.json') for x in QDir.drives()]]:
     if config.is_file():
      try:
       f=P(json.loads(read(config))['Importers']['WWMI']['Importer']['importer_folder']);candidates.append((config.parent/f/'Mods').resolve())
      except Exception:pass
   found=list(dict.fromkeys(str(a.resolve()) for a in candidates if a.is_dir()))
   if not found:return alarm(d,tr_msg('Библиотека не найдена'))
   path,ok=QInputDialog.getItem(d,tr_msg('Автопоиск'),tr_msg('Библиотека'),found,0,False)
   if ok:paths[0].setText(path);paths[1].setText(str(BASE/'Downloads'))
  if SANDBOX:
   for edit in paths:edit.setReadOnly(True)
  else:btn(l,tr_msg('Найти автоматически'),detect)
  label(l,tr_msg('Браузер и обновления'),'cap')
  checks={}
  for k,txt,default in [('colorPreview','Color previews (beta)' if EN else 'Цветные превью (бета)',True),('showIcons','Show character icons' if EN else 'Показывать иконки персонажей',True),('shield',tr_msg('Блокировать рекламные домены'),True),('inspectMods',tr_msg('Проверять новые моды WuWa без изменений'),True),('checkOnOpen',tr_msg('Проверять обновления при запуске'),True),('autoInstall',tr_msg('Устанавливать обновления без запроса'),False)]:
   c=Tick(txt);c.setCursor(Qt.PointingHandCursor);c.setChecked(self.prefs.get(k,default));checks[k]=c;l.addWidget(c)
  checks['autoInstall'].toggled.connect(lambda on:checks['checkOnOpen'].setChecked(True) if on else None)
  checks['checkOnOpen'].toggled.connect(lambda on:checks['autoInstall'].setChecked(False) if not on else None)
  import releases
  xxmi,wwmi=engine_versions()
  import hub_update
  r=row(l)
  versions=stack(space=3)
  r.addLayout(versions,1)
  if hub_update.installed():label(versions,'Lethargia '+hub_update.installed(),'dim')
  label(versions,'XXMI '+xxmi+'     WWMI '+wwmi+'     Aurora '+releases.display('Aurora')+tr_msg('     Фиксер ')+releases.display(releases.FIX),'dim',True)
  check_text='Check for updates' if EN else 'Проверить обновления'
  def check_updates():
   if self.checking or self.updating:
    return alarm(d,tr_msg('Дождись завершения проверки'))
   check.setEnabled(False)
   check.setText('Checking…' if EN else 'Проверка…')
   self.scan_releases(True,d)
   self.scanjob.finished.connect(check_finished)
  def check_finished():
   check.setText(check_text)
   check.setEnabled(True)
  check=btn(r,check_text,check_updates)
  check.setMinimumWidth(check.sizeHint().width())
  r.setAlignment(check,Qt.AlignBottom)
  r=row(l);btn(r,'Removed mods' if EN else 'Удалённые моды',lambda:recovery.restore_ui(self,d));btn(r,tr_msg('Резервные копии'),lambda:recovery.options(self,d));btn(r,tr_msg('Отмена'),d.reject);btn(r,tr_msg('Сохранить'),d.accept,'go')
  if not d.exec():return
  try:
   if self.updating or getattr(self,'jobs',{}) or self.worker and self.worker.isRunning():raise ValueError(tr_msg('Дождись установки'))
   root,dl=[P(w.text().strip()) for w in paths]
   if SANDBOX:root,dl=[WU,SP][self.game],DOWNLOADS
   for path in [root,dl]:
    if not path.is_absolute() or path.parent==path or not path.is_dir() or path.resolve()!=path:raise ValueError(tr_msg('Выбери существующую локальную папку без ссылок'))
   if (root!=[WU,SP][self.game]) and (running(self.game) or not self.games.isEnabled()):raise ValueError(tr_msg('Сначала закрой игру'))
   if self.game and root!=SP:
    if os.path.lexists(SPLINK) and root!=SPLINK.resolve():raise ValueError(tr_msg('AuroraMods подключена к ')+str(SPLINK.resolve())+tr_msg('. Для смены привязки потребуются права администратора.'))
   other=WU if self.game else SP
   if root.is_relative_to(other) or other.is_relative_to(root) or BASE.is_relative_to(root) or root.is_relative_to(BASE/'Engines') or root.is_relative_to(BASE/'backups'):
    raise ValueError('Choose a separate mod library.' if EN else 'Выбери отдельную папку библиотеки.')
   for p in (root,other):
    if dl.is_relative_to(p) or p.is_relative_to(dl):raise ValueError(tr_msg('Загрузки нужно хранить отдельно от модов'))
   if not self.game and root!=WU and loader_root(0)!=XX:
    raise ValueError('Use the Mods folder configured in XXMI.' if EN else 'Используй папку Mods из настроек XXMI.')
   if not self.game and root!=WU and (XX/'WWMI').is_dir():
    link=XX/'WWMI/Mods'
    if not link.is_junction() or link.resolve()!=WU:raise ValueError(tr_msg('Проверь связь XXMI с библиотекой'))
    old=BASE/'backups'/('link-'+uuid.uuid4().hex)
    tmp=link.with_name('pending-'+uuid.uuid4().hex)
    _winapi.CreateJunction(str(root),str(tmp))
    if tmp.resolve()!=root:raise ValueError(tr_msg('Не удалось подключить папку'))
    link.rename(old)
    try:tmp.rename(link)
    except Exception:old.rename(link);raise
   lang='en' if language.currentIndex() else 'ru'
   changed=lang!=self.prefs.get('language','en')
   self.prefs['language']=lang
   self.prefs.update({k:c.isChecked() for k,c in checks.items()});self.prefs['downloads']=str(dl);self.prefs[['wu','sp'][self.game]]=str(root)
   dump(PREF,self.prefs);DOWNLOADS=dl
   self.sync_libraries()
   if self.browser:self.shield.enabled=self.prefs['shield']
   self.change(self.game)
   notify_saved(self,tr_msg('Настройки сохранены')+('  /  '+tr_msg('Язык изменится после перезапуска') if changed else ''))
  except Exception as e:alarm(self,e)
 def site(self,url):
  self.page=5;self.center.setCurrentWidget(self.web);self.catalog(5);self.browser.setUrl(QUrl(url))
 def place_map(self,layout,game):
  if self.maps is None:self.maps=map_ui.Maps(self)
  if layout.indexOf(self.maps)<0:layout.addWidget(self.maps)
  self.maps.shortcut_hint.setVisible(layout is self.map_slot)
  if getattr(self.maps,'current',None)!=game:self.maps.show_game(game)
  self.maps.show()
 def showpage(self,i):
  if i==0 and self.page!=0:self.refresh()
  self.page=i
  for j,b in enumerate(self.nav):b.setChecked(i==(0,2,3,4)[j])
  self.map_button.setChecked(i==6)
  if i==6:
   if self.map_slot is None:
    page=QWidget();self.map_slot=stack(page,0,0);self.center.addWidget(page)
   self.map_overlay.hide()
   self.center.setCurrentWidget(self.map_slot.parentWidget())
   self.place_map(self.map_slot,self.game)
   return
  self.center.setCurrentIndex([0,1,3,2,1][i])
  if i==2:self.feed.showgame(self.game)
  if i==4:self.catalog(i)
  if i==3:self.listfiles()
 def add(self):
  types=tr_msg('Моды (*.zip *.7z *.rar *.pak)')
  if self.game:types+=';;SPF (mod.ini *.spf.ini)'
  f,_=QFileDialog.getOpenFileName(self,tr_msg('Добавить мод'),str(DOWNLOADS),types)
  if f:self.importfile(P(f))
 def importfile(self,f,prepare=False):
  game=self.game;d=QDialog(self);d.setMinimumWidth(495);d.setWindowTitle(tr_msg('Установка мода'));l=stack(d,20,11)
  label(l,tr_msg('Добавить мод'),'h2');label(l,GAME[game]+'  /  '+f.name,'dim',True)
  label(l,tr_msg('Папка назначения'),'cap');box=QComboBox();l.addWidget(box)
  entries=[(n,d) for n,d,a in self.groups if d!=SP]+[(tr_msg('Общие'),SP)] if game else [(n,d) for n,d,a in self.groups if d!=WU]+[(tr_msg('Общие'),WU)]
  box.addItems([n for n,_ in entries]);box.setCurrentIndex(next((i for i,(_,folder) in enumerate(entries) if self.g and folder==self.g[1]),0))
  loc=label(l,entries[box.currentIndex()][1],'dim',True);box.currentIndexChanged.connect(lambda i:loc.setText(str(entries[i][1])))
  def makegroup():
   new,ok=QInputDialog.getText(d,tr_msg('Новая группа'),tr_msg('Имя персонажа или группы'))
   if not ok or not new.strip():return
   try:
    path=new_group(new,game);new=path.name
    self.refresh()
    entries.append((new,path));box.addItem(new);box.setCurrentIndex(len(entries)-1)
   except Exception as e:alarm(d,e)
  btn(l,tr_msg('Новая папка'),makegroup,'quiet')
  label(l,tr_msg('Имя папки'),'cap');name=QLineEdit(f.stem);l.addWidget(name)
  label(l,tr_msg('После установки мод будет выключен'),'dim',True)
  btn(l,tr_msg('Скачать и установить') if prepare else tr_msg('Распаковать'),d.accept,'go')
  if not d.exec():return
  folder=entries[box.currentIndex()][1];value=name.text()
  if prepare:return folder,value
  self.unpackmod(f,folder,value,game)
 def unpackmod(self,f,folder,value,game,origin=''):
  policy=self.prefs.get('downloadPolicy','keep')
  self.pending_imports.append((f,folder,value,game,origin,policy))
  if self.worker is None:self.next_import()
 def next_import(self):
  if self.worker is not None:
   self.worker.wait();self.worker.deleteLater();self.worker=None
  if not self.pending_imports:return
  f,folder,value,game,origin,policy=self.pending_imports.pop(0)
  def import_with_source():
   stamp=downloads.identity(f,DOWNLOADS) if policy in ('removed','delete') else None
   path=install(f,folder,value,game)
   cards=silver_packages(path) if game else [path]
   try:values=mod_sources.discover(path,origin)
   except (ValueError,OSError):values={'author':'','url':'','resource':''}
   warning=''
   if stamp and cards:
    try:downloads.finish(f,DOWNLOADS,stamp,policy)
    except (OSError,ValueError) as error:warning=str(error)
   return path,cards,values,warning
  self.worker=Work(import_with_source)
  self.worker.result.connect(self.installed);self.worker.finished.connect(self.next_import)
  self.worker.start();self.hint.setText(tr_msg('Распаковка…'))
 def installed(self,result):
  self.hint.setText('TEST' if SANDBOX else '' if self.registered else tr_msg('Клавиши заняты'))
  if isinstance(result,Exception):return alarm(self,result)
  result,cards,values,warning=result
  if warning:
   alarm(self,ui_pair('Mod installed. Download cleanup failed.','Мод установлен. Не удалось очистить загрузку.')+'\n'+warning)
  if cards:
   for card in cards:self.prefs.setdefault('modSources',{})[mod_sources.source_key(card)]=values.copy()
   dump(PREF,self.prefs)
   if not values['url']:mod_sources.source_dialog(self,cards[0],values)
  self.change(int(result.is_relative_to(SP)),cards[0] if cards else result)
  self.status.setText(tr_msg('Добавлено. Выбери мод и нажми «Включить».'))
  if not self.pending_imports and not self.game and result.parent!=WU and self.prefs.get('inspectMods',True) and not self.updating and not self.validating() and not running(0):
   import releases
   if releases.version(releases.local(releases.FIX))>=(4,0,1):
    job=FixTask(self,result,['--dry-run']);self.checkmod=job
    self.status.setText(tr_msg('Добавлено. Проверяю мод без изменения файлов…'))
    def complete():
     if self.game:return
     msg=tr_msg('Проверка не завершена') if not job.ok else tr_msg('Есть возможные исправления. Открой ключ слева.') if job.changes else tr_msg('Изменений не предложено') if job.summary.get('success_count') else tr_msg('Нет подтверждённых исправлений')
     self.status.setText(clean(result)+' — '+msg)
    job.finished.connect(complete);job.start()
 def validating(self):
  return hasattr(self,'checkmod') and self.checkmod.isRunning()
 def listfiles(self):
  clear(self.dl);l=self.dl;r=row(l);label(r,tr_msg('Загрузки'),'title',False,1)
  iconbtn(r,'settings',ui_pair('Download settings','Настройки загрузок'),lambda:downloads.options(self,DOWNLOADS))
  btn(r,tr_msg('Открыть папку'),partial(shell,DOWNLOADS));btn(r,tr_msg('Из файла'),self.add)

  a=area(l)
  for f,info in downloads.files(DOWNLOADS):
   hl=row(a);label(hl,f.name,'strong',True,1);label(hl,f'{info.st_size/1e6:.1f} MB','dim');btn(hl,tr_msg('Установить'),partial(self.importfile,f))
  if not a.count():label(a,tr_msg('Здесь появятся скачанные архивы'),'dim')
  a.addStretch()
 def catalog(self,i):
  if not self.browser:
   self.profile=QWebEngineProfile('lethargia',self)
   self.shield=Shield(self.profile);self.shield.enabled=self.prefs.get('shield',True);self.profile.setUrlRequestInterceptor(self.shield)
   self.profile.setPersistentStoragePath(str(BASE/'Browser/webdata'))
   self.gb=QWebEngineProfile('gamebanana',self)
   self.gb.setPersistentStoragePath(str(BASE/'Browser/gb-session'))
   self.gb.setCachePath(str(BASE/'Browser/gb-cache'));self.gb.setHttpCacheMaximumSize(96*1024*1024)
   self.gb.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
   self.gb.setUrlRequestInterceptor(self.shield);self.gb.downloadRequested.connect(self.download)
   self.profile.setCachePath(str(BASE/'Browser/webcache'));self.profile.setHttpCacheMaximumSize(192*1024*1024)
   self.profile.downloadRequested.connect(self.download)
   self.bar=row(self.webl)
   self.addr=label(self.webl,'','dim')
   self.browser=QWebEngineView(self.web);self.webl.addWidget(self.browser,1)
   self.browser.urlChanged.connect(lambda u:self.addr.setText(shorten(u.toString().split('?')[0],700,13)))
   self.note=label(self.webl,'','dim',True);self.jobs={}
   self.books=Bookmarks(self,SitePage,PREF);self.webl.insertWidget(self.webl.indexOf(self.note),self.books,1)
  self.books.setVisible(i==4);self.browser.setVisible(i!=4);self.addr.setVisible(i!=4);self.note.clear()
  if i==4:
   clear(self.bar);return
  desired=self.gb if i==5 else self.profile
  if self.browser.page().profile()!=desired:self.browser.setPage(SitePage(desired,self.browser))
  clear(self.bar);r=self.bar
  btn(r,tr_msg('Назад'),self.browser.back);btn(r,tr_msg('Обновить'),self.browser.reload);self.note.clear()
  btn(r,tr_msg('К каталогу'),lambda:self.showpage(2));r.addStretch();btn(r,tr_msg('Выйти из GameBanana'),lambda:self.browser.setUrl(QUrl('https://gamebanana.com/members/account/logout')))
  btn(r,tr_msg('Браузер'),self.external)
 def external(self):
  u=self.browser.url()
  if u.scheme()=='https':QDesktopServices.openUrl(u)
 def download(self,req):
  name=P(req.suggestedFileName()).name
  if P(name).suffix.lower() not in downloads.EXTENSIONS or os.path.isreserved(name) or ':' in name:
   self.note.setText(tr_msg('Разрешены только ZIP, 7z, RAR и PAK. Программа не запускает файлы с сайта.'));req.cancel();return
  target=self.importfile(P(name),True)
  if not target:req.cancel();return
  if (DOWNLOADS/name).exists():name=uuid.uuid4().hex[:6]+'-'+name
  req.setDownloadDirectory(str(DOWNLOADS));req.setDownloadFileName(name)
  page=req.page()
  origin=page.url().toString(QUrl.FullyEncoded) if page else ''
  self.jobs[req.id()]=(req,self.game,target,origin)
  req.receivedBytesChanged.connect(lambda:self.hint.setText(f'Downloaded {req.receivedBytes()/1e6:.0f} MB' if EN else f'Загружено {req.receivedBytes()/1e6:.0f} МБ'))
  req.isFinishedChanged.connect(lambda:self.finished(req,name));req.accept()
 def finished(self,req,name):
  if not req.isFinished():return
  _,game,target,origin=self.jobs.pop(req.id());self.hint.setText('')
  if req.state()==QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
   if game!=self.game:self.change(game)
   self.unpackmod(DOWNLOADS/name,*target,game,origin)
  else:alarm(self,tr_msg('Загрузка прервана: ')+req.interruptReasonString())
 def enableTray(self):
  if not QSystemTrayIcon.isSystemTrayAvailable():return
  self.tray=QSystemTrayIcon(self.windowIcon(),self);self.tray.setToolTip('Lethargia')
  menu=QMenu(self);self.trayMenu=menu
  menu.addAction(tr_msg('Открыть Lethargia'),self.restoreTray)
  menu.addAction(tr_msg('Быстрая панель'),self.overlay.toggle)
  menu.addAction(self.map_tip,self.map_overlay.toggle)
  menu.addSeparator();menu.addAction(tr_msg('Выйти'),self.quitTray)
  self.tray.setContextMenu(menu)
  self.tray.activated.connect(lambda action:self.restoreTray() if action in (QSystemTrayIcon.Trigger,QSystemTrayIcon.DoubleClick) else None)
  self.tray.show()
 def restoreTray(self):
  QTimer.singleShot(100,self.show_update_result)
  if hasattr(self,'retention'):QTimer.singleShot(800,lambda:recovery.scheduled(self))
  if getattr(self,'wasMaximized',False):self.showMaximized()
  else:self.showNormal()
  self.raise_();self.activateWindow()
 def minimizeToTray(self):
  if not hasattr(self,'tray') or not QSystemTrayIcon.isSystemTrayAvailable():
   self.showMinimized();return
  self.wasMaximized=self.isMaximized()
  self.overlay.hide();self.map_overlay.hide();self.hide()
 def quitTray(self):
  self.exiting=True
  if self.close():
   self.tray.hide();QApplication.quit()
  else:self.exiting=False;self.restoreTray()
 def closeEvent(self,e):
  if any(d.job is not None for d in self.findChildren(Setup)):e.ignore();return
  if self.validating():e.ignore();self.hint.setText(tr_msg('Дождись окончания проверки мода'));return
  if self.checking or self.updating:e.ignore();self.hint.setText(tr_msg('Дождись завершения обновления'));return
  if self.jobs_busy():e.ignore();alarm(self,tr_msg('Дождись завершения загрузки и установки'));return
  self.overlay.hide()
  self.map_overlay.hide()
  if hasattr(self,'tray'):self.tray.hide()
  if self.registered:ctypes.windll.user32.UnregisterHotKey(None,317)
  if self.map_registered:ctypes.windll.user32.UnregisterHotKey(None,318)
  if self.browser:self.books.view.page().deleteLater();self.browser.page().deleteLater();self.browser.deleteLater()
  if self.maps:self.maps.dispose()
  e.accept()
  if hasattr(self,'tray'):QTimer.singleShot(0,QApplication.quit)

if __name__=='__main__':
 app=QApplication(sys.argv);app.setStyle('Fusion');app.setStyleSheet(CSS)
 if '--ui-check' in sys.argv:
  (BASE/'work').mkdir(exist_ok=True)
  import releases,modelcover
  with tempfile.TemporaryDirectory() as temp:
   PREF=P(temp)/'test.json';dump(PREF,prefs())
   test=Main();test.setAttribute(Qt.WA_DontShowOnScreen);test.show();app.processEvents()
   profiles=Profiles(test)
   if '--color-check' in sys.argv:
    report=[]
    for name,d,mods in test.groups:
     for p in mods:
      try:report.append([name,p.name,str(modelcover.build(p,True) or '')])
      except Exception as e:report.append([name,p.name,'error '+repr(e)])
    dump(BASE/'work/color-check.json',report)
   modelcount=sum(bool(modelcover.build(p)) for n,d,a in test.groups for p in a) if '--model-check' in sys.argv else None
   dlg=Fixer(test);result=test.grab(QRect(0,0,500,165))
   result.save(str(BASE/'work/matte-final.png'))
   dump(BASE/'work/ui-check.json',dict(groups=len(test.groups),models=modelcount,rows=profiles.items.count(),fixer=dlg.ver,icon=test.windowIcon().isNull(),alpha=result.toImage().pixelColor(100,145).alpha()))
   if '--silver-check' in sys.argv:
    test.change(1)
    stats=[]
    for group in test.groups:
     for p in group[2]:
      stats.append(dict(name=title(p),portrait=bool(portrait(group)),render=bool(modelcover.build(p)),color=bool(modelcover.build(p,True)) if '--color-check' in sys.argv else None,keys=[k[1] for k in info(p)[1]]))
    dump(BASE/'work/silver-check.json',stats)
   dlg.close();test.close()
  sys.exit()
 lock=QLockFile(str(BASE/'instance.lock'))
 if not lock.tryLock(0):
  ctypes.windll.user32.FindWindowW.restype=ctypes.c_void_p
  hwnd=ctypes.windll.user32.FindWindowW(None,'Lethargia')
  if hwnd:ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd),0x8000+317,0,0)
  sys.exit()
 (BASE/'backups').mkdir(exist_ok=True)
 win=Main()
 if '--selftest' in sys.argv:
  win.setAttribute(Qt.WA_DontShowOnScreen);win.show();win.layoutgrid();win.grab().save(str(BASE/'compiled.png'));win.showpage(4);bookCount=win.books.list.count();win.showpage(2)
  def proof():
   win.grab().scaledToWidth(1000,Qt.SmoothTransformation).save(str(BASE/'feedtest.png'))
   dump(BASE/'selftest.json',dict(bookmarks=bookCount,groups=len(win.groups),cardHeight=win.feed.grid.itemAt(0).widget().height() if win.feed.grid.count() else 0,updateStatus=win.hint.text(),cards=win.feed.grid.count(),cats=len(win.feed.rows),engine=(XX/'Resources/Bin/XXMI Launcher.exe').is_file()));win.close();app.quit()
  QTimer.singleShot(5500,proof)
 else:
  app.setWindowIcon(QIcon(str(BASE/'rounded.ico')))
  app.pointer=PointerFilter(app);app.installEventFilter(app.pointer)
  if not SANDBOX and getattr(sys,'frozen',False):
   try:
    import pinning
    pinning.window(int(win.winId()),BASE)
    app.aboutToQuit.connect(lambda:pinning.window(int(win.winId()),BASE,True))
   except OSError:pass
  win.enableTray();win.show()
  win.retention=QTimer(win);win.retention.timeout.connect(lambda:recovery.scheduled(win))
  win.retention.start(3600000);QTimer.singleShot(4000,lambda:recovery.scheduled(win))
  if not SANDBOX:
   def maintain_previews():
    import compare
    if compare.jobs or win.jobs_busy():QTimer.singleShot(30000,maintain_previews)
    else:
     import threading
     threading.Thread(target=compare.preview_worker.worker,daemon=True).start()
   QTimer.singleShot(60000,maintain_previews)
  if not win.prefs.get('setupDone'):QTimer.singleShot(100,win.setup_ui)
  elif win.prefs.get('checkOnOpen',True):QTimer.singleShot(350,win.scan_releases)
 sys.exit(app.exec())
