"""Nonprivileged fixtures; no host swap or service changes."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == 'nt', 'POSIX fixtures require Linux')
class MemoryTests(unittest.TestCase):
    def shell(self, body):
        source = (ROOT / 'modules/memory.sh').read_text().split('# Dispatch')[0]
        # POSIX dash forbids hyphens in function names used for these command mocks.
        source = source.replace('rc-service', 'rc_service').replace('rc-update', 'rc_update')
        body = body.replace('rc-service', 'rc_service').replace('rc-update', 'rc_update')
        with tempfile.TemporaryDirectory() as directory:
            for prefix in ('/etc/', '/proc/', '/sys/', '/run/', '/usr/'):
                source = source.replace(prefix, directory + prefix)
            return subprocess.run(['sh'], input=source + '\n' + body, text=True,
                capture_output=True, timeout=5, env={**os.environ, 'HOME': directory})

    def test_ram_tiers(self):
        # Zram equals installed RAM rounded up to 512 MiB, at most 8 GiB, on
        # every machine. The first two rows are the 2 GiB and 4 GiB test
        # machines and their old tier edges; they must not move.
        cases = [(2025368, 2048), (4089720, 4096), (1835008, 2048), (2097152, 2048),
                 (3932160, 4096), (4194304, 4096),
                 (900000, 1024),      # 1 GiB machine
                 (3000000, 3072),     # 3 GiB, or 4 GiB with shared graphics memory
                 (3700000, 4096),     # 4 GiB with a large graphics reserve
                 (6000000, 6144), (8000000, 8192), (8388608, 8192),
                 (16300000, 8192), (65000000, 8192)]
        for total, expected in cases:
            r = self.shell(f'mkdir -p "$HOME/proc"; echo "MemTotal: {total} kB" > "$HOME/proc/meminfo"; tier; echo "$size"')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), str(expected), total)

    def test_unreadable_ram_defers(self):
        for content in ('', 'MemTotal: unknown kB', 'MemTotal: 0 kB'):
            r = self.shell(f'mkdir -p "$HOME/proc"; echo "{content}" > "$HOME/proc/meminfo"; tier')
            self.assertEqual(r.returncode, 42, content)

    def test_custom_configuration_preserved(self):
        r = self.shell('mkdir -p "$HOME/etc/conf.d"; echo custom > "$HOME/etc/conf.d/zram-init"; size=2048; configuration')
        self.assertEqual(r.returncode, 42)

    def test_configuration_fifo_defers(self):
        r = self.shell('mkdir -p "$HOME/etc/conf.d"; mkfifo "$HOME/etc/conf.d/zram-init"; size=2048; configuration')
        self.assertEqual(r.returncode, 42)

    def test_managed_config_only_one_swap_no_reset(self):
        r = self.shell('size=2048; desired')
        self.assertEqual(r.returncode, 0)
        self.assertIn('num_devices=1', r.stdout)
        self.assertIn('algo0=lz4', r.stdout)
        self.assertIn('args0=-k', r.stdout)
        self.assertNotIn('type1', r.stdout)
        self.assertNotIn('/tmp', r.stdout)

    def test_runtime_rejects_missing_zram_even_native_success(self):
        r = self.shell('mkdir -p "$HOME/proc"; echo Filename > "$HOME/proc/swaps"; size=2048; runtime')
        self.assertNotEqual(r.returncode, 0)

    def test_active_custom_device_deferred(self):
        r = self.shell('mkdir -p "$HOME/sys/block/zram0"; echo 4096 > "$HOME/sys/block/zram0/disksize"; inactive')
        self.assertEqual(r.returncode, 42)

    def test_missing_disk_entry_not_zram_only(self):
        r = self.shell('mkdir -p "$HOME/etc" "$HOME/proc"; echo "/dev/nonexistent none swap defaults 0 0" > "$HOME/etc/fstab"; echo Filename > "$HOME/proc/swaps"; disk_policy')
        self.assertEqual(r.returncode, 42)

    def test_disk_priority_conflict_deferred(self):
        r = self.shell('block_device() { return 0; }; mkdir -p "$HOME/etc" "$HOME/proc"; echo "/dev/vdb none swap defaults 0 0" > "$HOME/etc/fstab"; printf "Filename Type Size Used Priority\\n/dev/vdb partition 4194304 0 32767\\n" > "$HOME/proc/swaps"; disk_policy')
        self.assertEqual(r.returncode, 42)
        self.assertIn('priority conflicts', r.stderr)

    def test_smaller_compatible_disk_is_preserved_and_measured(self):
        r = self.shell('block_device() { return 0; }; mkdir -p "$HOME/etc" "$HOME/proc"; echo "/dev/vdb none swap defaults 0 0" > "$HOME/etc/fstab"; printf "Filename Type Size Used Priority\\n/dev/vdb partition 1048576 0 -2\\n" > "$HOME/proc/swaps"; disk_policy; echo "$disk_bytes"')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '1073741824')

    def test_empty_disk_policy_valid_fallback(self):
        r = self.shell('mkdir -p "$HOME/etc" "$HOME/proc"; : > "$HOME/etc/fstab"; echo Filename > "$HOME/proc/swaps"; disk_policy; echo "$disk_bytes"')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), '0')

    def test_available_lz4_recognized_selected_or_unselected(self):
        for algorithms in ('[lzo-rle] lzo lz4 zstd', 'lzo-rle lzo [lz4] zstd'):
            r = self.shell('mkdir -p "$HOME/sys/block/zram0"; echo "' + algorithms + '" > "$HOME/sys/block/zram0/comp_algorithm"; lz4_available')
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_unavailable_lz4_rejected(self):
        r = self.shell('mkdir -p "$HOME/sys/block/zram0"; echo "[lzo] zstd" > "$HOME/sys/block/zram0/comp_algorithm"; lz4_available')
        self.assertEqual(r.returncode, 1)

    def test_unreadable_swap_inventory_fails_closed(self):
        r = self.shell('mkdir -p "$HOME/etc"; : > "$HOME/etc/fstab"; disk_policy')
        self.assertEqual(r.returncode, 1)

    def test_conflicting_persistent_priority_deferred(self):
        r = self.shell('mkdir -p "$HOME/etc" "$HOME/proc"; echo "/dev/vdb none swap pri=32767 0 0" > "$HOME/etc/fstab"; echo Filename > "$HOME/proc/swaps"; disk_policy')
        self.assertEqual(r.returncode, 42)
        self.assertIn('persistent swap policy', r.stderr)

    # --- RAM added or removed after the project wrote its file (2026-11-17) ---
    OLD_FILE = 'mkdir -p "$HOME/etc/conf.d" "$HOME/run"; size=2048; desired > "$HOME/etc/conf.d/zram-init"; '
    CHANGED_RAM = ('id() { echo 0; }; platform() { :; }; tier() { size=4096; }; custom_policy() { :; }; '
                   'disk_policy() { disk_bytes=0; }; inactive() { echo unexpected; exit 42; }; '
                   'apk() { echo unexpected; }; modprobe() { echo unexpected; }; '
                   'rc-update() { echo unexpected; }; rc-service() { echo unexpected; }; ')

    def test_own_file_for_other_ram_is_recognized(self):
        r = self.shell(self.OLD_FILE + 'size=4096; configuration; echo "$config_state"')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'resized'), r.stderr)

    def test_edited_file_is_still_custom(self):
        edits = ('echo "type1=swap" >> "$CONF"',                      # an extra line
                 'sed -i "s/^size0=.*/size0=3000/" "$CONF"',          # a size the project never writes
                 'sed -i "s/^size0=.*/size0=16384/" "$CONF"',         # above the cap
                 'sed -i "s/^size0=.*/size0=02048/" "$CONF"',
                 'sed -i "s/^algo0=.*/algo0=zstd/" "$CONF"',
                 'echo "size0=1024" >> "$CONF"')                      # two size lines
        for edit in edits:
            with self.subTest(edit=edit):
                r = self.shell(self.OLD_FILE + edit + '; size=4096; configuration')
                self.assertEqual(r.returncode, 42, r.stdout + r.stderr)
                self.assertIn('custom or unaudited', r.stderr)

    def test_setup_again_writes_the_new_size_and_leaves_the_running_device(self):
        r = self.shell(self.OLD_FILE + self.CHANGED_RAM + 'configure; code=$?; grep "^size0=" "$CONF"; '
                       'size=4096; desired | cmp -s - "$CONF" && echo exact; ls -A "$HOME/etc/conf.d"; exit $code')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('size0=4096\nexact\nzram-init\n', r.stdout)
        self.assertIn('takes effect at the next start', r.stdout)
        self.assertNotIn('unexpected', r.stdout)

    def test_setup_again_before_the_restart_changes_nothing(self):
        running = ('mkdir -p "$HOME/sys/block/zram0" "$HOME/proc"; echo 2147483648 > "$HOME/sys/block/zram0/disksize"; '
                   'echo "lzo [lz4] zstd" > "$HOME/sys/block/zram0/comp_algorithm"; : > "$HOME/proc/mounts"; '
                   'printf "Filename Type Size Used Priority\\n/dev/zram0 partition 2097148 0 16383\\n" > "$HOME/proc/swaps"; ')
        new_file = 'mkdir -p "$HOME/etc/conf.d" "$HOME/run"; size=4096; desired > "$HOME/etc/conf.d/zram-init"; '
        r = self.shell(new_file + running + self.CHANGED_RAM + 'configure')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('takes effect at the next start', r.stdout)
        self.assertNotIn('unexpected', r.stdout)
        # A device that is not the project's own is still refused, not reported as fine.
        r = self.shell(new_file + running.replace('16383', '5') + self.CHANGED_RAM + 'configure')
        self.assertEqual(r.returncode, 42, r.stdout + r.stderr)

    def test_verify_reports_a_size_for_other_ram(self):
        r = self.shell(self.OLD_FILE + self.CHANGED_RAM + 'verify')
        self.assertEqual(r.returncode, 42)
        self.assertIn('different amount of RAM', r.stderr)

    def configure_fixture(self, extra):
        return self.shell('''
mkdir -p "$HOME/run" "$HOME/etc/runlevels/boot"
id() { echo 0; }; platform() { :; }; tier() { size=2048; }
custom_policy() { :; }; disk_policy() { disk_bytes=0; }
configuration() { config_state=managed; }; inactive() { :; }
runtime() { return 1; }; modprobe() { :; }; lz4_available() { :; }
apk() { return 0; }; rc-update() { :; }; rc-service() { return 1; }
''' + extra + '\nconfigure')

    def test_package_unavailable_not_success(self):
        r = self.configure_fixture('apk() { return 1; }')
        self.assertEqual(r.returncode, 1)
        self.assertIn('package installation failed', r.stderr)

    def test_native_service_failure_not_success(self):
        r = self.configure_fixture('')
        self.assertEqual(r.returncode, 1)
        self.assertIn('service start failed', r.stderr)

    def test_native_success_without_runtime_not_success(self):
        r = self.configure_fixture('rc-service() { :; }')
        self.assertEqual(r.returncode, 1)
        self.assertIn('runtime verification failed', r.stderr)

    def test_ready_rerun_skips_package_and_service_mutations(self):
        r = self.configure_fixture('runtime() { :; }; verify() { :; }; apk() { echo unexpected; return 1; }; rc-update() { echo unexpected; return 1; }')
        self.assertEqual(r.returncode, 0)
        self.assertNotIn('unexpected', r.stdout)

    def test_wrong_boot_service_link_not_ready(self):
        r = self.shell('''
platform() { :; }; tier() { size=2048; }; configuration() { config_state=managed; }
custom_policy() { :; }; disk_policy() { disk_bytes=0; }; runtime() { :; }; rc-service() { :; }
mkdir -p "$HOME/etc/runlevels/boot" "$HOME/etc/init.d"
echo native > "$HOME/etc/init.d/zram-init"; chmod 755 "$HOME/etc/init.d/zram-init"
ln -s /nonexistent "$HOME/etc/runlevels/boot/zram-init"
verify
''')
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('"boot_registration":"PASS"', r.stdout)


if __name__ == '__main__':
    unittest.main()
