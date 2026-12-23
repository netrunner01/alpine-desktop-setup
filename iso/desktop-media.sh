#!/bin/sh
# Explicit delivery operations only. Never invokes an installer or selects disks.
set -eu
base=/opt/alpine-desktop
case ${1-} in
    inspect) exec /usr/bin/python3 -I "$base/recon.py";;
    offline)
        [ "$#" -ge 3 ] && [ "$#" -le 4 ] || { echo 'Usage: desktop-media offline PROFILE ACTION [INTERFACE]' >&2; exit 2; }
        exec /usr/bin/python3 -I "$base/bootstrap.py" --offline "$base" --profile "$2" --action "$3" --interface "${4:-eth0}";;
    online)
        [ "$#" -ge 4 ] && [ "$#" -le 5 ] || { echo 'Usage: desktop-media online PROFILE ACTION HTTPS_URL [INTERFACE]' >&2; exit 2; }
        exec /usr/bin/python3 -I "$base/bootstrap.py" --url "$4" --profile "$2" --action "$3" --interface "${5:-eth0}";;
    setup)
        # One command for an installed system, run from the mounted medium:
        #   sh /media/cdrom/desktop/desktop-media.sh setup PROFILE [INTERFACE]
        # It only chains the documented native steps. Alpine's installer has
        # already finished; no disk, partition or bootloader is touched here.
        if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
            echo 'Usage: desktop-media setup xfce|lxqt|openbox|mate|jwm [INTERFACE]' >&2; exit 2
        fi
        case $2 in xfce|lxqt|openbox|mate|jwm) profile=$2;; *) echo 'Profiles: xfce, lxqt, openbox, mate, jwm' >&2; exit 2;; esac
        # The 32-bit edition has LXQt and JWM Ultralight: stop before any package is installed.
        if [ "$(apk --print-arch)" = x86 ] && [ "$profile" != lxqt ] && [ "$profile" != jwm ]; then
            echo 'On 32-bit x86 only lxqt and jwm are available' >&2; exit 2
        fi
        if [ "$(id -u)" != 0 ]; then echo 'Run this as root on the installed system' >&2; exit 1; fi
        self=$(readlink -f "$0"); media=${self%/*}
        if [ ! -f "$media/install-local.py" ] || [ ! -d "$media/../apks" ]; then
            echo 'Run this from the mounted installation medium (desktop/desktop-media.sh)' >&2; exit 1
        fi
        interface=${3:-$(ip -4 route show default | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | sort -u)}
        case $interface in ''|*[!a-zA-Z0-9_.-]*|lo|-*) echo 'Name the network interface: desktop-media setup PROFILE INTERFACE' >&2; exit 2;; esac
        echo '== 1 of 4: verification tools from the signed packages on this medium'
        apk --no-network --repository "$media/../apks" add python3 minisign curl ca-certificates
        echo '== 2 of 4: copying the verified setup files to /opt/alpine-desktop'
        /usr/bin/python3 -I "$media/install-local.py"
        echo "== 3 of 4: Alpine's own desktop packages"
        case $profile in
            xfce) if ! apk info -e xfce4-session >/dev/null 2>&1; then setup-desktop xfce; fi;;
            lxqt) if ! apk info -e lxqt-session >/dev/null 2>&1; then setup-desktop lxqt; fi;;
            mate) if ! apk info -e mate-session-manager >/dev/null 2>&1; then setup-desktop mate; fi;;
            jwm) echo 'JWM Ultralight: installed by the next step';;
            openbox) echo 'Openbox Lite: installed by the next step';;
        esac
        echo '== 4 of 4: desktop setup'
        exec /usr/bin/python3 -I "$base/bootstrap.py" --offline "$base" --profile "$profile" --action configure --interface "$interface";;
    *) echo 'Usage: desktop-media setup PROFILE [INTERFACE] | inspect | offline PROFILE ACTION [INTERFACE] | online PROFILE ACTION HTTPS_URL [INTERFACE]' >&2; exit 2;;
esac
