"""Nonprivileged shell fixtures; never execute APK or services on the host."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name != 'nt' and shutil.which('sh'), 'Linux shell fixtures')
class AudioModuleTests(unittest.TestCase):
    def run_function(self, command, prelude=''):
        source = (ROOT / 'modules/audio.sh').read_text().split('# Dispatch')[0]
        with tempfile.TemporaryDirectory() as tmp:
            # Fixture-only path rewriting. The production module has no root override.
            for name in ('/etc', '/usr', '/proc', '/run'):
                source = source.replace(name + '/', tmp + name + '/')
            script = (prelude + '\n' + source + '\n' + command).replace('rc-service', 'rc_service').replace('rc-update', 'rc_update')
            # Never inherit the host's config location: CI runners set
            # XDG_CONFIG_HOME, which would point the module at a real directory.
            env = {**os.environ, 'HOME': tmp, 'XDG_RUNTIME_DIR': ''}
            env.pop('XDG_CONFIG_HOME', None)
            return subprocess.run(['sh'], input=script, text=True, capture_output=True, env=env)

    def test_invalid_runtime_is_failure_not_ready(self):
        r = self.run_function('session_environment')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('FAIL: runtime', r.stdout)

    def test_native_owned_bus_without_exported_address(self):
        command = '''XDG_RUNTIME_DIR=$HOME/runtime; export XDG_RUNTIME_DIR
mkdir -m 700 "$XDG_RUNTIME_DIR"
python3 -c 'import socket,os; s=socket.socket(socket.AF_UNIX); s.bind(os.environ["XDG_RUNTIME_DIR"]+"/bus")'
unset DBUS_SESSION_BUS_ADDRESS
session_environment'''
        prelude = '''id() { echo 1001; }
stat() { if [ "$2" = '%u:%a' ]; then echo 1001:700; else echo 1001; fi; }
timeout() { return 0; }'''
        r = self.run_function(command, prelude)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_missing_native_bus_does_not_autolaunch(self):
        r = self.run_function('''XDG_RUNTIME_DIR=$HOME/runtime; export XDG_RUNTIME_DIR
mkdir -m 700 "$XDG_RUNTIME_DIR"; unset DBUS_SESSION_BUS_ADDRESS
session_environment''', '''id() { echo 1001; }
stat() { echo 1001:700; }
timeout() { echo 'UNEXPECTED_BUS_LAUNCH'; return 0; }''')
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('UNEXPECTED_BUS_LAUNCH', r.stdout)

    def test_partial_packages_are_reported(self):
        r = self.run_function('packages', 'apk() { return 1; }')
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL: package pipewire', r.stdout)
        self.assertIn('FAIL: package wireplumber', r.stdout)

    def test_all_packages_present(self):
        r = self.run_function('packages', 'apk() { return 0; }')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('PASS: package pipewire-pulse', r.stdout)

    def test_custom_user_configuration_is_preserved(self):
        r = self.run_function('mkdir -p "$HOME/.config/pipewire"; user_conflicts')
        self.assertEqual(r.returncode, 42, r.stderr)
        self.assertIn('UNVERIFIED:', r.stdout)

    def test_generated_pulse_cookie_is_preserved_without_blocking_registration(self):
        r = self.run_function('mkdir -p "$HOME/.config/pulse"; printf test-cookie > "$HOME/.config/pulse/cookie"; user_conflicts; test "$(cat "$HOME/.config/pulse/cookie")" = test-cookie')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_custom_pulse_configuration_still_defers(self):
        r = self.run_function('mkdir -p "$HOME/.config/pulse"; touch "$HOME/.config/pulse/client.conf"; user_conflicts')
        self.assertEqual(r.returncode, 42)

    def test_first_login_creates_configuration_runlevel_before_registration(self):
        r = self.run_function('''session_environment() { return 0; }
packages() { return 0; }
configure_user''', '''pgrep() { return 1; }
timeout() { shift; "$@"; }
rc-update() { test -d "$HOME/.config/rc/runlevels/default"; }''')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_competing_server_is_not_killed(self):
        r = self.run_function('competition', 'pgrep() { return 0; }')
        self.assertEqual(r.returncode, 42)
        self.assertIn('competing', r.stdout)

    def test_missing_device_is_unverified(self):
        r = self.run_function('devices')
        self.assertEqual(r.returncode, 0)
        self.assertIn('UNVERIFIED: devices', r.stdout)

    def test_failed_service_status_never_reports_pass(self):
        r = self.run_function('services', 'rc-service() { return 1; }; pgrep() { return 1; }')
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL: service pipewire', r.stdout)
        self.assertIn('FAIL: service wireplumber', r.stdout)

    def test_full_path_process_names_from_busybox_are_recognized(self):
        prelude = '''rc-service() { return 0; }
pgrep() { for pattern; do :; done
 printf '%s\\n' /usr/bin/pipewire /usr/bin/wireplumber /usr/bin/pipewire-pulse | grep -Ex "$pattern" | awk '{print NR}'
}'''
        r = self.run_function('services', prelude)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_duplicate_full_path_process_is_not_healthy(self):
        prelude = '''rc-service() { return 0; }
pgrep() { for pattern; do :; done
 printf '%s\\n' /usr/bin/pipewire /usr/bin/pipewire /usr/bin/wireplumber /usr/bin/pipewire-pulse | grep -Ex "$pattern" | awk '{print NR}'
}'''
        r = self.run_function('services', prelude)
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL: service pipewire:', r.stdout)

    def test_full_path_competitor_is_detected(self):
        r = self.run_function('competition', '''pgrep() { for pattern; do :; done
 printf '%s\\n' /usr/bin/pulseaudio | grep -Ex "$pattern" >/dev/null
}''')
        self.assertEqual(r.returncode, 42, r.stdout + r.stderr)

    def test_similarly_named_helper_is_not_a_service(self):
        r = self.run_function('services', '''rc-service() { return 0; }
pgrep() { for pattern; do :; done
 printf '%s\\n' /usr/bin/pipewire-helper /usr/bin/wireplumber-helper /usr/bin/pipewire-pulse-helper | grep -Ex "$pattern" | awk '{print NR}'
}''')
        self.assertEqual(r.returncode, 1)

    def test_unavailable_repository_fails_without_registering_services(self):
        setup = '''mkdir -p "$HOME/etc/apk"
printf '3.24.4\\n' > "$HOME/etc/alpine-release"
printf 'https://example.invalid/alpine/v3.24/main\\n' > "$HOME/etc/apk/repositories"
configure_packages'''
        r = self.run_function(setup, '''apk() { case $1 in --print-arch) echo x86_64;; *) return 9;; esac; }
timeout() { shift; "$@"; }
pgrep() { return 1; }''')
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('FAIL: package installation incomplete', r.stdout)

    def test_registration_needs_no_login_session_and_repeats(self):
        # Regression: registration used to require a terminal inside the
        # graphical session, which a first Openbox login could not open.
        r = self.run_function('''unset XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS
mkdir -p "$HOME/etc/user/init.d"; touch "$HOME/etc/user/init.d/pipewire" "$HOME/etc/user/init.d/wireplumber" "$HOME/etc/user/init.d/pipewire-pulse"
register_self && register_self || exit
for service in pipewire wireplumber pipewire-pulse; do
 test "$(readlink "$HOME/.config/rc/runlevels/default/$service")" = "$HOME/etc/user/init.d/$service" || exit 9
done
test "$(ls "$HOME/.config/rc/runlevels/default" | wc -l)" = 3''', 'id() { echo 1001; }')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_registration_preserves_custom_user_audio_configuration(self):
        r = self.run_function('touch "$HOME/.asoundrc"; (register_self); code=$?; test ! -e "$HOME/.config/rc" && exit "$code"', 'id() { echo 1001; }')
        self.assertEqual(r.returncode, 42, r.stdout + r.stderr)

    def test_registration_refuses_root(self):
        r = self.run_function('register_self; code=$?; test ! -e "$HOME/.config/rc" && exit "$code"', 'id() { echo 0; }')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    ACCOUNTS = '''mkdir -p "$HOME/etc" "$HOME/home/alice" "$HOME/home/bob"
cat > "$HOME/etc/passwd" <<EOF
root:x:0:0:root:/root:/bin/sh
lightdm:x:100:101:lightdm:/var/lib/lightdm:/sbin/nologin
alice:x:1000:1000::$HOME/home/alice:/bin/sh
bob:x:1001:1001::$HOME/home/bob:/bin/sh
ghost:x:1002:1002::$HOME/home/absent:/bin/sh
service:x:1003:1003::$HOME/home/alice:/sbin/nologin
nobody:x:65534:65534:nobody:/:/sbin/nologin
EOF
SELF=/dev/null
'''

    def test_root_registers_each_ordinary_account_as_that_account_and_skel(self):
        r = self.run_function(self.ACCOUNTS + '''register_accounts || exit
cat "$HOME/su-calls"
for service in pipewire wireplumber pipewire-pulse; do
 test "$(readlink "$HOME/etc/skel/.config/rc/runlevels/default/$service")" = "$HOME/etc/user/init.d/$service" || exit 9
done
test ! -e "$HOME/home/alice/.config" && test ! -e "$HOME/home/bob/.config"''',
            '''su() { echo "$3" >> "$HOME/su-calls"; case $3 in bob) return 42;; esac; return 0; }''')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-2:], ['alice', 'bob'], r.stdout)
        self.assertIn('PASS: audio services registered for alice', r.stdout)
        self.assertIn('UNVERIFIED: custom audio configuration for bob preserved', r.stdout)
        for name in ('root', 'lightdm', 'ghost', 'service', 'nobody'):
            self.assertNotIn('for ' + name, r.stdout)

    def test_failed_account_registration_is_a_failure(self):
        r = self.run_function(self.ACCOUNTS + 'register_accounts', 'su() { return 1; }')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('FAIL: audio registration for alice', r.stdout)

    def test_custom_runlevel_target_is_not_overwritten(self):
        r = self.run_function('mkdir -p "$HOME/.config/rc/runlevels/default"; ln -s /custom/service "$HOME/.config/rc/runlevels/default/pipewire"; user_conflicts')
        self.assertEqual(r.returncode, 42, r.stderr)

    def test_missing_package_remains_a_verify_failure_with_healthy_services(self):
        r = self.run_function('''
packages() { return 1; }
session_environment() { return 0; }
competition() { return 0; }
devices() { :; }
for service in $SERVICES; do
 mkdir -p "$HOME/.config/rc/runlevels/default" "$HOME/etc/user/init.d"
 touch "$HOME/etc/user/init.d/$service"
 ln -s "$HOME/etc/user/init.d/$service" "$HOME/.config/rc/runlevels/default/$service"
done
verify''', '''rc-service() { return 0; }
pgrep() { echo 123; }
timeout() { echo 'Server Name: PulseAudio (on PipeWire 1.6.8)'; }''')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_broken_registration_is_not_a_pass(self):
        r = self.run_function('''
packages() { return 0; }
session_environment() { return 0; }
competition() { return 0; }
services() { return 0; }
devices() { :; }
mkdir -p "$HOME/.config/rc/runlevels/default"
for service in $SERVICES; do ln -s /missing "$HOME/.config/rc/runlevels/default/$service"; done
verify''', "timeout() { echo 'Server Name: PulseAudio (on PipeWire 1.6.8)'; }")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
