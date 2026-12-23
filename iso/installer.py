#!/usr/bin/python3 -I
"""Alpine Desktop Setup installation front-end.

This program asks questions and then runs Alpine's own installer. It contains
no partitioning, formatting or bootloader code: "setup-alpine" and "setup-disk"
do all of that from an answer file. The one disk action offered is to erase a
whole disk the person picked and confirmed by typing its name. Dual boot,
resizing and encryption are not offered here; use "setup-alpine" for those.

After Alpine is installed it places the verified desktop setup files on the new
disk and registers a one-time first-start step that runs the same documented
command a person would ("desktop-media.sh offline PROFILE configure"), then
restarts once into the graphical login.

  installer.py                 graphical front-end (when a display is available)
  installer.py --auto FILE     unattended run from a JSON file, for testing
  installer.py --list-disks    show the disks it would offer, and why not others
"""
import argparse
import json
import os
import platform
import re
import shlex
import subprocess
import sys
from pathlib import Path

PROFILES = {'xfce': 'XFCE', 'lxqt': 'LXQt', 'openbox': 'Openbox Lite', 'mate': 'MATE', 'jwm': 'JWM Ultralight'}
REPOSITORIES = ('https://dl-cdn.alpinelinux.org/alpine/v3.24/main',
                'https://dl-cdn.alpinelinux.org/alpine/v3.24/community')
MINIMUM_DISK_BYTES = 8 * 1024 ** 3
RESERVED_NAMES = {'root', 'daemon', 'bin', 'sys', 'adm', 'lp', 'sync', 'shutdown', 'halt', 'mail', 'news',
                  'uucp', 'operator', 'man', 'postmaster', 'cron', 'ftp', 'sshd', 'at', 'squid', 'xfs',
                  'games', 'cyrus', 'vpopmail', 'ntp', 'smmsp', 'guest', 'nobody', 'wheel', 'audio', 'video'}
FIRSTBOOT = '/etc/local.d/alpine-desktop-setup.start'
LIVE_START = '/etc/local.d/alpine-desktop-installer.start'  # written by genapkovl-desktop.sh
FIRSTBOOT_LOG = '/var/log/alpine-desktop-setup.log'
FIRSTBOOT_STATUS = '/var/lib/alpine-desktop/setup-status'
RESULT_FILE = '/tmp/alpine-desktop-installer.result'
# Colors of the two looks. The person can switch with the button or Alt+T.
THEMES = {
    'dark': dict(window='#1e1f22', text='#e8e8e8', field='#2b2d31', button='#3a3d42', active='#4b4f56',
                 select='#2f6fbd', select_text='#ffffff', disabled='#8b9096',
                 error='#ff8080', ok='#7bd88f', muted='#a4a9b0'),
    'light': dict(window='#f4f4f4', text='#1a1a1a', field='#ffffff', button='#e1e1e1', active='#cfcfcf',
                  select='#2f6fbd', select_text='#ffffff', disabled='#6f6f6f',
                  error='#b00020', ok='#006400', muted='#5c5c5c'),
}
DEFAULT_THEME = 'dark'

# The screens are a column of this size in the middle of the display, so text
# and buttons never sit at the edge of a monitor.
PAGE_WIDTH, PAGE_HEIGHT = 860, 700


