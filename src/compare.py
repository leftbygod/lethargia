from language import EN,tr_msg
from widgets import *
from library import prefs
import recovery,menu_maker,modelcover,concurrent.futures
import mod_sources
renders=concurrent.futures.ThreadPoolExecutor(1)

def previews_for_card(path, color):
 images=[]
 for mode in ([True,False] if color else [False]):
  try:
   image=modelcover.build(path,mode)
  except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
   continue
  if image:images.append(image)
 return images

class SkinFrame(QFrame):
 def mousePressEvent(self,e):
  if e.button()==Qt.LeftButton:self.held=e.position();e.accept()
  else:super().mousePressEvent(e)
 def mouseReleaseEvent(self,e):
  origin=getattr(self,'held',None);self.held=None
  if e.button()==Qt.LeftButton and origin is not None and (origin-e.position()).manhattanLength()<7 and self.rect().contains(e.position().toPoint()):
   self.flip();e.accept()
  else:super().mouseReleaseEvent(e)

class Entry(QAbstractButton):
 def __init__(self,g,picked,fav):
  super().__init__();self.g=g;self.picked=picked;self.fav=fav;self.on=sum(active(p) for p in g[2]);self.icons=prefs().get('showIcons',True);self.pic=image_for(portrait(g)) if self.icons else QPixmap();self.setFixedHeight(48);self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.setCursor(Qt.PointingHandCursor);self.setToolTip(g[0]+'\n'+str(g[1]))
 def paintEvent(self,e):
  p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform);n,d,a=self.g;w=self.width()
  p.fillRect(self.rect(),QColor('#303136' if self.picked else '#242528' if self.underMouse() else '#191a1c'))
  if self.picked:p.fillRect(0,9,3,self.height()-18,QColor('#b5c5ee'))
  if self.icons:
   p.save();clip=QPainterPath();clip.addEllipse(QRectF(8,5,38,38));p.setClipPath(clip);p.fillRect(8,5,38,38,QColor('#394454'))
   if self.pic.isNull():p.setPen(QColor('#cde6e7'));p.drawText(QRect(8,5,38,38),Qt.AlignCenter,n[:2])
   else:p.drawPixmap(QRect(8,5,38,38),self.pic)
   p.restore()
  p.setFont(font(14,True));p.setPen(QColor('#fff0ac' if self.fav else '#f1f5ff'));offset=55 if self.icons else 12;p.drawText(offset,29,shorten(n,w-offset-51));p.setFont(font(12));p.setPen(QColor('#95f0cc' if self.on else '#a7b3c5'));p.drawText(QRect(w-48,0,39,48),Qt.AlignRight|Qt.AlignVCenter,f'{self.on}/{len(a)}');p.end()
