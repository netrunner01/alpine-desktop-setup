"""Openbox user configuration is additive and never adopts custom files."""
import os,subprocess,tempfile,unittest,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipIf(os.name=='nt','POSIX shell fixture')
class OpenboxTests(unittest.TestCase):
    def fixture(self,body):
        self.assertTrue((ROOT/'modules/openbox.sh').exists(),'Openbox module missing')
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'modules').mkdir();(d/'bin').mkdir()
            for p in ['openbox.sh','openbox-menu.xml','openbox-appmenu.py','openbox-autostart.sh','openbox-lite.desktop']:
                shutil.copyfile(ROOT/'modules'/p,d/'modules'/p)
            source=(d/'modules/openbox.sh').read_text().split('# Dispatch')[0]
            source=source.replace('/usr/share/applications',str(d/'applications'))
            for original,target in [('/etc/alpine-release','release'),('/etc/apk/repositories','repositories'),('/usr/share/xsessions','xsessions'),('/etc/xdg/openbox','xdg-openbox'),('/etc/lightdm','lightdm'),('/usr/local/bin','local-bin')]:
                source=source.replace(original,str(d/target))
            (d/'lightdm').mkdir()
            (d/'xdg-openbox').mkdir()
            (d/'xdg-openbox/menu.xml').write_text('<command>xterm</command>\n')
            (d/'xdg-openbox/autostart').write_text('# stock\n')
            (d/'release').write_text('3.24.4\n');(d/'repositories').write_text('https://example.invalid/alpine/v3.24/main\n')
            (d/'xsessions').mkdir()
            (d/'applications').mkdir();(d/'applications/firefox.desktop').write_text('[Desktop Entry]\nExec=firefox %u\n')
            env={**os.environ,'HOME':tmp,'XDG_CONFIG_HOME':str(d/'config')}
            script=source+'\nDIR="'+str(d/'modules')+'"\n'+'''id() { echo 1001; }
pgrep() { return 1; }
xdg-mime() { if [ "$1" = query ]; then return 0; fi; echo "$*" >> "$HOME/mime-calls"; }
xdg-settings() { echo "$*" >> "$HOME/settings-calls"; }
xfconf-query() { return 0; }
apk() { echo "$*" >> "$HOME/apk-calls"; return 0; }
rc-service() { echo "$*" >> "$HOME/service-calls"; return 0; }
rc-update() { echo "$*" >> "$HOME/runlevel-calls"; if [ "$1" = show ]; then echo ' acpid | default'; fi; return 0; }
timeout() { shift; "$@"; }
'''+body
            script=script.replace('xdg-mime','xdg_mime').replace('xdg-settings','xdg_settings')
            script=script.replace('rc-service','rc_service').replace('rc-update','rc_update')
            script=script.replace('xfconf-query','xfconf_query').replace('setup-xorg-base','setup_xorg_base')
            return subprocess.run(['sh'],input=script,text=True,capture_output=True,env=env,timeout=5)
    def test_creates_menu_with_firefox_and_appearance_controls(self):
        p=self.fixture('cat "$DIR/openbox-menu.xml"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        for name in ['firefox','xfce4-appearance-settings','xfce4-mouse-settings','obconf-qt','pcmanfm','lxterminal']:
            self.assertIn(name,p.stdout)
        self.assertNotIn('falkon',p.stdout.lower())
    def test_menu_offers_display_settings_from_the_installed_settings_package(self):
        # xfce4-display-settings ships in xfce4-settings, which Openbox Lite
        # already installs; xfsettingsd (autostart) reapplies the saved layout.
        import xml.etree.ElementTree as ET
        ns='{http://openbox.org/3.4/menu}'
        items={item.get('label'):item.find('.//'+ns+'command').text for item in ET.parse(ROOT/'modules/openbox-menu.xml').iter(ns+'item') if item.find('.//'+ns+'command') is not None}
        self.assertEqual(items.get('Display'),'xfce4-display-settings')
        self.assertIn('xfce4-settings',(ROOT/'modules/openbox.sh').read_text())
        self.assertIn('xfsettingsd',(ROOT/'modules/openbox-autostart.sh').read_text())
    def test_custom_autostart_is_preserved_before_any_changes(self):
        # System-wide defaults replaced the per-user copies; a user's own files win
        # and the manual user step no longer creates or rejects them.
        p=self.fixture('mkdir -p "$XDG_CONFIG_HOME/openbox"; echo custom > "$XDG_CONFIG_HOME/openbox/autostart"; configure_user || exit; '
            'grep -qx custom "$XDG_CONFIG_HOME/openbox/autostart" && test "$(ls "$XDG_CONFIG_HOME/openbox" | wc -l)" = 1')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def autostart(self,body,vendor='QEMU'):
        # Runs the real login startup file with stub commands first on PATH.
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'bin').mkdir();(d/'applications').mkdir()
            (d/'applications/firefox.desktop').write_text('[Desktop Entry]\n')
            (d/'sys_vendor').write_text(vendor+'\n')
            source=(ROOT/'modules/openbox-autostart.sh').read_text().replace('/usr/share/applications',str(d/'applications'))
            source=source.replace('/sys/class/dmi/id/sys_vendor',str(d/'sys_vendor'))
            (d/'autostart').write_text(source)
            # xfconf-query: "-l" lists shortcuts; a read of one setting ("-p NAME"
            # with no "-s") succeeds only if the test recorded that setting as set.
            stubs={'pgrep':'exit 0','xdg-mime':'if [ "$1" = query ]; then cat "$HOME/mime-current" 2>/dev/null; else echo "$*" >> "$HOME/mime-calls"; fi',
                'xfconf-query':'case "$*" in *" -l") cat "$HOME/shortcuts" 2>/dev/null || exit 1;; *" -s "*) echo "$*" >> "$HOME/xfconf-calls";; '
                    '*) grep -qx -- "$4" "$HOME/settings-present" 2>/dev/null;; esac',
                'xset':'echo "xset $*" >> "$HOME/xfconf-calls"','xsetroot':'exit 0'}
            for name,text in stubs.items():
                path=d/'bin'/name;path.write_text('#!/bin/sh\n'+text+'\n');path.chmod(0o755)
            env={**os.environ,'HOME':tmp,'PATH':str(d/'bin')+':'+os.environ['PATH']}
            return subprocess.run(['sh','-c',body+'\nsh "$HOME/autostart" || exit\ncat "$HOME/mime-calls" "$HOME/xfconf-calls" 2>/dev/null; true'],text=True,capture_output=True,env=env,timeout=5)
    def test_vmware_machine_never_blanks_the_screen(self):
        # Seen in VMware: after the screen blanked it stayed
        # black on wake and only changed patches were redrawn.
        p=self.autostart('',vendor='VMware, Inc.')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('-c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled -n -t bool -s false',p.stdout)
        self.assertIn('xset s off',p.stdout)
    def test_other_machines_keep_normal_blanking(self):
        for vendor in ('QEMU','Dell Inc.','innotek GmbH',''):
            p=self.autostart('',vendor=vendor)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)
            self.assertNotIn('dpms',p.stdout)
            self.assertNotIn('xset',p.stdout)
    def test_vmware_keeps_a_display_power_choice_already_made(self):
        p=self.autostart('echo /xfce4-power-manager/dpms-enabled > "$HOME/settings-present"',vendor='VMware, Inc.')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertNotIn('dpms',p.stdout)
    def test_xset_is_in_the_openbox_package_list(self):
        self.assertRegex((ROOT/'modules/openbox.sh').read_text(),r'for package in openbox [^;]* xset;')
    def test_login_startup_sets_firefox_and_shortcut_policy_for_a_new_user(self):
        p=self.autostart('')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        for mime in ('text/html','application/xhtml+xml','x-scheme-handler/http','x-scheme-handler/https'):
            self.assertIn('default firefox.desktop '+mime,p.stdout)
        self.assertIn('/commands/custom/override -n -t bool -s true',p.stdout)
    def test_login_startup_never_replaces_user_choices(self):
        p=self.autostart('echo custom.desktop > "$HOME/mime-current"; echo "/commands/custom/<Super>e" > "$HOME/shortcuts"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertEqual(p.stdout,'')
    def test_the_earlier_falkon_default_is_moved_to_firefox(self):
        # Falkon was this project's own default until 2026-11-20, so it is not a custom choice.
        p=self.fixture('xdg-mime() { if [ "$1" = query ]; then echo org.kde.falkon.desktop; else echo "$*"; fi; }; configure_user')
        self.assertIn(p.returncode,(0,42),p.stdout+p.stderr)
        self.assertNotIn('custom browser association',p.stdout)
        for mime in ('text/html','application/xhtml+xml','x-scheme-handler/http','x-scheme-handler/https'):
            self.assertIn('default firefox.desktop '+mime,p.stdout)
    def test_system_setup_installs_firefox(self):
        p=self.fixture('id() { echo 0; }; configure_system || exit; cat "$HOME/apk-calls"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('info -e firefox',p.stdout)
        self.assertNotIn('falkon',p.stdout)
    def test_custom_browser_is_deferred(self):
        p=self.fixture('xdg-mime() { echo custom.desktop; }; configure_user')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_symlinked_config_root_and_openbox_are_preserved(self):
        for linked in ('root', 'openbox', 'dangling'):
            with self.subTest(linked=linked):
                setup = 'mkdir "$HOME/target"; echo preserved > "$HOME/target/marker"; '
                if linked == 'root':
                    setup += 'ln -s "$HOME/target" "$XDG_CONFIG_HOME"; '
                elif linked == 'openbox':
                    setup += 'mkdir "$XDG_CONFIG_HOME"; ln -s "$HOME/target" "$XDG_CONFIG_HOME/openbox"; '
                else:
                    setup += 'mkdir "$XDG_CONFIG_HOME"; ln -s "$HOME/absent" "$XDG_CONFIG_HOME/openbox"; '
                # A subshell retains defer's real exit while allowing inspection.
                p=self.fixture(setup+'(configure_user); code=$?; test "$code" = 42 || exit 1; '
                    'test ! -e "$HOME/mime-calls" && test ! -e "$HOME/settings-calls" && '
                    'test ! -e "$HOME/absent" && grep -qx preserved "$HOME/target/marker" && '
                    'test "$(ls -A "$HOME/target" | wc -l)" = 1 && '
                    '(test -L "$XDG_CONFIG_HOME" || test -L "$XDG_CONFIG_HOME/openbox")')
                self.assertEqual(p.returncode,0,p.stdout+p.stderr)
                self.assertIn('symlinked Openbox configuration',p.stdout)
    def test_repeat_retains_user_appearance_and_rc(self):
        p=self.fixture('configure_user || exit; mkdir -p "$XDG_CONFIG_HOME/openbox"; echo custom-decoration >"$XDG_CONFIG_HOME/openbox/rc.xml"; configure_user || exit; grep -qx custom-decoration "$XDG_CONFIG_HOME/openbox/rc.xml"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_no_conflicting_settings_manager(self):
        p=self.fixture('pgrep() { return 0; }; configure_user')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_system_installs_native_bus_session_without_full_desktop(self):
        p=self.fixture('id() { echo 0; }; configure_system || exit; cat "$HOME/xsessions/openbox-lite.desktop"; cat "$HOME/apk-calls"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('dbus-run-session -- /usr/bin/openbox-session',p.stdout)
        self.assertIn('py3-xdg',p.stdout)
        self.assertIn('paper-gtk-theme',p.stdout)
        for forbidden in ('falkon','xfce4-session','lxqt-desktop'):
            self.assertNotIn(forbidden,p.stdout)
    def test_system_defaults_give_every_user_a_menu_and_panel_before_user_setup(self):
        # Regression: first login was a blank screen whose stock menu only
        # offered terminals that are not installed.
        p=self.fixture('id() { echo 0; }; configure_system || exit; cd "$HOME/xdg-openbox"; '
            'cmp menu.xml "$DIR/openbox-menu.xml" && cmp autostart "$DIR/openbox-autostart.sh" && '
            'grep -q lxterminal menu.xml && grep -q tint2 autostart && '
            'grep -q xterm menu.xml.alpine-original && grep -q stock autostart.alpine-original && '
            'test "$(ls | wc -l)" = 6 && test ! -e "$XDG_CONFIG_HOME"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_system_defaults_repeat_without_changes(self):
        p=self.fixture('id() { echo 0; }; configure_system || exit; configure_system || exit; cd "$HOME/xdg-openbox"; '
            'grep -q xterm menu.xml.alpine-original && cmp menu.xml "$DIR/openbox-menu.xml" && test "$(ls | wc -l)" = 6')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_system_defaults_created_when_stock_files_absent(self):
        p=self.fixture('id() { echo 0; }; rm "$HOME"/xdg-openbox/*; configure_system || exit; cd "$HOME/xdg-openbox"; '
            'cmp menu.xml "$DIR/openbox-menu.xml" && cmp autostart "$DIR/openbox-autostart.sh" && test "$(ls | wc -l)" = 4')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_locally_modified_system_menu_is_not_replaced(self):
        p=self.fixture('id() { echo 0; }; apk() { case "$1" in audit) echo "U ${HOME#/}/xdg-openbox/menu.xml";; esac; return 0; }; '
            '(configure_system); code=$?; grep -q xterm "$HOME/xdg-openbox/menu.xml" && '
            'test ! -e "$HOME/xdg-openbox/menu.xml.alpine-original" && test ! -e "$HOME/xsessions/openbox-lite.desktop" && exit "$code"')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
        self.assertIn('custom',p.stdout)
    def test_symlinked_system_menu_is_not_followed(self):
        p=self.fixture('id() { echo 0; }; echo keep > "$HOME/elsewhere"; rm "$HOME/xdg-openbox/menu.xml"; '
            'ln -s "$HOME/elsewhere" "$HOME/xdg-openbox/menu.xml"; (configure_system); code=$?; '
            'grep -qx keep "$HOME/elsewhere" && exit "$code"')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_earlier_project_version_is_updated_but_later_edits_are_kept(self):
        # A file this project installed, unchanged since, is replaced on upgrade.
        p=self.fixture('id() { echo 0; }; cd "$HOME/xdg-openbox"; echo old-project-menu > menu.xml; sha256sum < menu.xml > menu.xml.alpine-desktop-sha256; '
            'configure_system || exit; cmp menu.xml "$DIR/openbox-menu.xml" && test ! -e menu.xml.alpine-original && '
            'test "$(sha256sum < menu.xml)" = "$(cat menu.xml.alpine-desktop-sha256)"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        # The same file edited by someone afterwards is left alone.
        p=self.fixture('id() { echo 0; }; apk() { case "$1" in audit) echo "U ${HOME#/}/xdg-openbox/menu.xml";; esac; return 0; }; '
            'cd "$HOME/xdg-openbox"; echo old-project-menu > menu.xml; sha256sum < menu.xml > menu.xml.alpine-desktop-sha256; echo my-edit >> menu.xml; '
            '(configure_system); code=$?; grep -qx my-edit menu.xml && test ! -e menu.xml.alpine-desktop-new && exit "$code"')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_update_command_installed_and_listed_in_menu(self):
        p=self.fixture('id() { echo 0; }; configure_system || exit; test -x "$HOME/local-bin/alpine-desktop-update" && '
            'sh -n "$HOME/local-bin/alpine-desktop-update" && cat "$HOME/local-bin/alpine-desktop-update" "$DIR/openbox-menu.xml"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('apk update && apk upgrade',p.stdout)
        self.assertIn('-e alpine-desktop-update',p.stdout)
        for forbidden in ('--allow-untrusted','edge','dist-upgrade','--force'):self.assertNotIn(forbidden,p.stdout)
    def test_custom_update_command_is_not_replaced(self):
        p=self.fixture('id() { echo 0; }; mkdir "$HOME/local-bin"; echo mine > "$HOME/local-bin/alpine-desktop-update"; '
            '(configure_system); code=$?; grep -qx mine "$HOME/local-bin/alpine-desktop-update" && exit "$code"')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_missing_openbox_baseline_is_installed_natively_and_enabled(self):
        # Alpine has no setup-desktop profile for Openbox; a person used to type this by hand.
        p=self.fixture('id() { echo 0; }; apk() { case "$1 ${3-}" in "info openbox") return 1;; esac; echo "$*" >> "$HOME/apk-calls"; return 0; }; '
            'setup-xorg-base() { echo "$*" > "$HOME/baseline-call"; }; configure_system || exit; cat "$HOME/baseline-call" "$HOME/runlevel-calls"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        for name in ('openbox','lightdm','lightdm-gtk-greeter','elogind','polkit-elogind','add dbus','add elogind','add lightdm'):
            self.assertIn(name,p.stdout)
    def test_present_baseline_is_not_reinstalled(self):
        p=self.fixture('id() { echo 0; }; setup-xorg-base() { echo called > "$HOME/baseline-call"; }; configure_system || exit; test ! -e "$HOME/baseline-call"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
    def test_failed_baseline_stops_before_any_configuration(self):
        p=self.fixture('id() { echo 0; }; apk() { case "$1 ${3-}" in "info openbox") return 1;; esac; return 0; }; setup-xorg-base() { return 9; }; '
            'configure_system; code=$?; grep -q xterm "$HOME/xdg-openbox/menu.xml" && test ! -e "$HOME/xsessions/openbox-lite.desktop" && exit "$code"')
        self.assertEqual(p.returncode,1,p.stdout+p.stderr)
    def test_login_startup_sets_a_visible_background(self):
        self.assertIn("xsetroot -solid",(ROOT/'modules/openbox-autostart.sh').read_text())
    def test_openbox_lite_is_preselected_at_login(self):
        # Regression: the greeter preselected Alpine's plain Openbox entry.
        p=self.fixture('id() { echo 0; }; configure_system || exit; configure_system || exit; '
            'cat "$HOME/lightdm/lightdm.conf.d/50-openbox-lite.conf"; test "$(ls "$HOME/lightdm/lightdm.conf.d" | wc -l)" = 1')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('[Seat:*]\nuser-session=openbox-lite\n',p.stdout)
    def test_custom_login_default_is_not_replaced_and_nothing_else_changes(self):
        p=self.fixture('id() { echo 0; }; mkdir "$HOME/lightdm/lightdm.conf.d"; '
            'echo custom > "$HOME/lightdm/lightdm.conf.d/50-openbox-lite.conf"; (configure_system); code=$?; '
            'grep -qx custom "$HOME/lightdm/lightdm.conf.d/50-openbox-lite.conf" && grep -q xterm "$HOME/xdg-openbox/menu.xml" && '
            'test ! -e "$HOME/apk-calls" && exit "$code"')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_missing_lightdm_is_reported_not_created(self):
        p=self.fixture('id() { echo 0; }; rmdir "$HOME/lightdm"; configure_system || exit; test ! -e "$HOME/lightdm"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('UNVERIFIED: LightDM is not installed',p.stdout)
    def test_custom_login_entry_is_not_adopted(self):
        p=self.fixture('id() { echo 0; }; echo custom > "$HOME/xsessions/openbox-lite.desktop"; configure_system')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_custom_acpi_configuration_defers_before_stopping_service(self):
        p=self.fixture('apk() { echo "U etc/acpi/PWRF/00000080"; }; configure_power; test ! -e "$HOME/service-calls"')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
    def test_native_acpid_stopped_and_disabled(self):
        p=self.fixture('configure_power || exit; cat "$HOME/service-calls" "$HOME/runlevel-calls"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('acpid stop',p.stdout)
        self.assertIn('del acpid',p.stdout)
    def test_power_audit_includes_protected_configuration(self):
        p=self.fixture('configure_power || exit; cat "$HOME/apk-calls"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('audit --backup --recursive',p.stdout)
    def test_power_actions_use_native_elogind(self):
        import xml.etree.ElementTree as ET
        tree=ET.parse(ROOT/'modules/openbox-menu.xml')
        commands=[node.text for node in tree.iter('{http://openbox.org/3.4/menu}command')]
        self.assertIn('loginctl reboot',commands)
        self.assertIn('loginctl poweroff',commands)
    def test_fresh_settings_does_not_adopt_xfce_application_shortcuts(self):
        p=self.fixture('xfconf-query() { echo "$*" >> "$HOME/xfconf-calls"; }; configure_user || exit; cat "$HOME/xfconf-calls"')
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        self.assertIn('/commands/custom/override',p.stdout)
        self.assertIn('-t bool -s true',p.stdout)
    def test_existing_shortcuts_defer_without_reset_or_mime_changes(self):
        p=self.fixture('xfconf-query() { echo "/commands/custom/<Super>e"; }; configure_user')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
        self.assertIn('shortcut',p.stdout)
    def test_explicit_default_shortcut_policy_is_preserved(self):
        p=self.fixture('xfconf-query() { case "$*" in *" -l") echo /commands/custom/override;; *) echo false;; esac; }; configure_user')
        self.assertEqual(p.returncode,42,p.stdout+p.stderr)
