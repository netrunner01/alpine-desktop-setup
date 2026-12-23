#!/bin/sh
# JWM Ultralight: native package baseline, system-wide defaults and user integration.
set -u
SELF=$(readlink -f "$0"); DIR=${SELF%/*}
# One implementation shared with Openbox Lite: defer, install_managed,
# configure_power and update_content. The variable is read by openbox.sh.
# shellcheck disable=SC2034
OPENBOX_FUNCTIONS_ONLY=1
# shellcheck disable=SC1091
. "$DIR/openbox.sh"
SESSION=/usr/share/xsessions/jwm-ultralight.desktop
PRESELECT=/etc/lightdm/lightdm.conf.d/50-jwm-ultralight.conf
jwm_preselect() {
    # Kept inline: every separately delivered file must be on bootstrap.py's
    # signed allowlist.
    echo '# Installed by Alpine Desktop Setup: preselect JWM Ultralight at login.'
    echo '# A session the user picks in the greeter still takes precedence.'
    echo '[Seat:*]'
    echo 'user-session=jwm-ultralight'
}
jwm_baseline() {
    # Alpine has no setup-desktop profile for JWM.
    if apk info -e jwm >/dev/null 2>&1 && apk info -e lightdm >/dev/null 2>&1 &&
        apk info -e xorg-server >/dev/null 2>&1; then
        return 0
    fi
    command -v setup-xorg-base >/dev/null 2>&1 || { echo 'FAIL: Alpine setup-xorg-base is unavailable'; return 1; }
    timeout 1800 setup-xorg-base jwm pcmanfm lxterminal lightdm lightdm-gtk-greeter elogind dbus dbus-x11 polkit-elogind xfce-polkit gvfs udisks2 xfce4-power-manager adwaita-icon-theme font-dejavu ||
        { echo 'FAIL: native Xorg/JWM baseline installation incomplete; correct repository access and rerun'; return 1; }
    for service in dbus elogind lightdm; do
        rc-update add "$service" || return 1
    done
    echo 'PASS: native Xorg, JWM and LightDM baseline installed and enabled'
}
jwm_page_defaults() {
    echo 'vm.percpu_pagelist_high_fraction = 4096'
}
jwm_page_lists() {
    # A system-wide kernel setting, installed by the JWM profile only.
    # Leave explicit local policy alone, including an edited drop-in.
    page_file=/etc/sysctl.d/60-jwm-ultralight.conf
    for conf in /etc/sysctl.conf /etc/sysctl.d/*.conf /run/sysctl.d/*.conf; do
        [ -f "$conf" ] || continue
        if [ "$conf" = "$page_file" ] && jwm_page_defaults | cmp -s - "$conf"; then continue; fi
        if grep -Eq '^[[:space:]]*-?vm[./]percpu_pagelist_high_fraction[[:space:]]*=' "$conf"; then
            echo "Keeping existing page list policy in $conf"
            return 0
        fi
    done
    install_managed "$page_file" 644 own jwm_page_defaults || return 1
    rc-update add sysctl boot || return 1
    sysctl -w vm.percpu_pagelist_high_fraction=4096 || return 1
}
jwm_system() {
    [ "$(id -u)" = 0 ] || return 1
    case $(cat /etc/alpine-release) in 3.24.*) ;; *) defer 'requires Alpine v3.24';; esac
    awk '!/^[[:space:]]*(#|$)/ { if ($0 !~ /^https:\/\/[^[:space:]]+\/v3\.24\/(main|community)\/?$/) bad=1; n++ } END {exit bad || !n}' /etc/apk/repositories || defer 'requires signed stable repository configuration'
    if [ -e "$SESSION" ] || [ -L "$SESSION" ]; then
        if [ -L "$SESSION" ] || ! cmp -s "$SESSION" "$DIR/jwm-ultralight.desktop"; then
            defer 'custom JWM Ultralight login entry'
        fi
    fi
    if [ -L /etc/lightdm ] || [ -L /etc/lightdm/lightdm.conf.d ] || [ -L "$PRESELECT" ]; then
        defer 'symlinked LightDM configuration'
    fi
    if [ -e "$PRESELECT" ] && ! jwm_preselect | cmp -s - "$PRESELECT"; then
        defer 'custom LightDM default-session file'
    fi
    jwm_baseline || return 1
    # Both editions use the R3 desktop. Keep existing signed module names.
    # shellcheck disable=SC1091
    . "$DIR/jwm64.sh"
    jwm64_system || return 1
    if [ ! -e "$SESSION" ]; then
        (umask 022; mkdir -p "${SESSION%/*}" && set -C && cat "$DIR/jwm-ultralight.desktop" > "$SESSION") || return 1
    fi
    if [ ! -d /etc/lightdm ]; then
        echo 'UNVERIFIED: LightDM is not installed; JWM Ultralight is not preselected at login'
    elif [ ! -e "$PRESELECT" ]; then
        mkdir -p /etc/lightdm/lightdm.conf.d || return 1
        (umask 022; set -C; jwm_preselect > "$PRESELECT") || return 1
    fi
    echo 'PASS: system-wide JWM menu, panel and login startup installed for every user'
    echo 'PASS: JWM Ultralight login entry ready and preselected for users with no saved choice'
}
jwm_user() {
    [ "$(id -u)" != 0 ] || { echo 'FAIL: run user integration as the desktop user'; return 1; }
    [ -f "/usr/share/applications/$BROWSER" ] || defer 'packaged Firefox desktop entry missing'
    # The menu, panel and startup are system-wide defaults installed by root.
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        current=$(xdg-mime query default "$mime") || defer 'cannot query browser association'
        case $current in ''|"$BROWSER") ;; *) defer "custom browser association for $mime";; esac
    done
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        xdg-mime default "$BROWSER" "$mime" || return 1
    done
    echo 'PASS: Firefox associations configured (also applied automatically at login)'
    echo 'UNVERIFIED: fresh login and functional graphical tests required'
}
# Dispatch
case ${1:-inspect} in
    system) jwm_system;;
    configure) jwm_user;;
    inspect) for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do xdg-mime query default "$mime"; done;;
    *) echo 'Usage: jwm.sh inspect|configure' >&2; exit 2;;
esac
