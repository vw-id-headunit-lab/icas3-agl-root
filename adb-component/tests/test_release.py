import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('adb_release', ROOT/'release.py')
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
SPEC = importlib.util.spec_from_file_location('adb_identity', ROOT/'identity.py')
identity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(identity)


def artifacts(version='35.0.2-r2', marker=b'new'):
    binary = b'\x7fELF\x02\x01'+b'\0'*12+b'\xb7\x00'+marker
    content = {'bin/adb': binary, 'sources.json': json.dumps({'version': version}).encode(),
               'COMPONENT.json': json.dumps({'id': 'adb', 'arch': 'linux/arm64', 'version': version,
                   'adb_sha256': release.sha(binary), 'adb_bytes': len(binary)}).encode()}
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode='wb', mtime=0) as gz, tarfile.open(fileobj=gz, mode='w') as archive:
        for name, raw in sorted(content.items()):
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            archive.addfile(info, io.BytesIO(raw))
    names = release.required_assets(version)
    return {names[0]: output.getvalue(), names[1]: (release.sha(output.getvalue())+'  '+names[0]+'\n').encode(),
            names[2]: b'exact-open-source-'+marker, names[3]: b'lgpl-relink-'+marker}


class FakeGitHub(release.GitHub):
    """Model gh API responses while exercising its real digest/length verifier."""
    def __init__(self, version, files=None, draft=False):
        super().__init__('example/adb')
        self.version, self.files, self.draft = version, files, draft
        self.mutations, self.fail_upload, self.corrupt = [], None, set()

    def metadata(self, tag):
        if self.files is None:
            return None
        return {'tag_name': 'adb-component-'+self.version, 'prerelease': True, 'draft': self.draft,
                'assets': [{'id': i+1, 'name': name, 'size': len(raw), 'digest': 'sha256:'+release.sha(raw)}
                           for i, (name, raw) in enumerate(sorted(self.files.items()))]}

    def download(self, asset):
        data = self.files[asset['name']]
        if asset['name'] in self.corrupt:
            data = b'bad'+data
        with mock.patch.object(release.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=data, stderr=b'')):
            return super().download(asset)

    def create(self, tag, commit):
        self.mutations.append(('create', tag))
        self.files, self.draft = {}, True

    def upload(self, tag, path):
        if self.fail_upload == path.name:
            raise RuntimeError('interrupted upload')
        if path.name in self.files:
            raise AssertionError('Existing asset would be overwritten')
        self.files[path.name] = path.read_bytes()
        self.mutations.append(('upload', path.name))

    def publish(self, tag):
        self.mutations.append(('publish', tag))
        self.draft = False


