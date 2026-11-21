import shutil
import subprocess
import unittest
import tempfile
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NetworkSourceTests(unittest.TestCase):
    def test_shell_module_has_portable_line_endings(self):
        self.assertNotIn(b'\r', (ROOT / 'modules/network.sh').read_bytes())


@unittest.skipUnless(shutil.which('awk'), 'POSIX awk tests run in Linux/CI')
class InterfacesTests(unittest.TestCase):
    def transform(self, text, mode='handoff', iface='enp1s0'):
        return subprocess.run(['awk', '-v', 'target=' + iface, '-v', 'mode=' + mode,
                               '-f', str(ROOT / 'modules/network-interfaces.awk')],
                              input=text, capture_output=True, text=True)

    def test_handoff_preserves_loopback_unrelated_and_dhcp_stanza(self):
        data = '# user configuration\nauto lo enp1s0\niface lo inet loopback\niface enp1s0 inet dhcp\n\nauto lan1\niface lan1 inet static\n address 192.0.2.2/24\n'
        r = self.transform(data)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, data.replace('auto lo enp1s0', 'auto lo'))

    def test_inspection_does_not_change_input(self):
        data = 'auto enp1s0\niface enp1s0 inet dhcp\n'
        r = self.transform(data, 'validate')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, data)

    def test_custom_target_configuration_defers(self):
        for data in ('auto enp1s0\niface enp1s0 inet static\n',
                     'auto enp1s0\niface enp1s0 inet dhcp\n hostname custom\n',
                     'source /etc/network/interfaces.d/*\nauto enp1s0\niface enp1s0 inet dhcp\n',
                     'auto enp1s0\niface enp1s0 inet dhcp\niface enp1s0 inet6 auto\n',
                     'auto enp1s0\niface enp1s0 inet dhcp\niface enp1s0 inet dhcp\n'):
            with self.subTest(data=data):
                r = self.transform(data)
                self.assertEqual(r.returncode, 42)
                self.assertEqual(r.stdout, '')

    def test_handoff_is_idempotent_and_does_not_match_similar_name(self):
        data = 'auto enp1s0 enp1s01\niface enp1s0 inet dhcp\niface enp1s01 inet dhcp\n'
        first = self.transform(data)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.transform(first.stdout)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertIn('auto enp1s01', second.stdout)

    def test_missing_interface_or_unsafe_name_defers(self):
        for iface in ('other', '../x', 'a;id'):
            r = self.transform('auto enp1s0\niface enp1s0 inet dhcp\n', iface=iface)
            self.assertEqual(r.returncode, 42)
            self.assertEqual(r.stdout, '')

    def test_auto_alias_cannot_leave_a_second_boot_owner(self):
        r = self.transform('allow-auto enp1s0\niface enp1s0 inet dhcp\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('\nallow-auto enp1s0', '\n' + r.stdout)


@unittest.skipUnless(shutil.which('sh') and shutil.which('awk'), 'Shell fixture tests run in Linux/CI')
class WirelessOwnershipTests(unittest.TestCase):
    def test_nonregular_resolver_is_refused_before_comparison(self):
        source = (ROOT / 'modules/network.sh').read_text()
        guard = source[source.index('rollback() {'):source.index('    bounded 10 nmcli device disconnect')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            os.mkfifo(root / 'resolver')
            guard = guard.replace('/etc/resolv.conf', str(root / 'resolver'))
            script = ('TX=' + temp + '\nsay() { echo "$*"; }\n'
                      'cmp() { touch ' + str(root / 'comparison-called') + '; return 1; }\n' +
                      guard + '\nreturn 0\n}\nrollback\n')
            result = subprocess.run(['sh'], input=script, text=True, capture_output=True, timeout=3)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('unknown resolver ownership', result.stdout)
            self.assertFalse((root / 'comparison-called').exists())

    def test_rollback_preserves_concurrent_resolver_edit(self):
        source = (ROOT / 'modules/network.sh').read_text()
        function = source[source.index('rollback() {'):source.index('watchdog() {')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'interfaces.before').write_text('auto eth0\niface eth0 inet dhcp\n')
            (root / 'interfaces').write_text((root / 'interfaces.before').read_text())
            (root / 'resolv.before').write_text('nameserver 192.0.2.1\n')
            (root / 'resolver').write_text('nameserver 192.0.2.99\n# operator edit\n')
            for marker in ('nm-enabled', 'wpa-enabled', 'wpa-running'):
                (root / marker).touch()
            original = (root / 'resolver').read_bytes()
            function = function.replace('/etc/resolv.conf', str(root / 'resolver')).replace('/run/NetworkManager/resolv.conf', str(root / 'nm-resolver'))
            script = ('TX=' + temp + '\nINTERFACES=' + str(root / 'interfaces') + '\nIFACE=eth0\n'
                      'say() { echo "$*"; }\nbounded() { :; }\nwrite_guard() { :; }\n'
                      'pgrep() { return 1; }\nlocal_state() { :; }\nnative_client() { :; }\n'
                      'hash() { sha256sum "$1" | awk \'{print $1}\'; }\n' + function + '\nrollback\n')
            result = subprocess.run(['sh'], input=script, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('Concurrent resolver edit', result.stdout)
            self.assertEqual((root / 'resolver').read_bytes(), original)

    def test_exiting_initiator_does_not_remove_a_later_operations_lock(self):
        source = (ROOT / 'modules/network.sh').read_text()
        cleanup = next(line for line in source.splitlines() if line.startswith('trap ') and line.endswith(' EXIT'))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'lock').mkdir()
            (root / 'old-transition').mkdir()
            (root / 'old-transition/outcome').write_text('committed\n')
            script = 'BASE=' + temp + '\nTX=' + temp + '/old-transition\nSUPERVISOR_STARTED=1\n' + cleanup + '\nexit 0\n'
            subprocess.run(['sh'], input=script, text=True, check=True)
            self.assertTrue((root / 'lock').is_dir(), 'Old initiator removed a later operation lock')

    def test_failed_rollback_records_failure_not_commit(self):
        source = (ROOT / 'modules/network.sh').read_text()
        function = source[source.index('watchdog() {'):source.index('handoff() {')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'lock').mkdir()
            script = 'BASE=' + temp + '\nTX=' + temp + '\nSTATE=' + temp + '\nhandoff() { return 1; }\nrollback() { return 1; }\n' + function + '\nwatchdog\n'
            subprocess.run(['sh'], input=script, text=True, check=True)
            self.assertEqual((root / 'outcome').read_text(), 'rollback-failed\n')
            self.assertFalse((root / 'active').exists())

    def test_caller_reports_failed_rollback_as_nonzero_failure(self):
        source = (ROOT / 'modules/network.sh').read_text()
        classification = source[source.index('    outcome=$(cat'):source.index('\nACTION=')]
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'outcome').write_text('rollback-failed\n')
            script = 'TX=' + temp + '\nsay() { printf "%s: %s\\n" "$1" "$2"; }\nfinish() {\n' + classification + '\nfinish\n'
            result = subprocess.run(['sh'], input=script, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('FAIL: rollback-failed', result.stdout)
            self.assertNotIn('PASS:', result.stdout)

    def test_ipv6_owner_is_preserved_and_unowned_wifi_is_available(self):
        source = (ROOT / 'modules/network.sh').read_text()
        function = source[source.index('active_guard() {'):source.index('remote_guard() {')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'wlan0/wireless').mkdir(parents=True)
            (root / 'eth0').mkdir()
            interfaces = root / 'interfaces'
            interfaces.write_text('auto eth0\niface eth0 inet dhcp\n')
            function = function.replace('/sys/class/net', str(root))
            for output, blocked in [('inet6 2001:db8::1/64 scope global', True), ('', False)]:
                script = ('IFACE=eth0\nINTERFACES=' + str(interfaces) + '\n' +
                          'write_guard() { printf "%s" "$1"; }\n' +
                          'ip() { printf "%s" "' + output + '"; }\n' + function + '\nactive_guard\n')
                result = subprocess.run(['sh'], input=script, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual('interface-name:wlan0;' in result.stdout, blocked)

    def test_activation_rechecks_supplicant_before_handoff(self):
        source = (ROOT / 'modules/network.sh').read_text()
        function = source[source.index('activate() {'):source.index('\nACTION=')]
        script = ('remote_guard() { :; }\nps() { echo "wpa_supplicant -i wlan0"; }\n'
                  'defer() { echo "$*"; exit 42; }\n' + function + '\nactivate\n')
        result = subprocess.run(['sh'], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 42, result.stderr)
        self.assertIn('per-interface Wi-Fi backend', result.stdout)

    def test_wireless_inspection_follows_sysfs_device_links(self):
        source = (ROOT / 'modules/network.sh').read_text()
        script = source[source.index('    wireless=0'):source.index('\n}\ninstall_packages')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'devices/wlan0/wireless').mkdir(parents=True)
            (root / 'net').mkdir()
            (root / 'net/wlan0').symlink_to(root / 'devices/wlan0', target_is_directory=True)
            result = subprocess.run(['sh'], input='say() { echo "$*"; }\n' + script.replace('/sys/class/net', str(root / 'net')),
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('UNVERIFIED Wireless hardware present', result.stdout)


@unittest.skipUnless(shutil.which('sh') and shutil.which('awk') and os.name != 'nt', 'Shell fixture tests run in Linux/CI')
class WifiHandoverTests(unittest.TestCase):
    """Only the installer's own Wi-Fi connection is handed over."""
    PASSWORD = 'pa ss\\word "q"'

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('installer_for_network', ROOT / 'iso/installer.py')
        self.installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.installer)
        self.source = (ROOT / 'modules/network.sh').read_text()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'net/wlan0/phy80211').mkdir(parents=True)
        (self.root / 'net/eth0').mkdir()
        self.conf = self.root / 'wpa_supplicant.conf'

    def helpers(self, processes='wpa_supplicant -iwlan0 -c/etc/wpa_supplicant/wpa_supplicant.conf'):
        text = self.source[self.source.index('WIFI_CONF=/etc'):self.source.index('local_state() {')]
        text = text.replace('/etc/wpa_supplicant/wpa_supplicant.conf', str(self.conf)).replace('/sys/class/net', str(self.root / 'net'))
        return 'ps() { cat <<PS\n' + processes + '\nPS\n}\n' + text

    def sh(self, script, iface='wlan0'):
        return subprocess.run(['sh'], input='IFACE=' + iface + '\n' + script, text=True, capture_output=True, timeout=10)

    def write(self, security='wpa2', password='correct horse battery'):
        self.conf.write_text(self.installer.wifi_config(b'Caf\xc3\xa9 Net', password, security))

    def test_the_marker_is_the_one_the_installer_writes(self):
        self.assertIn("WIFI_MARKER='" + self.installer.WIFI_MARKER + "'", self.source)
        self.assertIn('WIFI_CONF=' + self.installer.WIFI_CONFIG + '\n', self.source)

    def test_wpa2_profile_carries_the_name_as_bytes_and_the_stored_key(self):
        self.write('wpa2')
        result = self.sh(self.helpers() + 'own_wifi || exit 9\nwifi_profile\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('# Owned by alpine-desktop M1.2\n', result.stdout)
        self.assertIn('type=wifi\ninterface-name=wlan0\n', result.stdout)
        self.assertIn('ssid=67;97;102;195;169;32;78;101;116;\n', result.stdout)
        self.assertIn('key-mgmt=wpa-psk\n', result.stdout)
        import hashlib
        key = hashlib.pbkdf2_hmac('sha1', b'correct horse battery', b'Caf\xc3\xa9 Net', 4096, 32).hex()
        self.assertIn('psk=' + key + '\n', result.stdout)
        self.assertNotIn('correct horse', result.stdout)

    def test_wpa3_profile_escapes_spaces_and_backslashes_in_the_password(self):
        self.write('wpa3', self.PASSWORD)
        result = self.sh(self.helpers() + 'wifi_profile\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('key-mgmt=sae\n', result.stdout)
        self.assertIn('psk=pa\\sss\\\\word\\s"q"\n', result.stdout)

    def test_anything_but_the_installers_own_connection_is_not_taken_over(self):
        self.write()
        good = self.conf.read_text()
        cases = {
            'another radio in use': (good, 'wpa_supplicant -iwlan0 -c/x\nwpa_supplicant -i wlan1 -c/y', 'wlan0'),
            'no installer marker': (good.split('\n', 1)[1], None, 'wlan0'),
            'two networks': (good + 'network={\n}\n', None, 'wlan0'),
            'not a wireless interface': (good, None, 'eth0'),
        }
        for label, (text, processes, iface) in cases.items():
            with self.subTest(label):
                self.conf.write_text(text)
                script = self.helpers(processes) if processes else self.helpers()
                self.assertNotEqual(self.sh(script + 'own_wifi\n', iface).returncode, 0)
        self.conf.write_text(good)
        self.assertEqual(self.sh(self.helpers() + 'own_wifi\n').returncode, 0)
        self.conf.unlink()
        (self.root / 'elsewhere').write_text(good)
        self.conf.symlink_to(self.root / 'elsewhere')
        self.assertNotEqual(self.sh(self.helpers() + 'own_wifi\n').returncode, 0)

    def test_a_changed_settings_file_gives_no_profile(self):
        self.write()
        self.conf.write_text(self.conf.read_text().replace('key_mgmt=WPA-PSK', 'key_mgmt=NONE'))
        result = self.sh(self.helpers() + 'wifi_profile\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    STUBS = ('say() { echo "$*"; }\nbounded() { shift; "$@"; }\nlog() { echo "$*" >> "$TX/calls"; }\n'
             'nmcli() { log nmcli "$@"; case "$*" in *GENERAL.STATE*) cat "$TX/radio-state" 2>/dev/null;; esac; return 0; }\n'
             'rc_service() { log rc-service "$@"; return 0; }\nrc_update() { log rc-update "$@"; return 0; }\n'
             'ifup() { log ifup "$@"; }\nifdown() { log ifdown "$@"; }\npkill() { log pkill "$@"; }\npgrep() { return 1; }\n'
             'ps() { :; }\nsleep() { :; }\nwpa_cli() { echo wpa_state=COMPLETED; }\nwrite_guard() { :; }\nactive_guard() { :; }\n'
             'native_client() { return 1; }\nnm_owned() { :; }\nlocal_state() { :; }\nlocal_link() { :; }\ndns() { :; }\nhttps() { :; }\n'
             "hash() { sha256sum \"$1\" | awk '{print $1}'; }\n")

    def transition(self, function, wifi):
        tx = self.root / 'tx'
        tx.mkdir()
        (self.root / 'interfaces').write_text('auto wlan0\niface wlan0 inet dhcp\n')
        (tx / 'interfaces.before').write_text('auto wlan0\niface wlan0 inet dhcp\n')
        (tx / 'interfaces.after').write_text('# ADS handoff: auto wlan0\n')
        (tx / 'resolv.before').write_text('nameserver 192.0.2.1\n')
        (self.root / 'resolver').write_text('nameserver 192.0.2.1\n')
        for marker in ('wpa-running', 'wpa-boot') + (('wifi',) if wifi else ()):
            (tx / marker).touch()
        (tx / 'radio-state').write_text('30 (disconnected)\n')
        function = function.replace('/etc/resolv.conf', str(self.root / 'resolver')).replace('rc-service', 'rc_service').replace('rc-update', 'rc_update')
        return tx, ('TX=' + str(tx) + '\nINTERFACES=' + str(self.root / 'interfaces') + '\nPROFILE=/nonexistent\nWIFI_CONF=' + str(self.conf) +
                    '\n' + self.STUBS + function)

    def test_handover_stops_plain_wifi_before_networkmanager_joins_and_retires_it_after(self):
        self.write()
        function = self.source[self.source.index('handoff() {'):self.source.index('activate() {')]
        tx, script = self.transition(function, wifi=True)
        result = self.sh(script + '\nhandoff\n')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = (tx / 'calls').read_text().splitlines()
        stop, up = calls.index('rc-service wpa_supplicant stop'), next(i for i, c in enumerate(calls) if 'connection up' in c)
        self.assertLess(calls.index('ifdown wlan0'), stop)
        self.assertLess(stop, up)
        self.assertIn('--wait 45', calls[up])
        self.assertIn('rc-update del wpa_supplicant boot', calls)
        self.assertNotIn('rc-update add wpa_supplicant default', calls)
        self.assertNotIn('rc-service wpa_supplicant start', calls)
        self.assertFalse(self.conf.exists())
        self.assertTrue((tx / 'wpa_supplicant.conf').is_file())

    def test_handover_waits_for_the_radio_and_gives_up_if_it_never_becomes_ready(self):
        # Seen 2026-11-18: "device is not available" when asked to connect at once.
        self.write()
        function = self.source[self.source.index('handoff() {'):self.source.index('activate() {')]
        for state in ('20 (unavailable)', '10 (unmanaged)', ''):
            with self.subTest(state=state):
                tx, script = self.transition(function, wifi=True)
                (tx / 'radio-state').write_text(state + '\n' if state else '')
                result = self.sh(script + '\nhandoff\n')
                self.assertNotEqual(result.returncode, 0)
                calls = (tx / 'calls').read_text()
                self.assertNotIn('connection up', calls)
                self.assertEqual(calls.count('GENERAL.STATE'), 20)
                self.assertTrue(self.conf.exists())
                import shutil as _shutil
                _shutil.rmtree(tx)
        # Ready on the first look: one look, then connect.
        tx, script = self.transition(function, wifi=True)
        self.assertEqual(self.sh(script + '\nhandoff\n').returncode, 0)
        calls = (tx / 'calls').read_text().splitlines()
        state = next(i for i, c in enumerate(calls) if 'GENERAL.STATE' in c)
        self.assertLess(state, next(i for i, c in enumerate(calls) if 'connection up' in c))
        self.assertEqual(sum('GENERAL.STATE' in c for c in calls), 1)

    def test_wired_handover_is_unchanged(self):
        function = self.source[self.source.index('handoff() {'):self.source.index('activate() {')]
        tx, script = self.transition(function, wifi=False)
        result = self.sh(script + '\nhandoff\n', iface='eth0')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = (tx / 'calls').read_text().splitlines()
        self.assertNotIn('rc-service wpa_supplicant stop', calls)
        self.assertNotIn('rc-update del wpa_supplicant boot', calls)
        self.assertEqual(calls[-3:], ['rc-update add networkmanager default', 'rc-update add wpa_supplicant default',
                                      'rc-service wpa_supplicant start'])
        self.assertIn('--wait 25', next(c for c in calls if 'connection up' in c))

    def test_rollback_brings_plain_wifi_back_before_asking_for_an_address(self):
        self.write()
        saved = self.conf.read_text()
        function = self.source[self.source.index('rollback() {'):self.source.index('watchdog() {')]
        tx, script = self.transition(function, wifi=True)
        self.conf.rename(tx / 'wpa_supplicant.conf')       # as after a committed handover
        (self.root / 'interfaces').write_text('# ADS handoff: auto wlan0\n')
        # After a rollback the plain address client is running again.
        result = self.sh(script + '\nnative_client() { :; }\nrollback\n')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.conf.read_text(), saved)
        self.assertEqual((self.root / 'interfaces').read_text(), 'auto wlan0\niface wlan0 inet dhcp\n')
        calls = (tx / 'calls').read_text().splitlines()
        self.assertIn('rc-update add wpa_supplicant boot', calls)
        self.assertLess(calls.index('rc-service networkmanager stop'), calls.index('rc-service wpa_supplicant start'))
        self.assertLess(calls.index('rc-service wpa_supplicant start'), calls.index('ifup wlan0'))
        # Plain Wi-Fi was running before the hand-over, so rollback leaves it running.
        self.assertEqual(calls.count('rc-service wpa_supplicant stop'), 1)
        self.assertLess(calls.index('rc-service wpa_supplicant stop'), calls.index('rc-service wpa_supplicant start'))

    def test_rollback_fails_loudly_when_plain_wifi_does_not_come_back(self):
        self.write()
        function = self.source[self.source.index('rollback() {'):self.source.index('watchdog() {')]
        tx, script = self.transition(function, wifi=True)
        result = self.sh(script + '\nwpa_cli() { echo wpa_state=SCANNING; }\nrollback\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('ifup wlan0', (tx / 'calls').read_text())


if __name__ == '__main__':
    unittest.main()
