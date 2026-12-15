"""Connect the selected local chat's trusted project to the installed whisper relay."""
import json
from contextlib import closing
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import stat
import sys
import tempfile
import tomllib
from uuid import UUID


class ConnectionIssue(ValueError):
    pass


def redirected(info):
    return stat.S_ISLNK(info.st_mode) or (os.name == 'nt' and bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def local_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if redirected(info) or not stat.S_ISREG(info.st_mode):
        raise ConnectionIssue('special-file')
    return path.read_bytes()


def settings(raw):
    return tomllib.loads((raw or b'').decode('utf-8-sig'))


def project_for(chat, home, config):
    thread = str(UUID(chat))
    databases = sorted((p for p in home.glob('state_*.sqlite') if p.stem[6:].isdigit()),
                       key=lambda p: int(p.stem[6:]), reverse=True)
    if not databases:
        raise ConnectionIssue('no-index')
    with closing(sqlite3.connect(databases[0].as_uri() + '?mode=ro', uri=True, timeout=.4)) as db:
        row = db.execute('SELECT cwd FROM threads WHERE id=?', (thread,)).fetchone()
    if not row or not row[0] or not Path(row[0]).is_absolute():
        raise ConnectionIssue('unknown-project')
    cwd = Path(os.path.realpath(row[0]).removeprefix('\\\\?\\'))
    projects = {Path(os.path.realpath(name).removeprefix('\\\\?\\')): prefs.get('trust_level')
                for name, prefs in config.get('projects', {}).items() if Path(name).is_absolute()}
    project = next((p for p in (cwd, *cwd.parents) if p in projects), None)
    if (not project or projects[project] != 'trusted' or not project.is_dir() or not project.is_absolute()
        or project.drive.startswith('\\\\') or project == Path(project.anchor)):
        raise ConnectionIssue('untrusted-project')
    return project, cwd


def configure(project, cwd, home, user, python, script):
    target = project / '.codex'
    if target.resolve() == home.resolve():
        raise ConnectionIssue('global-config')
    path = target / 'config.toml'
    layers = [home, *(p / '.codex' for p in (cwd, *cwd.parents) if p == project or project in p.parents)]
    original = None
    servers, hooks = [], []
    for folder in dict.fromkeys(layers):
        if (folder.is_symlink() or folder.exists() and redirected(folder.lstat())):
            raise ConnectionIssue('redirected-config')
        raw = local_file(folder / 'config.toml')
        if folder == target:
            original = raw
        data = user if folder == home else settings(raw)
        if 'sunroom_whisper' in data.get('mcp_servers', {}):
            servers.append(data['mcp_servers']['sunroom_whisper'])
        external = json.loads(local_file(folder / 'hooks.json') or b'{}')
        for source in (data, external):
            for group in source.get('hooks', {}).get('Stop', []):
                for hook in group.get('hooks', []):
                    cmd = hook.get('command', '')
                    if 'whisper.py' in cmd.casefold() and '--finished' in cmd:
                        hooks.append((group, hook))
    exe, file = python.as_posix(), script.as_posix()
    if sys.platform == 'darwin':
        if not all(p.is_absolute() and p.as_posix().isprintable() for p in (python, script)):
            raise ConnectionIssue('install-path')
        # MCP takes literal argv. Only the Stop command runs through a shell.
        command = shlex.join([exe, '-I', '-B', file, '--finished'])
        commands, binaries = {command}, {exe}
    else:
        if not all(re.fullmatch(r'[\w :./()\-]+', s) for s in (exe, file)):
            raise ConnectionIssue('install-path')
        python_on_path = shutil.which('python')
        same_python = python_on_path and Path(python_on_path).resolve() == python.resolve()
        hook_exe = exe if re.fullmatch(r'[\w:./\-]+', exe) else 'python' if same_python else None
        if not hook_exe:
            raise ConnectionIssue('python-path')
        binaries = {exe, 'python'} if same_python else {exe}
        command = f'{hook_exe} -I -B "{file}" --finished'
        commands = {f'{binary} -I -B {quoted} --finished'
                    for binary in binaries
                    for quoted in ([f'"{file}"'] if ' ' in file else [file, f'"{file}"'])}
    args = ['-I', '-B', file, '--daily']
    if servers:
        s = servers[0]
        if (len(servers) != 1 or s.get('enabled', True) is not True or s.get('args') != args or
            s.get('command') not in binaries or
            'whisper' not in s.get('enabled_tools', ['whisper']) or 'whisper' in s.get('disabled_tools', [])):
            raise ConnectionIssue('server-conflict')
    if hooks and (len(hooks) != 1 or hooks[0][0].get('matcher') or hooks[0][1].get('type') != 'command'
                  or hooks[0][1].get('command') not in commands):
        raise ConnectionIssue('hook-conflict')
    if servers and hooks:
        return 'ready'
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    blocks = []
    if not servers:
        blocks.append(f'[mcp_servers.sunroom_whisper]\ncommand = {quote(exe)}\nargs = {quote(args)}\nenabled_tools = ["whisper"]')
    if not hooks:
        blocks.append(f'[[hooks.Stop]]\n[[hooks.Stop.hooks]]\ntype = "command"\ncommand = {quote(command)}\ntimeout = 5')
    updated = (original or b'') + ('\n\n' + '\n\n'.join(blocks) + '\n').encode()
    settings(updated)
    target.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target, delete=False) as out:
        tmp = Path(out.name)
        out.write(updated)
        out.flush()
        os.fsync(out.fileno())
    try:
        if local_file(path) != original:
            raise ConnectionIssue('config-changed')
        if original is None and sys.platform == 'darwin':
            os.link(tmp, path)  # Atomic creation without replacing a concurrent writer.
        elif original is None:
            os.rename(tmp, path)  # Windows refuses to replace an existing destination.
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return 'configured'


def connect(chat):
    try:
        python = Path(sys.executable)
        if sys.platform != 'darwin':
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            python = python.with_name('python.exe')
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
        user = settings(local_file(home / 'config.toml'))
        project, cwd = project_for(chat, home, user)
        return configure(project, cwd, home, user, python,
                         Path(__file__).resolve().with_name('whisper.py'))
    except ImportError:
        return 'missing-crypto'
    except ConnectionIssue as issue:
        return str(issue)
    except (ValueError, OSError, sqlite3.Error, AttributeError, TypeError, KeyError):
        return 'config-error'
