"""Offline structural and renderer check from a new directory with only listed files."""
import argparse
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]


def rendering(root, edge):
    sys.path.insert(0, str(root))
    import engine
    import fontprefs
    assert engine.here == root
    faces = engine.local_faces()
    assert {key:face[:2] for key, face in faces.items()} == {
        'SunroomCloudRound': ['云朵圆体', 308],
        'SunroomLilyNote': ['铃兰手札', 70],
        'SunroomHornPudding': ['龙角布丁', 70],
    }
    assert faces['SunroomCloudRound'][4] == 6763
    supplement = root / 'sunroom-cloud-supplement.woff2'
    supplement.write_bytes(b'synthetic invalid supplement')
    assert engine.local_faces()['SunroomCloudRound'] == faces['SunroomCloudRound'][:3]
    supplement.write_bytes(base64.b64decode(faces['SunroomCloudRound'][3]))
    assert not engine.accepted('https://example.invalid/') and not engine.accepted('app://-/browser')
    assert engine.accepted('app://-/local/example') and not engine.accepted('app://other/local/example')
    assert fontprefs.read(root / 'fonts.v1.json') == (fontprefs.DEFAULT, False)
    background = base64.b64encode((root / 'window.png').read_bytes()).decode('ascii')
    assert engine.art_payload() == (background, True)
    assert 'data:image/webp;base64,' in engine.payload(sample=True)
    override = root / 'local-art.png'
    override.write_bytes(b'not an image')
    assert engine.art_payload() == (background, True)
    override.write_bytes((root / 'mascot.png').read_bytes())
    assert engine.art_payload() == (base64.b64encode(override.read_bytes()).decode('ascii'), False)
    override.unlink()
    assert engine.art_payload() == (background, True)
    (root / 'window.png').unlink()
    assert engine.art_payload()[0] and not engine.art_payload()[1]
    (root / 'placeholder.png').unlink()
    assert engine.art_payload() == ('', False)
    page = root / 'synthetic.html'
    page.write_text('''<!doctype html><meta charset="utf-8"><title>合成聊天</title>
<style>body{display:flex;height:100vh}aside{width:210px}main{width:72%;height:92vh}
article{padding:32px}footer{height:100px;width:82%;margin:90px auto}button{min-width:30px}
.footer-A8ZvKV:has([data-thread-composer-backdrop] [data-composer-body])::before{content:"";background:linear-gradient(to bottom,transparent,white)}
.footer-A8ZvKV:has([data-thread-composer-backdrop] [data-composer-body])::after{content:"";background-color:white}
[data-app-shell-surface-backing]::after{content:"";box-shadow:inset 0 0 0 1px gray}
.sticky.bg-surface{background:white}
[class~="after:from-surface"]::after{content:"";background:linear-gradient(white,transparent)}</style>
<aside class="app-shell-left-panel"><button aria-label="设置">设置</button></aside>
<main><div class="thread-scroll-container" data-mcp-app-scroll-host><article data-message-author-role="assistant">合成回复。𠮷，繁體，🙂。<pre>print('test')</pre></article></div>
<div class="footer-A8ZvKV absolute pointer-events-none"><div data-thread-scroll-footer="true"><div data-thread-composer-backdrop>
<footer data-composer-surface-variant="default">
<div id="footer-fade" aria-hidden="true" class="background-uNUrfY fade-AcMqqj absolute pointer-events-none from-surface" style="background-image:linear-gradient(transparent,white)"></div>
<div id="footer-fill" aria-hidden="true" class="background-uNUrfY surface-nr8PSS absolute pointer-events-none bg-surface" style="background-color:white"></div>
<div data-composer-body contenteditable="true">合成草稿</div>
<div data-composer-trailing-controls><button aria-label="发送" data-testid="send-button"><svg width="16" height="16"><path d="M0 0 L16 16"/></svg></button></div></footer></div></div></div></main>
<output id="result">pending</output><script>window.onerror=()=>{document.querySelector('#result').textContent='error'};
// Headless DOM dumping advances virtual timers while display frames can be suspended.
window.requestAnimationFrame=callback=>setTimeout(()=>callback(performance.now()),16);
window.cancelAnimationFrame=clearTimeout;
(async()=>{
 const result=document.querySelector('#result');
 const ready=await (PAYLOAD);
 if(ready!=='ready')throw Error('startup');
 for(let i=0;i<3;i++)await new Promise(requestAnimationFrame);
 const s=sunroom.state();
 if(!s.painted||!s.composerStyled||s.characterReady||s.environmentReady)throw Error('empty artwork fallback '+JSON.stringify(s));
 if(document.querySelectorAll('[data-sun-decor]').length!==1)throw Error('duplicate decor');
 const composerBox=document.querySelector('[data-composer-surface-variant]');
 const inputBox=composerBox.querySelector('[contenteditable]');
 const mini=document.querySelector('[data-sun-mini-girl]');
 mini.style.transition='none';
 const boxRect=composerBox.getBoundingClientRect(),spriteWidth=mini.getBoundingClientRect().width;
 const start=boxRect.left+3,travel=boxRect.width-spriteWidth-6;
 const step=()=>new Promise(requestAnimationFrame);
 const miniLeft=()=>mini.getBoundingClientRect().left;
 function movePointer(x){inputBox.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,clientX:x}))}
 function checkPosition(expected){if(Math.abs(miniLeft()-expected)>1)throw Error('mini position '+miniLeft()+' expected '+expected)}
 movePointer(boxRect.right);await step();checkPosition(start+travel);
 inputBox.focus();
 document.getSelection().collapse(inputBox.firstChild,0);
 document.dispatchEvent(new Event('selectionchange'));await step();checkPosition(start);
 document.getSelection().collapse(inputBox.firstChild,inputBox.firstChild.length);
 inputBox.dispatchEvent(new Event('input',{bubbles:true}));await step();
 if(miniLeft()<=start)throw Error('mini did not follow the typing caret');
 let rev=2;
 for(const [mode,percent] of [['left',0],['center',50],['right',100],['manual',32]]){
  sunroom.fonts({miniDragonPosition:mode,miniDragonPercent:32},false,rev++,null);
  movePointer(boxRect.right);inputBox.dispatchEvent(new Event('input',{bubbles:true}));
  await step();checkPosition(start+travel*percent/100);
 }
 sunroom.fonts({miniDragonPosition:'follow'},false,rev++,null);
 movePointer(boxRect.left);await step();checkPosition(start);
 inputBox.blur();
 const footerFade=document.querySelector('#footer-fade'),footerFill=document.querySelector('#footer-fill');
 const footer=document.querySelector('.footer-A8ZvKV');
 if(getComputedStyle(footerFade).backgroundImage!=='none'||getComputedStyle(footerFill).backgroundColor!=='rgba(0, 0, 0, 0)')
  throw Error('native footer covers the theme');
 if(getComputedStyle(footer,'::before').backgroundImage!=='none'||getComputedStyle(footer,'::after').backgroundColor!=='rgba(0, 0, 0, 0)')
  throw Error('anchored composer footer covers the theme');
 if(getComputedStyle(document.querySelector('.thread-scroll-container')).maskImage==='none')throw Error('transcript top fade missing');
 if(getComputedStyle(footerFill.parentElement).backgroundImage==='none')throw Error('composer lost its own surface');
 const frame=document.createElement('div');
 frame.dataset.appShellFrame='';
 frame.dataset.appShellApplicationMenuBar='true';
 frame.style.cssText='position:fixed;inset:36px 0 0';
 frame.innerHTML='<nav data-app-navigation-rail style="position:absolute;inset:8px auto 0 0;width:60px"></nav><div data-app-shell-workspace style="position:absolute;inset:0 0 0 60px"><div data-app-shell-surface-backing style="position:absolute;inset:0;background:#fff"></div></div>';
 const rail=frame.firstElementChild,workspace=frame.lastElementChild,backing=workspace.firstElementChild;
 const chat=document.querySelector('main');
 chat.style.cssText='position:absolute;inset:8px 0 0;width:auto;height:auto';
 const toolbar=document.createElement('header');
 toolbar.dataset.appShellMainTitlebar='';
 toolbar.style.cssText='position:absolute;inset:0 0 auto;height:40px';
 workspace.append(chat,toolbar);document.body.append(frame);
 document.dispatchEvent(new Event('visibilitychange'));
 const stage=backing.querySelector('[data-sun-decor]');
 if(!stage||stage.getBoundingClientRect().top!==rail.getBoundingClientRect().top)throw Error('workspace top misaligned with rail');
 if(getComputedStyle(backing).backgroundColor!=='rgba(0, 0, 0, 0)'||getComputedStyle(backing,'::after').boxShadow!=='none')
  throw Error('workspace border or exposed backing');
 const settings=document.createElement('div');
 settings.dataset.settingsPanel='';
 settings.style.cssText=chat.style.cssText+';background:white';
 settings.innerHTML='<div class="sticky bg-surface after:from-surface"><div role="group"><button aria-pressed="true">概览</button><button aria-pressed="false">分析</button></div></div><div class="rounded-2xl ring-border-subtle" style="background-color:var(--color-background-panel,white)"><progress value="79" max="100"></progress></div>';
 chat.replaceWith(settings);
 document.dispatchEvent(new Event('visibilitychange'));
 if(!stage.hasAttribute('data-sun-page-decor')||!settings.hasAttribute('data-sun-room')||sunroom.state().editorReady)
  throw Error('shell theme unavailable outside chat');
 const tabs=settings.firstElementChild,card=settings.lastElementChild,progress=card.firstElementChild;
 const lightCard=getComputedStyle(card).backgroundColor;
 if(lightCard==='rgb(255, 255, 255)'||getComputedStyle(tabs).backgroundColor!==lightCard||
    getComputedStyle(tabs,'::after').backgroundImage!=='none'||progress.value!==79)
  throw Error('usage surfaces did not adopt the light palette');
 document.documentElement.setAttribute('data-theme','dark');
 document.dispatchEvent(new Event('visibilitychange'));
 if(getComputedStyle(card).backgroundColor===lightCard||!tabs.querySelector('button[aria-pressed=true]'))
  throw Error('usage surfaces did not adopt the dark palette');
 function checkSharedBackground(host){
  const surface=getComputedStyle(host);
  if(surface.backgroundImage!=='none'||surface.backgroundColor!=='rgba(0, 0, 0, 0)'||
     getComputedStyle(stage).backgroundImage==='none')throw Error('shared wallpaper hidden behind '+host.tagName);
 }
 checkSharedBackground(settings);
 if(!getComputedStyle(toolbar).backgroundImage.includes('linear-gradient'))throw Error('dark toolbar mist missing');
 settings.replaceWith(chat);
 document.dispatchEvent(new Event('visibilitychange'));
 if(stage.hasAttribute('data-sun-page-decor')||!sunroom.state().editorReady)throw Error('chat theme did not resume');
 checkSharedBackground(chat);
 // The current shell paints its header fade in a sibling of the chat content.
 const shellFade=document.createElement('div'),otherPane=document.createElement('section');
 shellFade.setAttribute('aria-hidden','true');shellFade.dataset.appShellFade='';
 shellFade.style.backgroundImage='linear-gradient(to bottom, #171717, transparent)';
 const otherFade=shellFade.cloneNode();otherPane.append(otherFade);workspace.append(otherPane);
 chat.before(shellFade);
 if(getComputedStyle(shellFade).backgroundImage!=='none'||getComputedStyle(otherFade).backgroundImage==='none')
  throw Error('shell title fade not scoped to themed chat');
 const innerFade=shellFade.cloneNode();chat.insertBefore(innerFade,chat.querySelector('.thread-scroll-container'));
 if(getComputedStyle(innerFade).backgroundImage!=='none')throw Error('nested title fade covers chat');
 const draft=chat.querySelector('[contenteditable]'),composer=draft.closest('[data-sun-composer]');
 const idleShadow=getComputedStyle(composer).boxShadow;
 draft.focus();
 if(getComputedStyle(composer).boxShadow===idleShadow||getComputedStyle(composer).backgroundImage==='none')
  throw Error('dark composer surface or focus ring missing');
 if(getComputedStyle(footer,'::before').backgroundImage!=='none'||getComputedStyle(footer,'::after').backgroundColor!=='rgba(0, 0, 0, 0)')
  throw Error('dark footer covers shared wallpaper');
 document.documentElement.removeAttribute('data-theme');
 document.dispatchEvent(new Event('visibilitychange'));
 checkSharedBackground(chat);
 if(getComputedStyle(toolbar).backgroundImage!=='none')throw Error('dark mist leaked into light toolbar');
 // The new-chat scroller lives below the titlebar inside a split main surface.
 const mainSurface=document.createElement('main'),split=document.createElement('div');
 mainSurface.dataset.appShellMainSurface='default';
 mainSurface.style.cssText='position:absolute;inset:8px 0 0;width:auto;height:auto;isolation:isolate';
 split.dataset.appShellWorkspaceLayout='split';split.style.cssText='position:absolute;inset:46px 180px 0 0';
 chat.replaceWith(mainSurface);mainSurface.append(split);split.append(chat);
 chat.classList.add('[container-name:home-main-content]');chat.style.inset='0';
 for(const theme of ['dark','light']){
  document.documentElement.setAttribute('data-theme',theme);
  document.dispatchEvent(new Event('visibilitychange'));
  const canvas=stage.getBoundingClientRect(),pane=chat.getBoundingClientRect();
  if(stage.parentElement!==mainSurface||Math.abs(canvas.top-mainSurface.getBoundingClientRect().top)>1||
     Math.abs(canvas.right-pane.right)>1||pane.top-canvas.top<45)throw Error('new-chat header or split bounds');
  checkSharedBackground(chat);
 }
 // An ordinary split chat still owns its own background.
 chat.classList.remove('[container-name:home-main-content]');
 document.dispatchEvent(new Event('visibilitychange'));
 if(stage.parentElement!==chat||chat.hasAttribute('data-sun-wallpaper-path'))throw Error('split wallpaper leaked');
 sessionStorage.clear();sunroom.stop();
 if(getComputedStyle(shellFade).backgroundImage==='none'||getComputedStyle(innerFade).backgroundImage==='none')
  throw Error('native title fade was not restored');
 if(document.querySelector('[data-sun-decor],[data-sun-active],[data-sun-mini-girl]'))throw Error('theme residue');
 if(getComputedStyle(footerFade).backgroundImage==='none'||getComputedStyle(footerFill).backgroundColor!=='rgb(255, 255, 255)')
  throw Error('native footer was not restored');
 if(getComputedStyle(footer,'::before').backgroundImage==='none'||getComputedStyle(footer,'::after').backgroundColor!=='rgb(255, 255, 255)')
  throw Error('anchored footer was not restored');
 if(document.querySelector('button[aria-label="发送"]').textContent!=='')throw Error('native control changed');
 result.textContent='passed';
})().catch(e=>{document.querySelector('#result').textContent=e.message});</script>'''.replace('PAYLOAD',engine.payload(sample=True)), 'utf8')
    if not edge:
        print('PASS source, artwork handling and payload. Renderer skipped without --edge.')
        return
    output = subprocess.run([str(edge), '--headless=new', '--disable-gpu', '--no-first-run',
                             '--disable-background-networking', '--proxy-server=http://127.0.0.1:1',
                             '--user-data-dir='+str(root/'edge'), '--timeout=12000', '--virtual-time-budget=8000',
                             '--window-size=1270,820', '--dump-dom', page.as_uri()], capture_output=True, timeout=35)
    if output.returncode != 0 or b'<output id="result">passed</output>' not in output.stdout:
        import re
        match = re.search(rb'<output id="result">([^<]{0,180})', output.stdout)
        raise RuntimeError(f'Isolated renderer failed: {output.returncode}, {match.group(1) if match else None}')
    print('PASS isolated Edge rendered the no-art fallback, themed the shared workspace and restored the native controls.')


def main(edge):
    with tempfile.TemporaryDirectory(prefix='sunroom-offline-', ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / '全新环境 有空格'
        path.mkdir()
        manifest = json.loads((SOURCE / 'runtime.json').read_bytes())
        for name in manifest['files']:
            shutil.copyfile(SOURCE / name, path / name)
            if name.endswith('.py'):
                compile((path/name).read_text('utf-8-sig'), name, 'exec')
        rendering(path, edge)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--edge', type=Path)
    main(p.parse_args().edge)