class ReleaseTest(unittest.TestCase):
    version = '35.0.2-r2'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.files = artifacts(self.version)
        for name, raw in self.files.items():
            (self.directory/name).write_bytes(raw)

    def run_release(self, gh):
        return release.reconcile(gh, self.directory, self.version, 'a'*40, log=lambda message: None)

    def test_new_revision_is_created_as_draft_and_published_after_all_assets(self):
        gh = FakeGitHub(self.version)
        self.assertEqual(self.run_release(gh), 'published')
        self.assertEqual(gh.files, self.files)
        self.assertFalse(gh.draft)
        self.assertEqual(gh.mutations[-1][0], 'publish')

    def test_interrupted_upload_resumes_same_bytes_without_overwrite(self):
        gh = FakeGitHub(self.version)
        gh.fail_upload = release.required_assets(self.version)[1]
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            self.run_release(gh)
        self.assertTrue(gh.draft)
        gh.fail_upload = None
        self.assertEqual(self.run_release(gh), 'published')
        self.assertEqual(sum(op == ('upload', release.required_assets(self.version)[0]) for op in gh.mutations), 1)

    def test_published_partial_release_is_completed(self):
        name = release.required_assets(self.version)[0]
        gh = FakeGitHub(self.version, {name: self.files[name]}, draft=False)
        self.assertEqual(self.run_release(gh), 'published')
        self.assertEqual(gh.files, self.files)

    def test_complete_draft_is_verified_then_published(self):
        gh = FakeGitHub(self.version, self.files.copy(), draft=True)
        self.assertEqual(self.run_release(gh), 'published')
        self.assertEqual([op for op, _ in gh.mutations], ['publish'])

    def test_different_existing_partial_asset_fails_before_any_mutation(self):
        for name in self.files:
            with self.subTest(name=name):
                gh = FakeGitHub(self.version, {name: b'different immutable bytes'}, draft=True)
                with self.assertRaisesRegex(ValueError, 'different immutable bytes'):
                    self.run_release(gh)
                self.assertEqual(gh.mutations, [])

    def test_complete_release_uses_original_checksums_and_reports_nonidentical_rebuild(self):
        gh = FakeGitHub(self.version, artifacts(self.version, marker=b'original'), draft=False)
        logs = []
        result = release.reconcile(gh, self.directory, self.version, 'a'*40, log=logs.append)
        self.assertEqual(result, 'verified-existing')
        self.assertTrue(any('NOT byte-identical' in line for line in logs))
        self.assertEqual(gh.mutations, [])

    def test_corrupt_download_fails_even_for_complete_release(self):
        for name in self.files:
            gh = FakeGitHub(self.version, self.files.copy(), draft=False)
            gh.corrupt.add(name)
            with self.assertRaisesRegex(ValueError, 'digest/size mismatch'):
                self.run_release(gh)
            self.assertEqual(gh.mutations, [])

    def test_published_runtime_must_match_published_checksum(self):
        gh = FakeGitHub(self.version, self.files.copy(), draft=False)
        gh.files[release.required_assets(self.version)[1]] = b'0'*64+b'  '+release.required_assets(self.version)[0].encode()+b'\n'
        with self.assertRaisesRegex(ValueError, 'published checksum'):
            self.run_release(gh)
        self.assertEqual(gh.mutations, [])

    def test_wrong_component_identity_is_not_accepted(self):
        gh = FakeGitHub('35.0.2-r1', self.files.copy(), draft=False)
        with self.assertRaisesRegex(ValueError, 'requested component prerelease'):
            self.run_release(gh)

    def test_api_auth_failure_is_not_treated_as_missing_release(self):
        gh = release.GitHub('example/adb')
        with mock.patch.object(release.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stderr='gh: forbidden (HTTP 403)', stdout='')):
            with self.assertRaisesRegex(RuntimeError, 'Cannot read'):
                gh.metadata('adb-component-'+self.version)

    def test_api_missing_release_is_distinguished(self):
        gh = release.GitHub('example/adb')
        with mock.patch.object(release.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stderr='gh: Not Found (HTTP 404)', stdout='')):
            self.assertIsNone(gh.metadata('adb-component-'+self.version))


class IdentityTest(unittest.TestCase):
    def test_component_revision_changes_every_artifact_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources, output = Path(tmp)/'sources.json', Path(tmp)/'output'
            sources.write_text(json.dumps({'version': '35.0.2-r7'}))
            self.assertEqual(identity.read_version(sources), '35.0.2-r7')
            subprocess.run(['python3', str(ROOT/'identity.py'), '--sources', str(sources), '--github-output', str(output)], check=True, capture_output=True)
            self.assertEqual(output.read_text(), 'version=35.0.2-r7\n')
            self.assertTrue(all('35.0.2-r7' in name for name in release.required_assets('35.0.2-r7')[:3]))

    def test_workflow_does_not_pin_a_component_revision_in_names(self):
        # Works in both the public repository and the BetterMEB recipe mirror.
        repo = ROOT.parents[1] if ROOT.parent.name == 'deploy' else ROOT.parent
        workflow = (repo/'.github/workflows/adb-component.yml').read_text()
        self.assertNotIn('35.0.2-r1', workflow)
        self.assertGreaterEqual(workflow.count('steps.identity.outputs.version'), 3)


if __name__ == '__main__':
    unittest.main()
