from language import EN,tr_msg
from widgets import *
from flatui import Tick,CenterCombo
import hashlib

import releases
class FixTask(QThread):
 progress=Signal(int,int)
 line=Signal(str)
 def __init__(self,parent,folder,flags,root=WU):
  super().__init__(parent);self.folder=folder;self.flags=flags;self.root=root;self.ok=False;self.summary={};self.changes=False
 def run(self):
  try:
   if running(0):raise ValueError(tr_msg('Перед исправлением закрой WuWa.'))
   safe(self.folder,self.root)
   ver,ENGINE,DIGEST=releases.fixer()
   if not ENGINE.is_file() or hashlib.sha256(ENGINE.read_bytes()).hexdigest()!=DIGEST:raise ValueError(tr_msg('Проверь файл WuWa Mod Fixer.'))
   for path,dirs,files in os.walk(self.folder,onerror=self.failed):
    for name in dirs+files:
     p=P(path)/name
     if p.lstat().st_file_attributes & 1024:raise ValueError(tr_msg('В папке обнаружена ссылка. Выбери отдельный мод.'))
   if '--dry-run' in self.flags and releases.version(ver)<(4,0,1):raise ValueError(tr_msg('Обнови фиксер'))
   cmd=[str(ENGINE),'--cli','--path',str(self.folder),'--format','json',*self.flags]
   with subprocess.Popen(cmd,cwd=ENGINE.parent,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,encoding='utf8',errors='replace') as proc:
    for s in proc.stdout:
     s=s.strip()
     try:event=json.loads(s)
     except ValueError:
      if s:self.line.emit(s[:600])
      continue
     if not isinstance(event,dict):continue
     tag=str(event.get('event',event.get('type',''))).lower()
     if 'total' in event:self.progress.emit(int(event.get('current') or 0),int(event.get('total') or 0))
     if tag=='progress':continue
     if tag=='fix_report':
      report=event.get('report',{})
      for pkg in report.get('packages',[]):
       changes=pkg.get('modified_inis',[])
       if changes or pkg.get('asset_changes'):self.changes=True
       if changes:self.line.emit(str(pkg.get('display_name',''))+tr_msg(' — INI с изменениями, ')+str(len(changes)))
       for f in changes[:30]:self.line.emit(str(f)[:300])
       for msg in pkg.get('diagnostics',[])[:10]:self.line.emit(str(msg)[:500])
      for msg in report.get('diagnostics',[])[:10]:self.line.emit(str(msg)[:500])
     if isinstance(event.get('summary'),dict):self.summary=event['summary']
     msg=event.get('message') or event.get('error') or event.get('reason') or ''
     if msg or event.get('path'):self.line.emit((str(event.get('path',''))+' '+str(msg)).strip()[:600])
    self.ok=proc.wait()==0 and not self.summary.get('failure_count')
  except Exception as e:self.line.emit(str(e))
 @staticmethod
 def failed(e):raise e

