from language import EN,tr_msg
from library import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from functools import partial
from style import CSS

def stack(parent=None,margin=0,space=8,h=False):
 l=(QHBoxLayout if h else QVBoxLayout)(parent);l.setContentsMargins(margin,margin,margin,margin);l.setSpacing(space);return l
def row(l,space=8):
 r=stack(space=space,h=True);l.addLayout(r);return r
def panel(l,name='',margin=0,space=8,stretch=0):
 w=QFrame();w.setObjectName(name);l.addWidget(w,stretch);return stack(w,margin,space)
def label(l,text,name='',wrap=False,stretch=0):
 w=QLabel();w.setTextFormat(Qt.PlainText);w.setText(str(text));w.setObjectName(name);w.setWordWrap(wrap);w.setMinimumWidth(0);l.addWidget(w,stretch);return w
def btn(l,text,cb,name='',check=False):
 b=QPushButton(text);b.setObjectName(name);b.setCursor(Qt.PointingHandCursor);b.setCheckable(check);b.clicked.connect(lambda _:cb());l.addWidget(b);return b
class PreviewArrow(QAbstractButton):
 def __init__(self,direction,slide):
  super().__init__();self.direction=direction;self.setFixedSize(32,26)
  self.setCursor(Qt.PointingHandCursor);self.setFocusPolicy(Qt.StrongFocus)
  text=tr_msg('Назад' if direction<0 else 'Далее')
  self.setAccessibleName(text);self.setToolTip(text)
  self.clicked.connect(lambda:slide(direction))
 def enterEvent(self,e):super().enterEvent(e);self.update()
 def leaveEvent(self,e):super().leaveEvent(e);self.update()
 def paintEvent(self,e):
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
  if self.underMouse() or self.isDown() or self.hasFocus():
   p.setPen(Qt.NoPen);p.setBrush(QColor(193,211,255,42 if self.isDown() else 23))
   p.drawRoundedRect(self.rect(),6,6)
  pen=QPen(QColor('#ffffff' if self.underMouse() else '#c6cbd6'),1.8)
  pen.setJoinStyle(Qt.RoundJoin);pen.setCapStyle(Qt.RoundCap);p.setPen(pen);p.setBrush(Qt.NoBrush)
  dx=self.direction*2
  p.drawPolyline(QPolygonF([QPointF(16-dx,9),QPointF(16+dx,13),QPointF(16-dx,17)]));p.end()

def preview_pager(layout,slide):
 bar=QFrame();bar.setObjectName('previewPager');bar.setAttribute(Qt.WA_NoMousePropagation)
 bar.setStyleSheet('QFrame#previewPager {background:rgba(255,255,255,9);border:1px solid rgba(255,255,255,21);border-radius:8px;}')
 layout.addWidget(bar,0,Qt.AlignHCenter)
 line=stack(bar,2,0,True);line.addWidget(PreviewArrow(-1,slide))
 count=label(line,'');count.setFixedWidth(54);count.setAlignment(Qt.AlignCenter)
 count.setStyleSheet('color:#c3c8d2;font-size:12px;background:transparent;border:none;padding:0;')
 line.addWidget(PreviewArrow(1,slide))
 return bar,count

def area(l,space=9):
 a=QScrollArea();a.setWidgetResizable(True);a.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);w=QWidget();a.setWidget(w);l.addWidget(a,1);return stack(w,0,space)
def clear(l):
 while l.count():
  i=l.takeAt(0)
  if i.widget():i.widget().hide();i.widget().deleteLater()
  elif i.layout():clear(i.layout())
def shell(path):os.startfile(str(path))
def alarm(w,e):QMessageBox.warning(w,'Lethargia',str(e)[:800])
def font(n,bold=False):
 f=QFont('Nunito');f.setPixelSize(n);f.setWeight(QFont.DemiBold if bold else QFont.Normal);return f
def shorten(s,width,n=14):
 return QFontMetrics(font(n,True)).elidedText(s,Qt.ElideRight,width)
def emblem():
 return QIcon(str(BASE/'rounded.ico')).pixmap(128,128)
pics={}
def image_for(path):
 if not path:return QPixmap()
 try:info=path.stat()
 except OSError:return QPixmap()
 k=(str(path),info.st_size,info.st_mtime_ns)
 if k not in pics:
  r=QImageReader(str(path));s=r.size()
  if not s.isValid() or s.width()*s.height()>50000000:return QPixmap()
  if max(s.width(),s.height())>600:r.setScaledSize(s.scaled(600,600,Qt.KeepAspectRatio))
  pics[k]=QPixmap.fromImage(r.read())
 return pics[k]
