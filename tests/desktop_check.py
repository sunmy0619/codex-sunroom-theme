"""Drive two offline Electron windows through the installed launcher's private pipe."""
import base64
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time


def record(home, key, event, used=None, limit=100000):
    chat = '00000000-0000-4000-8000-' + key * 12
    path = home / 'sessions' / '模拟 会话' / f'rollout-test-{chat}.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(type=event)
    if used is not None:
        payload['info'] = dict(last_token_usage=dict(total_tokens=used), model_context_window=limit,
                               total_token_usage=dict(total_tokens=8000000))
    with path.open('a', encoding='utf8') as stream:
        stream.write(json.dumps(dict(type='event_msg', payload=payload)) + '\n')
    with closing(sqlite3.connect(home / 'state_5.sqlite')) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT)')
        db.execute('INSERT OR IGNORE INTO threads(id,rollout_path) VALUES(?,?)', (chat, str(path)))


# Read only the test document. The theme itself runs in a separate JS world.
HELPERS = """
const q = s => document.querySelector(s), meter = q('[data-sun-context]'), chip = meter?.firstElementChild,
      tip = q('[data-sun-context-tip]'), root = q('[data-sun-fonts]')?.shadowRoot,
      panel = root?.querySelector('iframe')?.contentDocument.body.firstElementChild.shadowRoot,
      control = s => panel.querySelector(s), rect = n => n.getBoundingClientRect(),
      bubble = q('[data-sun-whisper]') || root?.querySelector('[data-sun-whisper]');
const inside = n => n && rect(n).width > 0 && rect(n).height > 0 && rect(n).left >= 0 &&
      rect(n).right <= innerWidth && rect(n).top >= 0 && rect(n).bottom <= innerHeight;
const clearOf = (a,b) => rect(a).bottom <= rect(b).top || rect(a).top >= rect(b).bottom ||
      rect(a).right <= rect(b).left || rect(a).left >= rect(b).right;
"""


class Desktop:
    def __init__(self, pipe, rooms, evidence):
        self.pipe, self.rooms, self.evidence = pipe, rooms, evidence
        self.sessions = {}

    def js(self, expr, window='primary'):
        code = '(() => {' + HELPERS + 'return (' + expr + ');})()'
        result = self.pipe.call('Runtime.evaluate', dict(expression=code, returnByValue=True,
                                awaitPromise=True), self.sessions[window])
        if 'exceptionDetails' in result:
            raise AssertionError((expr, result['result'].get('description', '')[:240]))
        return result['result'].get('value')

    def wait(self, test, description, seconds=9):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            states = self.rooms.tick()
            if test(states):
                return
            time.sleep(.08)
        print('Theme state', [{k: s.get(k) for k in ('css', 'active', 'editorReady', 'painted', 'settingsSlot')}
                               if isinstance(s, dict) else 'loading' for s in states])
        for role in self.sessions:
            print(role, self.js('[document.hidden, innerWidth, innerHeight, chip?.innerText, tip?.textContent]', role))
            print('Whisper status', self.js("[bubble?.dataset.sunWhisper, panel && control('#connection-status').textContent]", role))
        if 'primary' in self.sessions and self.js('!document.hidden'):
            self.shot('diagnostic')
        raise AssertionError(description)

    def start(self):
        def ready(states):
            if len(states) != 2 or not all(isinstance(s, dict) and all(s.get(k) for k in (
                    'css', 'active', 'characterReady', 'environmentReady', 'editorReady',
                    'painted', 'composerStyled')) for s in states):
                return False
            for session in self.rooms.seen.values():
                result = self.pipe.call('Runtime.evaluate', dict(expression='document.body.dataset.fixture'), session)
                role = result['result'].get('value')
                if role in ('primary', 'secondary'):
                    self.sessions[role] = session
            return len(self.sessions) == 2
        self.wait(ready, 'two themed desktop windows', 35)
        self.main('Page.bringToFront')
        assert not (self.pipe.profile / 'DevToolsActivePort').exists()
        self.expect("inside(q('[data-sun-mini-girl]')) && q('[data-sun-decor]') && !globalThis.sunroom && !globalThis.require")

    def main(self, method, **params):
        return self.pipe.call(method, params, self.sessions['primary'])

    def expect(self, expr, window='primary'):
        self.wait(lambda _: self.js(expr, window), f'{window} expected {expr}')

    def meter(self, text, window='primary'):
        self.expect(f"document.querySelectorAll('[data-sun-context]').length === 1 && inside(chip) && "
                    f"chip.querySelector('b').innerText === {json.dumps(text)} && clearOf(chip,q('#send')) && "
                    "clearOf(chip,q('#editor')) && clearOf(chip,q('[data-composer-leading-controls]'))", window)

    def pointer(self, selector, click=True):
        # A new chat first mounts the chip in a row, then measures toolbar space
        # on the next paint. Aim only after layout and check the actual hit target.
        self.settle()
        point = self.js(f"""(() => {{
            const node={selector}, r=rect(node), x=r.x+r.width/2, y=r.y+r.height/2;
            const hit=node.getRootNode().elementFromPoint(x,y);
            if (!inside(node) || !node.contains(hit)) throw Error('Control obscured: '+hit?.tagName);
            const frame=node.ownerDocument.defaultView.frameElement;
            const off=frame && rect(frame);
            return frame ? {{x:x+off.x+frame.clientLeft,y:y+off.y+frame.clientTop}} : {{x,y}};
        }})()""")
        self.main('Input.dispatchMouseEvent', type='mouseMoved', **point)
        if click:
            for event in ('mousePressed', 'mouseReleased'):
                self.main('Input.dispatchMouseEvent', type=event, button='left', clickCount=1, **point)

    def settle(self):
        self.js('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))')

    def shot(self, name):
        assert self.js("document.body.dataset.fixture === 'primary' && location.hostname === '-' && !document.hidden")
        self.settle()
        if name in ('07-working', '08-closing'):
            self.expect("inside(bubble) && [...q('header').children].every(node => clearOf(bubble,node)) && "
                        "clearOf(bubble,q('#editor'))")
        png = base64.b64decode(self.main('Page.captureScreenshot', format='png')['data'])
        assert png.startswith(b'\x89PNG') and len(png) > 15000
        (self.evidence / (name + '.png')).write_bytes(png)

    def settings(self):
        self.pointer("root.querySelector('[aria-haspopup=dialog]')")
        self.expect("panel && control('#title').textContent === '晴空之室设置'")