class Compare(QWidget):
 def __init__(self,owner):
  super().__init__();self.owner=owner;self.cards=[];l=stack(self,16,12);r=row(l)
  self.head=label(r,'','title',False,1);self.fav=btn(r,tr_msg('Избранное'),lambda:owner.star(owner.g),'quiet',True)
  btn(r,tr_msg('Отменить'),owner.revert,'quiet').setToolTip(tr_msg('Отменить последнее переключение'))
  btn(r,tr_msg('Добавить'),owner.add,'go')
  self.field=QLineEdit();self.field.setPlaceholderText(tr_msg('Поиск по модам'));self.field.setClearButtonEnabled(True);self.field.textChanged.connect(self.arrange);l.addWidget(self.field)
  self.sc=QScrollArea();self.sc.setWidgetResizable(True);self.sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);l.addWidget(self.sc,1)
  self.body=QWidget();self.sc.setWidget(self.body);self.grid=QGridLayout(self.body);self.grid.setContentsMargins(0,0,7,0);self.grid.setSpacing(12);self.grid.setAlignment(Qt.AlignTop)
  owner.status=label(l,'','mint',True);self.current=None
 def fill(self,g,p):
  if (self.current or ('',None))[:2]!=(g or ('',None))[:2]:self.field.clear();self.sc.verticalScrollBar().setValue(0)
  self.current=g;self.fav.setEnabled(bool(g));self.fav.setChecked(bool(g and self.owner.fav(g)));self.head.setText(g[0] if g else GAME[self.owner.game])
  for x in self.cards:x.hide();x.deleteLater()
  self.cards=[]
  if g:
   for item in g[2]:self.cards.append(self.card(item))
  elif self.owner.game:self.cards.append(Welcome())
  if g and not g[2]:
   empty=QWidget(self.body);v=stack(empty,26,10);v.addStretch();label(v,tr_msg('В этой папке пока нет модов'),'dim').setAlignment(Qt.AlignCenter)
   actions=row(v);actions.addStretch();btn(actions,tr_msg('Добавить мод'),self.owner.add,'go');btn(actions,tr_msg('Открыть папку'),partial(shell,g[1]));actions.addStretch();v.addStretch();self.cards.append(empty)
  self.arrange()
 def arrange(self,*_):
  while self.grid.count():self.grid.takeAt(0)
  cols=max(1,min(3,(self.sc.viewport().width()+4)//378));i=0
  for x in self.cards:
   if x.parentWidget()!=self.body:x.setParent(self.body)
   show=self.field.text().lower().strip() in x.toolTip().lower()
   if show:self.grid.addWidget(x,i//cols,i%cols,1,cols if len(self.cards)==1 else 1);i+=1
   x.setVisible(show)
  for k in range(max(cols,self.grid.columnCount())):self.grid.setColumnStretch(k,int(k<cols))
 def card(self,p):
  on=active(p);c=SkinFrame(self.body);c.flip=partial(self.owner.toggle,p);c.setCursor(Qt.PointingHandCursor);c.setObjectName('enabledCard' if on else 'disabledCard');c.setToolTip(title(p));c.setFixedHeight(440);c.setMinimumWidth(0);c.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
  l=stack(c,13,11);r=row(l);t=label(r,title(p),'strong',True,1);t.setMaximumHeight(42);t.setToolTip(title(p))
  keys=info(p)[1]
  if p.is_dir() and ((p/'LethargiaPanel').is_dir() or (keys and menu_maker.cycles(p))):
   btn(r,tr_msg('Меню'),partial(menu_maker.show_menu,self.owner,p),'quiet').setToolTip(tr_msg('Создать или отключить меню WWMI'))
  def more():
   menu=QMenu(c)
   saved=self.owner.prefs.get('modSources',{}).get(mod_sources.source_key(p),{})
   url=mod_sources.valid_url(saved.get('url',''))
   visit=None
   if url:
    caption=mod_sources.short_url(url)
    visit=menu.addAction(('Open ' if EN else 'Открыть ')+caption.replace('&','&&'))
   source=menu.addAction('Mod source' if EN else 'Источник мода')
   remove=menu.addAction('Remove mod' if EN else 'Удалить мод')
   choice=menu.exec(dots.mapToGlobal(dots.rect().bottomLeft()))
   if visit and choice==visit:QDesktopServices.openUrl(QUrl(url))
   elif choice==source:mod_sources.source_dialog(self.owner,p)
   elif choice==remove:recovery.remove_ui(self.owner,p)
  dots=btn(r,'',more,'quiet');dots.setFixedSize(40,32);dots.setStyleSheet('padding:0px')
  icon=QPixmap(96,48);icon.fill(Qt.transparent)
  painter=QPainter(icon);painter.setRenderHint(QPainter.Antialiasing);painter.setPen(Qt.NoPen);painter.setBrush(QColor('#d6dbe2'))
  for x in (16,48,80):painter.drawEllipse(QPointF(x,24),8,8)
  painter.end();dots.setIcon(QIcon(icon));dots.setIconSize(QSize(24,12));dots.setAccessibleName('Mod actions' if EN else 'Действия с модом')
  dots.setToolTip('Mod actions' if EN else 'Действия с модом')
  state=label(r,tr_msg('Включён') if on else tr_msg('Выключен'),'mint' if on else 'rose')
  center=row(l,9);left=stack();center.addLayout(left,5)
  token=str(p.parent/clean(p));prefs=self.owner.prefs
  images=pictures(p);cover=prefs.get('covers',{}).get(token)
  if cover and P(cover).is_file():images.insert(0,P(cover))
  pos=next((i for i,f in enumerate(images) if f.name==prefs.get('previews',{}).get(token)),0)
  class Photo(QAbstractButton):
   def paintEvent(self,e):
    painter=QPainter(self);painter.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
    if images:
     pm=image_for(images[pos])
     if not pm.isNull():
      size=pm.size().scaled(self.size(),Qt.KeepAspectRatio);rect=QRect(QPoint(),size);rect.moveCenter(self.rect().center());painter.drawPixmap(rect,pm)
    else:
     painter.setPen(QPen(QColor(210,226,240,40),1));painter.setBrush(QColor(9,13,22,44));painter.drawRoundedRect(self.rect().adjusted(2,2,-2,-2),4,4)
     painter.setPen(QColor('#c3cdd9'));painter.setFont(font(14,True));painter.drawText(self.rect(),Qt.AlignCenter,tr_msg('Нет превью'))
    painter.end()
  v=Photo();v.setCursor(Qt.PointingHandCursor);v.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding);left.addWidget(v,1)
  def assign(src):
   if not src:return
   dest=BASE/'covers'/(uuid.uuid4().hex+src.suffix.lower());dest.parent.mkdir(exist_ok=True)
   if src.stat().st_size>24000000 or image_for(src).isNull():return alarm(self,tr_msg('Не удалось открыть изображение'))
   shutil.copyfile(src,dest);prefs.setdefault('covers',{})[token]=str(dest);prefs.setdefault('previews',{})[token]=dest.name;dump(BASE/'user.json',prefs);self.fill(self.owner.g,p)
  def choose():
   path,_=QFileDialog.getOpenFileName(self,tr_msg('Обложка'),str(p if p.is_dir() else p.parent),tr_msg('Изображения (*.jpg *.png *.webp *.jpeg *.bmp)'))
   if path:assign(P(path))
  def zoom():
   if not images:return choose()
   z=QDialog(self);z.setWindowTitle(title(p));zl=stack(z,12);a=label(zl,'');a.setAlignment(Qt.AlignCenter);ratio=self.devicePixelRatioF()
   original=QPixmap(str(images[pos]))
   full=original.scaled(self.screen().availableSize()*(.75*ratio),Qt.KeepAspectRatio,Qt.SmoothTransformation)
   full.setDevicePixelRatio(ratio);a.setPixmap(full)
   r=row(zl);btn(r,tr_msg('Другая обложка'),lambda:(z.accept(),choose()))
   if cover:
    def reset():
     prefs['covers'].pop(token,None);prefs.get('previews',{}).pop(token,None);dump(BASE/'user.json',prefs);z.accept();self.fill(self.owner.g,p)
    btn(r,tr_msg('Из папки мода'),reset)
   btn(r,tr_msg('Закрыть'),z.accept);z.exec()
  v.setToolTip(tr_msg('Выключить мод') if on else tr_msg('Включить мод'));v.clicked.connect(c.flip)
  v.setContextMenuPolicy(Qt.CustomContextMenu);v.customContextMenuRequested.connect(lambda _:zoom())
  def slide(n):
   nonlocal pos
   pos=(pos+n)%len(images);v.update();prefs.setdefault('previews',{})[token]=images[pos].name;dump(BASE/'user.json',prefs);num.setText(f'{pos+1} / {len(images)}')
  controls,num=preview_pager(left,slide);num.setText(f'{pos+1} / {len(images)}')
  controls.setVisible(len(images)>1)
  if p.is_dir() or p.is_relative_to(SP):
   job=renders.submit(previews_for_card,p,prefs.get('colorPreview',True))
   timer=QTimer(v)
   def loaded():
    nonlocal pos
    if not job.done():return
    timer.stop()
    try:ready=job.result()
    except Exception:return
    if not ready:return
    images[:0]=[src for src in ready if src not in images]
    chosen=prefs.get('previews',{}).get(token)
    pos=next((i for i,f in enumerate(images) if f.name==chosen),len(ready) if cover and len(images)>len(ready) else 0)
    src=images[pos]
    controls.setVisible(len(images)>1);num.setText(f'{pos+1} / {len(images)}')
    v.setToolTip(('Color preview is approximate. Right-click to enlarge.' if EN else 'Цвета приблизительные. ПКМ — увеличить.') if src.name.endswith('-color.png') else tr_msg('Статичная модель без текстур. Правая кнопка — увеличить. Левая — переключить мод.'));v.update()
   timer.timeout.connect(loaded);timer.start(35);v.destroyed.connect(lambda:job.cancel())
  if keys:
   right=stack();center.addLayout(right,4)
   label(right,tr_msg('КЛАВИШИ    ')+str(len(keys)),'cap');body=area(right)
  for rank,key,name,file,src in keys:
   block=panel(body,'hot',8,5);lab=label(block,name,'mint' if rank==0 else 'dim',True);lab.setToolTip(file+'\n'+src);key_widget(block,self.owner,self.owner,p,key,name,file,src)
  if keys:body.addStretch()
  actions=row(l,6)
  btn(actions,tr_msg('Выключить') if on else tr_msg('Включить'),partial(self.owner.toggle,p),'quiet')
  btn(actions,tr_msg('Превью'),zoom,'quiet');btn(actions,tr_msg('Папка'),partial(shell,p if p.is_dir() else p.parent),'quiet')
  if p.is_dir():btn(actions,'INI',lambda:Detail.edit(self,p),'quiet')
  return c