class Tile(QAbstractButton):
 def __init__(self,g,picked,favorite):
  super().__init__();self.g=g;self.picked=picked;self.fav=favorite
  n,d,items=g;self.on=[p for p in items if active(p)];self.p=(self.on or items)[0]
  self.pic=image_for(portrait(g));self.setCursor(Qt.PointingHandCursor)
  self.setFixedHeight(173);self.setMinimumWidth(145);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
  self.setToolTip(n+'\n'+'\n'.join(('●  ' if active(p) else '○  ')+title(p) for p in items))
 def paintEvent(self,e):
  n,d,items=self.g;w=self.width();h=self.height();p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
  path=QPainterPath();path.addRoundedRect(QRectF(1,1,w-2,h-2),14,14);p.setClipPath(path)
  p.fillRect(self.rect(),QColor('#232b36' if self.underMouse() else '#1c212a'))
  box=QRect(0,0,w,115)
  glow=QRadialGradient(w/2,50,w*.7);glow.setColorAt(0,QColor('#506776' if self.on else '#424857'));glow.setColorAt(1,QColor('#1c212a'));p.fillRect(box,glow)
  if not self.pic.isNull():
   pm=self.pic.scaled(round(108*self.devicePixelRatioF()),round(108*self.devicePixelRatioF()),Qt.KeepAspectRatio,Qt.SmoothTransformation);pm.setDevicePixelRatio(self.devicePixelRatioF())
   p.save();p.setClipRect(box,Qt.IntersectClip);p.drawPixmap(int((w-pm.deviceIndependentSize().width())/2),int((115-pm.deviceIndependentSize().height())/2),pm);p.restore()
  else:
   gr=QLinearGradient(0,0,w,115);gr.setColorAt(0,QColor('#294746'));gr.setColorAt(1,QColor('#302e4d'));p.fillRect(box,gr)
   p.setPen(QColor('#89d8cd'));p.setFont(font(37,True));p.drawText(box,Qt.AlignCenter,n[:2].upper())
  if not self.on:p.fillRect(box,QColor(11,14,24,38))
  gr=QLinearGradient(0,99,0,116);gr.setColorAt(0,QColor(28,33,42,0));gr.setColorAt(1,QColor(28,33,42,110));p.fillRect(box,gr)
  p.setPen(Qt.NoPen);p.setBrush(QColor(10,16,24,206));p.drawRoundedRect(10,10,31,23,9,9)
  p.setBrush(QColor('#ffc073' if len(self.on)>1 and d!=SP else '#85f1c9' if self.on else '#9ca5b5'));p.drawEllipse(21,17,9,9)
  p.setFont(font(15,True));p.setPen(QColor('#f2f5fb'));p.drawText(13,138,shorten(n,w-49,15))
  p.setFont(font(12));p.setPen(QColor('#acb7c8'));p.drawText(13,158,shorten(title(self.p) if self.on else tr_msg('Выключено'),w-24,12))
  p.drawText(QRect(w-38,119,24,25),Qt.AlignRight|Qt.AlignVCenter,str(len(items)))
  if self.fav:p.setFont(font(20));p.setPen(QColor('#ffdb90'));p.drawText(w-32,29,'★')
  if True:
   p.setPen(QPen(QColor('#89ebcd' if self.picked else '#627388' if self.underMouse() else '#343e4c'),2 if self.picked else 1));p.setBrush(Qt.NoBrush);p.drawPath(path)
  p.end()