@contextmanager
def desktop(executable, evidence):
    from engine import Pipes, Rooms
    pipe = Pipes(executable, isolated=True)
    rooms = None
    try:
        print('Fixture renderer', pipe.call('Browser.getVersion', timeout=35)['product'])
        rooms = Rooms(pipe)
        rooms.start_chats()
        assert rooms.context_usage.home == Path(os.environ['CODEX_HOME'])
        ui = Desktop(pipe, rooms, evidence)
        ui.start()
        yield ui
    finally:
        if rooms:
            rooms.close_chats()
        try:
            pipe.endtest()
        finally:
            pipe.close()


def conversations(ui, home):
    ui.meter('32%')
    ui.meter('76%', 'secondary')
    ui.expect("meter.hasAttribute('data-inline') && chip.innerText.trim()==='32%' && getComputedStyle(chip).cursor!=='help'")
    ui.pointer('chip', click=False)
    ui.expect("inside(tip) && tip.textContent.includes('32,001 / 100,000') && tip.textContent.includes('剩余 67,999')")
    ui.shot('01-hover')
    ui.pointer("q('#editor')")
    ui.expect("!tip && document.activeElement===q('#editor')")
    ui.main('Input.insertText', text='再写一句吧。')
    ui.expect("q('#editor').textContent==='再写一句吧。'")
    ui.pointer("q('#send')")
    record(home, 'a', 'task_started')
    ui.meter('待更新')
    ui.expect("q('[data-sun-composer-busy]') && q('[data-sun-stop]') && !q('#editor').textContent && "
              "q('#messages').lastChild.previousSibling.textContent==='再写一句吧。'")
    ui.js("(q('#messages').lastChild.textContent='明天，看看它们有没有再长高一点。', finish())")
    record(home, 'a', 'token_count', 41600)
    ui.meter('42%')
    ui.expect("q('[data-sun-send]') && !q('[data-sun-composer-busy]')")
    print('PASS two windows, exact hover, typing, send, in-progress and completed turn')

    # A sidebar can move before the previous transcript has unmounted.
    ui.js("(q('#a').dataset.appActionSidebarThreadActive='false', q('#b').dataset.appActionSidebarThreadActive='true')")
    ui.expect('!meter && !tip')
    ui.pointer("q('#b')")
    ui.meter('76%')
    ui.js("q('#editor').replaceWith(q('#editor').cloneNode(false))")
    ui.meter('76%')
    ui.js("(q('#messages').replaceChildren(), q('footer').removeAttribute('data-map-composer-conversation'))")
    ui.meter('76%')
    ui.js("['a','b','a','b','a'].forEach(id=>q('#'+id).click())")
    ui.meter('42%')
    ui.meter('76%', 'secondary')
    ui.pointer("q('#c')")
    ui.meter('暂无记录')
    ui.pointer('chip', click=False)
    ui.expect("inside(tip) && tip.textContent.includes('自动重试') && !tip.textContent.includes('%')")
    ui.shot('02-no-data')
    ui.expect("chip.matches(':hover') && getComputedStyle(chip).cursor!=='help'")
    record(home, 'c', 'token_count', 12345, None)
    ui.meter('上限未知')
    ui.expect("chip.getAttribute('aria-label').includes('12,345') && !chip.innerText.includes('%')")
    record(home, 'c', 'token_count', 12345, 20000)
    ui.meter('62%')
    record(home, 'c', 'context_compacted')
    ui.meter('待更新')
    record(home, 'c', 'token_count', 0)
    ui.meter('0%')
    ui.pointer("q('#a')")
    ui.meter('42%')
    ui.meter('76%', 'secondary')
    print('PASS conflicting navigation, editor replacement, virtualized history, rapid switches, automatic retry, unknown limit, compaction and zero')


