#!/bin/sh
# JWM Ultralight: run once by JWM at each login (StartupCommand in
# /etc/system.jwmrc). JWM does not read XDG autostart entries, so the desktop's
# own parts are started here, each only if it is not running already.
start() {
    name=${1##*/}
    if ! pgrep -u "$(id -u)" -x "(.*/)?$name" >/dev/null 2>&1; then
        # These GTK 3 helpers use no OpenGL. Keep Mesa and LLVM out of
        # their address spaces without changing JWM or application launches.
        GDK_GL="${GDK_GL-disable}" "$@" &
    fi
}
# Login-time default. It applies only while the user has made no choice.
BROWSER=firefox.desktop
if [ -f "/usr/share/applications/$BROWSER" ]; then
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        if [ -z "$(xdg-mime query default "$mime" 2>/dev/null)" ]; then
            xdg-mime default "$BROWSER" "$mime"
        fi
    done
fi
# Documents, Downloads and the other standard folders. The tool keeps the
# user's own choices and does not recreate a folder the user removed.
if command -v xdg-user-dirs-update >/dev/null 2>&1; then xdg-user-dirs-update; fi
# The power button shuts down unless the user has chosen another action.
if ! xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/power-button-action >/dev/null 2>&1; then
    xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/power-button-action -n -t uint -s 4
fi
# VMware virtual machines only: as in Openbox Lite, a blanked screen stays
# black on wake there, so neither way of blanking is used.
case $(cat /sys/class/dmi/id/sys_vendor 2>/dev/null) in
    VMware*)
        if ! xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled >/dev/null 2>&1; then
            xfconf-query -c xfce4-power-manager -p /xfce4-power-manager/dpms-enabled -n -t bool -s false
        fi
        if command -v xset >/dev/null 2>&1; then xset s off; fi
        ;;
esac
light=no
if [ "${1-}" = --light ]; then
    light=yes
    export NO_AT_BRIDGE=1
    xsetroot -solid '#2b5b7b'
elif command -v alpine-desktop-wallpaper >/dev/null 2>&1; then
    alpine-desktop-wallpaper