class Detail(QWidget):
 def __init__(self,owner,small=False):
  super().__init__();self.owner=owner;self.small=small;self.setObjectName('detail');self.setAttribute(Qt.WA_StyledBackground)
  self.setFixedWidth(350 if not small else 375)
  self.root=stack(self,16,10)
 def fill(self,g,p):
  r=self.root;clear(r)
  if not g:
   if not self.owner.game:label(r,tr_msg('Выбери персонажа'),'dim');r.addStretch();return
   label(r,'SILVER PALACE','cap');label(r,'Aurora  2.4.1','h2')

   label(r,tr_msg('ПАПКА МОДОВ'),'cap');label(r,SP,'mint',True)
   btn(r,tr_msg('Добавить архив'),self.owner.add,'go');btn(r,tr_msg('Открыть GameBanana'),lambda:self.owner.showpage(2));r.addStretch();return
  name,d,items=g
  if not items:
   label(r,name,'h2');label(r,tr_msg('Пока нет модов'),'dim');r.addStretch();return
  head=row(r);label(head,name,'h2',True,1)
  if not self.small:btn(head,'★' if self.owner.fav(g) else '☆',lambda:self.owner.star(g),'quiet')
  if d not in (WU,SP) and sum(active(a) for a in items)>1:label(r,tr_msg('Включено несколько скинов. Отключи лишние.'),'warn',True)
  label(r,tr_msg('МОДЫ    /    ')+str(len(items)),'cap')
  body=area(r)
  if not self.small:
   images=pictures(p)
   token=str(p.parent/clean(p))
   cover=self.owner.prefs.get('covers',{}).get(token)
   if cover and P(cover).is_file():images.insert(0,P(cover))
   chosen=self.owner.prefs.setdefault('previews',{}).get(token,'')
   pos=next((j for j,a in enumerate(images) if a.name==chosen),0)
   if images:
    v=QPushButton();v.setFixedHeight(182);v.setCursor(Qt.PointingHandCursor);v.setToolTip(tr_msg('Открыть крупно'));body.addWidget(v)
    def zoom():
     z=QDialog(self);z.setWindowTitle(title(p));l=stack(z,10);a=label(l,'');a.setAlignment(Qt.AlignCenter)
     size=self.screen().availableSize()*.81
     a.setPixmap(QPixmap(str(images[pos])).scaled(size,Qt.KeepAspectRatio,Qt.SmoothTransformation));z.exec()
    v.clicked.connect(zoom)
    def slide(delta):
     nonlocal pos
     pos=(pos+delta)%len(images)
     if delta:
      self.owner.prefs['previews'][token]=images[pos].name;dump(BASE/'user.json',self.owner.prefs)
     if len(images)>1:count.setText(f'{pos+1} / {len(images)}')
     v.setIcon(QIcon(image_for(images[pos])));v.setIconSize(QSize(268,160))
    if len(images)>1:controls,count=preview_pager(body,slide)
    slide(0)
   else:label(body,tr_msg('Нет превью'),'dim')
   def choose():
    path,_=QFileDialog.getOpenFileName(self,tr_msg('Выбрать обложку'),str(p if p.is_dir() else p.parent),tr_msg('Изображения (*.jpg *.png *.webp *.jpeg)'))
    if path:
     self.owner.prefs.setdefault('covers',{})[token]=path;self.owner.prefs['previews'][token]=P(path).name;dump(BASE/'user.json',self.owner.prefs);self.fill(g,p)
   btn(body,tr_msg('Выбрать обложку'),choose,'quiet')
  for a in items:
   b=btn(body,shorten(title(a),227)+(tr_msg('   Вкл') if active(a) else ''),partial(self.owner.select,g,a),'row',True)
   b.setToolTip(str(a));b.setChecked(a==p)
  label(body,title(p),'strong',True)
  if not active(p) and d not in (WU,SP) and any(active(a) for a in items):label(body,tr_msg('При включении заменит текущий скин группы.'),'dim',True)
  btn(body,tr_msg('Выключить мод') if active(p) else tr_msg('Включить мод'),partial(self.owner.toggle,p),'go')
  slot,keys=info(p)
  if keys:
   label(body,tr_msg('ПЕРЕКЛЮЧАТЕЛИ    /    ')+str(len(keys)),'cap')
   if p.is_dir() and not any(k[0]==0 for k in keys):label(body,tr_msg('Панель не найдена'),'dim',True)
   for rank,key,text,file,src in keys:
    hl=row(body)
    t=label(hl,text,'mint' if rank==0 else 'dim',True,1);t.setToolTip(file+'\n'+src)
    key_widget(hl,self.owner,self.window(),p,key,text,file,src,True)

  body.addStretch()
  actions=row(r);btn(actions,tr_msg('Папка'),partial(shell,p if p.is_dir() else p.parent),'quiet')
  if p.is_dir():btn(actions,tr_msg('Открыть INI'),partial(self.edit,p),'quiet')
  btn(actions,tr_msg('Отменить'),self.owner.revert,'quiet').setToolTip(tr_msg('Отменить последнее переключение'))
 def edit(self,p):
  opts=list(inis(p))
  if not opts:return alarm(self,tr_msg('Нет активных INI'))
  f,ok=QInputDialog.getItem(self,tr_msg('Настройки мода'),tr_msg('Сохраним копию перед открытием'),[str(x.relative_to(p)) for x in opts],0,False)
  if ok:
   src=p/f;safe(src,WU);dest=BASE/'backups'/uuid.uuid4().hex/src.relative_to(WU);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
   subprocess.Popen([str(P(os.environ['WINDIR'])/'notepad.exe'),str(src)])

