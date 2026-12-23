"""Software and updates: decisions, the privileged helper and the window. No real apk, no real root."""
import importlib.util
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('software', ROOT / 'modules/software.py')
software = importlib.util.module_from_spec(spec)
spec.loader.exec_module(software)

try:
    import tkinter
    _probe = tkinter.Tk()
    _probe.destroy()
    HAVE_DISPLAY = True
except Exception:
    HAVE_DISPLAY = False

SEARCH = '''mousepad-0.7.0-r0 - Simple text editor for Xfce
mousepad-lang-0.7.0-r0 - Languages for package mousepad
mousepad-doc-0.7.0-r0 - Simple text editor for Xfce (documentation)
gtk+3.0-3.24.52-r0 - The GTK+ Toolkit (v3)
font-dejavu-2.37-r6 - Font family
not a result line
'''
UPGRADABLE = '''libheif-1.23.7-r0 x86_64 {libheif} (LGPL-3.0-or-later) [upgradable from: libheif-1.23.4-r0]
xorg-server-21.1.26-r0 x86_64 {xorg-server} (MIT) [upgradable from: xorg-server-21.1.25-r0]
busybox-1.37.0-r31 x86_64 {busybox} (GPL-2.0-only) [installed]
'''


class DecisionTests(unittest.TestCase):
    def test_only_fixed_helper_commands_are_built(self):
        self.assertEqual(software.helper_command('check'), ['pkexec', software.HELPER, 'check'])
        self.assertEqual(software.helper_command('add', ['mousepad']), ['pkexec', software.HELPER, 'add', 'mousepad'])
        for action, names in (('check', ['x']), ('add', []), ('add', ['--allow-untrusted']), ('add', ['a; reboot']),
                              ('del', ['../x']), ('add', ['Mousepad']), ('fetch', ['mousepad']), ('add', ['x'] * 21)):
            with self.subTest(action=action, names=names), self.assertRaises(software.Refused):
                software.helper_command(action, names)

    def test_search_results_show_applications_not_package_parts(self):
        found = software.parse_search(SEARCH)
        self.assertEqual([item['name'] for item in found], ['mousepad', 'gtk+3.0', 'font-dejavu'])
        self.assertEqual(found[0], dict(name='mousepad', version='0.7.0-r0', description='Simple text editor for Xfce'))

    def test_updates_are_read_from_apks_own_listing(self):
        self.assertEqual(software.parse_upgradable(UPGRADABLE),
                         [dict(name='libheif', old='1.23.4-r0', new='1.23.7-r0'),
                          dict(name='xorg-server', old='21.1.25-r0', new='21.1.26-r0')])

    def test_up_to_date_is_only_claimed_when_the_check_succeeded(self):
        # The GNOME Software flaw: "Up to Date" shown while the repository was unreachable.
        ok_none = 'fetch https://...\nOK: 28673 distinct packages available\n== UPDATES\n'
        self.assertEqual(software.describe_check(0, ok_none)[0], 'current')
        self.assertEqual(software.describe_check(0, ok_none + UPGRADABLE)[:2], ('available', '2 updates available.'))
        failed = 'ERROR: https://dl-cdn.alpinelinux.org/alpine/v3.24/main: network error\n'
        for code, output in ((1, failed), (1, ''), (0, failed), (2, 'REFUSED: ...')):
            state, message, updates = software.describe_check(code, output)
            self.assertEqual((state, updates), ('failed', []), (code, output))
            self.assertNotIn('up to date', message.lower())
        self.assertEqual(software.describe_check(126, '')[0], 'canceled')
        self.assertEqual(software.describe_check(127, '')[0], 'denied')
        # Regression: a helper that cannot be started was reported as 'password was not given'.
        broken = 'Error accessing /usr/local/libexec/alpine-desktop-software-helper: Permission denied'
        state, message, _ = software.describe_check(127, broken)
        self.assertEqual(state, 'failed')
        self.assertNotIn('password', message)
        self.assertEqual(software.describe_change('add', ['mousepad'], 127, broken)[0], 'failed')
        # Regression seen on XFCE and LXQt: a dismissed prompt arrives as 127 "Not authorized"
        # and was reported as a helper that could not be started.
        dismissed = 'Error executing command as another user: Not authorized\n\nThis incident has been reported.\n'
        state, message, _ = software.describe_check(127, dismissed)
        self.assertEqual(state, 'denied')
        self.assertIn('No changes made', message)
        self.assertEqual(software.describe_change('del', ['mousepad'], 127, dismissed)[0], 'denied')

    def test_changes_are_reported_honestly(self):
        self.assertEqual(software.describe_change('add', ['mousepad'], 0), ('done', 'Installed mousepad.'))
        self.assertEqual(software.describe_change('add', ['mousepad'], 1)[0], 'failed')
        self.assertEqual(software.describe_change('del', ['mousepad'], 126)[0], 'canceled')
        self.assertEqual(software.describe_change('upgrade', [], 127), ('denied', 'No changes made: administrator rights were not granted.'))

    def test_only_what_this_tool_installed_and_is_still_installed_can_be_removed(self):
        record = 'mousepad\ngimp\n--force\nalpine-base\n'
        self.assertEqual(software.removable(record, {'mousepad', 'alpine-base', 'busybox'}), ['mousepad', 'alpine-base'])
        self.assertEqual(software.removable('', {'busybox'}), [])

    def test_exact_package_wins_even_beyond_the_display_limit(self):
        from unittest.mock import patch
        rows = ['faenza-icon-theme-geany-1.0-r0 - Theme for Geany']
        rows.extend(f'other-{i}-1.0-r0 - Geany add-on' for i in range(205))
        rows.append('geany-2.1-r0 - Editor')
        with patch.object(software, 'run', return_value=(0, '\n'.join(rows))):
            result = software.search('geany')
            self.assertEqual(len(result), 200)
            self.assertEqual(result[0]['name'], 'geany')
            self.assertEqual(result[1]['name'], 'faenza-icon-theme-geany')
            self.assertEqual(software.search('editor')[0]['name'], 'faenza-icon-theme-geany')

    def test_search_asks_apk_for_descriptions(self):
        # Regression, seen in a guest: apk 3 prints names only for "search -d", so
        # every result was discarded and nothing could be installed.
        from unittest.mock import patch
        real_v = 'mousepad-0.7.0-r0 - Simple Text Editor for Xfce4\nmousepad-lang-0.7.0-r0 - Languages for package mousepad\n'
        with patch.object(software, 'run', return_value=(0, real_v)) as run:
            found = software.search('mousepad')
        self.assertEqual(run.call_args.args[0], ['apk', 'search', '-v', '-d', '--', 'mousepad'])
        self.assertEqual(found, [dict(name='mousepad', version='0.7.0-r0', description='Simple Text Editor for Xfce4')])
        # What "search -d" alone prints must not be mistaken for results.
        self.assertEqual(software.parse_search('mousepad-0.7.0-r0\nmousepad-lang-0.7.0-r0\n'), [])

    def test_reachability_is_judged_from_the_configured_repositories(self):
        text = '#comment\nhttps://dl-cdn.alpinelinux.org/alpine/v3.24/main\nhttps://dl-cdn.alpinelinux.org/alpine/v3.24/community\nhttps://mirror.example.org:8443/alpine/v3.24/main\n'
        self.assertEqual(software.repository_hosts(text), ['dl-cdn.alpinelinux.org', 'mirror.example.org'])
        tried = []

        def refuse(host):
            tried.append(host)
            raise OSError('unreachable')
        reason = software.unreachable(read=lambda: text, connect=refuse)
        self.assertEqual(tried, ['dl-cdn.alpinelinux.org', 'mirror.example.org'])
        self.assertIn('dl-cdn.alpinelinux.org', reason)
        self.assertIn('Nothing was changed', reason)
        # One reachable mirror is enough.
        self.assertIsNone(software.unreachable(read=lambda: text, connect=lambda host: None if host == 'mirror.example.org' else refuse(host)))
        self.assertIn('No HTTPS', software.unreachable(read=lambda: 'http://x/alpine/v3.24/main\n', connect=refuse))

    def test_search_term_is_validated_before_apk_sees_it(self):
        for term in ('', 'a', '--help', 'x; reboot', 'a' * 41):
            with self.subTest(term=term), self.assertRaises(software.Refused):
                software.search(term)


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class HelperTests(unittest.TestCase):
    def run_helper(self, *arguments, uid='0', repositories='https://dl-cdn.alpinelinux.org/alpine/v3.24/main\n', recorded='', apk='exit 0'):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / 'bin').mkdir()
            (base / 'repositories').write_text(repositories)
            (base / 'state').mkdir()
            if recorded:
                (base / 'state/software-installed').write_text(recorded)
            for name, body in (('apk', 'echo "$*" >> "{}/apk-calls"\n{}'.format(base, apk)), ('id', 'echo ' + uid)):
                path = base / 'bin' / name
                path.write_text('#!/bin/sh\n' + body + '\n')
                path.chmod(0o755)
            text = (ROOT / 'modules/software-helper.sh').read_text()
            text = text.replace('PATH=/usr/sbin:/usr/bin:/sbin:/bin', 'PATH={}/bin:/usr/bin:/bin'.format(base))
            text = text.replace('/etc/apk/repositories', str(base / 'repositories'))
            text = text.replace('/var/lib/alpine-desktop/software-installed', str(base / 'state/software-installed'))
            script = base / 'helper.sh'
            script.write_text(text)
            result = subprocess.run(['sh', str(script), *arguments], capture_output=True, text=True, timeout=10)
            calls = (base / 'apk-calls').read_text().splitlines() if (base / 'apk-calls').exists() else []
            record = (base / 'state/software-installed').read_text() if (base / 'state/software-installed').exists() else ''
            return result, calls, record

    def test_install_passes_only_names_to_apk_and_remembers_them(self):
        result, calls, record = self.run_helper('add', 'mousepad', 'gimp')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['add -- mousepad gimp'])
        self.assertEqual(record, 'mousepad\ngimp\n')

    def test_remove_is_limited_to_what_this_tool_installed(self):
        result, calls, record = self.run_helper('del', 'mousepad', recorded='mousepad\ngimp\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['del -- mousepad'])
        self.assertEqual(record, 'gimp\n')
        for target in ('alpine-base', 'busybox', 'openrc'):
            result, calls, record = self.run_helper('del', target, recorded='mousepad\n')
            self.assertEqual(result.returncode, 2, target)
            self.assertEqual(calls, [])
            self.assertIn('will not remove it', result.stderr)

    def test_check_and_upgrade_use_plain_apk_commands(self):
        result, calls, _ = self.run_helper('check')
        self.assertEqual((result.returncode, calls), (0, ['update', 'list --upgradable']))
        self.assertIn('== UPDATES', result.stdout)
        result, calls, _ = self.run_helper('upgrade')
        self.assertEqual((result.returncode, calls), (0, ['update', 'upgrade']))

    def test_failed_refresh_stops_before_upgrading_and_reports_failure(self):
        result, calls, _ = self.run_helper('upgrade', apk='exit 1')
        self.assertEqual((result.returncode, calls), (1, ['update']))
        result, calls, _ = self.run_helper('check', apk='exit 1')
        self.assertEqual(result.returncode, 1)
        self.assertNotIn('== UPDATES', result.stdout)

    def test_anything_else_is_refused_before_apk_runs(self):
        cases = [(('add', '--allow-untrusted'), {}), (('add', 'a;b'), {}), (('add', '../x'), {}), (('add',), {}),
                 (('del', 'x', '--purge'), {'recorded': 'x\n'}), (('fetch', 'x'), {}), ((), {}), (('check', 'x'), {}),
                 (('add', 'mousepad'), {'uid': '1000'}),
                 (('add', 'mousepad'), {'repositories': 'https://dl-cdn.alpinelinux.org/alpine/edge/main\n'}),
                 (('add', 'mousepad'), {'repositories': 'http://dl-cdn.alpinelinux.org/alpine/v3.24/main\n'}),
                 (('upgrade',), {'repositories': ''})]
        for arguments, options in cases:
            with self.subTest(arguments=arguments, options=options):
                result, calls, record = self.run_helper(*arguments, **options)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertEqual(calls, [])
                self.assertIn('REFUSED', result.stderr)

    def test_helper_never_weakens_verification(self):
        text = (ROOT / 'modules/software-helper.sh').read_text()
        for forbidden in ('--allow-untrusted', '--no-verify', '--force', 'edge', 'curl', 'wget', 'eval', '--repository'):
            self.assertNotIn(forbidden, text.replace('never edge', ''))


@unittest.skipUnless(HAVE_DISPLAY, 'Tk with a display is required')
class WindowTests(unittest.TestCase):
    def setUp(self):
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.commands = []
        self.reply = (0, 'OK\n== UPDATES\n' + UPGRADABLE)
        self.record = ''
        self.installed = {'busybox'}

        def run_command(command):
            self.commands.append(command)
            return self.reply

        self.offline_reason = None
        self.window = software.Window(self.root, run_command=run_command, do_search=lambda term: software.parse_search(SEARCH),
                                      get_installed=lambda: self.installed, get_record=lambda: self.record,
                                      offline=lambda: self.offline_reason)
        self.addCleanup(self.window.stop)

    def settle(self):
        deadline = time.monotonic() + 5
        self.root.update()
        while (self.window.busy or not self.window.queue.empty()) and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        for _ in range(12):
            self.root.update()
            time.sleep(0.02)
        self.assertFalse(self.window.busy)

    def test_check_lists_updates_then_install_runs_the_upgrade(self):
        self.assertEqual(str(self.window.upgrade_button['state']), 'disabled')
        self.window.check_button.invoke()
        self.settle()
        self.assertEqual(self.window.update_list.size(), 2)
        self.assertEqual(str(self.window.update_status['text']), '2 updates available.')
        self.assertEqual(str(self.window.upgrade_button['state']), 'normal')
        self.reply = (0, 'OK: 1661 MiB in 598 packages\n')
        self.window.upgrade_button.invoke()
        self.settle()
        self.assertEqual(self.commands, [['pkexec', software.HELPER, 'check'], ['pkexec', software.HELPER, 'upgrade']])
        self.assertEqual(self.window.update_list.size(), 0)
        self.assertIn('updates are installed', str(self.window.update_status['text']))

    def test_unreachable_repository_is_shown_as_a_failure(self):
        self.reply = (1, 'ERROR: https://dl-cdn.alpinelinux.org/alpine/v3.24/main: temporary error (try again later)\n')
        self.window.check_button.invoke()
        self.settle()
        status = str(self.window.update_status['text'])
        self.assertIn('Could not check for updates', status)
        self.assertNotIn('up to date', status.lower())
        self.assertIn('temporary error', self.window.log.get('1.0', 'end'))
        self.assertEqual(str(self.window.upgrade_button['state']), 'disabled')

    def test_no_password_is_asked_for_when_the_repository_cannot_be_reached(self):
        # Seen in a guest: with the network cut, the password prompt did not come
        # up and the window sat on "Checking..." until the network returned.
        self.offline_reason = 'The package repository (dl-cdn.alpinelinux.org) cannot be reached. Check the network connection and try again. Nothing was changed.'
        self.window.check_button.invoke()
        self.settle()
        self.assertEqual(self.commands, [])
        status = str(self.window.update_status['text'])
        self.assertIn('Could not check for updates', status)
        self.assertNotIn('up to date', status.lower())
        self.assertIn('cannot be reached', self.window.log.get('1.0', 'end'))
        self.assertEqual(self.window.last[0], 'failed')
        self.window.term.set('editor')
        self.window.find_button.invoke()
        self.settle()
        self.window.install_button.invoke()
        self.settle()
        self.assertEqual(self.commands, [])
        self.assertIn('Could not install mousepad', str(self.window.find_status['text']))

    def test_removing_does_not_need_the_repository(self):
        self.record, self.installed = 'mousepad', {'busybox', 'mousepad'}
        self.window.refresh_mine()
        self.offline_reason = 'offline'
        self.reply = (0, 'OK')
        self.window.remove_button.invoke()
        self.settle()
        self.assertEqual(self.commands, [['pkexec', software.HELPER, 'del', 'mousepad']])

    def test_cancelled_password_changes_nothing_and_says_so(self):
        self.reply = (126, '')
        self.window.check_button.invoke()
        self.settle()
        self.assertIn('No changes made', str(self.window.update_status['text']))

    def test_search_install_and_remove(self):
        self.window.term.set('editor')
        self.window.find_button.invoke()
        self.settle()
        self.assertEqual(self.window.result_list.size(), 3)
        self.assertEqual(self.window.result_list.curselection(), (0,))   # first result preselected
        self.reply = (0, '(1/1) Installing mousepad (0.7.0-r0)\nOK\n')
        self.record, self.installed = 'mousepad\n', {'busybox', 'mousepad'}
        self.window.install_button.invoke()
        self.settle()
        self.assertEqual(self.commands, [['pkexec', software.HELPER, 'add', 'mousepad']])
        self.assertEqual(str(self.window.find_status['text']), 'Installed mousepad.')
        self.assertEqual(self.window.mine_list.get(0, 'end'), ('mousepad',))
        self.assertEqual(self.window.mine_list.curselection(), (0,))
        self.record, self.installed = '', {'busybox'}
        self.window.remove_button.invoke()
        self.settle()
        self.assertEqual(self.commands[-1], ['pkexec', software.HELPER, 'del', 'mousepad'])
        self.assertEqual(self.window.mine_list.size(), 0)

    def test_keyboard_shortcuts_reach_every_action(self):
        self.window.shortcut_check()
        self.settle()
        self.assertEqual(self.commands[-1], ['pkexec', software.HELPER, 'check'])
        self.reply = (0, 'OK')
        self.window.shortcut_upgrade()
        self.settle()
        self.assertEqual(self.commands[-1], ['pkexec', software.HELPER, 'upgrade'])
        self.window.shortcut_search()
        self.window.term.set('editor')
        self.window.find_button.invoke()
        self.settle()
        self.record, self.installed = 'mousepad', {'busybox', 'mousepad'}
        self.window.shortcut_install()
        self.settle()
        self.assertEqual(self.commands[-1], ['pkexec', software.HELPER, 'add', 'mousepad'])
        self.window.shortcut_remove()
        self.settle()
        self.assertEqual(self.commands[-1], ['pkexec', software.HELPER, 'del', 'mousepad'])

    def test_last_outcome_is_noted_without_secrets(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ', {'XDG_RUNTIME_DIR': folder}):
            self.reply = (1, 'ERROR: network error')
            self.window.check_button.invoke()
            self.settle()
            note = (Path(folder) / 'alpine-desktop-software.last').read_text()
        self.assertTrue(note.startswith('failed|Could not check for updates'), note)

    def test_failed_install_is_reported_with_apks_message(self):
        self.window.term.set('editor')
        self.window.find_button.invoke()
        self.settle()
        self.window.result_list.selection_set(0)
        self.reply = (1, 'ERROR: unable to select packages:\n  mousepad (no such package)\n')
        self.window.install_button.invoke()
        self.settle()
        self.assertIn('Could not install mousepad', str(self.window.find_status['text']))
        self.assertIn('unable to select packages', self.window.log.get('1.0', 'end'))


if __name__ == '__main__':
    unittest.main()
