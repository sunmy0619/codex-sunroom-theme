#!/bin/bash
# This check runs only on a fresh hosted Apple silicon Mac. Do not use a personal profile.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" = true && "$(uname -sm)" = 'Darwin arm64' ]]
cd "$(dirname "$0")/.."
scratch="$(mktemp -d "$RUNNER_TEMP/sunroom.XXXXXXXX")"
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