def preferences(ui):
    ui.settings()
    ui.expect("!control('#tab-whispers').hidden && !control('#whisper-enabled').checked")
    ui.js("control('#tab-dragon').click()")
    ui.js("control('[data-pose=wave]').click()")
    ui.expect("!control('#pane-dragon').hidden && control('#preview-pet').dataset.petState==='wave'")
    ui.shot('03-dragon')
    ui.js("control('#tab-fonts').click()")
    ui.js("(control('[data-key=body]').click(), control('[data-face=SunroomCloudRound]').click())")
    ui.js("(control('#size').value='18', control('#size').dispatchEvent(new Event('change')))")
    ui.js("control('#tab-room').click()")
    ui.js("(control('#background-opacity').value='48', control('#background-opacity').dispatchEvent(new Event('input')))")
    ui.js("control('#context-display input[value=detailed]').click()")
    ui.js("control('#save').click()")
    ui.expect('!panel')
    check_saved(ui)
    ui.expect("meter.hasAttribute('data-wide') && chip.innerText.includes('剩余 24k')", 'secondary')
    ui.shot('04-detailed')
    print('PASS dragon preview, font, opacity and detailed meter saved across both windows')


def check_saved(ui):
    import fontprefs
    values, warning = fontprefs.read()
    assert not warning and all(values[k] == v for k, v in dict(
        size=18, body='SunroomCloudRound', backgroundLevel='custom', backgroundOpacity=48,
        contextDisplay='detailed').items())
    ui.meter('42%')
    ui.expect("meter.hasAttribute('data-wide') && chip.innerText.includes('剩余 58.4k') && "
              "getComputedStyle(q('.sun-layer')).opacity==='0.48' && getComputedStyle(q('article')).fontSize==='18px' && "
              "getComputedStyle(q('article')).fontFamily.includes('SunroomCloudRound') && "
              "Array.from(document.fonts).some(f=>f.family==='SunroomCloudRound' && f.status==='loaded')")


def restart(ui):
    check_saved(ui)
    ui.main('Emulation.setDeviceMetricsOverride', width=390, height=720, deviceScaleFactor=1, mobile=False)
    ui.expect("innerWidth===390 && !meter.hasAttribute('data-wide') && chip.innerText.trim()==='42%' && "
              "document.documentElement.scrollWidth<=innerWidth && inside(q('#send')) && inside(q('#editor'))")
    ui.meter('42%')
    ui.pointer('chip', click=False)
    ui.expect("inside(tip) && tip.textContent.includes('41,600')")
    ui.shot('05-narrow')
    ui.main('Emulation.clearDeviceMetricsOverride')
    ui.expect("meter.hasAttribute('data-wide') && q('[data-sun-fonts]').dataset.place==='sidebar'")
    ui.settings()
    ui.js("(control('#tab-room').click(), control('#context-display input[value=off]').click(), control('#save').click())")
    ui.expect('!meter && !tip && !panel')
    ui.expect('!meter', 'secondary')
    assert not ui.rooms.context_usage.logs and not ui.rooms.context_sent
    print('PASS fresh process restored preferences, 390px layout, tooltip and context opt-out')


