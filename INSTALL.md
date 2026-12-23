# Install

Back up first: the installer can erase the disk you select. A network
connection is required; desktop packages come from Alpine's signed
repositories.

The 32-bit ISO offers LXQt and JWM Ultralight (`setup lxqt` or `setup jwm`
for a text install). Both were tested in QEMU with BIOS and 32-bit UEFI.

## Graphical installer

Boot the ISO from the BIOS or UEFI boot menu. After about a minute the
installer appears. Tab moves between fields, Enter is Next, Alt+T switches
between the dark and light look.

It asks for keyboard layout and time zone, checks the network, then asks which
disk to erase, a user name and password, and a desktop. JWM Ultralight, Openbox Lite, LXQt and
XFCE are meant for older computers with little RAM; MATE is meant for more
capable ones.

- The only disk action is erasing a whole disk. You confirm by typing its name,
  such as `/dev/sda`. The installation medium, disks in use and disks under
  8 GiB are never offered.
- With a cable connected, nothing more is asked about the network. Without
  one, choose **Use Wi-Fi instead**. WPA2 and WPA3 networks with one shared
  password are supported; open, hidden, enterprise and web sign-in networks are
  not.
- For dual boot or encryption, choose **Use the text installer instead**.

The installer tries to eject the disc before restarting. Remove USB media
manually. If the disc stays in the drive, remove it when prompted. The
first start runs in text mode for several minutes while it downloads and sets
up the desktop, then restarts into the graphical login. If it cannot finish,
for example without a network, it says so and tries again at the next start.

If the installer does not appear, press Ctrl+Alt+F1, log in as `root` and use
the text install. Adding `alpine_desktop_text` to the boot command line skips
the graphical installer.

## Text install

```sh
setup-alpine
```

Alpine handles disks, partitions, encryption and the bootloader. Create your
user when asked. Restart into the installed system with the medium still in
place, log in as root, then:

```sh
mkdir -p /media/cdrom
mount -o ro /dev/sr0 /media/cdrom
sh /media/cdrom/desktop/desktop-media.sh setup openbox   # or xfce, lxqt, mate, jwm
```

Add the interface name at the end if it is not found, for example
`setup openbox eth0`. The last lines say what happened:

- `system setup finished. Nothing failed.` It worked. The exit status is 42
  because a restart is owed.
- `Setup stopped at the ... step`. It found settings it will not overwrite;
  the `UNVERIFIED` line above names them.
- `Setup did NOT finish: the ... step failed`. Fix the problem shown and run
  the same command again.

Restart and log in as your user. Openbox Lite is preselected; for LXQt pick
**LXQt (completed)**.

## Network icon and Wi-Fi after a text install

The graphical installer transfers the Wi-Fi connection automatically.
JWM uses iwd and keeps wired DHCP. Skip the NetworkManager step on JWM.

For the other desktops, after a text install, wired
networking works but the desktop's network icon shows "disconnected" until the
connection is handed to NetworkManager. At the computer's own keyboard, switch
to a text console (Ctrl+Alt+F1), log in as root and run the command that setup
printed:

```sh
sh /usr/local/lib/alpine-desktop/network.sh activate eth0
```

Networking is interrupted for a few seconds. The command refuses to run over
SSH.

## Maintain

**Software and updates** is in every desktop's menu (right-click menu in
Openbox Lite). It checks for and installs updates, finds and installs packages,
and removes only what you installed through it. Each change asks for an
administrator password. From a terminal, as root:

```sh
apk update
apk upgrade
```

Keep the repositories on v3.24 main and community.

Read-only check of the setup:

```sh
sh /opt/alpine-desktop/desktop-media.sh offline openbox verify eth0
```

Exit 42 means some checks cannot be made by a script; exit 1 means a check
failed.

## Notes

- Custom settings are kept, never replaced. Setup names any it finds.
- Memory compression (zram) is as large as installed RAM, up to 8 GiB.
  Existing swap is left alone. After adding or removing RAM, run
  `sh /opt/alpine-desktop/desktop-media.sh offline openbox configure eth0`
  as root and restart.
- Openbox Lite: right-click the desktop for **Display** (resolution, scaling,
  monitors) and **Appearance, icons and fonts**.
- In VMware, Openbox Lite never blanks the screen, because a blanked screen
  there did not wake reliably.
