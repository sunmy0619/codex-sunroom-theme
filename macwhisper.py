"""Local, same-user whisper delivery on macOS. No TCP, bearer token or message files."""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import threading
import time


MAX_FRAME = 1200
_peer = ctypes.CDLL(None, use_errno=True).getpeereid
_peer.argtypes = (ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint))
_peer.restype = ctypes.c_int


def same_user(stream):
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    return _peer(stream.fileno(), ctypes.byref(uid), ctypes.byref(gid)) == 0 and uid.value == os.geteuid()


def address(folder):
    # Darwin's sockaddr_un has only 104 bytes, including the terminator.
    key = hashlib.sha256(os.fsencode(folder.resolve())).hexdigest()[:32]
    return Path('/private/tmp') / f'sunroom-{os.geteuid()}-{key}' / 'inbox'


def check(info, kind, mode):
    if (not kind(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != mode
            or (not stat.S_ISDIR(info.st_mode) and info.st_nlink != 1)):
        raise PermissionError('Unsafe Sunroom relay path')


def owner(path, create=False):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    handle = os.open(path, flags | (os.O_CREAT if create else 0), 0o600)
    try:
        check(os.fstat(handle), stat.S_ISREG, 0o600)
        return os.fdopen(handle, 'rb')
    except BaseException:
        os.close(handle)
        raise


def endpoint(folder):
    # Only a live launcher can hold this lock. A crash leaves no usable endpoint.
    try:
        path = address(folder)
        check(path.parent.lstat(), stat.S_ISDIR, 0o700)
        node = path.lstat()
        check(node, stat.S_ISSOCK, 0o600)
        with owner(folder / 'whisper-session.bin') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return {'SUNROOM_SOCKET': str(path), 'inode': node.st_ino}
    except OSError:
        pass
    return {}


def post(settings, packet):
    try:
        raw = json.dumps(packet, ensure_ascii=False).encode('utf8')
        if not 0 < len(raw) <= MAX_FRAME:
            return False
        path = Path(settings['SUNROOM_SOCKET'])
        check(path.parent.lstat(), stat.S_ISDIR, 0o700)
        node = path.lstat()
        check(node, stat.S_ISSOCK, 0o600)
        if node.st_ino != settings['inode']:
            return False
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
            stream.settimeout(.5)
            stream.connect(str(path))
            if not same_user(stream):
                return False
            stream.sendall(raw)
            stream.shutdown(socket.SHUT_WR)
            return stream.recv(1) == b'1'
    except (KeyError, ValueError, OSError, TypeError, RecursionError):
        return False


class MacRelay:
    def __init__(self, gate, folder):
        self.gate = gate
        self.path = address(folder)
        self.marker = folder / 'whisper-session.bin'
        self.lock = owner(self.marker, create=True)
        self.stopped = threading.Event()
        self.listener = self.worker = self.bound = None
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.lock.close()
            raise
        try:
            self.path.parent.mkdir(mode=0o700, exist_ok=True)
            check(self.path.parent.lstat(), stat.S_ISDIR, 0o700)
            # Recover only our own stale socket, never a symlink or regular file.
            try:
                stale = self.path.lstat()
            except FileNotFoundError:
                pass
            else:
                check(stale, stat.S_ISSOCK, 0o600)
                self.path.unlink()
            self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.listener.bind(str(self.path))
            self.bound = self.path.lstat()
            self.path.chmod(0o600)
            self.listener.listen(8)
            self.listener.settimeout(.2)
            self.worker = threading.Thread(target=self.serve, daemon=True, name='Sunroom whispers')
            self.worker.start()
        except BaseException:
            self.close()
            raise

    def serve(self):
        while not self.stopped.is_set():
            try:
                stream, _ = self.listener.accept()
                with stream:
                    if not same_user(stream):
                        continue
                    # One bounded JSON message per connection. No deserialization of objects.
                    deadline = time.monotonic() + .35
                    raw = bytearray()
                    while len(raw) <= MAX_FRAME:
                        stream.settimeout(max(0, deadline - time.monotonic()))
                        chunk = stream.recv(MAX_FRAME + 1 - len(raw))
                        if not chunk:
                            break
                        raw.extend(chunk)
                        if time.monotonic() >= deadline:
                            raise TimeoutError()
                    if not raw or len(raw) > MAX_FRAME or self.stopped.is_set():
                        continue
                    stream.sendall(b'1' if self.gate.receive(json.loads(raw)) else b'0')
            except (OSError, ValueError, RecursionError):
                continue

    def close(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        if self.listener:
            self.listener.close()
        if self.worker and self.worker.is_alive():
            self.worker.join(1)
        self.gate.clear()
        try:
            if self.bound and os.path.samestat(self.bound, self.path.lstat()):
                self.path.unlink()
                self.path.parent.rmdir()
        except OSError:
            pass
        try:
            if os.path.samestat(os.fstat(self.lock.fileno()), self.marker.lstat()):
                self.marker.unlink()
        except OSError:
            pass
        finally:
            self.lock.close()