def connect_button(ui):
    # The production handler intentionally ignores untrusted synthetic click().
    # Scroll just the dialog's list. The outer frame may have no scroll range.
    ui.js("""(() => {
        const list=control('.scroll'), row=rect(control('#connect-whisper')), bounds=rect(list);
        list.scrollTop += row.top - bounds.top - (bounds.height - row.height) / 2;
    })()""")
    ui.pointer("control('#connect-whisper')")


def configure_whispers(ui, home):
    from chatrelay import endpoint
    assert not endpoint(Path.cwd())
    project = home / '临时工程'
    project.mkdir()
    with closing(sqlite3.connect(home / 'state_5.sqlite')) as db, db:
        db.execute('UPDATE threads SET cwd=?', (str(project),))
    user_config = home / 'config.toml'
    user_config.write_text(f'[projects."{project}"]\ntrust_level = "trusted"\n', encoding='utf8')
    original = user_config.read_bytes()
    config = project / '.codex' / 'config.toml'
    ui.settings()
    ui.js("(control('#whisper-enabled').click(), control('#whisper-working').click(), control('#save').click())")
    ui.expect('!panel')
    assert endpoint(Path.cwd()) and not config.exists()
    ui.pointer("q('#editor')")
    ui.main('Input.insertText', text='保留这份草稿')
    ui.settings()
    connect_button(ui)
    ui.expect("control('#connection-status').textContent.includes('草稿')")
    assert not config.exists() and ui.js("q('#editor').textContent==='保留这份草稿'")
    ui.js("(control('#cancel').click(), q('#editor').replaceChildren())")
    ui.settings()
    connect_button(ui)
    ui.expect("control('#connection-status').textContent.includes('⌘Q')")
    assert config.is_file() and user_config.read_bytes() == original
    ui.shot('06-mac-connect')
    ui.js("control('#cancel').click()")
    print('PASS opt-in, draft protection and trusted project setup with a real settings click')
    return config


