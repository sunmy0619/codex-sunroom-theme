"""User-launched, per-process theme. No TCP listener, persistent debugger or copy of Codex."""
import queue,ctypes,os,sys,subprocess,time,json,winreg,datetime
from ctypes import wintypes
from pathlib import Path
from engine import Rooms, Pipes, here
from transport import WindowListTimeout, quiet
from startup_log import StartupLog
from winclient import store_client, package_exe, package_version
K=ctypes.WinDLL('kernel32',use_last_error=True)
K.CreateMutexW.restype=K.OpenEventW.restype=ctypes.c_void_p
K.CloseHandle.argtypes=K.SetEvent.argtypes=[ctypes.c_void_p]
def notice(msg,mode=64):
 return ctypes.windll.user32.MessageBoxW(None,msg,'晴空之室 · Codex',mode|0x10000)
def log(text):
 try:(here/'state.txt').write_text(datetime.datetime.now().isoformat(timespec='seconds')+' '+text,encoding='utf8')
 except OSError:pass
def client():
 try:return store_client()
 except (OSError,AttributeError):
  return appx_client()
def appx_client():
 script=r"""
$ErrorActionPreference='Stop'
$env:PSModulePath="$PSHOME\Modules;"+$env:PSModulePath
$items=@(Get-AppxPackage -Name OpenAI.Codex)
if($items.Count -ne 1){throw 'package'}
$p=$items[0]
if($p.SignatureKind -ne 'Store' -or $p.PackageFamilyName -ne 'OpenAI.Codex_2p2nqsd0c76g0'){throw 'package'}
$running=@(Get-Process -Name ChatGPT -ErrorAction SilentlyContinue | Where-Object {$_.Path -like '*\WindowsApps\OpenAI.Codex_*__2p2nqsd0c76g0\app\ChatGPT.exe'}).Count
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
[pscustomobject]@{location=$p.InstallLocation;name=$p.PackageFullName;running=$running}|ConvertTo-Json -Compress
"""
 shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
 info=json.loads(subprocess.check_output([str(shell),'-NonInteractive','-NoProfile','-Command',script],creationflags=subprocess.CREATE_NO_WINDOW,stderr=subprocess.DEVNULL,timeout=18).decode('utf-8-sig'))
 return dict(exe=str(package_exe(info['location'],info['name'])),running=info['running'],lookup='appx')
def legacy():
 return Path(os.environ['LOCALAPPDATA'])/'CloudWindowCodex'/'Cloud.exe'
def auto():
 try:
  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
   return winreg.QueryValueEx(key,'CloudWindowCodex')[0]=='"'+str(legacy())+'"'
 except OSError:return False
def suspend():
 h=K.OpenEventW(2,False,r'Local\CloudWindowCodexV1')
 if not h:return False
 try:return bool(K.SetEvent(h))
 finally:K.CloseHandle(h)
STARTUP_REPLY_SECONDS=30
PROBE_READY_SECONDS=60
LAUNCH_READY_SECONDS=90
WINDOW_APPEAR_SECONDS=180

def visible_process_window(pid):
 """Observe visible top-level windows owned by this PID, without reading their titles."""
 user=ctypes.WinDLL('user32',use_last_error=True)
 callback_type=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
 user.EnumWindows.argtypes=[callback_type,wintypes.LPARAM]
 user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
 user.IsWindowVisible.argtypes=[wintypes.HWND]
 found=False
 @callback_type
 def inspect(hwnd,unused):
  nonlocal found
  owner=wintypes.DWORD()
  user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
  if owner.value==pid and user.IsWindowVisible(hwnd):
   found=True
   return False
  return True
 completed=user.EnumWindows(inspect,0)
 if found:return True
 if completed:return False
 return None

def wait_for_desktop_window(proc,until):
 log(f'等待本次 Codex 进程显示窗口 pid={proc.pid}')
 while True:
  code=proc.poll()
  if code is not None:
   raise StartupError(f'等待窗口期间 Codex 启动进程已退出，退出码 {code}')
  visible=visible_process_window(proc.pid)
  if visible is not False:return visible
  remaining=until-time.monotonic()
  if remaining<=0:
   raise StartupError(f'启动后 {WINDOW_APPEAR_SECONDS} 秒内，仍未观察到本次 Codex 进程的可见窗口')
  time.sleep(min(.5,remaining))

class StartupError(Exception):
 pass

def initial_targets(p):
 try:
  return p.call('Target.getTargets',timeout=STARTUP_REPLY_SECONDS)['targetInfos']
 except (queue.Empty,EOFError,OSError) as err:
  code=p.proc.poll()
  if code is not None:
   detail=f'Codex 启动进程已退出（退出码 {code}）'
  elif isinstance(err,queue.Empty):
   detail=f'等待 {STARTUP_REPLY_SECONDS} 秒仍未收到回复，启动进程仍在运行'
  else:
   detail='启动通信管道已断开或读写失败'
  raise StartupError('获取窗口列表（Target.getTargets）失败：'+detail) from None