class Welcome(QWidget):
 def __init__(self):
  super().__init__();self.setMinimumHeight(390);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
  art=P(os.environ['APPDATA'])/'SilverPalaceLauncherGlobal/template/localization/ru_RU/assets'
  self.pic=QPixmap(str(next(art.glob('*2560*.jpg'),'')))
 def paintEvent(self,e):
  p=QPainter(self);w=self.width();h=self.height();p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
  path=QPainterPath();path.addRoundedRect(QRectF(0,0,w,h),18,18);p.setClipPath(path);p.fillRect(self.rect(),QColor('#223049'))
  if not self.pic.isNull():
   pix=self.pic.scaled(w,h,Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation);p.drawPixmap((w-pix.width())//2,(h-pix.height())//2,pix)
  gr=QLinearGradient(0,h*.36,0,h);gr.setColorAt(0,QColor(11,14,24,0));gr.setColorAt(1,QColor(11,14,24,250));p.fillRect(self.rect(),gr)
  p.setFont(font(14,True));p.setPen(QColor('#99f2d9'));p.drawText(28,h-95,'AURORA    /    01')
  p.setFont(font(30,True));p.setPen(Qt.white);p.drawText(27,h-55,'Silver Palace')
  p.setFont(font(14));p.drawText(28,h-25,tr_msg('Добавь первый мод из каталога или с диска.'));p.end()


class DialogCaption(QWidget):
 def __init__(self,owner):
  super().__init__(owner)
  from flatui import WindowButton
  self.caption=QLabel(self);self.caption.setAttribute(Qt.WA_TransparentForMouseEvents)
  self.caption.setStyleSheet('font-weight:600;color:#dedfe3;')
  self.x=WindowButton(self,2,owner.reject,'Close' if EN else 'Закрыть')
  self.x.setAutoDefault(False);self.x.setFocusPolicy(Qt.NoFocus)
  self.logo=QPixmap(str(BASE/'flat/portrait.png'))
  owner.windowTitleChanged.connect(self.update_text)
 def update_text(self,*args):
  self.caption.setText(self.caption.fontMetrics().elidedText(self.window().windowTitle(),Qt.ElideRight,self.caption.width()))
 def resizeEvent(self,event):
  self.x.move(self.width()-44,2);self.caption.setGeometry(48,0,max(0,self.width()-98),44);self.update_text()
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
  p.fillRect(self.rect(),QColor('#1d2221'))
  glow=QRadialGradient(QPointF(24,22),79);glow.setColorAt(0,QColor(254,113,49,103));glow.setColorAt(1,QColor(254,113,49,0))
  p.fillRect(self.rect(),glow);p.fillRect(0,43,self.width(),1,QColor('#515454'))
  mask=QPainterPath();mask.addRoundedRect(QRectF(10,8,28,28),7,7);p.setClipPath(mask)
  p.drawPixmap(QRect(10,8,28,28),self.logo);p.end()
 def mousePressEvent(self,event):
  if event.button()==Qt.LeftButton:self.window().windowHandle().startSystemMove()
class QDialog(QDialog):
 def __init__(self,parent=None,flags=Qt.Dialog):
  super().__init__(parent,flags|Qt.FramelessWindowHint)
  self.setContentsMargins(1,45,1,1)
  self.header=DialogCaption(self)
  self.setWindowTitle('Lethargia')
 def resizeEvent(self,event):
  super().resizeEvent(event)
  self.header.setGeometry(1,1,self.width()-2,44)
 def showEvent(self,event):
  super().showEvent(event)
  self.header.raise_()
  try:
   corner=ctypes.c_int(2)
   ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.winId())),33,ctypes.byref(corner),4)
  except (AttributeError,OSError):pass
 def paintEvent(self,event):
  super().paintEvent(event)
  p=QPainter(self);p.setPen(QColor('#474a4d'));p.drawRect(self.rect().adjusted(0,0,-1,-1));p.end()

