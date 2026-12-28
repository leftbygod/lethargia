from language import EN,tr_msg
from widgets import *
from PySide6.QtNetwork import QNetworkCookie
def palette_init():
 QFontDatabase.addApplicationFont(str(BASE/'flat/Nunito.ttf'))
 QApplication.instance().setFont(QFont('Nunito',10))
def art(name,color='#c1c2c9'):
 pm=QPixmap(str(BASE/'flat'/(name+'.png')))
 if not pm.isNull():
  painter=QPainter(pm);painter.setCompositionMode(QPainter.CompositionMode_SourceIn);painter.fillRect(pm.rect(),QColor(color));painter.end()
 return pm
def iconbtn(l,name,tip,cb,check=False,size=21):
 b=btn(l,'',cb,'tool',check);b.setToolTip(tip);b.setAccessibleName(tip);b.setFixedSize(38,38)
 ic=QIcon(art(name));ic.addPixmap(art(name,'#f4f4f5'),QIcon.Normal,QIcon.On);b.setIcon(ic);b.setIconSize(QSize(size,size))
 return b
class CenterCombo(QComboBox):
 def __init__(self,*args):
  super().__init__(*args);self.setCursor(Qt.PointingHandCursor)
 def showPopup(self):
  if self.count()<2:return
  m=QMenu(self);m.setAttribute(Qt.WA_DeleteOnClose)
  m.setStyleSheet('QMenu{background:#202125;border:1px solid #393a41;padding:4px;color:#ececf0;font:13px Nunito} QMenu::item{padding:9px 16px 9px 12px;border-radius:4px} QMenu::item:selected{background:#363842} QMenu::item:disabled{color:#93949c}')
  m.setFixedWidth(self.width())
  for i in range(self.count()):
   a=m.addAction(self.fontMetrics().elidedText(self.itemText(i),Qt.ElideMiddle,self.width()-50).replace("&","&&"));a.setEnabled(self.model().item(i).isEnabled())
   if i==self.currentIndex():a.setIcon(QIcon(art('check')))
   a.triggered.connect(lambda checked=False,j=i:self.choose(j))
  m.setCursor(Qt.PointingHandCursor);m.aboutToHide.connect(lambda:QTimer.singleShot(0,self.refreshPointer))
  m.popup(self.mapToGlobal(QPoint(0,self.height()+5)))
 def refreshPointer(self):
  w=QApplication.widgetAt(QCursor.pos())
  if isinstance(w,(QAbstractButton,QComboBox)):w.setCursor(Qt.PointingHandCursor)
 def choose(self,i):
  self.setCurrentIndex(i);self.activated.emit(i)
 def paintEvent(self,e):
  p=QStylePainter(self);opt=QStyleOptionComboBox();self.initStyleOption(opt);txt=opt.currentText;opt.currentText=''
  p.drawComplexControl(QStyle.CC_ComboBox,opt);p.setPen(self.palette().color(QPalette.ButtonText))
  r=self.rect()
  if not self.isEnabled() and self.property('direct'):
   txt='Direct' if EN else 'Напрямую'
  elif self.count()>1:
   r=r.adjusted(0,0,-15,0);p.drawPixmap(self.width()-24,(self.height()-16)//2,16,16,art('expand_more'))
  p.drawText(r,Qt.AlignCenter,self.fontMetrics().elidedText(txt,Qt.ElideMiddle,r.width()-14))
 def addItems(self,values):
  super().addItems(values)
  for i in range(self.count()):self.setItemData(i,Qt.AlignCenter,Qt.TextAlignmentRole)
class WindowButton(QPushButton):
 def __init__(self,parent,action,cb,tip):
  super().__init__(parent);self.setCursor(Qt.PointingHandCursor);self.action=action;self.setObjectName('exit' if action==2 else 'win');self.setFixedSize(40,40);self.setAccessibleName(tip);self.setToolTip(tip);self.clicked.connect(lambda _:cb())
 def paintEvent(self,e):
  super().paintEvent(e)
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setPen(QPen(QColor('#d2d3d9'),1.35,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin));p.translate(self.width()/2,self.height()/2)
  if self.action==0:p.drawLine(-6,0,6,0)
  elif self.action==1:
   if self.window().isMaximized():
    p.drawRoundedRect(QRectF(-6,-3.5,9.5,9.5),1,1);p.drawPolyline(QPolygonF([QPointF(-3,-5),QPointF(-3,-6),QPointF(6,-6),QPointF(6,3),QPointF(5,3)]))
   else:p.drawRoundedRect(QRectF(-5.5,-5.5,11,11),1,1)
  else:p.drawLine(-5,-5,5,5);p.drawLine(-5,5,5,-5)
  p.end()
class Portrait(QWidget):
 def __init__(self):
  super().__init__();self.setFixedSize(60,56);self.pix=QPixmap(str(BASE/'flat/portrait.png')).scaled(160,160,Qt.KeepAspectRatio,Qt.SmoothTransformation)
 def paintEvent(self,e):
  p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
  r=QRectF(11,10,42,42);clip=QPainterPath();clip.addRoundedRect(r,10,10)
  p.save();p.setClipPath(clip);p.drawPixmap(r,self.pix,QRectF(self.pix.rect()));p.restore()
  p.end()
class MatteRoot(QWidget):
 def paintEvent(self,e):
  super().paintEvent(e)
  painter=QPainter(self)
  top=QRect(0,0,self.width(),56)
  left=QRect(0,56,54,self.height()-56)
  for rect in (top,left):painter.fillRect(rect,QColor(21,27,25,100 if self.window().property("hasBlur") else 238))
  painter.fillRect(QRect(54,56,self.width()-54,self.height()-56),QColor(21,22,24,255))
  painter.setClipRegion(QRegion(top).united(QRegion(left)))
  halo=QRadialGradient(QPointF(32,31),102)
  for stop,alpha in ((0,128),(.21,96),(.36,56),(.52,25),(.73,6),(1,0)):
   halo.setColorAt(stop,QColor(254,113,49,alpha))
  painter.fillRect(QRect(0,0,130,130),halo);painter.end()
class Bar(QFrame):
 def __init__(self,w):
  super().__init__();self.host=w;self.setObjectName('bar');self.setFixedHeight(56)
  l=stack(self,0,8,True);l.setContentsMargins(0,0,8,0);logo=Portrait();l.addWidget(logo);l.addSpacing(4)
  self.game=CenterCombo();self.game.addItems(GAME);self.game.setMinimumWidth(186);self.game.activated.connect(w.change);l.addWidget(self.game)
  self.status=label(l,'','dim',False,1);self.status.setAlignment(Qt.AlignCenter)
  self.clean=Tick('Without mods' if EN else 'Без модов')
  self.clean.setCursor(Qt.PointingHandCursor)
  self.clean.setToolTip('Launch the game without a mod loader' if EN else 'Запустить игру без загрузчика модов')
  self.clean.toggled.connect(w.sync_play);l.addWidget(self.clean);l.addSpacing(2)
  self.mode=CenterCombo();self.mode.setProperty("direct",True);self.mode.setMinimumWidth(132);l.addWidget(self.mode)
  self.play=btn(l,tr_msg('Играть'),w.launch,'go');self.play.setMinimumWidth(90);l.addSpacing(14)
  for control in (self.game,self.mode,self.play):control.setFixedHeight(32)
  for i,(cb,tip) in enumerate([(w.minimizeToTray,tr_msg('Свернуть в трей')),(self.maximize,tr_msg('Развернуть')),(w.minimizeToTray,tr_msg('Скрыть в трей'))]):
   l.addWidget(WindowButton(self,i,cb,tip))
 def maximize(self):
  if self.host.isMaximized():self.host.showNormal()
  else:self.host.showMaximized()
 def mouseDoubleClickEvent(self,e):
  if e.button()==Qt.LeftButton:self.maximize()
 def mousePressEvent(self,e):
  if e.button()==Qt.LeftButton:self.window().windowHandle().startSystemMove()
class ResizeFrame:
 def nativeEvent(self,t,msg):
  if bytes(t).startswith(b'windows'):
   from ctypes.wintypes import MSG
   m=MSG.from_address(int(msg))
   if m.message==0x84 and not self.isMaximized():
    pos=self.mapFromGlobal(QCursor.pos());x,y=pos.x(),pos.y()
    edge=5;a=1 if x<edge else 2 if x>=self.width()-edge else 0
    b=1 if y<edge else 2 if y>=self.height()-edge else 0
    if a or b:return True,((0,10,11),(12,13,14),(15,16,17))[b][a]
  return super().nativeEvent(t,msg)

class Chrome(ResizeFrame):
 def showEvent(self,e):
  super().showEvent(e)
  if hasattr(self,'updateResult'):QTimer.singleShot(100,self.show_update_result)
  try:
   value=ctypes.c_int(2)
   ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.winId())),33,ctypes.byref(value),4)
  except OSError:pass
  try:
   class CompositionData(ctypes.Structure):
    _fields_=[('attribute',ctypes.c_int),('ptr',ctypes.c_void_p),('size',ctypes.c_size_t)]
   # WCA_ACCENT_POLICY, acrylic blur with dark navy tint (ABGR).
   policy=(ctypes.c_uint*4)(4,2,0x10191B15,0)
   data=CompositionData(19,ctypes.addressof(policy),ctypes.sizeof(policy))
   ok=ctypes.windll.user32.SetWindowCompositionAttribute(ctypes.c_void_p(int(self.winId())),ctypes.byref(data))
  except (AttributeError,OSError):ok=False
  self.setProperty("hasBlur",bool(ok))
  self.update()
