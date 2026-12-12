"""macOS support for the independently launched Sunroom preview."""
from contextlib import contextmanager
import json
import os
import plistlib
import shlex
import sys
from pathlib import Path
import subprocess

BUNDLE_ID = 'com.openai.codex'
TEAM = '2DC432GLL2'


def verified_client(app):
    """Accept only the official, signed bundle without modifying it."""
    info = app / 'Contents' / 'Info.plist'
    with info.open('rb') as stream:
        data = plistlib.load(stream)
    if data.get('CFBundleIdentifier') != BUNDLE_ID or data.get('CFBundleExecutable') not in ('ChatGPT', 'Codex'):
        raise ValueError('应用不是带 Codex 的新版 ChatGPT。')
    exe = app / 'Contents' / 'MacOS' / data['CFBundleExecutable']
    if not exe.is_file() or exe.is_symlink() or not exe.resolve().is_relative_to(app.resolve()):
        raise ValueError('应用可执行文件缺失或位置异常。')
    requirement = f'anchor apple generic and identifier "{BUNDLE_ID}" and certificate leaf[subject.OU] = "{TEAM}"'
    checked = subprocess.run(['/usr/bin/codesign', '--verify', '--strict', '-R=' + requirement, str(app)],
                             capture_output=True, timeout=60)
    if checked.returncode:
        raise ValueError('应用签名校验失败，请检查是否安装了 OpenAI 官方版本。')
    return str(exe)


def client():
    reasons = []
    for folder in (Path('/Applications'), Path.home() / 'Applications'):
        for name in ('ChatGPT.app', 'Codex.app'):
            app = folder / name
            if not app.is_dir():
                continue
            try:
                exe = verified_client(app)
            except (OSError, ValueError, plistlib.InvalidFileException) as error:
                reasons.append(str(error))
                continue
            return dict(exe=exe, running=running_count())
    if reasons:
        raise ValueError('没有找到可验证的 Codex。' + reasons[0])
    raise ValueError('请把带 Codex 的新版 ChatGPT 或 Codex 放入“应用程序”，打开一次后按 ⌘Q 完全退出。')


def running_count():
    # Query by bundle identifier without Apple events to the app or reading window titles.
    js = f"ObjC.import('AppKit'); $.NSRunningApplication.runningApplicationsWithBundleIdentifier('{BUNDLE_ID}').count"
    result = subprocess.check_output(['/usr/bin/osascript', '-l', 'JavaScript', '-e', js], timeout=12)
    return int(result.strip())


def font_families():
    script = ("ObjC.import('AppKit'); "
              "JSON.stringify(ObjC.deepUnwrap($.NSFontManager.sharedFontManager.availableFontFamilies))")
    try:
        raw = subprocess.check_output(['/usr/bin/osascript', '-l', 'JavaScript', '-e', script],
                                      timeout=4, stderr=subprocess.DEVNULL)
        families = json.loads(raw)
        return families if isinstance(families, list) else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def notice(message):
    script = """on run arguments
    display dialog (item 1 of arguments) with title "晴空之室 · Sunroom" buttons {"好"} default button "好"
end run"""
    subprocess.run(['/usr/bin/osascript', '-e', script, message], capture_output=True)


@contextmanager
def exclusive(folder):
    import fcntl
    fd = os.open(folder / '.sunroom-install.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('晴空之室正在运行或安装。如需重开，请先保存工作并按 ⌘Q 完全退出。') from None
        yield
    finally:
        os.close(fd)


def shortcut(folder):
    command = shlex.join([sys.executable, '-I', '-B', str(folder / 'start.py')])
    return ('#!/bin/sh\n'
            'cd "$HOME" || exit 1\n'
            'if [ ! -x ' + shlex.quote(sys.executable) + ' ]; then\n'
            '  echo "找不到 Python，请用 Python 3.11 或更新版本重新安装晴空之室。"\n'
            '  exit 1\n'
            'fi\n'
            '/usr/bin/nohup ' + command + ' </dev/null >/dev/null 2>&1 &\n'
            'echo "晴空之室正在启动。现在可以关闭此窗口。"\n').encode('utf8')
