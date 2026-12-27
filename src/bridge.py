from library import *
def serve():
 import msvcrt
 def stream(idx,mode):
  get=ctypes.windll.kernel32.GetStdHandle;get.restype=ctypes.c_void_p
  return os.fdopen(msvcrt.open_osfhandle(get(idx),os.O_BINARY|(os.O_RDONLY if mode=='rb' else os.O_WRONLY)),mode,buffering=0)
 src=stream(-10,'rb');dst=stream(-11,'wb')
 tools=[dict(name='lethargia_library',description='Read installed mods, active state and group. No changes.',inputSchema={'type':'object','properties':{'game':{'type':'string','enum':['wuwa','silver']}}}),dict(name='lethargia_keys',description='Read WuWa mod hotkeys by exact character/group name.',inputSchema={'type':'object','properties':{'character':{'type':'string'}},'required':['character']})]
 for line in src:
  try:
   msg=json.loads(line)
   if 'id' not in msg:continue
   out={'jsonrpc':'2.0','id':msg['id']};m=msg['method'];p=msg.get('params',{})
   if m=='initialize':result={'protocolVersion':p.get('protocolVersion','2025-06-18'),'capabilities':{'tools':{}},'serverInfo':{'name':'lethargia','version':'2.0'}}
   elif m=='ping':result={}
   elif m=='tools/list':result={'tools':tools}
   elif m=='tools/call':
    args=p.get('arguments',{})
    if p['name']=='lethargia_library':data=[(n,title(a),active(a)) for n,d,items in scan(int(args.get('game')=='silver')) for a in items]
    elif p['name']=='lethargia_keys':data=[(title(a),[(k[1],k[2]) for k in info(a)[1]]) for n,d,items in scan() if n.casefold()==args['character'].casefold() for a in items]
    else:raise ValueError()
    result={'content':[{'type':'text','text':json.dumps(data,ensure_ascii=False)}]}
   else:raise ValueError()
   out['result']=result
  except Exception:out={'jsonrpc':'2.0','id':msg.get('id') if isinstance(locals().get('msg'),dict) else None,'error':{'code':-32601,'message':'Unsupported request'}}
  dst.write((json.dumps(out,ensure_ascii=False)+'\n').encode())
