"""Real filesystem guard fixtures; never touch host /etc, swap, APK or services."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get('GUARD_SOURCE', str(ROOT / 'modules')))


@unittest.skipIf(os.name == 'nt', 'POSIX filesystem fixtures require Linux')
class GuardPreservationTests(unittest.TestCase):
    def run_guard(self, module, path, kind, body):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            target = home / path
            target.parent.mkdir(parents=True, exist_ok=True)
            (home / 'run').mkdir(exist_ok=True)
            (home / 'etc/fstab').touch()
            if kind in ('regular', 'pristine', 'custom'):
                target.write_text('fixture\n' if kind != 'custom' else 'custom\n')
            elif kind == 'directory':
                target.mkdir()
            elif kind == 'fifo':
                os.mkfifo(target)
            elif kind in ('symlink', 'dangling', 'directory-link'):
                destination = home / 'link-target'
                if kind == 'symlink':
                    destination.write_text('fixture\n')
                elif kind == 'directory-link':
                    destination.mkdir()
                target.symlink_to(destination)
            before = (target.lstat().st_mode, target.readlink()) if target.is_symlink() else (
                target.lstat().st_mode, target.read_bytes() if target.is_file() else None
            ) if target.exists() else None
            source = (SOURCE / module).read_text().split('# Dispatch')[0]
            source = source.replace('rc-service', 'rc_service').replace('rc-update', 'rc_update')
            for prefix in ('/etc/', '/proc/', '/sys/', '/run/', '/usr/'):
                source = source.replace(prefix, directory + prefix)
            result = subprocess.run(['sh'], input=source + '\n' + body, text=True,
                                    capture_output=True, timeout=3,
                                    env={**os.environ, 'HOME': directory})
            after = (target.lstat().st_mode, target.readlink()) if target.is_symlink() else (
                target.lstat().st_mode, target.read_bytes() if target.is_file() else None
            ) if target.exists() else None
            self.assertEqual(before, after, 'Guard changed pre-existing fixture')
            self.assertFalse((home / 'run/alpine-desktop-memory.lock').exists())
            return result

    def test_memory_configuration_type_and_content(self):
        digest = hashlib.sha256(b'fixture\n').hexdigest()
        for kind in ('absent', 'pristine', 'custom', 'directory', 'fifo', 'symlink', 'dangling', 'directory-link'):
            with self.subTest(kind=kind):
                r = self.run_guard('memory.sh', 'etc/conf.d/zram-init', kind,
                                   f'PRISTINE={digest}; size=2048; configuration; echo "$config_state"')
                self.assertEqual(r.returncode, 0 if kind in ('absent', 'pristine') else 42, r.stderr)
                if r.returncode == 0:
                    self.assertEqual(r.stdout.strip(), kind)

    def test_alternate_manager_any_path_defers(self):
        for path in ('etc/conf.d/zram', 'etc/systemd/zram-generator.conf', 'etc/default/zramswap'):
            for kind in ('absent', 'regular', 'directory', 'fifo', 'symlink', 'dangling', 'directory-link'):
                with self.subTest(path=path, kind=kind):
                    r = self.run_guard('memory.sh', path, kind, 'custom_policy; echo ACCEPTED')
                    self.assertEqual(r.returncode, 0 if kind == 'absent' else 42, r.stderr)
                    self.assertEqual('ACCEPTED' in r.stdout, kind == 'absent')

    def test_preexisting_registration_refused_before_package_work(self):
        body = '''
id() { echo 0; }; platform() { :; }; tier() { size=2048; }
custom_policy() { :; }; disk_policy() { :; }
configuration() { config_state=absent; }; runtime() { return 1; }; inactive() { :; }
rc_service() { return 1; }
apk() { echo PACKAGE_BOUNDARY; exit 97; }
configure
'''
        for kind in ('absent', 'regular', 'directory', 'fifo', 'symlink', 'dangling', 'directory-link'):
            with self.subTest(kind=kind):
                r = self.run_guard('memory.sh', 'etc/runlevels/boot/zram-init', kind, body)
                self.assertEqual(r.returncode, 97 if kind == 'absent' else 42, r.stderr)
                if kind != 'absent':
                    self.assertIn('preexisting service registration', r.stderr)

    def test_storage_configuration_guard_and_short_circuit(self):
        for kind in ('absent', 'pristine', 'custom', 'directory', 'fifo', 'symlink', 'dangling', 'directory-link'):
            with self.subTest(kind=kind):
                # Only the audited digest is substituted; real -f/-L checks operate on fixtures.
                body = '''
apk() { return 1; }
sha256sum() { echo HASH_READ >&2; printf '%s  fixture\n' DIGEST; }
conflicts; echo ACCEPTED
'''.replace('DIGEST', 'b9c2c8bb0c4e84f419bbc4d0d18d934f3cdfb627d61f8c00080b5e6847852fed' if kind == 'pristine' else 'wrong')
                r = self.run_guard('storage.sh', 'etc/udisks2/udisks2.conf', kind, body)
                self.assertEqual(r.returncode, 0 if kind in ('absent', 'pristine') else 42, r.stdout)
                self.assertEqual('HASH_READ' in r.stderr, kind in ('pristine', 'custom'))

    def test_storage_digest_failure_defers(self):
        r = self.run_guard('storage.sh', 'etc/udisks2/udisks2.conf', 'regular',
                           'apk() { return 1; }; sha256sum() { return 1; }; conflicts')
        self.assertEqual(r.returncode, 42)

    def test_nonroot_cannot_reach_configuration(self):
        for module, expected in (('memory.sh', 42), ('storage.sh', 1)):
            with self.subTest(module=module):
                r = self.run_guard(module, 'etc/unused', 'absent',
                                   'id() { echo 1001; }; platform() { echo UNSAFE; exit 97; }; configure')
                self.assertEqual(r.returncode, expected)
                self.assertNotIn('UNSAFE', r.stdout)


if __name__ == '__main__':
    unittest.main()
