from language import tr_msg
from widgets import *
from flatui import Tick
from library import scan
def toggle_file():
 root=loader_root(0)
 return (wwmi_dir(root) if root!=XX else XX/'WWMI')/'d3dx_user.ini'

def entries(game):
 for name,folder,mods in scan(game):
  if not game and folder==WU:continue
  for p in mods:
   key=str((p.with_name(p.name[:-9]) if game and not active(p) else p if game else p.with_name(clean(p))).relative_to(SP if game else WU)).casefold()
   yield key,name,p

def persisted(p):
 for f in inis(p):
  s=read(f).lower()
  namespace=re.search(r'(?im)^\s*namespace\s*=\s*([^;\r\n]+)',s)
  prefix=namespace[1].strip().strip('\\') if namespace else 'mods\\'+str(p.parent.relative_to(WU)/clean(p)/f.relative_to(p)).lower()
  for k in re.findall(r'(?im)^\s*global\s+persist\s+\$(\w+)',s):
   yield '$\\'+prefix+'\\'+k

def settings(paths):
 VARS=toggle_file()
 if not VARS.is_file():return {}
 safe(VARS,VARS.parent)
 keys={k for p in paths for k in persisted(p)}
 return {k.lower():v.strip() for k,v in re.findall(r'(?m)^(\$[^\r\n=]+?)\s*=\s*([^;\r\n]+)',read(VARS)) if k.lower() in keys}

def snapshot(game,rows,selected,withkeys):
 return dict(game=game,scope=[k for k,n,p in rows],on=sorted(selected),values=settings([p for k,n,p in rows if k in selected]) if not game and withkeys else {})

def apply_profile(data,game):
 if data['game']!=game:raise ValueError(tr_msg('Другая игра'))
 if running(game):raise ValueError(tr_msg('Закрой игру перед применением пресета.'))
 root=SP if game else WU
 rows=list(entries(game));scope=set(data['scope']);chosen=set(data['on'])
 known={k for k,n,p in rows}
 if not chosen<=known or len(known)!=len(rows):raise ValueError(tr_msg('Мод отсутствует или имена совпадают. Проверь состав пресета.'))
 moves=[];files=[];groups={};paths=[]
 for k,n,p in rows:
  if k not in scope:continue
  safe(p,root)
  want=k in chosen
  if want:paths.append(p)
  if not game:groups.setdefault(p.parent,[]).extend([p] if want else [])
  changes=silver_moves(p,want) if game else []
  if not game and want!=active(p):changes.append((p,p.with_name(clean(p) if want else 'DISABLED_'+p.name)))
  for src,dst in changes:
   safe(src,root)
   if dst.parent!=src.parent or os.path.lexists(dst):raise ValueError(tr_msg('Занято имя ')+dst.name)
   moves.append((src,dst))
 for parent,enabled in groups.items():
  if len(enabled)>1:raise ValueError(tr_msg('В группе выбран не один скин. Оставь один вариант.'))
  if enabled and any(q not in enabled and active(q) and not any(q==a for a,b in moves) for q in (p for _,_,p in rows if p.parent==parent)):raise ValueError(tr_msg('В группе включён новый мод. Сначала выключи его.'))
 if not game and data['values']:
  VARS=toggle_file()
  safe(VARS,VARS.parent);original=VARS.read_bytes();keys={k for p in paths for k in persisted(p)}
  restore={k:v for k,v in data['values'].items() if k in keys and re.fullmatch(r'[-+0-9.eE]+',v)}
  def change(m):
   key=m[1].decode('utf8','replace').lower()
   return m[1]+b' = '+restore.pop(key).encode() if key in restore else m[0]
  new=re.sub(rb'(?m)^(\$[^\r\n=]+?)[ \t]*=[ \t]*[^;\r\n]*',change,original)
  if restore:new+=b'\r\n'+''.join(k+' = '+v+'\r\n' for k,v in restore.items()).encode()
  if new!=original:files.append((VARS,original,new))
 if not moves and not files:return 0
 record=BASE/'history'/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex+'.json')
 meta=dict(batch=True,game=game,moves=[(str(a),str(b)) for a,b in moves],files=[(str(f),a.hex(),b.hex()) for f,a,b in files],status='pending')
 dump(record,meta);commit(moves,files)
 meta['status']='done';dump(record,meta)
 return len(moves)+len(files)

def replace(f,content):
 tmp=f.with_name(uuid.uuid4().hex+'.tmp');tmp.write_bytes(content);os.replace(tmp,f)
def commit(moves,files):
 done=[];written=[]
 try:
  for a,b in moves:a.rename(b);done.append((a,b))
  for f,a,b in files:
   if f.read_bytes()!=a:raise ValueError(tr_msg('Настройки изменились, повтори попытку'))
   replace(f,b);written.append((f,a))
 except Exception:
  for f,a in reversed(written):replace(f,a)
  for a,b in reversed(done):b.rename(a)
  raise

