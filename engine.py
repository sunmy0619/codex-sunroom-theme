from transport import Pipes
import fontprefs
from contextusage import ContextUsage
import base64,sys,time,json,os
from pathlib import Path
from queue import Empty
import sqlite3
from uuid import UUID
from chatrelay import ChatRelay, mute_for
from urllib.parse import urlsplit
here=Path(__file__).resolve().parent
def mute_directory():return here
def local_faces():
 import hashlib
 folder=here/'TASK-09' if (here/'TASK-09').is_dir() else here
 pack_path=folder/'fontpack.json'
 filenames={'CloudRound':'CloudRound.ttf','LilyNote':'LilyNote.ttf','HornPudding':'HornPudding.ttf','CloudSupplement':'CloudSupplement.woff2'}
 if not pack_path.is_file():
  folder=here
  pack_path=here/'sunroom-fontpack.json'
  filenames={'CloudRound':'sunroom-cloud-round.ttf','LilyNote':'sunroom-lily-note.ttf','HornPudding':'sunroom-horn-pudding.ttf','CloudSupplement':'sunroom-cloud-supplement.woff2'}
 try:pack=json.loads(pack_path.read_text('utf8'))
 except (OSError,ValueError):return {}
 faces={}
 for name in ('CloudRound','LilyNote','HornPudding'):
  try:
   item=pack[name]
   raw=(folder/filenames[name]).read_bytes()
   if hashlib.sha256(raw).hexdigest()!=item['sha256']:continue
   faces['Sunroom'+name]=[item['title'],item['count'],base64.b64encode(raw).decode('ascii')]
  except (KeyError,OSError,TypeError):continue
 if 'SunroomCloudRound' in faces:
  try:
   extra=pack['CloudSupplement']
   raw=(folder/filenames['CloudSupplement']).read_bytes()
   if hashlib.sha256(raw).hexdigest()==extra['sha256']:
    faces['SunroomCloudRound'].extend([base64.b64encode(raw).decode('ascii'),extra['han']])
  except (KeyError,OSError,TypeError):pass
 return faces

def art_payload():
 for name in ('local-art.png','window.png','placeholder.png'):
  try:
   with (here/name).open('rb') as handle:raw=handle.read(10*1024*1024+1)
   if raw[:16]!=b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' or len(raw)>10*1024*1024:continue
   width,height=int.from_bytes(raw[16:20],'big'),int.from_bytes(raw[20:24],'big')
   if 1<=width<=4096 and 1<=height<=4096:return base64.b64encode(raw).decode('ascii'),name=='window.png'
  except OSError:continue
 return '',False

def payload(sample=False,*,study=False,private_output=False):
 css=(here/'room.css').read_text('utf-8-sig')
 js=(here/'room.js').read_text('utf-8-sig').strip()
 img,anchored=art_payload()
 try:scenes=(here/'scenes.js').read_text('utf-8-sig').strip() or 'null'
 except (OSError,UnicodeError):scenes='null'
 try:character=(here/'character.js').read_text('utf-8-sig').strip() or 'null'
 except (OSError,UnicodeError):character='null'
 try:environment=(here/'environment.js').read_text('utf-8-sig').strip() or 'null'
 except (OSError,UnicodeError):environment='null'
 companion=(here/'companion.js').read_text('utf-8-sig').strip()
 panel=(here/'fonts.js').read_text('utf-8-sig').strip()
 icons=(here/'icons.js').read_text('utf-8-sig').strip()
 theme=(here/'fonts.css').read_text('utf-8-sig')
 wings=(here/'wings.js').read_text('utf-8-sig').strip()
 whisper=(here/'whisper.js').read_text('utf-8-sig').strip()
 pet=(here/'minipet.js').read_text('utf-8-sig').strip()
 meter=(here/'contextmeter.js').read_text('utf-8-sig').strip()
 poses={key:'data:image/webp;base64,'+base64.b64encode((here/('mini-'+name+'.webp')).read_bytes()).decode('ascii')
        for key,name in [('wave','wave'),('sleep','sleep'),('stretch','stretch'),('walk','stroll-cycle'),('jump','turn-cycle')]}
 try:mascot='data:image/webp;base64,'+base64.b64encode((here/'dragon-girl.webp').read_bytes()).decode('ascii')
 except FileNotFoundError:mascot='data:image/png;base64,'+base64.b64encode((here/'mascot.png').read_bytes()).decode('ascii')
 options=dict(mascot=mascot,anchoredArt=anchored,study=study,privateOutput=private_output,originals=local_faces(),families=fontprefs.inventory(),defaults=fontprefs.DEFAULT,sample=sample,css=theme,
              icons=(here/'icons.svg').read_text('utf-8-sig'))
 options.update(mac=sys.platform=='darwin',miniPoses=poses,miniCSS=(here/'minipet.css').read_text('utf-8-sig'))
 return js+'('+json.dumps(css)+',"'+img+'",'+panel+','+icons+','+json.dumps(options).replace('<',r'\u003c')+','+whisper+','+companion+','+character+','+environment+','+scenes+','+wings+','+pet+','+meter+')'
