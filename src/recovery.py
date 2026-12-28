from widgets import *
import library as lib
import releases

def say(en,ru):return en if EN else ru

def roots(game):
 root=P(prefs().get('downloads',str(BASE/'Downloads'))) if game is None else lib.SP if game else lib.WU
 tray=BASE/'backups/removed'
 if tray.drive.lower()!=root.drive.lower():tray=root.parent/'.Lethargia-removed'
 if tray.is_relative_to(root) or root.is_relative_to(tray) or tray.resolve()!=tray:raise ValueError(str(tray))
 if game is None and (not root.is_absolute() or root.resolve()!=root or any(root.is_relative_to(p) or p.is_relative_to(root) for p in (lib.WU,lib.SP))):raise ValueError(str(root))
 return root,tray

def batch(source,paths,game,folder):
 root,tray=roots(game)
 if not paths or source==root:raise ValueError(str(source))
 for p in paths:
  safe(p,root)
  if p==root or p==BASE or BASE.is_relative_to(p):raise ValueError(str(p))
  if p.is_dir():
   for d,subs,files in os.walk(p,followlinks=False,onerror=lambda e: (_ for _ in ()).throw(e)):
    if any((P(d)/n).lstat().st_file_attributes&1024 for n in subs+files):raise ValueError(say('Cannot move a folder containing links','В папке есть ссылки'))
 tray.mkdir(exist_ok=True,parents=True)
 dest=tray/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex)
 dest.mkdir()
 record=dest/'record.json'
 meta=dict(root=str(root),folder=folder,time=time.time(),paths=[str(p.relative_to(root)) for p in paths])
 if game is None:meta['downloads']=True
 dump(record,meta)
 moves=[(p,dest/str(i)/p.name) for i,p in enumerate(paths)]
 for _,q in moves:q.parent.mkdir()
 move_all(moves)
 return record

def move_all(moves):
 done=[]
 try:
  for a,b in moves:
   if os.path.lexists(b):raise FileExistsError(str(b))
   a.rename(b);done.append((a,b))
 except Exception:
  for a,b in reversed(done):b.rename(a)
  raise

def removed(game):
 root,tray=roots(game)
 for d in reversed(dirs(tray)):
  f=d/'record.json'
  if not f.is_file() or f.resolve()!=f:continue
  try:
   meta=json.loads(read(f))
   if meta['root']!=str(root) or bool(meta.get('downloads'))!=(game is None):continue
   if game is None and any(P(rel).name!=rel or P(rel).suffix.lower() not in ('.zip','.rar','.7z','.pak') for rel in meta['paths']):continue
   paths=[root/rel for rel in meta['paths']]
   if paths and (d/'0'/paths[0].name).exists():yield d,paths
  except (OSError,ValueError,KeyError,TypeError):continue

def recover(game,d,paths):
 root,tray=roots(game)
 safe(d,tray)
 moves=[]
 for i,p in enumerate(paths):
  if p==root or not p.name or p.name in ('.','..'):raise ValueError(str(p))
  safe(p.parent,root)
  q=d/str(i)/p.name;safe(q,d)
  if game is None and (p.parent!=root or not q.is_file() or p.suffix.lower() not in ('.zip','.rar','.7z','.pak')):raise ValueError(str(p))
  if game==0 and any(clean(x).casefold()==clean(p).casefold() for x in dirs(p.parent)):raise FileExistsError(str(p))
  if game and (p.name.lower().endswith(('.pak','.pak.disabled')) or lib.spf.manifest(p)):
   twin=p.with_name(p.name[:-9] if p.name.lower().endswith('.disabled') else p.name+'.disabled')
   if twin.exists():raise FileExistsError(str(twin))
  moves.append((q,p))
 move_all(moves)

def targets(game,p,folder):
 groups=lib.scan(game)
 root=lib.SP if game else lib.WU
 if p==root or not any(p==d if folder else p in mods for _,d,mods in groups):raise ValueError(str(p))
 if folder or not game:return [p]
 base=p.with_name(p.name[:-9]) if p.name.lower().endswith('.disabled') else p
 if (p.parent/'.lethargia-mod').is_file() and len(lib.silver_packages(p.parent))==1:return [p.parent]
 if lib.spf.manifest(p):return [p]
 config=lib.spf_config(p)
 return [p]+([config] if config else [])+[q for ext in ('.utoc','.ucas','.sig') if (q:=base.with_suffix(ext)).is_file()]

def idle(w):
 if w.updating or w.jobs_busy() or w.validating() or w.worker and w.worker.isRunning():raise ValueError(tr_msg('Дождись завершения установки'))

