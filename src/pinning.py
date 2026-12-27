"""Give a pinned window the same artwork as the running one."""
import ctypes as c
from uuid import UUID
from pathlib import Path
from contextlib import contextmanager
GUID=c.c_ubyte*16
def guid(s):return GUID.from_buffer_copy(UUID(s).bytes_le)
IID=guid('886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99')
FMT=guid('9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3')
APPID='Lethargia.Desktop.WuWa'
class Key(c.Structure):
 _fields_=[('fmt',GUID),('pid',c.c_uint32)]
class Value(c.Structure):
 _fields_=[('vt',c.c_uint16),('reserved',c.c_uint16*3),('ptr',c.c_void_p),('pad',c.c_void_p)]
def call(obj,index,*types):
 addr=c.cast(obj,c.POINTER(c.POINTER(c.c_void_p)))[0][index]
 return c.WINFUNCTYPE(c.c_long,c.c_void_p,*types)(addr)
def check(result):
 if result<0:raise OSError(hex(result & 0xffffffff))
@contextmanager
def store(target):
 obj=c.c_void_p()
 if isinstance(target,int):
  check(c.windll.shell32.SHGetPropertyStoreForWindow(c.c_void_p(target),c.byref(IID),c.byref(obj)))
 else:
  check(c.windll.shell32.SHGetPropertyStoreFromParsingName(str(target),None,2,c.byref(IID),c.byref(obj)))
 try:yield obj
 finally:call(obj,2)(obj)
def setprop(obj,n,text):
 k=Key(FMT,n);v=Value()
 if text is not None:
  buf=c.create_unicode_buffer(text);v.vt=31;v.ptr=c.cast(buf,c.c_void_p)
 check(call(obj,6,c.POINTER(Key),c.POINTER(Value))(obj,c.byref(k),c.byref(v)))
def readprop(obj,n):
 k=Key(FMT,n);v=Value()
 check(call(obj,5,c.POINTER(Key),c.POINTER(Value))(obj,c.byref(k),c.byref(v)))
 try:return c.wstring_at(v.ptr) if v.vt==31 and v.ptr else None
 finally:c.windll.ole32.PropVariantClear(c.byref(v))
def window(hwnd,base,clear=False):
 with store(hwnd) as obj:
  for n,s in ((2,'"'+str(base/'Lethargia.exe')+'"'),(3,str(base/'rounded.ico')+',0'),(4,'Lethargia'),(5,APPID)):
   setprop(obj,n,None if clear else s)