fi
config=${XDG_CONFIG_HOME:-$HOME/.config}
# Documents, Downloads and the like in the file manager's side panel. Written
# once: a bookmarks file the user already has is never changed, and a folder
# the user removed is not listed. Names with spaces or accents are encoded as
# the bookmarks file requires.
bookmarks=$config/gtk-3.0/bookmarks
if [ ! -e "$bookmarks" ] && command -v xdg-user-dir >/dev/null 2>&1; then
    set --
    for name in DOCUMENTS DOWNLOAD PICTURES MUSIC VIDEOS; do
        folder=$(xdg-user-dir "$name" 2>/dev/null)
        # A removed folder points to the home folder.
        case $folder in "$HOME"|"$HOME/"|/) continue;; /*) ;; *) continue;; esac
        if [ -d "$folder" ]; then set -- "$@" "$folder"; fi
    done
    if [ "$#" -gt 0 ] && mkdir -p "${bookmarks%/*}"; then
        if python3 -I -c 'import sys, urllib.parse
for folder in sys.argv[1:]:
    print("file://" + urllib.parse.quote(folder))' "$@" > "$bookmarks.new"; then
            mv "$bookmarks.new" "$bookmarks"
        else
            rm -f "$bookmarks.new"
        fi
    fi
fi
# New archives are ZIP files unless the user has Xarchiver settings already.
# These are the settings Xarchiver 0.5.4 writes by itself, with one change:
# preferred_format. Xarchiver knows the preferred type only as a position in
# its list of types, and that list depends on the archive programs installed:
# 19 is "zip" with exactly the programs this desktop installs. With any other
# set the position would name another type, so then nothing is written, and
# settings written here that the user never changed are taken back (Xarchiver
# then uses its own default). Settings the user saved are never touched.
archiver=$config/xarchiver/xarchiverrc
written=$config/alpine-desktop/xarchiver-written
if command -v xarchiver >/dev/null 2>&1; then
    programs=
    for program in 7zz 7z 7za 7zr ar arj bzip bzip2 bzip3 compress cpio gzip lbzip2 lha lrzip lz4 lzip lzma lzop \
        mksquashfs pbzip2 pigz plzip rar rzip tar xz zip zpaq zstd; do
        if command -v "$program" >/dev/null 2>&1; then programs="$programs $program"; fi
    done
    if [ "$programs" = ' bzip2 cpio gzip lzma lzop tar zip' ]; then
        if [ ! -e "$archiver" ] && mkdir -p "${archiver%/*}" "${written%/*}"; then
            cat > "$archiver" <<'SETTINGS'
[xarchiver]
preferred_format=19
prefer_unzip=true
confirm_deletion=true
sort_filename_content=false
advanced_isearch=true
auto_expand=true
store_output=false
icon_size=2
show_archive_comment=false
show_sidebar=true
show_location_bar=true
show_toolbar=true
preferred_custom_cmd=
preferred_temp_dir=/tmp
preferred_extract_dir=/tmp
allow_sub_dir=0
extended_dnd=0
ensure_directory=true
overwrite=false
full_path=2
touch=false
fresh=false
update=false
store_path=false
updadd=true
freshen=false
recurse=true
solid_archive=false
remove_files=false
SETTINGS
            sha256sum < "$archiver" > "$written"
        fi
    elif [ -f "$archiver" ] && [ -f "$written" ] && [ "$(sha256sum < "$archiver")" = "$(cat "$written")" ]; then
        rm -f "$archiver" "$written"
    fi
fi
# Picture previews in the file manager are off for a new account. With them
# on, PCManFM starts a short-lived thread for each new file it shows, and on
# Alpine that thread can end before its creator has recorded it, which ends the
# file manager (libfm 1.4.0 with GLib on musl; reproduced with a debugger in
# J4-R1). PCManFM's Preferences turn previews on again; a settings file the
# user already has is not changed.
libfm=$config/libfm/libfm.conf
if [ ! -e "$libfm" ] && command -v pcmanfm >/dev/null 2>&1 && mkdir -p "${libfm%/*}"; then
    printf '[ui]\nshow_thumbnail=0\n' > "$libfm"
fi
if [ "$light" = yes ]; then
    # Keep the background and all input preferences in the user's account.
    settings="$config/jwm/xsettingsd.conf"
    if [ ! -e "$settings" ]; then
        mkdir -p "$config/jwm"
        (set -C; printf '%s\n' 'Net/ThemeName "Adwaita"' 'Net/IconThemeName "mate"' \
            'Gtk/FontName "DejaVu Sans 10"' 'Gtk/CursorThemeName "Adwaita"' > "$settings")
    fi
    start xsettingsd -c "$settings"
    jwm-settings restore
    start /usr/lib/xfce4/xfce-polkit
    start xfce4-power-manager
    desktop="$config/pcmanfm/default/desktop-items-0.conf"
    if [ ! -e "$desktop" ] && [ ! -L "$desktop" ]; then
        mkdir -p "${desktop%/*}"
        (set -C; cat > "$desktop" <<'DESKTOP'
[*]
wallpaper_mode=color
desktop_bg=#2b5b7b
desktop_fg=#ffffff
desktop_shadow=#000000
desktop_font=DejaVu Sans 10
show_wm_menu=0
sort=mtime;ascending;
show_documents=1
show_trash=1
show_mounts=1
DESKTOP
        )
    fi
    start pcmanfm --desktop
    exit 0
fi
# Theme, icons and font for GTK programs, set once for an account that has no
# appearance settings yet. Settings > Appearance changes them afterwards.
if [ ! -e "$config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" ]; then
    xfconf-query -c xsettings -p /Net/ThemeName -n -t string -s Adwaita
    xfconf-query -c xsettings -p /Net/IconThemeName -n -t string -s mate
    xfconf-query -c xsettings -p /Gtk/FontName -n -t string -s 'DejaVu Sans 10'
fi
# xfsettingsd otherwise clones XFCE application shortcuts, including calls to
# absent xfdesktop/Thunar. Must be set before xfsettingsd starts.
if ! xfconf-query -c xfce4-keyboard-shortcuts -l 2>/dev/null | grep -q '^/commands/custom/'; then
    xfconf-query -c xfce4-keyboard-shortcuts -p /commands/custom/override -n -t bool -s true
fi
# Applies appearance, display, mouse and keyboard settings, as in Openbox Lite.
start xfsettingsd
# VirtualBox can change the monitor EDID when the host window changes.
# xfsettingsd then ignores Default even on the same connector. Read only
# the confirmed single-screen settings. Never substitute another output.
restore_virtual_display() {
    layout=$(xrandr --current --verbose) || return
    output=$(printf '%s\n' "$layout" | awk '$2=="connected" {name=$1; n++} END {if(n==1) print name}')
    case "$output" in ''|*[!A-Za-z0-9_.-]*) return;; esac
    saved=$(xfconf-query -c displays -lv) || return
    values=$(printf '%s\n' "$saved" | awk -v prefix="/Default/$output/" '
        $1=="/ActiveProfile" && $2!="Default" {skip=1}
        /^\/Temp\// {skip=1}
        $1~/^\/Default\/[A-Za-z0-9_.-]+\/Active$/ && $2=="true" {active++}
        index($1,prefix)==1 {v[substr($1,length(prefix)+1)]=$2}
        END {
            if(skip || active!=1 || v["Active"]!="true" ||
               v["Resolution"]!~/^[0-9]+x[0-9]+$/ || v["RefreshRate"]!~/^[0-9]+([.][0-9]+)?$/ ||
               v["Scale"]!~/^[0-9]+([.][0-9]+)?$/ || v["Scale"]+0<0.25 || v["Scale"]+0>4 ||
               v["Rotation"]+0 || v["Reflection"]+0) exit 1
            print v["Resolution"],v["RefreshRate"],v["Scale"]
        }') || return
    # Only the three validated numeric fields are split here.
    # shellcheck disable=SC2086
    set -- $values
    [ "$#" = 3 ] || return
    printf '%s\n' "$layout" | awk -v name="$output" -v mode="$1" -v scale="$3" '
        /^[^[:space:]]/ {selected=($1==name)}
        selected && $1==mode {available=1; if (/\*current/) current=1}
        selected && $1=="Transform:" {x=$2; getline; y=$2}
        END {exit !(available && !(current && x+0==scale+0 && y+0==scale+0))}' || return
    # Applying a smaller framebuffer and a larger mode together can fail
    # to configure the CRTC. Establish the physical mode before the transform.
    xrandr --output "$output" --mode "$1" --rate "$2" --scale 1x1 || return
    case $3 in 1|1.000000) ;; *) xrandr --output "$output" --scale "$3"x"$3";; esac
    if command -v alpine-desktop-wallpaper >/dev/null 2>&1; then alpine-desktop-wallpaper; fi
}
if [ "$(cat /sys/class/dmi/id/product_name 2>/dev/null)" = VirtualBox ]; then
    # Let xfsettingsd try first. This check exits after login.
    (sleep 2; restore_virtual_display) &
fi
# End of VirtualBox fallback
# The password prompt and the network icon, as their packages' own autostart
# entries start them in other desktops.
packaged() {
    command=$(sed -n 's/^Exec=//p' "/etc/xdg/autostart/$1.desktop" 2>/dev/null | head -n 1)
    # shellcheck disable=SC2086
    if [ -n "$command" ]; then start $command; fi
}
packaged xfce-polkit
packaged nm-applet
start xfce4-power-manager