class Fixer(QDialog):
 def __init__(self,w):
  super().__init__(w);self.setWindowTitle('Lethargia');self.resize(570,550);self.task=None
  self.ver=releases.local(releases.FIX)
  l=stack(self,20,10);h=row(l);label(h,tr_msg('Исправление модов'),'h2',False,1);label(h,'WuWa Mod Fixer '+self.ver,'dim')
  self.options=QWidget();l.addWidget(self.options);o=stack(self.options,0,9)
  self.targets=CenterCombo();self.targets.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.paths=[];o.addWidget(self.targets)
  def add(title,path):
   if path not in self.paths:self.targets.addItem(title);self.paths.append(path)
  if w.g:
   for p in w.g[2]:add(w.g[0]+' / '+p.name,p)
   if w.g[1]!=WU and w.g[2]:add(tr_msg('Вся группа, ')+w.g[0],w.g[1])
  add(tr_msg('Вся библиотека, включая общие моды'),WU)
  if w.p in self.paths:self.targets.setCurrentIndex(self.paths.index(w.p))
  self.path=label(o,self.paths[self.targets.currentIndex()],'dim',True)
  self.targets.currentIndexChanged.connect(lambda i:self.path.setText(str(self.paths[i])))
  self.tex=CenterCombo();self.tex.addItems([tr_msg('Стандартные исправления'),tr_msg('Дополнить состояния текстур'),tr_msg('Стабильные текстуры через RabbitFX')]);o.addWidget(self.tex)
  self.aero=CenterCombo();self.aero.addItems([tr_msg('Глаза Aero Rover без изменений'),tr_msg('Глаза Aero Rover, координаты'),tr_msg('Глаза Aero Rover, отражение')]);o.addWidget(self.aero)
  self.opts=[]
  for key,name in [('--online',tr_msg('Запросить свежие правила перед исправлением')),('--rendering-33',tr_msg('Исправить пропадающие части модели')),('--aemeath-mech',tr_msg('Исправить меха Aemeath'))]:
   b=Tick(name);b.setChecked(key=='--online');o.addWidget(b);self.opts.append((b,key))
  self.progress=QProgressBar();self.progress.setFixedHeight(7);self.progress.setTextVisible(False);l.addWidget(self.progress)
  self.progress.setStyleSheet('QProgressBar{border:0;background:#292a2f}QProgressBar::chunk{background:#a5b8ee}')
  self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setMaximumBlockCount(400);l.addWidget(self.log,1)
  self.log.setStyleSheet('background:#161719;color:#c5c6cf;border:1px solid #34353a;padding:6px')
  self.log.setPlaceholderText(tr_msg('Здесь появится отчёт. Фиксер изменяет файлы выбранной папки.'))
  self.state=label(l,'','dim',True);r=row(l)
  self.undo=btn(r,tr_msg('Откат из .BAK'),lambda:self.go(True));r.addStretch()
  self.preview=btn(r,tr_msg('Проверить'),lambda:self.go(False,True));self.preview.setToolTip(tr_msg('Без изменений на диске'));self.preview.setVisible(releases.version(self.ver)>=(4,0,1))
  self.closeBtn=btn(r,tr_msg('Закрыть'),self.reject);self.apply=btn(r,tr_msg('Исправить'),lambda:self.go(False),'go')
 def reject(self):
  if not self.task or not self.task.isRunning():super().reject()
 def go(self,rollback,preview=False):
  self.testing=preview
  folder=self.paths[self.targets.currentIndex()]
  if running(0):return alarm(self,tr_msg('Перед исправлением закрой WuWa.'))
  question=tr_msg('Восстановить из последней копии фиксера?') if rollback else tr_msg('Изменить моды в этой папке и её подпапках?')
  if not preview and QMessageBox.question(self,'WuWa Mod Fixer',question+'\n\n'+str(folder),QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
  flags=[k for b,k in self.opts if b.isChecked()]
  if preview:flags.append('--dry-run')
  if self.tex.currentIndex():flags.append(['','--derived-hashes','--stable-texture'][self.tex.currentIndex()])
  if self.aero.currentIndex():flags+=['--aero-fix',str(self.aero.currentIndex())]
  self.log.clear();self.progress.setRange(0,0);self.state.setText(tr_msg('Восстановление…') if rollback else tr_msg('Проверка модов…'))
  self.busy(True)
  self.task=FixTask(self,folder,['--rollback'] if rollback else flags)
  self.task.line.connect(self.log.appendPlainText);self.task.progress.connect(self.report);self.task.finished.connect(self.completed);self.task.start()
 def busy(self,value):
  for w in [self.options,self.undo,self.preview,self.closeBtn,self.apply]:w.setDisabled(value)
 def report(self,n,total):
  self.progress.setRange(0,total);self.progress.setValue(n)
 def completed(self):
  self.busy(False);self.progress.setRange(0,1);self.progress.setValue(int(self.task.ok))
  s=self.task.summary
  self.state.setText(((tr_msg('Проверка без записи') if self.testing else tr_msg('Готово')) if self.task.ok else tr_msg('Ошибка, проверь отчёт'))+((f"    Processed {s.get('success_count',0)}, skipped {s.get('skipped_count',0)}, errors {s.get('failure_count',0)}" if EN else f"    Обработано {s.get('success_count',0)}, пропущено {s.get('skipped_count',0)}, ошибок {s.get('failure_count',0)}") if s else ''))
