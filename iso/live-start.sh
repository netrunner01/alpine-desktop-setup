#!/bin/sh
# Runs once at the end of starting the live installation medium. It tries to
# show the graphical installation front-end on its own screen (Ctrl+Alt+F7).
# The text console stays on Ctrl+Alt+F1 with Alpine's own setup-alpine, and is
# all there is when graphics cannot start. Nothing here touches a disk.
LOG=/var/log/alpine-desktop-installer.log
tell() { echo "$*" > /dev/tty1 2>/dev/null || :; }
restore_display_nodes() {
    # Observed 2026-11-18 (two test runs in a row): the graphics driver was
    # loaded and the kernel listed the display device, but its file under
    # /dev/dri was missing, so every start ended with "no screens found". While
    # the live system starts, the kernel swaps its built-in display driver for
    # the real one under the same name; the early device manager (mdev) can
    # handle "old one removed" after "new one added" and delete the file. The
    # kernel still says which device it is, so the file is put back from that.
    for entry in /sys/class/drm/card[0-9]*; do
        name=${entry##*/}
        case $name in *-*) continue;; esac  # connectors such as card0-Virtual-1
        if [ ! -r "$entry/dev" ] || [ -e "/dev/dri/$name" ]; then continue; fi
        IFS=: read -r major minor < "$entry/dev" || continue
        case $major$minor in ''|*[!0-9]*) continue;; esac
        mkdir -p /dev/dri && mknod "/dev/dri/$name" c "$major" "$minor" && chgrp video "/dev/dri/$name" &&
            chmod 660 "/dev/dri/$name" && echo "alpine-desktop-live: put back the missing /dev/dri/$name" >> "$LOG"
    done
}
# Alpine's installer re-enters the runlevels while it works, which starts this
# script again. A second run must do nothing: in particular it must not switch
# the screen away from an installer that is running.
if pgrep -f /usr/local/bin/alpine-desktop-installer >/dev/null 2>&1; then exit 0; fi
if [ "${1-}" = auto ]; then
    if [ -e /run/alpine-desktop-live.auto ]; then exit 0; fi
    : > /run/alpine-desktop-live.auto
fi
# "alpine_desktop_text" on the kernel command line asks for the text console only.
if grep -qw alpine_desktop_text /proc/cmdline; then exit 0; fi
if [ ! -e /dev/dri/card0 ] && [ ! -e /dev/fb0 ]; then
    tell 'No graphics device was found. Log in as root and run: setup-alpine'
    exit 0
fi
if ! command -v xinit >/dev/null 2>&1 || [ ! -f /usr/local/bin/alpine-desktop-installer ]; then exit 0; fi
# Xorg finds keyboards and pointers through udev; the live system starts with mdev.
if ! setup-devd udev > "$LOG" 2>&1; then
    tell 'The graphical installer could not start. Log in as root and run: setup-alpine'
    exit 0
fi
(
    # The graphics device can appear a moment after udev starts. An X server
    # started too early finds "no screens" and exits within seconds, so wait for
    # devices to settle and try again a few times before giving up.
    attempt=0
    while :; do
        attempt=$((attempt + 1))
        udevadm settle --timeout=15 >/dev/null 2>&1 || :
        restore_display_nodes
        # Observed 2026-11-16: on some starts the graphics driver is never
        # loaded, there is no /dev/dri/card0 and every attempt ends with "no
        # screens found". Asking udev to announce the PCI devices again loads it.
        if [ ! -e /dev/dri/card0 ]; then
            echo 'alpine-desktop-live: no display device yet; asking udev to load graphics drivers' >> "$LOG"
            udevadm trigger --action=add --subsystem-match=pci >/dev/null 2>&1 || :
            udevadm settle --timeout=15 >/dev/null 2>&1 || :
        fi
        started=$(date +%s)
        xinit /usr/bin/python3 -I /usr/local/bin/alpine-desktop-installer -- :0 vt7 >> "$LOG" 2>&1
        code=$?
        elapsed=$(( $(date +%s) - started ))
        if [ "$code" = 0 ] || [ "$elapsed" -ge 20 ] || [ "$attempt" -ge 4 ]; then break; fi
        echo "alpine-desktop-live: display did not start (attempt $attempt); trying again" >> "$LOG"
        sleep 4
    done
    chvt 1 2>/dev/null || :
    if [ "$code" != 0 ]; then
        tell ''
        tell "The graphical installer stopped (status $code; details in $LOG)."
    fi
    tell 'Text installation: log in as root and run setup-alpine.'
    tell 'To show the graphical installer again run: alpine-desktop-live'
) &
