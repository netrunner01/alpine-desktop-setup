"""Installation front-end logic: choices, disk offers and generated text. Nothing is run."""
import importlib.util
import os
import subprocess
import unittest
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('installer', ROOT / 'iso/installer.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

GOOD = dict(profile='openbox', disk='/dev/sda', erase_confirmation='/dev/sda', hostname='old-laptop',
            username='arthur', password='correct horse', timezone='Europe/London', keymap='gb', interface='eth0')
SECRET = 'correct horse'


class DiscTests(unittest.TestCase):
    def test_live_device_manager_restored_even_if_modules_busy(self):
        from unittest.mock import Mock
        for busy in (False, True):
            ok = subprocess.CompletedProcess([], 0)
            run = Mock(side_effect=[ok, ok, OSError('busy') if busy else ok, ok])
            if busy:
                with self.assertRaises(OSError):
                    installer.release_modules(run, self.fail)
            else:
                installer.release_modules(run, self.fail)
            self.assertEqual([c.args[0] for c in run.call_args_list], [
                ['rc-service', '--nodeps', 'udev', 'status'],
                ['rc-service', '--nodeps', 'udev', 'stop'],
                ['rc-service', '--nodeps', 'modloop', 'stop'],
                ['rc-service', '--nodeps', 'udev', 'start']])

    def test_only_installer_optical_device(self):
        mounts = '/dev/sr1 /media/other iso9660 ro 0 0\n'
        for device in ('/dev/sr0', '/dev/sr12', '/dev/sdb1', '/dev/loop0', '/dev/sr0x'):
            with self.subTest(device=device):
                rows = mounts + device + ' /media/live iso9660 ro 0 0\n'
                expected = device if device in ('/dev/sr0', '/dev/sr12') else None
                self.assertEqual(installer.optical_source(rows, '/media/live'), expected)
                self.assertIsNone(installer.optical_source(rows + rows, '/media/live'))
        self.assertIsNone(installer.optical_source(mounts, '/media/live'))

    @unittest.skipIf(os.name == 'nt', 'Linux optical drive ioctl')
    def test_disc_eject_and_fallback(self):
        from unittest.mock import Mock, patch
        media = Path('/media/live/desktop')
        with patch.object(Path, 'read_text', return_value='/dev/sr2 /media/live iso9660 ro 0 0'), \
             patch.object(Path, 'glob', return_value=[]), patch('os.open', return_value=9) as opened, \
             patch('time.sleep'), patch('fcntl.ioctl') as ioctl, patch('os.close') as close:
            ioctl.side_effect = [0, 4, 0, 2]
            run = Mock()
            self.assertTrue(installer.eject_disc(media, Mock(), run))
            run.assert_called_once_with(['umount', '/media/live'], check=True, timeout=15)
            opened.assert_called_once_with('/dev/sr2', os.O_RDONLY | os.O_NONBLOCK)
            self.assertEqual([call.args for call in ioctl.call_args_list],
                             [(9, 0x5329, 0), (9, 0x5321, 1), (9, 0x5309), (9, 0x5326, 0x7fffffff)])
            close.assert_called_once_with(9)
            ioctl.side_effect = [0, 4, 2]
            self.assertFalse(installer.eject_disc(media, Mock(), run))
            ioctl.side_effect = [0, 4, 0, 4]
            self.assertFalse(installer.eject_disc(media, Mock(), run))
            ioctl.side_effect = OSError('locked')
            self.assertFalse(installer.eject_disc(media, Mock(), run))
            self.assertEqual(close.call_count, 4)
            run.side_effect = subprocess.TimeoutExpired('umount', 15)
            self.assertFalse(installer.eject_disc(media, Mock(), run))
            self.assertEqual(opened.call_count, 4)


def disk(name, size_gib, children=(), **extra):
    return dict(dict(name=name, size=size_gib * 1024 ** 3, type='disk', fstype=None, mountpoint=None, ro=False,
                     model='Test Disk', tran='sata', children=list(children)), **extra)


def part(name, fstype, size_gib=1, mountpoint=None):
    return dict(name=name, size=size_gib * 1024 ** 3, type='part', fstype=fstype, mountpoint=mountpoint)


def contrast(first, second):
    """WCAG contrast ratio of two '#rrggbb' colors; 4.5 is the usual minimum for text."""
    def luminance(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class PageMarginTests(unittest.TestCase):
    def test_the_page_is_centered_on_ordinary_and_large_displays(self):
        self.assertEqual(installer.page_margins(1280, 800), (210, 50))
        self.assertEqual(installer.page_margins(1920, 1080), (530, 190))
        self.assertEqual(installer.page_margins(3840, 2160), (1490, 730))

    def test_a_small_display_still_keeps_text_and_buttons_off_the_edge(self):
        for width, height in ((800, 600), (1024, 768), (1366, 768), (640, 480)):
            beside, above = installer.page_margins(width, height)
            self.assertGreaterEqual(beside, width // 20)
            self.assertGreaterEqual(above, height // 20)
            self.assertGreater(width - 2 * beside, width // 2)
            self.assertGreater(height - 2 * above, height // 2)


class BuildLabelTests(unittest.TestCase):
    def label(self, text):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            if text is not None:
                (Path(folder) / 'bootstrap.py').write_text(text)
            return installer.build_identity(Path(folder))

    def test_label_is_read_from_the_signed_entry_file_on_the_medium(self):
        self.assertEqual(self.label("X = 1\nIDENTITY = 'UNOFFICIAL'  # RELEASE_IDENTITY\n"), 'UNOFFICIAL')
        self.assertEqual(self.label("IDENTITY = 'TEST_ONLY'  # RELEASE_IDENTITY\n"), 'TEST_ONLY')
        self.assertEqual(self.label("IDENTITY = 'PRODUCTION'  # RELEASE_IDENTITY\n"), 'PRODUCTION')

    def test_version_is_read_from_the_same_signed_entry_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(installer.build_version(Path(folder)), '')
            (Path(folder) / 'bootstrap.py').write_text("IDENTITY = 'PRODUCTION'  # RELEASE_IDENTITY\nVERSION = '2.0'  # PROJECT_VERSION\n")
            self.assertEqual(installer.build_version(Path(folder)), '2.0')
            (Path(folder) / 'bootstrap.py').write_text("VERSION = 'two'  # PROJECT_VERSION\n")
            self.assertEqual(installer.build_version(Path(folder)), '')
        self.assertRegex(installer.build_version(ROOT), r'^[0-9]+\.[0-9]+(\.[0-9]+)?$')

    def test_missing_or_unknown_label_is_shown_as_a_test_build(self):
        self.assertEqual(self.label(None), 'TEST_ONLY')
        self.assertEqual(self.label("IDENTITY = 'OFFICIAL'  # RELEASE_IDENTITY\n"), 'TEST_ONLY')
        self.assertEqual(self.label("IDENTITY = 'UNPROVISIONED'  # RELEASE_IDENTITY\n"), 'TEST_ONLY')

    def test_only_a_published_release_is_shown_without_a_note(self):
        self.assertEqual(sorted(installer.BUILD_NOTES), ['PRODUCTION', 'TEST_ONLY', 'UNOFFICIAL'])
        self.assertEqual(installer.BUILD_NOTES['PRODUCTION'], '')
        for label in ('TEST_ONLY', 'UNOFFICIAL'):
            self.assertIn('not a published release', installer.BUILD_NOTES[label])


class ThemeTests(unittest.TestCase):
    def test_dark_is_the_default_and_both_looks_define_the_same_colors(self):
        self.assertEqual(installer.DEFAULT_THEME, 'dark')
        self.assertEqual(sorted(installer.THEMES), ['dark', 'light'])
        self.assertEqual(set(installer.THEMES['dark']), set(installer.THEMES['light']))

    def test_text_and_warnings_are_readable_in_both_looks(self):
        # The erase warning is an "error" color; it must not fade into the background.
        for name, c in installer.THEMES.items():
            for front, back in (('text', 'window'), ('text', 'field'), ('text', 'button'), ('text', 'active'),
                                ('error', 'window'), ('ok', 'window'), ('muted', 'window'),
                                ('select_text', 'select')):
                with self.subTest(theme=name, front=front, back=back):
                    self.assertGreaterEqual(contrast(c[front], c[back]), 4.5)
            self.assertGreaterEqual(contrast(c['disabled'], c['window']), 3)


class ChoiceTests(unittest.TestCase):
    def test_a_32_bit_medium_offers_only_lxqt_and_jwm(self):
        for machine in ('i686', 'i586'):
            self.assertEqual(installer.offered_profiles(machine), ('lxqt', 'jwm'))
        for machine in ('x86_64', 'AMD64'):
            self.assertEqual(installer.offered_profiles(machine), tuple(installer.PROFILES))
        self.assertIn(installer.offered_profiles()[0], installer.PROFILES)

    def test_the_desktop_page_lists_both_32_bit_desktops(self):
        note = installer.desktop_note(installer.offered_profiles('i686'))
        self.assertEqual(note, 'This is the 32-bit edition. Choose LXQt or JWM Ultralight.')
        for absent in ('XFCE', 'Openbox', 'choose one'):
            self.assertNotIn(absent, note)
        self.assertIn('You can only choose one here.', installer.desktop_note(installer.offered_profiles('x86_64')))

    def test_complete_choices_are_accepted_and_root_defaults_to_the_user_password(self):
        clean = installer.check_config(GOOD)
        self.assertEqual(clean['root_password'], SECRET)
        self.assertEqual(installer.check_config(dict(GOOD, root_password='another one'))['root_password'], 'another one')

    def test_checked_choices_can_be_checked_again(self):
        # Regression: the screens hand install() an already-checked copy, and
        # install() checks again. The copy used to lose the typed confirmation.
        clean = installer.check_config(GOOD)
        self.assertEqual(installer.check_config(clean), clean)

    def test_disk_is_only_erased_after_its_exact_name_is_typed(self):
        for typed in ('', 'yes', 'sda', '/dev/sdb', '/dev/sda ', None):
            with self.subTest(typed=typed), self.assertRaises(installer.Refused):
                installer.check_config(dict(GOOD, erase_confirmation=typed))

    def test_unsafe_or_invalid_choices_are_refused(self):
        bad = [dict(profile='gnome'), dict(disk='/dev/sda1; rm -rf /', erase_confirmation='/dev/sda1; rm -rf /'),
               dict(disk='sda', erase_confirmation='sda'), dict(username='Root'), dict(username='root'),
               dict(username='a b'), dict(username='-x'), dict(password='short'), dict(password='has\nnewline'),
               dict(hostname='-bad'), dict(hostname='has space'), dict(timezone='../../etc/passwd'),
               dict(keymap='us; reboot'), dict(interface='lo'), dict(interface='eth0 -x')]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(installer.Refused):
                installer.check_config(dict(GOOD, **change))

    def test_refusals_explain_themselves_in_plain_words(self):
        with self.assertRaises(installer.Refused) as caught:
            installer.check_config(dict(GOOD, erase_confirmation='yes'))
        self.assertIn('type exactly /dev/sda', str(caught.exception))


class DiskTests(unittest.TestCase):
    def report(self):
        return {'blockdevices': [
            disk('sda', 120, [part('sda1', 'vfat'), part('sda2', 'ntfs', 100)]),
            disk('sdb', 32),
            disk('sdc', 4),
            disk('sdd', 64, [part('sdd1', 'ext4', 60, mountpoint='/mnt')]),
            disk('sde', 16, ro=True),
            disk('sr0', 1, type='rom'),
            disk('sdf', 8, [part('sdf1', 'iso9660')]),
        ]}

    def test_only_safe_whole_disks_are_offered_with_reasons_for_the_rest(self):
        offered, excluded = installer.offered_disks(self.report(), boot_devices={'sdf', 'sdf1'})
        self.assertEqual([d['path'] for d in offered], ['/dev/sda', '/dev/sdb'])
        reasons = {d['path']: d['reason'] for d in excluded}
        self.assertEqual(reasons, {'/dev/sdc': 'smaller than 8 GiB', '/dev/sdd': 'in use by the running system',
                                   '/dev/sde': 'read-only', '/dev/sdf': 'this is the installation medium'})

    def test_existing_systems_are_named_before_the_person_confirms(self):
        offered, _ = installer.offered_disks(self.report(), boot_devices={'sdf'})
        self.assertEqual(offered[0]['contents'], 'Contains Windows or Windows data')
        self.assertEqual(offered[1]['contents'], 'No recognizable data')
        self.assertIn('Linux', installer.describe_contents(['ext4', 'swap']))
        self.assertIn('encrypted', installer.describe_contents(['crypto_LUKS']))
        self.assertIn('unrecognized', installer.describe_contents(['something-new']))

    def test_installed_root_is_the_largest_ext4_partition_of_the_chosen_disk(self):
        after = {'blockdevices': [disk('sda', 32, [part('sda1', 'vfat'), part('sda2', 'swap', 4), part('sda3', 'ext4', 27)]),
                                  disk('sdb', 64, [part('sdb1', 'ext4', 60)])]}
        self.assertEqual(installer.root_partition(after, '/dev/sda'), '/dev/sda3')
        with self.assertRaises(installer.Refused):
            installer.root_partition({'blockdevices': [disk('sda', 32)]}, '/dev/sda')


class GeneratedTextTests(unittest.TestCase):
    def setUp(self):
        self.config = installer.check_config(GOOD)

    def test_answer_file_drives_the_native_installer_and_holds_no_password(self):
        text = installer.answer_file(self.config)
        self.assertNotIn(SECRET, text)
        for expected in ('DISKOPTS="-m sys /dev/sda"', 'USEROPTS="-a arthur"', 'HOSTNAMEOPTS=old-laptop',
                         'v3.24/main', 'v3.24/community', 'iface eth0 inet dhcp', 'KEYMAPOPTS="gb gb"'):
            self.assertIn(expected, text)
        for forbidden in ('edge', 'testing', 'http://', '--allow-untrusted'):
            self.assertNotIn(forbidden, text)

    def test_only_alpines_installer_erases_and_only_the_confirmed_disk(self):
        plan = installer.steps(self.config, PurePosixPath('/media/cdrom/desktop'), '/dev/sda3')
        self.assertEqual(plan[0][1][:2], ['setup-alpine', '-e'])
        self.assertEqual(plan[0][2], {'ERASE_DISKS': '/dev/sda'})
        self.assertTrue(all(not extra for _, _, extra, _ in plan[1:]))
        source = (ROOT / 'iso/installer.py').read_text()
        for forbidden in ('mkfs', 'parted', 'fdisk', 'sfdisk', 'wipefs', "'dd'", 'grub-install', 'setup-disk -', 'mkswap', 'cryptsetup'):
            self.assertNotIn(forbidden, source.replace('"setup-disk"', ''))

    def test_live_medium_start_entry_is_removed_from_the_installed_disk(self):
        # Observed 2026-11-17: Alpine's installer copied the entry that starts
        # this installer onto the installed disk, where it failed at every start.
        plan = installer.steps(self.config, PurePosixPath('/media/cdrom/desktop'), '/dev/sda3')
        removals = [command for _, command, _, _ in plan if command[0] == 'rm']
        self.assertEqual(removals, [['rm', '-f', '/mnt/etc/local.d/alpine-desktop-installer.start']])
        labels = [label for label, _, _, _ in plan]
        self.assertLess(labels.index('Opening the installed system'), labels.index('Removing the live medium start entry'))
        self.assertLess(labels.index('Removing the live medium start entry'), labels.index('Closing the installed system'))
        # Text installations never run that step, so the entry also guards itself.
        overlay = (ROOT / 'iso/genapkovl-desktop.sh').read_text()
        self.assertIn("'[ -x /usr/local/bin/alpine-desktop-live ] || exit 0'", overlay)
        self.assertIn('etc/local.d/alpine-desktop-installer.start', overlay)

    def test_passwords_travel_only_on_standard_input(self):
        plan = installer.steps(self.config, PurePosixPath('/media/cdrom/desktop'), '/dev/sda3')
        with_secret = [(label, command) for label, command, extra, stdin in plan
                       if SECRET in ' '.join(command) or SECRET in json_text(extra)]
        self.assertEqual(with_secret, [])
        stdin = [stdin for _, command, _, stdin in plan if 'chpasswd' in command]
        self.assertEqual(stdin, ['root:correct horse\narthur:correct horse\n'])

    def test_setup_files_come_from_the_signed_medium_without_network(self):
        plan = installer.steps(self.config, PurePosixPath('/media/cdrom/desktop'), '/dev/sda3')
        apk = next(command for _, command, _, _ in plan if command[0] == 'apk')
        self.assertIn('--no-network', apk)
        self.assertIn('/media/cdrom/apks', apk)
        self.assertNotIn('--allow-untrusted', apk)
        self.assertTrue(any(command[-1].endswith('install-local.py') for _, command, _, _ in plan))

    def test_first_start_step_runs_the_documented_command_once(self):
        for profile in installer.PROFILES:
            script = installer.firstboot_script(profile, 'eth0')
            self.assertIn('sh /opt/alpine-desktop/desktop-media.sh offline "$PROFILE" configure "$INTERFACE"', script)
            self.assertIn('PROFILE=' + profile, script)
            for forbidden in ('--allow-untrusted', 'curl ', 'wget '):
                self.assertNotIn(forbidden, script)
            # It restarts and removes itself only after success (status 42).
            before, after = script.split('\nif [ "$code" = 42 ]; then')
            success, failure = after.split('\nelif [ "$code" = stopped ]; then\n', 1)
            # Setup also ends with 42 when it stops early, so 42 counts as
            # success only with setup's own closing line in this run's output.
            self.assertIn('if [ "$code" = 42 ] && ! grep -q \'system setup finished. Nothing failed.\' "$LOG.last"; then\n    code=stopped\nfi', before)
            self.assertIn('} > "$LOG.last" 2>&1\ncat "$LOG.last" >> "$LOG"\n', before)
            self.assertIn('Setup stopped before it finished', failure)
            self.assertIn('rm -f "$SELF"', success)
            self.assertIn('reboot', success)
            self.assertNotIn('reboot', failure)
            self.assertNotIn('rm ', failure)
            # Network controls are switched on only after setup succeeded,
            # through the guarded command, on this computer's own
            # screen, and a refusal never stops the restart.
            switch = 'if sh "$ACTIVATE" activate "$INTERFACE" < /dev/tty1 >> "$LOG" 2>&1; then network=on; fi'
            self.assertIn(switch, success)
            self.assertEqual(script.count(' activate '), 1)
            self.assertNotIn(' activate ', before + failure)
            self.assertIn('ACTIVATE=/usr/local/lib/alpine-desktop/network.sh\n', before)
            self.assertLess(success.index(switch), success.index('reboot'))
            # NetworkManager cannot start during startup unless the message bus
            # is started first (observed rollback, 2026-11-16).
            bus = 'rc-service dbus start >> "$LOG" 2>&1\n'
            self.assertIn(bus, success)
            self.assertLess(success.index(bus), success.index(switch))
            if os.name != 'nt':
                subprocess.run(['sh', '-n'], input=script, text=True, check=True)
        self.assertIn('setup-desktop "$PROFILE"', installer.firstboot_script('xfce', 'eth0'))
        for profile in ('openbox', 'jwm'):
            self.assertIn('NATIVE=\n', installer.firstboot_script(profile, 'eth0'))
        with self.assertRaises(installer.Refused):
            installer.firstboot_script('openbox', 'eth0; reboot')

    def test_log_shows_messages_not_progress_bars(self):
        raw = ('\x1b7\x1b[0K 86% ████\x1b8\x1b[0K\x1b7 100% █████\x1b8\x1b[0K'
               '* creating /boot/initramfs-lts\n   \nInstallation is complete. Please reboot.\r\n 42% ####\nOK: 508.4 MiB in 192 packages\n')
        self.assertEqual(installer.readable_lines(raw),
                         ['* creating /boot/initramfs-lts', 'Installation is complete. Please reboot.', 'OK: 508.4 MiB in 192 packages'])
        self.assertEqual(installer.readable_lines(None), [])

    def test_install_refuses_before_running_anything_when_choices_are_bad(self):
        ran = []
        with self.assertRaises(installer.Refused):
            installer.install(dict(GOOD, erase_confirmation='no'), log=lambda line: None, run=lambda *a, **k: ran.append(a))
        self.assertEqual(ran, [])


def json_text(value):
    import json
    return json.dumps(value)




class PointerTests(unittest.TestCase):
    """Seen on the live medium: the pointer was the bare X shape."""
    class Window:
        def __init__(self): self.options = {}
        def configure(self, **options): self.options.update(options)

    def test_window_and_background_get_the_arrow_pointer(self):
        calls, window = [], self.Window()
        installer.normal_pointer(window, run=lambda command, **options: calls.append(command))
        self.assertEqual(window.options, {'cursor': 'left_ptr'})
        self.assertEqual(calls, [['xsetroot', '-cursor_name', 'left_ptr']])

    def test_missing_background_tool_does_not_stop_the_installer(self):
        def absent(command, **options): raise FileNotFoundError(command[0])
        window = self.Window()
        installer.normal_pointer(window, run=absent)
        self.assertEqual(window.options, {'cursor': 'left_ptr'})

    def test_the_screens_set_the_pointer_and_the_medium_carries_the_tool(self):
        self.assertIn('normal_pointer(root)', (ROOT / 'iso/installer.py').read_text())
        for name in ('iso/genapkovl-desktop.sh', 'iso/mkimg.desktop.sh'):
            self.assertIn(' xsetroot ', (ROOT / name).read_text())


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class DisplayDeviceTests(unittest.TestCase):
    """Observed 2026-11-18: the display device existed but its file under /dev/dri was gone."""

    def restore(self, cards, present=()):
        import tempfile
        source = (ROOT / 'iso/live-start.sh').read_text()
        function = source[source.index('restore_display_nodes() {'):source.index('# Alpine\'s installer re-enters')]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'drm').mkdir()
            (base / 'dri').mkdir()
            for name, dev in cards.items():
                (base / 'drm' / name).mkdir()
                if dev is not None:
                    (base / 'drm' / name / 'dev').write_text(dev + '\n')
            for name in present:
                (base / 'dri' / name).write_text('already here\n')
            function = function.replace('/sys/class/drm', str(base / 'drm')).replace('/dev/dri', str(base / 'dri'))
            script = ('LOG=' + str(base / 'log') + '\nmknod() { echo "$2 $3 $4" > "$1"; }\nchgrp() { :; }\n' + function +
                      '\nrestore_display_nodes\n')
            done = subprocess.run(['sh'], input=script, text=True, capture_output=True, timeout=10)
            self.assertEqual(done.returncode, 0, done.stderr)
            files = {path.name: path.read_text() for path in (base / 'dri').iterdir()}
            log = (base / 'log').read_text() if (base / 'log').exists() else ''
            return files, log

    def test_a_missing_device_file_is_put_back_from_the_kernels_information(self):
        files, log = self.restore({'card0': '226:0', 'card0-Virtual-1': None})
        self.assertEqual(files, {'card0': 'c 226 0\n'})
        self.assertIn('put back the missing', log)

    def test_an_existing_device_file_is_left_alone(self):
        files, log = self.restore({'card0': '226:0'}, present=('card0',))
        self.assertEqual(files, {'card0': 'already here\n'})
        self.assertEqual(log, '')

    def test_nothing_is_created_without_a_display_device_or_from_odd_values(self):
        self.assertEqual(self.restore({})[0], {})
        self.assertEqual(self.restore({'card0': '226:0; reboot', 'card1': ''})[0], {})

    def test_it_runs_before_every_attempt_to_start_the_display(self):
        source = (ROOT / 'iso/live-start.sh').read_text()
        loop = source[source.index('while :; do'):source.index('xinit /usr/bin/python3')]
        self.assertIn('restore_display_nodes\n', loop)


if __name__ == '__main__':
    unittest.main()
