"""Nonprivileged fixtures for the storage module; APK and D-Bus are mocked."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

@unittest.skipIf(os.name == 'nt', 'POSIX shell fixtures require Linux')
class StorageTests(unittest.TestCase):
    def run_shell(self, body):
        source=(ROOT/'modules/storage.sh').read_text().split('# Dispatch')[0]
        with tempfile.TemporaryDirectory() as d:
            for prefix in ('/etc/', '/usr/', '/sys/'):
                source=source.replace(prefix,d+prefix)
            return subprocess.run(['sh'],input=source+'\n'+body,text=True,capture_output=True,timeout=3,env={**os.environ,'HOME':d})

    def test_missing_package_fails(self):
        r=self.run_shell('apk() { return 1; }; packages')
        self.assertEqual(r.returncode,1)

    def test_custom_mount_policy_defers(self):
        r=self.run_shell('mkdir -p "$HOME/etc/udisks2"; echo custom > "$HOME/etc/udisks2/mount_options.conf"; conflicts')
        self.assertEqual(r.returncode,42)
        self.assertTrue('preserved' in r.stdout)

    def test_custom_daemon_configuration_defers(self):
        r=self.run_shell('mkdir -p "$HOME/etc/udisks2"; echo custom > "$HOME/etc/udisks2/udisks2.conf"; conflicts')
        self.assertEqual(r.returncode,42)

    def test_nonregular_configuration_is_not_read(self):
        r=self.run_shell('mkdir -p "$HOME/etc/udisks2"; mkfifo "$HOME/etc/udisks2/udisks2.conf"; conflicts')
        self.assertEqual(r.returncode,42)

    def test_alternate_agent_is_not_duplicated(self):
        r=self.run_shell('apk() { [ "$3" = polkit-gnome ]; }; conflicts')
        self.assertEqual(r.returncode,42)

    def test_unavailable_dbus_is_failure(self):
        r=self.run_shell('apk() { return 0; }; timeout() { return 1; }; verify')
        self.assertEqual(r.returncode,1)

    def test_unsupported_repository_refused(self):
        r=self.run_shell('id() { echo 0; }; mkdir -p "$HOME/etc/apk"; echo 3.24.4 > "$HOME/etc/alpine-release"; echo https://example/alpine/edge/main > "$HOME/etc/apk/repositories"; apk() { echo x86_64; }; configure')
        self.assertEqual(r.returncode,42)

    def test_package_failure_propagates(self):
        r=self.run_shell('id() { echo 0; }; platform() { :; }; conflicts() { :; }; apk() { [ "$3" != udisks2 ]; }; timeout() { return 1; }; configure')
        self.assertEqual(r.returncode,1)

    def test_compatible_rerun_has_no_transaction(self):
        r=self.run_shell('id() { echo 0; }; platform() { :; }; conflicts() { :; }; apk() { [ "$1" = info ]; }; timeout() { echo unexpected-transaction; return 99; }; configure')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertNotIn('unexpected-transaction',r.stdout)

    def test_ready_service_does_not_claim_mount_or_authorization(self):
        r=self.run_shell('apk() { return 0; }; timeout() { return 0; }; verify')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('UNVERIFIED: mount',r.stdout)

    def test_eudev_without_systemd_ping_option(self):
        r=self.run_shell('apk() { return 0; }; timeout() { case "$*" in *--ping*) return 1;; *) return 0;; esac; }; verify')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

if __name__=='__main__': unittest.main()
