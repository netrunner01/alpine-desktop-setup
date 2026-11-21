"""Installer screens driven like a person would, with fake disks and no installation.

Skipped where Tk or a display is unavailable (the CI runner); it runs on a
developer machine. The decisions behind the screens are covered separately in
test_installer.py, which runs everywhere.
"""
import importlib.util
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('installer', ROOT / 'iso/installer.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

try:
    import tkinter
    _probe = tkinter.Tk()
    _probe.destroy()
    HAVE_DISPLAY = True
except Exception:  # no Tk, or no display
    HAVE_DISPLAY = False

DISKS = ([dict(path='/dev/sda', size=120 * 1024 ** 3, model='Old Disk', transport='sata', partitions=2,
               contents='Contains Windows or Windows data'),
          dict(path='/dev/sdb', size=32 * 1024 ** 3, model='Spare', transport='sata', partitions=0,
               contents='No recognizable data')],
         [dict(path='/dev/sdc', size=4 * 1024 ** 3, model='Stick', transport='usb', partitions=1,
               contents='No recognizable data', reason='this is the installation medium')])


@unittest.skipUnless(HAVE_DISPLAY, 'Tk with a display is required')
class WizardTests(unittest.TestCase):
    def setUp(self):
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.installed = []
        self.restarted = []
        self.network = ('eth0', None)
        self.failure = None
        import threading
        self.may_finish = threading.Event()
        self.may_finish.set()

        def run_install(config, log):
            # The real install() checks the choices again before doing anything.
            config = installer.check_config(config)
            log('== Installing Alpine Linux to ' + config['disk'])
            self.may_finish.wait(10)
            if self.failure:
                raise RuntimeError(self.failure)
            self.installed.append(config)

        self.wizard = installer.Wizard(self.root, disks=lambda: DISKS, network=lambda: self.network,
                                       run_install=run_install, restart=lambda: self.restarted.append(True))

    def page(self):
        return installer.PAGES[self.wizard.page]

    def next(self):
        self.wizard.next.invoke()
        self.root.update()

    def set(self, **values):
        for name, value in values.items():
            self.wizard.values[name].set(value)

    def test_starts_dark_and_the_button_or_alt_t_switches_the_whole_window(self):
        dark, light = installer.THEMES['dark'], installer.THEMES['light']
        style = self.wizard.style
        self.assertEqual(self.wizard.theme, 'dark')
        self.assertEqual(str(self.root.cget('background')), dark['window'])
        self.assertEqual(str(style.lookup('TLabel', 'background')), dark['window'])
        self.assertEqual(str(style.lookup('Error.TLabel', 'foreground')), dark['error'])
        self.assertEqual(str(self.wizard.theme_button.cget('text')), 'Light theme')
        # Text boxes and option marks have colors of their own in Tk; they must follow too.
        for kind in ('TEntry', 'TCombobox'):
            self.assertEqual(str(style.lookup(kind, 'fieldbackground')), dark['field'])
            self.assertEqual(str(style.lookup(kind, 'foreground')), dark['text'])
        for kind in ('TRadiobutton', 'TCheckbutton'):
            self.assertEqual(str(style.lookup(kind, 'indicatorcolor')), dark['field'])
            self.assertEqual(str(style.lookup(kind, 'indicatorcolor', ['selected'])), dark['select'])
        # A list made by a page takes the colors too, and follows the switch.
        box = tkinter.Listbox(self.wizard.body)
        self.wizard.paint(self.wizard.body)
        self.assertEqual(str(box.cget('background')), dark['field'])
        self.wizard.theme_button.invoke()
        self.assertEqual(self.wizard.theme, 'light')
        self.assertEqual(str(self.root.cget('background')), light['window'])
        self.assertEqual(str(style.lookup('TEntry', 'fieldbackground')), light['field'])
        self.assertEqual(str(style.lookup('Error.TLabel', 'foreground')), light['error'])
        self.assertEqual(str(box.cget('background')), light['field'])
        self.assertEqual(str(self.wizard.theme_button.cget('text')), 'Dark theme')
        self.wizard.toggle_theme()
        self.assertEqual(self.wizard.theme, 'dark')

    def test_the_theme_button_is_not_a_tab_stop_and_keeps_the_choices(self):
        # The acceptance harness walks the fields with Tab; the button must not shift them.
        self.assertEqual(str(self.wizard.theme_button.cget('takefocus')), '0')
        self.set(keymap='de', timezone='Europe/Berlin')
        self.wizard.toggle_theme()
        self.assertEqual(self.page(), 'welcome')
        self.assertEqual(self.wizard.values['keymap'].get(), 'de')

    def test_problems_are_shown_in_the_warning_color_of_the_current_look(self):
        self.assertEqual(str(self.wizard.error.cget('style')), 'Error.TLabel')

    def texts(self):
        found = []

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    found.append(str(child.cget('text')))
                except tkinter.TclError:
                    pass
                walk(child)
        walk(self.root)
        return '\n'.join(found)

    def reach_summary(self):
        self.next()                                   # welcome
        self.next()                                   # network
        self.set(disk='/dev/sdb', erase_confirmation='/dev/sdb')
        self.next()                                   # disk
        self.set(username='arthur', password='correct horse', password_again='correct horse')
        self.next()                                   # account
        self.set(profile='openbox')
        self.next()                                   # desktop
        self.assertEqual(self.page(), 'summary')

    def wait_finished(self):
        deadline = time.monotonic() + 10
        while self.wizard.finished is None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.05)
        self.root.update()
        self.assertIsNotNone(self.wizard.finished)

    def test_complete_walk_installs_exactly_what_was_chosen(self):
        self.reach_summary()
        summary = self.texts()
        self.assertIn('Disk to ERASE:   /dev/sdb', summary)
        self.assertIn('Openbox Lite', summary)
        self.assertNotIn('correct horse', summary)
        self.assertEqual(str(self.wizard.next['text']), 'Erase disk and install')
        self.assertEqual(self.installed, [])
        self.next()
        self.wait_finished()
        self.assertTrue(self.wizard.finished)
        self.assertEqual(len(self.installed), 1)
        config = self.installed[0]
        self.assertEqual((config['disk'], config['profile'], config['username'], config['interface']),
                         ('/dev/sdb', 'openbox', 'arthur', 'eth0'))
        self.assertEqual(config['root_password'], 'correct horse')
        self.assertEqual(self.restarted, [])
        self.wizard.next.invoke()
        self.assertEqual(self.restarted, [True])

    def test_disk_page_names_existing_contents_and_excluded_disks(self):
        self.next()
        self.next()
        self.assertEqual(self.page(), 'disk')
        shown = self.texts()
        self.assertIn('Contains Windows or Windows data', shown)
        self.assertIn('/dev/sdc cannot be used: this is the installation medium.', shown)
        self.assertIn('EVERYTHING on the chosen disk will be erased', shown)

    def test_wrong_or_missing_confirmation_never_leaves_the_disk_page(self):
        self.next()
        self.next()
        for disk, typed in (('', ''), ('/dev/sda', ''), ('/dev/sda', 'yes'), ('/dev/sda', '/dev/sdb'), ('/dev/sdc', '/dev/sdc')):
            self.set(disk=disk, erase_confirmation=typed)
            self.next()
            self.assertEqual(self.page(), 'disk', (disk, typed))
            self.assertTrue(str(self.wizard.error['text']))
        self.assertEqual(self.installed, [])

    def test_no_network_blocks_until_it_is_connected(self):
        self.network = ('eth0', 'The network cable is not connected.')
        self.next()
        self.next()
        self.assertEqual(self.page(), 'network')
        self.assertIn('not connected', str(self.wizard.error['text']))
        self.network = ('eth0', None)
        self.next()
        self.assertEqual(self.page(), 'disk')

    def test_account_mistakes_are_explained_and_block(self):
        self.next()
        self.next()
        self.set(disk='/dev/sdb', erase_confirmation='/dev/sdb')
        self.next()
        cases = [dict(username='Root', password='correct horse', password_again='correct horse'),
                 dict(username='arthur', password='short', password_again='short'),
                 dict(username='arthur', password='correct horse', password_again='different one')]
        for values in cases:
            self.set(**values)
            self.next()
            self.assertEqual(self.page(), 'account', values)
            self.assertTrue(str(self.wizard.error['text']))
        self.assertIn('not the same', str(self.wizard.error['text']))

    def test_separate_administrator_password_is_used_when_chosen(self):
        self.next()
        self.next()
        self.set(disk='/dev/sdb', erase_confirmation='/dev/sdb')
        self.next()
        self.wizard.separate_root.set(True)
        self.wizard.show()
        self.set(username='arthur', password='correct horse', password_again='correct horse',
                 root_password='another secret', root_password_again='another secret')
        self.next()
        self.next()
        self.next()
        self.wait_finished()
        self.assertEqual(self.installed[0]['root_password'], 'another secret')

    def test_back_returns_without_losing_choices_and_cannot_leave_progress(self):
        self.reach_summary()
        self.wizard.back.invoke()
        self.root.update()
        self.assertEqual(self.page(), 'desktop')
        self.assertEqual(self.wizard.values['profile'].get(), 'openbox')
        self.next()
        self.next()
        self.assertEqual(self.page(), 'progress')
        self.assertEqual(str(self.wizard.back['state']), 'disabled')

    def test_leaving_for_the_text_installer_is_refused_while_installing(self):
        self.may_finish.clear()       # keep the fake installation running
        self.reach_summary()
        self.next()
        self.assertEqual(self.page(), 'progress')
        self.assertIsNone(self.wizard.finished)
        self.assertEqual(str(self.wizard.leave['state']), 'disabled')
        self.wizard.close()           # even called directly, it must not close mid-install
        self.root.update()
        self.assertTrue(self.root.winfo_exists())
        self.may_finish.set()
        self.wait_finished()

    def test_failed_installation_is_reported_and_offers_no_restart(self):
        self.failure = 'Installing Alpine Linux to /dev/sdb failed (exit 1). Nothing further was changed.'
        self.reach_summary()
        self.next()
        self.wait_finished()
        self.assertFalse(self.wizard.finished)
        self.assertIn('did NOT finish', self.texts())
        self.assertTrue(any('failed (exit 1)' in message for message in self.wizard.messages))
        self.assertEqual(str(self.wizard.next['state']), 'disabled')
        self.assertEqual(self.restarted, [])


