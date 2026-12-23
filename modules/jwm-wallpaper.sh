#!/bin/sh
# JWM Ultralight: a picture as the desktop background. Installed as
# /usr/local/bin/alpine-desktop-wallpaper.
#   alpine-desktop-wallpaper PICTURE   show the picture and remember it
#   alpine-desktop-wallpaper --plain   back to the plain color, forget the picture
#   alpine-desktop-wallpaper           at login: the remembered picture, else the plain color
saved=${XDG_CONFIG_HOME:-$HOME/.config}/alpine-desktop/wallpaper
plain() { xsetroot -solid '#2b5b7b'; }
case ${1-} in
    '')
        picture=
        if [ -f "$saved" ]; then picture=$(cat "$saved"); fi
        if [ -f "$picture" ]; then xwallpaper --zoom "$picture" || plain; else plain; fi
        ;;
    --plain)
        rm -f "$saved"
        plain
        ;;
    *)
        case $1 in /*) picture=$1;; *) picture=$PWD/$1;; esac
        xwallpaper --zoom "$picture" || exit 1
        mkdir -p "${saved%/*}" && printf '%s\n' "$picture" > "$saved"
        ;;
esac
