"""Nonprivileged entry-point contract tests; native module boundaries mocked."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipIf(os.name=='nt','POSIX entry-point fixtures require Linux')
class EntryTests(unittest.TestCase):
    def run_entry(self,action='configure',uid='0',failure='',code=1,nm='100 (connected)'):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); (base/'modules').mkdir(); (base/'bin').mkdir()
            source=ROOT/'setup-xfce.sh'
            self.assertTrue(source.exists(),'integrated entry point is missing')
            (base/'setup-xfce.sh').write_text(source.read_text().replace('/etc/alpine-release',str(base/'release')).replace('/usr/local/lib',str(base/'local-lib')))
            (base/'release').write_text('3.24.4\n')
            (base/'local-lib').mkdir();(base/'modules/network-interfaces.awk').write_text('# fixture')
            for name in ('network','audio','storage','memory','software'):
                (base/'modules'/f'{name}.sh').write_text(f'echo "{name} $1" >> "$CALLS"\n'+(f'exit {code}\n' if name==failure else 'echo "PASS: native check"\n'))
            commands={'id':f'echo {uid}','apk':'exit 0','nmcli':'echo "'+nm+'"','ip':'echo "default via 10.0.2.2 dev eth0"','pgrep':'exit 1','loginctl':'exit 1'}
            commands['apk']='if [ "$1" = --print-arch ]; then echo x86_64; fi\nexit 0'
            for name in ('nc','wget','nslookup'):commands[name]='exit 0'
            for name,body in commands.items():
                p=base/'bin'/name;p.write_text('#!/bin/sh\n'+body+'\n');p.chmod(0o755)
            env={**os.environ,'PATH':str(base/'bin')+':'+os.environ['PATH'],'CALLS':str(base/'calls'),'HOME':str(base)}
            env.pop('XDG_SESSION_ID',None);env.pop('DBUS_SESSION_BUS_ADDRESS',None)
            p=subprocess.run(['sh',str(base/'setup-xfce.sh'),action,'eth0'],env=env,text=True,capture_output=True,timeout=15)
            calls=(base/'calls').read_text().splitlines() if (base/'calls').exists() else []
            p.kept=sorted(f.name for f in (base/'local-lib').rglob('*') if f.is_file())
            return p,calls
    def test_root_stages_without_activating(self):
        p,calls=self.run_entry();self.assertEqual(p.returncode,42,p.stderr)
        self.assertEqual(calls,['network stage','audio configure','storage configure','memory configure','software configure'])
        self.assertIn('ordinary',p.stdout)
    def test_person_is_told_plainly_that_setup_finished_and_what_is_left(self):
        p,calls=self.run_entry(nm='30 (disconnected)');self.assertEqual(p.returncode,42,p.stderr)
        self.assertIn('system setup finished. Nothing failed.',p.stdout)
        self.assertIn('Reboot this computer',p.stdout)
        self.assertIn('not an error',p.stdout)
        # One command replaces the pasted Python block; it is printed, never run.
        self.assertIn('/alpine-desktop/network.sh activate eth0',p.stdout)
        self.assertEqual(p.kept,['network-interfaces.awk','network.sh'])
        self.assertNotIn('network activate',calls)
    def test_no_activation_step_is_offered_when_already_managed(self):
        p,calls=self.run_entry();self.assertEqual(p.returncode,42,p.stderr)
        self.assertIn('Nothing failed.',p.stdout)
        self.assertNotIn('activate eth0',p.stdout)
        self.assertEqual(p.kept,[])
    def test_person_is_told_plainly_when_setup_failed_or_stopped(self):
        p,calls=self.run_entry(failure='audio');self.assertEqual(p.returncode,1)
        self.assertIn('Setup did NOT finish: the audio step failed (exit 1)',p.stdout)
        self.assertNotIn('Nothing failed',p.stdout)
        p,calls=self.run_entry(failure='network',code=42);self.assertEqual(p.returncode,42)
        self.assertIn('Setup stopped at the network step',p.stdout)
        self.assertNotIn('Nothing failed',p.stdout)
    def test_kept_memory_settings_do_not_stop_setup(self):
        # Without zram the desktop still works, so a memory deferral must not
        # leave the computer without "Software and updates" or the summary.
        p,calls=self.run_entry(failure='memory',code=42);self.assertEqual(p.returncode,42,p.stderr)
        self.assertEqual(calls,['network stage','audio configure','storage configure','memory configure','software configure'])
        self.assertIn('system setup finished. Nothing failed.',p.stdout)
        self.assertIn('memory compression (zram) was not set up',p.stdout)
        self.assertNotIn('Setup stopped',p.stdout)
        p,_=self.run_entry();self.assertNotIn('memory compression',p.stdout)
    def test_memory_failure_still_stops_setup(self):
        p,calls=self.run_entry(failure='memory');self.assertEqual(p.returncode,1)
        self.assertEqual(calls,['network stage','audio configure','storage configure','memory configure'])
        self.assertIn('Setup did NOT finish: the memory step failed (exit 1)',p.stdout)
    def test_failure_stops_later_modules(self):
        p,calls=self.run_entry(failure='audio');self.assertEqual(p.returncode,1)
        self.assertEqual(calls,['network stage','audio configure'])
    def test_deferral_not_success(self):
        p,calls=self.run_entry(failure='network',code=42);self.assertEqual(p.returncode,42)
        self.assertEqual(calls,['network stage'])
    def test_user_without_graphical_session_cannot_configure(self):
        p,calls=self.run_entry(uid='1001');self.assertEqual(p.returncode,42);self.assertEqual(calls,[])
    def test_inspection_only_calls_inspect(self):
        p,calls=self.run_entry('inspect');self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(calls,['network inspect','audio inspect','storage inspect','memory inspect'])
        self.assertIn('configuration inventory',p.stdout)
        self.assertIn('user-service registration',p.stdout)
        self.assertIn('login readiness',p.stdout)
    def test_activation_is_not_an_entry_operation(self):
        p,calls=self.run_entry('activate');self.assertEqual(p.returncode,2);self.assertEqual(calls,[])
    def test_root_json_never_certifies_desktop(self):
        p,_=self.run_entry('verify');d=json.loads(p.stdout)
        self.assertFalse(d['desktop_functionally_verified'])
        self.assertEqual(d['checks']['graphical_authorization']['status'],'UNVERIFIED')
        self.assertEqual(d['checks']['audio_session']['status'],'UNVERIFIED')
        for item in d['checks'].values():
            self.assertIn(item['status'],('PASS','FAIL','UNVERIFIED','N/A'))
            self.assertTrue(item['explanation']);self.assertTrue(item['evidence'])
    def test_verify_preserves_module_deferral(self):
        p,_=self.run_entry('verify',failure='storage',code=42)
        self.assertEqual(json.loads(p.stdout)['checks']['storage_service']['status'],'UNVERIFIED')
    def test_verify_failure_not_masked_by_later_checks(self):
        p,_=self.run_entry('verify',failure='storage')
        self.assertEqual(p.returncode,1)
        self.assertEqual(json.loads(p.stdout)['checks']['storage_service']['status'],'FAIL')

if __name__=='__main__':unittest.main()
