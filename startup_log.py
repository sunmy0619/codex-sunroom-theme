"""Small local launch history. Never serialize exceptions, arguments or environment values."""
from datetime import datetime
import os
from pathlib import Path
import re
import stat
import time


class StartupLog:
    LIMIT = 16 * 1024

    def __init__(self, folder, probe):
        self.path = Path(folder) / 'startup.log'
        self.start = time.monotonic()
        self.mode = 'check' if probe else 'desktop'
        self.stage = 'start'
        self.route = None

    def __call__(self, stage, **fields):
        self.stage = stage
        if stage == 'spawn':
            self.route = fields.get('route')
        try:
            elapsed = round((time.monotonic() - self.start) * 1000)
            # All string fields are controlled labels or numeric package versions.
            details = ' '.join(f'{k}={v}' for k, v in fields.items()
                               if type(v) is int or (type(v) is str and re.fullmatch(r'[a-zA-Z0-9_.-]{1,48}', v)))
            stamp = datetime.now().isoformat(timespec='milliseconds')
            line = f'{stamp} {self.mode} {stage} ms={elapsed} {details}'.rstrip() + '\n'
            data = line.encode('ascii')
            if len(data) > 512:
                return
            try:
                info = self.path.lstat()
                if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                        not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                    return
                if info.st_size + len(data) > self.LIMIT:
                    with self.path.open('rb') as handle:
                        handle.seek(-self.LIMIT // 2, os.SEEK_END)
                        handle.readline()
                        data = handle.read(self.LIMIT // 2) + data
                    self.path.write_bytes(data)
                    return
            except FileNotFoundError:
                pass
            with self.path.open('ab') as handle:
                handle.write(data)
        except (OSError, ValueError):
            pass  # A read-only or busy folder must not prevent launch.

    def failure(self, error):
        self('failure', at=self.stage, kind=type(error).__name__, winerror=getattr(error, 'winerror', None),
             errno=getattr(error, 'errno', None), code=getattr(error, 'returncode', None))
