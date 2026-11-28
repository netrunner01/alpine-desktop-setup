"""One project version: the VERSION line in bootstrap.py. Everything else must agree with it."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINE = re.compile(r"^VERSION = '([0-9]+(?:\.[0-9]+){1,2})'  # PROJECT_VERSION$", re.MULTILINE)


def version():
    return LINE.search((ROOT / 'bootstrap.py').read_text(encoding='utf-8')).group(1)


class VersionTests(unittest.TestCase):
    def test_entry_file_carries_exactly_one_version_line(self):
        self.assertEqual(len(LINE.findall((ROOT / 'bootstrap.py').read_text(encoding='utf-8'))), 1)

    def test_changelog_starts_with_this_version(self):
        headings = re.findall(r'^## (\S+)$', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'), re.MULTILINE)
        self.assertEqual(headings[0], version())

    def test_readmes_and_medium_instructions_name_this_version(self):
        for name in ('README.md', 'public/README.md'):
            path = ROOT / name
            if path.exists():  # the generated repository has one README
                self.assertEqual(path.read_text(encoding='utf-8').splitlines()[0], '# Alpine Desktop Setup ' + version(), name)
        self.assertTrue((ROOT / 'iso/README.txt').read_text(encoding='utf-8').startswith('Alpine Desktop Setup ' + version() + ' for Alpine'))

    def test_build_scripts_read_the_version_from_the_signed_entry_file(self):
        for name in ('build/make-iso.sh',):
            script = (ROOT / name).read_text(encoding='utf-8')
            self.assertIn('# PROJECT_VERSION', script)
            self.assertLess(script.index('export DESKTOP_VERSION'), script.index('mkimage.sh" --tag'))


if __name__ == '__main__':
    unittest.main()
