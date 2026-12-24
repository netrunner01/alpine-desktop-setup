# Alpine Desktop Setup 3.1.0

A graphical installer for Alpine Linux 3.24. The 64-bit ISO offers five
desktops. The 32-bit ISO offers LXQt and JWM Ultralight.
Boot the ISO, answer a few questions and get a
working desktop: network icon, sound, removable media, memory compression
(zram), Firefox and a "Software and updates" window.

It is a thin layer over Alpine's own `setup-alpine`, `setup-desktop` and `apk`.
It has no partitioning code and never replaces settings it does not own. I made
it to keep old, low-RAM hardware in use instead of in landfill.

> [!IMPORTANT]
> **On computers with 2 GB of RAM or less:** install uBlock Origin in Firefox
> and set video playback to 720p or lower. Without both, the browser may glitch
> or crash.

> [!WARNING]
> With the addition of a second architecture and another desktop environment, I can no longer manually test every combination. I now rely on automated testing in QEMU. Some problems may go undetected.
>
> If you encounter a problem, please [open an issue](https://github.com/netrunner01/alpine-desktop-setup/issues/new). Include the release version, architecture, desktop environment, hardware specifications or virtual machine settings, steps to reproduce the problem, and any relevant screenshots or error messages. Thank you.

## Desktops

| Profile | Idle RAM | Login screen |
|---|---|---|
| `jwm` (JWM Ultralight) | 112 MB | LightDM |
| `openbox` (Openbox Lite) | 180 MB | LightDM |
| `lxqt` | 260 MB | SDDM |
| `mate` | 300 MB | LightDM |
| `xfce` | 350 MB | LightDM |

Idle RAM is htop after login in a 2 GB VirtualBox guest, software rendering
included; real hardware may use less. The JWM measurement used two virtual CPUs and
VBoxVGA. All five include Firefox. JWM uses ALSA for sound and iwd for Wi-Fi.

KDE Plasma, GNOME and Sway were considered and left out. On Alpine 3.24
Plasma's login screen fails intermittently (Alpine aports issues 18168 and
18372) and GNOME increasingly depends on systemd, which Alpine does not use.
Sway would need its own login screen and menus, out of scope for now.

## 32-bit

The 32-bit ISO (`x86_32`) offers LXQt and JWM Ultralight. Both booted
in QEMU with BIOS and 32-bit UEFI. A modern JavaScript browser
needs 2 GB of RAM and a CPU with SSE2 (Pentium 4, Pentium M, Atom, Athlon 64
or newer); on older CPUs the desktop works but Firefox does not start. LXQt
idles at 200 MB. JWM Ultralight idles at ~80MB.

## Screenshots

Taken with version 1.0; MATE, JWM and the 32-bit ISO came later.

| | |
|---|---|
| ![Installer: keyboard and time zone](screenshots/1-welcome.png) | ![Installer: choose a desktop](screenshots/2-choose-desktop.png) |
| ![Installer: summary before the disk is erased](screenshots/3-ready-to-install.png) | ![Installer: Alpine's setup-alpine running](screenshots/4-installing.png) |
| ![Installer: finished](screenshots/5-installed.png) | ![First start: the desktop is downloaded and set up](screenshots/6-first-start.png) |
| ![Login screen](screenshots/7-login.png) | ![Openbox Lite with its menu, Firefox and a terminal](screenshots/8-openbox-lite.webp) |

## Download

Get an ISO from
[Releases](https://github.com/netrunner01/alpine-desktop-setup/releases) and
compare its SHA-256 with the one the release lists:

```sh
sha256sum alpine-desktop-3.24.4-v3.1.0-x86_64.iso
sha256sum alpine-desktop-3.24.4-v3.1.0-x86_32.iso   # 32-bit
```

The setup files on a released ISO are signed with this minisign public key:

```
RWTm2Oj1I9RnHv6ZT3Ltx1ofQ5OnZWttC6jEgknopyP3ITZhbe5sZMjd
```

Tested in QEMU/KVM and VirtualBox guests with 2 GB of RAM, with limited
testing on real hardware. Secure Boot is untested. Back up first.

## Install

Boot the ISO. The installer asks for keyboard, time zone, network (wired or
WPA2/WPA3 Wi-Fi), one disk to erase, a user and a desktop, then runs
`setup-alpine`. The installer tries to eject the disc before restarting.
Remove USB media manually. The first start finishes the desktop and restarts once. A
network connection is required.

For dual boot, encryption or a text install, see [INSTALL.md](INSTALL.md).

## Use on an installed Alpine

```sh
sh setup-xfce.sh inspect eth0     # read-only
sh setup-xfce.sh configure eth0   # as root; then reboot and log in
sh setup-xfce.sh verify eth0      # prints JSON
```

`setup-lxqt.sh`, `setup-openbox.sh`, `setup-mate.sh` and `setup-jwm.sh` work the same way.
Exit codes: 0 pass, 1 fail, 2 usage error, 42 deferred (custom settings kept,
or a reboot is still owed). `configure` always ends with 42.

JWM keeps wired DHCP and uses iwd for Wi-Fi. For the other desktops,
run the NetworkManager handover command printed by `configure` at the
computer's own console.

## Build an ISO

On Alpine 3.24 (x86_64, or x86 for the 32-bit ISO), as an ordinary user:

```sh
sh build/make-iso.sh out
```

The ISO is labeled UNOFFICIAL and signed with a key made for the build; set
`SIGNING_KEY` and `SIGNING_PUBKEY` to use your own minisign pair. Alpine's
`mkimage` scripts are downloaded from a pinned commit and checked by SHA-256;
they are not in this repository because Alpine states no license for them.

## Develop

Python standard library and POSIX shell. No dependencies.

```sh
sh tests/check.sh                                     # everything CI runs
python3 -m unittest tests.test_network_module -v      # one test file
```

`check.sh` needs Linux (or WSL), `python3` and `shellcheck`.

Changes per version: [CHANGELOG.md](CHANGELOG.md).

Personal project, published as is. Found a problem? Please open an
[issue](https://github.com/netrunner01/alpine-desktop-setup/issues); I may be
slow to reply. MIT, see [LICENSE](LICENSE).
