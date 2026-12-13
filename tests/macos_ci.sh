#!/bin/bash
# This check runs only on a fresh hosted Apple silicon Mac. Do not use a personal profile.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" = true && "$(uname -sm)" = 'Darwin arm64' ]]
cd "$(dirname "$0")/.."
scratch="$(mktemp -d "$RUNNER_TEMP/sunroom.XXXXXXXX")"
python3 -B tests/context_check.py
python3 -B tests/startup_check.py
python3 -B tests/install_check.py
python3 -B tests/macos_check.py
python3 -B tests/smoke.py --edge '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
python3 -B tools/package_macos.py "$scratch"
archives=("$scratch"/Sunroom-Mac-*.zip)
[[ ${#archives[@]} = 1 ]]
/usr/bin/ditto -x -k "${archives[0]}" "$scratch/unpacked"
preview=("$scratch/unpacked/"Sunroom-Mac-*)
test -f "${preview[0]}/先读我.txt"
cd "${preview[0]}/Sunroom"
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
export HOME="$scratch/临时 用户"
mkdir -p "$HOME/Applications" "$HOME/Desktop"
client="$HOME/Applications/ChatGPT.app"
/usr/bin/ditto "$app" "$client"
python3 -B manage.py check
python3 -B manage.py install
installed="$HOME/Library/Application Support/Sunroom"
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

# Keep interactive tests independent of the signed client's login screen.
# Pinned official Electron archive, SHA256 from the GitHub release manifest.
curl --proto '=https' --proto-redir '=https' --fail --silent --show-error --location \
  --retry 2 --max-time 180 -o "$scratch/electron.zip" \
  'https://github.com/electron/electron/releases/download/v45.7.0/electron-v45.7.0-darwin-arm64.zip'
echo "6ccded869a1211225ae94258a0988429fe02aedbdafd979e09fb91c9445a01b3  $scratch/electron.zip" | shasum -a 256 -c -
/usr/bin/ditto -x -k "$scratch/electron.zip" "$scratch/fixture"
cat > "$scratch/fixture/desktop" <<'SH'
#!/bin/sh
exec "$(dirname "$0")/Electron.app/Contents/MacOS/Electron" "$GITHUB_WORKSPACE/tests/chat_host.cjs" "$@"
SH
chmod +x "$scratch/fixture/desktop"
python3 -I -B -u "$GITHUB_WORKSPACE/tests/desktop_check.py" "$scratch/fixture/desktop"

cd "${preview[0]}/Sunroom"
python3 -B manage.py uninstall
test ! -e "$HOME/Desktop/晴空之室.command"
test ! -e "$installed/start.py"
echo 'PASS installed macOS launcher, isolated startup and removal'
