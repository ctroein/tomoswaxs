"""Release metadata and real Git operations, confined to disposable repositories."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('version_bump', ROOT/'tools/version_bump.py')
bump = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bump)


class VersionBumpChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='tomoswaxs-release-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)/'checkout'
        self.remote = Path(temporary.name)/'origin.git'
        self.root.mkdir()
        self.run_git('init', '--quiet', '--initial-branch=main')
        for key, value in [('user.name', 'Release test'), ('user.email', 'release@example.invalid'),
                           ('commit.gpgsign', 'false'), ('tag.gpgsign', 'false')]:
            self.run_git('config', key, value)
        subprocess.run(['git', 'init', '--quiet', '--bare', str(self.remote)], check=True)
        self.run_git('remote', 'add', 'origin', str(self.remote))
        for name in ('pyproject.toml', 'uv.lock'):
            (self.root/name).write_bytes((ROOT/name).read_bytes())
        # The fixture's starting version is independent of future real releases.
        project = bump.tomlkit.parse((self.root/'pyproject.toml').read_text())
        lock = bump.tomlkit.parse((self.root/'uv.lock').read_text())
        project['project']['version'] = '0.1.0.dev0'
        next(p for p in lock['package'] if p['name'] == 'tomoswaxs')['version'] = '0.1.0.dev0'
        (self.root/'pyproject.toml').write_text(bump.tomlkit.dumps(project))
        (self.root/'uv.lock').write_text(bump.tomlkit.dumps(lock))
        self.run_git('add', 'pyproject.toml', 'uv.lock')
        self.run_git('commit', '--quiet', '-m', 'Initial metadata')
        self.run_git('push', '--quiet', 'origin', 'main')
        self.head = self.run_git('rev-parse', 'HEAD')
        self.originals = {name: (self.root/name).read_bytes() for name in ('pyproject.toml', 'uv.lock')}

    def run_git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, check=True, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()

    def assert_untouched(self):
        self.assertEqual(self.run_git('rev-parse', 'HEAD'), self.head)
        for name, contents in self.originals.items():
            self.assertEqual((self.root/name).read_bytes(), contents)
        self.assertEqual(self.run_git('tag', '--list', 'v0.1.0'), '')

    def test_bumps_and_explicit_first_stable_version(self):
        for requested, expected in [('major', '1.0.0'), ('minor', '0.2.0'), ('patch', '0.1.1'),
                                     ('0.1.0', '0.1.0'), ('v0.1.0', '0.1.0')]:
            self.assertEqual(bump.next_version('0.1.0.dev0', requested), expected)
        for requested in ('0.0.9', '0.1', '0.1.0rc1', '01.2.3', 'models-v1'):
            with self.assertRaises(ValueError):
                bump.next_version('0.1.0.dev0', requested)
        with self.assertRaises(ValueError):
            bump.next_version('0.1.0', '0.1.0')

    def test_release_updates_only_versions_and_pushes_commit_and_tag(self):
        self.run_git('tag', 'models-v999')
        before_project = tomllib.loads(self.originals['pyproject.toml'].decode())
        before_lock = tomllib.loads(self.originals['uv.lock'].decode())
        bump.release(self.root, '0.1.0')
        after_project = tomllib.loads((self.root/'pyproject.toml').read_text())
        after_lock = tomllib.loads((self.root/'uv.lock').read_text())
        self.assertEqual(after_project['project']['version'], '0.1.0')
        package = next(p for p in after_lock['package'] if p['name'] == 'tomoswaxs')
        self.assertEqual(package['version'], '0.1.0')
        after_project['project']['version'] = before_project['project']['version']
        package['version'] = before_project['project']['version']
        self.assertEqual(after_project, before_project)
        self.assertEqual(after_lock, before_lock, 'Dependency resolution must be unchanged')
        head = self.run_git('rev-parse', 'HEAD')
        self.assertNotEqual(head, self.head)
        self.assertEqual(self.run_git('rev-parse', 'v0.1.0'), head)
        self.assertEqual(self.run_git('log', '-1', '--format=%s'), 'Release v0.1.0')
        for ref in ('refs/heads/main', 'refs/tags/v0.1.0'):
            self.assertEqual(self.run_git('ls-remote', 'origin', ref).split()[0], head)
        self.assertEqual(self.run_git('status', '--porcelain'), '')
        self.assertFalse((self.root/'.venv').exists())

    def test_dirty_checkout_and_detached_head_are_rejected(self):
        dirty = self.root/'untracked.txt'
        dirty.write_text('Keep this work')
        with self.assertRaisesRegex(ValueError, 'uncommitted or untracked'):
            bump.release(self.root, '0.1.0')
        self.assert_untouched()
        dirty.unlink()
        self.run_git('checkout', '--quiet', '--detach')
        with self.assertRaisesRegex(ValueError, 'branch'):
            bump.release(self.root, '0.1.0')
        self.assert_untouched()

    def test_existing_local_and_remote_tags_are_rejected(self):
        self.run_git('tag', 'v0.1.0')
        with self.assertRaisesRegex(ValueError, 'Tag already exists'):
            bump.release(self.root, '0.1.0')
        self.run_git('push', '--quiet', 'origin', 'v0.1.0')
        self.run_git('tag', '--delete', 'v0.1.0')
        with self.assertRaisesRegex(ValueError, 'Tag already exists on origin'):
            bump.release(self.root, '0.1.0')
        self.assert_untouched()

    def test_mismatched_lock_version_is_rejected(self):
        lock = self.root/'uv.lock'
        lock.write_text(lock.read_text().replace('version = "0.1.0.dev0"', 'version = "0.0.1"'))
        with self.assertRaisesRegex(ValueError, 'matching versions'):
            bump.release_documents(self.root, '0.1.0')
        self.assertEqual(self.run_git('rev-parse', 'HEAD'), self.head)

    def test_failed_lock_check_restores_both_files_before_staging(self):
        run = subprocess.run

        def fail_check(command, **kwargs):
            if command[0] == 'uv':
                raise subprocess.CalledProcessError(1, command, stderr='Invalid lockfile')
            return run(command, **kwargs)

        with patch.object(bump.subprocess, 'run', side_effect=fail_check):
            with self.assertRaises(subprocess.CalledProcessError):
                bump.release(self.root, '0.1.0')
        self.assert_untouched()
        self.assertEqual(self.run_git('status', '--porcelain'), '')

    def test_rejected_tag_push_does_not_publish_branch_alone(self):
        hook = self.remote/'hooks/update'
        hook.write_text('#!/bin/sh\ncase "$1" in refs/tags/*) exit 1;; esac\n')
        hook.chmod(0o755)
        with self.assertRaises(subprocess.CalledProcessError):
            bump.release(self.root, '0.1.0')
        self.assertEqual(self.run_git('ls-remote', 'origin', 'refs/heads/main').split()[0], self.head)
        self.assertEqual(self.run_git('ls-remote', 'origin', 'refs/tags/v0.1.0'), '')
        self.assertEqual(self.run_git('rev-parse', 'v0.1.0'), self.run_git('rev-parse', 'HEAD'))
        self.assertEqual(self.run_git('status', '--porcelain'), '')


if __name__ == '__main__':
    unittest.main()
