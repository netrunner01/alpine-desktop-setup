#!/bin/sh
# Alpine v3.24 audio completion. Run configure once as root: it installs the
# packages and registers the native OpenRC user services for ordinary accounts.
# configure as an ordinary user remains available but is no longer required.
# No audio processes are killed and no runtime directories are manufactured.
set -u
export LC_ALL=C
umask 077
SELF=$0
PACKAGES='pipewire wireplumber pipewire-pulse pipewire-alsa pavucontrol openrc-user-pam'
SERVICES='pipewire wireplumber pipewire-pulse'
say() { printf '%s: %s\n' "$1" "$2"; }
fail() { say FAIL "$*"; return 1; }
defer() { say UNVERIFIED "$*; configuration preserved"; exit 42; }
packages() {
    missing=0
    for package in $PACKAGES; do
        if apk info -e "$package" >/dev/null 2>&1; then
            say PASS "package $package"
        else
            say FAIL "package $package missing"; missing=1
        fi
    done
    return "$missing"
}
session_environment() {
    uid=$(id -u)
    if [ "$uid" = 0 ] || [ -z "${XDG_RUNTIME_DIR-}" ] ||
        [ -L "$XDG_RUNTIME_DIR" ] || [ ! -d "$XDG_RUNTIME_DIR" ] ||
        [ "$(stat -c '%u:%a' "$XDG_RUNTIME_DIR" 2>/dev/null)" != "$uid:700" ]; then
        fail 'runtime requires an ordinary login and its private 0700 runtime directory'; return 1
    fi
    # Native LXQt uses the existing OpenRC user bus without exporting an address.
    # Require its owned socket before probing, so a missing bus is not autolaunched.
    if [ -z "${DBUS_SESSION_BUS_ADDRESS-}" ]; then
        if [ -L "$XDG_RUNTIME_DIR/bus" ] || [ ! -S "$XDG_RUNTIME_DIR/bus" ] ||
            [ "$(stat -c '%u' "$XDG_RUNTIME_DIR/bus" 2>/dev/null)" != "$uid" ]; then
            fail 'session bus unavailable'; return 1
        fi
    fi
    if ! timeout 10 dbus-send --session --print-reply --dest=org.freedesktop.DBus \
        /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null 2>&1; then
        fail 'session bus unavailable'; return 1
    fi
    say PASS 'runtime and session bus'
}
competition() {
    for server in pulseaudio pipewire-media-session jackd; do
        if pgrep -x "(.*/)?$server" >/dev/null 2>&1; then
            defer "competing server $server is active"
        fi
    done
}
user_conflicts() {
    config=${XDG_CONFIG_HOME:-$HOME/.config}
    for path in "$HOME/.asoundrc" "$config/pipewire" "$config/wireplumber" \
        "$config/rc/rc.conf"; do
        if [ -e "$path" ] || [ -L "$path" ]; then defer 'custom user audio/session configuration'; fi
    done
    [ ! -L "$config/pulse" ] || defer 'symlinked PulseAudio state'
    for path in "$config/pulse/"* "$config/pulse/".[!.]* "$config/pulse/"..?*; do
        [ -e "$path" ] || [ -L "$path" ] || continue
        if [ "$path" != "$config/pulse/cookie" ] || [ ! -f "$path" ] || [ -L "$path" ]; then
            defer 'custom PulseAudio configuration'
        fi
    done
    for service in $SERVICES dbus; do
        path="$config/rc/runlevels/default/$service"
        if [ -e "$path" ] || [ -L "$path" ]; then
            [ "$(readlink -f "$path")" = "/etc/user/init.d/$service" ] || defer 'custom runlevel service target'
        fi
        for path in "$config/rc/init.d/$service" "$config/rc/conf.d/$service"; do
            if [ -e "$path" ] || [ -L "$path" ]; then defer 'custom user service definition'; fi
        done
    done
    for path in "$config/autostart/"*.desktop; do
        [ -f "$path" ] || continue
        if grep -Eq '^Exec=.*(pipewire|wireplumber|pulseaudio)' "$path"; then
            defer 'custom audio autostart'
        fi
    done
}
devices() {
    if [ -r /proc/asound/cards ] && grep -q '^[[:space:]]*[0-9]' /proc/asound/cards; then
        say PASS 'devices: ALSA card detected (not playback proof)'
    else
        say UNVERIFIED 'devices: no ALSA card exposed; physical playback untested'
    fi
}
services() {
    service_bad=0
    for service in $SERVICES; do
        if rc-service -U "$service" status >/dev/null 2>&1 &&
            [ "$(pgrep -u "$(id -u)" -x "(.*/)?$service" | wc -l)" -eq 1 ]; then
            say PASS "service $service: one user process"
        else
            say FAIL "service $service: missing, failed, unmanaged or duplicated"; service_bad=1
        fi
    done
    return "$service_bad"
}
configure_packages() {
    case $(cat /etc/alpine-release 2>/dev/null) in 3.24.*) ;; *) defer 'requires Alpine v3.24';; esac
    case $(apk --print-arch) in x86_64|x86) ;; *) defer 'only x86_64 and x86 are supported';; esac
    awk '!/^[[:space:]]*(#|$)/ { if ($0 !~ /^https:\/\/[^ ]+\/v3\.24\/(main|community)\/?$/) bad=1; n++ } END {exit bad || !n}' \
        /etc/apk/repositories || defer 'requires HTTPS v3.24 repositories only'
    competition
    [ ! -x /usr/bin/pulseaudio ] || defer 'existing PulseAudio installation'
    for path in /etc/pipewire /etc/wireplumber /etc/asound.conf; do
        if [ -e "$path" ] || [ -L "$path" ]; then defer 'custom system audio configuration'; fi
    done
    # Missing packages are added without an upgrade or removal request. APK may
    # replace openrc-user with its supported PAM-enabled provider.
    # shellcheck disable=SC2086
    timeout 300 apk add $PACKAGES || { fail 'package installation incomplete; correct repository access and rerun'; return 1; }
    packages || return 1
    for service in $SERVICES; do
        [ -f "/etc/user/init.d/$service" ] || { fail "packaged user service $service missing"; return 1; }
    done
    [ -f /usr/lib/security/pam_openrc.so ] || { fail 'OpenRC PAM module missing'; return 1; }
    say PASS 'packages installed; no system audio service enabled'
    register_accounts || return 1
    say UNVERIFIED 'reboot, then log in and verify; no per-user command is required'
}
register_links() {
    # The same links "rc-update -U add" creates, without needing a login
    # session. PAM starts the linked services at the user's next login.
    mkdir -p "$1" || return 1
    for service in $SERVICES; do
        if [ ! -L "$1/$service" ]; then
            ln -s "/etc/user/init.d/$service" "$1/$service" || return 1
        fi
    done
}
register_self() {
    # Runs as the ordinary user, started by root's register_accounts.
    [ "$(id -u)" != 0 ] || { fail 'registration must run as the ordinary user'; return 1; }
    user_conflicts
    register_links "$config/rc/runlevels/default" || { fail 'cannot register user audio services'; return 1; }
}
register_accounts() {
    # A person could not finish the old flow: it needed a terminal inside the
    # graphical session. Register for every existing ordinary account, and in
    # /etc/skel for accounts created later. Each account's own files are only
    # touched by a process running as that account, never by root.
    if [ -L /etc/skel ] || [ -L /etc/skel/.config ] || [ -L /etc/skel/.config/rc ]; then
        defer 'symlinked /etc/skel'
    fi
    (umask 022; register_links /etc/skel/.config/rc/runlevels/default) ||
        { fail 'cannot register audio services for new accounts'; return 1; }
    say PASS 'audio services registered for accounts created later'
    accounts=$(awk -F: '$3 >= 1000 && $3 < 60000 && $7 !~ /(nologin|false)$/ && $1 ~ /^[A-Za-z_][A-Za-z0-9_.-]*$/ { print $1 ":" $6 }' /etc/passwd) || return 1
    registration_bad=0
    for account in $accounts; do
        name=${account%%:*}; home=${account#*:}
        [ -d "$home" ] || continue
        su -s /bin/sh "$name" -c 'unset XDG_CONFIG_HOME XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS; cd / && exec sh -s register' < "$SELF" >/dev/null 2>&1
        case $? in
            0) say PASS "audio services registered for $name";;
            42) say UNVERIFIED "custom audio configuration for $name preserved; not registered";;
            *) say FAIL "audio registration for $name"; registration_bad=1;;
        esac
    done
    return "$registration_bad"
}
configure_user() {
    session_environment || return 1
    competition
    user_conflicts
    packages || return 1
    mkdir -p "$config/rc/runlevels/default" || { fail 'cannot create user configuration runlevel'; return 1; }
    for service in $SERVICES; do
        timeout 15 rc-update -U add "$service" default || { fail "registration $service"; return 1; }
    done
    say PASS 'persistent OpenRC user registration'
    # Do not fight an existing launcher or interrupt a working audio stream.
    # A reboot clears legacy orphan processes before PAM starts the new services.
    say UNVERIFIED 'reboot then log in to verify native startup; existing processes preserved'
}
verify() {
    bad=0
    packages || bad=1
    session_environment || return 1
    competition
    services || bad=1
    for service in $SERVICES; do
        registration="${XDG_CONFIG_HOME:-$HOME/.config}/rc/runlevels/default/$service"
        if [ -L "$registration" ] && [ -f "$registration" ] &&
            [ "$(readlink -f "$registration")" = "/etc/user/init.d/$service" ]; then
            say PASS "registration $service"
        else
            say FAIL "registration $service missing"; bad=1
        fi
    done
    if timeout 10 pactl info 2>/dev/null | grep -q 'Server Name: PulseAudio (on PipeWire'; then
        say PASS 'PulseAudio compatibility connection'
    else
        say FAIL 'PulseAudio compatibility connection'; bad=1
    fi
    devices
    say UNVERIFIED 'stream output and graphical controls require an actual session test'
    say UNVERIFIED 'physical speaker and microphone operation require hardware tests'
    return "$bad"
}
# Dispatch
case ${1:-inspect} in
    inspect) packages; devices; say UNVERIFIED 'runtime readiness requires verify as the logged-in user';;
    configure) if [ "$(id -u)" = 0 ]; then configure_packages; else configure_user; fi;;
    verify) verify;;
    register) register_self;;
    *) printf 'Usage: sh audio.sh inspect|configure|verify\n' >&2; exit 2;;
esac
