#!/bin/sh
# Alpine v3.24 native DHCP -> NetworkManager.
# Invoke with sh. Never source this script. State and diagnostics are root-private.
# Full command-line matching/reporting is intentional for ownership inspection.
# shellcheck disable=SC2009
set -u
export LC_ALL=C
umask 077
SELF=$(readlink -f "$0")
DIR=${SELF%/*}
BASE=/var/lib/alpine-desktop/network
GUARD=/etc/NetworkManager/conf.d/90-alpine-desktop-ownership.conf
INTERFACES=/etc/network/interfaces
HOST=dl-cdn.alpinelinux.org
URL=https://dl-cdn.alpinelinux.org/alpine/v3.24/main/$(apk --print-arch 2>/dev/null || echo x86_64)/APKINDEX.tar.gz
say() { printf '%s: %s\n' "$1" "$2"; }
fail() { say FAIL "$*"; exit 1; }
defer() { say UNVERIFIED "$*; no interface handoff performed"; exit 42; }
bounded() { timeout -s TERM -k 3 "$@"; }
hash() { sha256sum "$1" | awk '{print $1}'; }
native_client() {
    # Native ifupdown-ng uses an interface-specific udhcpc pid file.
    for pidfile in "/var/run/udhcpc.$IFACE.pid" "/run/udhcpc.$IFACE.pid"; do
        if [ -s "$pidfile" ]; then
            pid=$(cat "$pidfile")
            case $pid in *[!0-9]*|'') return 0;; esac
            if kill -0 "$pid" 2>/dev/null; then return 0; fi
        fi
    done
    ps -eo args | awk -v n="$IFACE" '$1 ~ /(^|\/)udhcpc$/ {
        for (i=2; i<=NF; i++) if (($i == "-i" && $(i+1) == n) || $i == "-i" n) found=1
    } END {exit !found}'
}
nm_owned() {
    command -v nmcli >/dev/null 2>&1 || return 1
    [ "$(bounded 8 nmcli -g GENERAL.STATE device show "$IFACE" 2>/dev/null)" = '100 (connected)' ] &&
        ! native_client
}
# Wi-Fi. The only wireless connection this
# module takes over is the one the graphical installer set up: the interface
# being handed over, joined through the installer's own one-network settings
# file. Anything else keeps deferring, exactly as before.
WIFI_CONF=/etc/wpa_supplicant/wpa_supplicant.conf
WIFI_MARKER='# Written by the Alpine Desktop Setup installer: one Wi-Fi network.'
is_wifi() { [ -e "/sys/class/net/$IFACE/phy80211" ] || [ -d "/sys/class/net/$IFACE/wireless" ]; }
own_wifi() {
    is_wifi || return 1
    [ -f "$WIFI_CONF" ] && [ ! -L "$WIFI_CONF" ] || return 1
    [ "$(head -n 1 "$WIFI_CONF")" = "$WIFI_MARKER" ] || return 1
    [ "$(grep -c '^network={$' "$WIFI_CONF")" = 1 ] || return 1
    # No Wi-Fi program may be bound to any other interface.
    ! ps -eo args | grep -E '[w]pa_supplicant .*-i' | grep -Ev -- "-i ?$IFACE( |\$)" | grep -q .
}
wifi_profile() {
    # NetworkManager profile for the installer's network, printed. The name
    # travels as byte values and the key as stored, so no character in either
    # can change the meaning of the file. Returns 1 if the file is not the
    # exact shape the installer writes.
    ssid=$(sed -n 's/^	ssid=\([0-9a-f]\{2,64\}\)$/\1/p' "$WIFI_CONF")
    case $(sed -n 's/^	key_mgmt=//p' "$WIFI_CONF") in
        WPA-PSK) mgmt=wpa-psk; key=$(sed -n 's/^	psk=\([0-9a-f]\{64\}\)$/\1/p' "$WIFI_CONF");;
        # WPA3 keeps the password itself. Backslashes and spaces are written
        # in the profile format's escaped form.
        SAE) mgmt=sae; key=$(sed -n 's/^	sae_password="\(.*\)"$/\1/p' "$WIFI_CONF" | sed 's/\\/\\\\/g; s/ /\\s/g');;
        *) return 1;;
    esac
    [ -n "$ssid" ] && [ -n "$key" ] && [ $((${#ssid} % 2)) = 0 ] || return 1
    bytes=''
    while [ -n "$ssid" ]; do
        rest=${ssid#??}
        bytes="$bytes$((0x${ssid%"$rest"}));"
        ssid=$rest
    done
    cat <<EOF
# Owned by alpine-desktop M1.2
[connection]
id=alpine-desktop-$IFACE
uuid=$(cat /proc/sys/kernel/random/uuid)
type=wifi
interface-name=$IFACE
autoconnect=true
[wifi]
mode=infrastructure
ssid=$bytes
[wifi-security]
key-mgmt=$mgmt
psk=$key
[ipv4]
method=auto
[ipv6]
method=auto
EOF
}
local_state() {
    ip -4 address show dev "$IFACE" | grep -q 'inet ' &&
        ip -4 route show default | grep -q " dev $IFACE" &&
        grep -q '^nameserver ' /etc/resolv.conf
}
dns() { bounded 12 nslookup "$HOST" >/dev/null 2>&1; }
https() { bounded 20 wget -q -T 15 -O /dev/null "$URL"; }
gateway() { ip -4 route show default dev "$IFACE" | awk '/via/ {print $3; exit}'; }
local_link() {
    gw=$(gateway)
    [ -n "$gw" ] || return 1
    # A local gateway response is useful here; external ICMP is never required.
    bounded 6 ping -c 1 -W 3 "$gw" >/dev/null 2>&1
}
write_guard() {
    printf '# Owned by alpine-desktop M1.2\n[keyfile]\nunmanaged-devices=%s\n' "$1" > "$GUARD.new" &&
        mv "$GUARD.new" "$GUARD"
}
active_guard() {
    # Preserve all other existing/configured interfaces, but allow future Wi-Fi
    # hardware to use NM. Do not mark every possible future device unmanaged.
    blocked=''
    names=$( { ls /sys/class/net; awk '$1 == "iface" {print $2}' "$INTERFACES"; } | sort -u)
    for name in $names; do
        [ "$name" = "$IFACE" ] && continue
        case $name in *[!a-zA-Z0-9_.-]*) return 1;; esac
        if [ -d "/sys/class/net/$name/wireless" ] || [ -e "/sys/class/net/$name/phy80211" ]; then
            # Only unconfigured/unaddressed Wi-Fi is available for NM. Preserve
            # native Wi-Fi stanzas and any existing IP ownership.
            if ! awk -v n="$name" '$1 == "iface" && $2 == n {found=1} END {exit !found}' "$INTERFACES" &&
                ! ip address show dev "$name" scope global | grep -Eq 'inet6? '; then
                continue
            fi
        fi
        blocked="${blocked}interface-name:$name;"
    done
    write_guard "$blocked"
}
remote_guard() {
    [ -z "${SSH_CONNECTION-}${SSH_CLIENT-}${SSH_TTY-}${REMOTEHOST-}" ] || defer 'Remote session environment detected'
    case $(tty 2>/dev/null) in /dev/tty[0-9]*|/dev/ttyS[0-9]*|/dev/console) ;; *) defer 'Activation requires a local kernel/serial console';; esac
    if who | grep -E '\([^)]*\)' >/dev/null ||
        ps -eo args | grep -E '[s]shd:|[d]ropbear|[m]osh-server' >/dev/null; then
        defer 'Potential remote administration detected'
    fi
}
inspect() {
    say PASS 'Read-only network inspection (no Wi-Fi profiles or passwords collected)'
    ip -br link; ip -4 address; ip -4 route
    ls -l /etc/resolv.conf; cat /etc/resolv.conf
    awk '/^[ \t]*(auto|iface|allow-hotplug|address|gateway|source|source-directory)[ \t]/ {sub(/#.*/, ""); print; next}
         NF {print "# comment/option omitted from public inspection"}' "$INTERFACES"
    rc-update show -v; rc-status -a
    ps -eo pid,ppid,args | grep -E '[u]dhcpc|[d]hcpcd|[N]etworkManager|[w]pa_supplicant|[i]wd|[s]shd:|[d]ropbear' || :
    who; tty || :
    # Hash user NM configuration instead of publishing potentially private contents.
    find /etc/NetworkManager -maxdepth 2 -type f -exec sha256sum {} \; 2>/dev/null || :
    if command -v nmcli >/dev/null 2>&1; then nmcli -f DEVICE,TYPE,STATE device status || :; fi
    if local_state; then say PASS 'Address/default route/resolver present'; else say FAIL 'Incomplete local IP configuration'; fi
    if dns; then say PASS DNS; else say UNVERIFIED 'DNS lookup failed'; fi
    if https; then say PASS HTTPS; else say UNVERIFIED 'HTTPS retrieval failed'; fi
    wireless=0
    for device in /sys/class/net/*; do
        if [ -d "$device/wireless" ] || [ -e "$device/phy80211" ]; then wireless=1; fi
    done
    if [ "$wireless" = 0 ]; then say N/A 'No wireless hardware exposed'; else say UNVERIFIED 'Wireless hardware present; association not tested'; fi
}
install_packages() {
    apk info -e iwd >/dev/null 2>&1 && defer "Alternative Wi-Fi backend requires review"
    missing=''
    for package in networkmanager-cli networkmanager-wifi network-manager-applet wireless-regdb; do
        apk info -e "$package" >/dev/null 2>&1 || missing="$missing $package"
    done
    if [ -n "$missing" ]; then
        # Intentional word splitting: names come only from the fixed list above.
        # shellcheck disable=SC2086
        bounded 240 apk add --simulate $missing > "$STATE/package-plan.log" 2>&1 || fail 'APK simulation failed; existing connectivity retained'
        grep -q 'Installing iwd ' "$STATE/package-plan.log" && defer 'APK selected an alternative backend'
        # shellcheck disable=SC2086
        bounded 300 apk add $missing > "$STATE/package-install.log" 2>&1 || fail 'APK install failed; existing connectivity retained'
    fi
    for package in networkmanager networkmanager-openrc networkmanager-cli networkmanager-wifi network-manager-applet wireless-regdb wpa_supplicant wpa_supplicant-openrc; do
        apk info -e "$package" >/dev/null 2>&1 || fail "Required dependency missing: $package"
    done
}
stage() {
    if nm_owned; then
        install_packages
        say PASS 'Interface already managed by NetworkManager; preserving existing profiles'
        return
    fi
    awk -v target="$IFACE" -v mode=validate -f "$DIR/network-interfaces.awk" "$INTERFACES" >/dev/null || defer 'Unsupported native configuration'
    [ ! -L "$INTERFACES" ] && [ ! -L /etc/resolv.conf ] || defer 'Symlink-managed configuration requires manual review'
    ps -eo args | grep -E '[w]pa_supplicant .*-i' >/dev/null && ! own_wifi && defer 'Existing per-interface Wi-Fi backend requires review'
    if is_wifi && ! own_wifi; then defer 'Wireless interface was not set up by the installer'; fi
    if [ ! -f "$STATE/staged" ]; then
        if rc-service networkmanager status >/dev/null 2>&1; then defer 'Existing active NetworkManager is not owned by this module'; fi
        if [ -d /etc/NetworkManager ] && find /etc/NetworkManager -type f | grep -q .; then defer 'Existing NetworkManager configuration requires review'; fi
        apk info -e iwd >/dev/null 2>&1 && defer 'Alternative Wi-Fi backend already installed'
        mkdir -p /etc/NetworkManager/conf.d /etc/NetworkManager/system-connections || fail 'Cannot prepare directories'
        write_guard '*' || fail 'Cannot stage ownership guard'
        printf '%s\n' "$IFACE" > "$STATE/staged"
        hash "$INTERFACES" > "$STATE/interfaces-staged.sha256"
        # Establish the ownership boundary before APK can fail. A partial APK
        # install with new files may require review; never adopt user additions.
        find /etc/NetworkManager -type f -exec sha256sum {} \; | sort > "$STATE/nm-config.sha256"
    fi
    if [ -f "$STATE/nm-config.sha256" ]; then
        find /etc/NetworkManager -type f -exec sha256sum {} \; | sort > "$STATE/nm-config.current"
        cmp "$STATE/nm-config.sha256" "$STATE/nm-config.current" >/dev/null || defer 'Previously staged NM configuration was changed'
    fi
    [ "$(cat "$STATE/staged")" = "$IFACE" ] || defer 'State belongs to another interface'
    grep -q '^# Owned by alpine-desktop M1.2$' "$GUARD" || defer 'Ownership guard changed'
    install_packages
    if [ ! -f "$PROFILE" ] && is_wifi; then
        # Root-only from the first byte: a WPA3 profile holds the password.
        if ! (umask 077; wifi_profile > "$PROFILE.new") || ! mv "$PROFILE.new" "$PROFILE"; then
            rm -f "$PROFILE.new"
            defer 'Wi-Fi settings are not the single-network file the installer writes'
        fi
    fi
    if [ ! -f "$PROFILE" ]; then
        uuid=$(cat /proc/sys/kernel/random/uuid)
        cat > "$PROFILE" <<EOF
# Owned by alpine-desktop M1.2
[connection]
id=alpine-desktop-$IFACE
uuid=$uuid
type=ethernet
interface-name=$IFACE
autoconnect=true
[ipv4]
method=auto
[ipv6]
method=auto
EOF
        chmod 600 "$PROFILE"
    fi
    grep -q '^# Owned by alpine-desktop M1.2$' "$PROFILE" || defer 'Existing profile is not module-owned'
    # Reuse the packaged XDG autostart; never write a duplicate launcher.
    [ -f /etc/xdg/autostart/nm-applet.desktop ] || fail 'Packaged applet autostart missing'
    hash "$GUARD" > "$STATE/guard.sha256"
    hash "$PROFILE" > "$STATE/profile.sha256"
    find /etc/NetworkManager -type f -exec sha256sum {} \; | sort > "$STATE/nm-config.sha256"
    say PASS 'Packages/profile staged; native networking and interface ownership retained'
}
rollback() {
    # Only the transient watchdog calls this. No second competing rollback path.
    say FAIL 'Transition failed or timed out; restoring native DHCP'
    # Check before disconnect/ifup can rewrite DNS. Accept only the saved native
    # resolver or NM's current generated copy; preserve unrecognized user edits.
    if [ ! -f /etc/resolv.conf ] || [ -L /etc/resolv.conf ] || ! {
        { [ -f "$TX/resolv.before" ] && cmp -s /etc/resolv.conf "$TX/resolv.before"; } ||
        { [ -f /run/NetworkManager/resolv.conf ] && cmp -s /etc/resolv.conf /run/NetworkManager/resolv.conf; }
    }; then
        say FAIL 'Concurrent resolver edit or unknown resolver ownership; local review required'
        return 1
    fi
    bounded 10 nmcli device disconnect "$IFACE" || :
    write_guard '*' || return 1
    # The supported migration starts with NM stopped. Stop it before native
    # reacquisition, and verify it has actually exited; never start two owners.
    bounded 12 rc-service networkmanager stop || return 1
    if pgrep -x NetworkManager >/dev/null; then
        say FAIL 'NetworkManager did not exit; refusing competing native DHCP'
        return 1
    fi
    # Do not clobber concurrent edits. Retain the original for manual recovery.
    current=$(hash "$INTERFACES")
    if [ "$current" != "$(hash "$TX/interfaces.before")" ] &&
        [ "$current" != "$(hash "$TX/interfaces.after")" ]; then
        say FAIL 'Concurrent interfaces edit detected; backup retained for local recovery'
        return 1
    fi
    cat "$TX/interfaces.before" > "$INTERFACES" || return 1
    if [ -f "$TX/wifi" ]; then
        # Plain Wi-Fi again: the installer's settings file, Alpine's boot-time
        # service, and no leftover copy of the program NetworkManager started.
        if [ ! -f "$WIFI_CONF" ]; then mv "$TX/wpa_supplicant.conf" "$WIFI_CONF" || return 1; fi
        if [ -f "$TX/wpa-boot" ]; then rc-update add wpa_supplicant boot >/dev/null 2>&1 || :; fi
        bounded 15 rc-service wpa_supplicant stop >/dev/null 2>&1 || :
        pkill -x wpa_supplicant 2>/dev/null || :
        bounded 20 rc-service wpa_supplicant start || return 1
        joined=0
        # Counter bounds attempts; its value is intentionally unused.
        # shellcheck disable=SC2034
        for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do
            if bounded 3 wpa_cli -i "$IFACE" status 2>/dev/null | grep -q '^wpa_state=COMPLETED$'; then joined=1; break; fi
            sleep 1
        done
        [ "$joined" = 1 ] || return 1
    fi
    bounded 25 ifup "$IFACE" || return 1
    cat "$TX/resolv.before" > /etc/resolv.conf || return 1
    if [ ! -f "$TX/nm-enabled" ]; then rc-update del networkmanager default >/dev/null 2>&1 || :; fi
    if [ ! -f "$TX/wpa-running" ]; then bounded 10 rc-service wpa_supplicant stop >/dev/null 2>&1 || :; fi
    if [ ! -f "$TX/wpa-enabled" ]; then rc-update del wpa_supplicant default >/dev/null 2>&1 || :; fi
    local_state && native_client || return 1
    say PASS 'Rollback restored native DHCP ownership, configuration and resolver'
}
watchdog() {
    # A single nohup local supervisor owns both handoff and rollback. Every
    # potentially blocking network/service command has its own deadline.
    if handoff > "$TX/handoff.log" 2>&1; then
        touch "$STATE/active"
        printf 'committed\n' > "$TX/outcome"
    elif rollback > "$TX/rollback.log" 2>&1; then
        printf 'rolled-back\n' > "$TX/outcome"
    else
        printf 'rollback-failed\n' > "$TX/outcome"
    fi
    rmdir "$BASE/lock" 2>/dev/null || :
}
handoff() {
    [ "$(hash "$INTERFACES")" = "$(hash "$TX/interfaces.before")" ] || return 1
    bounded 15 rc-service networkmanager start || return 1
    ready=0
    # Counter bounds attempts; its value is intentionally unused.
    # shellcheck disable=SC2034
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
        if bounded 3 nmcli general status >/dev/null 2>&1; then ready=1; break; fi
        sleep 1
    done
    [ "$ready" = 1 ] || return 1
    bounded 10 nmcli connection load "$PROFILE" || return 1
    bounded 15 ifdown "$IFACE" || return 1
    native_client && return 1
    if [ -f "$TX/wifi" ]; then
        # NetworkManager starts its own copy of the Wi-Fi program. Two must
        # never share a radio, so Alpine's boot-time one stops first.
        bounded 15 rc-service wpa_supplicant stop || return 1
        ps -eo args | grep -E '[w]pa_supplicant .*-i' >/dev/null && return 1
    fi
    [ "$(hash "$INTERFACES")" = "$(hash "$TX/interfaces.before")" ] || return 1
    cat "$TX/interfaces.after" > "$INTERFACES" || return 1
    active_guard || return 1
    bounded 10 nmcli general reload || return 1
    if [ -f "$TX/wifi" ]; then
        # Seen 2026-11-18 in a full installation run: NetworkManager needs a
        # moment to start its Wi-Fi program after taking the radio. Asked to
        # connect before that, it answered "device is not available" at once
        # and the hand-over rolled back. Wait until the radio is ready.
        radio=0
        # Counter bounds attempts; its value is intentionally unused.
        # shellcheck disable=SC2034
        for attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
            case $(bounded 5 nmcli -g GENERAL.STATE device show "$IFACE" 2>/dev/null) in
                ''|10\ *|20\ *) sleep 1;;  # not listed yet, unmanaged, or unavailable
                *) radio=1; break;;
            esac
        done
        [ "$radio" = 1 ] || return 1
        # Joining a wireless network takes longer than plugging in a cable.
        bounded 50 nmcli --wait 45 connection up "alpine-desktop-$IFACE" ifname "$IFACE" || return 1
    else
        bounded 30 nmcli --wait 25 connection up "alpine-desktop-$IFACE" ifname "$IFACE" || return 1
    fi
    nm_owned && local_state && local_link || return 1
    # Compare failures against old resolver. An upstream outage alone is not a rollback trigger.
    if [ -f "$TX/dns-before" ] && ! dns; then
        old_dns=$(awk '/^nameserver / {print $2; exit}' "$TX/resolv.before")
        if bounded 12 nslookup "$HOST" "$old_dns" >/dev/null 2>&1; then
            say FAIL 'New resolver fails while prior resolver still works'; return 1
        fi
        say UNVERIFIED 'DNS unavailable through both old and new paths; external outage possible'
    fi
    if https; then say PASS HTTPS; else say UNVERIFIED 'External HTTPS unavailable; local ownership verified'; fi
    rc-update add networkmanager default || return 1
    if [ -f "$TX/wifi" ]; then
        # From now on NetworkManager starts the Wi-Fi program when it needs it.
        # Alpine's boot-time service must not start again and take the radio,
        # and its settings file moves into this root-only evidence folder.
        rc-update del wpa_supplicant boot >/dev/null 2>&1 || :
        mv "$WIFI_CONF" "$TX/wpa_supplicant.conf" || return 1
        return 0
    fi
    # Standard backend's D-Bus service; no per-interface supplicant is configured here.
    rc-update add wpa_supplicant default || return 1
    bounded 10 rc-service wpa_supplicant start || return 1
    return 0
}
activate() {
    remote_guard
    ps -eo args | grep -E '[w]pa_supplicant .*-i' >/dev/null && ! own_wifi && defer 'Existing per-interface Wi-Fi backend requires review'
    pgrep -x dhcpcd >/dev/null && defer "Another DHCP manager requires review"
    pgrep -x connmand >/dev/null && defer "Another network manager requires review"
    if nm_owned; then say PASS 'Already managed; no restart or profile duplication'; return; fi
    [ -f "$STATE/staged" ] && [ -f "$PROFILE" ] || defer 'Run stage first'
    [ "$(hash "$GUARD")" = "$(cat "$STATE/guard.sha256")" ] &&
        [ "$(hash "$PROFILE")" = "$(cat "$STATE/profile.sha256")" ] || defer 'Staged ownership/profile changed'
    find /etc/NetworkManager -type f -exec sha256sum {} \; | sort > "$STATE/nm-config.current"
    cmp "$STATE/nm-config.sha256" "$STATE/nm-config.current" >/dev/null || defer 'NM configuration changed since staging'
    rc-service networkmanager status >/dev/null 2>&1 && defer 'NM started independently after staging'
    [ "$(hash "$INTERFACES")" = "$(cat "$STATE/interfaces-staged.sha256")" ] || defer 'Native configuration changed since staging'
    # Each condition must hold; any failed condition intentionally defers.
    # shellcheck disable=SC2015
    local_state && native_client && local_link || defer 'Native DHCP ownership or local gateway cannot be verified'
    TX=$(mktemp -d "$STATE/transition.XXXXXX") || fail 'Cannot create transaction directory'
    # Both the copy and its comparison must succeed.
    # shellcheck disable=SC2015
    cp -p "$INTERFACES" "$TX/interfaces.before" && cmp "$INTERFACES" "$TX/interfaces.before" >/dev/null || fail 'Cannot verify native configuration backup'
    # shellcheck disable=SC2015
    cp -p /etc/resolv.conf "$TX/resolv.before" && cmp /etc/resolv.conf "$TX/resolv.before" >/dev/null || fail 'Cannot verify resolver backup'
    awk -v target="$IFACE" -v mode=handoff -f "$DIR/network-interfaces.awk" "$INTERFACES" > "$TX/interfaces.after" || defer 'Unsupported configuration'
    rc-service networkmanager status >/dev/null 2>&1 && touch "$TX/nm-running"
    [ -L /etc/runlevels/default/networkmanager ] && touch "$TX/nm-enabled"
    rc-service wpa_supplicant status >/dev/null 2>&1 && touch "$TX/wpa-running"
    [ -L /etc/runlevels/default/wpa_supplicant ] && touch "$TX/wpa-enabled"
    if own_wifi; then
        grep -q '^type=wifi$' "$PROFILE" || defer 'Staged profile is not a Wi-Fi profile'
        touch "$TX/wifi"
        [ -L /etc/runlevels/boot/wpa_supplicant ] && touch "$TX/wpa-boot"
    elif is_wifi; then
        defer 'Wireless interface was not set up by the installer'
    fi
    dns && touch "$TX/dns-before"
    export IFACE STATE TX PROFILE
    # Transfer lock cleanup ownership before spawning. The caller must never
    # remove a lock acquired by a later operation after this supervisor exits.
    SUPERVISOR_STARTED=1
    nohup sh "$SELF" _watchdog "$IFACE" "$TX" > "$TX/watchdog.log" 2>&1 </dev/null &
    guard_pid=$!
    trap 'say UNVERIFIED "Local supervisor continues; inspect $TX/outcome"; exit 1' HUP INT TERM
    wait "$guard_pid" || :
    trap - HUP INT TERM
    outcome=$(cat "$TX/outcome" 2>/dev/null || echo watchdog-failed)
    if [ "$outcome" = committed ]; then say PASS "$outcome; evidence: $TX"; else say FAIL "$outcome; evidence: $TX"; fi
    [ "$outcome" = committed ] || return 1
}

ACTION=${1:-inspect}
case $ACTION in inspect|stage|activate|_watchdog|_handoff) ;; *) fail 'Usage: network.sh inspect|stage|activate [interface]';; esac
# Missing release file or wrong branch must both defer.
# shellcheck disable=SC2015
[ -f /etc/alpine-release ] && grep -q '^3\.24\.' /etc/alpine-release || defer 'Requires Alpine v3.24'
IFACE=${2:-$(ip -4 route show default | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | sort -u)}
case $IFACE in ''|*[!a-zA-Z0-9_.-]*|lo|-*) defer 'Specify one safe interface name';; esac
[ "${#IFACE}" -le 15 ] && [ -d "/sys/class/net/$IFACE" ] || defer 'Interface unavailable'
STATE=$BASE/$IFACE
PROFILE=/etc/NetworkManager/system-connections/alpine-desktop-$IFACE.nmconnection
if [ "$ACTION" = inspect ]; then inspect; exit; fi
[ "$(id -u)" = 0 ] || fail 'Guest root privileges required'
awk '!/^($|#)/ && $0 !~ /^https:\/\/[^ ]+\/alpine\/v3\.24\/(main|community)\/?$/ {bad=1} END {exit bad}' /etc/apk/repositories || defer 'Expected only HTTPS v3.24 repositories'
if [ "$ACTION" = _watchdog ] || [ "$ACTION" = _handoff ]; then
    TX=${3:-}
    case $TX in "$STATE"/transition.*) ;; *) fail 'Invalid internal transition directory';; esac
    [ -f "$TX/interfaces.before" ] || fail 'Missing transition evidence'
    if [ "$ACTION" = _watchdog ]; then watchdog; else handoff; fi
    exit $?
fi
mkdir -p "$STATE" || fail 'Cannot create private state directory'
mkdir "$BASE/lock" 2>/dev/null || defer 'Another operation or unreconciled interrupted operation exists'
trap '[ "${SUPERVISOR_STARTED:-0}" = 1 ] || rmdir "$BASE/lock" 2>/dev/null || :' EXIT
case $ACTION in stage) stage;; activate) activate;; esac
