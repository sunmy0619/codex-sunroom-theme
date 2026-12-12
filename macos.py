"""macOS support for the independently launched Sunroom preview."""
import plistlib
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