class QInputDialog:
 @staticmethod
 def ask(parent,title,prompt,items=None,index=0):
  d=QDialog(parent);d.setWindowTitle(title);d.setMinimumWidth(420);l=stack(d,18,12);label(l,prompt,'dim',True)
  if items is None:field=QLineEdit();get=field.text
  else:
   from flatui import CenterCombo
   field=CenterCombo();field.addItems(items);field.setCurrentIndex(index);get=field.currentText
  l.addWidget(field);line=row(l);line.addStretch();btn(line,tr_msg('Отмена'),d.reject);btn(line,'OK',d.accept,'go').setDefault(True)
  field.setFocus();ok=d.exec()==QDialog.Accepted;value=get();d.deleteLater();return value,ok
 @staticmethod
 def getText(parent,title,prompt):return QInputDialog.ask(parent,title,prompt)
 @staticmethod
 def getItem(parent,title,prompt,items,index=0,editable=False):return QInputDialog.ask(parent,title,prompt,items,index)

class QMessageBox:
 Yes=1;No=2
 @staticmethod
 def popup(w,title,text,question=False):
  dlg=QDialog(w,Qt.Dialog|Qt.FramelessWindowHint);dlg.setWindowTitle(title);dlg.setObjectName('notice')
  dlg.setFixedWidth(420);l=stack(dlg,22,17)
  content=label(l,text,'',True)
  if len(str(text))>350:
   l.removeWidget(content);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(content);scroll.setFixedHeight(205);l.addWidget(scroll)
  r=row(l);r.addStretch()
  if question:
   back=btn(r,tr_msg('Отмена'),dlg.reject);back.setDefault(True);back.setFocus()
  approve=btn(r,tr_msg('Да') if question else 'OK',dlg.accept,'go');approve.setMinimumWidth(84);approve.setAutoDefault(not question)
  return QMessageBox.Yes if dlg.exec() else QMessageBox.No
 @staticmethod
 def question(w,title,text,*args):return QMessageBox.popup(w,title,text,True)
 @staticmethod
 def information(w,title,text,*args):return QMessageBox.popup(w,title,text)
 warning=information
class PointerFilter(QObject):
 def eventFilter(self,w,event):
  if event.type() in (QEvent.Enter,QEvent.Show) and isinstance(w,(QAbstractButton,QComboBox)) and w.isEnabled():
   w.setCursor(Qt.PointingHandCursor)
  return False

