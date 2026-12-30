from language import tr_msg
from widgets import *
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkReply,QNetworkDiskCache
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInterceptor
class Shield(QWebEngineUrlRequestInterceptor):
 hosts=set('doubleclick.net googlesyndication.com googleadservices.com googletagservices.com securepubads.g.doubleclick.net adservice.google.com ads.pubmatic.com pubmatic.com adsystem.com amazon-adsystem.com adsrvr.org criteo.com criteo.net adinplay.com a.pub.network pub.network freestar.com rubiconproject.com adnxs.com openx.net taboola.com outbrain.com adroll.com adform.net primis.tech yieldmo.com teads.tv sharethrough.com venatusmedia.com playwire.com nitropay.com media.net ad-delivery.net quantserve.com ads-twitter.com adthrive.com bidr.io adlightning.com prebid.org adsterra.com popads.net popcash.net propellerads.com'.split())
 enabled=True
 def interceptRequest(self,info):
  host=info.requestUrl().host().lower().rstrip('.')
  if self.enabled and any(host==s or host.endswith('.'+s) for s in self.hosts):info.block(True)
class Feed(QWidget):
 def __init__(self,owner):
  super().__init__();self.host=owner;self.net=QNetworkAccessManager(self)
  cache=QNetworkDiskCache(self.net);cache.setCacheDirectory(str(BASE/'Browser/feedcache'));cache.setMaximumCacheSize(80*1024**2);self.net.setCache(cache)
  self.serial=0;self.game=None;self.pending=set()
  l=stack(self,20,14);r=row(l);label(r,'GameBanana','title',False,1)
  self.link=QLineEdit();self.link.setPlaceholderText(tr_msg('Ссылка на мод'));r.addWidget(self.link,2);self.link.returnPressed.connect(self.direct)
  btn(r,tr_msg('Открыть'),self.direct);btn(r,tr_msg('Войти'),lambda:owner.site('https://gamebanana.com/members/account/login')).setToolTip(tr_msg('Вход через GameBanana. Сессия сохраняется на этом компьютере.'));btn(r,tr_msg('На сайт'),lambda:owner.site('https://gamebanana.com/games/'+self.gid))
  r=row(l);self.caption=label(r,'','strong',False,1);self.prev=btn(r,tr_msg('Назад'),lambda:self.go(self.page-1));self.num=label(r,'','dim');self.next=btn(r,tr_msg('Далее'),lambda:self.go(self.page+1))
  r=row(l,16);self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);r.addWidget(self.scroll,1);self.frame=QWidget();self.scroll.setWidget(self.frame);self.grid=QGridLayout(self.frame);self.grid.setContentsMargins(0,0,9,0);self.grid.setSpacing(12);self.grid.setAlignment(Qt.AlignTop)
  side=panel(r,'box',12,10);side.parentWidget().setFixedWidth(225)
  label(side,tr_msg('Категории'),'h2');self.query=QLineEdit();self.query.setPlaceholderText(tr_msg('Поиск категории'));self.query.textChanged.connect(self.filter);side.addWidget(self.query)
  btn(side,tr_msg('Все моды'),lambda:self.choose([]));self.cats=area(side);self.rows=[]
 def save_wuwa_icon(self,name,pic):
  if not portrait_name(name) or not portrait_shape(pic.width(),pic.height()):return
  if max(pic.width(),pic.height())>1024:return
  dest=BASE/'Browser/portraits'/(name+'.png')
  if dest.exists() or dest.is_symlink():return
  dest.parent.mkdir(exist_ok=True,parents=True)
  if not pic.save(str(dest),'PNG'):return
  if self.host.game:return
  for tile in self.host.tiles:
   if getattr(tile,'icons',False) and portrait(tile.g)==dest:
    tile.pic=image_for(dest);tile.update()
 def wuwa_icons(self):
  # Reuse the Skins category already cached by the browser. Do not fetch
  # or download other artwork as a side effect of opening the library.
  if self.host.game or not self.host.prefs.get('showIcons',True):return
  groups=[tile.g for tile in self.host.tiles if getattr(tile,'icons',False) and tile.pic.isNull()]
  if not groups:return
  names={g[0].casefold() for g in groups}
  names.update(guess.casefold() for g in groups if (guess:=guess_portrait(g)))
  cache=self.net.cache()
  def cached(url):
   data=cache.data(QUrl(url))
   if not data:return
   try:return bytes(data.read(2000000))
   finally:data.close();data.deleteLater()
  try:
   items=cached('https://gamebanana.com/apiv11/Mod/Categories?_sSort=a_to_z&_bShowEmpty=true&_idCategoryRow=29524')
   if not items:return
   for entry in json.loads(items):
    name=entry.get('_sName','');url=entry.get('_sIconUrl') or ''
    if name.casefold() not in names or not portrait_name(name):continue
    if not url.startswith('https://images.gamebanana.com/') or (BASE/'Browser/portraits'/(name+'.png')).exists():continue
    data=cached(url)
    if data:
     pic=QImage.fromData(data)
     if not pic.isNull():self.save_wuwa_icon(name,pic)
  except (ValueError,TypeError,OSError,AttributeError):pass
 def silver_icons(self):
  if not self.host.game or not self.host.prefs.get('showIcons',True):return
  if not hasattr(self,'icon_requests'):self.icon_requests=set()
  def fetch(url,done):
   if url in self.icon_requests:return
   self.icon_requests.add(url)
   req=QNetworkRequest(QUrl(url));req.setTransferTimeout(12000)
   reply=self.net.get(req)
   def finished():
    self.icon_requests.discard(url);reply.deleteLater()
    if reply.error()!=QNetworkReply.NoError or reply.bytesAvailable()>2000000:return
    try:done(bytes(reply.readAll()))
    except (ValueError,TypeError,KeyError,OSError,AttributeError):pass
   reply.finished.connect(finished)
  def update():
   if not self.host.game:return
   for tile in self.host.tiles:
    if getattr(tile,'icons',False):
     tile.pic=image_for(portrait(tile.g));tile.update()
  def save(data,path):
   pic=QImage.fromData(data)
   if not pic.isNull() and pic.width()<=1024 and pic.height()<=1024 and pic.save(str(path),'PNG'):update()
  def load(data):
   cats={i['_sName']:[i['_idRow'],i['_sIconUrl']] for i in json.loads(data) if i.get('_sIconUrl') and str(i.get('_idRow')).isdigit() and i.get('_sName')}
   if cats:
    dump(SP_CACHE/'categories.json',cats);self.silver_icons()
  catalog=silver_catalog()
  if not catalog or time.time()-(SP_CACHE/'categories.json').stat().st_mtime>604800:
   fetch('https://gamebanana.com/apiv11/Mod/Categories?_sSort=a_to_z&_bShowEmpty=true&_idCategoryRow=52707',load)
  for g in self.host.groups:
   name=silver_name(g,catalog)
   if not name:continue
   ident,url=catalog[name];path=SP_CACHE/(str(ident)+'.png')
   if str(ident).isdigit() and url.startswith('https://images.gamebanana.com/') and not path.exists():
    fetch(url,lambda data,path=path:save(data,path))
 def direct(self):
  m=re.fullmatch(r'https://(?:www\.)?gamebanana\.com/mods/(\d+)/?',self.link.text().strip().split('?')[0])
  if m:self.host.site('https://gamebanana.com/mods/'+m[1])
  else:self.caption.setText(tr_msg('Нужна ссылка на мод GameBanana'))
 def showgame(self,g):
  if self.game==g:return
  self.game=g;self.gid=['20357','24145'][g];self.choose([])
 def choose(self,path):
  self.path=path;self.query.clear();self.go(1)
 def filter(self,*_):
  for b in self.rows:b.setVisible(self.query.text().casefold() in b.text().casefold())
 def fetch(self,url,fn,image=False):
  if image and not url.startswith('https://images.gamebanana.com/'):return
  serial=self.serial;req=QNetworkRequest(QUrl(url));req.setTransferTimeout(15000)
  if image:req.setAttribute(QNetworkRequest.CacheLoadControlAttribute,QNetworkRequest.PreferCache)
  res=self.net.get(req);self.pending.add(res)
  def finish():
   self.pending.discard(res);res.deleteLater()
   if serial!=self.serial or not res.isOpen():return
   try:
    buf=res.readAll()
    if image:
     if len(buf)<5000000:fn(buf)
    else:fn(json.loads(bytes(buf)))
   except (ValueError,TypeError,KeyError,AttributeError,IndexError):
    if not image:self.caption.setText(tr_msg('Нет ответа GameBanana. Открой сайт или повтори позже.'))
  res.finished.connect(finish)
 def go(self,page):
  self.serial+=1
  for x in list(self.pending):x.abort()
  self.page=max(1,page);self.prev.setEnabled(self.page>1);self.next.setEnabled(False);self.num.setText(str(self.page))
  clear(self.grid);clear(self.cats);self.rows=[];self.caption.setText(tr_msg('Загрузка…'));self.scroll.verticalScrollBar().setValue(0)
  root='https://gamebanana.com/apiv11/Mod/'
  cat=self.path[-1][0] if self.path else None
  param='Generic_Category]='+str(cat) if cat else 'Generic_Game]='+self.gid
  self.fetch(root+'Index?_sOrder=Generic_Newest&_nPerpage=15&_nPage='+str(self.page)+'&_aFilters['+param,self.cards)
  self.fetch(root+'Categories?_sSort=a_to_z&_bShowEmpty=true&'+('_idCategoryRow='+str(cat) if cat else '_idGameRow='+self.gid),self.categories)
 def categories(self,items):
  if self.path:btn(self.cats,tr_msg('Назад к категориям'),lambda:self.choose(self.path[:-1]))
  for item in sorted(items,key=lambda i:-i.get('_nItemCount',0)):
   name=item['_sName'];path=self.path+[(item['_idRow'],name)]
   b=btn(self.cats,shorten(name,116)+'   '+str(item['_nItemCount']),lambda path=path:self.choose(path),'row')
   b.setToolTip(name);self.rows.append(b)
   def icon(data,b=b,name=name,game=self.game):
    pm=QPixmap()
    if pm.loadFromData(data):
     b.setIcon(QIcon(pm));b.setIconSize(QSize(26,26))
     if game==0 and (name in PORTRAITS or self.path and self.path[-1][0]==29524):
      self.save_wuwa_icon(name,pm)
   self.fetch(item.get('_sIconUrl') or '',icon,True)
  self.cats.addStretch();self.filter()
 def cards(self,data):
  total=data['_aMetadata']['_nRecordCount'];pages=max(1,(total+14)//15)
  self.caption.setText((' / '.join(x[1] for x in self.path) or tr_msg('Новинки'))+'   '+str(total));self.num.setText(f'{self.page} / {pages}');self.next.setEnabled(self.page<pages)
  cols=max(2,min(4,(self.host.width()-350)//244))
  for j,m in enumerate(data['_aRecords']):
   b=QPushButton();b.setObjectName('card');b.setCursor(Qt.PointingHandCursor);b.setMinimumWidth(0);b.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);b.setFixedHeight(236);self.grid.addWidget(b,j//cols,j%cols)
   b.clicked.connect(lambda _,id=int(m['_idRow']):self.host.site('https://gamebanana.com/mods/'+str(id)))
   l=stack(b,10,5);pic=label(l,'','dim');pic.setAlignment(Qt.AlignCenter);pic.setFixedHeight(138);pic.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
   images=(m.get('_aPreviewMedia') or {}).get('_aImages') or []
   if images:
    i=images[0]
    def paint(data,pic=pic):
     pix=QPixmap()
     if pix.loadFromData(data):pic.setPixmap(pix.scaled(max(170,pic.width()),138,Qt.KeepAspectRatio,Qt.SmoothTransformation))
    self.fetch(i['_sBaseUrl']+'/'+(i.get('_sFile530') or i['_sFile']),paint,True)
   b.setToolTip(m['_sName'])
   for txt,style in [(m['_sName'],'strong'),((m.get('_aSubCategory') or m.get('_aRootCategory') or {}).get('_sName',''),'mint'),((m.get('_aSubmitter') or {}).get('_sName','')+'  /  '+str(m.get('_nLikeCount',0))+tr_msg(' лайков'),'dim')]:
    label(l,shorten(txt,(self.host.width()-370)//cols-28),style).setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
  if not total:self.grid.addWidget(QLabel(tr_msg('В этой категории пока пусто')),0,0)
