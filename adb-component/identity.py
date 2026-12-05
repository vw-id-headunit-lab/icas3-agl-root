#!/usr/bin/env python3
"""Resolve the component revision once for every build/archive/artifact name."""
import argparse
import json
import os
from pathlib import Path
import re


def read_version(path):
    version = json.loads(path.read_text())['version']
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}-r[0-9]+', version):
        raise ValueError('Invalid immutable component version')
    return version


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources', type=Path, default=Path(__file__).with_name('sources.json'))
    parser.add_argument('--github-output', default=os.environ.get('GITHUB_OUTPUT'))
    args = parser.parse_args()
    version = read_version(args.sources)
    if args.github_output:
        with open(args.github_output, 'a') as output:
            output.write('version='+version+'\n')
    print(version)
