(function createContextMeter(){
 'use strict';
 const slot=document.createElement('div'),tip=document.createElement('div');
 slot.dataset.sunContext='';
 slot.innerHTML='<span tabindex="0" role="img"><i aria-hidden="true"></i><span></span><b></b><span></span><span></span></span>';
 tip.dataset.sunContextTip='';tip.setAttribute('role','tooltip');
 const chip=slot.firstChild,[ring,label,percent,counts,left]=chip.children;
 const number=new Intl.NumberFormat('en-US');
 const short=n=>n<1000?String(n):+(n/1000).toFixed(1)+'k';
 let mode='off',language='',box=null,editor=null,epoch=null,value,frame=0;
 const t=(zh,en)=>language==='en'?en:zh;
 function hide(){tip.remove()}
 function show(){
  if(!chip.isConnected)return;
  if(!tip.isConnected)document.body.append(tip);
  const r=chip.getBoundingClientRect(),w=tip.offsetWidth,h=tip.offsetHeight;
  const x=Math.max(6,Math.min(innerWidth-w-6,r.left+(r.width-w)/2));
  const pet=document.querySelector('[data-sun-mini-girl]')?.getBoundingClientRect();
  const clearance=pet&&pet.left<x+w&&pet.right>x?52:0;
  const above=box.getBoundingClientRect().top-h-8-clearance;
  tip.style.left=Math.round(x)+'px';
  tip.style.top=Math.round(above>=4?above:Math.max(4,r.top-h-7))+'px';
 }
 chip.onmouseenter=chip.onfocus=show;
 chip.onmouseleave=()=>{if(!chip.matches(':focus'))hide()};
 chip.onblur=hide;
 chip.onkeydown=e=>{if(e.key==='Escape'){hide();e.stopPropagation()}};
 function render(){
  label.textContent=t('上下文','Context');
  const [used,total]=Array.isArray(value)?value:[null,null];
  const title=t('上下文窗口','Context window');
  const ratio=total?used/total*100:0;
  ring.style.setProperty('--sun-used',ratio+'%');
  slot.toggleAttribute('data-unmeasured',!total);
  counts.textContent=left.textContent='';
  let details;
  if(total){
   const remaining=total-used,pct=Math.round(ratio)+'%';
   percent.textContent=pct;
   counts.textContent=short(used)+' / '+short(total);
   left.textContent=t('剩余 '+short(remaining),short(remaining)+' left');
   details=[title+'  ·  '+pct,
    t('已用 ','Used ')+number.format(used)+' / '+number.format(total)+' tokens',
    t('剩余 ','Remaining ')+number.format(remaining)+' tokens'];
  }else if(used!==null){
   percent.textContent=t('上限未知','Limit unknown');
   if(used)counts.textContent=t('最近记录 ','Last count ')+short(used);
   details=[title, ...(used?[t('最近记录 ','Last count ')+number.format(used)+' tokens']:[]),
    t('Codex 未提供窗口上限，无法计算占比。','Codex did not report a window limit for this chat.')];
  }else if(value==='unavailable'){
   percent.textContent=t('暂无记录','No data');
   details=[title,t('暂时读不到这条聊天的本地记录。','Local usage for this chat is unavailable.'),
    t('晴空之室会自动重试。','Sunroom will retry automatically.')];
  }else{
   percent.textContent=t('待更新','Pending');
   details=[title,t('正在等待 Codex 报告本轮用量。','Waiting for Codex to report usage for this turn.')];
  }
  chip.setAttribute('aria-label',details.join(', '));
  tip.textContent=details.join('\n');
  if(tip.isConnected)show();
 }
 // Use the free space between controls only when it is clear of the editor.
 // A single-line composer or a crowded toolbar gets its own row in normal flow.
 function layout(){
  frame=0;
  if(!box?.isConnected||!editor?.isConnected||!slot.isConnected)return;
  const rect=box.getBoundingClientRect(),input=editor.getBoundingClientRect();
  const lead=box.querySelector('[data-composer-leading-controls]');
  const trail=box.querySelector('[data-composer-trailing-controls]');
  const wide=mode==='detailed'&&rect.width>=400;
  slot.toggleAttribute('data-wide',wide);
  let inline=false;
  if(lead&&trail&&slot.offsetParent===box){
   const a=lead.getBoundingClientRect(),b=trail.getBoundingClientRect();
   const y=b.top+b.height/2,gap=b.left-a.right;
   inline=a.width>0&&b.width>0&&a.height>0&&b.height>=22&&Math.abs(y-a.top-a.height/2)<8&&
    input.bottom<=y-11&&gap>=chip.offsetWidth+16&&y>=rect.top+11&&y<=rect.bottom-11;
   const x=a.right+gap/2;
   if(inline){
    // Optional controls may appear in the middle of the native toolbar.
    const radius=chip.offsetWidth/2+4;
    for(const node of box.querySelectorAll('button,[role=button],input,select,[data-sun-fonts]')){
     const r=node.getBoundingClientRect();
     if(r.width&&r.height&&r.left<x+radius&&r.right>x-radius&&r.top<y+11&&r.bottom>y-11){inline=false;break}
    }
   }
   if(inline){
    slot.style.setProperty('--sun-meter-x',Math.round(x-rect.left-box.clientLeft)+'px');
    slot.style.setProperty('--sun-meter-y',Math.round(y-rect.top-box.clientTop)+'px');
   }
  }
  slot.toggleAttribute('data-inline',inline);
  if(tip.isConnected)show();
 }
 function queue(){if(box&&!frame)frame=requestAnimationFrame(layout)}
 const sizes=new ResizeObserver(queue);
 function clear(){
  sizes.disconnect();cancelAnimationFrame(frame);frame=0;
  box=editor=epoch=null;value=undefined;
  hide();slot.remove();
 }
 function configure(next,lang){
  if(mode===next&&language===lang)return;
  mode=next;language=lang;slot.lang=tip.lang=lang;
  if(mode==='off')clear();
  else if(box){render();queue()}
 }
 function track(owner,input,id){
  if(!owner||mode==='off'){
   if(box)clear();
   return false;
  }
  if(box!==owner||editor!==input||slot.parentNode!==box){
   clear();box=owner;editor=input;
   slot.removeAttribute('data-inline');box.append(slot);
   for(const node of [box,editor,...box.querySelectorAll('[data-composer-leading-controls],[data-composer-trailing-controls]')])sizes.observe(node);
  }
  if(epoch!==id){epoch=id;value=undefined;render();queue()}
  return true;
 }
 function receive(id,usage){
  if(!box||epoch!==id)return false;
  if(usage!==null&&usage!=='unavailable'&&(!Array.isArray(usage)||usage.length!==2||
     !Number.isSafeInteger(usage[0])||usage[0]<0||usage[1]!==null&&
     (!Number.isSafeInteger(usage[1])||usage[1]<=0||usage[0]>usage[1])))return false;
  value=usage;render();queue();return true;
 }
 return {configure,track,receive,queue,clear,pending:()=>value===undefined};
})
