import os,json,subprocess,tempfile,unittest,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipIf(os.name=='nt','POSIX shell fixture')
class LXQtEntryTests(unittest.TestCase):
    def run_entry(self,action='configure',uid='0',failure='',session=False,desktop='LXQt',native_bus=False,custom_entry=False,arch='x86_64',profile='lxqt'):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'modules').mkdir();(d/'bin').mkdir()
            self.assertTrue((ROOT/'setup-lxqt.sh').exists(),'LXQt entry point missing')
            for path in ['setup-lxqt.sh','modules/desktop.sh']:
                data=(ROOT/path).read_text().replace('/etc/alpine-release',str(d/'release')).replace('/usr/share/xsessions',str(d/'xsessions')).replace('/usr/local/lib',str(d/'local-lib'))
                (d/path).write_text(data)
            (d/'xsessions').mkdir();(d/'local-lib').mkdir();(d/'modules/network-interfaces.awk').write_text('# fixture')
            native=d/'xsessions/lxqt.desktop';native.write_text('native entry preserved\n')
            template=ROOT/'modules/lxqt-completed.desktop'
            if template.exists():(d/'modules/lxqt-completed.desktop').write_bytes(template.read_bytes())
            if custom_entry:(d/'xsessions/lxqt-completed.desktop').write_text('custom entry\n')
            (d/'release').write_text('3.24.4\n')
            for name in ['network','audio','storage','memory','software','jwm']:
                (d/'modules'/f'{name}.sh').write_text('echo "'+name+' $*" >> "$CALLS"\n'+('exit 42' if name==failure else 'exit 0'))
            mocks={'id':'echo '+uid,'ip':'echo "default via 10.0.2.2 dev eth0"','apk':'if [ "$1" = --print-arch ]; then echo '+arch+'; fi','loginctl':'exit 1','nc':'exit 0','wget':'exit 0','nslookup':'exit 0','nmcli':'echo "100 (connected)"','pgrep':'exit 1'}
            for name,body in mocks.items():
                p=d/'bin'/name;p.write_text('#!/bin/sh\n'+body+'\n');p.chmod(0o755)
            env={**os.environ,'PATH':str(d/'bin')+':'+os.environ['PATH'],'CALLS':str(d/'calls'),'HOME':str(d)}
            env.pop('XDG_SESSION_ID',None);env.pop('DBUS_SESSION_BUS_ADDRESS',None)
            if session:
                (d/'bin'/'loginctl').write_text('#!/bin/sh\nprintf "%s\\n" User=1001 Active=yes Remote=no Type=x11 Service=sddm\n')
                env.update(XDG_SESSION_ID='c2',DBUS_SESSION_BUS_ADDRESS='unix:path=/tmp/test-bus',XDG_CURRENT_DESKTOP=desktop)
            if native_bus:
                env.pop('DBUS_SESSION_BUS_ADDRESS',None)
                runtime=d/'runtime';runtime.mkdir(mode=0o700)
                env['XDG_RUNTIME_DIR']=str(runtime)
                with socket.socket(socket.AF_UNIX) as bus:bus.bind(str(runtime/'bus'))
                (d/'bin'/'stat').write_text('#!/bin/sh\nif [ "$2" = "%u:%a" ]; then echo 1001:700; else echo 1001; fi\n')
                (d/'bin'/'stat').chmod(0o755)
            command=['sh',str(d/'setup-lxqt.sh')] if profile=='lxqt' else ['sh',str(d/'modules/desktop.sh'),profile]
            r=subprocess.run(command+[action,'eth0'],env=env,text=True,capture_output=True,timeout=10)
            self.assertEqual(native.read_text(),'native entry preserved\n')
            if custom_entry:self.assertEqual((d/'xsessions/lxqt-completed.desktop').read_text(),'custom entry\n')
            return r,(d/'calls').read_text().splitlines() if (d/'calls').exists() else []
    def test_root_stages_and_uses_native_storage_profile(self):
        r,calls=self.run_entry();self.assertEqual(r.returncode,42,r.stderr)
        self.assertEqual(calls,['network stage eth0','audio configure','storage configure --profile lxqt','memory configure','software configure'])
    def test_32_bit_x86_runs_the_same_steps_for_lxqt(self):
        r,calls=self.run_entry(arch='x86');self.assertEqual(r.returncode,42,r.stderr)
        self.assertEqual(calls,['network stage eth0','audio configure','storage configure --profile lxqt','memory configure','software configure'])
    def test_32_bit_x86_refuses_every_other_desktop_before_changes(self):
        for profile in ('openbox','mate'):
            with self.subTest(profile=profile):
                r,calls=self.run_entry(arch='x86',profile=profile)
                self.assertEqual(r.returncode,42);self.assertEqual(calls,[])
                self.assertIn('UNVERIFIED: requires',r.stdout)
    def test_r3_jwm_uses_alsa_and_iwd_on_both_architectures(self):
        for arch in ('x86', 'x86_64'):
            with self.subTest(arch=arch):
                r, calls = self.run_entry(arch=arch, profile='jwm')
                self.assertEqual(r.returncode, 42, r.stderr)
                self.assertEqual(calls, ['jwm system', 'storage configure --profile jwm',
                                         'memory configure', 'software configure'])

    def test_another_architecture_is_still_refused(self):
        r,calls=self.run_entry(arch='aarch64')
        self.assertEqual(r.returncode,42);self.assertEqual(calls,[])
    def test_native_lxqt_entry_has_graphical_bus_lifetime(self):
        path=ROOT/'modules/lxqt-completed.desktop'
        self.assertTrue(path.is_file())
        self.assertIn('Exec=/usr/bin/dbus-run-session -- /usr/bin/startlxqt',path.read_text())
        r,_=self.run_entry()
        self.assertIn('select LXQt (completed)',r.stdout)
    def test_custom_completed_session_defers_before_changes(self):
        r,calls=self.run_entry(custom_entry=True)
        self.assertEqual(r.returncode,42)
        self.assertEqual(calls,[])
        self.assertIn('custom LXQt login entry',r.stdout)
    def test_deferral_stops_later_steps(self):
        r,calls=self.run_entry(failure='audio');self.assertEqual(r.returncode,42)
        self.assertEqual(calls,['network stage eth0','audio configure'])
    def test_kept_memory_settings_do_not_stop_setup(self):
        r,calls=self.run_entry(failure='memory');self.assertEqual(r.returncode,42,r.stderr)
        self.assertEqual(calls[-2:],['memory configure','software configure'])
        self.assertIn('system setup finished. Nothing failed.',r.stdout)
        self.assertIn('memory compression (zram) was not set up',r.stdout)
    def test_user_requires_real_session(self):
        r,calls=self.run_entry(uid='1001');self.assertEqual(r.returncode,42);self.assertEqual(calls,[])
    def test_activation_is_not_supported(self):
        r,calls=self.run_entry('activate');self.assertEqual(r.returncode,2);self.assertEqual(calls,[])
    def test_native_sddm_without_desktop_property(self):
        r,calls=self.run_entry(uid='1001',session=True)
        self.assertEqual(r.returncode,42)
        self.assertEqual(calls,['audio configure'])
    def test_native_runtime_bus_does_not_require_address_export(self):
        r,calls=self.run_entry(uid='1001',session=True,native_bus=True)
        self.assertEqual(r.returncode,42)
        self.assertEqual(calls,['audio configure'])
    def test_other_desktop_is_deferred(self):
        r,calls=self.run_entry(uid='1001',session=True,desktop='XFCE')
        self.assertEqual(r.returncode,42);self.assertEqual(calls,[])
    def test_root_never_certifies_gui_or_browser(self):
        r,_=self.run_entry('verify');d=json.loads(r.stdout)
        self.assertFalse(d['desktop_functionally_verified'])
        self.assertEqual(d['profile'],'lxqt')
        for name in ['session','audio','browser','authorization']:
            self.assertEqual(d['checks'][name]['status'],'UNVERIFIED')
    def test_inspect_does_not_configure(self):
        r,calls=self.run_entry('inspect');self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(calls,['network inspect eth0','audio inspect','storage inspect --profile lxqt','memory inspect'])

if __name__=='__main__':unittest.main()
