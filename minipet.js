(function createMiniPet(host,options,motion,previewOnly){
 'use strict';
 const shadow=host.attachShadow({mode:'closed'});
 const style=document.createElement('style');
 style.textContent=options.miniCSS;
 const travel=document.createElement('div'),figure=document.createElement('div');
 travel.id='travel';figure.id='figure';travel.append(figure);shadow.append(style,travel);
 const layers={};
 const sheets={};
 for(const [name,url] of Object.entries({rest:options.mascot,...options.miniPoses})){
  const layer=document.createElement('div');
  layer.className='pose';layer.dataset.pose=name;layers[name]=layer;
  if(name==='jump'||name==='walk'){
   const cel=document.createElement('div');
   cel.className='cel';cel.style.backgroundImage='url("'+url+'")';
   layer.append(cel);sheets[name]=cel;
  }else{
   const img=new Image();img.alt='';img.draggable=false;img.src=url;layer.append(img);
   if(name==='wave'){
    img.className='body';const palm=img.cloneNode();palm.className='palm';layer.append(palm);
   }else if(name==='sleep'){
    const snore=document.createElement('span');snore.className='snore';
    for(let i=0;i<3;i++){const z=document.createElement('span');z.textContent='z';snore.append(z)}
    layer.append(snore);
   }
  }
  figure.append(layer);
 }
 function pose(name){
  for(const [key,layer] of Object.entries(layers))layer.classList.toggle('active',key===name);
 }
 function cel(name,index){
  sheets[name].style.backgroundPosition=(index%3*50)+'% '+(Math.floor(index/3)*100)+'%';
 }
 let state='rest',timer=0,raf=0,animation=null,visible=false,working=false;
 let chat='',turn='',priorFinal='',sawSleep=false,interrupted=false,finishUntil=0;
 let intent=null,pendingWave=false,nextIdle='walk',idleAt=0,moveRoom=0;
 pose('rest');
 function stopClocks(){
  clearTimeout(timer);cancelAnimationFrame(raf);timer=raf=0;
 }
 function reset(){
  stopClocks();animation?.cancel();animation=null;
  travel.style.transform='';figure.style.transform='';state='rest';host.dataset.petState=state;
  pose('rest');sawSleep=false;finishUntil=0;
 }
 function glide(frames,duration){
  animation?.cancel();
  animation=figure.animate(frames.map(transform=>({transform})),{duration,easing:'ease-in-out',fill:'forwards'});
 }
 function idle(){
  if(!visible||state!=='rest'||working)return;
  const delay=idleAt-performance.now();
  if(delay>0){timer=setTimeout(idle,delay);return}
  const name=nextIdle;nextIdle=name==='walk'?'nap':'walk';act(name);
 }
 function settle(){act(working?'sleep':'rest')}
 function sequence(duration,draw,done){
  const start=performance.now();
  function frame(now){
   const ms=Math.min(duration,Math.max(0,now-start));draw(ms);
   if(ms<duration)raf=requestAnimationFrame(frame);else done();
  }
  frame(start);
 }
 function turnJump(){
  sequence(1160,ms=>{
   const t=Math.min(1,Math.max(0,(ms-180)/740));
   const squash=ms<180?.13*Math.sin(Math.PI*ms/180):ms>920?.12*Math.sin(Math.PI*(ms-920)/240):0;
   cel('jump',Math.round(6*t*t*(3-2*t))%6);
   figure.style.transform='translateY('+(-220*t*(1-t))+'%) scale('+(1+squash*.4)+','+(1-squash)+')';
  },settle);
 }
 function stroll(){
  const dir=Math.sign(moveRoom)||1,size=host.getBoundingClientRect().width;
  const distance=Math.abs(moveRoom),stride=size*1.05/4,pause=720;
  if(distance<1){settle();return}
  // Keep the old cruising pace and gait. A wider composer needs more strides.
  const cruiseTime=880*distance/stride,rampTime=Math.min(480,cruiseTime);
  const leg=cruiseTime+rampTime;
  sequence(leg*2+pause,ms=>{
   const back=ms>=leg+pause,turning=ms>=leg&&!back,wait=ms-leg;
   const t=Math.min(1,(back?ms-leg-pause:ms)/leg),r=rampTime/leg;
   const fraction=(t<r?t*t/(2*r):t>1-r?1-r-(1-t)*(1-t)/(2*r):t-r/2)/(1-r);
   const facing=back||turning&&wait>pause/2?-dir:dir;
   const pivot=turning&&wait>=90&&wait<pause-90;
   pose(pivot?'jump':'walk');sheets.walk.style.transform=facing<0?'scaleX(-1)':'';
   if(pivot)cel('jump',Math.abs(wait-pause/2)<115?0:facing>0?1:5);
   else cel('walk',turning||Math.min(t,1-t)*leg<200?1:Math.floor(fraction*distance/stride*6)%6);
   travel.style.transform='translateX('+(dir*distance*(back?1-fraction:fraction))+'px)';
  },settle);
 }
 function act(name){
  if(!visible)return;
  const from=getComputedStyle(figure).transform,previous=state;
  stopClocks();animation?.cancel();animation=null;figure.style.transform=from;
  travel.classList.toggle('striding',name==='walk');travel.style.transform='';
  state=name;host.dataset.petState=name;
  const still=motion.matches;
  const lead=still||previous===name?0:previous==='sleep'||previous==='nap'?180:110;
  const dip=previous==='sleep'||previous==='nap'?'scale(.99,1.035)':
   name==='sleep'||name==='nap'?'scale(1.035,.91)':'scale(1.018,.955)';
  function arrive(){
   animation?.cancel();animation=null;figure.style.transform='';
   if(name==='jump')cel('jump',0);
   if(name==='walk')cel('walk',1);
   pose(name==='nap'?'sleep':name);
   if(name==='sleep')sawSleep=true;
   if(!still&&name==='jump'){turnJump();return}
   if(!still&&name==='walk'){glide([dip,'none'],210);stroll();return}
   if(!still)glide(name==='stretch'?[dip,'scale(.985,1.055)','scale(.985,1.055)','scale(1.008,.987)','none']:[lead?dip:from,'none'],name==='stretch'?1380:240);
   if(name==='rest'){if(!previewOnly){idleAt=performance.now()+12000;idle()}}
   else if(name!=='sleep')timer=setTimeout(settle,name==='nap'?6500:still?700:name==='wave'?1250:1480);
  }
  if(lead){glide([from,dip],lead);timer=setTimeout(arrive,lead)}else arrive();
 }
 function activity(typing){
  idleAt=performance.now()+12000;
  if(visible&&!working&&(state==='walk'||state==='nap'||typing&&(state==='wave'||state==='stretch')))act('rest');
 }
 function update(key,busy,nextTurn,final){
  const switched=key!==chat;
  const sent=busy&&intent&&performance.now()<intent.until&&(intent.chat===key||!intent.chat);
  if(switched){
   reset();working=false;turn='';priorFinal='';interrupted=false;nextIdle='walk';
   if(!sent)intent=null;
  }
  chat=key;
  if(busy&&!working){
   working=true;turn='';interrupted=false;sawSleep=false;finishUntil=0;
   if(final&&!sent)priorFinal=nextTurn;
   if(visible)act(sent?'jump':'sleep');
   intent=null;
  }else if(!busy&&working){
   working=false;
   finishUntil=!interrupted&&sawSleep?performance.now()+3500:0;
   if(state!=='jump'&&!(finishUntil&&final&&nextTurn&&nextTurn!==priorFinal&&(!turn||turn===nextTurn)))settle();
  }else if(switched&&visible)settle();
  if(busy&&nextTurn&&!final)turn=nextTurn;
  if(!busy&&final&&nextTurn){
   if(visible&&performance.now()<finishUntil&&nextTurn!==priorFinal&&(!turn||turn===nextTurn)){
    finishUntil=0;act('stretch');
   }
   priorFinal=nextTurn;
  }
 }
 return {
  play(name){
   if(!previewOnly||!visible)return;
   reset();
   // Flush the resting pose so replaying the wave restarts its CSS animation.
   figure.getBoundingClientRect();
   act(name);
  },
  update,activity,setRoom(distance){
   if(state==='walk'&&Math.abs(distance-moveRoom)>1)settle();
   moveRoom=distance;
  },
  mount(on){
   if(on===visible)return;
   visible=on;reset();
   if(on){if(pendingWave&&!working)act('wave');else settle();pendingWave=false}
   else intent=null;
  },
  greet(){if(!working){if(visible)act('wave');else pendingWave=true}},
  send(){if(!working)intent={chat,until:performance.now()+3500}},
  stopTurn(){interrupted=true;finishUntil=0},
  sleeping:()=>working,
  motionChanged(){reset();if(visible)settle()}
 };
})