class FakeWifi:
    """Stands in for this computer's Wi-Fi: two networks, one known password."""

    def __init__(self):
        self.calls, self.off, self.radios = [], False, ['wlan0']

    def interfaces(self):
        return self.radios

    def switched_off(self):
        return self.off

    def scan(self, interface):
        self.calls.append(('scan', interface))
        return ([dict(ssid=b'HomeNet', name='HomeNet', signal=-40.0, security='wpa2'),
                 dict(ssid=b'OnlyNew', name='OnlyNew', signal=-70.0, security='wpa3')], 2)

    def connect(self, interface, network, password):
        self.calls.append(('connect', interface, network['name']))
        return None if password == 'the right one' else 'Could not join the network. The password may be wrong.'

    def forget(self, interface):
        self.calls.append(('forget', interface))


@unittest.skipUnless(HAVE_DISPLAY, 'Tk with a display is required')
class WifiScreenTests(unittest.TestCase):
    def setUp(self):
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.wifi = FakeWifi()
        self.installed = []
        self.wizard = installer.Wizard(
            self.root, disks=lambda: DISKS, network=lambda: (None, 'No wired network interface was found.'),
            run_install=lambda config, log: self.installed.append(installer.check_config(config)),
            restart=lambda: None, wifi=self.wifi)
        self.wizard.next.invoke()   # welcome -> network
        self.root.update()

    def settle(self):
        deadline = time.monotonic() + 5
        self.root.update()
        while self.wizard.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.root.update()
        self.assertFalse(self.wizard.busy)

    def status(self):
        return str(self.wizard.wifi_status.cget('text'))

    def test_without_a_cable_the_wired_screen_offers_wifi_and_blocks_next(self):
        self.assertEqual(installer.PAGES[self.wizard.page], 'network')
        self.assertFalse(self.wizard.use_wifi)
        self.wizard.next.invoke()
        self.assertEqual(installer.PAGES[self.wizard.page], 'network')
        self.assertEqual(self.wizard.wifi_interface, 'wlan0')

    def test_no_radio_means_no_wifi_button(self):
        self.wifi.radios = []
        self.wizard.show()
        self.assertIsNone(self.wizard.wifi_interface)

    def test_wrong_password_is_reported_and_next_stays_blocked(self):
        self.wizard.choose_wifi()
        self.settle()
        self.assertIn('2 network(s) found', self.status())
        self.assertIn('2 other network(s) in range cannot be used here', self.status())
        self.wizard.values['wifi_password'].set('not the right one')
        self.wizard.connect_wifi()
        self.settle()
        self.assertIn('password may be wrong', self.status())
        self.wizard.next.invoke()
        self.assertEqual(installer.PAGES[self.wizard.page], 'network')

    def test_too_short_a_password_never_reaches_the_radio(self):
        self.wizard.choose_wifi()
        self.settle()
        self.wizard.values['wifi_password'].set('short')
        self.wizard.connect_wifi()
        self.assertIn('8 to 63 characters', self.status())
        self.assertEqual([call[0] for call in self.wifi.calls], ['scan'])

    def test_joining_a_network_lets_the_installation_go_on_over_wifi(self):
        self.wizard.choose_wifi()
        self.settle()
        self.wizard.move_selection(1)                       # second network in the list
        self.wizard.values['wifi_password'].set('the right one')
        self.wizard.connect_wifi()
        self.settle()
        self.assertIn('Connected to "OnlyNew"', self.status())
        self.assertEqual(self.wizard.values['wifi_password'].get(), '')
        config = self.wizard.config()
        self.assertEqual((config['interface'], config['wifi']), ('wlan0', 'OnlyNew'))
        self.wizard.next.invoke()
        self.assertEqual(installer.PAGES[self.wizard.page], 'disk')

    def test_going_back_to_wired_forgets_the_wifi_network(self):
        self.wizard.choose_wifi()
        self.settle()
        self.wizard.values['wifi_password'].set('the right one')
        self.wizard.connect_wifi()
        self.settle()
        self.wizard.choose_wired()
        self.assertIn(('forget', 'wlan0'), self.wifi.calls)
        self.assertNotIn('wifi', self.wizard.config())
        self.assertIsNone(self.wizard.config()['interface'])

    def test_a_switched_off_radio_is_explained(self):
        self.wifi.off = True
        self.wizard.choose_wifi()
        self.root.update()
        self.assertIn('switched off', self.status())
        self.assertEqual(self.wifi.calls, [])


if __name__ == '__main__':
    unittest.main()
