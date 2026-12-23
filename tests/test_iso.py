import unittest
import shutil,tempfile
from pathlib import Path
from build.distribution import validate_distribution

class IsoProfileTests(unittest.TestCase):
    def test_profile_inherits_native_standard(self):
        root=Path(__file__).resolve().parents[1]
        profile=(root/'iso/mkimg.desktop.sh').read_text()
        self.assertIn('profile_standard',profile)
        self.assertIn('TEST_ONLY',profile)
        self.assertNotIn('modloop_sign=no',profile)
        self.assertNotIn('setup-disk',profile)
        self.assertNotIn('setup-alpine',profile)
        self.assertNotIn('--allow-untrusted',profile)
    def test_helper_has_no_install_or_network_activation(self):
        text=(Path(__file__).resolve().parents[1]/'iso/desktop-media.sh').read_text()
        for forbidden in ('setup-disk','setup-alpine','mkfs','wipefs','network.sh activate','reboot','eval '):self.assertNotIn(forbidden,text)
        self.assertIn('/usr/bin/python3 -I',text)
    def test_one_command_setup_only_chains_native_steps_and_validates_input(self):
        import os,subprocess
        root=Path(__file__).resolve().parents[1]
        text=(root/'iso/desktop-media.sh').read_text()
        setup=text.split('    setup)')[1].split('    *)')[0]
        # Signed media packages only, verified copy, native desktop command, verified bootstrap.
        for required in ('apk --no-network --repository','install-local.py','setup-desktop xfce','setup-desktop lxqt','setup-desktop mate','bootstrap.py" --offline','--action configure'):
            self.assertIn(required,setup)
        for forbidden in ('--allow-untrusted','http','| sh','activate'):self.assertNotIn(forbidden,setup)
        if os.name=='nt':return
        self.assertIn('xfce|lxqt|openbox|mate|jwm)',setup)
        self.assertIn('[ "$profile" != lxqt ] && [ "$profile" != jwm ]',setup)
        self.assertNotIn('setup-desktop jwm',setup)
        # 32-bit x86: other desktops stop before any package is installed.
        self.assertLess(setup.index('only lxqt and jwm'),setup.index('apk --no-network'))
        for arguments,code in ((['setup'],2),(['setup','gnome'],2),(['setup','xfce','eth0','extra'],2)):
            p=subprocess.run(['sh',str(root/'iso/desktop-media.sh')]+arguments,capture_output=True,text=True,timeout=10)
            self.assertEqual(p.returncode,code,p.stderr)
    def test_live_start_runs_once_and_never_installs(self):
        root=Path(__file__).resolve().parents[1]
        text=(root/'iso/live-start.sh').read_text()
        # Regression: Alpine's installer re-enters the runlevels, which ran this
        # script again and switched the screen away from the running installer.
        guard=text.index('pgrep -f /usr/local/bin/alpine-desktop-installer');first_action=text.index('setup-devd udev')
        self.assertLess(guard,first_action)
        self.assertLess(text.index('/run/alpine-desktop-live.auto'),first_action)
        self.assertIn('alpine-desktop-live auto',(root/'iso/genapkovl-desktop.sh').read_text())
        # Regression: X started before the graphics device was ready ("no screens found").
        self.assertIn('udevadm settle',text)
        self.assertIn('[ "$attempt" -ge 4 ]',text)
        self.assertLess(text.index('udevadm settle'),text.index('xinit /usr/bin/python3'))
        # Regression: on some starts the graphics driver was never loaded and all
        # four attempts failed; udev is asked to announce the PCI devices again.
        reload='udevadm trigger --action=add --subsystem-match=pci'
        self.assertIn('if [ ! -e /dev/dri/card0 ]; then',text)
        self.assertLess(text.index(reload),text.index('xinit /usr/bin/python3'))
        code=[line for line in text.splitlines() if not line.lstrip().startswith('#') and 'tell ' not in line]
        for forbidden in ('setup-alpine','setup-disk','mkfs','wipefs','reboot','apk add'):self.assertNotIn(forbidden,'\n'.join(code))
        installer=(root/'iso/installer.py').read_text()
        self.assertIn("PROFILES = {'xfce': 'XFCE', 'lxqt': 'LXQt', 'openbox': 'Openbox Lite', 'mate': 'MATE', 'jwm': 'JWM Ultralight'}",installer)
    def test_no_desktop_in_live_world(self):
        text=(Path(__file__).resolve().parents[1]/'iso/genapkovl-desktop.sh').read_text()
        for forbidden in ('xfce4-session','lxqt-session','openbox','firefox','falkon'):self.assertNotIn(forbidden,text)
    def test_test_identity_and_exact_source_required(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)
            for name in ('bootstrap.py','release.json','release.minisig','desktop.tar'):shutil.copyfile(root/'tests/fixtures/test-release'/name,directory/name)
            self.assertEqual(validate_distribution(directory,root/'bootstrap.py')['identity'],'TEST_ONLY')
            p=directory/'bootstrap.py';original=p.read_bytes()
            p.write_bytes(original.replace(b"IDENTITY = 'TEST_ONLY'",b"IDENTITY = 'UNOFFICIAL'"))
            self.assertEqual(validate_distribution(directory,root/'bootstrap.py')['identity'],'UNOFFICIAL')
            p.write_bytes(original.replace(b"IDENTITY = 'TEST_ONLY'",b"IDENTITY = 'PRODUCTION'"))
            self.assertEqual(validate_distribution(directory,root/'bootstrap.py')['identity'],'PRODUCTION')
            p.write_bytes(original.replace(b"IDENTITY = 'TEST_ONLY'",b"IDENTITY = 'UNPROVISIONED'"))
            with self.assertRaises(ValueError):validate_distribution(directory,root/'bootstrap.py')
            p.write_bytes(original+b'\nprint("unexpected customization")\n')
            with self.assertRaises(ValueError):validate_distribution(directory,root/'bootstrap.py')
            p.write_bytes(original)
            (directory/'unexpected').write_bytes(b'x')
            with self.assertRaises(ValueError):validate_distribution(directory,root/'bootstrap.py')

if __name__=='__main__':unittest.main()
