#!/usr/bin/env python3
"""Publish or finish one immutable ADB component release without overwriting assets."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

VERSION = re.compile(r'[0-9]+(?:\.[0-9]+){1,3}-r[0-9]+')
DIGEST = re.compile(r'sha256:([a-f0-9]{64})')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def required_assets(version):
    runtime = f'bettermeb-adb-{version}-linux-arm64.tar.gz'
    return runtime, runtime+'.sha256', f'bettermeb-adb-{version}-source.tar.gz', 'adb-relink.tar.gz'


def verify_runtime(raw, checksum, version):
    runtime = required_assets(version)[0]
    expected = re.fullmatch(r'([a-f0-9]{64})[ \t]+\*?'+re.escape(runtime)+r'\s*', checksum.decode())
    if not expected or sha(raw) != expected[1]:
        raise ValueError('Runtime archive differs from its published checksum')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        members = archive.getmembers()
        if len(members) > 256 or sum(m.size for m in members) > 32 << 20:
            raise ValueError('Runtime archive exceeds component limits')
        if len({m.name for m in members}) != len(members) or any(
                not m.isfile() or m.name.startswith('/') or '..' in Path(m.name).parts for m in members):
            raise ValueError('Invalid runtime archive members')
        metadata = json.load(archive.extractfile('COMPONENT.json'))
        binary = archive.extractfile('bin/adb').read()
        sources = json.load(archive.extractfile('sources.json'))
        if metadata.get('id') != 'adb' or metadata.get('version') != version or sources.get('version') != version or metadata.get('arch') != 'linux/arm64':
            raise ValueError('Runtime component identity differs from release tag')
        if metadata.get('adb_sha256') != sha(binary) or metadata.get('adb_bytes') != len(binary):
            raise ValueError('Runtime binary differs from its component metadata')
        if len(binary) < 20 or binary[:6] != b'\x7fELF\x02\x01' or binary[18:20] != b'\xb7\x00':
            raise ValueError('Runtime adb is not an ARM64 ELF')


class GitHub:
    def __init__(self, repo):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
            raise ValueError('Invalid GitHub repository')
        self.repo = repo

    def metadata(self, tag):
        result = subprocess.run(['gh', 'api', f'repos/{self.repo}/releases/tags/{tag}'], capture_output=True, text=True)
        if result.returncode:
            if '(HTTP 404)' in result.stderr:
                return None
            raise RuntimeError('Cannot read component release: '+result.stderr.strip())
        return json.loads(result.stdout)

    def download(self, asset):
        if not 0 < asset.get('size', 0) <= 256 << 20:
            raise ValueError('Invalid component asset size')
        result = subprocess.run(['gh', 'api', f'repos/{self.repo}/releases/assets/{asset["id"]}', '-H', 'Accept: application/octet-stream'], capture_output=True)
        if result.returncode:
            raise RuntimeError('Cannot download existing release asset: '+result.stderr.decode(errors='replace'))
        raw = result.stdout
        expected = DIGEST.fullmatch(asset.get('digest', ''))
        if not expected or len(raw) != asset['size'] or sha(raw) != expected[1]:
            raise ValueError('Existing release asset digest/size mismatch: '+asset['name'])
        return raw

    def create(self, tag, commit):
        subprocess.run(['gh', 'release', 'create', tag, '--repo', self.repo, '--draft', '--prerelease', '--latest=false', '--target', commit,
                        '--title', 'Shared ADB '+tag.removeprefix('adb-component-')+' (Linux ARM64, static, UPX)',
                        '--notes', 'Static AOSP ADB component. Runtime, exact sources and LGPL relinking material are separate assets. No device identities or private keys.'], check=True)

    def upload(self, tag, path):
        # Never --clobber: a race or duplicate asset must fail without replacement.
        subprocess.run(['gh', 'release', 'upload', tag, str(path), '--repo', self.repo], check=True)

    def publish(self, tag):
        subprocess.run(['gh', 'release', 'edit', tag, '--repo', self.repo, '--draft=false', '--prerelease', '--latest=false'], check=True)


def asset_map(release, tag):
    if release.get('tag_name') != tag or not release.get('prerelease'):
        raise ValueError('Existing release is not the requested component prerelease')
    assets = release.get('assets', [])
    if len({a['name'] for a in assets}) != len(assets):
        raise ValueError('Duplicate existing component assets')
    return {a['name']: a for a in assets}


def verify_complete(github, release, version):
    tag = 'adb-component-'+version
    assets = asset_map(release, tag)
    names = required_assets(version)
    if any(name not in assets for name in names):
        raise ValueError('Component release is missing a required runtime/source/relink asset')
    # GitHub-provided asset digests cover all required artifacts, not only adb.
    data = {name: github.download(assets[name]) for name in names}
    verify_runtime(data[names[0]], data[names[1]], version)
    return sha(data[names[0]])


def reconcile(github, directory, version, commit, log=print):
    if not VERSION.fullmatch(version):
        raise ValueError('Invalid immutable component version')
    tag = 'adb-component-'+version
    names = required_assets(version)
    local = {name: directory/name for name in names}
    if any(not path.is_file() for path in local.values()):
        raise ValueError('Local build omitted a required runtime/source/relink artifact')
    verify_runtime(local[names[0]].read_bytes(), local[names[1]].read_bytes(), version)
    release = github.metadata(tag)
    if release is not None:
        assets = asset_map(release, tag)
        if not release.get('draft') and all(name in assets for name in names):
            published_digest = verify_complete(github, release, version)
            rebuilt_digest = sha(local[names[0]].read_bytes())
            log('Existing complete release verified against its original published checksums; no assets changed.')
            if published_digest != rebuilt_digest:
                log(f'CI rebuild is NOT byte-identical: published={published_digest}, rebuild={rebuilt_digest}. Keeping original immutable assets; use a new revision to distribute rebuilt bytes.')
            return 'verified-existing'
        # Before mutating an incomplete release, every present required artifact
        # must match THIS build. In particular an original published checksum
        # cannot be combined with a differently packed CI runtime.
        for name in names:
            if name in assets:
                existing = github.download(assets[name])
                if existing != local[name].read_bytes():
                    raise ValueError('Incomplete release has different immutable bytes: '+name)
    else:
        github.create(tag, commit)
        release = github.metadata(tag)
        if release is None:
            raise RuntimeError('Created component release could not be read')
        assets = asset_map(release, tag)
    for name in names:
        if name not in assets:
            github.upload(tag, local[name])
            log('Added missing immutable asset: '+name)
    release = github.metadata(tag)
    if release is None:
        raise RuntimeError('Component release vanished during publication')
    verify_complete(github, release, version)
    if release.get('draft'):
        github.publish(tag)
    published = github.metadata(tag)
    if published is None or published.get('draft'):
        raise RuntimeError('Component release is still a draft')
    log('Component release is public and complete; every required asset was verified.')
    return 'published'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--directory', required=True, type=Path)
    parser.add_argument('--commit', required=True)
    args = parser.parse_args()
    reconcile(GitHub(args.repo), args.directory, args.version, args.commit)
