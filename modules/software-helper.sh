#!/bin/sh
# Alpine Desktop Setup: the only privileged part of "Software and updates".
# Run as root through pkexec, which asks for an administrator password each
# time. It accepts four fixed actions and passes nothing else to apk, so apk
# keeps dependency solving, signature checks and TLS verification. Packages
# come only from the repositories already configured on this system.
#
#   software-helper.sh check              refresh the package lists, list updates
#   software-helper.sh upgrade            refresh, then install all updates
#   software-helper.sh add NAME...        install the named packages
#   software-helper.sh del NAME...        remove packages this tool installed
set -u
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
RECORD=/var/lib/alpine-desktop/software-installed
fail() { echo "REFUSED: $*" >&2; exit 2; }
[ "$(id -u)" = 0 ] || fail 'administrator rights are required'
action=${1-}
[ "$#" -gt 0 ] && shift
# Only stable-branch repositories over HTTPS; never edge, testing or plain HTTP.
awk '!/^[[:space:]]*(#|$)/ { if ($0 !~ /^https:\/\/[^[:space:]]+\/v[0-9]+\.[0-9]+\/(main|community)\/?$/) bad=1; n++ } END { exit bad || !n }' \
    /etc/apk/repositories || fail 'the configured package repositories are not signed stable HTTPS repositories'
names() {
    if [ "$#" -lt 1 ] || [ "$#" -gt 20 ]; then fail 'name between 1 and 20 packages'; fi
    for name in "$@"; do
        case $name in
            ''|-*|*[!a-z0-9+._-]*) fail "not a package name: $name";;
        esac
        [ "${#name}" -le 64 ] || fail "not a package name: $name"
    done
}
refresh() {
    # Bounded: with the network down apk can otherwise wait a long time.
    timeout 180 apk update
}
case $action in
    check)
        [ "$#" = 0 ] || fail 'check takes no arguments'
        refresh || exit 1
        echo '== UPDATES'
        apk list --upgradable 2>/dev/null
        ;;
    upgrade)
        [ "$#" = 0 ] || fail 'upgrade takes no arguments'
        refresh || exit 1
        apk upgrade
        ;;
    add)
        names "$@"
        apk add -- "$@" || exit 1
        # Remember what this tool installed: only those may be removed by it.
        mkdir -p "${RECORD%/*}" || exit 1
        for name in "$@"; do
            grep -qxF "$name" "$RECORD" 2>/dev/null || echo "$name" >> "$RECORD"
        done
        ;;
    del)
        names "$@"
        for name in "$@"; do
            grep -qxF "$name" "$RECORD" 2>/dev/null ||
                fail "$name was not installed with this tool, so it will not remove it"
        done
        apk del -- "$@" || exit 1
        for name in "$@"; do
            grep -vxF "$name" "$RECORD" > "$RECORD.new" || :
            mv "$RECORD.new" "$RECORD" || exit 1
        done
        ;;
    *) fail 'use: check | upgrade | add NAME... | del NAME...';;
esac
