#!/bin/bash
# This check runs only on a fresh hosted Mac. Do not use a personal profile.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" = true && "$(uname -s)" = Darwin ]]
case "$(uname -m):${1:-}" in
  arm64:) arch=arm64; checksum=6ccded869a1211225ae94258a0988429fe02aedbdafd979e09fb91c9445a01b3 ;;
  x86_64:--offline) arch=x64; checksum=1c1610dd4f2176690ad8b89a4db62f1beef155c05db372bd5c5c4493f5bc3091 ;;
  *) exit 1 ;;
esac
cd "$(dirname "$0")/.."
scratch="$(mktemp -d "$RUNNER_TEMP/sunroom.XXXXXXXX")"
python3 -B tests/context_check.py
python3 -B tests/startup_check.py
python3 -B tests/install_check.py
python3 -B tests/macos_check.py
python3 -B tests/whisper_check.py
python3 -B tests/smoke.py --edge '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
python3 -B tools/package_macos.py "$scratch"
archives=("$scratch"/Sunroom-Mac-*.zip)
[[ ${#archives[@]} = 1 ]]
/usr/bin/ditto -x -k "${archives[0]}" "$scratch/unpacked"
preview=("$scratch/unpacked/"Sunroom-Mac-*)
test -f "${preview[0]}/先读我.txt"
cd "${preview[0]}/Sunroom"
export HOME="$scratch/临时 用户"
mkdir -p "$HOME/Applications" "$HOME/Desktop"
installed="$HOME/Library/Application Support/Sunroom"

offline_windows() {
# Keep interactive tests independent of the signed client's login screen.
# Pinned official Electron archive, SHA256 from the GitHub release manifest.
curl --proto '=https' --proto-redir '=https' --fail --silent --show-error --location \
  --retry 2 --max-time 180 -o "$scratch/electron.zip" \
  "https://github.com/electron/electron/releases/download/v45.7.0/electron-v45.7.0-darwin-$arch.zip"
echo "$checksum  $scratch/electron.zip" | shasum -a 256 -c -
/usr/bin/ditto -x -k "$scratch/electron.zip" "$scratch/fixture"
cat > "$scratch/fixture/desktop" <<'SH'
#!/bin/sh
exec "$(dirname "$0")/Electron.app/Contents/MacOS/Electron" "$GITHUB_WORKSPACE/tests/chat_host.cjs" "$@"
SH
chmod +x "$scratch/fixture/desktop"
python3 -I -B -u "$GITHUB_WORKSPACE/tests/desktop_check.py" "$scratch/fixture/desktop"
}

# Exercise the packaged runtime on Intel without launching a vendor client.
if [[ "$arch" = x64 ]]; then
  mkdir -p "$HOME/Library/Application Support"
  python3 -B - "$installed" <<'PY'
from pathlib import Path
import sys
from manage import Installation

Installation(Path(sys.argv[1]), Path.home() / 'Desktop').install()
PY
  cd "$installed"
  offline_windows
  cd "${preview[0]}/Sunroom"
  python3 -B manage.py uninstall
  test ! -e "$installed/start.py"
  echo 'PASS Intel offline integration and removal'
  exit 0
fi

mount="$scratch/installer"
mkdir "$mount"
trap 'hdiutil detach "$mount" -quiet || true' EXIT

# Official macOS download linked from https://learn.chatgpt.com/docs/app
curl --proto '=https' --proto-redir '=https' --fail --silent --show-error --location \
  --retry 2 --max-time 240 -o "$scratch/client.dmg" \
  'https://persistent.oaistatic.com/codex-app-prod/Codex.dmg'
hdiutil attach "$scratch/client.dmg" -mountpoint "$mount" -nobrowse -readonly -quiet
apps=("$mount"/*.app)
[[ ${#apps[@]} = 1 && -d "${apps[0]}" ]]
app="${apps[0]}"
/usr/bin/codesign --verify --strict "$app"
/usr/bin/codesign -dv "$app" 2>&1 | grep -E '^(Identifier|TeamIdentifier|Authority)='
for key in CFBundleExecutable CFBundleShortVersionString LSMinimumSystemVersion; do
  /usr/bin/plutil -extract "$key" raw -o - "$app/Contents/Info.plist"
done

# Work on a disposable copy, leaving the mounted installer unchanged.
client="$HOME/Applications/ChatGPT.app"
/usr/bin/ditto "$app" "$client"
python3 -B manage.py check
python3 -B manage.py install
test -x "$HOME/Desktop/晴空之室.command"
cd "$installed"
python3 -B -u - "$client" <<'PY'
from pathlib import Path
import sys, time
from macos import verified_client
from engine import Rooms, Pipes

exe = verified_client(Path(sys.argv[1]))
print('Verified macOS app identity')
pipe = Pipes(exe, isolated=True)
room = None
try:
    print('Private pipe protocol', pipe.call('Browser.getVersion', timeout=35)['protocolVersion'])
    pipe.reply_deadline = time.monotonic() + 80
    room = Rooms(pipe)
    while True:
        results = room.tick()
        if any(isinstance(result, dict) and result.get('css') for result in results):
            break
        time.sleep(.5)
    assert not (pipe.profile / 'DevToolsActivePort').exists()
    assert any(result.get('characterReady') and result.get('environmentReady')
               for result in results if isinstance(result, dict))
    print('PASS macOS desktop: CSS, character and environment loaded via private pipe')
finally:
    if room:
        room.close_chats()
    pipe.endtest()
    pipe.close()
PY
python3 -I -B start.py --check

offline_windows

# Exercise the exact installed desktop command twice with a blank, disposable
# profile. Ask AppKit to quit only this verified temporary bundle. No UI capture.
python3 -B -u - "$client" <<'PY'
from pathlib import Path
import json, os, subprocess, sys, time
from chatrelay import endpoint
import fontprefs
import macos

home = Path.home()
app = Path(sys.argv[1]).resolve()
assert app.is_relative_to(Path(os.environ['RUNNER_TEMP']).resolve())
assert macos.client()['exe'] == macos.verified_client(app)
entry = home / 'Desktop' / '晴空之室.command'
state = Path('state.txt')
values, bad = fontprefs.read()
assert not bad and values['whisperMode'] == 'off'
env = dict(HOME=str(home), PATH=os.defpath, TMPDIR=os.environ['RUNNER_TEMP'],
           CODEX_HOME=str(home / 'blank-home'), CODEX_ELECTRON_USER_DATA_PATH=str(home / 'blank-profile'))

def appkit(source):
    result = subprocess.check_output(['/usr/bin/osascript', '-l', 'JavaScript', '-e',
                                      "ObjC.import('AppKit');\n" + source], timeout=12)
    return json.loads(result)


def quit_client():
    # The first rendered page may precede Launch Services registration. Check
    # file identity, including macOS path aliases, before targeting a single PID.
    exe = Path(macos.verified_client(app))
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        candidates = appkit(f"""
        const apps = $.NSWorkspace.sharedWorkspace.runningApplications, found = [];
        for (let i=0; i<apps.count; i++) {{
            const a = apps.objectAtIndex(i);
            const id = ObjC.unwrap(a.bundleIdentifier), url = a.executableURL;
            if (id === '{macos.BUNDLE_ID}' || ['ChatGPT','Codex'].includes(ObjC.unwrap(url.lastPathComponent)))
                found.push([a.processIdentifier, ObjC.unwrap(url.path), id]);
        }}
        JSON.stringify(found);
        """)
        matches = [(pid, path, bundle) for pid, path, bundle in candidates
                   if path and Path(path).is_file() and exe.samefile(path)]
        if len(matches) == 1:
            break
        time.sleep(.5)
    else:
        raise AssertionError(f'AppKit found {len(candidates)} clients and {len(matches)} matching executables')
    pid, path, bundle = matches[0]
    assert bundle == macos.BUNDLE_ID, f'Running bundle identity changed to {bundle}'
    assert macos.running_count() >= 1, 'Launcher did not detect the running signed client'
    assert appkit(f"""
    const target = $.NSRunningApplication.runningApplicationWithProcessIdentifier({pid});
    JSON.stringify(ObjC.unwrap(target.bundleIdentifier) === '{macos.BUNDLE_ID}' &&
        ObjC.unwrap(target.executableURL.path) === {json.dumps(path)} && !!target.terminate);
    """), 'Quit request failed'


def wait_state(expected, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if expected in state.read_text(encoding='utf8'):
            return
        time.sleep(.4)
    raise AssertionError('Desktop command did not reach ' + expected)

for attempt in (1, 2):
    assert not macos.running_count() and not endpoint(Path.cwd())
    if attempt == 2:
        assert fontprefs.save({**values, 'whisperMode':'natural'})
    settings = Path('fonts.v1.json').read_bytes()
    state.write_text('', encoding='utf8')
    subprocess.run([entry], env=env, check=True, timeout=10)
    wait_state(' theme-ready', 90)
    assert bool(endpoint(Path.cwd())) == (attempt == 2)
    quit_client()
    wait_state(' closed', 30)
    for _ in range(20):
        if not macos.running_count():
            break
        time.sleep(.25)
    assert not macos.running_count() and settings == Path('fonts.v1.json').read_bytes()
    assert not endpoint(Path.cwd()) and not Path('whisper-session.bin').exists()
    print('PASS signed blank client, .command, normal quit and retained settings, whispers', 'on' if attempt == 2 else 'off')
PY

cd "${preview[0]}/Sunroom"
python3 -B manage.py uninstall
test ! -e "$HOME/Desktop/晴空之室.command"
test ! -e "$installed/start.py"
echo 'PASS installed macOS launcher, isolated startup and removal'
