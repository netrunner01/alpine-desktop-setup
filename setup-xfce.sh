#!/bin/sh
# Alpine XFCE completion; native modules own their configuration and recovery.
# verify emits JSON, never consumes untrusted claims of functional readiness.
set -u
export LC_ALL=C
SELF=$(readlink -f "$0")
DIR=${SELF%/*}
ACTION=${1:-inspect}
case $ACTION in inspect|configure|verify) ;; *) echo 'Usage: sh setup-xfce.sh inspect|configure|verify [interface]' >&2; exit 2;; esac
IFACE=${2:-$(ip -4 route show default | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | sort -u)}
case $IFACE in ''|*[!a-zA-Z0-9_.-]*|lo|-*) echo 'UNVERIFIED: specify one interface' >&2; exit 42;; esac
platform() {
    case $(cat /etc/alpine-release 2>/dev/null) in 3.24.*) ;; *) return 1;; esac
    [ "$(apk --print-arch)" = x86_64 ] && apk info -e xfce4-session >/dev/null 2>&1
}
graphical() {
    [ "$(id -u)" != 0 ] && [ -n "${XDG_SESSION_ID-}" ] &&
        [ -n "${DBUS_SESSION_BUS_ADDRESS-}" ] || return 1
    session=$(timeout 10 loginctl show-session "$XDG_SESSION_ID") || return 1
    printf '%s\n' "$session" | grep -qx "User=$(id -u)" &&
        printf '%s\n' "$session" | grep -qx 'Active=yes' &&
        printf '%s\n' "$session" | grep -qx 'Remote=no' &&
        printf '%s\n' "$session" | grep -qx 'Service=lightdm' &&
        printf '%s\n' "$session" | grep -qx 'Desktop=xfce'
}
owned() {
    [ "$(timeout 8 nmcli -g GENERAL.STATE device show "$IFACE" 2>/dev/null)" = '100 (connected)' ] || return 1
    # The network module owns staging. This read-only check rejects competitors.
    ps -eo args | awk -v n="$IFACE" '$1 ~ /(^|\/)(udhcpc|dhcpcd)$/ {
      if ($1 ~ /dhcpcd$/) bad=1
      for(i=2;i<=NF;i++) if(($i=="-i" && $(i+1)==n) || $i=="-i" n) bad=1
    } END {exit bad}'
}
stopped() {
    # Plain-language outcome for the person at the keyboard. $1 step, $2 code.
    echo
    if [ "$2" = 42 ]; then
        echo "==== Setup stopped at the $1 step ===="
        echo 'It found existing settings it will not overwrite. The UNVERIFIED line'
        echo 'above names them. Nothing was changed after that point.'
    else
        echo "==== Setup did NOT finish: the $1 step failed (exit $2) ===="
        echo 'Fix the problem shown above, then run the same command again.'
        echo 'Running it again is safe.'
    fi
}
keep_activation() {
    # Activation is a separate attended step and the delivery runner deletes
    # its verified copy, so keep the two files activation needs, root-only.
    keep=/usr/local/lib/alpine-desktop
    if [ -L /usr/local/lib ] || [ -L "$keep" ] || [ -L "$keep/network.sh" ] || [ -L "$keep/network-interfaces.awk" ]; then
        echo 'UNVERIFIED: symlinked /usr/local/lib; network activation copy not kept'; return 1
    fi
    (umask 077; mkdir -p "$keep") && chmod 700 "$keep" || return 1
    for file in network.sh network-interfaces.awk; do
        (umask 077; cat "$DIR/modules/$file" > "$keep/$file.new") && mv "$keep/$file.new" "$keep/$file" || return 1
    done
}
finished() {
    echo
    echo '==== Alpine Desktop Setup: system setup finished. Nothing failed. ===='
    echo 'Next:'
    echo '  1. Reboot this computer, then log in at the graphical login screen.'
    echo '     Sound and the desktop are set up for every ordinary user account.'
    if [ "$1" = staged ]; then
        echo '  2. Optional, and needed for Wi-Fi: hand networking to the desktop network icon.'
        echo '     Wired networking keeps working as it does now until you do this.'
        echo "     At this computer's own keyboard (never over SSH), log in as root on a"
        echo '     text console and run:'
        echo "       sh /usr/local/lib/alpine-desktop/network.sh activate $IFACE"
    elif [ "$1" = unavailable ]; then
        echo '  2. Network hand-over to the desktop is not prepared; see the UNVERIFIED line above.'
    fi
    if [ "${memory_kept-}" = yes ]; then
        echo 'Note: memory compression (zram) was not set up. Existing memory or swap'
        echo '     settings were found and kept; the "memory compression" line above names them.'
    fi
    echo 'This command ends with status 42, which means "reboot still needed", not an error.'
}
memory_step() {
    # Memory compression improves a working desktop; it is not needed for one.
    # When the module keeps existing settings (42) the rest of setup still runs.
    sh "$DIR/modules/memory.sh" configure "$IFACE"; code=$?
    case $code in
        0) ;;
        42) memory_kept=yes; echo 'UNVERIFIED: memory compression (zram) not set up, see the line above; setup continues';;
        *) stopped memory "$code"; exit "$code";;
    esac
}
run_module() {
    sh "$DIR/modules/$1.sh" "$2" "$IFACE"
    code=$?
    if [ "$code" != 0 ]; then stopped "$1" "$code"; exit "$code"; fi
}
preflight() {
    printf 'PASS: configuration inventory (paths and hashes only; not a compatibility verdict)\n'
    printf 'Alpine '; cat /etc/alpine-release
    apk --print-arch
    for path in /etc/pipewire /etc/wireplumber /etc/asound.conf /etc/udisks2 /etc/polkit-1/rules.d; do
        if [ -e "$path" ] || [ -L "$path" ]; then
            ls -ld "$path"
            find "$path" -maxdepth 3 -type f -exec sha256sum {} \;
        fi
    done
    echo 'UNVERIFIED: configuration compatibility and custom-policy deferral remain enforced by native module configure operations'
    if [ "$(id -u)" = 0 ]; then
        echo 'UNVERIFIED: ordinary-user configuration and user-service registration require inspection as that user'
    else
        config=${XDG_CONFIG_HOME:-$HOME/.config}
        echo 'UNVERIFIED: user-service registration inventory is not startup proof'
        if [ -d "$config/rc/runlevels" ]; then
            find "$config/rc/runlevels" -maxdepth 3 -type l -exec ls -l {} \;
        fi
        for path in "$config/pipewire" "$config/wireplumber" "$config/autostart" "$config/rc/rc.conf" "$HOME/.asoundrc"; do
            if [ -e "$path" ] || [ -L "$path" ]; then ls -ld "$path"; fi
        done
    fi
    if timeout 10 rc-service lightdm status; then echo 'PASS: login readiness service is running; actual login not established by this check';
    else echo 'UNVERIFIED: login readiness service unavailable'; fi
    if graphical; then echo 'PASS: caller has an active local LightDM XFCE session';
    else echo 'UNVERIFIED: caller is not a verified ordinary-user graphical session'; fi
}
case $ACTION in
inspect)
    platform || { echo 'UNVERIFIED: requires Alpine v3.24 x86_64 XFCE'; exit 42; }
    preflight
    for module in network audio storage memory; do sh "$DIR/modules/$module.sh" inspect "$IFACE" || exit "$?"; done
    if owned; then echo 'PASS: NetworkManager ownership'; else echo 'UNVERIFIED: attended local-console network activation may be required'; fi
    echo 'UNVERIFIED: inspect does not establish desktop readiness; use verify in a genuine XFCE session'
    ;;
configure)
    platform || { echo 'UNVERIFIED: requires Alpine v3.24 x86_64 XFCE'; exit 42; }
    if [ "$(id -u)" = 0 ]; then
        run_module network stage
        run_module audio configure
        run_module storage configure
        memory_step
        run_module software configure
        echo 'PASS: system package configuration completed'
        if ! owned; then
            echo 'UNVERIFIED: networking is staged only; review modules/network.sh activate at an attended local kernel/serial console'
            echo 'UNVERIFIED: never activate through unattended setup, SSH or remote administration'
        fi
        echo 'UNVERIFIED: reboot, then log in as the ordinary XFCE user and verify; no per-user configure command is required'
        if owned; then finished owned
        elif keep_activation; then finished staged
        else finished unavailable; fi
    else
        graphical || { echo 'UNVERIFIED: configure requires a real ordinary-user LightDM/XFCE session'; exit 42; }
        run_module audio configure
        echo 'UNVERIFIED: reboot then log in and run verify; configuration is not playback or desktop verification'
    fi
    exit 42
    ;;
verify)
    failed=0; comma=''
    # These fields are controlled strings, not raw command output or credentials.
    emit() {
        printf '%s"%s":{"status":"%s","explanation":"%s","evidence":"%s"}' "$comma" "$1" "$2" "$3" "$4"
        comma=,
        [ "$2" != FAIL ] || failed=1
    }
    probe() {
        key=$1; description=$2; evidence=$3; shift 3
        "$@" >/dev/null 2>&1
        code=$?
        case $code in
            0) emit "$key" PASS "$description" "$evidence";;
            42) emit "$key" UNVERIFIED "$description deferred; review module instructions" "$evidence";;
            *) emit "$key" FAIL "$description failed" "$evidence";;
        esac
    }
    printf '{"schema_version":1,"desktop_functionally_verified":false,"checks":{'
    probe compatibility 'Qualified Alpine release architecture and XFCE package' 'alpine-release; apk --print-arch; apk info -e xfce4-session' platform
    probe network_ownership 'Connected NetworkManager interface without competing DHCP' 'nmcli GENERAL.STATE; ps DHCP ownership' owned
    # Positional parameters expand in the child shell, not in this caller.
    # shellcheck disable=SC2016
    probe address 'IPv4 address assigned' 'ip -4 address show' sh -c 'ip -4 address show dev "$1" | grep -q "inet "' sh "$IFACE"
    # shellcheck disable=SC2016
    probe route 'Default route on selected interface' 'ip -4 route show default' sh -c 'ip -4 route show default dev "$1" | grep -q via' sh "$IFACE"
    probe numeric_tcp 'Numeric TCP connection' 'nc -z -w 8 1.1.1.1 443' timeout 10 nc -z -w 8 1.1.1.1 443
    probe dns 'DNS lookup' 'nslookup dl-cdn.alpinelinux.org' timeout 15 nslookup dl-cdn.alpinelinux.org
    probe https 'Certificate-verified HTTPS retrieval' 'wget HTTPS Alpine v3.24 APKINDEX' timeout 30 wget -q -O /dev/null https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/APKINDEX.tar.gz
    probe storage_service 'Native packages udev and UDisks2 D-Bus response' 'modules/storage.sh verify' sh "$DIR/modules/storage.sh" verify
    probe memory 'Native zram runtime and boot registration; pressure and reboot require separate tests' 'modules/memory.sh verify' sh "$DIR/modules/memory.sh" verify
    if graphical; then
        probe session_bus 'Real session bus response' 'dbus-send --session ListNames' timeout 10 dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames
        emit xfce_session PASS 'Active local LightDM XFCE session belongs to caller' 'loginctl show-session'
        probe audio_session 'Native user services registrations and audio client connection' 'modules/audio.sh verify' sh "$DIR/modules/audio.sh" verify
        # shellcheck disable=SC2016
        probe power_process 'Exactly one native user power manager' 'pgrep xfce4-power-manager' sh -c 'test "$(pgrep -u "$(id -u)" -f "^xfce4-power-manager" | wc -l)" -eq 1'
        probe power_settings 'Native XFCE settings readable' 'xfconf-query power channel' xfconf-query -c xfce4-power-manager -lv
        probe upower 'UPower information available' 'upower -d' timeout 10 upower -d
    else
        for key in session_bus xfce_session audio_session power_process power_settings upower; do
            emit "$key" UNVERIFIED 'Requires a genuine ordinary-user LightDM XFCE session' 'caller context'
        done
    fi
    for key in network_controls playback removable_storage graphical_authorization essential_applications reboot_persistence idempotence; do
        emit "$key" UNVERIFIED 'Requires a separate observed functional test with retained evidence' 'manual session test'
    done
    emit signed_apk UNVERIFIED 'Requires native signed apk update in a disposable VM or operator-approved system transaction' 'apk update not performed by read-only verification'
    emit manual_actions UNVERIFIED 'Resolve failed checks; perform attended activation only if needed; verify reboot and user operations' 'review check results and module instructions'
    emit physical_hardware UNVERIFIED 'Physical USB audio and power hardware not exercised' 'no hardware test'
    if [ -d "/sys/class/net/$IFACE/wireless" ]; then
        emit wifi UNVERIFIED 'Wireless association needs a hardware test' 'sysfs wireless device'
    else emit wifi N/A 'Selected interface is not wireless' 'sysfs interface type'; fi
    printf '}}\n'
    [ "$failed" = 0 ] || exit 1
    exit 42
    ;;
esac
