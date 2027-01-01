from language import tr_msg
from widgets import *
import struct
# Share the author's namespace so paths containing spaces stay out of expressions.
def cycles(p,preview=False,unsupported=None,comments=None,source=None):
 from wuwa import ini
 out=[];seen=set()
 if source is not None:
  documents=[(P(s.file),ini.Source('',ini.program(source),s.file))
             for s in {section.file:section for section in ini.program(source)}.values()]
 else:
  documents=[(f,read(f)) for f in inis(p)]
 valid=[];qualified=set()
 for f,s in documents:
  if f.parent.name=='LethargiaPanel':continue
  try:
   sections=ini.own(s)
  except ValueError:
   if unsupported is not None:unsupported.append(True)
   continue
  scope=next((section.scope for section in sections if section.scope),'')
  declared={key for key,_ in ini.declarations(s)}
  if preview:
   declared.update(key for key,_ in ini.preview_initializers(s))
  qualified.update(ini.variable(key,scope,'') for key in declared if scope or key.startswith('\\'))
  valid.append((f,sections,scope,declared))
 for f,sections,scope,declared in valid:
  ns=next((section.authored_scope or section.scope for section in sections if section.scope),'')
  if not ns and preview:ns=str(f.relative_to(p))
  elif not ns:ns='Mods\\'+str(p.parent.relative_to(WU)/clean(p)/f.relative_to(p))
  if not ns or any(ord(c)<32 for c in ns):continue
  declared |= qualified
  if scope:
   declared |= {ini.variable(key,scope,scope) for key in qualified if key.startswith('\\'+scope+'\\')}
  for section in sections:
   if not section.name.startswith('key'):continue
   if unsupported is not None:unsupported.append(True)
   fields=[(c.op,c.arg) for c in section.commands]
   data=dict(fields);targets=[(k,v) for k,v in fields if k.startswith('$')]
   if not targets or not data.get('key') or any(k not in ('key','type','back','condition','smart','wrap') and not k.startswith('$') for k,v in fields):continue
   if data.get('type') not in ('cycle','toggle') or data.get('wrap','true') in ('false','0'):continue
   keys=tuple('$'+ini.variable(k[1:],scope,scope) for k,v in targets)
   if len(set(keys))!=len(keys) or any(k[1:] not in declared for k in keys):continue
   cols=[tuple(x.strip() for x in v.split(',')) for k,v in targets]
   size=max(map(len,cols))
   if any(len(col) not in (1,size) for col in cols) or not all(re.fullmatch(r'-?\d+(?:\.\d+)?',x) for col in cols for x in col):continue
   if data['type']=='toggle':
    if len(keys)!=1 or cols[0] not in [('0',),('1',)]:continue
    cols=[('0','1')]
   states=list(zip(*(col*size if len(col)==1 else col for col in cols)))
   if not 2<=len(states)<=128 or len(set(states))!=len(states):continue
   cond=data.get('condition','')
   if not preview:
    if not re.search(r'\$(active\d*|object_detected|activecharacter|modactive)\b',cond):
     if 'object_detected' not in declared or not any(c.op=='$object_detected' and c.arg=='1' for block in sections for c in block.commands):continue
     cond='$object_detected'+(' && ('+cond+')' if cond else '')
    local=re.sub(r'\$\\\w+(?:\\\w+)+','1',cond)
    if re.sub(r'\$\w+|[ ()<>=!&|.\d-]','',local) or not set(re.findall(r'\$(\w+)',local))<=declared:continue
   if unsupported is not None:unsupported.pop()
   ident=(ns.lower(),keys,tuple(states),cond)
   if ident in seen:continue
   seen.add(ident)
   name=section.label[3:].strip() or keys[0][1:]
   name=LABEL.get(name.lower(),re.sub('([a-z])([A-Z])',r'\1 \2',name).replace('_',' '))
   hot=pretty_key(data['key']) if preview else ' + '.join(x for x in data['key'].upper().replace('VK_','').split() if not x.startswith('NO_'))
   if comments is not None:
    note=section.note
    variants=next((c.comment for c in section.commands if c.op.startswith('$') and c.comment),'')
    comments[keys]=(note if 2<=len(note)<=64 else '',variants if 2<=len(variants)<=160 else '')
   out.append((name,hot,keys,states,ns,cond))
 return out