def page_margins(screen_width, screen_height):
    """Empty space beside and above/below the page on a display of this size."""
    return (max(screen_width // 20, (screen_width - PAGE_WIDTH) // 2),
            max(screen_height // 20, (screen_height - PAGE_HEIGHT) // 2))


# The live medium keeps the signed setup files here. The label written into
# bootstrap.py when the medium was built says what kind of build this is.
DISTRIBUTION = Path('/opt/alpine-desktop')
BUILD_NOTES = {
    'TEST_ONLY': 'This is a TEST_ONLY build, not a published release.',
    'UNOFFICIAL': 'This is an unofficial build, not a published release.',
    # A published release says nothing.
    'PRODUCTION': '',
}


def build_identity(directory=DISTRIBUTION):
    try:
        text = (directory / 'bootstrap.py').read_text(encoding='utf-8')
    except OSError:
        return 'TEST_ONLY'
    found = re.search(r"^IDENTITY = '([A-Z_]+)'  # RELEASE_IDENTITY$", text, re.MULTILINE)
    return found.group(1) if found and found.group(1) in BUILD_NOTES else 'TEST_ONLY'


def build_version(directory=DISTRIBUTION):
    """The project's version from the same signed entry file; '' when it cannot be read."""
    try:
        text = (directory / 'bootstrap.py').read_text(encoding='utf-8')
    except OSError:
        return ''
    found = re.search(r"^VERSION = '([0-9]+(?:\.[0-9]+){1,2})'  # PROJECT_VERSION$", text, re.MULTILINE)
    return found.group(1) if found else ''


class Refused(ValueError):
    """A choice the installer will not act on; the message is shown to the person."""


# ---------------------------------------------------------------- validation

def check_username(name):
    if not isinstance(name, str) or not re.fullmatch(r'[a-z_][a-z0-9_-]{0,30}', name):
        raise Refused('The user name must start with a lower-case letter and use only lower-case letters, digits, - and _.')
    if name in RESERVED_NAMES:
        raise Refused('"{}" is reserved by the system. Choose another user name.'.format(name))
    return name


def check_hostname(name):
    if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', name):
        raise Refused('The computer name may use letters, digits and - only, and cannot start or end with -.')
    return name


def check_password(password, label='password'):
    if not isinstance(password, str) or len(password) < 6:
        raise Refused('The {} must be at least 6 characters long.'.format(label))
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        raise Refused('The {} cannot contain control characters.'.format(label))
    return password


def check_timezone(zone):
    if not isinstance(zone, str) or not re.fullmatch(r'[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+){0,2}', zone):
        raise Refused('Unknown time zone.')
    return zone


def check_keymap(layout):
    if not isinstance(layout, str) or not re.fullmatch(r'[a-z]{2,8}(-[a-z0-9]{1,16})?', layout):
        raise Refused('Unknown keyboard layout.')
    return layout


def check_interface(name):
    if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}', name) or name == 'lo':
        raise Refused('No usable network interface was found.')
    return name


def check_wifi_name(name):
    """The Wi-Fi network's name as shown on the summary screen; never used in a command."""
    if not isinstance(name, str) or not 1 <= len(name) <= 64 or any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise Refused('Choose a Wi-Fi network from the list.')
    return name


def offered_profiles(machine=None):
    """The desktops this medium offers. The 32-bit edition has LXQt and JWM Ultralight."""
    machine = platform.machine() if machine is None else machine
    return ('lxqt', 'jwm') if re.fullmatch(r'i[3-6]86', machine) else tuple(PROFILES)


def desktop_note(profiles):
    """The line under the list on the "Choose a desktop" page."""
    if tuple(profiles) == ('lxqt', 'jwm'):
        return 'This is the 32-bit edition. Choose LXQt or JWM Ultralight.'
    return 'You can only choose one here. XFCE, LXQt, Openbox Lite and JWM Ultralight are meant for older computers with little memory.'


def check_config(config):
    """Return a cleaned copy of the person's choices, or raise Refused."""
    if not isinstance(config, dict):
        raise Refused('Invalid installation choices.')
    profile = config.get('profile')
    if profile not in PROFILES:
        raise Refused('Choose one of the desktops.')
    disk = config.get('disk')
    if not isinstance(disk, str) or not re.fullmatch(r'/dev/[a-z][a-z0-9]{1,14}', disk):
        raise Refused('Choose the disk to install to.')
    if config.get('erase_confirmation') != disk:
        raise Refused('To erase {0}, type exactly {0} in the confirmation box.'.format(disk))
    # The confirmation stays in the cleaned copy so that checking it again,
    # as install() does, still requires it.
    clean = dict(profile=profile, disk=disk, erase_confirmation=disk,
                 hostname=check_hostname(config.get('hostname', 'alpine-desktop')),
                 username=check_username(config.get('username')),
                 password=check_password(config.get('password')),
                 timezone=check_timezone(config.get('timezone', 'UTC')),
                 keymap=check_keymap(config.get('keymap', 'us')),
                 interface=check_interface(config.get('interface')))
    clean['root_password'] = check_password(config.get('root_password') or clean['password'], 'administrator password')
    # Present only for an installation over Wi-Fi that the installer has
    # already connected: the network's name, for display.
    if config.get('wifi') is not None:
        clean['wifi'] = check_wifi_name(config['wifi'])
    return clean


# --------------------------------------------------------------------- disks

def describe_contents(filesystems):
    """Plain-language summary of what a disk appears to hold, from its filesystem types."""
    kinds = {kind.lower() for kind in filesystems if kind}
    notes = []
    if kinds & {'ntfs', 'bitlocker', 'refs', 'exfat'} or 'vfat' in kinds and 'ntfs' in kinds:
        notes.append('Windows or Windows data')
    if kinds & {'ext2', 'ext3', 'ext4', 'btrfs', 'xfs', 'f2fs'}:
        notes.append('a Linux system or Linux data')
    if kinds & {'crypto_luks', 'lvm2_member', 'linux_raid_member', 'zfs_member'}:
        notes.append('encrypted or volume-managed storage')
    if kinds & {'apfs', 'hfsplus', 'hfs'}:
        notes.append('macOS data')
    if 'vfat' in kinds and not notes:
        notes.append('a FAT partition')
    known = {'ntfs', 'bitlocker', 'refs', 'exfat', 'vfat', 'ext2', 'ext3', 'ext4', 'btrfs', 'xfs', 'f2fs', 'swap',
             'crypto_luks', 'lvm2_member', 'linux_raid_member', 'zfs_member', 'apfs', 'hfsplus', 'hfs', 'iso9660'}
    if kinds - known:
        notes.append('data of an unrecognized type')
    if not notes:
        return 'No recognizable data'
    return 'Contains ' + ', '.join(notes)


def offered_disks(report, boot_devices=()):
    """Split lsblk's JSON report into disks that may be offered and reasons for the rest.

    report: parsed output of
      lsblk -J -b -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,RM,RO,MODEL,TRAN
    boot_devices: device names the running live system was started from.
    """
    offered, excluded = [], []
    for device in report.get('blockdevices', []):
        if device.get('type') != 'disk':
            continue
        name = device.get('name', '')
        path = '/dev/' + name
        children = device.get('children') or []
        filesystems = [device.get('fstype')] + [child.get('fstype') for child in children]
        mounted = [m for m in [device.get('mountpoint')] + [child.get('mountpoint') for child in children] if m]
        size = int(device.get('size') or 0)
        entry = dict(path=path, size=size, model=(device.get('model') or '').strip() or 'Unknown model',
                     transport=device.get('tran') or '', partitions=len(children),
                     contents=describe_contents(filesystems))
        reason = None
        if not re.fullmatch(r'[a-z][a-z0-9]{1,14}', name):
            reason = 'unsupported device name'
        elif name in boot_devices or any(child.get('name') in boot_devices for child in children):
            reason = 'this is the installation medium'
        elif mounted:
            reason = 'in use by the running system'
        elif str(device.get('ro')) in ('1', 'True', 'true'):
            reason = 'read-only'
        elif size < MINIMUM_DISK_BYTES:
            reason = 'smaller than 8 GiB'
        if reason:
            excluded.append(dict(entry, reason=reason))
        else:
            offered.append(entry)
    return offered, excluded


def root_partition(report, disk):
    """The installed root filesystem on DISK after setup-disk: its largest ext4 partition."""
    for device in report.get('blockdevices', []):
        if '/dev/' + device.get('name', '') != disk:
            continue
        candidates = [child for child in device.get('children') or [] if child.get('fstype') == 'ext4']
        if not candidates:
            break
        best = max(candidates, key=lambda child: int(child.get('size') or 0))
        return '/dev/' + best['name']
    raise Refused('Alpine did not leave an installed system on {}.'.format(disk))


# ------------------------------------------------------------ generated text

def answer_file(config):
    """Answer file for Alpine's setup-alpine. No password appears in it."""
    lines = [
        'KEYMAPOPTS="{0} {0}"'.format(config['keymap']),
        'HOSTNAMEOPTS={}'.format(config['hostname']),
        'DEVDOPTS=mdev',
        'INTERFACESOPTS="auto lo\niface lo inet loopback\n\nauto {0}\niface {0} inet dhcp\n"'.format(config['interface']),
        'TIMEZONEOPTS="-z {}"'.format(config['timezone']),
        'PROXYOPTS=none',
        'APKREPOSOPTS="{}"'.format(' '.join(REPOSITORIES)),
        # Alpine's own setup-user creates the account as an administrator
        # (wheel group and doas). The password is set after installation.
        'USEROPTS="-a {}"'.format(config['username']),
        'SSHDOPTS=none',
        'NTPOPTS=none',
        'DISKOPTS="-m sys {}"'.format(config['disk']),
        'LBUOPTS=none',
        'APKCACHEOPTS=none',
    ]
    if config.get('wifi'):
        # Alpine's installer imports this Wi-Fi settings file and starts Wi-Fi
        # at boot on the installed system. Only the path appears here.
        lines.append('WIFIOPTS="{}"'.format(WIFI_COPY))
    return '\n'.join(lines) + '\n'


def firstboot_script(profile, interface, wifi=False):
    """One-time step run at the first start of the installed system."""
    if profile not in PROFILES:
        raise Refused('Unknown desktop')
    check_interface(interface)
    hint = ('Check that the Wi-Fi network is in range, then restart the computer.' if wifi
            else 'Check the network cable, then restart the computer.')
    native = {'xfce': 'xfce4-session', 'lxqt': 'lxqt-session', 'mate': 'mate-session-manager'}.get(profile, '')
    return '''#!/bin/sh
# Installed by the Alpine Desktop Setup installer. Runs once, at the first
# start of the new system, then removes itself. It runs the same documented
# setup command a person would type and restarts once when that succeeds.
PROFILE={profile}
INTERFACE={interface}
NATIVE={native}
WIFI={wireless}
LOG={log}
STATUS={status}
SELF={self}
ACTIVATE=/usr/local/lib/alpine-desktop/network.sh
say() {{ echo "$*" | tee -a "$LOG" > /dev/tty1 2>/dev/null || echo "$*" >> "$LOG"; }}
mkdir -p "${{STATUS%/*}}"
say ''
say '==== Alpine Desktop Setup: finishing the installation ===='
say 'Desktop packages are being downloaded and set up. This takes several'
say 'minutes and needs the network. Do not switch the computer off.'
waited=0
while [ "$waited" -lt 60 ] && ! ip -4 route show default | grep -q via; do sleep 2; waited=$((waited + 2)); done
{{
    code=0
    if [ -n "$NATIVE" ] && ! apk info -e "$NATIVE" >/dev/null 2>&1; then
        setup-desktop "$PROFILE" || code=$?
    fi
    if [ "$code" = 0 ]; then
        if [ "$PROFILE" = jwm ] && [ "$WIFI" = yes ]; then
            (umask 077; echo "$INTERFACE" > /run/jwm-installer-wifi)
        fi
        sh /opt/alpine-desktop/desktop-media.sh offline "$PROFILE" configure "$INTERFACE"
        code=$?
    fi
    echo "$code" > "$STATUS"
}} > "$LOG.last" 2>&1
cat "$LOG.last" >> "$LOG"
code=$(cat "$STATUS")
# Status 42 alone is not proof: setup also ends with 42 when it stops early at
# settings it will not overwrite. Only its own closing line says it finished.
if [ "$code" = 42 ] && ! grep -q 'system setup finished. Nothing failed.' "$LOG.last"; then
    code=stopped
fi
if [ "$code" = 42 ]; then
    rm -f "$SELF"
    say 'Setup finished. Nothing failed.'
    # Hand the wired connection to the desktop's network controls, so the
    # network icon tells the truth after login. This is the same guarded command
    # the text instructions give a person; it runs here because this is the
    # computer's own first start, with nobody connected from elsewhere. Its
    # checks need a local console, so it is given this computer's own screen.
    # If it declines or fails it restores what was there and the network keeps
    # working the old way.
    network='not switched on'
    if [ "$PROFILE" = jwm ]; then
        network=native
        if [ "$WIFI" = yes ]; then
            say 'Transferring the installer Wi-Fi connection to iwd...'
            rc-service dbus start >> "$LOG" 2>&1
            /usr/local/libexec/jwm-wifi "$INTERFACE" >> "$LOG" 2>&1
            case $? in
                0) network=iwd;;
                1) network=restored;;
                *) network=unverified;;
            esac
        fi
    elif [ -f "$ACTIVATE" ]; then
        say 'Switching on the desktop network controls (the network pauses briefly)...'
        # NetworkManager needs the system message bus. While the computer is
        # still starting, OpenRC does not start that for it ("cannot start
        # networkmanager as dbus would not start", observed 2026-11-16), so
        # start it here. The login screen needs it at the next start anyway.
        rc-service dbus start >> "$LOG" 2>&1
        if sh "$ACTIVATE" activate "$INTERFACE" < /dev/tty1 >> "$LOG" 2>&1; then network=on; fi
    fi
    echo "$network" > "${{STATUS%/*}}/network-controls"
    if [ "$network" = native ]; then
        say 'Keeping wired networking and using iwd for wireless.'
    elif [ "$network" = iwd ]; then
        say 'Wi-Fi is connected through iwd.'
    elif [ "$network" = restored ]; then
        say 'iwd could not connect. The original Wi-Fi connection has been restored.'
    elif [ "$network" = unverified ]; then
        say 'Wi-Fi transfer could not be verified. Check networking after restart.'
    elif [ "$network" = on ]; then
        say 'Desktop network controls are on.'
    else
        say 'Desktop network controls were not switched on; the network keeps working as before.'
        say "The reason is in $LOG."
    fi
    say 'The computer restarts in 10 seconds and shows the graphical login.'
    sleep 10
    reboot
elif [ "$code" = stopped ]; then
    say 'Setup stopped before it finished: it found existing settings it will'
    say "not overwrite. The UNVERIFIED lines in $LOG name them."
    say 'It will be tried again the next time the computer starts.'
else
    say "Setup did NOT finish (status $code). The details are in $LOG."
    say 'It will be tried again the next time the computer starts.'
    say '{hint}'
fi
'''.format(profile=profile, interface=interface, native=native, log=FIRSTBOOT_LOG,
           status=FIRSTBOOT_STATUS, self=FIRSTBOOT, hint=hint, wireless="yes" if wifi else "no")


def steps(config, media, root):
    """The commands the installer runs, in order, as (label, argv, environment, stdin text).

    Shown here in one place so they can be reviewed and tested without running
    anything. Nothing below erases a disk except Alpine's own setup-alpine.
    """
    target = '/mnt'
    return [
        ('Installing Alpine Linux to ' + config['disk'],
         ['setup-alpine', '-e', '-f', '/tmp/alpine-desktop-answers'],
         {'ERASE_DISKS': config['disk']}, None),
        ('Opening the installed system', ['mount', root, target], {}, None),
        # Alpine's installer copies /etc from the live medium, including the entry
        # that starts this installer. It has no purpose on the installed system.
        ('Removing the live medium start entry', ['rm', '-f', target + LIVE_START], {}, None),
        ('Setting the passwords', ['chroot', target, 'chpasswd', '-c', 'sha512'], {},
         'root:{}\n{}:{}\n'.format(config['root_password'], config['username'], config['password'])),
        ('Adding verification tools from the installation medium',
         ['apk', '--root', target, '--no-network', '--repository', str(media.parent / 'apks'),
          'add', 'python3', 'minisign', 'curl', 'ca-certificates'], {}, None),
        ('Making the installation medium visible to the installed system',
         ['mount', '--bind', str(media.parent), target + '/media/cdrom'], {}, None),
        ('Copying the verified setup files',
         ['chroot', target, '/usr/bin/python3', '-I', '/media/cdrom/desktop/install-local.py'], {}, None),
        ('Registering the first-start step', ['chroot', target, 'rc-update', 'add', 'local', 'default'], {}, None),
        ('Releasing the installation medium', ['umount', target + '/media/cdrom'], {}, None),
        ('Closing the installed system', ['umount', target], {}, None),
    ]


# ------------------------------------------------------------------- running

def read_disks():
    output = subprocess.check_output(
        ['lsblk', '-J', '-b', '-o', 'NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,RM,RO,MODEL,TRAN'], text=True)
    return json.loads(output)


def boot_devices():
    """Block devices the live system was started from (never offered as a target)."""
    names = set()
    try:
        for line in Path('/proc/mounts').read_text().splitlines():
            source, mountpoint = line.split()[:2]
            if mountpoint.startswith('/media/') and source.startswith('/dev/'):
                names.add(source[5:])
                names.add(re.sub(r'p?[0-9]+$', '', source[5:]))
    except OSError:
        pass
    return names


def find_media():
    """The desktop/ directory of the mounted installation medium."""
    for base in sorted(Path('/media').glob('*')):
        candidate = base / 'desktop'
        if (candidate / 'install-local.py').is_file() and (base / 'apks').is_dir():
            return candidate
    raise Refused('The installation medium is not mounted under /media. Start from the installation medium.')


def wired_interface():
    for path in sorted(Path('/sys/class/net').glob('*')):
        if path.name != 'lo' and not (path / 'wireless').exists() and (path / 'device').exists():
            return path.name
    raise Refused('No wired network interface was found.')


# ------------------------------------------------------------------ wireless
#
# Only password networks (WPA2-Personal and WPA3-Personal) are handled. Open,
# hidden and work/school-login networks are left to the text installer.

WIFI_MARKER = '# Written by the Alpine Desktop Setup installer: one Wi-Fi network.'
WIFI_CONFIG = '/etc/wpa_supplicant/wpa_supplicant.conf'
# A second copy for Alpine's installer to import (WIFIOPTS). It cannot be given
# the file above: it copies the named file onto that same path.
WIFI_COPY = '/tmp/alpine-desktop-wifi.conf'


def wireless_interfaces(base=Path('/sys/class/net')):
    """Names of network interfaces that are Wi-Fi radios."""
    return sorted(path.name for path in Path(base).glob('*')
                  if (path / 'phy80211').exists() or (path / 'wireless').exists())


def _ssid_bytes(shown):
    """The exact bytes of a network name as "iw" prints it (\\xNN and \\\\ escapes)."""
    out, index = bytearray(), 0
    while index < len(shown):
        if shown.startswith('\\x', index) and re.fullmatch(r'[0-9a-fA-F]{2}', shown[index + 2:index + 4]):
            out.append(int(shown[index + 2:index + 4], 16))
            index += 4
        elif shown.startswith('\\\\', index):
            out.append(0x5c)
            index += 2
        else:
            out += shown[index].encode('utf-8')
            index += 1
    return bytes(out)


def _scan_entries(text):
    """Every named network in the output of "iw dev IFACE scan", strongest signal first."""
    entries, current = [], None
    for line in (text or '').splitlines():
        if line.startswith('BSS '):
            current = dict(ssid=b'', signal=-200.0, suites='', protected=False)
            entries.append(current)
            continue
        if current is None:
            continue
        field = line.lstrip('\t ')
        if field.startswith('SSID:'):
            current['ssid'] = _ssid_bytes(field[5:].strip(' ') if field[5:].strip() else '')
        elif field.startswith('signal:'):
            try:
                current['signal'] = float(field.split()[1])
            except (IndexError, ValueError):
                pass
        if 'Authentication suites:' in line:
            current['suites'] += ' ' + line.split('Authentication suites:', 1)[1]
        if field.startswith('capability:') and 'Privacy' in field:
            current['protected'] = True
    best = {}
    for entry in entries:
        ssid = entry['ssid']
        if not ssid.strip(b'\x00'):
            continue  # hidden: no name to show
        if ssid not in best or entry['signal'] > best[ssid]['signal']:
            best[ssid] = entry
    found = []
    for ssid, entry in best.items():
        if 'PSK' in entry['suites']:
            security = 'wpa2'  # also networks offering both WPA2 and WPA3
        elif 'SAE' in entry['suites']:
            security = 'wpa3'
        elif entry['suites'].strip():
            security = 'login'
        else:
            security = 'open'
        found.append(dict(ssid=ssid, name=ssid.decode('utf-8', 'replace'), signal=entry['signal'], security=security))
    return sorted(found, key=lambda network: (-network['signal'], network['name']))


def parse_scan(text):
    """Networks a person can pick here: named, with one shared password."""
    return [network for network in _scan_entries(text) if network['security'] in ('wpa2', 'wpa3')]


def unsupported_networks(text):
    """How many named networks were found but are not offered (open, or needing a login)."""
    return sum(1 for network in _scan_entries(text) if network['security'] not in ('wpa2', 'wpa3'))


def check_wifi(ssid, password):
    if not isinstance(ssid, bytes) or not 1 <= len(ssid) <= 32:
        raise Refused('Choose a Wi-Fi network from the list.')
    if not isinstance(password, str) or not 8 <= len(password.encode('utf-8')) <= 63:
        raise Refused('A Wi-Fi password is 8 to 63 characters long.')
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        raise Refused('The Wi-Fi password cannot contain control characters.')


def wifi_config(ssid, password, security):
    """Settings for Alpine's Wi-Fi program (wpa_supplicant): exactly one network.

    The network name is written as hexadecimal digits so that no character in
    it can change the meaning of the file.
    """
    check_wifi(ssid, password)
    lines = [WIFI_MARKER, 'ctrl_interface=/var/run/wpa_supplicant', 'network={', '\tssid=' + ssid.hex()]
    if security == 'wpa2':
        import hashlib
        # The standard WPA2 key derivation. The file then holds this key, not the password.
        key = hashlib.pbkdf2_hmac('sha1', password.encode('utf-8'), ssid, 4096, 32)
        lines += ['\tkey_mgmt=WPA-PSK', '\tpsk=' + key.hex()]
    elif security == 'wpa3':
        # WPA3 has no stored-key form; the password itself is needed each time.
        lines += ['\tkey_mgmt=SAE', '\tsae_password="{}"'.format(password), '\tieee80211w=2']
    else:
        raise Refused('Only Wi-Fi networks with one shared password are supported here.')
    return '\n'.join(lines + ['}']) + '\n'


def _write_private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise Refused('{} is a link; it was left alone.'.format(path))
    handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, 'w') as stream:
        stream.write(text)
    path.chmod(0o600)


def _output(run, command, timeout=30):
    try:
        done = run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return 1, ''
    return done.returncode, done.stdout or ''


def wifi_switched_off(base=Path('/sys/class/rfkill')):
    """True when a hardware switch or key has turned the Wi-Fi radio off.

    A radio turned off only by software is turned back on here; a hardware
    switch cannot be changed from software.
    """
    hard = False
    for entry in sorted(Path(base).glob('rfkill*')):
        try:
            if (entry / 'type').read_text().strip() != 'wlan':
                continue
            if (entry / 'hard').read_text().strip() == '1':
                hard = True
            elif (entry / 'soft').read_text().strip() == '1':
                (entry / 'soft').write_text('0\n')
        except OSError:
            continue
    return hard


def scan_text(interface, run=subprocess.run):
    """Raw scan output. Installs Alpine's Wi-Fi tools from the medium on first use."""
    check_interface(interface)
    _output(run, ['apk', 'add', '--no-network', '--quiet', 'iw', 'wpa_supplicant'], timeout=120)
    _output(run, ['ip', 'link', 'set', 'dev', interface, 'up'])
    return _output(run, ['iw', 'dev', interface, 'scan'], timeout=40)[1]


def scan_wifi(interface, run=subprocess.run):
    """Networks in range that can be picked here."""
    return parse_scan(scan_text(interface, run))


def forget_wifi(interface, run=subprocess.run, root=Path('/')):
    """Undo connect_wifi, so a wired installation carries no Wi-Fi settings to the disk."""
    check_interface(interface)
    _output(run, ['ifdown', '-f', interface])
    _output(run, ['rc-service', 'wpa_supplicant', 'stop'], timeout=60)
    root = Path(root)
    for name in (WIFI_CONFIG, WIFI_COPY):
        path = root / name.lstrip('/')
        # Only a file this installer wrote is removed.
        if path.is_file() and not path.is_symlink() and path.read_text().startswith(WIFI_MARKER):
            path.unlink()
    service = root / 'etc/conf.d/wpa_supplicant'
    if service.is_file():
        kept = [line for line in service.read_text().splitlines() if line != 'wpa_supplicant_args="-i{}"'.format(interface)]
        service.write_text('\n'.join(kept) + '\n' if kept else '')


def signal_words(dbm):
    return 'strong' if dbm >= -60 else 'good' if dbm >= -72 else 'weak'


class LiveWifi:
    """What the Wi-Fi screen needs from this computer. Replaced by a stand-in in screen tests."""

    def interfaces(self):
        return wireless_interfaces()

    def switched_off(self):
        return wifi_switched_off()

    def scan(self, interface):
        """(networks that can be picked, number of named networks left out)."""
        text = scan_text(interface)
        return parse_scan(text), unsupported_networks(text)

    def connect(self, interface, network, password):
        return connect_wifi(interface, network['ssid'], password, network['security'])

    def forget(self, interface):
        forget_wifi(interface)


def connect_wifi(interface, ssid, password, security, run=subprocess.run, sleep=None, root=Path('/')):
    """Join the network on the live system. Returns None, or what went wrong in plain words.

    The password goes only into two root-only files; it is never part of a command.
    """
    import time
    sleep = sleep or time.sleep
    check_interface(interface)
    text = wifi_config(ssid, password, security)
    root = Path(root)
    _write_private(root / WIFI_CONFIG.lstrip('/'), text)
    _write_private(root / WIFI_COPY.lstrip('/'), text)
    # Tell Alpine's Wi-Fi service which radio to use, the way its own setup does.
    service = root / 'etc/conf.d/wpa_supplicant'
    kept = [line for line in (service.read_text().splitlines() if service.is_file() else [])
            if not line.startswith('wpa_supplicant_args=')]
    service.parent.mkdir(parents=True, exist_ok=True)
    service.write_text('\n'.join(kept + ['wpa_supplicant_args="-i{}"'.format(interface)]) + '\n')
    interfaces = root / 'etc/network/interfaces'
    interfaces.parent.mkdir(parents=True, exist_ok=True)
    interfaces.write_text('auto lo\niface lo inet loopback\n\nauto {0}\niface {0} inet dhcp\n'.format(interface))
    _output(run, ['ifdown', '-f', interface])
    _output(run, ['rc-service', 'wpa_supplicant', 'restart'], timeout=60)
    for _ in range(30):
        if 'wpa_state=COMPLETED' in _output(run, ['wpa_cli', '-i', interface, 'status'])[1]:
            break
        sleep(1)
    else:
        return ('Could not join the network. The password may be wrong, or the signal is too weak. '
                'Check the password and try again.')
    _output(run, ['ifup', interface], timeout=60)
    for _ in range(20):
        if ' via ' in _output(run, ['ip', '-4', 'route', 'show', 'default'])[1]:
            return None
        sleep(1)
    return 'Joined the network, but it gave this computer no address. Try again, or choose another network.'


def readable_lines(output):
    """Command output without terminal control codes or progress-bar lines."""
    lines = []
    # A bar is redrawn in place with cursor save/restore and erase-line codes,
    # so those are where one piece of output ends and the next begins.
    text = re.sub(r'\x1b[78]|\x1b\[[0-9;]*K|\r', '\n', output or '')
    for line in text.splitlines():
        line = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b[=>]', '', line).rstrip()
        # apk draws "NN% ####" bars; they are noise in a log.
        if not line.strip() or re.fullmatch(r'[\s0-9%▀-▟#=>.-]*', line):
            continue
        lines.append(line)
    return lines


def optical_source(mounts, mountpoint):
    """Only the optical device holding this installer, never another drive or USB."""
    sources = [fields[0] for line in mounts.splitlines()
               if len(fields := line.split()) >= 3 and fields[1] == str(mountpoint)]
    if len(sources) == 1 and re.fullmatch(r'/dev/sr[0-9]+', sources[0]):
        return sources[0]
    return None


def release_modules(run, log):
    """Live eudev keeps the kernel module indexes mapped until it exits."""
    udev = ['rc-service', '--nodeps', 'udev']
    active = run(udev + ['status'], timeout=10).returncode == 0
    if active:
        run(udev + ['stop'], check=True, timeout=20)
    try:
        run(['rc-service', '--nodeps', 'modloop', 'stop'], check=True, timeout=20)
    finally:
        if active:
            try:
                run(udev + ['start'], check=True, timeout=20)
            except (OSError, subprocess.SubprocessError) as error:
                log('Live device manager could not restart. ' + str(error))


def eject_disc(media, log, run=subprocess.run):
    """Release a live optical disc after a successful GUI installation."""
    import fcntl
    import time
    try:
        point = media.parent
        mounts = Path('/proc/mounts').read_text()
        device = optical_source(mounts, point)
        if not device:
            return False
        # Alpine may still have the module archive mounted from this disc.
        for backing in Path('/sys/block').glob('loop*/loop/backing_file'):
            if backing.read_text().strip().startswith(str(point) + '/boot/modloop-'):
                release_modules(run, log)
                break
        run(['umount', str(point)], check=True, timeout=15)
        fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK)
        try:
            # Linux cdrom.h. A device probe can close the tray on open.
            # Change only the live drive, until this kernel shuts down.
            # Some ATAPI drives return a positive status instead of raising
            # an error when the door is locked. Unlock only after unmount.
            if fcntl.ioctl(fd, 0x5329, 0):  # CDROM_LOCKDOOR, unlock
                log('The installation drive is locked.')
                return False
            fcntl.ioctl(fd, 0x5321, 1)  # CDROM_CLEAR_OPTIONS, CDO_AUTO_CLOSE
            if fcntl.ioctl(fd, 0x5309):  # CDROMEJECT
                log('The installation drive rejected the eject request.')
                return False
            time.sleep(2)
            state = fcntl.ioctl(fd, 0x5326, 0x7fffffff)  # CDROM_DRIVE_STATUS, CDSL_CURRENT
            if state not in (1, 2):  # CDS_NO_DISC or CDS_TRAY_OPEN
                log('Disc removal could not be confirmed.')
                return False
        finally:
            os.close(fd)
    except (OSError, subprocess.SubprocessError) as error:
        log('Automatic disc ejection unavailable. ' + str(error))
        return False
    log('Installation disc ejected.')
    return True


