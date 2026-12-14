"""build/make-iso.sh with every external tool stubbed; nothing real is built or downloaded."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import bootstrap

ROOT = Path(__file__).resolve().parents[1]

MKIMAGE = '''#!/bin/sh
printf '%s\\n' "$@" > "$RECORD/arguments"
pwd > "$RECORD/directory"
echo "$DESKTOP_INPUT|$DESKTOP_IDENTITY|$PACKAGER_PRIVKEY|$TMPDIR" > "$RECORD/environment"
while [ "$#" -gt 0 ]; do [ "$1" = --outdir ] && out=$2; shift; done
echo image > "$out/alpine-desktop-UNOFFICIAL-3.24.4-x86_64.iso"
'''
MINISIGN = '''#!/bin/sh
echo "$*" >> "$RECORD/minisign"
while [ "$#" -gt 0 ]; do
    case $1 in
        -G) make=yes;;
        -s) secret=$2; shift;;
        -p) public=$2; shift;;
        -x) echo stub-signature > "$2"; shift;;
    esac
    shift
done
if [ -n "${make-}" ]; then
    echo stub-secret > "$secret"
    printf 'untrusted comment: stub\\n%s\\n' "$STUB_PUBLIC" > "$public"
fi
'''
OPENSSL = '''#!/bin/sh
while [ "$#" -gt 0 ]; do [ "$1" = -out ] && echo stub-key > "$2"; shift; done
'''


@unittest.skipIf(os.name == 'nt', 'requires POSIX shell')
class MakeIsoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.source = self.base / 'source'
        for name in bootstrap.FILES + ('bootstrap.py',):
            (self.source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.source / name)
        shutil.copytree(ROOT / 'iso', self.source / 'iso')
        shutil.copytree(ROOT / 'build', self.source / 'build', ignore=shutil.ignore_patterns('__pycache__'))
        # The system files the script reads, redirected into the fixture.
        self.system = self.base / 'system'
        self.system.mkdir()
        (self.system / 'alpine-release').write_text('3.24.4\n')
        (self.system / 'functions.sh').write_text('')
        script = self.source / 'build/make-iso.sh'
        script.write_text(script.read_text()
                          .replace('/etc/alpine-release', str(self.system / 'alpine-release'))
                          .replace('/usr/share/abuild/functions.sh', str(self.system / 'functions.sh')))
        # Stand-ins for Alpine's scripts, with a matching pinned list.
        self.scripts = self.base / 'alpine/scripts'
        self.scripts.mkdir(parents=True)
        (self.scripts / 'mkimage.sh').write_text(MKIMAGE)
        (self.scripts / 'mkimg.base.sh').write_text('# stand-in\n')
        entries = [dict(path='scripts/' + p.name, url='https://example.invalid/' + p.name,
                        sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(self.scripts.iterdir())]
        (self.source / 'build/alpine-mkimage.json').write_text(json.dumps(dict(sources=entries)))
        self.record = self.base / 'record'
        self.record.mkdir()
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        self.stub('id', '#!/bin/sh\necho 1000\n')
        self.stub('apk', '#!/bin/sh\necho x86_64\n')
        self.stub('minisign', MINISIGN)
        self.stub('openssl', OPENSSL)
        for name in ('fakeroot', 'xorriso', 'mksquashfs', 'mformat', 'grub-mkimage'):
            self.stub(name, '#!/bin/sh\n')
        self.home = self.base / 'home'
        self.home.mkdir()
        self.out = self.base / 'out'

    def stub(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def run_script(self, *arguments, **extra):
        env = dict(PATH=str(self.bin) + ':' + os.environ['PATH'], HOME=str(self.home), RECORD=str(self.record),
                   STUB_PUBLIC=base64.b64encode(b'Ed' + bytes(40)).decode(), MKIMAGE_SCRIPTS=str(self.scripts.parent))
        env.update(extra)
        return subprocess.run(['sh', str(self.source / 'build/make-iso.sh'), *arguments], env=env, cwd=self.base,
                              capture_output=True, text=True)

    def test_builds_a_signed_unofficial_image_with_alpines_mkimage(self):
        run = self.run_script(str(self.out))
        self.assertEqual(run.returncode, 0, run.stderr)
        image = self.out / 'alpine-desktop-UNOFFICIAL-3.24.4-x86_64.iso'
        self.assertIn('ISO:     ' + str(image), run.stdout)
        self.assertIn('SHA-256: ' + hashlib.sha256(image.read_bytes()).hexdigest(), run.stdout)
        arguments = (self.record / 'arguments').read_text().split('\n')
        for expected in ('--profile', 'desktop', '--tag', '3.24.4', '--arch', 'x86_64',
                         'https://dl-cdn.alpinelinux.org/alpine/v3.24/main',
                         'https://dl-cdn.alpinelinux.org/alpine/v3.24/community'):
            self.assertIn(expected, arguments)
        work = self.out / 'work/input'
        self.assertEqual((self.record / 'directory').read_text().strip(), str(work))
        self.assertEqual((self.record / 'environment').read_text().strip().split('|'),
                         [str(work), 'UNOFFICIAL', str(self.out / 'keys/alpine-desktop-build.rsa'), str(self.out / 'work/tmp')])
        self.assertEqual(sorted(p.name for p in (work / 'distribution').iterdir()),
                         ['README.txt', 'bootstrap.py', 'desktop-media.sh', 'desktop.tar', 'install-local.py',
                          'recon.py', 'release.json', 'release.minisig'])
        self.assertIn("IDENTITY = 'UNOFFICIAL'  # RELEASE_IDENTITY", (work / 'distribution/bootstrap.py').read_text())
        self.assertRegex(json.loads((work / 'distribution/release.json').read_text())['release'], '^unofficial-[0-9]{12}$')
        for name in ('installer.py', 'live-start.sh', 'genapkovl-desktop.sh', 'upstream/scripts/mkimg.desktop.sh'):
            self.assertTrue((work / name).is_file(), name)
        self.assertEqual((self.out / 'keys').stat().st_mode & 0o077, 0)
        self.assertEqual((self.out / 'keys/release.key').stat().st_mode & 0o077, 0)
        self.assertFalse((self.home / '.mkimage').exists())

    def test_an_existing_key_pair_is_used_instead_of_making_one(self):
        secret, public = self.base / 'mine.key', self.base / 'mine.pub'
        secret.write_text('stub-secret')
        public.write_text('untrusted comment: mine\n' + base64.b64encode(b'Ed' + bytes([7]) * 40).decode() + '\n')
        run = self.run_script(str(self.out), SIGNING_KEY=str(secret), SIGNING_PUBKEY=str(public))
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = (self.record / 'minisign').read_text()
        self.assertNotIn('-G', calls)
        self.assertIn('-s ' + str(secret), calls)
        self.assertFalse((self.out / 'keys/release.key').exists())

    def refused(self, run, message):
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn(message, run.stderr)
        self.assertFalse((self.record / 'arguments').exists())

    def test_root_is_refused_before_anything_is_written(self):
        self.stub('id', '#!/bin/sh\necho 0\n')
        self.refused(self.run_script(str(self.out)), 'ordinary user')
        self.assertFalse(self.out.exists())

    def test_another_alpine_release_is_refused(self):
        (self.system / 'alpine-release').write_text('3.23.1\n')
        self.refused(self.run_script(str(self.out)), 'Alpine Linux 3.24')
        self.assertFalse(self.out.exists())

    def test_a_32_bit_machine_builds_a_32_bit_release(self):
        self.stub('apk', '#!/bin/sh\necho x86\n')
        run = self.run_script(str(self.out))
        self.assertEqual(run.returncode, 0, run.stderr)
        arguments = (self.record / 'arguments').read_text().split('\n')
        self.assertEqual(arguments[arguments.index('--arch') + 1], 'x86')
        release = json.loads((self.out / 'work/input/distribution/release.json').read_text())
        self.assertEqual(release['architecture'], 'x86')

    def test_another_architecture_is_refused(self):
        self.stub('apk', '#!/bin/sh\necho aarch64\n')
        self.refused(self.run_script(str(self.out)), 'x86_64')

    def test_a_missing_tool_names_the_packages_to_install(self):
        (self.system / 'functions.sh').unlink()
        run = self.run_script(str(self.out))
        self.refused(run, 'missing: abuild')
        self.assertIn('apk add abuild', run.stderr)
        self.assertFalse(self.out.exists())

    def test_an_existing_output_folder_is_left_alone(self):
        self.out.mkdir()
        (self.out / 'mine').write_text('keep')
        self.refused(self.run_script(str(self.out)), 'already exists')
        self.assertEqual([p.name for p in self.out.iterdir()], ['mine'])

    def test_a_changed_alpine_script_stops_the_build(self):
        (self.scripts / 'mkimg.base.sh').write_text('# edited\n')
        self.refused(self.run_script(str(self.out)), "Alpine's mkimage scripts are not available")

    def test_half_a_key_pair_is_refused(self):
        secret = self.base / 'mine.key'
        secret.write_text('stub-secret')
        self.refused(self.run_script(str(self.out), SIGNING_KEY=str(secret)), 'SIGNING_KEY and SIGNING_PUBKEY')

    def test_extra_arguments_are_a_usage_error(self):
        for arguments in (('a', 'b'), ('--help',)):
            run = self.run_script(*arguments)
            self.assertEqual(run.returncode, 2)
            self.assertIn('usage:', run.stderr)


if __name__ == '__main__':
    unittest.main()
