#!/bin/sh
# Openbox Lite: native application facilities, no custom supervisor.
# Installed system-wide and run for every user at each Openbox login.
start() {
    name=${1##*/}
    if ! pgrep -u "$(id -u)" -x "(.*/)?$name" >/dev/null 2>&1; then "$@" & fi
}
# Login-time defaults. Each applies only while the user has made no choice of
# their own, so nothing a user sets is ever replaced.
BROWSER=firefox.desktop
if [ -f "/usr/share/applications/$BROWSER" ]; then
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        if [ -z "$(xdg-mime query default "$mime" 2>/dev/null)" ]; then
            xdg-mime default "$BROWSER" "$mime"
        fi
    done
fi
# xfsettingsd otherwise clones XFCE application shortcuts, including calls to
# absent xfdesktop/Thunar. Must be set before xfsettingsd starts.
if ! xfconf-query -c xfce4-keyboard-shortcuts -l 2>/dev/null | grep -q '^/commands/custom/'; then
    xfconf-query -c xfce4-keyboard-shortcuts -p /commands/custom/override -n -t bool -s true
fi
# A colored background shows the desktop loaded; the stock near-black looked
# like a failed login. A user's own autostart runs later and can change it.
if command -v xsetroot >/dev/null 2>&1; then xsetroot -solid '#2b5b7b'; fi
# VMware virtual machines only (seen 2026-11-17): once the
# screen has blanked it stays black on wake and only changed patches are
# redrawn. Both ways of blanking do it, so neither is used there. The cause is
# not known; this avoids it. Real computers keep normal blanking.
case $(cat /sys/class/dmi/id/sys_vendor 2>/dev/null) in
    VMware*)
        # Display power-down: the power manager's own setting, set before it
        # starts and only while the user has not chosen a value.
        if ! xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled >/dev/null 2>&1; then
            xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled -n -t bool -s false
        fi
        # The display server's own 10-minute blank timer.
        if command -v xset >/dev/null 2>&1; then xset s off; fi
        ;;
esac
start tint2
start xfsettingsd
start xfce4-power-manager
# Openbox's packaged XDG helper starts polkit-gnome and nm-applet.
