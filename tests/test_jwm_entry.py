"""JWM Ultralight: system defaults are additive, never adopt custom files, and start each part once."""
import hashlib
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('appmenu', ROOT / 'modules/openbox-appmenu.py')
appmenu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appmenu)
JWMRC = ET.parse(ROOT / 'modules/jwm-system.jwmrc').getroot()


def functions(path):
    """A module's functions without its dispatch, and without jwm.sh's own source line."""
    text = (ROOT / path).read_text().split('# Dispatch')[0]
    return '\n'.join(line for line in text.splitlines() if line != '. "$DIR/openbox.sh"') + '\n'


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class JWMSystemTests(unittest.TestCase):
    def fixture(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / 'modules').mkdir()
            for name in ('jwm.sh', 'openbox.sh', 'openbox-appmenu.py', 'jwm-autostart.sh', 'jwm-system.jwmrc',
                         'jwm-ultralight.desktop', 'jwm-wallpaper.sh', 'jwm-wallpaper-action.desktop', 'jwm-applications.menu',
                         'jwm-display.sh', 'jwm-archiver.sh'):
                shutil.copyfile(ROOT / 'modules' / name, d / 'modules' / name)
            for name in list((ROOT / 'modules').glob('jwm64*')) + [ROOT / 'modules/network-interfaces.awk']:
                shutil.copyfile(name, d / 'modules' / name.name)
            source = functions('modules/openbox.sh') + functions('modules/jwm.sh').replace(
                '. "$DIR/jwm64.sh"', functions('modules/jwm64.sh'))
            for original, target in [('/etc/iwd', 'iwd'), ('/etc/runlevels', 'runlevels'),
                                     ('/run/jwm-installer-wifi', 'wifi-transfer'), ('/etc/sysctl', 'sysctl'), ('/run/sysctl.d', 'run-sysctl.d'),
                                     ('/etc/system.jwmrc', 'etc-jwm/system.jwmrc'), ('/etc/alpine-release', 'release'),
                                     ('/etc/apk/repositories', 'repositories'), ('/usr/share/xsessions', 'xsessions'),
                                     ('/etc/lightdm', 'lightdm'), ('/usr/local/bin', 'local-bin'),
                                     ('/usr/local/libexec', 'local-libexec'), ('/etc/xdg/alpine-desktop', 'xdg-desktop'),
                                     ('/usr/share/applications', 'applications'),
                                     ('/usr/share/file-manager', 'file-manager'), ('/etc/xdg/menus', 'xdg-menus')]:
                source = source.replace(original, str(d / target))
            (d / 'etc-jwm').mkdir()
            (d / 'etc-jwm/system.jwmrc').write_text('<JWM><!-- stock --></JWM>\n')
            (d / 'lightdm').mkdir()
            (d / 'release').write_text('3.24.4\n')
            (d / 'repositories').write_text('https://example.invalid/alpine/v3.24/main\n')
            (d / 'applications').mkdir()
            (d / 'applications/firefox.desktop').write_text('[Desktop Entry]\nExec=firefox %u\n')
            env = {**os.environ, 'HOME': tmp, 'XDG_CONFIG_HOME': str(d / 'config')}
            script = source + '\nDIR="' + str(d / 'modules') + '"\n' + '''id() { echo 1001; }
xdg-mime() { if [ "$1" = query ]; then return 0; fi; echo "$*" >> "$HOME/mime-calls"; }
apk() { echo "$*" >> "$HOME/apk-calls"; return 0; }
sysctl() { echo "$*" >> "$HOME/sysctl-calls"; return 0; }
rc-service() { echo "$*" >> "$HOME/service-calls"; return 0; }
rc-update() { echo "$*" >> "$HOME/runlevel-calls"; return 0; }
timeout() { shift; "$@"; }
''' + body
            for name in ('xdg-mime', 'rc-service', 'rc-update', 'setup-xorg-base'):
                script = script.replace(name, name.replace('-', '_'))
            return subprocess.run(['sh'], input=script, text=True, capture_output=True, env=env, timeout=10)

    def test_jwm_page_lists_apply_once_per_setup_and_survive_reconfiguration(self):
        p = self.fixture('''id() { echo 0; }
umask 077
jwm_system || exit 1
jwm_system || exit 1
cd "$HOME" || exit 1
test "$(cat sysctl.d/60-jwm-ultralight.conf)" = "vm.percpu_pagelist_high_fraction = 4096" &&
test "$(stat -c %a sysctl.d/60-jwm-ultralight.conf)" = 644 &&
grep -qx 'add sysctl boot' runlevel-calls &&
grep -qx -- '-w vm.percpu_pagelist_high_fraction=4096' sysctl-calls
''')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_jwm_keeps_admin_page_list_override(self):
        for name in ('sysctl.conf', 'sysctl.d/90-custom.conf', 'sysctl.d/60-jwm-ultralight.conf'):
            with self.subTest(name=name):
                p = self.fixture('id() { echo 0; }; mkdir "$HOME/sysctl.d"; '
                                 'echo " vm.percpu_pagelist_high_fraction = 512" > "$HOME/' + name + '"; '
                                 'jwm_system || exit 1; test ! -e "$HOME/sysctl-calls" && '
                                 'grep -q 512 "$HOME/' + name + '" && test ! -e "$HOME/sysctl.d/60-jwm-ultralight.conf.alpine-desktop-sha256"')
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_jwm_sysctl_error_does_not_pass(self):
        p = self.fixture('id() { echo 0; }; sysctl() { return 1; }; jwm_system')
        self.assertNotEqual(p.returncode, 0)

    def test_system_setup_installs_jwm_defaults_for_every_user(self):
        p = self.fixture('id() { echo 0; }; jwm_system || exit; cd "$HOME"; '
                         'cmp etc-jwm/system.jwmrc "$DIR/jwm64.jwmrc" && grep -q stock etc-jwm/system.jwmrc.alpine-original && '
                         'cmp local-libexec/alpine-desktop-jwm-autostart "$DIR/jwm-autostart.sh" && test -x local-libexec/alpine-desktop-jwm-autostart && '
                         'test ! -e xdg-desktop && '
                         'grep -q pcmanfm local-bin/alpine-desktop-wallpaper && test -x local-bin/alpine-desktop-wallpaper && '
                         'cmp file-manager/actions/alpine-desktop-wallpaper.desktop "$DIR/jwm-wallpaper-action.desktop" && '
                         'cmp xdg-menus/lxde-applications.menu "$DIR/jwm-applications.menu" && '
                         'cmp local-bin/jwm-settings "$DIR/jwm64-settings.py" && test -x local-bin/jwm-settings && '
                         'cmp local-bin/xarchiver "$DIR/jwm-archiver.sh" && test -x local-bin/xarchiver && '
                         'cmp local-bin/alpine-desktop-appmenu "$DIR/openbox-appmenu.py" && test -x local-bin/alpine-desktop-update && '
                         'cmp xsessions/jwm-ultralight.desktop "$DIR/jwm-ultralight.desktop" && '
                         'cat lightdm/lightdm.conf.d/50-jwm-ultralight.conf apk-calls; test ! -e "$XDG_CONFIG_HOME"')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('[Seat:*]\nuser-session=jwm-ultralight\n', p.stdout)
        for package in ('jwm', 'firefox', 'xsettingsd', 'xrandr', 'iwd', 'alsa-utils', 'xfce-polkit', 'xfce4-power-manager', 'mate-icon-theme', 'xdg-utils',
                        'pcmanfm', 'mousepad', 'gpicview', 'xarchiver', 'zip', 'unzip', 'xdg-user-dirs'):
            self.assertIn('info -e ' + package + '\n', p.stdout)
        for forbidden in ('polkit-gnome', 'tint2', 'openbox', 'xfce4-settings', 'obconf', 'info -e xfe'):
            self.assertNotIn(forbidden, p.stdout)

    def test_signed_install_creates_traversable_desktop_directories(self):
        # bootstrap.py uses umask 077. Desktop users need to reach the installed files.
        p = self.fixture('''id() { echo 0; }
umask 077
jwm_system || exit 1
cd "$HOME" || exit 1
for dir in local-libexec local-bin file-manager file-manager/actions xdg-menus; do
    stat -c "%a %n" "$dir"
done
umask''')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.splitlines()[-6:], [
            '755 local-libexec', '755 local-bin', '755 file-manager',
            '755 file-manager/actions', '755 xdg-menus', '0077'])

    def test_system_setup_repeats_without_changes(self):
        p = self.fixture('id() { echo 0; }; jwm_system || exit; cd "$HOME"; before=$(ls -R | sha256sum); '
                         'jwm_system || exit; test "$(ls -R | sha256sum)" = "$before" && grep -q stock etc-jwm/system.jwmrc.alpine-original')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_locally_modified_system_jwmrc_is_kept(self):
        p = self.fixture('id() { echo 0; }; apk() { case "$1" in audit) echo "U ${HOME#/}/etc-jwm/system.jwmrc";; esac; return 0; }; '
                         '(jwm_system); code=$?; grep -q stock "$HOME/etc-jwm/system.jwmrc" && '
                         'test ! -e "$HOME/etc-jwm/system.jwmrc.alpine-original" && test ! -e "$HOME/xsessions/jwm-ultralight.desktop" && exit "$code"')
        self.assertEqual(p.returncode, 42, p.stdout + p.stderr)
        self.assertIn('custom', p.stdout)

    def test_a_foreign_program_of_a_wrappers_name_is_never_replaced(self):
        for name in ('xarchiver', 'jwm-settings'):
            with self.subTest(name=name):
                p = self.fixture('id() { echo 0; }; mkdir -p "$HOME/local-bin"; echo "someone else" > "$HOME/local-bin/' + name + '"; '
                                 '(jwm_system); code=$?; cat "$HOME/local-bin/' + name + '"; '
                                 'test ! -e "$HOME/local-bin/' + name + '.alpine-desktop-sha256" && exit "$code"')
                self.assertEqual(p.returncode, 42, p.stdout + p.stderr)
                self.assertIn('someone else\n', p.stdout)
                self.assertIn('custom', p.stdout)

    def test_an_earlier_unchanged_wrapper_is_updated_and_a_changed_one_is_kept(self):
        p = self.fixture('id() { echo 0; }; jwm_system || exit; cd "$HOME"; echo "# newer" >> "$DIR/jwm-archiver.sh"; '
                         'jwm_system || exit; cmp local-bin/xarchiver "$DIR/jwm-archiver.sh" || exit; '
                         'echo "# mine" >> local-bin/xarchiver; echo "# newest" >> "$DIR/jwm-archiver.sh"; (jwm_system); code=$?; '
                         'grep -q "# mine" local-bin/xarchiver && exit "$code"')
        self.assertEqual(p.returncode, 42, p.stdout + p.stderr)

    def test_custom_login_entry_or_default_is_kept_before_any_change(self):
        for setup in ('mkdir -p "$HOME/xsessions"; echo custom > "$HOME/xsessions/jwm-ultralight.desktop"',
                      'mkdir -p "$HOME/lightdm/lightdm.conf.d"; echo custom > "$HOME/lightdm/lightdm.conf.d/50-jwm-ultralight.conf"'):
            with self.subTest(setup=setup):
                p = self.fixture('id() { echo 0; }; ' + setup + '; (jwm_system); code=$?; '
                                 'grep -q stock "$HOME/etc-jwm/system.jwmrc" && test ! -e "$HOME/apk-calls" && exit "$code"')
                self.assertEqual(p.returncode, 42, p.stdout + p.stderr)

    def test_missing_baseline_is_installed_natively_without_other_agents(self):
        p = self.fixture('id() { echo 0; }; apk() { case "$1 ${3-}" in "info jwm") return 1;; esac; echo "$*" >> "$HOME/apk-calls"; return 0; }; '
                         'setup-xorg-base() { echo "$*" > "$HOME/baseline-call"; }; jwm_system || exit; cat "$HOME/baseline-call" "$HOME/runlevel-calls"')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for name in ('jwm ', 'lightdm-gtk-greeter', 'elogind', 'polkit-elogind', 'xfce-polkit', 'add dbus', 'add elogind', 'add lightdm'):
            self.assertIn(name, p.stdout)
        self.assertNotIn('polkit-gnome', p.stdout)

    def test_failed_baseline_stops_before_any_configuration(self):
        p = self.fixture('id() { echo 0; }; apk() { case "$1 ${3-}" in "info jwm") return 1;; esac; return 0; }; setup-xorg-base() { return 9; }; '
                         'jwm_system; code=$?; grep -q stock "$HOME/etc-jwm/system.jwmrc" && test ! -e "$HOME/xsessions/jwm-ultralight.desktop" && exit "$code"')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_user_setup_sets_firefox_and_keeps_another_choice(self):
        p = self.fixture('jwm_user || exit; cat "$HOME/mime-calls"')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('default firefox.desktop x-scheme-handler/https', p.stdout)
        p = self.fixture('xdg-mime() { if [ "$1" = query ]; then echo other.desktop; fi; }; jwm_user')
        self.assertEqual(p.returncode, 42, p.stdout + p.stderr)


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class JWMLoginStartupTests(unittest.TestCase):
    def start(self, running='', power='', record=None, prepare=None, home=None):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / 'bin').mkdir()
            # As Alpine 3.24 packages them: the agent outside PATH, both started by their autostart entries.
            agent = d / 'lib/xfce4/xfce-polkit'
            agent.parent.mkdir(parents=True)
            (d / 'autostart').mkdir()
            (d / 'autostart/xfce-polkit.desktop').write_text('[Desktop Entry]\nExec=' + str(agent) + '\nOnlyShowIn=XFCE;\n')
            (d / 'autostart/nm-applet.desktop').write_text('[Desktop Entry]\nExec=nm-applet\n')
            script = (ROOT / 'modules/jwm-autostart.sh').read_text().replace('/etc/xdg/autostart', str(d / 'autostart'))
            # The archive programs of this fixture, not of the machine the test runs on.
            (d / 'archivers').mkdir()
            self.assertIn('command -v "$program"', script)
            script = script.replace('command -v "$program"', 'test -x "' + str(d / 'archivers') + '/$program"')
            for name in ('xfsettingsd', 'nm-applet', 'xfce4-power-manager'):
                (d / 'bin' / name).write_text('#!/bin/sh\necho "' + name + ' $*" >> "$HOME/started"\n')
            agent.write_text('#!/bin/sh\necho "xfce-polkit" >> "$HOME/started"\n')
            (d / 'bin/pgrep').write_text('#!/bin/sh\nfor name in $RUNNING; do case "$*" in *"$name"*) exit 0;; esac; done\nexit 1\n')
            (d / 'bin/xdg-mime').write_text('#!/bin/sh\n[ "$1" = query ] || echo "$*" >> "$HOME/mime"\n')
            (d / 'bin/xdg-user-dirs-update').write_text('#!/bin/sh\necho "xdg-user-dirs-update $*" >> "$HOME/calls"\n')
            # A query succeeds only for a value the user already has; -n creates one.
            (d / 'bin/xfconf-query').write_text('#!/bin/sh\ncase " $* " in *" -n "*) echo "xfconf-query $*" >> "$HOME/calls";; '
                                                '*" -l "*) echo "$SHORTCUTS";; *) [ -n "$POWER" ];; esac\n')
            # The standard folders as xdg-user-dirs reports them; a removed one is the home folder.
            (d / 'bin/xdg-user-dir').write_text('#!/bin/sh\ncase $1 in DOCUMENTS) echo "$HOME/Documents";; DOWNLOAD) echo "$HOME/Downloads";; '
                                                'PICTURES) echo "$HOME/My Pictures";; MUSIC) echo "$HOME";; VIDEOS) echo "$HOME/Vid\u00e9os caf\u00e9";; esac\n')
            for name in ('Documents', 'Downloads', 'My Pictures'):
                (d / name).mkdir()
            for path in list((d / 'bin').iterdir()) + [agent]:
                path.chmod(0o755)
            if prepare:
                prepare(d)
            env = {'PATH': str(d / 'bin') + ':/usr/bin:/bin', 'HOME': tmp, 'RUNNING': running, 'POWER': power,
                   'SHORTCUTS': '/commands/custom/<Alt>F2' if prepare else ''}
            p = subprocess.run(['sh', '-c', script + '\nwait'], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(p.returncode, 0, p.stderr)
            started = (d / 'started').read_text().splitlines() if (d / 'started').exists() else []
            if record is not None:
                record.extend((d / 'calls').read_text().splitlines() if (d / 'calls').exists() else [])
            if home is not None:
                home.update({str(path.relative_to(d)): path.read_text() for path in (d / '.config').rglob('*') if path.is_file()})
            return sorted(started)

    def test_login_graphics_setting_only_for_background_programs(self):
        def prepare(d):
            for path in [d / 'bin' / name for name in ('xfsettingsd', 'xfce4-power-manager', 'nm-applet')] + [d / 'lib/xfce4/xfce-polkit']:
                path.write_text('#!/bin/sh\necho "$GDK_GL" >> "$HOME/started"\n')
        self.assertEqual(self.start(prepare=prepare), ['disable'] * 4)

    def test_virtualbox_replays_only_the_single_saved_monitor_in_two_steps(self):
        def launch(values, outputs='VGA-1 connected 1024x768+0+0\n', hardware='VirtualBox'):
            with tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp)
                (d / 'product').write_text(hardware)
                (d / 'values').write_text(values)
                (d / 'outputs').write_text(outputs + '  1024x768 (0x41) *current\n  1920x1080 (0x42) 148MHz\n')
                for name, body in {
                    'xfconf-query': 'cat "$HOME/values"',
                    'xrandr': 'if [ "$1" = --current ]; then cat "$HOME/outputs"; else echo "$*" >>"$HOME/log"; fi',
                    'alpine-desktop-wallpaper': ':',
                }.items():
                    path = d / name
                    path.write_text('#!/bin/sh\n' + body + '\n')
                    path.chmod(0o755)
                script = (ROOT / 'modules/jwm-autostart.sh').read_text()
                block = script[script.index('restore_virtual_display()'):script.index('# End of VirtualBox fallback')]
                subprocess.run(['sh', '-c', block.replace('/sys/class/dmi/id/product_name', str(d / 'product')).replace('sleep 2', ':') + '\nwait'],
                               check=True, env={'HOME': tmp, 'PATH': tmp + ':/bin:/usr/bin'})
                return (d / 'log').read_text().splitlines() if (d / 'log').exists() else []
        saved = ('/ActiveProfile Default\n/Default/VGA-1/Active true\n/Default/VGA-1/Resolution 1920x1080\n'
                 '/Default/VGA-1/RefreshRate 60.000000\n/Default/VGA-1/Scale 0.799988\n')
        self.assertEqual(launch(saved), ['--output VGA-1 --mode 1920x1080 --rate 60.000000 --scale 1x1',
                                         '--output VGA-1 --scale 0.799988x0.799988'])
        self.assertEqual(launch(saved, hardware='Physical'), [])
        self.assertEqual(launch(saved, 'Virtual-1 connected\n'), [])
        self.assertEqual(launch(saved, 'VGA-1 connected\nVGA-2 connected\n'), [])
        for invalid in ('', saved.replace('true', 'false'), saved.replace('1920x1080', '800x600'),
                        saved.replace('0.799988', '-1'), saved + '/Temp/VGA-1/Active true\n',
                        saved + '/Default/VGA-2/Active true\n', saved.replace('Default\n', 'Custom\n')):
            self.assertEqual(launch(invalid), [], invalid)

    def test_each_part_of_the_desktop_is_started(self):
        self.assertEqual(self.start(), ['nm-applet ', 'xfce-polkit', 'xfce4-power-manager ', 'xfsettingsd '])

    def test_nothing_already_running_is_started_twice(self):
        self.assertEqual(self.start(running='xfsettingsd xfce-polkit nm-applet xfce4-power-manager'), [])
        self.assertEqual(self.start(running='nm-applet'), ['xfce-polkit', 'xfce4-power-manager ', 'xfsettingsd '])

    def test_standard_folders_are_kept_up_to_date_at_each_login(self):
        calls = []
        self.start(record=calls)
        self.assertIn('xdg-user-dirs-update ', calls)

    def test_power_button_shuts_down_unless_the_user_chose_otherwise(self):
        calls = []
        self.start(record=calls)
        self.assertIn('xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/power-button-action -n -t uint -s 4', calls)
        calls = []
        self.start(power='3', record=calls)
        self.assertFalse([c for c in calls if 'power-button-action' in c], calls)

    def test_appearance_and_shortcut_defaults_are_set_for_a_new_account_only(self):
        calls = []
        self.start(record=calls)
        for wanted in ('-c xsettings -p /Net/ThemeName -n -t string -s Adwaita', '-c xsettings -p /Net/IconThemeName -n -t string -s mate',
                       '-c xsettings -p /Gtk/FontName -n -t string -s DejaVu Sans 10',
                       '-c xfce4-keyboard-shortcuts -p /commands/custom/override -n -t bool -s true'):
            self.assertIn('xfconf-query ' + wanted, calls)

        def existing(home):
            folder = home / '.config/xfce4/xfconf/xfce-perchannel-xml'
            folder.mkdir(parents=True)
            (folder / 'xsettings.xml').write_text('<channel name="xsettings"/>\n')
        calls = []
        self.start(record=calls, prepare=existing)
        self.assertFalse([c for c in calls if 'xsettings' in c or 'keyboard-shortcuts' in c], calls)

    def test_login_shows_the_background_picture_only_through_the_installed_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / 'bin').mkdir()
            for name, body in (('xwallpaper', 'echo "xwallpaper $*" >> "$HOME/calls"\ncase $2 in */broken.png) exit 1;; esac\n'),
                               ('xsetroot', 'echo "xsetroot $*" >> "$HOME/calls"\n')):
                (d / 'bin' / name).write_text('#!/bin/sh\n' + body)
                (d / 'bin' / name).chmod(0o755)
            env = {'PATH': str(d / 'bin') + ':/usr/bin:/bin', 'HOME': tmp}
            saved = d / '.config/alpine-desktop/wallpaper'
            calls = lambda: (d / 'calls').read_text().splitlines() if (d / 'calls').exists() else []

            def run(*arguments):
                return subprocess.run(['sh', str(ROOT / 'modules/jwm-wallpaper.sh'), *arguments], env=env, cwd=tmp, timeout=10).returncode
            # No choice yet: a login paints the plain color.
            self.assertEqual((run(), calls(), saved.exists()), (0, ['xsetroot -solid #2b5b7b'], False))
            (d / 'My photo.jpg').write_text('x')
            self.assertEqual(run('My photo.jpg'), 0)
            self.assertEqual(saved.read_text(), tmp + '/My photo.jpg\n')
            self.assertEqual(run(), 0)
            self.assertEqual(calls()[1:], ['xwallpaper --zoom ' + tmp + '/My photo.jpg'] * 2)
            # A picture that cannot be shown is not remembered; a deleted one gives the plain color at login.
            self.assertEqual(run('/tmp/broken.png'), 1)
            self.assertEqual(saved.read_text(), tmp + '/My photo.jpg\n')
            (d / 'My photo.jpg').unlink()
            self.assertEqual((run(), calls()[4:]), (0, ['xsetroot -solid #2b5b7b']))
            self.assertEqual(run('--plain'), 0)
            self.assertEqual((saved.exists(), calls()[-1]), (False, 'xsetroot -solid #2b5b7b'))
        action = (ROOT / 'modules/jwm-wallpaper-action.desktop').read_text()
        self.assertIn('Name=Set as desktop background\n', action)
        self.assertIn('Exec=/usr/local/bin/alpine-desktop-wallpaper %f\n', action)
        self.assertIn('if command -v alpine-desktop-wallpaper >/dev/null 2>&1; then alpine-desktop-wallpaper; fi\n',
                      (ROOT / 'modules/jwm-autostart.sh').read_text())

    SHIPPED = ('bzip2', 'cpio', 'gzip', 'lzma', 'lzop', 'tar', 'zip')

    def archivers(self, *programs):
        def prepare(folder):
            for name in ('bin/xarchiver',) + tuple('archivers/' + program for program in programs):
                (folder / name).write_text('#!/bin/sh\n')
                (folder / name).chmod(0o755)
        return prepare

    def test_new_archives_default_to_zip_unless_the_user_has_archiver_settings(self):
        home = {}
        self.start(home=home)
        self.assertNotIn('.config/xarchiver/xarchiverrc', home)  # Xarchiver is not installed in this fixture
        self.start(home=home, prepare=self.archivers(*self.SHIPPED))
        lines = home['.config/xarchiver/xarchiverrc'].splitlines()
        self.assertEqual(lines[:2], ['[xarchiver]', 'preferred_format=19'])
        # Every other setting as Xarchiver writes it by itself (recorded in the J4 guest run).
        self.assertEqual(len(lines), 30)
        self.assertIn('confirm_deletion=true', lines)
        self.assertEqual(home['.config/alpine-desktop/xarchiver-written'].split()[0],
                         hashlib.sha256(home['.config/xarchiver/xarchiverrc'].encode()).hexdigest())

        def existing(folder):
            self.archivers(*self.SHIPPED)(folder)
            (folder / '.config/xarchiver').mkdir(parents=True)
            (folder / '.config/xarchiver/xarchiverrc').write_text('[xarchiver]\npreferred_format=3\n')
        home = {}
        self.start(home=home, prepare=existing)
        self.assertEqual(home, {'.config/xarchiver/xarchiverrc': '[xarchiver]\npreferred_format=3\n',
                                **{k: v for k, v in home.items() if 'xarchiver' not in k}})
        self.assertNotIn('.config/alpine-desktop/xarchiver-written', home)

    def test_zip_position_is_written_only_for_the_archive_programs_this_desktop_installs(self):
        # 19 is "zip" in Xarchiver's list only with exactly these programs; one more moves it.
        for programs in (self.SHIPPED + ('7zz',), self.SHIPPED + ('xz',), self.SHIPPED[:-1], ('zip',)):
            home = {}
            self.start(home=home, prepare=self.archivers(*programs))
            self.assertEqual([name for name in home if 'xarchiver' in name], [], programs)

    def test_untouched_zip_settings_are_taken_back_when_the_programs_change_and_saved_ones_are_kept(self):
        first = {}
        self.start(home=first, prepare=self.archivers(*self.SHIPPED))
        ours = {name: first[name] for name in ('.config/xarchiver/xarchiverrc', '.config/alpine-desktop/xarchiver-written')}

        def later(changed):
            def prepare(folder):
                self.archivers(*(self.SHIPPED + ('7zz',)))(folder)
                for name, text in ours.items():
                    (folder / name).parent.mkdir(parents=True, exist_ok=True)
                    (folder / name).write_text(text + ('' if not changed or 'written' in name else 'save_geometry=true\n'))
            return prepare
        home = {}
        self.start(home=home, prepare=later(False))
        self.assertEqual([name for name in home if 'xarchiver' in name], [])
        home = {}
        self.start(home=home, prepare=later(True))
        self.assertTrue(home['.config/xarchiver/xarchiverrc'].endswith('save_geometry=true\n'))
        self.assertIn('preferred_format=19', home['.config/xarchiver/xarchiverrc'])

    def test_standard_folders_become_file_manager_bookmarks_once(self):
        home = {}
        self.start(home=home)
        lines = home['.config/gtk-3.0/bookmarks'].splitlines()
        # Music was removed (it points home) and the videos folder does not exist.
        self.assertEqual([line.rsplit('/', 1)[-1] for line in lines], ['Documents', 'Downloads', 'My%20Pictures'])
        self.assertTrue(all(line.startswith('file:///') for line in lines), lines)
        self.assertNotIn('.config/gtk-3.0/bookmarks.new', home)

        def existing(home):
            (home / '.config/gtk-3.0').mkdir(parents=True)
            (home / '.config/gtk-3.0/bookmarks').write_text('file:///srv/mine Mine\n')
        home = {}
        self.start(home=home, prepare=existing)
        self.assertEqual(home['.config/gtk-3.0/bookmarks'], 'file:///srv/mine Mine\n')

    def test_picture_previews_are_off_for_a_new_account_and_a_users_setting_is_kept(self):
        home = {}
        self.start(home=home)
        self.assertNotIn('.config/libfm/libfm.conf', home)  # no file manager in this fixture

        def installed(folder):
            (folder / 'bin/pcmanfm').write_text('#!/bin/sh\n')
            (folder / 'bin/pcmanfm').chmod(0o755)
        self.start(home=home, prepare=installed)
        self.assertEqual(home['.config/libfm/libfm.conf'], '[ui]\nshow_thumbnail=0\n')

        def existing(folder):
            installed(folder)
            (folder / '.config/libfm').mkdir(parents=True)
            (folder / '.config/libfm/libfm.conf').write_text('[ui]\nshow_thumbnail=1\n')
        home = {}
        self.start(home=home, prepare=existing)
        self.assertEqual(home['.config/libfm/libfm.conf'], '[ui]\nshow_thumbnail=1\n')

    def test_bookmarks_encode_spaces_and_accents_and_skip_removed_folders(self):
        def accents(folder):
            (folder / 'Vid\u00e9os caf\u00e9').mkdir()
            (folder / 'Downloads').rmdir()
        home = {}
        self.start(home=home, prepare=accents)
        lines = home['.config/gtk-3.0/bookmarks'].splitlines()
        self.assertEqual([line.rsplit('/', 1)[-1] for line in lines], ['Documents', 'My%20Pictures', 'Vid%C3%A9os%20caf%C3%A9'])
        # Each line is one address without a space, so GTK reads no label out of a folder name.
        self.assertTrue(all(' ' not in line and line.isascii() for line in lines), lines)
        for line in lines:
            self.assertTrue(Path(urllib.parse.unquote(line[len('file://'):])).name in ('Documents', 'My Pictures', 'Vid\u00e9os caf\u00e9'))