def install(config, log=print, run=subprocess.run, *, eject=False):
    """Run the whole installation. Raises Refused or RuntimeError; returns when the disk is ready."""
    config = check_config(config)
    if os.getuid() != 0:
        raise Refused('The installer must be run as root from the installation medium.')
    release = Path('/etc/alpine-release').read_text().strip()
    if not re.fullmatch(r'3\.24\.[0-9]+', release):
        raise Refused('This installer is for Alpine Linux 3.24; this medium is {}.'.format(release))
    media = find_media()
    offered, excluded = offered_disks(read_disks(), boot_devices())
    if config['disk'] not in {disk['path'] for disk in offered}:
        reason = next((disk['reason'] for disk in excluded if disk['path'] == config['disk']), 'it is not a disk in this computer')
        raise Refused('{} cannot be used: {}.'.format(config['disk'], reason))
    if config.get('wifi') and not Path(WIFI_COPY).is_file():
        raise Refused('The Wi-Fi connection has not been set up. Go back to the Network step.')
    answers = Path('/tmp/alpine-desktop-answers')
    answers.write_text(answer_file(config))
    answers.chmod(0o600)
    plan = steps(config, media, root='')
    for index, (label, command, extra, stdin) in enumerate(plan):
        if index == 1:
            # Only now does the installed root partition exist.
            root = root_partition(read_disks(), config['disk'])
            plan = steps(config, media, root)
            label, command, extra, stdin = plan[1]
        if command[:2] == ['chroot', '/mnt'] and command[2:] == ['rc-update', 'add', 'local', 'default']:
            script = Path('/mnt' + FIRSTBOOT)
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(firstboot_script(config['profile'], config['interface'], wifi=bool(config.get('wifi'))))
            script.chmod(0o755)
        if command[:2] == ['mount', '--bind']:
            Path(command[-1]).mkdir(parents=True, exist_ok=True)
        log('== ' + label)
        log('   ' + ' '.join(shlex.quote(part) for part in command))
        # Empty input, never the terminal: a native prompt we did not expect
        # then reads end-of-file and declines instead of waiting.
        completed = run(command, env=dict(os.environ, **extra), input=stdin or '', text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for line in readable_lines(completed.stdout)[-40:]:
            log('   ' + line)
        if completed.returncode:
            raise RuntimeError('{} failed (exit {}). Nothing further was changed.'.format(label, completed.returncode))
    answers.unlink()
    if config.get('wifi'):
        Path(WIFI_COPY).unlink()  # the installed system has its own root-only copy
    log('== Alpine Linux is installed.')
    log('   At the first start the desktop is downloaded and set up automatically.')
    if eject and eject_disc(media, log, run):
        return True
    log('Remove the installation medium before restarting.')


# ------------------------------------------------------------------- screens

KEYMAPS = ('us', 'gb', 'de', 'fr', 'es', 'it', 'pt', 'nl', 'be', 'ch', 'dk', 'no', 'se', 'fi', 'pl', 'cz', 'hu', 'br', 'ca', 'tr')
TIMEZONES = ('UTC', 'Europe/London', 'Europe/Berlin', 'Europe/Paris', 'Europe/Madrid', 'Europe/Rome', 'Europe/Warsaw',
             'Europe/Stockholm', 'Europe/Helsinki', 'Europe/Istanbul', 'America/New_York', 'America/Chicago',
             'America/Denver', 'America/Los_Angeles', 'America/Toronto', 'America/Sao_Paulo', 'America/Mexico_City',
             'Asia/Kolkata', 'Asia/Shanghai', 'Asia/Tokyo', 'Asia/Singapore', 'Australia/Sydney', 'Pacific/Auckland',
             'Africa/Johannesburg', 'Africa/Cairo')
DESKTOP_NOTES = {
    'xfce': 'XFCE: a complete, familiar desktop with Firefox. A good default.',
    'lxqt': 'LXQt: a complete desktop that uses a little less memory, with Firefox.',
    'openbox': 'Openbox Lite: a light choice, for 2 GiB machines. Right-click menu, panel, Firefox browser.',
    'jwm': 'JWM Ultralight: a small desktop with a panel, Files and Firefox.',
    'mate': 'MATE: a fuller traditional desktop for more capable computers, with Firefox.',
}
PAGES = ('welcome', 'network', 'disk', 'account', 'desktop', 'summary', 'progress')


def network_ready():
    """A wired interface with a default route, or a plain-language reason there is none."""
    try:
        interface = wired_interface()
    except Refused as refusal:
        return None, str(refusal)
    try:
        routes = subprocess.run(['ip', '-4', 'route', 'show', 'default'], text=True, stdout=subprocess.PIPE, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        routes = ''
    if ' via ' not in routes:
        # Ask Alpine's own tools for an address; harmless when already configured.
        subprocess.run('setup-interfaces -a -r >/dev/null 2>&1 || (setup-interfaces -a && ifup ' + shlex.quote(interface) + ') >/dev/null 2>&1',
                       shell=True, timeout=60)
        try:
            routes = subprocess.run(['ip', '-4', 'route', 'show', 'default'], text=True, stdout=subprocess.PIPE, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            routes = ''
    if ' via ' not in routes:
        return interface, 'The network cable is not connected, or no address was given by the network. Connect a cable and check again.'
    return interface, None


class Wizard:
    """The installer's screens. All decisions are made by the functions above.

    The collaborators are parameters so the screens can be exercised without a
    computer to install to: disks() -> (offered, excluded), network() ->
    (interface, problem), run_install(config, log) and restart().
    """

    def __init__(self, root, disks, network, run_install, restart, wifi=None, theme=DEFAULT_THEME):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.root = tk, ttk, root
        # Tk's plain "default" look is the one that takes its colors from us.
        self.style = ttk.Style(root)
        self.style.theme_use('default')
        self.disks, self.network, self.run_install, self.restart = disks, network, run_install, restart
        # wifi: an object like LiveWifi, or None when Wi-Fi is not offered.
        self.wifi = wifi
        self.use_wifi = False      # the person chose the Wi-Fi screen
        self.wifi_interface = None
        self.wifi_name = None      # set once a network has been joined
        self.networks = []
        self.busy = False          # a scan or a connection attempt is running
        self.page = 0
        self.interface = None
        self.offered = []
        self.finished = None  # None while running, True/False afterwards
        self.messages = []
        self.identity = build_identity()
        self.version = build_version()
        self.profiles = offered_profiles()
        root.title('Alpine Desktop Setup: installation' +
                   (' (%s)' % self.identity if BUILD_NOTES[self.identity] else ''))
        self.values = {name: tk.StringVar(root, value=default) for name, default in (
            ('keymap', 'us'), ('timezone', 'UTC'), ('disk', ''), ('erase_confirmation', ''),
            ('hostname', 'alpine-desktop'), ('username', ''), ('password', ''), ('password_again', ''),
            ('root_password', ''), ('root_password_again', ''), ('profile', self.profiles[0]), ('wifi_password', ''))}
        self.separate_root = tk.BooleanVar(root, value=False)
        self.show_wifi_password = tk.BooleanVar(root, value=False)
        beside, above = page_margins(root.winfo_screenwidth(), root.winfo_screenheight())
        # Long lines wrap inside the page, also on a small display.
        self.wrap = min(720, root.winfo_screenwidth() - 2 * beside)
        self.frame = ttk.Frame(root)
        self.frame.pack(fill='both', expand=True, padx=beside, pady=above)
        self.title = ttk.Label(self.frame, font=('TkDefaultFont', 16, 'bold'))
        self.title.pack(anchor='w', pady=(0, 8))
        self.body = ttk.Frame(self.frame)
        self.body.pack(fill='both', expand=True, pady=4)
        self.error = ttk.Label(self.frame, style='Error.TLabel', wraplength=self.wrap, justify='left')
        self.error.pack(anchor='w')
        buttons = ttk.Frame(self.frame)
        buttons.pack(fill='x', pady=(12, 0))
        self.back = ttk.Button(buttons, text='Back', underline=0, command=self.go_back)
        self.back.pack(side='left')
        self.leave = ttk.Button(buttons, text='Use the text installer instead', command=self.close)
        self.leave.pack(side='left', padx=12)
        self.next = ttk.Button(buttons, text='Next', underline=0, command=self.go_next)
        self.next.pack(side='right')
        # Not a Tab stop, so the order of the fields stays as it was; Alt+T or the pointer.
        self.theme_button = ttk.Button(buttons, command=self.toggle_theme, takefocus=False)
        self.theme_button.pack(side='left')
        root.bind('<Alt-t>', lambda event: self.toggle_theme())
        self.apply_theme(theme)
        root.bind('<Return>', lambda event: self.next.invoke() if str(self.next['state']) != 'disabled' else None)
        root.bind('<Alt-b>', lambda event: self.back.invoke() if str(self.back['state']) != 'disabled' else None)
        root.bind('<Alt-n>', lambda event: self.next.invoke() if str(self.next['state']) != 'disabled' else None)
        root.bind('<Alt-w>', lambda event: self.choose_wifi()
                  if PAGES[self.page] == 'network' and not self.use_wifi and self.wifi_interface else None)
        self.show()

    # -- helpers
    def config(self):
        chosen = {name: variable.get() for name, variable in self.values.items()}
        result = dict(profile=chosen['profile'], disk=chosen['disk'], erase_confirmation=chosen['erase_confirmation'].strip(),
                      hostname=chosen['hostname'].strip(), username=chosen['username'].strip(), password=chosen['password'],
                      timezone=chosen['timezone'].strip(), keymap=chosen['keymap'].strip(), interface=self.interface)
        if self.separate_root.get():
            result['root_password'] = chosen['root_password']
        if self.use_wifi and self.wifi_name:
            result['wifi'] = self.wifi_name
        return result

    def background(self, work, done):
        """Run work() off the screen's thread, then done(result) on it, so the window stays alive."""
        import queue
        import threading
        results = queue.Queue()

        def runner():
            try:
                results.put((True, work()))
            except Exception as error:  # shown to the person, never swallowed
                results.put((False, error))

        def check():
            try:
                ok, value = results.get_nowait()
            except queue.Empty:
                self.root.after(150, check)
                return
            self.busy = False
            done(value if ok else None, None if ok else str(value))

        self.busy = True
        threading.Thread(target=runner, daemon=True).start()
        self.root.after(150, check)

    def field(self, label, name, show=None, values=None, focus=False):
        row = self.ttk.Frame(self.body)
        row.pack(fill='x', pady=4)
        self.ttk.Label(row, text=label, width=30).pack(side='left')
        if values:
            widget = self.ttk.Combobox(row, textvariable=self.values[name], values=values, width=34)
        else:
            widget = self.ttk.Entry(row, textvariable=self.values[name], show=show or '', width=36)
        widget.pack(side='left')
        if focus:
            widget.focus_set()
        return widget

    def text(self, content, **options):
        label = self.ttk.Label(self.body, text=content, wraplength=self.wrap, justify='left', **options)
        label.pack(anchor='w', pady=4)
        return label

    def apply_theme(self, name):
        """Color the whole window for the 'dark' or the 'light' look."""
        c = THEMES[name]
        self.theme = name
        style = self.style
        self.root.configure(background=c['window'])
        style.configure('.', background=c['window'], foreground=c['text'], fieldbackground=c['field'],
                        selectbackground=c['select'], selectforeground=c['select_text'], insertcolor=c['text'],
                        troughcolor=c['field'], bordercolor=c['disabled'], focuscolor=c['text'],
                        arrowcolor=c['text'], indicatorcolor=c['field'])
        style.map('.', foreground=[('disabled', c['disabled'])], background=[('disabled', c['window'])])
        style.configure('TButton', background=c['button'])
        style.map('TButton', background=[('disabled', c['window']), ('active', c['active'])])
        # These kinds carry colors of their own in Tk's default look, so each is set by name.
        for kind in ('TEntry', 'TCombobox'):
            style.configure(kind, fieldbackground=c['field'])
            style.map(kind, fieldbackground=[('disabled', c['window']), ('readonly', c['field'])])
        for kind in ('TRadiobutton', 'TCheckbutton'):
            style.configure(kind, indicatorcolor=c['field'])
            style.map(kind, background=[('active', c['window'])],
                      indicatorcolor=[('selected', c['select']), ('pressed', c['active'])])
        style.map('TCombobox', background=[('active', c['active'])], arrowcolor=[('disabled', c['disabled'])])
        style.configure('TCombobox', background=c['button'])
        for kind, color in (('Error', c['error']), ('Ok', c['ok']), ('Muted', c['muted'])):
            style.configure(kind + '.TLabel', foreground=color)
        # Drop-down lists that are opened from now on.
        for option, color in (('background', c['field']), ('foreground', c['text']),
                              ('selectBackground', c['select']), ('selectForeground', c['select_text'])):
            self.root.option_add('*TCombobox*Listbox.' + option, color)
        self.paint(self.root)
        other = 'light' if name == 'dark' else 'dark'
        label = other.capitalize() + ' theme'
        self.theme_button.configure(text=label, underline=label.index('t'))

    def paint(self, widget):
        """Color the parts that do not follow the style by themselves: lists, the log, open drop-downs."""
        c = THEMES[self.theme]
        kind = widget.winfo_class()
        if kind in ('Listbox', 'Text'):
            widget.configure(background=c['field'], foreground=c['text'], selectbackground=c['select'],
                             selectforeground=c['select_text'], highlightbackground=c['window'],
                             highlightcolor=c['select'])
            if kind == 'Text':
                widget.configure(insertbackground=c['text'])
        elif kind == 'TCombobox':
            try:  # its drop-down list exists only once it has been opened
                popdown = self.root.tk.call('ttk::combobox::PopdownWindow', str(widget))
                self.root.tk.call(str(popdown) + '.f.l', 'configure', '-background', c['field'], '-foreground', c['text'],
                                  '-selectbackground', c['select'], '-selectforeground', c['select_text'])
            except self.tk.TclError:
                pass
        for child in widget.winfo_children():
            self.paint(child)

    def toggle_theme(self):
        self.apply_theme('light' if self.theme == 'dark' else 'dark')

    def close(self):
        """Leave the screens for the text console; refused while an installation is running."""
        if PAGES[self.page] == 'progress' and self.finished is None:
            return
        self.root.destroy()

    # -- navigation
    def show(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.error.configure(text='')
        name = PAGES[self.page]
        self.back.configure(state='normal' if 0 < self.page < len(PAGES) - 1 else 'disabled')
        self.next.configure(state='normal', text='Next')
        getattr(self, 'show_' + name)()
        self.paint(self.body)

    def go_back(self):
        if 0 < self.page < len(PAGES) - 1:
            self.page -= 1
            self.show()

    def go_next(self):
        problem = getattr(self, 'leave_' + PAGES[self.page])()
        if problem:
            self.error.configure(text=problem)
            return
        if self.page < len(PAGES) - 1:
            self.page += 1
            self.show()

    # -- pages
    def show_welcome(self):
        self.title.configure(text='Install Alpine Linux with a desktop')
        self.text('This installs Alpine Linux 3.24 and one lightweight desktop on this computer. '
                  'It will erase one whole disk that you choose and confirm. To keep another system on the '
                  'same disk, cancel and use Alpine\'s text installer (setup-alpine) instead.')
        if BUILD_NOTES[self.identity]:
            self.text(BUILD_NOTES[self.identity])
        if self.version:
            self.text('Alpine Desktop Setup version ' + self.version + '.')
        self.field('Keyboard layout', 'keymap', values=KEYMAPS, focus=True)
        self.field('Time zone', 'timezone', values=TIMEZONES)
        self.text('Press Tab to move between fields and Enter for Next.')

    def leave_welcome(self):
        try:
            check_keymap(self.values['keymap'].get().strip())
            check_timezone(self.values['timezone'].get().strip())
        except Refused as refusal:
            return str(refusal)
        try:
            subprocess.run(['setxkbmap', self.values['keymap'].get().strip()], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass

    def show_network(self):
        if self.use_wifi:
            return self.show_wifi()
        self.title.configure(text='Network')
        radios = self.wifi.interfaces() if self.wifi else []
        self.text('The desktop is downloaded from Alpine\'s signed package repositories, so a network '
                  'connection is needed during installation.' +
                  ('' if radios else ' No Wi-Fi adapter was found in this computer, so a wired connection is needed.'))
        self.network_status = self.text('Checking the network...')
        self.ttk.Button(self.body, text='Check again', underline=0, command=self.check_network).pack(anchor='w', pady=8)
        self.wifi_interface = radios[0] if radios else None
        if radios:
            self.ttk.Button(self.body, text='Use Wi-Fi instead', underline=4, command=self.choose_wifi).pack(anchor='w', pady=8)
        self.check_network()

    def check_network(self):
        self.interface, problem = self.network()
        self.network_problem = problem
        self.network_status.configure(text=problem or 'Connected through {}.'.format(self.interface))

    def leave_network(self):
        if self.busy:
            return 'Please wait for the Wi-Fi step to finish.'
        if self.use_wifi:
            return None if self.wifi_name else 'Join a Wi-Fi network first: select it, type its password and choose Connect.'
        if self.network_problem:
            self.check_network()
        return self.network_problem

    # -- Wi-Fi (only reached through "Use Wi-Fi instead")
    def choose_wifi(self):
        self.use_wifi = True
        self.show()

    def choose_wired(self):
        if self.busy:
            return
        if self.wifi_name:
            # Nothing about the Wi-Fi network may reach the installed disk now.
            self.wifi.forget(self.wifi_interface)
        self.use_wifi, self.wifi_name, self.interface = False, None, None
        self.values['wifi_password'].set('')
        self.show()

    def show_wifi(self):
        self.title.configure(text='Wi-Fi')
        self.text('Select your network, type its password and choose Connect. Only networks with one shared '
                  'password are listed. Open networks, hidden networks and networks that ask for a user name are '
                  'not supported here; use a wired connection or the text installer for those.')
        self.network_list = self.tk.Listbox(self.body, height=8, width=60, exportselection=False)
        self.network_list.pack(anchor='w', pady=4)
        row = self.ttk.Frame(self.body)
        row.pack(fill='x', pady=4)
        self.ttk.Button(row, text='Scan again', underline=0, command=self.scan_wifi).pack(side='left')
        self.ttk.Button(row, text='Use a wired connection instead', command=self.choose_wired).pack(side='left', padx=12)
        self.wifi_entry = self.field('Wi-Fi password', 'wifi_password', show='' if self.show_wifi_password.get() else '*',
                                     focus=True)

        def enter(event):
            # Enter in the password box means Connect until a network is joined; then it means Next.
            if self.wifi_name:
                return None
            self.connect_wifi()
            return 'break'

        self.wifi_entry.bind('<Return>', enter)
        self.wifi_entry.bind('<Alt-c>', lambda event: self.connect_wifi())
        self.wifi_entry.bind('<Alt-s>', lambda event: self.scan_wifi())
        self.wifi_entry.bind('<Up>', lambda event: self.move_selection(-1))
        self.wifi_entry.bind('<Down>', lambda event: self.move_selection(1))
        self.ttk.Checkbutton(self.body, text='Show the password', variable=self.show_wifi_password,
                             command=lambda: self.wifi_entry.configure(show='' if self.show_wifi_password.get() else '*')
                             ).pack(anchor='w')
        self.connect_button = self.ttk.Button(self.body, text='Connect', underline=0, command=self.connect_wifi)
        self.connect_button.pack(anchor='w', pady=8)
        self.wifi_status = self.text('')
        if self.wifi_name:
            self.wifi_status.configure(text='Connected to "{}".'.format(self.wifi_name), style='Ok.TLabel')
        if self.networks:
            self.fill_networks()
        else:
            self.scan_wifi()

    def move_selection(self, step):
        """Up and Down choose the network while the password box keeps the keyboard."""
        if not self.networks:
            return 'break'
        current = self.network_list.curselection()
        index = min(max((current[0] if current else 0) + step, 0), len(self.networks) - 1)
        self.network_list.selection_clear(0, 'end')
        self.network_list.selection_set(index)
        self.network_list.see(index)
        return 'break'

    def fill_networks(self):
        self.network_list.delete(0, 'end')
        for network in self.networks:
            self.network_list.insert('end', '{}    ({} signal, {})'.format(
                network['name'], signal_words(network['signal']), 'WPA3' if network['security'] == 'wpa3' else 'WPA2'))
        if self.networks:
            chosen = next((index for index, network in enumerate(self.networks) if network['name'] == self.wifi_name), 0)
            self.network_list.selection_set(chosen)

    def scan_wifi(self):
        if self.busy:
            return
        if self.wifi.switched_off():
            self.wifi_status.configure(text='Wi-Fi is switched off on this computer. Turn it on with its switch or '
                                            'key, then choose Scan again.', style='Error.TLabel')
            return
        self.wifi_status.configure(text='Looking for Wi-Fi networks...', style='TLabel')

        def done(result, failure):
            found, left_out = result if result else ([], 0)
            # Seen in a test guest: a radio that is already connected can
            # refuse to scan ("Resource busy"). Keep the list it had.
            if found or not self.wifi_name:
                self.networks = found
            try:
                self.fill_networks()
                note = ' {} other network(s) in range cannot be used here.'.format(left_out) if left_out else ''
                if failure:
                    self.wifi_status.configure(text='The scan failed: ' + failure, style='Error.TLabel')
                elif not self.networks:
                    self.wifi_status.configure(text='No usable Wi-Fi network was found.' + note + ' Move closer to the '
                                                    'access point and choose Scan again.', style='Error.TLabel')
                elif not self.wifi_name:
                    self.wifi_status.configure(text='{} network(s) found.'.format(len(self.networks)) + note, style='TLabel')
            except self.tk.TclError:
                pass  # the person left this screen meanwhile

        self.background(lambda: self.wifi.scan(self.wifi_interface), done)

    def connect_wifi(self):
        if self.busy:
            return
        selected = self.network_list.curselection()
        if not selected:
            self.wifi_status.configure(text='Select a network in the list first.', style='Error.TLabel')
            return
        network = self.networks[selected[0]]
        password = self.values['wifi_password'].get()
        try:
            check_wifi(network['ssid'], password)
        except Refused as refusal:
            self.wifi_status.configure(text=str(refusal), style='Error.TLabel')
            return
        self.wifi_name = None
        self.wifi_status.configure(text='Connecting to "{}". This can take up to a minute...'.format(network['name']), style='TLabel')

        def done(problem, failure):
            problem = failure or problem
            if not problem:
                self.wifi_name, self.interface = network['name'], self.wifi_interface
                # The password is not needed again; do not keep it in the window.
                self.values['wifi_password'].set('')
            try:
                self.wifi_status.configure(text=problem or 'Connected to "{}". Choose Next.'.format(network['name']),
                                           style='Error.TLabel' if problem else 'Ok.TLabel')
            except self.tk.TclError:
                pass

        self.background(lambda: self.wifi.connect(self.wifi_interface, network, password), done)

    def show_disk(self):
        self.title.configure(text='Choose the disk to erase')
        self.offered, excluded = self.disks()
        if not self.offered:
            self.text('No disk in this computer can be used.', style='Error.TLabel')
        for disk in self.offered:
            label = '{path}   {gib:.0f} GiB   {model}\n      {contents}'.format(gib=disk['size'] / 1024 ** 3, **disk)
            self.ttk.Radiobutton(self.body, text=label, value=disk['path'], variable=self.values['disk']).pack(anchor='w', pady=3)
        if len(self.offered) == 1 and not self.values['disk'].get():
            self.values['disk'].set(self.offered[0]['path'])
        for disk in excluded:
            self.text('{path} cannot be used: {reason}.'.format(**disk), style='Muted.TLabel')
        self.text('EVERYTHING on the chosen disk will be erased. This cannot be undone.', style='Error.TLabel')
        self.confirm_label = self.text('')
        self.values['disk'].trace_add('write', lambda *unused: self.update_confirm_label())
        self.update_confirm_label()
        self.field('Type the disk name to confirm', 'erase_confirmation', focus=True)

    def update_confirm_label(self):
        chosen = self.values['disk'].get()
        try:
            self.confirm_label.configure(text='To confirm, type exactly:  {}'.format(chosen) if chosen else 'Select a disk first.')
        except self.tk.TclError:
            pass

    def leave_disk(self):
        chosen = self.values['disk'].get()
        if chosen not in {disk['path'] for disk in self.offered}:
            return 'Choose the disk to install to.'
        if self.values['erase_confirmation'].get().strip() != chosen:
            return 'To erase {0}, type exactly {0} in the confirmation box.'.format(chosen)

    def show_account(self):
        self.title.configure(text='Your account')
        self.field('Computer name', 'hostname')
        self.field('User name (lower-case)', 'username', focus=True)
        self.field('Password', 'password', show='*')
        self.field('Password again', 'password_again', show='*')
        self.text('This account can administer the computer. Its password is also the administrator (root) '
                  'password unless you choose a different one.')
        self.ttk.Checkbutton(self.body, text='Use a different administrator (root) password',
                             variable=self.separate_root, command=self.show).pack(anchor='w', pady=4)
        if self.separate_root.get():
            self.field('Administrator password', 'root_password', show='*')
            self.field('Administrator password again', 'root_password_again', show='*')

    def leave_account(self):
        values = self.values
        try:
            check_hostname(values['hostname'].get().strip())
            check_username(values['username'].get().strip())
            check_password(values['password'].get())
            if values['password'].get() != values['password_again'].get():
                raise Refused('The two passwords are not the same.')
            if self.separate_root.get():
                check_password(values['root_password'].get(), 'administrator password')
                if values['root_password'].get() != values['root_password_again'].get():
                    raise Refused('The two administrator passwords are not the same.')
        except Refused as refusal:
            return str(refusal)

    def show_desktop(self):
        self.title.configure(text='Choose a desktop')
        first = None
        for profile in self.profiles:
            button = self.ttk.Radiobutton(self.body, text=DESKTOP_NOTES[profile], value=profile, variable=self.values['profile'])
            button.pack(anchor='w', pady=6)
            first = first or button
        first.focus_set()
        self.text(desktop_note(self.profiles))

    def leave_desktop(self):
        if self.values['profile'].get() not in self.profiles:
            return 'Choose one of the desktops.'

    def show_summary(self):
        self.title.configure(text='Ready to install')
        try:
            config = check_config(self.config())
        except Refused as refusal:
            self.text(str(refusal), style='Error.TLabel')
            self.next.configure(state='disabled')
            return
        disk = next(disk for disk in self.offered if disk['path'] == config['disk'])
        self.text('Disk to ERASE:   {}   ({:.0f} GiB, {}; {})'.format(config['disk'], disk['size'] / 1024 ** 3, disk['model'], disk['contents']),
                  style='Error.TLabel')
        for label, value in (('Desktop', PROFILES[config['profile']]), ('Computer name', config['hostname']),
                             ('User', config['username']), ('Keyboard', config['keymap']), ('Time zone', config['timezone']),
                             ('Network', 'Wi-Fi network "{}" through {}'.format(config['wifi'], config['interface'])
                              if config.get('wifi') else config['interface'])):
            self.text('{}:   {}'.format(label, value))
        self.text('Alpine\'s own installer will now erase that disk and install. Afterwards the computer restarts, '
                  'downloads and sets up the desktop by itself (several minutes), and restarts once more into the '
                  'graphical login.')
        self.next.configure(text='Erase disk and install')
        self.next.focus_set()

    def leave_summary(self):
        try:
            self.final_config = check_config(self.config())
        except Refused as refusal:
            return str(refusal)

    def show_progress(self):
        import queue
        import threading
        self.title.configure(text='Installing')
        self.back.configure(state='disabled')
        self.leave.configure(state='disabled')
        self.next.configure(state='disabled', text='Restart')
        self.log = self.tk.Text(self.body, height=18, width=96, state='disabled', wrap='word')
        self.log.pack(fill='both', expand=True)
        self.status = self.text('Do not switch the computer off.')
        self.queue = queue.Queue()

        def work():
            try:
                self.ejected = self.run_install(self.final_config, self.queue.put) is True
                self.queue.put(True)
            except Refused as refusal:
                self.queue.put('Refused: ' + str(refusal))
                self.queue.put(False)
            except Exception as error:  # shown to the person, never swallowed
                self.queue.put('Failed: ' + str(error))
                self.queue.put(False)

        threading.Thread(target=work, daemon=True).start()
        self.poll()

    def poll(self):
        import queue
        try:
            while True:
                item = self.queue.get_nowait()
                if isinstance(item, bool):
                    self.finished = item
                    try:
                        # For support and for the test harness; holds no choices or passwords.
                        Path(RESULT_FILE).write_text('installed\n' if item else 'failed\n')
                    except OSError:
                        pass
                    self.status.configure(
                        text=('Alpine Linux is installed. The disc was ejected. Choose Restart. '
                              if self.ejected else
                              'Alpine Linux is installed. Remove the installation medium, then choose Restart. ') +
                             'The desktop is set up automatically at the first start.' if item else
                             'The installation did NOT finish. The reason is the last line above. Nothing further was changed.',
                        style='Ok.TLabel' if item else 'Error.TLabel')
                    if item:
                        self.next.configure(state='normal', command=self.restart)
                        self.next.focus_set()
                    return
                self.messages.append(str(item))
                self.log.configure(state='normal')
                self.log.insert('end', str(item) + '\n')
                self.log.see('end')
                self.log.configure(state='disabled')
        except queue.Empty:
            pass
        self.root.after(200, self.poll)

    def leave_progress(self):
        return None


def normal_pointer(root, run=subprocess.run):
    """Show the usual arrow pointer instead of the X server's bare "X" shape.

    The live medium runs no desktop, so nothing else sets a pointer. The window
    covers the screen and every part of it inherits this; the background behind
    it is set as well for the moment before the window is drawn.
    """
    root.configure(cursor='left_ptr')
    try:
        run(['xsetroot', '-cursor_name', 'left_ptr'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def gui():
    """Run the screens against this computer."""
    import tkinter as tk
    root = tk.Tk()
    normal_pointer(root)
    root.geometry('{}x{}+0+0'.format(root.winfo_screenwidth(), root.winfo_screenheight()))
    Wizard(root, disks=lambda: offered_disks(read_disks(), boot_devices()), network=network_ready,
           run_install=lambda config, log: install(config, log, eject=True),
           restart=lambda: subprocess.run(['reboot']), wifi=LiveWifi())
    root.mainloop()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--auto', type=Path, help='unattended installation from a JSON file of choices (testing)')
    parser.add_argument('--list-disks', action='store_true')
    parser.add_argument('--ask-passwords', action='store_true', help='with --auto: read the two passwords from standard input instead of the file')
    args = parser.parse_args()
    try:
        if args.list_disks:
            offered, excluded = offered_disks(read_disks(), boot_devices())
            for disk in offered:
                print('OFFERED  {path}  {gib:.1f} GiB  {model}  {contents}'.format(gib=disk['size'] / 1024 ** 3, **disk))
            for disk in excluded:
                print('EXCLUDED {path}  {reason}'.format(**disk))
            return 0
        if args.auto:
            config = json.loads(args.auto.read_text())
            if args.ask_passwords:
                # Kept out of files and command lines; the caller types them.
                print('INSTALLER_PASSWORD: ', end='', flush=True)
                config['password'] = sys.stdin.readline().rstrip('\r\n')
                print('INSTALLER_ROOT_PASSWORD: ', end='', flush=True)
                config['root_password'] = sys.stdin.readline().rstrip('\r\n')
            config.setdefault('interface', wired_interface())
            install(config)
            return 0
        if os.getuid() != 0:
            raise Refused('The installer must be run as root from the installation medium.')
        find_media()
        return gui()
    except Refused as refusal:
        print('REFUSED: ' + str(refusal), file=sys.stderr)
        return 2
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print('FAILED: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
