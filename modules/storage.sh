#!/bin/sh
# Alpine v3.24: native UDisks2 D-Bus activation and profile-native polkit agent.
# This module never mounts, formats, ejects or changes permissions on any device.
set -u
export LC_ALL=C
say() { printf '%s: %s\n' "$1" "$2"; }
defer() { say UNVERIFIED "$*; configuration preserved"; exit 42; }
select_profile() {
    case $1 in
        xfce)
            STORAGE_PACKAGES='udisks2 xfce-polkit gvfs thunar thunar-volman polkit-elogind'
            STORAGE_PREREQUISITES='gvfs thunar thunar-volman polkit-elogind'
            STORAGE_INSTALL='udisks2 xfce-polkit'
            STORAGE_AGENT=xfce-polkit;;
        lxqt)
            STORAGE_PACKAGES='udisks2 lxqt-policykit gvfs pcmanfm-qt polkit-elogind'
            STORAGE_PREREQUISITES='pcmanfm-qt lxqt-policykit'
            STORAGE_INSTALL='udisks2 gvfs polkit-elogind'
            STORAGE_AGENT=lxqt-policykit;;
        openbox)
            STORAGE_PACKAGES='udisks2 polkit-gnome gvfs pcmanfm polkit-elogind'
            STORAGE_PREREQUISITES='pcmanfm polkit-gnome'
            STORAGE_INSTALL='udisks2 gvfs polkit-elogind'
            STORAGE_AGENT=polkit-gnome;;
        jwm)
            STORAGE_PACKAGES='udisks2 xfce-polkit gvfs pcmanfm polkit-elogind'
            STORAGE_PREREQUISITES='pcmanfm xfce-polkit'
            STORAGE_INSTALL='udisks2 gvfs polkit-elogind'
            STORAGE_AGENT=xfce-polkit;;
        mate)
            STORAGE_PACKAGES='udisks2 mate-polkit gvfs caja polkit-elogind'
            STORAGE_PREREQUISITES='caja mate-polkit'
            STORAGE_INSTALL='udisks2 gvfs polkit-elogind'
            STORAGE_AGENT=mate-polkit;;
        *) say FAIL 'unsupported storage profile'; return 2;;
    esac
}
select_profile xfce
packages() {
    missing=0
    for package in $STORAGE_PACKAGES; do
        if apk info -e "$package" >/dev/null 2>&1; then
            say PASS "package $package"
        else
            say FAIL "package $package missing"; missing=1
        fi
    done
    return "$missing"
}
platform() {
    case $(cat /etc/alpine-release 2>/dev/null) in 3.24.*) ;; *) defer 'requires Alpine v3.24';; esac
    case $(apk --print-arch) in x86_64|x86) ;; *) defer 'only x86_64 and x86 are supported';; esac
    awk '!/^[[:space:]]*(#|$)/ { if ($0 !~ /^https:\/\/[^[:space:]]+\/v3\.24\/(main|community)\/?$/) bad=1; n++ } END {exit bad || !n}' \
        /etc/apk/repositories || defer 'requires HTTPS stable v3.24 repositories'
}
conflicts() {
    # SHA-256 of the native 2.11.0-r2 default, verified against release source.
    if [ -e /etc/udisks2/udisks2.conf ] || [ -L /etc/udisks2/udisks2.conf ]; then
        if [ ! -f /etc/udisks2/udisks2.conf ] || [ -L /etc/udisks2/udisks2.conf ] ||
            [ "$(sha256sum /etc/udisks2/udisks2.conf | awk '{print $1}')" != b9c2c8bb0c4e84f419bbc4d0d18d934f3cdfb627d61f8c00080b5e6847852fed ]; then
            defer 'custom or unqualified UDisks2 daemon configuration'
        fi
    fi
    for path in /etc/udisks2/mount_options.conf /etc/udisks2/identification.d/* /etc/polkit-1/rules.d/*.rules; do
        if [ -e "$path" ] || [ -L "$path" ]; then defer 'custom storage or authorization policy'; fi
    done
    for agent in polkit-gnome mate-polkit lxqt-policykit hyprpolkitagent xfce-polkit; do
        [ "$agent" != "$STORAGE_AGENT" ] || continue
        if apk info -e "$agent" >/dev/null 2>&1; then defer 'existing alternative authentication agent'; fi
    done
}
configure() {
    [ "$(id -u)" = 0 ] || { say FAIL 'package configuration requires root'; return 1; }
    platform
    conflicts
    # Existing baseline components are prerequisites, not an application bundle.
    for package in $STORAGE_PREREQUISITES; do
        apk info -e "$package" >/dev/null 2>&1 || defer 'requires the qualified native desktop baseline'
    done
    for package in $STORAGE_INSTALL; do
        if ! apk info -e "$package" >/dev/null 2>&1; then
            timeout 300 apk add "$package" || { say FAIL 'APK transaction failed; correct repository access and rerun'; return 1; }
        fi
    done
    packages || return 1
    say PASS 'native packages ready; existing configuration retained'
    say UNVERIFIED 'log out and back in to load the packaged graphical agent; run verify and a session test'
}
verify() {
    bad=0
    packages || bad=1
    if timeout 15 udisksctl status; then
        say PASS 'UDisks2 D-Bus service responds'
    else
        say FAIL 'UDisks2 D-Bus activation or service failed'; bad=1
    fi
    if timeout 10 rc-service udev status; then say PASS 'native udev service running'; else say FAIL 'udev unavailable'; bad=1; fi
    say UNVERIFIED 'mount authorization, read/write, unmount and removal require an identified disposable-device session test'
    say UNVERIFIED 'graphical agent challenge requires a real ordinary-user session test'
    say UNVERIFIED 'physical USB and unsupported filesystem compatibility require hardware tests'
    return "$bad"
}
# Dispatch
if [ "${2-}" = --profile ]; then select_profile "${3-}" || exit "$?"; fi
case ${1:-inspect} in
    inspect) packages; say UNVERIFIED 'service and user operations require verify and a session test';;
    configure) configure;;
    verify) verify;;
    *) echo 'Usage: sh storage.sh inspect|configure|verify [--profile xfce|lxqt|openbox|mate|jwm]' >&2; exit 2;;
esac
