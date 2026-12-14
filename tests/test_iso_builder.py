"""Regression checks for the ISO profile and overlay script."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BuilderTests(unittest.TestCase):
    def test_overlay_requests_native_boot_services(self):
        script = (ROOT / 'iso/genapkovl-desktop.sh').read_text()
        self.assertIn('touch "$work/etc/.default_boot_services"', script)

    def test_serial_console_does_not_duplicate_native_tty1_getty(self):
        profile = (ROOT / 'iso/mkimg.desktop.sh').read_text()
        self.assertIn('console=ttyS0,115200', profile)
        self.assertNotIn('console=tty0', profile)

    @unittest.skipIf(os.name == 'nt', 'requires POSIX shell')
    def test_image_name_follows_the_build_label(self):
        probe = 'profile_standard() { :; }; . "$1"; profile_desktop && echo "$image_name|$title"'
        files = 'profile_standard() { :; }; . "$1"; profile_desktop && echo "$output_filename"'
        names = 'profile_standard() { :; }; . "$1"; profile_desktop && echo "alpine-$profile_abbrev|$hostname"'
        def volume(**env):
            return subprocess.run(['sh', '-c', names, 'sh', str(ROOT / 'iso/mkimg.desktop.sh')], capture_output=True, text=True,
                                  env=dict(PATH=os.environ['PATH'], SOURCE_DATE_EPOCH='1794009600', DESKTOP_VERSION='2.0', RELEASE='3.24.4', **env)).stdout.strip()
        # The volume label starts with alpine-<abbreviation>; only a release drops "test".
        self.assertEqual(volume(), 'alpine-desktop-test|alpine-desktop-test')
        self.assertEqual(volume(DESKTOP_IDENTITY='UNOFFICIAL'), 'alpine-desktop-test|alpine-desktop-test')
        self.assertEqual(volume(DESKTOP_IDENTITY='PRODUCTION'), 'alpine-desktop|alpine-desktop')
        def profile(**env):
            return subprocess.run(['sh', '-c', probe, 'sh', str(ROOT / 'iso/mkimg.desktop.sh')], capture_output=True, text=True,
                                  env=dict(PATH=os.environ['PATH'], SOURCE_DATE_EPOCH='1794009600', DESKTOP_VERSION='2.0', RELEASE='3.24.4', **env))
        def file_name(**env):
            return subprocess.run(['sh', '-c', files, 'sh', str(ROOT / 'iso/mkimg.desktop.sh')], capture_output=True, text=True,
                                  env=dict(PATH=os.environ['PATH'], SOURCE_DATE_EPOCH='1794009600', RELEASE='3.24.4', **env))
        # The file name carries Alpine's release and the project's version.
        self.assertEqual(file_name(DESKTOP_VERSION='2.0').stdout.strip(), 'alpine-desktop-TEST_ONLY-3.24.4-v2.0-x86_64.iso')
        self.assertEqual(file_name(DESKTOP_VERSION='2.0', DESKTOP_IDENTITY='UNOFFICIAL').stdout.strip(), 'alpine-desktop-UNOFFICIAL-3.24.4-v2.0-x86_64.iso')
        self.assertEqual(file_name(DESKTOP_VERSION='2.1.3', DESKTOP_IDENTITY='PRODUCTION').stdout.strip(), 'alpine-desktop-3.24.4-v2.1.3-x86_64.iso')
        # mkimage names the architecture it is building; 32-bit x86 is written x86_32.
        self.assertEqual(file_name(DESKTOP_VERSION='2.0', DESKTOP_IDENTITY='UNOFFICIAL', ARCH='x86').stdout.strip(), 'alpine-desktop-UNOFFICIAL-3.24.4-v2.0-x86_32.iso')
        for bad in ({}, dict(DESKTOP_VERSION=''), dict(DESKTOP_VERSION='2.0-rc1'), dict(DESKTOP_VERSION='.5'), dict(DESKTOP_VERSION='2.')):
            refused = file_name(**bad)
            self.assertEqual(refused.stdout, '', bad)
            self.assertIn('DESKTOP_VERSION must be the project version', refused.stderr)
        self.assertEqual(profile().stdout.strip(), 'alpine-desktop-TEST_ONLY|Alpine Desktop Setup TEST_ONLY')
        self.assertEqual(profile(DESKTOP_IDENTITY='UNOFFICIAL').stdout.strip(), 'alpine-desktop-UNOFFICIAL|Alpine Desktop Setup UNOFFICIAL')
        # A published release carries no label in its file name or title.
        self.assertEqual(profile(DESKTOP_IDENTITY='PRODUCTION').stdout.strip(), 'alpine-desktop|Alpine Desktop Setup')
        refused = profile(DESKTOP_IDENTITY='OFFICIAL')
        self.assertEqual(refused.stdout, '')
        self.assertIn('TEST_ONLY, UNOFFICIAL or PRODUCTION', refused.stderr)

    @unittest.skipIf(os.name == 'nt', 'requires POSIX shell')
    def test_console_greeting_follows_the_build_label(self):
        def greeting(**env):
            with tempfile.TemporaryDirectory() as temp:
                work = Path(temp)
                (work / 'distribution').mkdir()
                for name in ('desktop-media.sh', 'recon.py', 'installer.py', 'live-start.sh'):
                    shutil.copyfile(ROOT / 'iso' / name, work / name)
                (work / 'distribution/release.minisig').write_text('signature')
                subprocess.run(['sh', str(ROOT / 'iso/genapkovl-desktop.sh'), 'host'], cwd=work, check=True,
                               env=dict(PATH=os.environ['PATH'], DESKTOP_INPUT=str(work), SOURCE_DATE_EPOCH='1794009600', **env))
                return subprocess.run(['tar', '-xzOf', 'host.apkovl.tar.gz', 'etc/motd'], cwd=work, check=True,
                                      capture_output=True, text=True).stdout.splitlines()[0]
        self.assertEqual(greeting(), 'Alpine Desktop Setup TEST_ONLY — not a production release.')
        self.assertEqual(greeting(DESKTOP_IDENTITY='UNOFFICIAL'), 'Alpine Desktop Setup UNOFFICIAL — not a production release.')
        self.assertEqual(greeting(DESKTOP_IDENTITY='PRODUCTION'), 'Alpine Desktop Setup')
        self.assertEqual(greeting(DESKTOP_IDENTITY='PRODUCTION', DESKTOP_VERSION='2.0'), 'Alpine Desktop Setup 2.0')
        self.assertEqual(greeting(DESKTOP_VERSION='2.0'), 'Alpine Desktop Setup 2.0 TEST_ONLY — not a production release.')

    def test_native_overlay_lookup_has_matching_relative_file(self):
        profile = (ROOT / 'iso/mkimg.desktop.sh').read_text()
        self.assertIn('apkovl="genapkovl-desktop.sh"', profile)


if __name__ == '__main__':
    unittest.main()
