"""The module that installs Software and updates: only its own three files, never someone's edits."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class SoftwareModuleTests(unittest.TestCase):
    def fixture(self, body, uid='0', apk='exit 0'):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / 'modules').mkdir()
            (base / 'bin').mkdir()
            for name in ('software.py', 'software-helper.sh'):
                (base / 'modules' / name).write_bytes((ROOT / 'modules' / name).read_bytes())
            source = (ROOT / 'modules/software.sh').read_text().split('# Dispatch')[0]
            for original, target in (('/usr/local/bin', 'local-bin'), ('/usr/local/libexec', 'libexec'),
                                     ('/usr/share/applications', 'applications'), ('/etc/alpine-release', 'release')):
                source = source.replace(original, str(base / target))
            (base / 'release').write_text('3.24.4\n')
            for name, text in (('apk', 'echo "$*" >> "$HOME/apk-calls"\n' + apk), ('id', 'echo ' + uid), ('timeout', 'shift; exec "$@"')):
                path = base / 'bin' / name
                path.write_text('#!/bin/sh\n' + text + '\n')
                path.chmod(0o755)
            script = source + '\nDIR="{}"\n'.format(base / 'modules') + body
            env = {**os.environ, 'HOME': temp, 'PATH': str(base / 'bin') + ':' + os.environ['PATH']}
            env.pop('XDG_CONFIG_HOME', None)
            return subprocess.run(['sh'], input=script, text=True, capture_output=True, env=env, timeout=10)

    def test_configure_installs_program_helper_and_menu_entry(self):
        p = self.fixture('configure || exit; cd "$HOME"; cmp local-bin/alpine-desktop-software "$DIR/software.py" && '
                         'cmp libexec/alpine-desktop-software-helper "$DIR/software-helper.sh" && '
                         'test -x local-bin/alpine-desktop-software && test -x libexec/alpine-desktop-software-helper && '
                         'test "$(stat -c %a libexec/alpine-desktop-software-helper)" = 755 && '
                         'cat applications/alpine-desktop-software.desktop')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('Name=Software and updates', p.stdout)
        self.assertIn('/local-bin/alpine-desktop-software', p.stdout)
        # Seen: with "PackageManager" added, LXQt left the entry
        # out of System Tools and showed it under Other.
        self.assertIn('Categories=System;\n', p.stdout)
        self.assertNotIn('PackageManager', p.stdout)

    def test_folders_stay_reachable_when_setup_runs_with_a_private_mask(self):
        # Regression: the delivery runner uses umask 077, which made the helper's
        # new folder unreadable, so no user could start it.
        p = self.fixture('umask 077; configure || exit; test "$(stat -c %a "$HOME/libexec")" = 755 && '
                         'test "$(stat -c %a "$HOME/applications")" = 755 && test "$(stat -c %a "$HOME/libexec/alpine-desktop-software-helper")" = 755 && '
                         'test "$(stat -c %a "$HOME/applications/alpine-desktop-software.desktop")" = 644')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_repeat_changes_nothing_and_missing_packages_are_added(self):
        p = self.fixture('configure || exit; before=$(ls -l --time-style=full-iso "$HOME/local-bin" "$HOME/libexec" "$HOME/applications"); '
                         'configure || exit; after=$(ls -l --time-style=full-iso "$HOME/local-bin" "$HOME/libexec" "$HOME/applications"); '
                         'test "$before" = "$after" && cat "$HOME/apk-calls"',
                         apk='case "$1" in info) exit 1;; esac; exit 0')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for package in ('add python3', 'add python3-tkinter', 'add polkit', 'add nano'):
            self.assertIn(package, p.stdout)
        self.assertNotIn('--allow-untrusted', p.stdout)

    def test_someone_elses_file_is_not_replaced(self):
        p = self.fixture('mkdir -p "$HOME/libexec"; echo mine > "$HOME/libexec/alpine-desktop-software-helper"; (configure); code=$?; '
                         'grep -qx mine "$HOME/libexec/alpine-desktop-software-helper" && exit "$code"')
        self.assertEqual(p.returncode, 42, p.stdout + p.stderr)
        self.assertIn('custom', p.stdout)

    def test_own_earlier_version_is_updated_but_an_edited_one_is_kept(self):
        earlier = ('mkdir -p "$HOME/local-bin"; echo old-version > "$HOME/local-bin/alpine-desktop-software"; '
                   'sha256sum < "$HOME/local-bin/alpine-desktop-software" > "$HOME/local-bin/alpine-desktop-software.alpine-desktop-sha256"; ')
        p = self.fixture(earlier + 'configure || exit; cmp "$HOME/local-bin/alpine-desktop-software" "$DIR/software.py"')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = self.fixture(earlier + 'echo edited >> "$HOME/local-bin/alpine-desktop-software"; (configure); code=$?; '
                         'grep -qx edited "$HOME/local-bin/alpine-desktop-software" && exit "$code"')
        self.assertEqual(p.returncode, 42, p.stdout + p.stderr)

    def test_symlinks_are_not_followed(self):
        p = self.fixture('mkdir -p "$HOME/local-bin"; echo keep > "$HOME/elsewhere"; ln -s "$HOME/elsewhere" "$HOME/local-bin/alpine-desktop-software"; '
                         '(configure); code=$?; grep -qx keep "$HOME/elsewhere" && exit "$code"')
        self.assertEqual(p.returncode, 42, p.stdout + p.stderr)

    def test_failures_stop_before_installing_anything(self):
        p = self.fixture('configure; code=$?; test ! -e "$HOME/local-bin" && exit "$code"', uid='1000')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        p = self.fixture('configure; code=$?; test ! -e "$HOME/local-bin" && exit "$code"',
                         apk='case "$1" in info) exit 1;; add) exit 9;; esac')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn('could not install python3', p.stdout)

    def test_no_authorization_rule_or_group_change_is_made(self):
        text = (ROOT / 'modules/software.sh').read_text()
        for forbidden in ('rules.d', 'polkit-1/actions', 'addgroup', 'adduser', 'NOPASSWD', 'doas.d', 'chmod u+s', 'chmod 4'):
            self.assertNotIn(forbidden, text)

    def test_both_entry_points_install_it_and_the_openbox_menu_lists_it(self):
        self.assertIn('run_module software configure', (ROOT / 'setup-xfce.sh').read_text())
        self.assertIn('module software configure', (ROOT / 'modules/desktop.sh').read_text())
        self.assertIn('<command>alpine-desktop-software</command>', (ROOT / 'modules/openbox-menu.xml').read_text())


if __name__ == '__main__':
    unittest.main()
