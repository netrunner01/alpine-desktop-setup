#!/usr/bin/python3 -I
"""First boot only. Transfer a single installer-owned Wi-Fi connection to iwd."""
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

SOURCE = Path('/etc/wpa_supplicant/wpa_supplicant.conf')
INTERFACES = Path('/etc/network/interfaces')
PROFILES = Path('/var/lib/iwd')
REQUEST = Path('/run/jwm-installer-wifi')
MARKER = '# Written by the Alpine Desktop Setup installer: one Wi-Fi network.'


def profile(text):
    match = re.fullmatch(re.escape(MARKER) + r'\nctrl_interface=/var/run/wpa_supplicant\nnetwork=\{\n'
                         r'\tssid=((?:[0-9a-f]{2}){1,32})\n'
                         r'(?:\tkey_mgmt=WPA-PSK\n\tpsk=([0-9a-f]{64})|'
                         r'\tkey_mgmt=SAE\n\tsae_password="([^"\x00-\x1f]{1,63})"\n\tieee80211w=2)\n\}\n', text)
    if not match:
        raise ValueError('Not an installer profile')
    raw, key, password = match.groups()
    ssid = bytes.fromhex(raw)
    name = ssid.decode('ascii') if re.fullmatch(rb'[A-Za-z0-9 _-]+', ssid) else '=' + raw
    secret = ('PreSharedKey=' + key if key else
              'Passphrase=' + password.replace('\\', '\\\\').replace(' ', r'\s'))
    return name + '.psk', '[Security]\n' + secret + '\n\n[Settings]\nAutoConnect=true\n'


def call(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=25, check=True).stdout


def online(dev):
    arch = call('apk', '--print-arch').strip()
    if arch not in (b'x86', b'x86_64'):
        return False
    index = 'https://dl-cdn.alpinelinux.org/alpine/v3.24/main/' + arch.decode() + '/APKINDEX.tar.gz'
    for _ in range(15):
        try:
            if (b'inet ' in call('ip', '-4', 'addr', 'show', 'dev', dev) and
                    b'via' in call('ip', '-4', 'route', 'show', 'default', 'dev', dev)):
                call('wget', '-q', '-T', '5', '-O', '/dev/null', index)
                return True
        except subprocess.SubprocessError:
            pass
        time.sleep(2)
    return False


def switch(dev, target, content, after):
    backup = Path(tempfile.mkdtemp(prefix='jwm-wifi-', dir='/var/lib'))
    before = INTERFACES.read_bytes()
    (backup / 'interfaces').write_bytes(before)
    with target.open('x') as stream:
        stream.write(content)
    try:
        call('ifdown', dev)
        call('rc-service', 'wpa_supplicant', 'stop')
        if subprocess.run(['pgrep', '-x', 'wpa_supplicant'], stdout=subprocess.DEVNULL).returncode != 1:
            raise RuntimeError('Supplicant still running')
        INTERFACES.write_bytes(after)
        call('rc-service', 'iwd', 'start')
        if not online(dev):
            raise RuntimeError('No wireless route')
        call('rc-update', 'add', 'iwd', 'default')
        call('rc-update', 'del', 'wpa_supplicant', 'boot')
        SOURCE.rename(backup / SOURCE.name)
        return 0
    except (OSError, subprocess.SubprocessError, RuntimeError):
        # Keep trying the remaining recovery operations even if one fails.
        def attempt(*args):
            try:
                call(*args)
                return True
            except (OSError, subprocess.SubprocessError):
                return False
        attempt('rc-update', 'del', 'iwd', 'default')
        attempt('rc-service', 'iwd', 'stop')
        INTERFACES.write_bytes(before)
        if target.exists():
            target.rename(backup / target.name)
        attempt('rc-update', 'add', 'wpa_supplicant', 'boot')
        attempt('rc-service', 'wpa_supplicant', 'start')
        attempt('ifup', dev)
        if (Path('/etc/runlevels/boot/wpa_supplicant').exists()
                and not Path('/etc/runlevels/default/iwd').exists() and online(dev)):
            return 1
        return 2


def main(dev):
    os.umask(0o077)
    if (not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}', dev)
            or REQUEST.read_text().strip() != dev
            or not (Path('/sys/class/net') / dev / 'phy80211').exists()
            or not Path('/etc/runlevels/boot/wpa_supplicant').exists()
            or any(Path('/etc/runlevels', level, 'iwd').exists() for level in ('boot', 'default'))
            or INTERFACES.is_symlink() or PROFILES.is_symlink()):
        return 2
    info = SOURCE.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o077:
        return 2
    name, content = profile(SOURCE.read_text())
    after = call('awk', '-v', 'target=' + dev, '-v', 'mode=handoff', '-f',
                 '/usr/local/libexec/jwm-interfaces.awk', str(INTERFACES))
    PROFILES.mkdir(mode=0o700, exist_ok=True)
    if any(PROFILES.glob('*.psk')) or not online(dev):
        return 2
    return switch(dev, PROFILES / name, content, after)


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1]))
    except (ValueError, IndexError, OSError, subprocess.SubprocessError):
        sys.exit(2)