XRANDR = """Screen 0: minimum 320 x 200, current 1280 x 800, maximum 8192 x 8192
Virtual-1 connected primary %s (normal left inverted right x axis y axis) 325mm x 203mm
   1280x800      74.99%s  59.81
   1024x768      60.00%s
   800x600       60.32    56.25
HDMI-1 disconnected (normal left inverted right x axis y axis)
"""


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class JWMWrapperTests(unittest.TestCase):
    """The two programs installed in front of packaged ones (J4-R1)."""
    NAMES = ['--extract-to', '/srv/Holiday plans', '/srv/Holiday plans/caf\u00e9 men\u00fc.zip', "it's", '', '*', '--x=1 2']

    def archiver(self, arguments, desktop='JWM', cwd=None):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / 'real').write_text('#!/bin/sh\npwd\nfor a in "$@"; do printf "%s\\n" "$a"; done\n')
            (d / 'real').chmod(0o755)
            (d / 'Holiday plans').mkdir()
            (d / 'start').mkdir()
            script = (ROOT / 'modules/jwm-archiver.sh').read_text().replace('/usr/bin/xarchiver', str(d / 'real'))
            self.assertIn('real=' + str(d / 'real'), script)
            env = {'PATH': '/usr/bin:/bin', 'HOME': tmp}
            if desktop is not None:
                env['XDG_CURRENT_DESKTOP'] = desktop
            arguments = [a.replace('/srv', tmp) for a in arguments]
            p = subprocess.run(['sh', '-c', script, 'xarchiver'] + arguments, env=env, capture_output=True, text=True,
                               timeout=10, cwd=str(d / 'start'))
            self.assertEqual(p.returncode, 0, p.stderr)
            lines = p.stdout.split('\n')[:-1]
            return lines[0].replace(tmp, '/srv'), [a.replace(tmp, '/srv') for a in lines[1:]]

    def test_compress_starts_in_the_folder_of_the_first_file(self):
        first = '/srv/Holiday plans/caf\u00e9 men\u00fc.txt'
        for arguments in (['--compress', first, '/srv/other.txt'], ['-c', first], ['--compress=' + first, '/srv/other.txt']):
            self.assertEqual(self.archiver(arguments), ('/srv/Holiday plans', arguments), arguments)

    def test_every_other_use_is_passed_on_from_where_it_was_started(self):
        for arguments in (self.NAMES, [], ['/srv/Holiday plans/a.zip'], ['--extract', '/srv/Holiday plans/a.zip'],
                          ['--compress', 'relative name.txt'], ['--compress', '/srv/missing folder/a.txt'], ['--compress']):
            self.assertEqual(self.archiver(arguments), ('/srv/start', arguments), arguments)

    def test_another_desktop_gets_the_packaged_program_unchanged(self):
        arguments = ['--compress', '/srv/Holiday plans/caf\u00e9 men\u00fc.txt']
        for desktop in (None, '', 'XFCE', 'LXQt', 'MATE', 'Openbox', 'JWM:other'):
            self.assertEqual(self.archiver(arguments, desktop=desktop), ('/srv/start', arguments), desktop)
            self.assertEqual(self.archiver(self.NAMES, desktop=desktop), ('/srv/start', self.NAMES), desktop)

    def test_wrappers_name_the_packaged_programs_by_full_path(self):
        # A bare name would find the wrapper itself again.
        for name, real in (('jwm-archiver.sh', '/usr/bin/xarchiver'), ('jwm-display.sh', '/usr/bin/xfce4-display-settings')):
            text = (ROOT / 'modules' / name).read_text()
            self.assertIn('real=' + real + '\n', text)
            self.assertIn('exec "$real" "$@"', text)
            name = real.rsplit('/', 1)[1]
            code = [line for line in text.splitlines() if name in line and not line.startswith('#')]
            self.assertEqual(code, ['real=' + real])

    def display(self, window, desktop='JWM', saved='', arguments=(), tools=True):
        """Run the Display wrapper around a stand-in window program; returns (exit, real's arguments, xrandr changes, xfconf calls)."""
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / 'bin').mkdir()
            (d / 'large').write_text(XRANDR % ('1280x800+0+0', '*+', ' '))
            (d / 'small').write_text(XRANDR % ('1024x768+0+0', ' +', '*'))
            shutil.copyfile(d / 'large', d / 'screen')
            (d / 'saved').write_text(saved)
            # small and large stand for the settings service applying a resolution.
            (d / 'real').write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a" >> "$HOME/arguments"; done\n'
                                    'small() { cp "$HOME/small" "$HOME/s" && mv "$HOME/s" "$HOME/screen"; }\n'
                                    'large() { cp "$HOME/large" "$HOME/s" && mv "$HOME/s" "$HOME/screen"; }\n'
                                    + window)
            (d / 'bin/xrandr').write_text('#!/bin/sh\nif [ "$1" = --current ]; then cat "$HOME/screen"; exit; fi\necho "$*" >> "$HOME/changes"\n'
                                          'case "$*" in *"--mode 1280x800 "*) cp "$HOME/large" "$HOME/s" && mv "$HOME/s" "$HOME/screen";; esac\n')
            (d / 'bin/xfconf-query').write_text('#!/bin/sh\necho "$*" >> "$HOME/xfconf"; cat "$HOME/saved"\n')
            (d / 'bin/alpine-desktop-wallpaper').write_text('#!/bin/sh\necho fitted >> "$HOME/wallpaper"\n')
            if not tools:
                (d / 'bin/xrandr').unlink()
            for path in list((d / 'bin').iterdir()) + [d / 'real']:
                path.chmod(0o755)
            script = (ROOT / 'modules/jwm-display.sh').read_text().replace('/usr/bin/xfce4-display-settings', str(d / 'real'))
            script = script.replace('    sleep 1\n', '    sleep 0.1\n')
            env = {'PATH': str(d / 'bin') + ':/usr/bin:/bin', 'HOME': tmp}
            if desktop is not None:
                env['XDG_CURRENT_DESKTOP'] = desktop
            p = subprocess.run(['sh', '-c', script, 'xfce4-display-settings'] + list(arguments), env=env, capture_output=True, text=True, timeout=20)
            read = lambda name: (d / name).read_text().splitlines() if (d / name).exists() else []
            return p.returncode, read('arguments'), read('changes'), read('xfconf'), read('wallpaper')

    BACK = '--output Virtual-1 --mode 1280x800 --rate 74.99 --pos 0x0 --rotate normal --reflect normal --scale 1x1'
    TEMP = '/Temp/Virtual-1/Resolution  1024x768\n'
    KEPT = '/Default/Virtual-1/Resolution  1024x768\n'

    def test_unanswered_or_refused_question_puts_the_screen_back_when_nothing_was_ever_kept(self):
        # As the packaged window behaves for an account with no saved display settings (J4 run 5):
        # the new resolution is applied, the question ends, and nothing restores the old one.
        window = ('printf "%s" "' + self.TEMP.strip() + '" > "$HOME/saved"; small; sleep 0.5; : > "$HOME/saved"; sleep 0.5; exit 7\n')
        code, arguments, changes, xfconf, wallpaper = self.display(window, arguments=['--minimal', 'a b'])
        self.assertEqual((code, arguments, changes), (7, ['--minimal', 'a b'], [self.BACK]))
        self.assertEqual(wallpaper, ['fitted'])
        # The user's saved settings are only read.
        self.assertTrue(xfconf and all(call in ('-c displays -l', '-c displays -l -v') for call in xfconf), xfconf)

    def test_nothing_is_put_back_while_the_question_is_open(self):
        window = ('printf "%s" "' + self.TEMP.strip() + '" > "$HOME/saved"; small; sleep 1; large; : > "$HOME/saved"; sleep 0.3\n')
        self.assertEqual(self.display(window)[2], [])

    def test_a_kept_resolution_stays(self):
        window = ('printf "%s" "' + self.TEMP.strip() + '" > "$HOME/saved"; small; sleep 0.5; printf "%s" "' + self.KEPT.strip() + '" > "$HOME/saved"; sleep 0.5\n')
        code, arguments, changes, xfconf, wallpaper = self.display(window)
        self.assertEqual((code, changes, wallpaper), (0, [], ['fitted']))

    def test_a_change_refused_right_before_the_window_closes_is_still_put_back(self):
        self.assertEqual(self.display('small\n')[2], [self.BACK])

    def test_saved_settings_of_the_user_are_left_to_the_settings_service(self):
        # A saved configuration exists and names what the screen shows after the service restored it.
        saved = '/Default/Virtual-1/Resolution  1280x800\n'
        window = ('printf "%s" "' + self.TEMP.strip() + '" >> "$HOME/saved"; small; sleep 0.5; large; printf "%s\\n" "' + saved.strip() + '" > "$HOME/saved"; sleep 0.5\n')
        self.assertEqual(self.display(window, saved=saved)[2], [])

    def test_another_desktop_or_a_missing_tool_gets_the_packaged_window_unchanged(self):
        for desktop, tools in ((None, True), ('XFCE', True), ('Openbox', True), ('JWM', False)):
            code, arguments, changes, xfconf, wallpaper = self.display('small; exit 3\n', desktop=desktop, tools=tools,
                                                                       arguments=['--minimal', 'caf\u00e9 men\u00fc', ''])
            self.assertEqual((code, arguments, changes, xfconf, wallpaper), (3, ['--minimal', 'caf\u00e9 men\u00fc', ''], [], [], []), desktop)

    def test_screen_state_is_read_with_rotation_reflection_and_switched_off_outputs(self):
        text = (ROOT / 'modules/jwm-display.sh').read_text()
        state = text[text.index('state() {'):text.index('restore() {')]
        sample = ('Screen 0: minimum 320 x 200, current 2080 x 1280, maximum 8192 x 8192\n'
                  'eDP-1 connected primary 800x1280+0+0 left X axis (normal left inverted right x axis y axis) 300mm x 190mm\n'
                  '   1280x800      60.00*+  59.81\n   1024x768      60.00\n'
                  'HDMI-1 connected 1280x720+800+0 X and Y axis (normal left inverted right x axis y axis) 500mm x 280mm\n'
                  '   1920x1080     60.00 +\n   1280x720      59.94*\n'
                  'DP-1 connected (normal left inverted right x axis y axis)\n   1024x768      60.00 +\n'
                  'DP-2 disconnected (normal left inverted right x axis y axis)\n')
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'xrandr').write_text('#!/bin/sh\ncat <<\'E\'\n' + sample + 'E\n')
            Path(tmp, 'xrandr').chmod(0o755)
            p = subprocess.run(['sh', '-c', state + 'state'], env={'PATH': tmp + ':/usr/bin:/bin'}, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.stdout.splitlines(), ['eDP-1 1280x800 60.00 0 0 left x', 'HDMI-1 1280x720 59.94 800 0 normal xy',
                                                 'DP-1 off  0 0 normal normal'], p.stderr)

    def test_an_unreadable_screen_state_changes_nothing(self):
        # An output that is on but shows no current mode must never be switched off or reset.
        window = 'sed "s/[*]/ /" "$HOME/small" > "$HOME/s"; mv "$HOME/s" "$HOME/screen"; sleep 0.5\n'
        self.assertEqual(self.display(window)[2], [])
        text = (ROOT / 'modules/jwm-display.sh').read_text()
        state = text[text.index('state() {'):text.index('restore() {')]
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'xrandr').write_text("#!/bin/sh\necho 'VGA-1 connected 1024x768+0+0 (normal) 0mm x 0mm'; echo '   1024x768      60.00 +'\n")
            Path(tmp, 'xrandr').chmod(0o755)
            p = subprocess.run(['sh', '-c', state + 'state'], env={'PATH': tmp + ':/usr/bin:/bin'}, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.stdout.splitlines(), ['VGA-1 unknown  0 0 normal normal'])

