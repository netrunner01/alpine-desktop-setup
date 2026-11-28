"""Native xorrisofs metadata controls; no post-build byte patching."""
import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
EPOCH = 1794009600


@unittest.skipIf(os.name == 'nt', 'POSIX native profile')
class TimestampTests(unittest.TestCase):
    def options(self):
        script = '''profile_standard() { iso_opts="-iso-level 3"; kernel_cmdline=; apks=; }
. ./iso/mkimg.desktop.sh
profile_desktop
printf '%s' "$iso_opts"
'''
        return shlex.split(subprocess.check_output(['sh'], input=script, text=True,
            cwd=ROOT, env={**os.environ, 'SOURCE_DATE_EPOCH': str(EPOCH), 'DESKTOP_VERSION': '2.0', 'RELEASE': '3.24.4'}))

    def test_profile_retains_native_options_and_sets_fixed_file_dates(self):
        options = self.options()
        self.assertEqual(options[:2], ['-iso-level', '3'])
        self.assertIn('--set_all_file_dates', options)
        self.assertEqual(options[options.index('--set_all_file_dates') + 1], '2026110700000000')

    @unittest.skipUnless(shutil.which('xorriso'), 'Optional native xorriso diagnostic')
    def test_different_staging_times_produce_equal_images_and_unchanged_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            images = []
            payload = b'fixed signed-payload stand-in\n'
            for index in range(2):
                stage = folder / str(index)
                stage.mkdir()
                (stage / 'payload').write_bytes(payload)
                for path in (stage / 'payload', stage):
                    os.utime(path, (EPOCH + 3600 * index, EPOCH + 3600 * index))
                image = folder / f'{index}.iso'
                args = ['xorriso', '-as', 'mkisofs', '-quiet', '-rational-rock',
                        *self.options(), '-o', str(image), str(stage)]
                subprocess.run(args, check=True, capture_output=True,
                    env={**os.environ, 'SOURCE_DATE_EPOCH': str(EPOCH)})
                images.append(image.read_bytes())
                extracted = folder / f'extracted-{index}'
                subprocess.run(['xorriso', '-osirrox', 'on', '-indev', str(image),
                    '-extract', '/payload', str(extracted)], check=True, capture_output=True)
                self.assertEqual(extracted.read_bytes(), payload)
                self.assertEqual((stage / 'payload').read_bytes(), payload)
            self.assertEqual(hashlib.sha256(images[0]).digest(), hashlib.sha256(images[1]).digest())