LIMIT=40
def step(rows):return min(.045,.87/(1+len(rows)))
def bindings(rows,uid,ns):
 panel='$\\LethargiaPanel'+uid+'\\'
 guards=list(dict.fromkeys(r[-1] for r in rows if r[4]==ns))
 guard=' || '.join('('+c+')' for c in guards)
 ready=panel+'ready'+str(next(i for i,r in enumerate(rows) if r[4]==ns))
 click=panel+'click'
 last='$hub_last_'+uid
 lines=['namespace = '+ns,'','[Constants]','global '+last+' = 0','','[Present]','if '+guard,'  '+ready+' = 1','  if '+panel+'opened && '+last+' != '+click,'    run = CommandListHubCycle'+uid,'  endif','else','  '+ready+' = 0','endif',last+' = '+click,'','[CommandListHubCycle'+uid+']','if cursor_x >= 0.72 && cursor_x <= 0.98']
 for i,(_,_,keys,states,source,cond) in enumerate(rows):
  if source!=ns:continue
  y=.07+step(rows)*(i+1)
  lines.append(f'  if cursor_y >= {y:.6f} && cursor_y < {y+step(rows):.6f} && ({cond})')
  varying={k for k,col in zip(keys,zip(*states)) if len(set(col))>1}
  for j,state in enumerate(states[:-1]):
   test=' && '.join(f'{k} == {x}' for k,x in zip(keys,state) if k in varying)
   lines.append(('    if ' if j==0 else '    elif ')+test)
   lines.extend(f'      {k} = {x}' for k,x in zip(keys,states[j+1]))
  lines.append('    else')
  lines.extend(f'      {k} = {x}' for k,x in zip(keys,states[0]))
  lines+=['    endif','  endif']
 lines+=['endif','']
 return '\n'.join(lines)
def content(rows,uid):
 bottom=.07+step(rows)*(1+len(rows))
 ids=[i for i,r in enumerate(rows) if r[4] not in {x[4] for x in rows[:i]}]
 guard=' || '.join('$ready'+str(i) for i in ids)
 lines=['namespace = LethargiaPanel'+uid,'','[Constants]','global $opened = 0','global $click = 0']
 lines+=['global $ready'+str(i)+' = 0' for i in ids]
 lines+=['','[KeyPanel]','key = ctrl alt VK_F8','type = cycle','condition = '+guard,'$opened = 0,1','','[KeyHubMouse]','key = no_ctrl no_shift alt VK_LBUTTON','type = cycle','condition = $opened == 1','$click = 0,1','','[Present]','if $opened && ('+guard+')','  run = CustomShaderPanel','else','  $opened = 0','endif','','[ResourceButtons]','filename = buttons.dds','','[CustomShaderPanel]','hs = null','ds = null','gs = null','run = BuiltInCommandListUnbindAllRenderTargets','vs = panel.hlsl','ps = panel.hlsl','ps-t100 = ResourceButtons','blend = ADD SRC_ALPHA INV_SRC_ALPHA','cull = none','topology = triangle_strip','o0 = set_viewport bb','draw = 4, 0','']
 shader="""#ifdef VERTEX_SHADER
void main(uint id : SV_VertexID, out float4 pos : SV_Position, out float2 uv : TEXCOORD0) {
 uv=float2(id&1,id>>1);
 float2 p=lerp(float2(0.72,0.07),float2(0.98,BOTTOM),uv);
 pos=float4(p.x*2-1,1-p.y*2,0,1);
}
#endif
#ifdef PIXEL_SHADER
Texture2D<float4> buttons : register(t100);
float4 main(float4 pos:SV_Position,float2 uv:TEXCOORD0):SV_Target {
 uint w,h; buttons.GetDimensions(w,h);
 return buttons.Load(int3(uv*float2(w,h),0));
}
#endif
""".replace('BOTTOM',f'{bottom:.6f}')
 return '\n'.join(lines),shader
