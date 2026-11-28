"""MATE entry point: Alpine's own session and LightDM, plus the elogind daemon it leaves out."""
import os,json,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipIf(os.name=='nt','POSIX shell fixture')
class MateEntryTests(unittest.TestCase):
    def run_entry(self,action='configure',uid='0',failure='',session=False,desktop='MATE',elogind='installed',baseline=True,browser_list=None,override=None):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'modules').mkdir();(d/'bin').mkdir()
            for path in ['setup-mate.sh','modules/desktop.sh']:
                data=(ROOT/path).read_text().replace('/etc/alpine-release',str(d/'release')).replace('/usr/share/xsessions',str(d/'xsessions')).replace('/usr/local/lib',str(d/'local-lib')).replace('/etc/xdg',str(d/'xdg')).replace('/usr/share/glib-2.0/schemas',str(d/'schemas'))
                (d/path).write_text(data)
            (d/'schemas').mkdir()
            if override is not None:(d/'schemas/90_alpine-desktop-mate.gschema.override').write_text(override)
            (d/'xsessions').mkdir();(d/'local-lib').mkdir();(d/'modules/network-interfaces.awk').write_text('# fixture')
            (d/'release').write_text('3.24.4\n')
            if browser_list is not None:(d/'xdg').mkdir();(d/'xdg/mate-mimeapps.list').write_text(browser_list)
            for name in ['network','audio','storage','memory','software']:
                (d/'modules'/f'{name}.sh').write_text('echo "'+name+' $*" >> "$CALLS"\n'+('exit 42' if name==failure else 'exit 0'))
            # elogind: installed (and enabled), missing (not installed), or disabled (installed, no runlevel).
            apk='\n'.join(['if [ "$1" = --print-arch ]; then echo x86_64; exit 0; fi',
                'if [ "$1" = info ] && [ "$3" = mate-session-manager ]; then exit '+('0' if baseline else '1')+'; fi',
                'if [ "$1" = info ] && [ "$3" = elogind ]; then exit '+('1' if elogind=='missing' else '0')+'; fi',
                'if [ "$1" = add ]; then echo "apk $*" >> "$CALLS"; fi','exit 0'])
            shown='elogind' if elogind=='installed' else 'lightdm'
            rc='\n'.join(['if [ "$1" = show ]; then echo " '+shown+' | default"; exit 0; fi','echo "rc-update $*" >> "$CALLS"'])
            mocks={'id':'echo '+uid,'ip':'echo "default via 10.0.2.2 dev eth0"','apk':apk,'rc-update':rc,'loginctl':'exit 1','nc':'exit 0','wget':'exit 0','nslookup':'exit 0','nmcli':'echo "100 (connected)"','pgrep':'exit 1',
                # Not in CALLS: records the file-creation mask it was run with.
                'glib-compile-schemas':'umask >> "$CALLS.schemas"; : > "$1/gschemas.compiled"'}
            for name,body in mocks.items():
                p=d/'bin'/name;p.write_text('#!/bin/sh\n'+body+'\n');p.chmod(0o755)
            env={**os.environ,'PATH':str(d/'bin')+':'+os.environ['PATH'],'CALLS':str(d/'calls'),'HOME':str(d)}
            for name in ('XDG_SESSION_ID','DBUS_SESSION_BUS_ADDRESS','XDG_CURRENT_DESKTOP','XDG_RUNTIME_DIR'):env.pop(name,None)
            if session:
                (d/'bin'/'loginctl').write_text('#!/bin/sh\nprintf "%s\\n" User=1001 Active=yes Remote=no Type=x11 Service=lightdm\n')
                env.update(XDG_SESSION_ID='c2',DBUS_SESSION_BUS_ADDRESS='unix:path=/tmp/test-bus',XDG_CURRENT_DESKTOP=desktop)
            r=subprocess.run(['sh',str(d/'setup-mate.sh'),action,'eth0'],env=env,text=True,capture_output=True,timeout=10)
            self.assertEqual(list((d/'xsessions').iterdir()),[],'MATE adds no login entry')
            written=d/'xdg/mate-mimeapps.list';self.browser_list=written.read_text() if written.exists() else None
            written=d/'schemas/90_alpine-desktop-mate.gschema.override';self.override=written.read_text() if written.exists() else None
            compiled=Path(str(d/'calls')+'.schemas');self.compiled=compiled.read_text().split() if compiled.exists() else []
            return r,(d/'calls').read_text().splitlines() if (d/'calls').exists() else []
    def test_root_runs_the_shared_steps_with_the_mate_storage_profile(self):
        r,calls=self.run_entry();self.assertEqual(r.returncode,42,r.stderr)
        self.assertEqual(calls,['network stage eth0','audio configure','storage configure --profile mate','memory configure','software configure'])
        self.assertIn('system setup finished. Nothing failed.',r.stdout)
    def test_root_makes_firefox_the_default_browser_for_mate_only(self):
        r,_=self.run_entry();self.assertIn('PASS: Firefox is the default web browser for MATE sessions',r.stdout)
        self.assertIn('[Default Applications]\n',self.browser_list)
        for mime in ('text/html','application/xhtml+xml','x-scheme-handler/http','x-scheme-handler/https'):
            self.assertIn(mime+'=firefox.desktop\n',self.browser_list)
        again,_=self.run_entry(browser_list=self.browser_list)
        self.assertIn('PASS: Firefox is the default web browser',again.stdout)
    def test_custom_default_applications_are_kept_and_setup_continues(self):
        r,calls=self.run_entry(browser_list='[Default Applications]\ntext/html=other.desktop\n')
        self.assertEqual(self.browser_list,'[Default Applications]\ntext/html=other.desktop\n')
        self.assertIn('custom MATE default applications kept',r.stdout)
        self.assertEqual(calls[-1],'software configure');self.assertIn('Nothing failed.',r.stdout)
    def test_root_turns_off_mates_placeholder_x_resources_by_default(self):
        # Hardware report 2026-11-27: Tk refused the color name "BACKGROUND".
        r,calls=self.run_entry();self.assertIn('PASS: MATE no longer publishes placeholder X resources',r.stdout)
        self.assertIn('[org.mate.SettingsDaemon.plugins.xrdb]\nactive=false\n',self.override)
        self.assertEqual(self.compiled,['0022'],'compiled once, readable by every user')
        self.assertEqual(calls[-1],'software configure')
    def test_a_custom_settings_default_is_kept_and_setup_continues(self):
        r,calls=self.run_entry(override='[org.mate.SettingsDaemon.plugins.xrdb]\nactive=true\n')
        self.assertEqual(self.override,'[org.mate.SettingsDaemon.plugins.xrdb]\nactive=true\n')
        self.assertEqual(self.compiled,[]);self.assertIn('custom MATE settings default kept',r.stdout)
        self.assertEqual(calls[-1],'software configure');self.assertIn('Nothing failed.',r.stdout)
    def test_inspect_and_user_runs_write_no_settings_default(self):
        self.run_entry('inspect');self.assertIsNone(self.override);self.assertEqual(self.compiled,[])
        self.run_entry(uid='1001',session=True);self.assertIsNone(self.override)
    def test_inspect_and_user_runs_write_no_browser_default(self):
        self.run_entry('inspect');self.assertIsNone(self.browser_list)
        self.run_entry(uid='1001',session=True);self.assertIsNone(self.browser_list)
    def test_missing_elogind_is_installed_and_enabled_first(self):
        r,calls=self.run_entry(elogind='missing');self.assertEqual(r.returncode,42,r.stdout+r.stderr)
        self.assertEqual(calls[:3],['apk add elogind','rc-update add elogind default','network stage eth0'])
    def test_installed_but_disabled_elogind_is_only_enabled(self):
        r,calls=self.run_entry(elogind='disabled');self.assertEqual(r.returncode,42,r.stdout+r.stderr)
        self.assertEqual(calls[:2],['rc-update add elogind default','network stage eth0'])
    def test_requires_alpines_own_mate_baseline(self):
        r,calls=self.run_entry(baseline=False);self.assertEqual(r.returncode,42)
        self.assertEqual(calls,[]);self.assertIn('native Alpine v3.24 x86_64 mate baseline',r.stdout)
    def test_deferral_stops_later_steps(self):
        r,calls=self.run_entry(failure='audio');self.assertEqual(r.returncode,42)
        self.assertEqual(calls,['network stage eth0','audio configure'])
    def test_user_requires_real_session(self):
        r,calls=self.run_entry(uid='1001');self.assertEqual(r.returncode,42);self.assertEqual(calls,[])
    def test_user_in_a_mate_session_registers_audio_only(self):
        r,calls=self.run_entry(uid='1001',session=True);self.assertEqual(r.returncode,42)
        self.assertEqual(calls,['audio configure'])
    def test_other_desktop_is_deferred(self):
        r,calls=self.run_entry(uid='1001',session=True,desktop='XFCE')
        self.assertEqual(r.returncode,42);self.assertEqual(calls,[])
    def test_activation_is_not_supported(self):
        r,calls=self.run_entry('activate');self.assertEqual(r.returncode,2);self.assertEqual(calls,[])
    def test_root_never_certifies_gui_or_browser(self):
        r,_=self.run_entry('verify');d=json.loads(r.stdout)
        self.assertFalse(d['desktop_functionally_verified']);self.assertEqual(d['profile'],'mate')
        for name in ['session','audio','browser','authorization']:
            self.assertEqual(d['checks'][name]['status'],'UNVERIFIED')
    def test_inspect_does_not_configure(self):
        r,calls=self.run_entry('inspect');self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(calls,['network inspect eth0','audio inspect','storage inspect --profile mate','memory inspect'])

if __name__=='__main__':unittest.main()
