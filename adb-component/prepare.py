#!/usr/bin/env python3
"""Fetch only pinned and hashed inputs for the standalone Alpine ARM64 builder."""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parent


def download(url, digest, dest):
    if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
        return
    partial = dest.with_suffix(dest.suffix + '.partial')
    request = urllib.request.Request(url, headers={'User-Agent': 'BetterMEB-ADB-component'})
    with urllib.request.urlopen(request, timeout=180) as response, partial.open('wb') as output:
        shutil.copyfileobj(response, output)
    if hashlib.sha256(partial.read_bytes()).hexdigest() != digest:
        partial.unlink()
        raise ValueError('Pinned input checksum mismatch: ' + dest.name)
    partial.replace(dest)


def prepare(output):
    inputs, packages = output/'inputs', output/'packages'
    inputs.mkdir(parents=True, exist_ok=True)
    packages.mkdir(exist_ok=True)
    lock = json.loads((ROOT/'sources.json').read_text())
    builder = json.loads((ROOT/'builder.json').read_text())
    for item in [*lock['sources'], builder]:
        download(item['url'], item['sha256'], inputs/item['name'])
    shutil.copyfile(ROOT/'adb-only-static.patch', inputs/'adb-only-static.patch')
    package_lock = json.loads((ROOT/'build-packages-lock.json').read_text())
    def fetch(item):
        name = f"{item['name']}-{item['version']}.apk"
        download(item['url'], item['sha256'], packages/name)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(fetch, package_lock))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    prepare(parser.parse_args().output.absolute())
