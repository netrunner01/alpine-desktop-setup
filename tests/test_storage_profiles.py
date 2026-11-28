"""Narrow LXQt storage compatibility; retain the default XFCE contract."""
import os,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipIf(os.name=='nt','POSIX shell fixture')
class ProfileStorageTests(unittest.TestCase):
    def run_shell(self,body):
        source=(ROOT/'modules/storage.sh').read_text().split('# Dispatch')[0]
        with tempfile.TemporaryDirectory() as d:
            for p in ('/etc/','/usr/','/sys/'):source=source.replace(p,d+p)
            return subprocess.run(['sh'],input=source+'\n'+body,text=True,capture_output=True,env={**os.environ,'HOME':d},timeout=3)
    def test_lxqt_keeps_native_agent_and_file_manager(self):
        p=self.run_shell('select_profile lxqt || exit; apk() { echo "$3"; }; packages')
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn('pcmanfm-qt',p.stdout);self.assertIn('lxqt-policykit',p.stdout)
        self.assertNotIn('thunar',p.stdout);self.assertNotIn('xfce-polkit',p.stdout)
    def test_native_lxqt_agent_is_not_a_conflict(self):
        p=self.run_shell('select_profile lxqt || exit; apk() { [ "$3" = lxqt-policykit ]; }; conflicts')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_lxqt_rejects_competing_xfce_agent(self):
        p=self.run_shell('select_profile lxqt || exit; apk() { [ "$3" = xfce-polkit ]; }; conflicts')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_unsupported_profile_cannot_install(self):
        p=self.run_shell('select_profile gnome')
        self.assertEqual(p.returncode,2)
    def test_default_retains_xfce_dependencies(self):
        p=self.run_shell('apk() { echo "$3"; }; packages')
        self.assertEqual(p.returncode,0)
        self.assertIn('thunar-volman',p.stdout);self.assertIn('xfce-polkit',p.stdout)
    def test_openbox_uses_gtk_file_manager_and_selected_agent(self):
        p=self.run_shell('select_profile openbox || exit; apk() { echo "$3"; }; packages')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('pcmanfm',p.stdout);self.assertIn('polkit-gnome',p.stdout)
        self.assertNotIn('thunar',p.stdout);self.assertNotIn('lxqt-policykit',p.stdout)
    def test_mate_uses_its_own_file_manager_and_agent(self):
        p=self.run_shell('select_profile mate || exit; apk() { echo "$3"; }; packages')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('caja',p.stdout);self.assertIn('mate-polkit',p.stdout);self.assertIn('polkit-elogind',p.stdout)
        self.assertNotIn('thunar',p.stdout);self.assertNotIn('polkit-gnome',p.stdout)
    def test_native_mate_agent_is_not_a_conflict(self):
        p=self.run_shell('select_profile mate || exit; apk() { [ "$3" = mate-polkit ]; }; conflicts')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_mate_agent_is_still_a_conflict_elsewhere(self):
        p=self.run_shell('select_profile xfce || exit; apk() { [ "$3" = mate-polkit ]; }; conflicts')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)

if __name__=='__main__':unittest.main()