class JWMConfigurationTests(unittest.TestCase):
    def programs(self):
        return [(item.get('label'), (item.text or '').strip()) for item in JWMRC.iter() if item.tag in ('Program', 'TrayButton', 'Key', 'Exit')]

    def test_login_starts_the_installed_startup_program(self):
        self.assertEqual(JWMRC.find('StartupCommand').text, '/usr/local/libexec/alpine-desktop-jwm-autostart')

    def test_applications_menu_is_rebuilt_from_installed_programs(self):
        dynamic = JWMRC.find('RootMenu/Dynamic')
        self.assertEqual(dynamic.get('label'), 'Applications')
        self.assertEqual(dynamic.text, 'exec:/usr/local/bin/alpine-desktop-appmenu --jwm')

    def test_menu_and_panel_reach_programs_files_network_sound_and_session(self):
        menu = JWMRC.find("RootMenu[@onroot='3']")
        labels = [item.get('label') for item in menu]
        self.assertEqual(labels[:4], ['Web browser (Firefox)', 'Files', 'Terminal', 'Applications'])
        settings = [item.text for item in menu.find('Menu')]
        self.assertEqual(settings, ['xfce4-appearance-settings', 'xfce4-display-settings', 'alpine-desktop-wallpaper --plain', 'xfce4-mouse-settings',
                                    'xfce4-keyboard-settings', 'nm-connection-editor', 'pavucontrol', 'xfce4-power-manager-settings'])
        tray = [(button.get('label'), button.text) for button in JWMRC.iter('TrayButton')]
        self.assertEqual(tray, [('Menu', 'root:3'), ('Files', 'exec:pcmanfm'), (None, 'exec:pavucontrol'), ('Shut down', 'root:q')])
        # Every panel button says what it is, by its label or its tooltip.
        self.assertTrue(all(button.get('popup') for button in JWMRC.iter('TrayButton')))
        self.assertNotIn('bold', JWMRC.find('WindowStyle/Font').text)
        self.assertIsNotNone(JWMRC.find('Tray/Dock'), 'network and power icons need the tray dock')

    def test_session_actions_ask_first_and_use_elogind(self):
        for onroot in ('3', 'q'):
            exits = [(item.get('label'), item.get('confirm'), item.text) for item in JWMRC.find("RootMenu[@onroot='%s']" % onroot).iter('Exit')]
            self.assertEqual(exits, [('Log out', 'true', None), ('Restart computer', 'true', 'loginctl reboot'),
                                     ('Shut down computer', 'true', 'loginctl poweroff')])

    def test_keyboard_opens_terminal_and_drives_menus(self):
        keys = {(key.get('mask'), key.get('key')): key.text for key in JWMRC.iter('Key')}
        self.assertEqual(keys[('CA', 't')], 'exec:lxterminal')
        for name, action in (('Up', 'up'), ('Down', 'down'), ('Return', 'select'), ('Escape', 'escape')):
            self.assertEqual(keys[(None, name)], action)

    def test_no_prototype_helpers_or_test_sounds(self):
        text = (ROOT / 'modules/jwm-system.jwmrc').read_text() + (ROOT / 'modules/jwm-autostart.sh').read_text()
        for forbidden in ('ul-', 'speaker-test', 'pw-play', 'aplay', 'ultralight-trims', 'percpu'):
            self.assertNotIn(forbidden, text)

    def test_file_manager_gets_a_list_of_installed_programs(self):
        # PCManFM asks for lxde-applications.menu; without it "Open With..." was empty (J4).
        menu = ET.parse(ROOT / 'modules/jwm-applications.menu').getroot()
        self.assertEqual(menu.find('Name').text, 'Applications')
        groups = {item.find('Name').text: item.find('Include/Category') for item in menu.findall('Menu')}
        self.assertEqual({name: category.text for name, category in groups.items() if category is not None},
                         {label if label != 'Settings' else 'Preferences': category for category, label in appmenu.GROUPS
                          if category not in ('Audio', 'Video')})
        self.assertIsNotNone(menu.find("Menu[Name='Other']/OnlyUnallocated"))

    def test_jwm_menu_leaves_out_what_the_main_menu_already_has(self):
        main = [item.text.split()[0] for item in JWMRC.find("RootMenu[@onroot='3']").iter('Program')]
        for name, program in (('firefox.desktop', 'firefox'), ('pcmanfm.desktop', 'pcmanfm'), ('lxterminal.desktop', 'lxterminal'),
                              ('nm-connection-editor.desktop', 'nm-connection-editor'), ('org.pulseaudio.pavucontrol.desktop', 'pavucontrol'),
                              ('alpine-desktop-software.desktop', 'alpine-desktop-software')):
            self.assertIn(name, appmenu.JWM_HIDDEN)
            self.assertIn(program, main)
        self.assertEqual(appmenu.ALREADY_RUNNING, ('tint2.desktop',))

    def test_sound_window_opens_wide_enough_for_its_tabs(self):
        # pavucontrol asks for 500 pixels; its tabs need about 600 (J4-R1 run 1).
        group = JWMRC.find('Group')
        self.assertEqual((group.find('Class').text, [option.text for option in group.findall('Option')]), ('pavucontrol', ['width:680']))
        self.assertEqual(len(JWMRC.findall('Group')), 1)

    def test_jwm_itself_sets_no_background(self):
        # xwallpaper closes the owner of the previous background; when that was JWM, the session ended.
        self.assertIsNone(JWMRC.find('Desktops/Background'))
        self.assertIn("xsetroot -solid '#2b5b7b'", (ROOT / 'modules/jwm-wallpaper.sh').read_text())

    def test_session_entry_has_its_own_bus(self):
        text = (ROOT / 'modules/jwm-ultralight.desktop').read_text()
        self.assertIn('Exec=/usr/bin/dbus-run-session -- /usr/bin/jwm\n', text)
        self.assertIn('DesktopNames=JWM;\n', text)


