import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from build.upstream import MANIFEST, main, pinned_scripts

GOOD = b'#!/bin/sh\necho stand-in for an Alpine script\n'


class PinnedScriptTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name)
        entries = [dict(path='branch.json', url='https://example.invalid/branch', sha256='0' * 64)]
        for name in ('mkimage.sh', 'mkimg.base.sh'):
            entries.append(dict(path='scripts/' + name, url='https://example.invalid/' + name,
                                sha256=hashlib.sha256(GOOD).hexdigest()))
        (self.source / 'manifest.json').write_text(json.dumps(dict(sources=entries)))
        self.requested = []

    def download(self, url, content=GOOD):
        self.requested.append(url)
        return content

    def place(self, name, content=GOOD):
        (self.source / 'scripts').mkdir(exist_ok=True)
        (self.source / 'scripts' / name).write_bytes(content)

    def test_present_matching_files_are_returned_without_any_download(self):
        self.place('mkimage.sh')
        self.place('mkimg.base.sh')
        scripts = pinned_scripts(self.source, fetch=True, download=self.download)
        self.assertEqual(scripts, {'mkimage.sh': GOOD, 'mkimg.base.sh': GOOD})
        self.assertEqual(self.requested, [])

    def test_a_changed_file_is_refused_and_left_alone(self):
        self.place('mkimage.sh', b'edited')
        with self.assertRaises(ValueError):
            pinned_scripts(self.source, fetch=True, download=self.download)
        self.assertEqual((self.source / 'scripts/mkimage.sh').read_bytes(), b'edited')
        self.assertEqual(self.requested, [])

    def test_a_missing_file_names_the_command_and_downloads_nothing_by_itself(self):
        with self.assertRaises(FileNotFoundError) as caught:
            pinned_scripts(self.source, download=self.download)
        self.assertIn('build.upstream fetch', str(caught.exception))
        self.assertEqual(self.requested, [])

    def test_fetch_downloads_only_what_is_missing_from_the_pinned_address(self):
        self.place('mkimage.sh')
        scripts = pinned_scripts(self.source, fetch=True, download=self.download)
        self.assertEqual(self.requested, ['https://example.invalid/mkimg.base.sh'])
        self.assertEqual((self.source / 'scripts/mkimg.base.sh').read_bytes(), GOOD)
        self.assertEqual(sorted(scripts), ['mkimage.sh', 'mkimg.base.sh'])

    def test_a_download_with_the_wrong_hash_is_refused_and_not_written(self):
        with self.assertRaises(ValueError):
            pinned_scripts(self.source, fetch=True, download=lambda url: b'something else')
        self.assertFalse((self.source / 'scripts').exists())

    def test_unknown_argument_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as caught:
            main(['delete', 'x'])
        self.assertEqual(caught.exception.code, 2)

    def test_the_tracked_list_pins_four_scripts_to_one_commit(self):
        listed = json.loads(MANIFEST.read_text())
        self.assertEqual(sorted(Path(entry['path']).name for entry in listed['sources']),
                         ['mkimage-yaml.sh', 'mkimage.sh', 'mkimg.base.sh', 'mkimg.standard.sh'])
        for entry in listed['sources']:
            self.assertIn('/alpinelinux/aports/' + listed['aports_revision'] + '/', entry['url'])
            self.assertRegex(entry['sha256'], '^[0-9a-f]{64}$')

    def test_fetch_command_fills_a_folder_from_the_tracked_list(self):
        from unittest.mock import patch
        listed = json.loads(MANIFEST.read_text())
        target = self.source / 'fresh'
        with patch('build.upstream.pinned_scripts', return_value={'mkimage.sh': b''}) as reader:
            main(['fetch', str(target)])
        self.assertEqual(reader.call_args.args, (target,))
        self.assertEqual(reader.call_args.kwargs, dict(fetch=True, manifest=MANIFEST))
        self.assertEqual(len(listed['sources']), 4)


if __name__ == '__main__':
    unittest.main()