def texture(rows):
 w=768;h=76*(1+len(rows));im=QImage(w,h,QImage.Format_ARGB32);im.fill(QColor(21,22,25,240))
 painter=QPainter(im);painter.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing)
 for i,(name,key) in enumerate([('Lethargia','Alt + LMB')]+[r[:2] for r in rows]):
  y=i*76
  if i:
   painter.setPen(QPen(QColor('#525f73'),2));painter.setBrush(QColor('#292f3b'))
   painter.drawRoundedRect(QRectF(11,y+4,746,68),10,10)
   painter.setPen(QPen(QColor('#7085a8'),1.5));painter.setBrush(QColor('#1b2130'))
   painter.drawRoundedRect(QRectF(464,y+14,232,48),7,7)
   painter.setPen(QPen(QColor('#a9c5ff'),4,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
   painter.drawPolyline(QPolygonF([QPointF(719,y+28),QPointF(729,y+38),QPointF(719,y+48)]))
  painter.setFont(font(28,True));painter.setPen(QColor('#ffcfac' if not i else '#f3f5fa'))
  painter.drawText(QRect(31,y,419,76),Qt.AlignVCenter|Qt.AlignLeft,painter.fontMetrics().elidedText(name,Qt.ElideRight,417))
  painter.setFont(font(25,True));painter.setPen(QColor('#c2d7ff'))
  painter.drawText(QRect(469,y,222,76) if i else QRect(421,y,312,76),Qt.AlignCenter if i else Qt.AlignVCenter|Qt.AlignRight,painter.fontMetrics().elidedText(key,Qt.ElideRight,220))
 painter.end()
 return b'DDS '+struct.pack('<31I',124,0x100f,h,w,w*4,0,0,*([0]*11),32,0x41,0,32,0xff0000,0xff00,0xff,0xff000000,0x1000,0,0,0,0)+bytes(im.constBits())

def panel_files(p,rows):
 safe(p,WU)
 if not rows or len(rows)>LIMIT:raise ValueError(tr_msg('Выбери от 1 до 40 кнопок.'))
 dst=p/'LethargiaPanel'
 if os.path.lexists(dst):raise ValueError(tr_msg('Папка уже занята'))
 uid=uuid.uuid4().hex;ini,hlsl=content(rows,uid)
 stage=p/('DISABLED_HubPanel_'+uid);stage.mkdir()
 for i,ns in enumerate(dict.fromkeys(r[4] for r in rows)):
  (stage/f'keys_{i}.ini').write_text(bindings(rows,uid,ns),'utf8')
 (stage/'panel.hlsl').write_text(hlsl,'ascii');(stage/'buttons.dds').write_bytes(texture(rows))
 (stage/'panel.ini').write_text(ini,'utf8');(stage/'hub-panel.json').write_text(json.dumps({'id':uid,'rows':[available.index(r) for r in rows]} if (available:=cycles(p)) and all(r in available for r in rows) else {'id':uid}),'utf8')
 stage.rename(dst)

def show_menu(owner,p):
 try:
  safe(p,WU);dst=p/'LethargiaPanel'
  if dst.exists():
   safe(dst,p);marker=dst/'hub-panel.json';safe(marker,dst)
   if not re.fullmatch('[a-f0-9]{32}',json.loads(read(marker))['id']):raise ValueError(tr_msg('Неизвестная папка меню'))
   if QMessageBox.question(owner,tr_msg('Меню WWMI'),tr_msg('Отключить созданное меню? Файлы останутся в папке мода.'),QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
    dst.rename(p/('DISABLED_HubPanel_'+uuid.uuid4().hex));owner.status.setText(tr_msg('Меню отключено. В игре нажми F10.'))
   return
  rows=cycles(p)
  if not rows:return alarm(owner,tr_msg('Нет совместимых переключателей. Для этого мода используй его клавиши.'))
  dlg=QDialog(owner);dlg.setWindowTitle(tr_msg('Меню WWMI'));dlg.resize(490,475)
  l=stack(dlg,17,10);label(l,tr_msg('Кнопки для игры'),'h2')
  label(l,tr_msg('Выбери до 40 кнопок. После установки нажми F10 в игре, затем Ctrl + Alt + F8. Удерживай Alt и нажимай ЛКМ по строке.'),'dim',True)
  body=area(l);checks=[]
  from flatui import Tick
  for i,r in enumerate(rows):
   b=Tick(r[0]+'    /    '+r[1]+(tr_msg('    (вкл / выкл)') if len(r[3])==2 else tr_msg('    ({count} вар.)', count=len(r[3]))));b.setToolTip(r[4]+chr(10)+r[5]);b.setChecked(i<LIMIT);body.addWidget(b);checks.append(b)
  body.addStretch();label(l,tr_msg('Бета. В папку мода добавится LethargiaPanel. Авторские файлы не меняются.'),'dim',True)
  line=row(l);btn(line,tr_msg('Отмена'),dlg.reject);btn(line,tr_msg('Создать меню'),dlg.accept,'go')
  if dlg.exec():
   panel_files(p,[r for r,b in zip(rows,checks) if b.isChecked()])
   owner.status.setText(tr_msg('Меню создано. В игре нажми F10, затем Ctrl + Alt + F8.'))
 except Exception as e:alarm(owner,e)


def refresh_labels(p,old):
 panel=p/'LethargiaPanel';safe(panel,p)
 marker=panel/'hub-panel.json';safe(marker,p)
 settings=json.loads(read(marker));uid=settings['id']
 if not re.fullmatch('[a-f0-9]{32}',uid):return False
 fresh=cycles(p)
 if len(old)!=len(fresh):return False
 ids=settings.get('rows',list(range(min(len(old),LIMIT))))
 if not ids or len(ids)>LIMIT:return False
 rows=[fresh[i] for i in ids]
 for i,ns in enumerate(dict.fromkeys(r[4] for r in rows)):
  k=panel/f'keys_{i}.ini';safe(k,p)
  if read(k).splitlines()!=bindings(rows,uid,ns).splitlines():return False
 dst=panel/'buttons.dds';safe(dst,p)
 tmp=panel/(uuid.uuid4().hex+'.tmp')
 try:
  tmp.write_bytes(texture(rows));os.replace(tmp,dst)
 finally:
  if tmp.exists():tmp.unlink()
 return True
