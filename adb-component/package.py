#!/usr/bin/env python3
"""Pack a verified static AArch64 ADB after mandatory UPX --lzma compression."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def static_arm64(raw):
    if len(raw) < 64 or raw[:6] != b'\x7fELF\x02\x01' or raw[18:20] != b'\xb7\x00':
        raise ValueError('Expected Linux ARM64 ELF')
    offset = struct.unpack_from('<Q', raw, 32)[0]
    size, count = struct.unpack_from('<HH', raw, 54)
    if offset + size*count > len(raw):
        raise ValueError('Invalid program header range')
    if any(struct.unpack_from('<I', raw, offset+i*size)[0] == 3 for i in range(count)):
        raise ValueError('ADB must be self-contained: PT_INTERP is not allowed')


def package(binary, output, upx):
    if output.exists():
        raise FileExistsError('Use a new output directory')
    raw = binary.read_bytes()
    static_arm64(raw)
    output.mkdir(parents=True)
    packed = output/'adb'
    shutil.copyfile(binary, packed)
    packed.chmod(0o755)
    version = subprocess.check_output([upx, '--version'], text=True).splitlines()[0]
    if version != 'upx 5.2.1':
        raise ValueError('The component revision pins UPX 5.2.1')
    subprocess.run([upx, '--lzma', str(packed)], check=True)
    subprocess.run([upx, '-t', str(packed)], check=True)
    static_arm64(packed.read_bytes())
    sources = json.loads((ROOT/'sources.json').read_text())
    metadata = {'schema_version': 1, 'id': 'adb', 'version': sources['version'],
                'arch': 'linux/arm64', 'upstream_version': sources['version'].split('-r')[0],
                'libc': 'musl-static', 'compression': 'upx --lzma', 'upx_version': '5.2.1',
                'raw_adb_sha256': sha(raw), 'raw_adb_bytes': len(raw),
                'adb_sha256': sha(packed.read_bytes()), 'adb_bytes': packed.stat().st_size,
                'usb_discovery': False, 'emulator_scan': False,
                'sources': sources['sources']}
    files = {'bin/adb': (packed.read_bytes(), 0o755),
             'COMPONENT.json': ((json.dumps(metadata, indent=2)+'\n').encode(), 0o644),
             'THIRD_PARTY_NOTICES.md': ((ROOT/'THIRD_PARTY_NOTICES.md').read_bytes(), 0o644),
             'sources.json': ((ROOT/'sources.json').read_bytes(), 0o644)}
    for path in sorted((ROOT/'licenses').glob('*')):
        files['licenses/'+path.name] = (path.read_bytes(), 0o644)
    archive_path = output/f"bettermeb-adb-{sources['version']}-linux-arm64.tar.gz"
    with archive_path.open('wb') as stream, gzip.GzipFile(filename='', fileobj=stream, mode='wb', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w', format=tarfile.USTAR_FORMAT) as archive:
            for name, (content, mode) in sorted(files.items()):
                entry = tarfile.TarInfo(name)
                entry.size, entry.mode = len(content), mode
                archive.addfile(entry, io.BytesIO(content))
    digest = sha(archive_path.read_bytes())
    (output/(archive_path.name+'.sha256')).write_text(digest+'  '+archive_path.name+'\n')
    lock = {'schema_version': 1, 'id': 'adb', 'version': sources['version'], 'arch': 'linux/arm64',
            'sha256': digest, 'size_bytes': archive_path.stat().st_size,
            'unpacked_bytes': sum(len(content) for content, _ in files.values()),
            'entrypoint': 'bin/adb', 'files': [{'path': name, 'sha256': sha(content),
                'size_bytes': len(content), 'mode': mode} for name, (content, mode) in sorted(files.items())]}
    (output/'component-lock.local.json').write_text(json.dumps(lock, indent=2)+'\n')
    print(json.dumps({'archive': str(archive_path), 'sha256': digest,
                      'size_bytes': lock['size_bytes'], 'unpacked_bytes': lock['unpacked_bytes']}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--upx', default='upx')
    args = parser.parse_args()
    package(args.binary, args.output.absolute(), args.upx)
