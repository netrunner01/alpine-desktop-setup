#!/bin/sh
# JWM Ultralight: installed as /usr/local/bin/xarchiver, in front of the
# packaged program. The file manager starts "xarchiver --compress FILE..." from
# the home folder, and Xarchiver proposes its working folder for the new
# archive. Here it starts in the folder of the first file, so the archive is
# proposed next to what was compressed. Every other use, and every other
# desktop, is passed on unchanged.
real=/usr/bin/xarchiver
if [ "${XDG_CURRENT_DESKTOP-}" = JWM ]; then
    first=
    case ${1-} in
        --compress|-c) first=${2-};;
        --compress=*) first=${1#--compress=};;
    esac
    # Stay where we are if the folder cannot be entered.
    case $first in /*) cd "${first%/*}/" 2>/dev/null || :;; esac
fi
exec "$real" "$@"