def notify_saved(owner,text):
 old=getattr(owner,'_savedBubble',None)
 if old:old.close()
 bubble=QLabel(text,owner);bubble.setAttribute(Qt.WA_TransparentForMouseEvents)
 bubble.setStyleSheet('background:#1b2432;color:#edf4ff;border:1px solid #576985;border-radius:8px;padding:13px 22px;font:600 14px Nunito;')
 bubble.adjustSize();bubble.move((owner.width()-bubble.width())//2,owner.height()-bubble.height()-45)
 owner._savedBubble=bubble;bubble.show();bubble.raise_()
 timer=QTimer(bubble);timer.setSingleShot(True);timer.timeout.connect(bubble.hide);timer.start(3200)
 if old:old.deleteLater()

def ui_pair(en,ru):return en if EN else ru
def capture_key(e):
 vk=e.nativeVirtualKey()
 if e.modifiers()&Qt.MetaModifier:return ''
 if not vk and (48<=e.key()<=57 or 65<=e.key()<=90):vk=e.key()
 special={8:'BACK',9:'TAB',13:'RETURN',32:'SPACE',33:'PRIOR',34:'NEXT',35:'END',36:'HOME',37:'LEFT',38:'UP',39:'RIGHT',40:'DOWN',45:'INSERT',46:'DELETE',106:'MULTIPLY',107:'ADD',109:'SUBTRACT',110:'DECIMAL',111:'DIVIDE',186:'OEM_1',187:'OEM_PLUS',188:'OEM_COMMA',189:'OEM_MINUS',190:'OEM_PERIOD',191:'OEM_2',192:'OEM_3',219:'OEM_4',220:'OEM_5',221:'OEM_6',222:'OEM_7',226:'OEM_102'}
 if 48<=vk<=57 or 65<=vk<=90:base=chr(vk)
 elif 112<=vk<=135:base='VK_F'+str(vk-111)
 elif 96<=vk<=105:base='VK_NUMPAD'+str(vk-96)
 elif vk in special:base='VK_'+special[vk]
 else:return ''
 mods=[name for flag,name in [(Qt.ControlModifier,'CTRL'),(Qt.AltModifier,'ALT'),(Qt.ShiftModifier,'SHIFT')] if e.modifiers()&flag]
 return ' '.join(mods+[base])

class CaptureDialog(QDialog):
 def __init__(self,parent,p,hot,text,source):
  super().__init__(parent);self.setFixedWidth(440);self.value=''
  self.setWindowTitle(ui_pair('Change hotkey','Изменить клавишу'))
  l=stack(self,18,12);label(l,text,'h2',True)
  label(l,f'{source.rel}   /   {source.line+1}','dim',True)
  label(l,ui_pair('Current binding','Сейчас')+'   '+hot,'strong')
  self.field=label(l,ui_pair('Press a key or shortcut','Нажми клавишу или сочетание'),'mint',True)
  self.field.setAlignment(Qt.AlignCenter);self.field.setMinimumHeight(52)
  self.field.setStyleSheet('background:#20252b;border:1px solid #465260;border-radius:6px;padding:8px;')
  self.other={k[1]:k[2] for k in info(p)[1] if (k[4].rel,k[4].line)!=(source.rel,source.line)}
  self.hot=hot
  self.note=label(l,'','rose',True)
  r=row(l);r.addStretch();cancel=btn(r,tr_msg('Отмена'),self.reject)
  self.save=btn(r,tr_msg('Сохранить'),self.accept,'go');self.save.setEnabled(False)
  for b in (cancel,self.save):b.setFocusPolicy(Qt.NoFocus);b.setAutoDefault(False)
 def event(self,e):
  if e.type()!=QEvent.KeyPress or not hasattr(self,'save'):return super().event(e)
  if e.isAutoRepeat():return True
  if e.key()==Qt.Key_Escape:self.reject();return True
  if e.key() in (Qt.Key_Control,Qt.Key_Alt,Qt.Key_Shift,Qt.Key_Meta):return True
  self.value=capture_key(e);display=pretty_key(self.value)
  self.field.setText(display or ui_pair('Unsupported key','Клавиша не поддерживается'))
  conflict=self.other.get(display)
  self.note.setText((ui_pair('Also assigned to ','Также назначено на ')+conflict) if conflict else '')
  self.save.setEnabled(bool(self.value and display!=self.hot))
  return True

def edit_key(owner,parent,p,hot,text,source):
 try:
  import recovery,menu_maker
  recovery.idle(owner)
  dlg=CaptureDialog(parent,p,hot,text,source)
  if not dlg.exec():return
  recovery.idle(owner)
  panel=p/'LethargiaPanel'
  old=menu_maker.cycles(p) if panel.is_dir() else []
  replace_binding(p,source,dlg.value)
  note=ui_pair('Saved. Press F10 in WuWa.','Сохранено. В WuWa нажми F10.')
  if old:
   try:
    if not menu_maker.refresh_labels(p,old):note=ui_pair('Saved. Recreate the menu to refresh labels.','Сохранено. Пересоздай меню для обновления подписей.')
   except Exception:note=ui_pair('Saved. Check menu labels.','Сохранено. Проверь подписи меню.')
  owner.refresh(p);owner.status.setText(note);notify_saved(parent,note)
 except Exception as e:alarm(parent,e)

def key_widget(layout,owner,parent,p,key,text,file,src,compact=False):
 if isinstance(src,BindingSource):
  b=btn(layout,key,lambda:edit_key(owner,parent,p,key,text,src),'quiet')
  b.setToolTip(ui_pair('Change hotkey','Изменить клавишу')+'\n'+file+'  /  '+str(src.line+1)+'\n'+src)
  b.setAccessibleName(text+' '+key)
 else:
  b=label(layout,key,'key' if compact else 'strong',True)
  b.setTextInteractionFlags(Qt.TextSelectableByMouse)
  tip=ui_pair('Bind in game with Alt + Map Button.','Назначь в игре через Alt и Map Button.') if key=='Map Button' else ui_pair('Read only. Defined by the mod.','Только просмотр. Задано автором мода.')
  if src.startswith('SPF ·'):tip=ui_pair('SPF declaration. Read only.','Настройка SPF. Только просмотр.')
  b.setToolTip(tip+'\n'+file+'\n'+src)
 if compact:b.setMaximumWidth(169)
 return b
