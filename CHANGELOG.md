# Changelog

Versions are the project's own. A release is tagged `alpine<branch>-v<version>`,
for example `alpine3.24-v3.0.0`, and its ISOs are named
`alpine-desktop-<Alpine release>-v<version>-<architecture>.iso`, where the
architecture is `x86_64` (64-bit) or `x86_32` (32-bit).

## 3.1.0

- Added JWM Ultralight on both architectures. It uses ALSA for sound,
  iwd for Wi-Fi and PCManFM for file management.
- The graphical installer transfers Wi-Fi settings to iwd on JWM and
  tries to eject the installation disc before the first restart.
- Added a Chinese fallback font to every desktop.

## 3.0.0

- A second ISO for 32-bit computers, with the LXQt desktop only. It needs a
  processor with SSE2 (Pentium 4, Pentium M, Atom, Athlon 64 or newer), 2 GB of
  RAM and BIOS boot. On a processor without SSE2 the system installs and the
  desktop starts, but Firefox does not.
- A signed set of setup files is made for one architecture and is refused on
  the other.
- `build/make-iso.sh` builds the 32-bit ISO when run on 32-bit Alpine.
- Version numbers have three parts from now on.
- README idle RAM figures remeasured with htop in VirtualBox.

Known issues, LXQt on both ISOs: a resolution set with ARandR is lost at
logout, so use LXQt's Monitor Settings; XScreenSaver lists 3D screensavers
that are not installed.

## 2.0

- MATE is a fourth desktop, intended for more capable computers. Openbox Lite,
  LXQt and XFCE are intended for older computers with little RAM.
- The version is shown on the installer's first screen and is part of the ISO
  file name.
- The Firefox note about uBlock Origin and 720p video applies at 2 GB of RAM or
  less.
- Shorter README.

## 1.0

First release, 2026-11-21, tagged `v3.24.4-1` before versions were introduced:
`alpine-desktop-3.24.4-x86_64.iso` with Openbox Lite, LXQt and XFCE, the
graphical installer and "Software and updates".