def undo_profile(data):
 game=data['game'];root=SP if game else WU
 if running(game):raise ValueError(tr_msg('Закрой игру перед отменой пресета'))
 moves=[];files=[]
 for old,new in data['moves']:
  a=P(new);b=P(old);safe(a,root)
  if os.path.lexists(b) or a.parent!=b.parent or (a.name.removesuffix('.disabled')!=b.name.removesuffix('.disabled') if game else clean(a)!=clean(b)):raise ValueError(tr_msg('Состав библиотеки изменился'))
  moves.append((a,b))
 for path,before,after in data['files']:
  f=P(path)
  if f!=toggle_file():raise ValueError(tr_msg('Неизвестный файл'))
  safe(f,f.parent);files.append((f,bytes.fromhex(after),bytes.fromhex(before)))
 commit(moves,files)
 return moves[0][1] if moves else None

class Profiles(QDialog):
 def __init__(self,w):
  super().__init__(w);self.setWindowTitle(tr_msg('Пресеты'));self.resize(570,550);self.game=w.game
  self.path=BASE/'presets'/('silver.json' if w.game else 'wuwa.json')
  self.db=json.loads(read(self.path)) if self.path.is_file() else {}
  self.rows=list(entries(w.game));l=stack(self,16,10);label(l,tr_msg('Пресеты, ')+GAME[w.game],'h2')
  self.names=QComboBox();self.names.addItems([tr_msg('Текущий набор')]+list(self.db));l.addWidget(self.names)
  self.title=QLineEdit();self.title.setPlaceholderText(tr_msg('Название пресета'));l.addWidget(self.title)
  self.q=QLineEdit();self.q.setPlaceholderText(tr_msg('Персонаж или мод'));l.addWidget(self.q)
  self.items=QListWidget();self.items.setStyleSheet('QListWidget::indicator{width:15px;height:15px;border:1px solid #737581;border-radius:3px} QListWidget::indicator:checked{background:#436197;image:url('+str((BASE/'flat/check.png').as_posix())+')} QListWidget{background:#1b1c20;border:0} QListWidget::item{padding:6px} QListWidget::item:selected{background:#33363d}');l.addWidget(self.items,1)
  self.box=Tick(tr_msg('Запомнить сохранённые в XXMI переключатели'));l.addWidget(self.box);self.box.setVisible(not w.game)
  label(l,tr_msg('Общие моды, включая RabbitFX, останутся как есть.') if not w.game else tr_msg('Выбери пакеты для запуска.'),'dim',True)
  self.names.currentIndexChanged.connect(self.load);self.q.textChanged.connect(self.search)
  r=row(l);btn(r,tr_msg('Закрыть'),self.reject);r.addStretch();btn(r,tr_msg('Сохранить'),self.save);self.use=btn(r,tr_msg('Применить'),self.apply,'go')
  self.load();self.items.itemChanged.connect(self.exclusive)
 def exclusive(self,item):
  if self.game or item.checkState()!=Qt.Checked:return
  parent=self.rows[self.items.row(item)][2].parent
  with QSignalBlocker(self.items):
   for i,(_,_,p) in enumerate(self.rows):
    if p.parent==parent and i!=self.items.row(item):self.items.item(i).setCheckState(Qt.Unchecked)
 def load(self,*args):
  block=QSignalBlocker(self.items);self.items.clear();self.q.clear()
  name=self.names.currentText() if self.names.currentIndex() else ''
  data=self.db.get(name,{});self.title.setText(name);self.box.setChecked(bool(data.get('values')))
  for key,n,p in self.rows:
   item=QListWidgetItem(n+'   /   '+title(p));item.setData(Qt.UserRole,key)
   item.setCheckState(Qt.Checked if (key in data['on'] if data else active(p)) else Qt.Unchecked);self.items.addItem(item)
  self.use.setEnabled(bool(name));block.unblock()
 def search(self,text):
  for i in range(self.items.count()):
   item=self.items.item(i);item.setHidden(text.casefold() not in item.text().casefold())
 def selected(self):
  return {k for i,(k,n,p) in enumerate(self.rows) if self.items.item(i).checkState()==Qt.Checked}
 def save(self):
  try:
   name=self.title.text().strip()
   if not name or name==tr_msg('Текущий набор'):return alarm(self,tr_msg('Укажи название'))
   chosen=self.selected()
   if not self.game and len({p.parent for k,n,p in self.rows if k in chosen})!=len(chosen):return alarm(self,tr_msg('Оставь один вариант на группу.'))
   if name in self.db and QMessageBox.question(self,tr_msg('Пресеты'),tr_msg('Обновить «{name}»?', name=name))!=QMessageBox.Yes:return
   data=snapshot(self.game,self.rows,chosen,self.box.isChecked())
   if self.path.is_file():shutil.copyfile(self.path,BASE/'backups'/('presets-'+uuid.uuid4().hex+'.json'))
   self.db[name]=data;dump(self.path,self.db)
   if self.names.findText(name)<0:self.names.addItem(name)
   self.names.setCurrentText(name);self.load()
  except Exception as e:alarm(self,e)
 def apply(self):
  try:
   data=self.db[self.names.currentText()]
   if self.selected()!=set(data['on']):return alarm(self,tr_msg('Сохрани изменения перед применением.'))
   if QMessageBox.question(self,tr_msg('Пресеты'),tr_msg('Применить «{name}»? Выбрано модов, {count}', name=self.names.currentText(), count=len(data['on'])),QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
   apply_profile(data if self.box.isChecked() else dict(data,values={}),self.game);self.accept()
  except Exception as e:alarm(self,e)
