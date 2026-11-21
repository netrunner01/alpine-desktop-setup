"""Installer wireless setup: scan reading, settings text and the commands run. Nothing touches a radio."""
import importlib.util
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('installer_wifi', ROOT / 'iso/installer.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

SECRET = 'correct horse battery'
GOOD = dict(profile='openbox', disk='/dev/sda', erase_confirmation='/dev/sda', hostname='old-laptop',
            username='arthur', password='login password', timezone='UTC', keymap='us', interface='wlan0')

# Shaped like the output of "iw dev wlan0 scan".
SCAN = '''BSS 02:00:00:00:01:00(on wlan0)
\tTSF: 1 usec (0d, 00:00:00)
\tfreq: 2412
\tcapability: ESS Privacy ShortSlotTime (0x0411)
\tsignal: -61.00 dBm
\tSSID: HomeNet
\tRSN:\t * Version: 1
\t\t * Group cipher: CCMP
\t\t * Pairwise ciphers: CCMP
\t\t * Authentication suites: PSK
\t\t * Capabilities: 16-PTKSA-RC 1-GTKSA-RC (0x000c)
BSS 02:00:00:00:02:00(on wlan0) -- associated
\tfreq: 5180
\tcapability: ESS Privacy (0x0011)
\tsignal: -40.00 dBm
\tSSID: HomeNet
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK SAE
BSS 02:00:00:00:03:00(on wlan0)
\tsignal: -70.00 dBm
\tSSID: OnlyNew
\tRSN:\t * Version: 1
\t\t * Authentication suites: SAE
BSS 02:00:00:00:04:00(on wlan0)
\tcapability: ESS (0x0001)
\tsignal: -30.00 dBm
\tSSID: CoffeeShop
BSS 02:00:00:00:05:00(on wlan0)
\tsignal: -35.00 dBm
\tSSID: Office
\tRSN:\t * Version: 1
\t\t * Authentication suites: IEEE 802.1X
BSS 02:00:00:00:06:00(on wlan0)
\tsignal: -20.00 dBm
\tSSID: \\x00\\x00\\x00\\x00
\tRSN:\t * Authentication suites: PSK
BSS 02:00:00:00:07:00(on wlan0)
\tsignal: -25.00 dBm
\tSSID:
\tRSN:\t * Authentication suites: PSK
BSS 02:00:00:00:08:00(on wlan0)
\tsignal: -80.00 dBm
\tSSID: Caf\\xc3\\xa9 \\\\ 2
\tWPA:\t * Version: 1
\t\t * Authentication suites: PSK
'''


class ScanTests(unittest.TestCase):
    def test_only_password_networks_are_offered_strongest_first(self):
        networks = installer.parse_scan(SCAN)
        self.assertEqual([(n['name'], n['security'], n['signal']) for n in networks],
                         [('HomeNet', 'wpa2', -40.0), ('OnlyNew', 'wpa3', -70.0), ('Café \\ 2', 'wpa2', -80.0)])

    def test_one_name_is_listed_once_with_its_best_signal(self):
        names = [n['name'] for n in installer.parse_scan(SCAN)]
        self.assertEqual(names.count('HomeNet'), 1)

    def test_open_hidden_and_login_networks_are_counted_not_offered(self):
        left_out = installer.unsupported_networks(SCAN)
        self.assertEqual(left_out, 2)  # CoffeeShop (open) and Office (802.1X); hidden ones have no name to show

    def test_names_keep_their_exact_bytes(self):
        cafe = installer.parse_scan(SCAN)[2]
        self.assertEqual(cafe['ssid'], 'Café \\ 2'.encode('utf-8'))

    def test_empty_or_broken_output_gives_no_networks(self):
        self.assertEqual(installer.parse_scan(''), [])
        self.assertEqual(installer.parse_scan('command failed: Network is down (-100)\n'), [])

    def test_wireless_interfaces_are_found_by_their_radio(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, marker in (('lo', None), ('eth0', 'device'), ('wlan0', 'phy80211'), ('wlan1', 'wireless')):
                (base / name).mkdir()
                if marker:
                    (base / name / marker).mkdir()
            self.assertEqual(installer.wireless_interfaces(base), ['wlan0', 'wlan1'])


class SettingsTests(unittest.TestCase):
    def test_wpa2_stores_the_derived_key_never_the_password(self):
        # Published test vector for this derivation: password "password", name "IEEE".
        text = installer.wifi_config(b'IEEE', 'password', 'wpa2')
        self.assertIn('psk=f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e\n', text)
        self.assertIn('ssid=49454545\n', text)
        self.assertIn('key_mgmt=WPA-PSK\n', text)
        self.assertNotIn('password', text.replace('sae_password', ''))
        self.assertTrue(text.startswith(installer.WIFI_MARKER + '\n'))

    def test_wpa3_only_needs_the_password_itself(self):
        text = installer.wifi_config(b'OnlyNew', SECRET, 'wpa3')
        self.assertIn('key_mgmt=SAE\n', text)
        self.assertIn('sae_password="{}"\n'.format(SECRET), text)
        self.assertIn('ieee80211w=2\n', text)
        self.assertNotIn('psk=', text)

    def test_one_network_and_nothing_else(self):
        for security in ('wpa2', 'wpa3'):
            text = installer.wifi_config(b'HomeNet', SECRET, security)
            self.assertEqual(text.count('network={'), 1)
            self.assertEqual(text.count('}'), 1)

    def test_names_and_passwords_that_cannot_work_are_refused(self):
        bad = [(b'', SECRET), (b'x' * 33, SECRET), (b'HomeNet', 'short'), (b'HomeNet', 'x' * 64),
               (b'HomeNet', 'has\nnewline'), (b'HomeNet', None), ('HomeNet', SECRET)]
        for ssid, password in bad:
            with self.subTest(ssid=ssid, password=password), self.assertRaises(installer.Refused):
                installer.check_wifi(ssid, password)
        installer.check_wifi(b'HomeNet', 'x' * 8)
        installer.check_wifi(b'x' * 32, 'x' * 63)
        with self.assertRaises(installer.Refused):
            installer.wifi_config(b'HomeNet', SECRET, 'open')

    def test_refusals_are_in_plain_words(self):
        with self.assertRaises(installer.Refused) as caught:
            installer.check_wifi(b'HomeNet', 'short')
        self.assertIn('8 to 63 characters', str(caught.exception))


class Recorder:
    """Stands in for subprocess.run: records commands and answers from a script."""

    def __init__(self, answers=None):
        self.commands, self.answers = [], answers or {}

    def __call__(self, command, **options):
        self.commands.append(list(command))
        self.options = options
        for prefix, reply in self.answers.items():
            if ' '.join(command).startswith(prefix):
                if callable(reply):
                    reply = reply()
                return SimpleNamespace(returncode=reply[0], stdout=reply[1])
        return SimpleNamespace(returncode=0, stdout='')


@unittest.skipIf(os.name == 'nt', 'file modes need a POSIX filesystem')
class ConnectTests(unittest.TestCase):
    def connect(self, answers=None, security='wpa2'):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Recorder(dict({'wpa_cli -i wlan0 status': (0, 'wpa_state=COMPLETED\n'),
                                  'ip -4 route show default': (0, 'default via 192.168.1.1 dev wlan0\n')}, **(answers or {})))
        return installer.connect_wifi('wlan0', b'HomeNet', SECRET, security, run=self.run,
                                      sleep=lambda seconds: None, root=Path(self.tmp.name))

    def test_success_writes_root_only_settings_and_brings_the_interface_up(self):
        self.assertIsNone(self.connect())
        root = Path(self.tmp.name)
        for name in ('etc/wpa_supplicant/wpa_supplicant.conf', installer.WIFI_COPY.lstrip('/')):
            path = root / name
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, name)
            self.assertEqual(path.read_text(), installer.wifi_config(b'HomeNet', SECRET, 'wpa2'))
        self.assertEqual((root / 'etc/network/interfaces').read_text(),
                         'auto lo\niface lo inet loopback\n\nauto wlan0\niface wlan0 inet dhcp\n')
        joined = [' '.join(command) for command in self.run.commands]
        self.assertIn('rc-service wpa_supplicant restart', joined)
        self.assertIn('ifup wlan0', joined)
        self.assertLess(joined.index('rc-service wpa_supplicant restart'), joined.index('ifup wlan0'))

    def test_the_password_is_never_on_a_command_line(self):
        self.connect()
        self.connect(security='wpa3')
        for command in self.run.commands:
            self.assertNotIn(SECRET, ' '.join(command))

    def test_no_connection_is_reported_as_a_likely_wrong_password(self):
        problem = self.connect({'wpa_cli -i wlan0 status': (0, 'wpa_state=SCANNING\n')})
        self.assertIn('password', problem)
        self.assertNotIn('ifup wlan0', [' '.join(command) for command in self.run.commands])

    def test_connected_without_an_address_is_reported_as_such(self):
        problem = self.connect({'ip -4 route show default': (0, '')})
        self.assertIn('address', problem)

    def test_bad_choices_are_refused_before_anything_runs(self):
        run = Recorder()
        for interface, ssid, password in (('wlan0; reboot', b'HomeNet', SECRET), ('wlan0', b'HomeNet', 'short')):
            with self.assertRaises(installer.Refused):
                installer.connect_wifi(interface, ssid, password, 'wpa2', run=run, sleep=lambda s: None, root=Path('/nonexistent'))
        self.assertEqual(run.commands, [])

    def test_scanning_installs_the_tools_from_the_medium_only(self):
        run = Recorder({'iw dev wlan0 scan': (0, SCAN)})
        networks = installer.scan_wifi('wlan0', run=run)
        self.assertEqual(networks[0]['name'], 'HomeNet')
        add = next(command for command in run.commands if command[0] == 'apk')
        self.assertIn('--no-network', add)
        self.assertNotIn('--allow-untrusted', add)
        self.assertEqual(add[-2:], ['iw', 'wpa_supplicant'])


@unittest.skipIf(os.name == 'nt', 'file modes need a POSIX filesystem')
class ForgetTests(unittest.TestCase):
    def test_going_back_to_wired_leaves_no_wifi_settings_behind(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run = Path(tmp), Recorder({'wpa_cli': (0, 'wpa_state=COMPLETED\n'), 'ip -4 route': (0, 'default via 1.1.1.1\n')})
            (root / 'etc/conf.d').mkdir(parents=True)
            (root / 'etc/conf.d/wpa_supplicant').write_text('# packaged comment\n')
            installer.connect_wifi('wlan0', b'HomeNet', SECRET, 'wpa3', run=run, sleep=lambda s: None, root=root)
            self.assertIn('wpa_supplicant_args="-iwlan0"', (root / 'etc/conf.d/wpa_supplicant').read_text())
            installer.forget_wifi('wlan0', run=run, root=root)
            self.assertFalse((root / 'etc/wpa_supplicant/wpa_supplicant.conf').exists())
            self.assertFalse((root / installer.WIFI_COPY.lstrip('/')).exists())
            self.assertEqual((root / 'etc/conf.d/wpa_supplicant').read_text(), '# packaged comment\n')
            self.assertIn(['rc-service', 'wpa_supplicant', 'stop'], run.commands)
            for path in root.rglob('*'):
                if path.is_file():
                    self.assertNotIn(SECRET, path.read_text(), str(path))

    def test_someone_elses_wifi_settings_are_not_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'etc/wpa_supplicant').mkdir(parents=True)
            (root / 'etc/wpa_supplicant/wpa_supplicant.conf').write_text('network={\n}\n')
            installer.forget_wifi('wlan0', run=Recorder(), root=root)
            self.assertTrue((root / 'etc/wpa_supplicant/wpa_supplicant.conf').exists())

    def test_radio_switch_state_is_read_and_a_software_block_is_lifted(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, kind, soft, hard in (('rfkill0', 'bluetooth', '1', '1'), ('rfkill1', 'wlan', '1', '0')):
                (base / name).mkdir()
                for field, value in (('type', kind), ('soft', soft), ('hard', hard)):
                    (base / name / field).write_text(value + '\n')
            self.assertFalse(installer.wifi_switched_off(base))
            self.assertEqual((base / 'rfkill1/soft').read_text().strip(), '0')
            self.assertEqual((base / 'rfkill0/soft').read_text().strip(), '1')
            (base / 'rfkill1/hard').write_text('1\n')
            self.assertTrue(installer.wifi_switched_off(base))

    def test_signal_is_described_in_words(self):
        self.assertEqual([installer.signal_words(value) for value in (-40, -65, -85)], ['strong', 'good', 'weak'])


class InstallTextTests(unittest.TestCase):
    def test_answer_file_names_the_settings_file_and_holds_no_password(self):
        config = installer.check_config(dict(GOOD, wifi='HomeNet'))
        text = installer.answer_file(config)
        self.assertIn('WIFIOPTS="{}"\n'.format(installer.WIFI_COPY), text)
        self.assertIn('iface wlan0 inet dhcp', text)
        self.assertNotIn(SECRET, text)
        self.assertNotIn('HomeNet', text)

    def test_wired_installations_are_unchanged(self):
        config = installer.check_config(dict(GOOD, interface='eth0'))
        self.assertNotIn('wifi', {key for key, value in config.items() if value})
        self.assertNotIn('WIFIOPTS', installer.answer_file(config))

    def test_network_name_for_the_summary_is_checked(self):
        for bad in ('', 'x' * 65, 'has\nnewline', 7):
            with self.subTest(bad=bad), self.assertRaises(installer.Refused):
                installer.check_config(dict(GOOD, wifi=bad))

    def test_first_start_failure_text_fits_the_connection(self):
        wired = installer.firstboot_script('openbox', 'eth0')
        wireless = installer.firstboot_script('openbox', 'wlan0', wifi=True)
        self.assertIn('Check the network cable', wired)
        self.assertNotIn('Check the network cable', wireless)
        self.assertIn('Wi-Fi', wireless)
        self.assertEqual(wired, installer.firstboot_script('openbox', 'eth0', wifi=False))


if __name__ == '__main__':
    unittest.main()
