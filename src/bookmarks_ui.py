from language import EN,tr_msg
from widgets import *
from PySide6.QtWebEngineWidgets import QWebEngineView

class Bookmarks(QWidget):
 def __init__(self,host,page,pref):
  super().__init__()
  self.host=host;self.pref=pref
  self.items=[list(x[:3])+['']*(3-len(x)) for x in host.prefs.get('links',[]) if len(x)>=2]
  self.saved=[list(x[:3])+['']*(3-len(x)) for x in host.prefs.get('archivedLinks',[]) if len(x)>=2]
  layout=stack(self)
  top=row(layout)
  self.view=QWebEngineView(self);self.view.setPage(page(host.profile,self.view))
  btn(top,tr_msg('Назад'),self.view.back);btn(top,tr_msg('Вперёд'),self.view.forward)
  self.address=QLineEdit();self.address.setPlaceholderText(tr_msg('Адрес страницы'));top.addWidget(self.address,1)
  self.address.returnPressed.connect(self.visit)
  btn(top,tr_msg('Открыть'),self.visit)
  btn(top,tr_msg('В закладки'),self.edit,'primary')
  btn(top,tr_msg('Браузер'),self.external)
  body=row(layout,14);layout.setStretchFactor(body,1)
  left=panel(body);left.parentWidget().setFixedWidth(274)
  h=row(left);label(h,tr_msg('Закладки'),'section',False,1)
  self.archive=btn(h,tr_msg('Архив'),self.refresh,'',True)
  self.search=QLineEdit();self.search.setPlaceholderText(tr_msg('Название, заметка или адрес'));left.addWidget(self.search)
  self.list=QListWidget();left.addWidget(self.list,1)
  self.list.setStyleSheet('QListWidget{background:transparent;border:0;outline:0} QListWidget::item{padding:9px 5px;border-bottom:1px solid #303136} QListWidget::item:hover{background:#242529} QListWidget::item:selected{background:#31333a}')
  self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
  self.list.itemClicked.connect(self.openItem);self.list.itemActivated.connect(self.openItem)
  self.list.currentItemChanged.connect(self.selected);self.search.textChanged.connect(self.refresh)
  self.note=label(left,'','dim',True);self.note.setMaximumHeight(90)
  actions=row(left,4)
  self.change=btn(actions,tr_msg('Изменить'),lambda:self.edit(self.index()))
  self.copy=btn(actions,tr_msg('Копия'),self.copyUrl);self.copy.setToolTip(tr_msg('Скопировать адрес'))
  self.move=btn(actions,tr_msg('В архив'),self.transfer)
  self.pages=QStackedWidget();body.addWidget(self.pages,1)
  empty=QWidget();el=stack(empty);el.addStretch()
  label(el,tr_msg('Открой закладку или введи адрес'),'dim').setAlignment(Qt.AlignCenter);el.addStretch()
  self.pages.addWidget(empty);self.pages.addWidget(self.view)
  self.view.urlChanged.connect(self.changed)
  self.view.loadFinished.connect(self.finished)
  self.status=label(layout,'','dim',True);self.status.hide()
  for key,fn in [('Ctrl+L',self.focusAddress),('Ctrl+D',self.edit)]:
   shortcut=QShortcut(QKeySequence(key),self);shortcut.setContext(Qt.WidgetWithChildrenShortcut);shortcut.activated.connect(fn)
  self.refresh()
 def focusAddress(self):
  self.address.setFocus();self.address.selectAll()
 def changed(self,url):
  if url.scheme()=='https' and not self.address.isModified():
   self.address.setText(url.toString(QUrl.FullyEncoded));self.address.setCursorPosition(0)
 def finished(self,ok):
  if not ok and self.view.url().scheme()=='https':self.message(tr_msg('Страница не загрузилась. Попробуй открыть её в браузере.'))
  else:self.message('')
 def message(self,s):
  self.status.setText(s);self.status.setVisible(bool(s))
 @staticmethod
 def valid(s):
  s=s.strip()
  if not s or s.startswith(('/','\\')):return
  u=QUrl(s if '://' in s else 'https://'+s,QUrl.StrictMode)
  if u.isValid() and u.scheme()=='https' and u.host() and not u.userInfo():return u
 def visit(self):
  u=self.valid(self.address.text())
  if not u:return self.message(tr_msg('Проверь адрес HTTPS.'))
  self.message('');self.address.setText(u.toString(QUrl.FullyEncoded));self.address.setCursorPosition(0);self.pages.setCurrentIndex(1);self.view.setUrl(u)
 def external(self):
  u=self.valid(self.address.text())
  if u:QDesktopServices.openUrl(u)
  else:self.message(tr_msg('Проверь адрес HTTPS.'))
 def source(self):
  return self.saved if self.archive.isChecked() else self.items
 def index(self):
  item=self.list.currentItem()
  i=item.data(Qt.UserRole) if item else None
  return i if isinstance(i,int) and 0<=i<len(self.source()) else None
 def selected(self,*args):
  i=self.index()
  for b in (self.change,self.copy,self.move):b.setEnabled(i is not None)
  self.note.setText(self.source()[i][2] if i is not None else '')
 def refresh(self,*args):
  with QSignalBlocker(self.list):self.list.clear()
  self.move.setText(tr_msg('Вернуть') if self.archive.isChecked() else tr_msg('В архив'))
  query=self.search.text().casefold().split()
  for i,(name,url,note) in enumerate(self.source()):
   if not all(q in ' '.join((name,url,note)).casefold() for q in query):continue
   fmt=lambda s:self.list.fontMetrics().elidedText(' '.join(s.split()),Qt.ElideRight,238)
   item=QListWidgetItem(fmt(name)+'\n'+fmt(note or QUrl(url).host()))
   item.setData(Qt.UserRole,i);item.setToolTip('<qt>'+name.replace('&','&amp;').replace('<','&lt;')+'<br>'+QUrl(url).host()+'</qt>')
   self.list.addItem(item)
  self.selected()
 def openItem(self,item):
  url=self.source()[item.data(Qt.UserRole)][1]
  if self.view.url()==QUrl(url) and self.pages.currentIndex()==1:
   self.address.setText(url);return
  self.address.setText(url);self.visit()
 def copyUrl(self):
  QApplication.clipboard().setText(self.source()[self.index()][1]);self.message(tr_msg('Адрес скопирован'))
 def commit(self,items,saved):
  data=dict(self.host.prefs,links=items,archivedLinks=saved)
  try:dump(self.pref,data)
  except OSError as e:QMessageBox.warning(self,tr_msg('Закладки'),str(e));return False
  self.host.prefs.update(data);self.items=items;self.saved=saved;self.refresh();return True
 def transfer(self):
  a,b=self.items[:],self.saved[:]
  if self.archive.isChecked():a.insert(0,b.pop(self.index()))
  else:b.insert(0,a.pop(self.index()))
  self.commit(a,b)
 def edit(self,index=None):
  existing=index is not None
  name,url,note=self.source()[index] if existing else ('',self.address.text(),'')
  d=QDialog(self);d.setWindowTitle(tr_msg('Изменить закладку') if existing else tr_msg('Новая закладка'));d.resize(520,350)
  l=stack(d,16,8)
  label(l,tr_msg('Адрес'));link=QLineEdit(url);l.addWidget(link)
  label(l,tr_msg('Название'));title=QLineEdit(name);l.addWidget(title)
  label(l,tr_msg('Заметка'));memo=QPlainTextEdit();memo.setPlainText(note);l.addWidget(memo,1)
  warn=label(l,'','dim')
  def save():
   u=self.valid(link.text())
   if not u:warn.setText(tr_msg('Укажи корректный адрес HTTPS.'));link.setFocus();return
   entry=[title.text().strip() or u.host(),u.toString(QUrl.FullyEncoded),memo.toPlainText().strip()]
   a,b=self.items[:],self.saved[:]
   if existing:(b if self.archive.isChecked() else a)[index]=entry
   else:a.insert(0,entry)
   if self.commit(a,b):
    if not existing:self.archive.setChecked(False)
    self.search.clear();self.refresh();self.list.setCurrentRow(index if existing else 0);d.accept()
  r=row(l);r.addStretch();btn(r,tr_msg('Отмена'),d.reject);btn(r,tr_msg('Сохранить'),save,'primary').setDefault(True)
  (title if url else link).setFocus();d.exec()