def confirm_removal(w,p,paths,folder,keep):
 d=QDialog(w);d.setFixedWidth(440)
 d.setWindowTitle(say('Remove folder and all contents?','Удалить папку со всем содержимым?') if folder else say('Remove mod?','Удалить мод?'))
 l=stack(d,20,12)
 name=p.name if folder else title(p)
 heading=label(l,'','strong')
 heading.setText(heading.fontMetrics().elidedText(name,Qt.ElideMiddle,388))
 heading.setToolTip(name)
 line=row(l)
 if paths[0].is_dir():
  detail=say('Folder and all contents','Папка со всем содержимым')
 else:
  detail=say('Files','Файлов')+f' ({len(paths)})'
 label(line,detail,'dim',False,1)
 details=QPlainTextEdit();details.setReadOnly(True)
 details.setWordWrapMode(QTextOption.WrapAnywhere)
 details.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
 details.setPlainText(str(paths[0].parent)+'\n\n'+'\n'.join(q.name for q in paths))
 details.setFixedHeight(144);details.hide()
 def toggle():
  visible=details.isHidden()
  if visible:d.collapsedHeight=d.height()
  details.setVisible(visible)
  more.setText(say('Hide details','Скрыть') if visible else say('Details','Подробнее'))
  l.activate();d.resize(d.width(),d.collapsedHeight+(details.height()+l.spacing() if visible else 0))
 more=btn(line,say('Details','Подробнее'),toggle,'quiet');more.setAutoDefault(False)
 l.addWidget(details)
 note=say('Restore from Settings → Removed mods.','Вернуть можно через «Настройки → Удалённые моды».') if keep else say('Backups are off. This cannot be undone.','Резервирование выключено. Восстановить файлы не получится.')
 label(l,note,'dim' if keep else 'rose',True)
 actions=row(l);actions.addStretch()
 cancel=btn(actions,tr_msg('Отмена'),d.reject);cancel.setDefault(True);cancel.setFocus()
 btn(actions,say('Remove','Удалить') if keep else say('Delete permanently','Удалить навсегда'),d.accept,'go').setAutoDefault(False)
 return d.exec()==QDialog.Accepted

def remove_ui(w,p,folder=False):
 try:
  idle(w);game=w.game;paths=targets(game,p,folder)
  keep=prefs().get('keepBackups',True)
  if not confirm_removal(w,p,paths,folder,keep):return
  idle(w)
  if targets(game,p,folder)!=paths:raise ValueError(str(p))
  record=batch(p,paths,game,folder)
  w.p=None;w.refresh()
  if not keep:purge(record.parent)
  notify_saved(w,say('Moved to Removed mods','Перемещено в удалённые моды') if keep else say('Deleted','Удалено'))
 except Exception as e:alarm(w,e)

def restore_ui(w,parent):
 try:
  idle(w);records=[(game,d,paths) for game in (w.game,None) for d,paths in removed(game)]
  if not records:return QMessageBox.information(parent,'Lethargia',say('No removed mods or downloads.','Удалённых модов и загрузок нет.'))
  d=QDialog(parent);d.setWindowTitle(say('Removed mods','Удалённые моды'));d.resize(570,370)
  l=stack(d,16,12);items=QListWidget();l.addWidget(items)
  for game,directory,paths in records:
   prefix=tr_msg('Загрузки')+'  /  ' if game is None else ''
   more=f'  +{len(paths)-1}' if len(paths)>1 else ''
   items.addItem(directory.name[:15]+'   '+prefix+str(paths[0].relative_to(roots(game)[0]))+more)
   items.item(items.count()-1).setToolTip('\n'.join(str(p) for p in paths))
  items.setCurrentRow(0);line=row(l);line.addStretch();btn(line,tr_msg('Отмена'),d.reject);btn(line,say('Restore','Восстановить'),d.accept,'go')
  if d.exec() and items.currentRow()>=0:
   idle(w);recover(*records[items.currentRow()]);w.refresh()
   notify_saved(parent,say('Restored','Восстановлено'))
 except Exception as e:alarm(parent,e)

def uninstall(name,keep=True):
 releases.ready()
 src={'XXMI':XX,'Aurora':AUR.parent,releases.FIX:releases.FIXDIR}[name]
 safe(src,BASE)
 if src.parent!=BASE/'Engines' or any(a.is_relative_to(src) or src.is_relative_to(a) for a in (lib.WU,lib.SP)):raise ValueError(str(src))
 archive=BASE/'backups/uninstalled'
 if archive.resolve()!=archive:raise ValueError(str(archive))
 dest=archive/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex)
 dest.mkdir(parents=True)
 link=src/'WWMI/Mods'
 if name=='XXMI' and (not link.is_junction() or link.resolve()!=lib.WU):raise ValueError(tr_msg('Проверь связь XXMI с библиотекой'))
 if name=='XXMI':save_preferences(src)
 dump(dest/'record.json',dict(time=time.time(),component=name,original=str(src),library=str(lib.WU if name=='XXMI' else lib.SP)))
 src.rename(dest/src.name)
 if name=='XXMI':
  try:
   junction=dest/src.name/'WWMI/Mods'
   if not junction.is_junction() or junction.resolve()!=lib.WU:raise ValueError(str(junction))
   # Remove only the verified junction, never descend into the mod library.
   os.rmdir(junction)
  except Exception:
   (dest/src.name).rename(src);raise
 if not keep:purge(dest)
 return dest