def accepted(url):
 u=urlsplit(url)
 return u.scheme=='app' and u.netloc=='-' and u.path not in ('/application-network','/browser')
class Rooms:
 def __init__(self,p):
  self.p=p;self.seen={};self.code=payload(private_output=True);self.outputs={}
  self.startup_pages=[]
  self.refresh_pages_at=0
  self.saw_theme_page=False
  self.values,self.warning=fontprefs.read()
  self.revision=1
  self.context_usage=ContextUsage()
  self.context_sent={}
  self.whisper_revision=1
  self.greeted=False
  self.chat_relay=None
  self.chat_views={}
  self.closing={}
  self.latest={}
 def start_chats(self):
  if self.chat_relay or sys.platform=='darwin' and self.values['whisperMode']=='off':return
  try:self.chat_relay=ChatRelay(here,mute_directory())
  except OSError:
   if sys.platform!='darwin':raise
   self.values['whisperMode']='off';self.warning=True
 def stop_relay(self):
  if self.chat_relay:self.chat_relay.close()
  self.chat_relay=None
  self.chat_views.clear();self.closing.clear();self.latest.clear()
 def close_chats(self):
  self.context_usage.close()
  self.stop_relay()
 def chat_mute(self,chat):
  return mute_for(self.chat_relay.mute_folder,chat)
 def dispatch_context(self,views):
  # One local read per visible thread, even with two windows on the same chat.
  if self.values['contextDisplay']=='off':views={}
  chats={chat for _,chat,_ in views.values()}
  self.context_usage.retain(chats)
  usage={chat:self.context_usage.packet(chat) for chat in chats}
  sent={}
  for key,(port,chat,epoch) in views.items():
   packet=(port,chat,epoch,usage[chat])
   if self.context_sent.get(key)==packet or self._output(port,
      'function(...args){return this.context(...args)}',[chat,epoch,usage[chat]]) is True:
    sent[key]=packet
  self.context_sent=sent
 def sync_chat(self,key,port,result,view):
  try:
   UUID(view['chat'])
   muted,version=self.chat_mute(view['chat']).read()
  except (ValueError,KeyError,OSError,sqlite3.Error):
   view['chat']='';muted,version=True,0
  view.update(muted=bool(muted),version=version,port=port)
  dismissed=view.get('dismissed')
  if isinstance(dismissed,dict) and self.latest.get(dismissed.get('chat'),{}).get('id')==dismissed.get('id'):
   self.latest.pop(dismissed['chat'],None)
  previous=self.chat_views.get(key,{})
  same=all(previous.get(k)==view.get(k) for k in ('chat','turn','epoch','busy','visible'))
  view['since']=previous['since'] if same and 'since' in previous else time.monotonic()
  self.chat_views[key]=view
  if result.get('editing') and view['visible'] and view['chat'] and not view['busy'] and not muted:
   request=self._output(port,'function(){return this.connectionRequest()}',[])
   if (isinstance(request,dict) and request.get('chat')==view['chat'] and
       self.values['whisperClosing'] and self.values['whisperMode']!='off'):
    try:identifier=UUID(request['id']).hex
    except (ValueError,KeyError,TypeError,AttributeError):identifier=None
    if identifier:
     prior=previous.get('connection')
     if prior and prior[0]==identifier:reply=prior[1]
     else:
      from whisperconnect import connect
      reply=connect(view['chat'])
     view['connection']=(identifier,reply)
     self._output(port,'function(...args){this.connectionReply(...args)}',[identifier,reply])
  policy_key=(port,view['chat'],bool(muted),version)
  if previous.get('applied_policy')==policy_key or self._output(port,'function(...args){return this.policy(...args)}',[view['chat'],bool(muted),version]) is True:
   view['applied_policy']=policy_key
  request=result.pop('muteRequest',None)
  if request is None:return
  if (not isinstance(request,dict) or not view['chat'] or request.get('chat')!=view['chat']
      or type(request.get('muted')) is not bool or type(request.get('revision')) is not int):
   return 'conflict'
  try:self.chat_mute(view['chat']).save(request['muted'],request['revision'])
  except (ValueError,OSError,sqlite3.Error):return 'conflict'
  if request['muted']:
   self.closing.pop(view['chat'],None);self.latest.pop(view['chat'],None)
 def dispatch_chats(self):
  relay=self.chat_relay
  views={key:v for key,v in self.chat_views.items() if key in self.outputs and not v['muted']}
  policy=(self.values['whisperMode'],self.values['whisperWorking'],self.values['whisperClosing'],self.whisper_revision)
  if relay.policy!=policy and (policy[0]=='off' or relay.policy is None):
   self.closing.clear();self.latest.clear()
  if not policy[2]:self.closing.clear()
  relay.update(views,policy)
  for (chat,turn),call,version,born,line in relay.drain():
   if line=='finished':
    pending=self.closing.get(chat)
    if pending and pending['turn']==turn and pending['version']==version:pending['finished']=True
    continue
   record=dict(id=call,turn=turn,version=version,line=line)
   self.closing.pop(chat,None)
   if line['phase']=='closing':
    self.closing[chat]={**record,'finished':False}
   else:self.latest[chat]=record
  for target,v in self.chat_views.items():
   chat=v['chat'];port=self.outputs.get(target)
   if not port or v['port']!=port or not v['visible']:continue
   pending=self.closing.get(chat)
   if pending and pending['finished'] and not v['muted'] and pending['version']==v['version']:
    if self._output(port,'function(c,t){return this.finalSeen(c,t)}',[chat,pending['turn']]):
     self.latest[chat]=self.closing.pop(chat)
   record=self.latest.get(chat)
   if record and (v['muted'] or record['version']!=v['version'] or
       not policy[1 if record['line']['phase']=='working' else 2]):
    self.latest.pop(chat,None);record=None
   if not record and not v.get('hasRetained',True):continue
   self._output(port,'function(...args){return this.retain(...args)}',
                [chat,v['epoch'],record['id'] if record else None,record['line'] if record else None])
 def evaluate(self,session,context,expr,*,stage=None):
  v=self.p.call('Runtime.evaluate',dict(expression=expr,contextId=context,awaitPromise=True,returnByValue=True),session,stage=stage)
  if 'exceptionDetails' in v:raise RuntimeError(v['exceptionDetails'].get('text','Renderer error'))
  return v['result'].get('value')
 def bind_working_output(self,target,thread,turn):
  """Called only by a host that has independently verified the submitter and turn."""
  from whisper import valid_id
  port=self.outputs.get(target)
  if not port or not valid_id(thread) or not valid_id(turn) or self.values['whisperMode']=='off' or not self.values['whisperWorking']:return None
  token=self._output(port,'function(t,u){return this.arm(t,u)}',[thread,turn])
  if token:return target,port,token,self.whisper_revision
 def show_bound_working(self,ticket,line):
  from whisper import clean
  line=clean(line)
  if not ticket or not line or line['phase']!='working':return False
  target,port,token,revision=ticket
  if self.outputs.get(target)!=port or revision!=self.whisper_revision or self.values['whisperMode']=='off' or not self.values['whisperWorking']:return False
  return self._output(port,'function(token,line){return this.show(token,line)}',[token,line]) is True
 def _output(self,port,action,args):
  session,_,handle=port
  try:
   r=self.p.call('Runtime.callFunctionOn',dict(objectId=handle,functionDeclaration=action,
     arguments=[dict(value=x) for x in args],returnByValue=True),session)
   return r.get('result',{}).get('value') if 'exceptionDetails' not in r else None
  except (ValueError,KeyError,OSError,EOFError,Empty):return None
 def arm_whisper(self,session,context):
  return self.evaluate(session,context,'globalThis.sunroom?.armWhisper?.() ?? null')
 def deliver_whisper(self,session,context,lease,line):
  # The study host checks active-call or final completion events before delivery.
  if not lease or not isinstance(line,dict):return False
  args=json.dumps([lease,line],ensure_ascii=True)
  return self.evaluate(session,context,'globalThis.sunroom?.showWhisper?.(...'+args+') === true')
 def save_preferences(self,request,base_revision):
  if type(request) is not dict:return False
  policy=any(key.startswith('whisper') for key in request)
  if policy and (type(base_revision) is not int or not 1<=base_revision<=self.revision):return 'conflict'
  if policy and base_revision<self.whisper_revision:
   if request.get('whisperMode')!='off':return 'conflict'
   # An explicit off wins. A stale panel cannot change the other policy fields.
   request={k:v for k,v in request.items() if not k.startswith('whisper') or k=='whisperMode'}
  candidate={**self.values,**request}
  enabling=sys.platform=='darwin' and candidate['whisperMode']!='off' and not self.chat_relay
  if enabling:
   try:self.chat_relay=ChatRelay(here,mute_directory())
   except OSError:return False
  if not fontprefs.save(candidate):
   if enabling:self.stop_relay()
   return False
  if sys.platform=='darwin' and candidate['whisperMode']=='off' and self.chat_relay:self.stop_relay()
  if any(key.startswith('whisper') and value!=self.values.get(key) for key,value in request.items()):
   self.whisper_revision=self.revision+1
  self.values=candidate
  self.warning=False
  self.revision+=1
  return True
 def tick(self,target_infos=None):
  # During startup keep checking the verified frame while its document becomes ready.
  # Refresh promptly if its session is lost, and periodically if another window replaces it.
  starting=self.p.reply_deadline is not None
  if (target_infos is None and starting and self.startup_pages and time.monotonic()<self.refresh_pages_at
      and all(page['targetId'] in self.seen for page in self.startup_pages)):
   pages=self.startup_pages
  else:
   if target_infos is None:target_infos=self.p.call('Target.getTargets')['targetInfos']
   pages=[i for i in target_infos if i['type']=='page' and accepted(i['url'])]
   if starting:
    self.startup_pages=pages
    self.saw_theme_page |= bool(pages)
    self.refresh_pages_at=time.monotonic()+3
  targets={i['targetId']:i for i in pages}
  for key in list(self.seen):
   if key not in targets:self.seen.pop(key)
  for key in list(self.outputs):
   if key not in targets or self.seen.get(key)!=self.outputs[key][0]:self.outputs.pop(key)
  self.chat_views={k:v for k,v in self.chat_views.items() if k in self.outputs}
  context_views={}
  statuses=[]
  for key,t in targets.items():
   if key not in self.seen:
    session=self.p.call('Target.attachToTarget',dict(targetId=key,flatten=True))['sessionId']
    self.seen[key]=session
   session=self.seen[key]
   frame=self.p.call('Page.getFrameTree',{},session)['frameTree']['frame']
   if not accepted(frame['url']):
    self.outputs.pop(key,None)
    continue
   ctx=self.p.call('Page.createIsolatedWorld',dict(frameId=frame['id'],worldName='Sunroom.Appearance.v2'),session)['executionContextId']
   if key in self.outputs and self.outputs[key][:2]!=(session,ctx):self.outputs.pop(key)
   state_call='state()' if not self.chat_relay else 'state(false)'
   result=self.evaluate(session,ctx,f"location.protocol==='app:'&&location.host==='-'&&document.head&&document.body ? globalThis.sunroom?.{state_call}||'load' : 'pending'",stage='读取主题状态')
   if result=='load':
    loaded=self.p.call('Runtime.evaluate',dict(contextId=ctx,expression=self.code,awaitPromise=True),session,stage='加载主题')
    if 'exceptionDetails' in loaded:raise RuntimeError('Room initialization failed')
    result=loaded['result'].get('value')
    if handle:=loaded['result'].get('objectId'):
     self.outputs[key]=(session,ctx,handle);result={}
    elif result=='ready':result={}
   if isinstance(result,dict):
    mute_reply=None
    port=self.outputs.get(key)
    meter=not starting and self.values['contextDisplay']!='off'
    if port and (self.chat_relay or meter):
     view=self._output(port,'function(){return this.view()}',[])
     if isinstance(view,dict):
      context_chat=view.get('contextChat')
      if meter and view.get('context') and isinstance(context_chat,str) and context_chat:
       if view.get('contextPending'):self.context_sent.pop(key,None)
       context_views[key]=(port,context_chat,view['epoch'])
      if self.chat_relay:mute_reply=self.sync_chat(key,port,result,view)
    request=result.pop('saveFonts',None)
    reply=None
    if request is not None:
     reply=mute_reply or self.save_preferences(request,result.get('whisperBaseRevision'))
    preferences_changed=reply is not None or result.get('revision')!=self.revision
    if preferences_changed:
     args=json.dumps([self.values,self.warning,self.revision,reply])
     result=self.evaluate(session,ctx,'globalThis.sunroom?.fonts(...'+args+')',stage='同步主题设置')
    # A single startup greeting across tabs and renderer replacements.
    if not self.greeted and result.get('canGreet'):
     self.greeted=bool(self.evaluate(session,ctx,'globalThis.sunroom?.greet()',stage='启动问候'))
   statuses.append(result)
  self.dispatch_context(context_views)
  if self.chat_relay:self.dispatch_chats()
  return statuses
def probe():
 p=Pipes(sys.argv[1]);room=Rooms(p)
 try:
  print('pipe',p.call('Browser.getVersion')['protocolVersion'])
  for i in range(18):
   time.sleep(1)
   try:status=room.tick()
   except (RuntimeError,ValueError) as e:print(type(e).__name__,str(e)[:70]);continue
   print(i,status,flush=True)
   if any(isinstance(x,dict) and x['css'] for x in status):break
  print('has devtools port file',(p.profile/'DevToolsActivePort').exists())
 finally:p.endtest()
if __name__=='__main__':probe()
