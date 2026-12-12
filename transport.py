import os,sys,time,tempfile,subprocess,threading,queue,json
from pathlib import Path

class WindowListTimeout(queue.Empty):
 """A read-only window list request exhausted its reply budget."""

def mac_exec(read_fd,write_fd,command):
 """Map the pipe in a fresh interpreter, never in a threaded parent or preexec_fn."""
 import fcntl
 saved=[fcntl.fcntl(fd,fcntl.F_DUPFD,5) for fd in (read_fd,write_fd)]
 for fd in {read_fd,write_fd}:os.close(fd)
 for fd,dest in zip(saved,(3,4)):
  os.dup2(fd,dest,inheritable=True)
  os.close(fd)
 os.execv(command[0],command)

class Pipes:
 DEFAULT_REPLY_SECONDS=10
 reply_timeout=DEFAULT_REPLY_SECONDS
 reply_deadline=None
 def __init__(self,exe,isolated=True):
  self.exe=exe
  env={k:v for k,v in os.environ.items() if not k.upper().startswith(('CODEX_','OPENAI_','ELECTRON_'))}
  if not isolated:env=os.environ.copy()
  self.q=queue.Queue()
  self.n=0
  self.profile=None
  self.thread=None
  fds=[]
  try:
   r,self.w=os.pipe();fds.extend((r,self.w))
   self.r,w=os.pipe();fds.extend((self.r,w))
   args=[str(exe),'--remote-debugging-pipe']
   if sys.platform=='darwin':
    args=[sys.executable,'-I','-B','-S',str(Path(__file__).resolve()),'--mac-pipe',str(r),str(w),*args]
    startup=dict(pass_fds=(r,w))
   else:
    import msvcrt
    os.set_inheritable(r,True);os.set_inheritable(w,True)
    handles=[msvcrt.get_osfhandle(x) for x in (r,w)]
    args.append('--remote-debugging-io-pipes='+','.join(map(str,handles)))
    si=subprocess.STARTUPINFO()
    si.lpAttributeList={'handle_list':handles}
    if isolated:si.dwFlags|=subprocess.STARTF_USESHOWWINDOW;si.wShowWindow=subprocess.SW_HIDE
    startup=dict(startupinfo=si)
   if isolated:
    root=Path(tempfile.mkdtemp(prefix='SunroomProbe-'))
    self.profile=root/'profile';self.profile.mkdir();(root/'home').mkdir()
    env.update(CODEX_ELECTRON_USER_DATA_PATH=str(self.profile),CODEX_HOME=str(root/'home'))
    args.append('--user-data-dir='+str(self.profile))
   self.proc=subprocess.Popen(args,env=env,cwd=str(Path(exe).parent),**startup,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  except BaseException:
   for fd in fds:os.close(fd)
   raise
  os.close(r);os.close(w)
  self.thread=threading.Thread(target=self.reader,daemon=True)
  self.thread.start()
 def close(self):
  if self.w is not None:
   os.close(self.w);self.w=None
  if self.thread:self.thread.join(timeout=1)
 def reader(self):
  buf=b''
  try:
   while True:
    data=os.read(self.r,65536)
    if not data:break
    parts=(buf+data).split(b'\0')
    buf=parts.pop()
    for part in parts:
     msg=json.loads(part)
     if 'id' in msg:self.q.put(msg)
  except (OSError,ValueError):pass
  finally:
   os.close(self.r);self.r=None
   self.q.put(None)
 def send(self,method,params=None,session=None):
  self.n+=1
  msg=dict(id=self.n,method=method,params=params or {})
  if session:msg['sessionId']=session
  raw=json.dumps(msg).encode()+b'\0'
  while raw:raw=raw[os.write(self.w,raw):]
  return msg['id']

 def call(self,method,params=None,session=None,timeout=None,*,stage=None):
  timeout=self.reply_timeout if timeout is None else timeout
  label=f'{stage}（{method}）' if stage else method
  timeout_error=WindowListTimeout if method=='Target.getTargets' else queue.Empty
  if self.reply_deadline is not None and time.monotonic()>=self.reply_deadline:
   raise timeout_error(f'等待 {label} 前，启动时限已到')
  pending={self.send(method,params,session)}
  started=time.monotonic()
  until=started+timeout
  if self.reply_deadline is not None:until=min(until,self.reply_deadline)
  while True:
   try:result=self.q.get(timeout=max(0,until-time.monotonic()))
   except queue.Empty:
    now=time.monotonic()
    # Only repeat the read-only startup snapshot. Accept a late answer to either ID.
    if method=='Target.getTargets' and self.reply_deadline is not None and len(pending)==1 and now<self.reply_deadline:
     pending.add(self.send(method,params,session))
     until=min(now+timeout,self.reply_deadline)
     continue
    retry='（已重新查询一次）' if len(pending)>1 else ''
    raise timeout_error(f'{label} 等待 {now-started:.1f} 秒仍未收到回复{retry}') from None
   if result is None:raise EOFError('pipe ended')
   if result['id'] in pending:
    if 'error' in result:raise ValueError(result['error'].get('message','protocol error'))
    return result['result']
 def endtest(self):
  if self.profile and self.proc.poll() is None:
   self.proc.terminate(); self.proc.wait(timeout=8)
if __name__=='__main__':
 if sys.platform=='darwin' and sys.argv[1:2]==['--mac-pipe']:
  mac_exec(int(sys.argv[2]),int(sys.argv[3]),sys.argv[4:])
 p=Pipes(sys.argv[1])
 try:
  print('CDP via inherited handles',p.call('Browser.getVersion')['protocolVersion'])
  print('listener-file',(p.profile/'DevToolsActivePort').exists())
  time.sleep(2)
  print('targets',[(t['type'],t['url'].split(':')[0]) for t in p.call('Target.getTargets')['targetInfos']][:10])
 finally:p.endtest()
