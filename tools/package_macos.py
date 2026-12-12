"""Build the same self-contained Sunroom source ZIP on Windows and the hosted Mac."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from manage import names


def package(destination):
    raw = (SOURCE / 'runtime.json').read_bytes()
    metadata = json.loads(raw)
    version = metadata['version']
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-z]+\.\d+)?', version):
        raise ValueError('Invalid version')
    root = f'Sunroom-Mac-v{version}'
    files = {
        '先读我.txt': (SOURCE / 'docs' / 'macos.txt').read_bytes(),
        'Sunroom/manage.py': (SOURCE / 'manage.py').read_bytes(),
        'Sunroom/runtime.json': raw,
        'Sunroom/third-party.md': (SOURCE / 'third-party.md').read_bytes(),
    }
    for name, checksum in names(metadata['files']).items():
        data = (SOURCE / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError(f'Runtime checksum mismatch: {name}')
        files['Sunroom/' + name] = data

    path = destination / (root + '.zip')
    # Store fixed metadata and identical bytes on every OS, independent of zlib.
    with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_STORED) as archive:
        for name, data in files.items():
            entry = zipfile.ZipInfo(root + '/' + name, (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    with zipfile.ZipFile(path) as archive:
        if archive.testzip() or len(archive.namelist()) != len(files):
            raise ValueError('Invalid ZIP')
    print('SHA256', hashlib.sha256(path.read_bytes()).hexdigest(), path.name)
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    package(parser.parse_args().destination)
