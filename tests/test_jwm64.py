"""Offline checks for JWM on x86 and x86_64. No X server or guest required."""
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch, Mock
import xml.etree.ElementTree as ET

MODULES = Path(__file__).resolve().parents[1] / "modules"


def load(name):
    spec = importlib.util.spec_from_file_location(name, MODULES / ("jwm64-" + name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


XR = """Screen 0: minimum 64 x 64, current 1280 x 800, maximum 8192 x 8192
Virtual-1 connected primary 1280x800+0+0 (0x42) normal (normal left inverted right x axis y axis) 0mm x 0mm
    Transform: 1.000000 0.000000 0.000000
  1280x800 (0x42) 83.500MHz *current +preferred
  1024x768 (0x24) 65.000MHz
Virtual-2 disconnected (normal left inverted right x axis y axis)
"""


class Lightweight(unittest.TestCase):
    def test_fresh_desktop_defaults(self):
        shared = (MODULES / 'software.sh').read_text()
        self.assertIn('font-wqy-zenhei', shared.split('configure() {')[0])
        self.assertIn('font-wqy-zenhei', shared.split('configure() {')[1])
        self.assertIn('Net/ThemeName "Adwaita"', (MODULES / 'jwm-autostart.sh').read_text())
        self.assertEqual(load('settings').choices()['Theme'][0], 'Adwaita')

    def test_tone(self):
        data = list(struct.iter_unpack('<hh', load('volume').tone()))
        self.assertEqual(len(data), 19200)
        self.assertEqual(data[0], (0, 0))
        self.assertEqual(data[-1], (0, 0))
        self.assertTrue(all(l == r and abs(l) <= 6400 for l, r in data))
        self.assertEqual(sum(a[0] <= 0 < b[0] for a, b in zip(data, data[1:])), 176)

    def test_display(self):
        s = load('settings')
        self.assertEqual(s.screen(XR), ('Virtual-1', ['1280x800', '1024x768'], '1280x800', 100))
        self.assertEqual(s.screen(XR.replace('1.000000', '0.800000'))[-1], 125)
        for text in ['', XR + XR, XR.replace(' normal (', ' left (')]:
            with self.assertRaises(ValueError):
                s.screen(text)

    def test_display_restore(self):
        s = load('settings')
        with tempfile.TemporaryDirectory() as d:
            s.CONFIG = Path(d)
            s.DISPLAY = s.CONFIG / 'display.json'
            s.save(s.DISPLAY, '{"output":"Virtual-1","mode":"1024x768","scale":125}')
            s.command = Mock()
            s.state = Mock(side_effect=[s.screen(XR), s.screen(XR), ('Virtual-1', [], '1024x768', 125)])
            s.restore()
            self.assertEqual(s.command.call_args_list[0].args[-2:], ('--mode','1024x768'))
            self.assertEqual(s.command.call_args_list[1].args[-1], '0.800000x0.800000')
            s.state = Mock(return_value=s.screen(XR.replace('Virtual-1','HDMI-1')))
            s.restore()
            self.assertEqual(s.command.call_count, 3)
            s.command.assert_called_with('xrefresh', '-none')

    def test_display_reject_timeout_and_keep(self):
        for response in ['keep', 'reject', 'timeout', 'driver error']:
            s = load('settings')
            s.set_mode = Mock()
            s.save = Mock()
            root = Mock()
            with patch.object(s,'tk') as tk, patch.object(s,'ttk') as ttk:
                dialog = tk.Toplevel.return_value
                tk.BooleanVar.return_value.get.return_value = response == 'keep'
                if response == 'timeout':
                    dialog.after.side_effect = lambda ms, func, n: func(n)
                if response == 'driver error':
                    s.set_mode.side_effect = [ValueError('driver'), None]
                    with self.assertRaises(ValueError):
                        s.preview(root, 'V', '1280x800', 100, '1024x768', 125)
                else:
                    s.preview(root, 'V', '1280x800', 100, '1024x768', 125)
                if response == 'timeout':
                    self.assertEqual(dialog.after.call_count, 15)
                    dialog.destroy.assert_called_once()
                if response == 'keep':
                    s.save.assert_called_once()
                    self.assertEqual(s.set_mode.call_count, 1)
                else:
                    s.save.assert_not_called()
                    s.set_mode.assert_called_with('V','1280x800',100)

    def test_menu(self):
        tree = ET.parse(MODULES/'jwm64.jwmrc')
        self.assertIn('--jwm', tree.find('.//Dynamic').text)
        commands = [p.text for p in tree.findall('.//Program')]
        for name in ['alpine-desktop-software','jwm-settings controls','jwm-settings display',
                     'ul-network','ul-volume']:
            self.assertIn(name, commands)
        self.assertTrue(any('alpine-desktop-update' in cmd for cmd in commands))
        self.assertNotIn('pavucontrol',commands)

    def test_wifi(self):
        script = (MODULES/'jwm64.sh').read_text()
        self.assertIn('EnableNetworkConfiguration=true',script)
        self.assertIn('NameResolvingService=resolvconf',script)
        self.assertIn('openresolv',script)
        self.assertIn('rc-update add iwd default',script)

    def test_wifi_uses_installed_repository_architecture(self):
        wifi = load('wifi')
        for arch in ('x86', 'x86_64'):
            with self.subTest(arch=arch):
                wifi.call = Mock(side_effect=[(arch + '\n').encode(), b'inet ', b'via', b''])
                self.assertTrue(wifi.online('wlan0'))
                wifi.call.assert_any_call('apk', '--print-arch')
                self.assertTrue(wifi.call.call_args.args[-1].endswith('/main/' + arch + '/APKINDEX.tar.gz'))
        wifi.call = Mock(return_value=b'unsupported')
        self.assertFalse(wifi.online('wlan0'))
        wifi.call.assert_called_once_with('apk', '--print-arch')

    def test_wifi_profile(self):
        from iso.installer import wifi_config
        wifi = load('wifi')
        text = wifi_config(b'testnet', 'example123', 'wpa2')
        name, content = wifi.profile(text)
        self.assertEqual(name, 'testnet.psk')
        self.assertIn('PreSharedKey=' + text.split('psk=')[1].splitlines()[0], content)
        self.assertNotIn('example123', content)
        for malformed in (text + text, text.replace('test', 'x') + '#', text.replace('psk=', 'other=')):
            with self.assertRaises(ValueError):
                wifi.profile(malformed)
        name, content = wifi.profile(wifi_config(b'a/b', ' example 123', 'wpa3'))
        self.assertEqual(name, '=612f62.psk')
        self.assertIn(r'Passphrase=\sexample\s123', content)

    def test_wifi_switch(self):
        for connected in [True, False]:
            wifi = load('wifi')
            with tempfile.TemporaryDirectory() as d:
                base = Path(d)
                wifi.SOURCE = base/'wpa.conf'
                wifi.SOURCE.write_text('original')
                wifi.INTERFACES = base/'interfaces'
                wifi.INTERFACES.write_bytes(b'before')
                target = base/'test.psk'
                backup = base/'private'
                backup.mkdir()
                wifi.call = Mock()
                wifi.online = Mock(return_value=connected)
                with patch.object(wifi.tempfile, 'mkdtemp', return_value=str(backup)), \
                        patch.object(wifi.subprocess, 'run', return_value=Mock(returncode=1)):
                    status = wifi.switch('wlan0', target, 'settings', b'changed')
                self.assertEqual(status == 0, connected)
                self.assertEqual(target.exists(), connected)
                self.assertEqual(wifi.SOURCE.exists(), not connected)
                self.assertEqual(wifi.INTERFACES.read_bytes(), b'changed' if connected else b'before')
                if not connected:
                    wifi.call.assert_any_call('ifup', 'wlan0')
                    wifi.call.assert_any_call('rc-service', 'wpa_supplicant', 'start')

    def test_no_redundant_mode(self):
        s = load('settings')
        s.state = Mock(return_value=s.screen(XR))
        s.command = Mock()
        s.set_mode('Virtual-1', '1280x800', 100)
        s.command.assert_not_called()