class JWMApplicationsMenuTests(unittest.TestCase):
    def test_jwm_menu_is_valid_and_honors_jwm_only_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (('editor.desktop', '[Desktop Entry]\nName=Editor & <Notes>\nExec=editor %F\nCategories=Utility;\n'),
                               ('jwm-only.desktop', '[Desktop Entry]\nName=Only JWM\nExec=onlyjwm\nOnlyShowIn=JWM;\n'),
                               ('xfce-only.desktop', '[Desktop Entry]\nName=Only XFCE\nExec=onlyxfce\nOnlyShowIn=XFCE;\n'),
                               ('not-jwm.desktop', '[Desktop Entry]\nName=Not JWM\nExec=notjwm\nNotShowIn=JWM;\n')):
                Path(tmp, name).write_text(text)
            root = ET.fromstring(appmenu.render_jwm(appmenu.collect((tmp,), desktop='JWM')))
        self.assertEqual(root.tag, 'JWM')
        programs = {item.get('label'): item.text for item in root.iter('Program')}
        self.assertEqual(programs, {'Editor & <Notes>': 'editor', 'Only JWM': 'onlyjwm'})
        self.assertEqual([menu.get('label') for menu in root.iter('Menu')], ['Accessories', 'Other'])

    def test_jwm_menu_has_icons_one_settings_place_and_no_desktop_icon_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (('editor.desktop', '[Desktop Entry]\nName=Editor\nExec=editor\nIcon=accessories-text-editor\nCategories=Utility;\n'),
                               ('plain.desktop', '[Desktop Entry]\nName=Plain\nExec=plain\nCategories=Utility;\n'),
                               ('print.desktop', '[Desktop Entry]\nName=Print Settings\nExec=printers\nIcon=/opt/p "1".png\nCategories=Settings;\n'),
                               ('pcmanfm-desktop-pref.desktop', '[Desktop Entry]\nName=Desktop Preferences\nExec=pcmanfm --desktop-pref\nCategories=Settings;\n')):
                Path(tmp, name).write_text(text)
            root = ET.fromstring(appmenu.render_jwm(appmenu.collect((tmp,), desktop='JWM', hidden=appmenu.JWM_HIDDEN, icons=True)))
            openbox = appmenu.collect((tmp,))
        self.assertEqual([menu.get('label') for menu in root.iter('Menu')], ['Accessories', 'Preferences'])
        self.assertEqual({item.get('label'): item.get('icon') for item in root.iter('Program')},
                         {'Editor': 'accessories-text-editor', 'Plain': None, 'Print Settings': '/opt/p "1".png'})
        # Openbox Lite keeps its own list: icons on the desktop are a choice there.
        self.assertEqual(openbox['Settings'], [('Desktop Preferences', 'pcmanfm --desktop-pref'), ('Print Settings', 'printers')])

    def test_empty_jwm_menu_still_shows_one_line(self):
        root = ET.fromstring(appmenu.render_jwm({}))
        self.assertEqual([item.get('label') for item in root.iter('Program')], ['No applications found'])


@unittest.skipIf(os.name == 'nt', 'POSIX shell fixture')
class JWMStorageProfileTests(unittest.TestCase):
    def test_jwm_uses_its_own_agent_and_file_manager(self):
        script = (ROOT / 'modules/storage.sh').read_text().split('# Dispatch')[0]
        p = subprocess.run(['sh'], input=script + 'select_profile jwm || exit; echo "$STORAGE_AGENT|$STORAGE_PREREQUISITES|$STORAGE_INSTALL"',
                           text=True, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), 'xfce-polkit|pcmanfm xfce-polkit|udisks2 gvfs polkit-elogind')


if __name__ == '__main__':
    unittest.main()
