"""Resolve the current user's Store package and its optional desktop execution alias."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import re
import stat
import struct

FAMILY = 'OpenAI.Codex_2p2nqsd0c76g0'
APP_ID = FAMILY + '!App'
PACKAGE = re.compile(r'OpenAI\.Codex_([0-9]{1,5}(?:\.[0-9]{1,5}){3})_[a-z0-9]+__2p2nqsd0c76g0', re.I)
STORE = 3  # PackageOrigin_Store
K = c.WinDLL('kernel32', use_last_error=True)
K.CloseHandle.argtypes = [w.HANDLE]
K.OpenProcess.restype = K.CreateFileW.restype = K.CreateToolhelp32Snapshot.restype = w.HANDLE
K.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
K.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
K.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD,
                              c.POINTER(w.DWORD), w.LPVOID]
INVALID = w.HANDLE(-1).value


def package_version(exe):
    match = PACKAGE.fullmatch(Path(exe).parent.parent.name)
    return match[1] if match else 'unknown'


def _store_exe():
    # Resolve afresh on each launch, including after Store updates. An ambiguous
    # registration or unavailable API goes back to the signed Appx query.
    count, size = w.DWORD(), w.DWORD()
    by_family = K.GetPackagesByPackageFamily
    args = (FAMILY, c.byref(count), None, c.byref(size), None)
    if by_family(*args) != 122 or count.value != 1 or not 1 <= size.value <= 256:
        raise OSError('package enumeration')
    names = (w.LPWSTR * 1)()
    buf = c.create_unicode_buffer(size.value)
    if by_family(FAMILY, c.byref(count), names, c.byref(size), buf) or count.value != 1:
        raise OSError('package changed')
    name = names[0]
    if not name or not PACKAGE.fullmatch(name):
        raise OSError('package identity')
    origin = c.c_int()
    api = c.WinDLL('api-ms-win-appmodel-runtime-l1-1-1')
    if api.GetStagedPackageOrigin(name, c.byref(origin)) or origin.value != STORE:
        raise OSError('package origin')
    folder = c.create_unicode_buffer(32768)
    size.value = len(folder)
    if K.GetPackagePathByFullName(name, c.byref(size), folder):
        raise OSError('package location')
    return package_exe(folder.value, name)


def package_exe(location, name):
    """Check the path from either Store lookup, even if directory listing is denied."""
    root = Path(location)
    if not PACKAGE.fullmatch(name) or not root.is_absolute() or root.name.casefold() != name.casefold():
        raise OSError('package directory')
    exe = root / 'app' / 'ChatGPT.exe'
    try:
        if not stat.S_ISREG(exe.stat().st_mode):
            raise OSError('package executable')
    except PermissionError:
        # Windows may allow the registered app even if directory access is restricted.
        with desktop_alias(exe) as alias:
            if alias is None:
                raise
    return exe


class _Process(c.Structure):
    _fields_ = [('size', w.DWORD), ('usage', w.DWORD), ('pid', w.DWORD), ('heap', c.c_size_t),
                ('module', w.DWORD), ('threads', w.DWORD), ('parent', w.DWORD), ('priority', w.LONG),
                ('flags', w.DWORD), ('name', w.WCHAR * 260)]


def _running():
    """Check all installed versions. No window titles, command lines or user data."""
    snap = K.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snap == INVALID:
        raise c.WinError(c.get_last_error())
    info = _Process()
    info.size = c.sizeof(info)
    count = 0
    try:
        more = K.Process32FirstW(w.HANDLE(snap), c.byref(info))
        if not more:
            raise c.WinError(c.get_last_error())
        while more:
            if info.name.casefold() == 'chatgpt.exe':
                handle = K.OpenProcess(0x1000, False, info.pid)  # QUERY_LIMITED_INFORMATION
                if handle:
                    try:
                        buf = c.create_unicode_buffer(32768)
                        size = w.DWORD(len(buf))
                        if K.QueryFullProcessImageNameW(handle, 0, buf, c.byref(size)):
                            path = Path(buf.value)
                            if path.parent.name.casefold() == 'app' and PACKAGE.fullmatch(path.parent.parent.name):
                                count += 1
                        elif c.get_last_error() == 5:
                            count += 1
                    finally:
                        K.CloseHandle(handle)
                elif c.get_last_error() == 5:
                    count += 1  # Do not assume an inaccessible instance has closed.
            more = K.Process32NextW(w.HANDLE(snap), c.byref(info))
        if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise c.WinError(c.get_last_error())
        return count
    finally:
        K.CloseHandle(snap)


def store_client():
    return dict(exe=str(_store_exe()), running=_running(), lookup='native')


def process_identity(proc, exe):
    """Check the new process itself, even when it was started through an alias."""
    handle = K.OpenProcess(0x1000, False, proc.pid)
    if not handle:
        return 'unknown'
    try:
        buf = c.create_unicode_buffer(32768)
        size = w.DWORD(len(buf))
        if not K.QueryFullProcessImageNameW(handle, 0, buf, c.byref(size)):
            return 'unknown'
        image, expected = Path(buf.value), Path(exe)
        if image != expected:
            # A Store app on another drive can report the physical path
            # instead of the registered WindowsApps path.
            try:
                if not image.samefile(expected):
                    return 'mismatch'
            except OSError:
                return 'mismatch'
        size.value = len(buf)
        result = K.GetPackageFullName(w.HANDLE(handle), c.byref(size), buf)
        if result == 15700:  # APPMODEL_ERROR_NO_PACKAGE
            return 'unpackaged'
        if result:
            return 'image-only'
        return 'store' if buf.value.casefold() == expected.parent.parent.name.casefold() else 'mismatch'
    finally:
        K.CloseHandle(handle)


def _matches_link(data, exe):
    # Only accept the observed AppExecLink v3 layout. Other formats safely
    # fall back to the verified package executable, never to a PATH lookup.
    if len(data) < 12:
        return False
    tag, size, _, version = struct.unpack_from('<IHHI', data)
    if tag != 0x8000001B or size + 8 != len(data) or version != 3:
        return False
    try:
        fields = data[12:].decode('utf-16-le').split('\0')
    except UnicodeError:
        return False
    return (len(fields) == 5 and fields[:2] == [FAMILY, APP_ID] and
            fields[2].casefold() == str(exe).casefold() and fields[3:] == ['0', ''])


@contextmanager
def desktop_alias(exe):
    """Use the user's enabled app execution alias only when it targets this exact Store app."""
    alias = handle = None
    try:
        try:
            local = c.create_unicode_buffer(260)
            if c.windll.shell32.SHGetFolderPathW(None, 0x1C, None, 0, local) == 0 and Path(local.value).is_absolute():
                path = Path(local.value) / 'Microsoft/WindowsApps/chatgpt-desktop.exe'
                # Hold the link without write or delete sharing through CreateProcess.
                handle = K.CreateFileW(str(path), 0, 1, None, 3, 0x00200000, None)
                if handle not in (None, INVALID):
                    data, size = c.create_string_buffer(16384), w.DWORD()
                    if K.DeviceIoControl(handle, 0x900A8, None, 0, data, len(data), c.byref(size), None):
                        if _matches_link(data.raw[:size.value], exe):
                            alias = str(path)
        except (AttributeError, OSError):
            pass
        yield alias
    finally:
        if handle not in (None, INVALID):
            K.CloseHandle(handle)