def save_preferences(src):
 target=BASE/'preferences/XXMI'
 if target.resolve()!=target:raise ValueError(str(target))
 for rel in ['XXMI Launcher Config.json','WWMI/d3dx_user.ini']:
  f=src/rel;out=target/rel
  if not f.is_file():continue
  safe(f,src)
  if os.path.lexists(out) and out.resolve()!=out:raise ValueError(str(out))
  out.parent.mkdir(parents=True,exist_ok=True)
  tmp=out.with_name(uuid.uuid4().hex+'.tmp')
  shutil.copyfile(f,tmp);os.replace(tmp,out)

def uninstall_choice(parent,name):
 d=QDialog(parent);d.setWindowTitle(say('Uninstall ','Удалить ')+name+'?')
 l=stack(d,18,14);label(l,name,'h2')
 label(l,say('Mods and settings will be kept.','Моды и настройки сохранятся.'))
 def choose(keep):
  if keep or QMessageBox.question(d,name,say('Permanently delete the component files?','Удалить файлы компонента навсегда?'))==QMessageBox.Yes:
   d.done(1 if keep else 2)
 btn(l,say('Uninstall with backup','Удалить с резервной копией'),lambda:choose(True))
 btn(l,say('Delete permanently','Удалить без копии'),lambda:choose(False))
 cancel=btn(l,tr_msg('Отмена'),d.reject);cancel.setDefault(True);cancel.setFocus()
 return {1:True,2:False}.get(d.exec())

def describe(d):
 if d.resolve()!=d or not d.is_dir() or d.is_junction():raise ValueError(str(d))
 if any(a.is_relative_to(d) or d.is_relative_to(a) for a in (lib.WU,lib.SP)):raise ValueError(str(d))
 if d.parent==BASE/'backups/keybinds' and re.fullmatch('[a-f0-9]{32}',d.name):
  f=d/'binding.json';safe(f,d);meta=json.loads(read(f))
  return float(meta['time']),'INI  '+meta['ini']
 if d.parent==BASE/'backups' and re.fullmatch('hub-[a-f0-9]{32}',d.name):
  f=d/'version.txt';safe(f,d)
  version=read(f).strip()
  if not re.fullmatch(r'\d+\.\d+\.\d+',version) or not (d/'Lethargia.exe').is_file():raise ValueError(str(d))
  return d.stat().st_ctime,'Lethargia '+version
 if d.parent==BASE/'backups' and re.fullmatch('update-[a-f0-9]{32}',d.name):
  safe(d/'plan.json',d)
  plan=json.loads(read(d/'plan.json'))
  if not plan or any(not P(a).is_relative_to(d) or not P(b).is_relative_to(BASE/'Engines') for a,b in plan):raise ValueError(str(d))
  done=d/'completed.json'
  if done.is_file():
   safe(done,d);stamp=float(json.loads(read(done))['time'])
  else:
   if not (d/'previous-0').exists() or any(P(a).exists() for a,b in plan):raise ValueError(str(d))
   stamp=(d/'plan.json').stat().st_mtime
  return stamp,say('Update','Обновление')+' '+', '.join(sorted({P(a).relative_to(d).parts[0] for a,b in plan}))
 if not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{32}',d.name):raise ValueError(str(d))
 f=d/'record.json';safe(f,d);meta=json.loads(read(f))
 stamp=float(meta.get('time',f.stat().st_mtime))
 if d.parent==BASE/'backups/uninstalled':
  if (d/P(meta['original']).name).is_dir() and meta['component'] in ('XXMI','Aurora',releases.FIX):return stamp,meta['component']
 else:
  for game in (0,1,None):
   root,tray=roots(game)
   if d.parent==tray and str(root)==meta['root'] and bool(meta.get('downloads'))==(game is None) and (d/'0'/P(meta['paths'][0]).name).exists():return stamp,(tr_msg('Загрузки')+' / ' if game is None else '')+meta['paths'][0]
 raise ValueError(str(d))

