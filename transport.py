import os,sys,time,tempfile,subprocess,threading,queue,json
from pathlib import Path
from winclient import desktop_alias, process_identity

def quiet(stage,**details):
 pass

def start_process(exe,args,env,si,report):
 """Keep the inherited pipe handles. Never shell out to an unverified PATH entry."""
 # Running a registered app does not require access to its protected folder
 # as a working directory. Keep both launch routes out of WindowsApps.
 options=dict(cwd=str(Path(os.environ['SystemRoot'])/'System32'),env=env,startupinfo=si,
              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 with desktop_alias(exe) as alias:
  if alias:
   report('spawn',route='alias')
   try:
    # Use the verified alias to launch, but keep ChatGPT.exe as argv[0].
    # Otherwise notification activation can select a different profile and lock.
    return subprocess.Popen(args,executable=alias,**options)
   except FileNotFoundError as err:
    # Only if the alias vanished before Windows created a process (e.g. Store update).
    if err.winerror not in (2,3):raise
    report('alias-missing',winerror=err.winerror)
 report('spawn',route='direct')
 return subprocess.Popen(args,**options)

def probe_environment(root):
 # Separate user data, CLI state and the runtime relocation cache. Do not pass
 # tokens, private bindings or the existing Codex tool environment to this check.
 allowed={'SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','COMMONPROGRAMFILES','COMMONPROGRAMFILES(X86)',
          'COMMONPROGRAMW6432','PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMW6432','PROGRAMDATA','PUBLIC',
          'ALLUSERSPROFILE','OS','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','COMPUTERNAME',
          'USERNAME','USERDOMAIN','PATHEXT'}
 env={k:v for k,v in os.environ.items() if k.upper() in allowed}
 for key,name in [('CODEX_ELECTRON_USER_DATA_PATH','profile'),('CODEX_HOME','home'),('USERPROFILE','user'),
                  ('LOCALAPPDATA','local'),('APPDATA','roaming'),('TEMP','temp')]:
  (root/name).mkdir()
  env[key]=str(root/name)
 env.update(HOME=env['USERPROFILE'],TMP=env['TEMP'],GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='NUL',
            GIT_TERMINAL_PROMPT='0',GIT_ALLOW_PROTOCOL='file',
            PATH=str(Path(env['SYSTEMROOT'])/'System32')+os.pathsep+env['SYSTEMROOT'])
 return env

class WindowListTimeout(queue.Empty):
 """A read-only window list request exhausted its reply budget."""

class Pipes:
 DEFAULT_REPLY_SECONDS=10
 reply_timeout=DEFAULT_REPLY_SECONDS
 reply_deadline=None
 def __init__(self,exe,isolated=True,*,report=quiet):
  self.exe=exe
  self.temporary=None
  self.q=queue.Queue()
  self.n=0
  self.profile=None
  self.thread=None
  fds=[]
  try:
   r,self.w=os.pipe();fds.extend((r,self.w))
   self.r,w=os.pipe();fds.extend((self.r,w))
   os.set_inheritable(r,True);os.set_inheritable(w,True)
   import msvcrt
   handles=[msvcrt.get_osfhandle(x) for x in (r,w)]
   args=[exe,'--remote-debugging-pipe','--remote-debugging-io-pipes='+','.join(map(str,handles))]
   si=subprocess.STARTUPINFO()
   if isolated:
    self.temporary=tempfile.TemporaryDirectory(prefix='SunroomProbe-',ignore_cleanup_errors=True)
    root=Path(self.temporary.name)
    self.profile=root/'profile'
    env=probe_environment(root)
    args.extend(['--user-data-dir='+str(self.profile),'--no-first-run','--disable-background-networking',
                 '--proxy-server=http://127.0.0.1:1'])
    si.dwFlags|=subprocess.STARTF_USESHOWWINDOW;si.wShowWindow=subprocess.SW_HIDE
   else:
    env=os.environ.copy()
   report('environment',cli_override=int(bool(env.get('CODEX_CLI_PATH'))),
          runtime_hint=int(bool(env.get('CODEX_APP_RUNTIME_CLI_PATH'))))
   si.lpAttributeList={'handle_list':handles}
   self.proc=start_process(exe,args,env,si,report)
   self.identity=process_identity(self.proc,exe)
   if self.identity=='mismatch':
    report('identity-mismatch')
    raise OSError('Unexpected Store process')
  except BaseException:
   for fd in fds:os.close(fd)
   if self.temporary:self.temporary.cleanup()
   raise
  os.close(r);os.close(w)
  self.thread=threading.Thread(target=self.reader,daemon=True)
  self.thread.start()
 def close(self):
  if self.w is not None:
   os.close(self.w);self.w=None
  if self.thread:self.thread.join(timeout=1)
  if self.temporary and self.proc.poll() is not None:
   self.temporary.cleanup()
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
   if self.identity=='unknown' and process_identity(self.proc,self.exe) in ('unknown','mismatch'):
    raise OSError('Cannot verify test process')
   self.proc.terminate(); self.proc.wait(timeout=8)
if __name__=='__main__':
 p=Pipes(sys.argv[1])
 try:
  print('CDP via inherited handles',p.call('Browser.getVersion')['protocolVersion'])
  print('listener-file',(p.profile/'DevToolsActivePort').exists())
  time.sleep(2)
  print('targets',[(t['type'],t['url'].split(':')[0]) for t in p.call('Target.getTargets')['targetInfos']][:10])
 finally:p.endtest();p.close()