class Tick(QCheckBox):
 def sizeHint(self):
  hint=super().sizeHint()
  fm=QFontMetricsF(self.font())
  return QSize(max(hint.width(),int(max(fm.horizontalAdvance(self.text()),fm.boundingRect(self.text()).width()))+48),max(24,hint.height()))
 def minimumSizeHint(self):return self.sizeHint()
 def paintEvent(self,e):
  p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
  y=(self.height()-18)//2;on=self.isChecked()
  p.setPen(QPen(QColor('#b9c9ed' if on or self.underMouse() else '#747782'),1.4));p.setBrush(QColor('#aec2ec' if on else '#17181a'));p.drawRoundedRect(1,y,17,17,4,4)
  if on:p.drawPixmap(QRect(2,y+1,15,15),art('check','#181a20'))
  p.setPen(QColor('#e4e4e8'));p.drawText(self.rect().adjusted(28,0,0,0),Qt.AlignLeft|Qt.AlignVCenter|Qt.TextSingleLine,self.text());p.end()
 def hitButton(self,p):return self.rect().contains(p)
class ReleaseUI:
 def scan_releases(self,manual=False,dialog=None):
  import releases,hub_update
  if self.updating or self.checking:return
  self.update_dialog=dialog
  self.checking=True;self.hint.setText(tr_msg('Проверка обновлений…'))
  def check_all():
   changes,errors=releases.check()
   try:app=hub_update.check()
   except Exception as error:
    errors.append('Lethargia — '+str(error));app=None
   return changes,errors,app
  self.scanjob=WorkLocal(check_all);self.scanjob.done.connect(self.checked);self.manual=manual;self.scanjob.start()
 def checked(self,result):
  self.checking=False;self.hint.clear()
  parent=QApplication.activeModalWidget() or self
  dialog=self.update_dialog
  self.update_dialog=None
  if isinstance(result,Exception):
   self.hint.setText(tr_msg('Ошибка проверки'));self.hint.setToolTip(str(result))
   if self.manual:alarm(parent,result)
   return
  changes,errors,app=result
  if app:
   import hub_update
   hub_update.offer(self,app,dialog)
   if self.checking or self.manual:return
  if errors:self.hint.setText(tr_msg('Проверены не все обновления'));self.hint.setToolTip('\n'.join(errors))
  if not changes:
   if self.manual and not app:QMessageBox.information(parent,tr_msg('Обновления'),'\n'.join(errors) or tr_msg('Все компоненты обновлены.'))
   return
  summary='\n'.join(('XXMI Launcher' if n=='XXMI' else n)+'    '+v+'  →  '+nv for n,v,nv,a in changes)
  if self.manual or not self.prefs.get('autoInstall',False):
   if QMessageBox.question(parent,tr_msg('Обновления'),tr_msg('Обновить компоненты?\n\n')+summary)!=QMessageBox.Yes:return
  elif running(0) or running(1) or self.jobs_busy() or self.validating() or self.worker and self.worker.isRunning() or QApplication.activeModalWidget():
   self.hint.setText(tr_msg('Обновления отложены до следующего запуска'));return
  import releases
  self.updating=True;self.fixbtn.setEnabled(False);self.play.setDisabled(True);self.hint.setText(tr_msg('Установка обновлений…'))
  self.updatejob=WorkLocal(lambda:releases.install_all(changes));self.updatejob.done.connect(self.updated);self.updatejob.start()
 def updated(self,res):
  self.updating=False;self.fixbtn.setEnabled(True);self.sync_play();self.hint.clear()
  self.updateResult=res
  self.show_update_result()
 def show_update_result(self):
  if not hasattr(self,'updateResult'):return
  if not self.isVisible() or self.isMinimized():return
  res=self.updateResult;del self.updateResult
  parent=QApplication.activeModalWidget() or self
  if isinstance(res,Exception):alarm(parent,res)
  else:QMessageBox.information(parent,tr_msg('Обновления'),('Update complete' if EN else 'Обновление завершено')+'\n\n'+str(res).replace(', ','\n'))
class WorkLocal(QThread):
 done=Signal(object)
 def __init__(self,fun):super().__init__();self.fun=fun
 def run(self):
  try:self.done.emit(self.fun())
  except Exception as e:self.done.emit(e)