def measure(d):
 describe(d);total=0
 def fail(exc):raise exc
 for folder,subs,files in os.walk(d,onerror=fail,followlinks=False):
  for n in subs+files:
   f=P(folder)/n;s=f.lstat()
   if s.st_file_attributes&1024:raise ValueError(str(f))
   if n in files:total+=s.st_size
 return total

def purge(d):
 measure(d)
 shutil.rmtree(d)

def candidates(days):
 out=[]
 folders={BASE/'backups',BASE/'backups/uninstalled',BASE/'backups/keybinds'}
 for game in (0,1,None):
  try:folders.add(roots(game)[1])
  except (OSError,ValueError):continue
 for parent in folders:
  try:children=dirs(parent)
  except OSError:continue
  for d in children:
   try:
    stamp,name=describe(d)
    if 0<stamp<=time.time()-days*86400:out.append((d,stamp,name,measure(d)))
   except (ValueError,OSError,KeyError,IndexError,TypeError):continue
 return sorted(out,key=lambda a:a[1])

def review(w,parent,days,manual=False):
 idle(w)
 records=candidates(days)
 if not records:
  if manual:QMessageBox.information(parent,'Lethargia',say('No matching backups.','Подходящих копий нет.'))
  return
 d=QDialog(parent);d.setWindowTitle(say('Backup cleanup','Очистка копий'));d.resize(580,380)
 l=stack(d,16,12)
 label(l,say('Delete these backups permanently?','Удалить эти копии навсегда?'),'h2')
 label(l,f'{len(records)}   /   {sum(a[3] for a in records)/1048576:.2f} MiB','dim')
 items=QListWidget();l.addWidget(items)
 for directory,stamp,name,size in records:
  item=QListWidgetItem(time.strftime('%Y-%m-%d',time.localtime(stamp))+f'    {size/1048576:.2f} MiB    '+name)
  item.setToolTip(str(directory));items.addItem(item)
 r=row(l);r.addStretch();cancel=btn(r,tr_msg('Отмена'),d.reject);cancel.setDefault(True);cancel.setFocus()
 btn(r,say('Delete permanently','Удалить навсегда'),d.accept).setAutoDefault(False)
 if not d.exec():
  if not manual:
   w.prefs['backupReminder']=time.time()+86400
   dump(BASE/'user.json',w.prefs)
  return
 idle(w)
 for directory,stamp,name,size in records:
  if describe(directory)!=(stamp,name) or measure(directory)!=size:raise ValueError(str(directory))
  purge(directory)
 notify_saved(parent,say('Backups deleted','Копии удалены'))

def scheduled(w):
 if not w.isVisible() or w.isMinimized() or w.checking or QApplication.activeModalWidget() or not w.prefs.get('setupDone'):return
 if time.time()<max(getattr(w,'next_review',0),w.prefs.get('backupReminder',0)):return
 try:idle(w)
 except ValueError:return
 w.next_review=time.time()+86400
 try:review(w,w,w.prefs.get('backupDays',90))
 except Exception as e:alarm(w,e)

def options(w,parent):
 from flatui import Tick
 d=QDialog(parent);d.setWindowTitle(tr_msg('Резервные копии'));d.setFixedWidth(500)
 l=stack(d,18,14)
 keep=Tick(say('Keep removed mods and previous versions','Хранить удалённые моды и старые версии'))
 keep.setChecked(w.prefs.get('keepBackups',True));l.addWidget(keep)
 r=row(l);label(r,say('Ask to clean up after (days)','Предлагать очистку через (дней)'));r.addStretch()
 days=QSpinBox();days.setRange(1,3650);days.setValue(w.prefs.get('backupDays',90));days.setButtonSymbols(QAbstractSpinBox.NoButtons);days.setFixedWidth(75);days.setAlignment(Qt.AlignCenter)
 btn(r,'−',days.stepDown);r.addWidget(days);btn(r,'+',days.stepUp)
 label(l,say('Existing backups are only deleted with your approval. Uninstalling always offers a choice.','Существующие копии удаляются только с твоего согласия. При удалении загрузчика всегда есть выбор.'),'dim',True)
 def now():
  try:review(w,d,0,True)
  except Exception as e:alarm(d,e)
 r=row(l);btn(r,say('Open folder','Открыть папку'),lambda:shell(BASE/'backups'));btn(r,say('Review all backups','Проверить все копии'),now)
 r=row(l);r.addStretch();btn(r,tr_msg('Отмена'),d.reject);btn(r,tr_msg('Сохранить'),d.accept,'go')
 if d.exec():
  w.prefs.update(keepBackups=keep.isChecked(),backupDays=days.value(),backupReminder=0)
  dump(BASE/'user.json',w.prefs);w.next_review=0
  QTimer.singleShot(1000,lambda:scheduled(w))
  notify_saved(parent,say('Backup settings saved','Настройки копий сохранены'))
