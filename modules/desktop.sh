#!/bin/sh
# Small coordinator for LXQt, Openbox Lite, MATE and JWM Ultralight. Native modules retain ownership of package/configuration work.
set -u
export LC_ALL=C
SELF=$(readlink -f "$0"); DIR=${SELF%/*}
PROFILE=${1-}; shift
case $PROFILE in
    lxqt) SESSION_PACKAGE=lxqt-session;;
    openbox) SESSION_PACKAGE=openbox;;
    jwm) SESSION_PACKAGE=jwm;;
    mate) SESSION_PACKAGE=mate-session-manager;;
    *) echo 'FAIL: unsupported or unqualified desktop profile' >&2; exit 2;;
esac
ACTION=${1:-inspect}; IFACE=${2:-$(ip -4 route show default | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | sort -u)}
case $ACTION in inspect|configure|verify) ;; *) echo "Usage: setup-$PROFILE.sh inspect|configure|verify [interface]" >&2; exit 2;; esac
case $IFACE in ''|*[!a-zA-Z0-9_.-]*|lo|-*) echo 'UNVERIFIED: specify one interface' >&2; exit 42;; esac
base_platform() {
    case $(cat /etc/alpine-release 2>/dev/null) in 3.24.*) ;; *) return 1;; esac
    # The 32-bit edition offers LXQt and JWM Ultralight.
    case $(apk --print-arch) in
        x86_64) ;;
        x86) case $PROFILE in lxqt|jwm) ;; *) return 1;; esac;;
        *) return 1;;
    esac
}
platform() {
    base_platform && apk info -e "$SESSION_PACKAGE" >/dev/null 2>&1
}
configure_lxqt_session() {
    # The PAM-started user bus belongs to a background elogind session. GVfs
    # activated there cannot mount for the active graphical user. Keep native
    # startlxqt and SDDM, but give graphical services their actual session lifetime.
    entry=/usr/share/xsessions/lxqt-completed.desktop
    if [ -L /usr/share/xsessions ] || [ -L "$entry" ] ||
        { [ -e "$entry" ] && { [ ! -f "$entry" ] || ! cmp -s "$entry" "$DIR/lxqt-completed.desktop"; }; }; then
        echo 'UNVERIFIED: custom LXQt login entry; existing configuration retained'; return 42
    fi
    if [ ! -e "$entry" ]; then
        (umask 022; set -C; cat "$DIR/lxqt-completed.desktop" > "$entry") || return 1
    fi
    echo 'PASS: additive LXQt login entry ready; native entry retained'
    echo 'UNVERIFIED: select LXQt (completed) at the next graphical login'
}
mate_browser_content() {
    echo '# Installed by Alpine Desktop Setup: Firefox opens web links in MATE.'
    echo '# A choice made in Preferred Applications is stored per user and wins.'
    echo '[Default Applications]'
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        echo "$mime=firefox.desktop"
    done
}
configure_mate_browser() {
    # Alpine's MATE has no default web browser recorded (seen 2026-11-26).
    # The desktop-specific list is read only in MATE sessions and only as a
    # fallback, so no account's own files are written. Never fatal.
    list=/etc/xdg/mate-mimeapps.list
    if [ -L /etc/xdg ] || [ -L "$list" ] || { [ -e "$list" ] && ! mate_browser_content | cmp -s - "$list"; }; then
        echo 'UNVERIFIED: custom MATE default applications kept; default browser not set'; return 0
    fi
    if [ ! -e "$list" ]; then
        (umask 022; mkdir -p /etc/xdg && set -C && mate_browser_content > "$list") || return 1
    fi
    echo 'PASS: Firefox is the default web browser for MATE sessions'
}
mate_xrdb_content() {
    echo '# Installed by Alpine Desktop Setup. MATE publishes X resources that hold'
    echo '# placeholder words such as BACKGROUND where colors belong. Nothing on Alpine'
    echo '# replaces them, and Tk programs, "Software and updates" among them, then'
    echo '# refuse to start. A setting made by a user still wins over this default.'
    echo '[org.mate.SettingsDaemon.plugins.xrdb]'
    echo 'active=false'
}
configure_mate_xrdb() {
    # Seen 2026-11-27 on hardware and in a guest: unknown color name "BACKGROUND".
    # Only the default changes; no account's own settings are written.
    schemas=/usr/share/glib-2.0/schemas
    override=$schemas/90_alpine-desktop-mate.gschema.override
    if [ -L "$schemas" ] || [ -L "$override" ] || { [ -e "$override" ] && ! mate_xrdb_content | cmp -s - "$override"; }; then
        echo 'UNVERIFIED: custom MATE settings default kept; Tk programs such as Software and updates may not start'; return 0
    fi
    if [ ! -e "$override" ]; then
        (umask 022; set -C; mate_xrdb_content > "$override") || return 1
    fi
    if [ ! -e "$schemas/gschemas.compiled" ] || [ -n "$(find "$override" -newer "$schemas/gschemas.compiled")" ]; then
        # Setup runs with a private file-creation mask; every user must be able
        # to read the compiled settings or no desktop setting works at all.
        (umask 022; glib-compile-schemas "$schemas") || { echo 'FAIL: could not compile the desktop settings defaults'; return 1; }
    fi
    echo 'PASS: MATE no longer publishes placeholder X resources; Tk programs can start'
}
configure_mate_session() {
    # Alpine's "setup-desktop mate" installs neither the elogind daemon nor a
    # runlevel entry for it. Session checks, storage authorization and the
    # desktop's power actions all depend on it. The storage step that follows
    # installs polkit with elogind session tracking, as for the other profiles.
    if ! apk info -e elogind >/dev/null 2>&1; then
        timeout 300 apk add elogind || { echo 'FAIL: APK transaction failed; correct repository access and rerun'; return 1; }
    fi
    if ! rc-update show default | grep -qw elogind; then
        rc-update add elogind default || return 1
    fi
    echo 'PASS: elogind ready; native MATE session and LightDM retained'
    configure_mate_browser || return 1
    configure_mate_xrdb
}
graphical() {
    [ "$(id -u)" != 0 ] && [ -n "${XDG_SESSION_ID-}" ] || return 1
    if [ -z "${DBUS_SESSION_BUS_ADDRESS-}" ]; then
        [ -n "${XDG_RUNTIME_DIR-}" ] && [ ! -L "$XDG_RUNTIME_DIR" ] &&
            [ "$(stat -c '%u:%a' "$XDG_RUNTIME_DIR" 2>/dev/null)" = "$(id -u):700" ] &&
            [ ! -L "$XDG_RUNTIME_DIR/bus" ] && [ -S "$XDG_RUNTIME_DIR/bus" ] &&
            [ "$(stat -c '%u' "$XDG_RUNTIME_DIR/bus" 2>/dev/null)" = "$(id -u)" ] || return 1
    fi
    case $PROFILE in
        lxqt) [ "${XDG_CURRENT_DESKTOP-}" = LXQt ] || return 1; session_service=sddm;;
        openbox) case ${DESKTOP_SESSION-} in openbox|openbox-lite) ;; *) return 1;; esac; session_service=lightdm;;
        jwm) [ "${DESKTOP_SESSION-}" = jwm-ultralight ] || return 1; session_service=lightdm;;
        mate) [ "${XDG_CURRENT_DESKTOP-}" = MATE ] || return 1; session_service=lightdm;;
    esac
    context=$(timeout 10 loginctl show-session "$XDG_SESSION_ID") || return 1
    printf '%s\n' "$context" | grep -qx "User=$(id -u)" &&
        printf '%s\n' "$context" | grep -qx 'Active=yes' &&
        printf '%s\n' "$context" | grep -qx 'Remote=no' &&
        printf '%s\n' "$context" | grep -qx "Service=$session_service" &&
        printf '%s\n' "$context" | grep -qx 'Type=x11'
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
        (umask 077; cat "$DIR/$file" > "$keep/$file.new") && mv "$keep/$file.new" "$keep/$file" || return 1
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
    sh "$DIR/memory.sh" configure; code=$?
    case $code in
        0) ;;
        42) memory_kept=yes; echo 'UNVERIFIED: memory compression (zram) not set up, see the line above; setup continues';;
        *) stopped memory "$code"; exit "$code";;
    esac
}
module() {
    sh "$DIR/$1.sh" "$2"; code=$?
    if [ "$code" != 0 ]; then stopped "$1" "$code"; exit "$code"; fi
}
step() {
    # step NAME COMMAND...: as module, for calls that take other arguments.
    name=$1; shift
    "$@"; code=$?
    if [ "$code" != 0 ]; then stopped "$name" "$code"; exit "$code"; fi
}
light_jwm() {
    [ "$PROFILE" = jwm ]
}
network_owned() {
    [ "$(timeout 8 nmcli -g GENERAL.STATE device show "$IFACE" 2>/dev/null)" = '100 (connected)' ] || return 1
    ps -eo args | awk -v n="$IFACE" '$1 ~ /(^|\/)(udhcpc|dhcpcd)$/ {
      if ($1 ~ /dhcpcd$/) bad=1
      for(i=2;i<=NF;i++) if(($i=="-i" && $(i+1)==n) || $i=="-i" n) bad=1
    } END {exit bad}'
}
case $ACTION in
    inspect)
        platform || { echo "UNVERIFIED: requires native Alpine v3.24 x86_64 $PROFILE baseline"; exit 42; }
        cat /etc/alpine-release; apk --print-arch
        if light_jwm; then
            ip address show dev "$IFACE"
            rc-service iwd status
            aplay -l
        else
            sh "$DIR/network.sh" inspect "$IFACE"
            sh "$DIR/audio.sh" inspect
        fi
        sh "$DIR/storage.sh" inspect --profile "$PROFILE"
        sh "$DIR/memory.sh" inspect
        echo 'UNVERIFIED: inventories are not graphical functionality; inspect custom configuration before configure'
        ;;
    configure)
        # Root setup installs the Openbox and JWM baselines itself; Alpine has no
        # setup-desktop profile for them. LXQt and MATE still need "setup-desktop".
        if { [ "$PROFILE" = openbox ] || [ "$PROFILE" = jwm ]; } && [ "$(id -u)" = 0 ]; then
            base_platform || { echo 'UNVERIFIED: requires Alpine v3.24 x86_64'; exit 42; }
        else
            platform || { echo "UNVERIFIED: requires native Alpine v3.24 x86_64 $PROFILE baseline"; exit 42; }
        fi
        if [ "$(id -u)" = 0 ]; then
            case $PROFILE in
                openbox) module openbox system;;
                jwm) module jwm system;;
                mate) step 'MATE session services' configure_mate_session;;
                *) step 'LXQt login entry' configure_lxqt_session;;
            esac
            if ! light_jwm; then
                step network sh "$DIR/network.sh" stage "$IFACE"
                module audio configure
            fi
            step storage sh "$DIR/storage.sh" configure --profile "$PROFILE"
            memory_step
            module software configure
            echo 'PASS: system configuration completed; native session and display manager retained'
            if light_jwm; then
                echo '==== Alpine Desktop Setup: system setup finished. Nothing failed. ===='
                echo 'Reboot to start JWM with ALSA and iwd. Wired network settings are unchanged.'
                exit 42
            fi
            if ! network_owned; then echo 'UNVERIFIED: attended local-console network activation required separately; never activate from SSH or unattended setup'; fi
            echo 'UNVERIFIED: reboot, then log in as the ordinary user and verify; no per-user configure command is required'
            if network_owned; then finished owned
            elif keep_activation; then finished staged
            else finished unavailable; fi
        else
            graphical || { echo 'UNVERIFIED: requires a genuine local ordinary-user desktop session'; exit 42; }
            if [ "$PROFILE" = openbox ] || [ "$PROFILE" = jwm ]; then module "$PROFILE" configure; fi
            if ! light_jwm; then module audio configure; fi
            echo 'UNVERIFIED: reboot and log in before verification; no forced reboot or process cleanup'
        fi
        exit 42;;
    verify)
        failed=0; comma=''
        emit() {
            printf '%s"%s":{"status":"%s","explanation":"%s","evidence":"%s"}' "$comma" "$1" "$2" "$3" "$4"
            comma=,; [ "$2" != FAIL ] || failed=1
        }
        probe() {
            key=$1; evidence=$2; shift 2
            "$@" >/dev/null 2>&1; code=$?
            case $code in 0) status=PASS;; 42) status=UNVERIFIED;; *) status=FAIL;; esac
            emit "$key" "$status" 'Observed check; graphical operation is separately qualified' "$evidence"
        }
        printf '{"schema_version":1,"profile":"%s","desktop_functionally_verified":false,"checks":{' "$PROFILE"
        probe compatibility 'Alpine release; architecture; native session package' platform
        if light_jwm; then
            probe wireless_service 'iwd process only' pgrep -x iwd
            emit network_ownership UNVERIFIED 'Native wired networking and iwd' 'requires interface check'
        else
            probe network_ownership 'nmcli state; competing DHCP processes' network_owned
        fi
        # shellcheck disable=SC2016
        probe address 'ip -4 address' sh -c 'ip -4 address show dev "$1" | grep -q "inet "' sh "$IFACE"
        # shellcheck disable=SC2016
        probe route 'ip -4 route' sh -c 'ip -4 route show default dev "$1" | grep -q via' sh "$IFACE"
        probe numeric_tcp 'nc 1.1.1.1 443' timeout 10 nc -z -w 8 1.1.1.1 443
        probe dns 'nslookup Alpine CDN' timeout 15 nslookup dl-cdn.alpinelinux.org
        probe https 'certificate-verified wget HTTPS' timeout 30 wget -q -O /dev/null "https://dl-cdn.alpinelinux.org/alpine/v3.24/main/$(apk --print-arch)/APKINDEX.tar.gz"
        probe storage 'storage verify with native profile' sh "$DIR/storage.sh" verify --profile "$PROFILE"
        probe memory 'memory verify; runtime and boot registration only' sh "$DIR/memory.sh" verify
        if graphical; then
            emit session PASS 'Active local ordinary-user session matches profile' 'loginctl show-session'
            probe session_bus 'native session D-Bus response' timeout 10 dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames
            if light_jwm; then
                probe audio 'ALSA playback device inventory' aplay -l
            else
                probe audio 'native user service and client checks' sh "$DIR/audio.sh" verify
            fi
            probe power 'UPower information' timeout 10 upower -d
        else
            for key in session session_bus audio power; do emit "$key" UNVERIFIED 'Requires actual ordinary-user graphical session' 'caller context'; done
        fi
        for key in browser authorization playback removable_storage applications network_controls power_controls signed_apk reboot idempotence hardware; do
            emit "$key" UNVERIFIED 'Requires separate observed functional test with retained evidence' 'manual session test'
        done
        printf '}}\n'; [ "$failed" = 0 ] || exit 1; exit 42;;
esac