def deliver_whispers(ui, config):
    """Run the generated MCP command and Stop command with simulated host metadata."""
    import tomllib
    from chatrelay import endpoint
    original = config.read_bytes()
    parsed = tomllib.loads(original.decode())
    server = parsed['mcp_servers']['sunroom_whisper']
    hook = parsed['hooks']['Stop'][0]['hooks'][0]['command']
    command = [server['command'], *server['args']]
    common = [sys.executable, '-I', '-B', str(Path.cwd() / 'whisper.py')]
    assert command == [*common, '--daily'] and hook == shlex.join([*common, '--finished'])
    project = config.parent.parent
    # Model a Work pane without sidebar or active-page markers. The second
    # window stays in a normal Codex chat throughout the transport test.
    ui.js("(q('main').removeAttribute('data-app-shell-active-page'), q('#a').removeAttribute('data-app-action-sidebar-thread-active'), true)")
    ui.rooms.tick()
    ui.settings()
    ui.expect("control('#whisper-enabled').checked && control('#whisper-working').checked")
    connect_button(ui)
    ui.expect("!panel && q('[data-sun-composer-busy]') && q('#messages').lastChild.previousSibling.textContent.includes('小云收到试信')")
    assert config.read_bytes() == original
    prompt = ui.js("q('#messages').lastChild.previousSibling.textContent")
    marker = re.search('小云收到试信，云印是[零一二三四五六七八九]{6}。', prompt)[0]
    chat, turn = ui.js("[current, messages.lastChild.dataset.responseUpdateTurn]")

    def submit(call, phase, line, thread=chat, task=turn):
        params = dict(name='whisper', arguments=dict(text=line, phase=phase, decoration='star'),
                      _meta={'threadId':thread, 'callId':call,
                             'x-codex-turn-metadata':dict(thread_id=thread, turn_id=task)})
        request = dict(jsonrpc='2.0', id=1, method='tools/call', params=params)
        result = subprocess.run(command, input=json.dumps(request)+'\n', cwd=project,
                                text=True, capture_output=True, check=True, timeout=6)
        return json.loads(result.stdout)['result']['content'][0]['text']

    def stop(task):
        event = dict(hook_event_name='Stop', session_id=chat, turn_id=task,
                     last_assistant_message='这是模拟结束信号。')
        result = subprocess.run(['/bin/sh', '-c', hook], cwd=project, input=json.dumps(event),
                                text=True, capture_output=True, check=True, timeout=6)
        assert json.loads(result.stdout) == {}

    working = '薄荷的两片新叶挨在一起呢。'
    assert submit('early', 'working', working) == 'skipped'
    ui.wait(lambda _: chat in ui.rooms.chat_relay.started and
            time.monotonic() - ui.rooms.chat_relay.started[chat][1] >= 8, 'working cooldown', 12)
    assert submit('work', 'working', working) == 'received'
    ui.expect("inside(bubble) && bubble.dataset.sunWhisper==='working' && bubble.ariaLabel.includes('薄荷')")
    ui.expect('!bubble', 'secondary')
    assert submit('again', 'working', '另一片也长高啦。') == 'skipped'
    time.sleep(.35)
    ui.shot('07-working')
    ui.pointer('bubble')
    ui.expect('!bubble')
    assert submit('close', 'closing', marker) == 'received'
    assert submit('close', 'closing', marker) == 'skipped'
    stop('other-turn')
    ui.rooms.tick()
    assert ui.js('!bubble') and not ui.rooms.closing[chat]['finished']
    stop(turn)
    ui.rooms.tick()
    assert ui.js('!bubble') and ui.rooms.closing[chat]['finished']
    ui.js("(messages.lastChild.textContent='测试消息已收到。', finish())")
    ui.expect("inside(bubble) && bubble.dataset.sunWhisper==='closing' && bubble.ariaLabel.includes(" + json.dumps(marker) + ")")
    ui.expect('!bubble', 'secondary')
    time.sleep(1)
    ui.shot('08-closing')
    ui.settings()
    ui.expect("control('#connection-status').textContent.includes('测试气泡已显示')")
    ui.js("control('#cancel').click()")
    ui.pointer("q('#b')")
    ui.expect("!bubble && q('#title').textContent==='周末书单'")
    ui.pointer("q('#a')")
    ui.expect("inside(bubble) && bubble.dataset.sunWhisper==='closing'")
    ui.settings()
    ui.js("(control('#whisper-muted').click(), control('#save').click())")
    ui.expect('!panel && !bubble')
    assert submit('muted', 'closing', '请留一点安静。', task='another-turn') == 'skipped'
    second = ui.js('current', 'secondary')
    assert submit('other', 'closing', '书页间的云朵。', thread=second) == 'received'
    ui.settings()
    ui.js("(control('#whisper-enabled').click(), control('#save').click())")
    ui.expect('!panel && !bubble')
    assert not endpoint(Path.cwd())
    assert submit('off', 'working', working, thread=second) == 'skipped'
    print('PASS local Work fixture + live MCP + Stop, working cooldown, dismissal, final marker, matched turn, two windows, mute and opt-out')


def main():
    # Never run against an existing installation or a personal session directory.
    scratch = Path(os.environ['RUNNER_TEMP']).resolve()
    installed = Path.cwd().resolve()
    if (os.environ.get('GITHUB_ACTIONS') != 'true' or not installed.is_relative_to(scratch)
            or (installed / 'fonts.v1.json').exists() or (installed / 'local-art.png').exists()):
        raise RuntimeError('Requires a fresh disposable runner installation')
    sys.path.insert(0, str(installed))
    executable = Path(sys.argv[1]).resolve(strict=True)
    evidence = scratch / 'sunroom-evidence'
    evidence.mkdir()
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        home = Path(tmp)
        os.environ['CODEX_HOME'] = str(home)
        record(home, 'a', 'token_count', 32001)
        record(home, 'b', 'token_count', 76000)
        with desktop(executable, evidence) as ui:
            conversations(ui, home)
            preferences(ui)
            config = configure_whispers(ui, home)
        with desktop(executable, evidence) as ui:
            restart(ui)
            deliver_whispers(ui, config)


if __name__ == '__main__':
    main()