def theme(exe,probe=False,report=quiet):
 report('prepare')
 p=Pipes(exe,isolated=probe,report=report)
 started=time.monotonic()
 launch_time=datetime.datetime.now().isoformat(timespec='seconds')
 stopped=False
 renderer=None
 try:
  last='';loaded=False;reason='closed';results=[]
  report('created',identity=getattr(p,'identity','unknown'))
  first_targets=initial_targets(p)
  report('targets')
  waiting_for_window=not probe and visible_process_window(p.proc.pid) is False
  p.reply_timeout=STARTUP_REPLY_SECONDS
  p.reply_deadline=time.monotonic()+(PROBE_READY_SECONDS if probe else LAUNCH_READY_SECONDS)
  report('assets')
  renderer=Rooms(p)
  if not probe:
   # The optional local relay may be locked or unavailable. Rooms can
   # render the theme and context meter without a whisper connection.
   try:renderer.start_chats()
   except OSError as err:
    report('whisper-unavailable',kind=type(err).__name__,winerror=getattr(err,'winerror',None))
  report('theme-loading')
  while p.proc.poll() is None:
   try:
    targets,first_targets=first_targets,None
    results=renderer.tick(targets)
    active=any(isinstance(r,dict) and r.get('active') and r.get('painted') for r in results)
    ready=any(isinstance(r,dict) and r.get('css') for r in results)
    if not loaded and (ready or active):report('theme-ready')
    loaded |= ready or active
    if loaded:
     p.reply_timeout=p.DEFAULT_REPLY_SECONDS
     if not probe:p.reply_deadline=None
    if ready and not probe and not stopped:stopped=suspend()
    state='active' if active else 'theme-ready' if ready else 'away' if loaded else 'waiting'
    if active:
     page=next(r for r in results if isinstance(r,dict) and r.get('active') and r.get('painted'))
     slot=page.get('settingsSlot')
     if slot not in ('sidebar','compact','appearance'):slot='none'
     known={'attach','copy','new-chat','search','send','settings','sidebar','stop','home','library','scheduled','filter','folder','folder-open','more','share','panel','like','listen','mic','voice','select','permissions','reasoning','dislike','space','plugins','branches','orbit','outline','back','forward','activity'}
     kinds=sorted(known.intersection(page.get('iconKinds',[])))
     state+=f" settings={slot} composer={int(bool(page.get('composerStyled')))} editor={int(bool(page.get('editorReady')))}"
     if 'iconKinds' in page:state+=" icons="+(','.join(kinds) or 'none')
    if state!=last:log(('test ' if probe else '')+state);last=state
    if ready and probe:
     port=(p.profile/'DevToolsActivePort').exists()
     report('check-ready',port=int(port))
     print('blank profile theme ready | port file:',port,flush=True);return
    if not loaded and time.monotonic()>=p.reply_deadline and not renderer.saw_theme_page:
     raise WindowListTimeout('尚未发现可加载主题的页面')
   except (ValueError,RuntimeError,KeyError):
    renderer.seen.clear()
   except (BrokenPipeError,EOFError,OSError,queue.Empty) as err:
    if waiting_for_window and not loaded and isinstance(err,WindowListTimeout):
     waiting_for_window=False
     try:visible=wait_for_desktop_window(p.proc,started+WINDOW_APPEAR_SECONDS)
     except StartupError as window_err:
      raise StartupError(f'{err}。{window_err}') from None
     if visible:
      p.reply_deadline=time.monotonic()+LAUNCH_READY_SECONDS
      continue
    if isinstance(err,queue.Empty) and (probe or not loaded):
     progress='已识别到可加载主题的页面' if renderer.saw_theme_page else '此前的窗口列表里尚无可加载主题的页面'
     raise StartupError(f'{progress}。主题初始化超时：{err}') from None
    if probe:
     break
    reason='closed pipe' if loaded else 'closed before ready'
    if isinstance(err,queue.Empty) and p.proc.poll() is None:
     time.sleep(.7)
     continue
    break
   if p.reply_deadline is not None and time.monotonic()>=p.reply_deadline:
    detail='已识别到可加载主题的页面，但主题未就绪' if renderer.saw_theme_page else '尚未发现可加载主题的页面'
    raise StartupError('已收到窗口列表，启动等待结束：'+detail)
   editing=any(isinstance(r,dict) and r.get('editing') for r in results)
   fast=editing or renderer.context_usage.pending or renderer.chat_relay and renderer.values['whisperMode']!='off'
   time.sleep(.2 if not loaded and time.monotonic()-started<6 else
              .25 if fast else .7 if probe or last=='waiting' else 1.2)
  if not loaded:
   code=p.proc.poll()
   detail='通信管道已关闭' if code is None else f'启动进程退出码 {code}'
   raise StartupError('已收到窗口列表，但主题就绪前连接结束：'+detail)
  if probe:raise RuntimeError('Unexpected exit')
 except StartupError as err:
  code=p.proc.poll()
  report('startup-ended',code=code)
  if probe:raise
  if code is None:
   visible=visible_process_window(p.proc.pid)
   state={True:'此进程有可见窗口',False:'未观察到此进程的可见窗口',None:'窗口状态未知'}[visible]
  else:state=f'进程已退出，退出码 {code}'
  raise StartupError(f'{err}。本次启动 {launch_time}，PID {p.proc.pid}，{state}') from None
 finally:
  if renderer:renderer.close_chats()
  try:
   if probe:p.endtest()
   elif loaded and p.proc.poll() is None:p.proc.wait()
  finally:p.close()
  if not probe:
   code=p.proc.poll()
   if loaded:report('exit' if code is not None else 'disconnected',code=code)
   if stopped and auto() and legacy().is_file():
    try:subprocess.Popen([str(legacy())],cwd=legacy().parent,creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:reason='closed legacy unavailable'
   if code:reason+=f' exit={code}'
   log(reason)

def lookup(report):
 report('lookup')
 spec=client()
 resources=Path(spec['exe']).parent/'resources'
 def available(name):
  try:return int((resources/name).is_file())
  except OSError:return -1
 report('package',source=spec.get('lookup','appx'),version=package_version(spec['exe']),
        running=spec['running'],cli=available('codex.exe'),rg=available('rg.exe'),node=available('cua_node/bin/node.exe'))
 return spec

def main(report=quiet):
 if '--check' in sys.argv:
  spec=lookup(report)
  print('verified package',package_version(spec['exe']),'existing processes',spec['running'],flush=True)
  theme(spec['exe'],True,report);return
 lock=K.CreateMutexW(None,False,r'Local\SunroomEmbeddedV2')
 if not lock:raise OSError()
 if ctypes.get_last_error()==183:
  report('already-running')
  os.startfile(r'shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App');return
 spec=lookup(report)
 while spec['running']:
  if notice('当前 Codex 仍在运行。请先保存工作并从系统托盘完全退出 Codex，然后点“重试”。\n\n取消会保留当前窗口，不会强制结束任何任务。',0x35)!=4:
   report('cancelled');return
  spec=lookup(report)
 theme(spec['exe'],report=report)
def run():
 probe='--check' in sys.argv
 report=StartupLog(here,probe)
 report('start',python='.'.join(map(str,sys.version_info[:3])),isolated=sys.flags.isolated,
        entry='pythonw' if Path(sys.executable).stem.lower()=='pythonw' else 'python')
 try:main(report)
 except StartupError as e:
  report.failure(e)
  log(str(e))
  if probe:raise SystemExit(str(e)) from None
  notice(str(e)+'。可用原图标打开 Codex。',48)
 except Exception as e:
  stage=report.stage
  report.failure(e)
  winerror=getattr(e,'winerror',None)
  detail=type(e).__name__+(f' WinError {winerror}' if winerror is not None else '')
  log(f'error {stage} {detail}')
  if stage=='spawn' and isinstance(e,PermissionError):
   entry='商店桌面别名' if report.route=='alias' else '商店程序路径'
   msg=f'Windows 拒绝从{entry}启动 Codex（{detail}）。请先用官方图标打开，检查“管理应用执行别名”中的 chatgpt-desktop.exe 是否启用。无需修改 WindowsApps 权限。'
  elif stage=='assets' and isinstance(e,PermissionError):
   msg=f'无法读取晴空之室的主题文件（{detail}）。请保存工作并从托盘退出 Codex，用新版安装包重新安装主题。'
  elif stage=='identity-mismatch':
   msg='未能确认启动的程序属于当前商店安装（identity-mismatch）。请保存工作，从托盘退出 ChatGPT / Codex，用官方图标打开一次，完全退出后再试。若仍失败，请反馈商店版本号和安装盘符，无需更改 WindowsApps 权限。'
  elif stage=='lookup':
   msg=f'未能确认当前用户的微软商店版 Codex（{detail}）。请先用官方图标打开并检查商店安装状态。'
  elif stage=='already-running':
   msg=f'晴空之室已在运行，未能切回 Codex（{detail}）。请从任务栏或系统托盘打开已有窗口。'
  else:msg=f'主题未能启动（{stage}，{detail}）。可用原图标打开 Codex。'
  if probe:raise SystemExit(msg) from None
  notice(msg,48)


if __name__=='__main__':run()
