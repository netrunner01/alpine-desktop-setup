#!/bin/sh
# Openbox Lite: native package baseline, system-wide defaults and user integration.
set -u
SELF=$(readlink -f "$0"); DIR=${SELF%/*}
BROWSER=firefox.desktop
# The default this project set before 2026-11-20; still accepted as its own.
EARLIER_BROWSER=org.kde.falkon.desktop
defer() { echo "UNVERIFIED: $*; existing configuration retained"; exit 42; }
configure_power() {
    # setup-desktop disables acpid. The Xorg-only Openbox baseline does not.
    # Preserve locally changed handlers instead of silently taking ownership.
    for path in /etc/acpi /etc/init.d /etc/conf.d; do
        [ ! -L "$path" ] || defer 'symlinked power-service configuration'
    done
    changes=$(apk audit --backup --recursive /etc/acpi /etc/init.d /etc/conf.d) || return 1
    if printf '%s\n' "$changes" | grep -Eq '^[A-Z] etc/(acpi(/|$)|init.d/acpid$|conf.d/acpid$)'; then
        defer 'custom acpid configuration requires local review'
    fi
    if rc-service acpid status >/dev/null 2>&1; then
        rc-service acpid stop || return 1
    fi
    if rc-update show | grep -Eq '^[[:space:]]*acpid[[:space:]]'; then
        rc-update del acpid || return 1
    fi
}
preselect_content() {
    # Kept inline: every separately delivered file must be on bootstrap.py's
    # signed allowlist.
    echo '# Installed by Alpine Desktop Setup: preselect Openbox Lite at login.'
    echo '# A session the user picks in the greeter still takes precedence.'
    echo '[Seat:*]'
    echo 'user-session=openbox-lite'
}
update_content() {
    # Kept inline for the same reason as preselect_content.
    cat <<'UPDATE'
#!/bin/sh
# Installed by Alpine Desktop Setup. Runs Alpine's own signed package update;
# it never changes the release branch.
echo 'Updating this computer with Alpine apk (signed stable packages).'
echo 'You will be asked for the administrator (root) password.'
echo
if command -v pkexec >/dev/null 2>&1; then
    pkexec sh -c 'apk update && apk upgrade'
else
    su -c 'apk update && apk upgrade'
fi
code=$?
echo
if [ "$code" = 0 ]; then echo 'Update finished.'
else echo "Update did NOT finish (exit $code). Nothing was forced; read the messages above."; fi
printf 'Press Enter to close this window. '
read -r _
UPDATE
}
install_managed() {
    # install_managed TARGET MODE stock|own SOURCE
    # SOURCE is a file, or a function printing the content. It is not read
    # from a pipe: a refusal must end this script with 42, not a subshell.
    # Alpine's stock Openbox has no panel and a menu of programs that are not
    # installed, so a first login was a blank screen with no way to open a
    # terminal. This installs system-wide defaults but never replaces a file
    # someone edited: only an unmodified package file ("stock") or a file this
    # project installed earlier and whose recorded hash still matches.
    target=$1; record=$1.alpine-desktop-sha256; new=$1.alpine-desktop-new
    if [ -L "${target%/*}" ] || [ -L "$target" ] || [ -L "$record" ] || [ -L "$new" ]; then
        defer "symlinked $target"
    fi
    # The signed bootstrap uses umask 077. Newly created public desktop
    # directories must be traversable by the users who run these files.
    (umask 022; mkdir -p "${target%/*}") || return 1
    if [ -f "$4" ]; then (umask 077; cat "$4" > "$new") || return 1
    else (umask 077; "$4" > "$new") || return 1; fi
    if [ -f "$target" ] && cmp -s "$target" "$new"; then
        rm -f "$new"
    else
        if [ -e "$target" ]; then
            if [ ! -f "$target" ]; then rm -f "$new"; defer "unexpected $target"; fi
            if [ -f "$record" ] && [ "$(sha256sum < "$target")" = "$(cat "$record")" ]; then
                : # Installed by an earlier run and unchanged since.
            elif [ "$3" = stock ]; then
                changes=$(apk audit --backup --recursive "${target%/*}") || { rm -f "$new"; return 1; }
                if printf '%s\n' "$changes" | awk -v path="${target#/}" '$2 == path { found=1 } END { exit !found }'; then
                    rm -f "$new"; defer "custom $target"
                fi
                if [ ! -e "$target.alpine-original" ]; then
                    cp -p "$target" "$target.alpine-original" || { rm -f "$new"; return 1; }
                fi
            else
                rm -f "$new"; defer "custom $target"
            fi
        fi
        chmod "$2" "$new" || return 1
        mv "$new" "$target" || return 1
    fi
    # Write the record only when it changes, so a repeat run touches nothing.
    sum=$(sha256sum < "$target") || return 1
    if [ ! -f "$record" ] || [ "$(cat "$record")" != "$sum" ]; then
        (umask 022; echo "$sum" > "$record") || return 1
    fi
}
baseline() {
    # Alpine has no setup-desktop profile for Openbox. These are the native
    # packages and services the test machines were built with.
    if apk info -e openbox >/dev/null 2>&1 && apk info -e lightdm >/dev/null 2>&1 &&
        apk info -e xorg-server >/dev/null 2>&1; then
        return 0
    fi
    command -v setup-xorg-base >/dev/null 2>&1 || { echo 'FAIL: Alpine setup-xorg-base is unavailable'; return 1; }
    timeout 1800 setup-xorg-base openbox tint2 pcmanfm lxterminal lightdm lightdm-gtk-greeter elogind dbus dbus-x11 polkit-elogind polkit-gnome gvfs udisks2 xfce4-power-manager adwaita-icon-theme font-dejavu ||
        { echo 'FAIL: native Xorg/Openbox baseline installation incomplete; correct repository access and rerun'; return 1; }
    for service in dbus elogind lightdm; do
        rc-update add "$service" || return 1
    done
    echo 'PASS: native Xorg, Openbox and LightDM baseline installed and enabled'
}
configure_system() {
    [ "$(id -u)" = 0 ] || return 1
    case $(cat /etc/alpine-release) in 3.24.*) ;; *) defer 'requires Alpine v3.24';; esac
    awk '!/^[[:space:]]*(#|$)/ { if ($0 !~ /^https:\/\/[^[:space:]]+\/v3\.24\/(main|community)\/?$/) bad=1; n++ } END {exit bad || !n}' /etc/apk/repositories || defer 'requires signed stable repository configuration'
    session=/usr/share/xsessions/openbox-lite.desktop
    if [ -e "$session" ] || [ -L "$session" ]; then
        if [ -L "$session" ] || ! cmp -s "$session" "$DIR/openbox-lite.desktop"; then
            defer 'custom Openbox Lite login entry'
        fi
    fi
    # Without this the greeter preselects Alpine's plain Openbox entry, which
    # does not start the session through dbus-run-session.
    preselect=/etc/lightdm/lightdm.conf.d/50-openbox-lite.conf
    if [ -L /etc/lightdm ] || [ -L /etc/lightdm/lightdm.conf.d ] || [ -L "$preselect" ]; then
        defer 'symlinked LightDM configuration'
    fi
    if [ -e "$preselect" ] && ! preselect_content | cmp -s - "$preselect"; then
        defer 'custom LightDM default-session file'
    fi
    # GTK's built-in default is not a selectable theme in xfce4-appearance-settings.
    # Supply one small native theme without changing the user's selected style.
    baseline || return 1
    for package in openbox tint2 pcmanfm firefox lxterminal xfce4-settings obconf-qt polkit-gnome xfce4-power-manager adwaita-icon-theme paper-gtk-theme font-dejavu dbus-x11 py3-xdg xsetroot xset; do
        if ! apk info -e "$package" >/dev/null 2>&1; then
            timeout 300 apk add "$package" || return 1
        fi
    done
    configure_power || return 1
    # The menu file names this program, so it goes in first.
    install_managed /usr/local/bin/alpine-desktop-appmenu 755 own "$DIR/openbox-appmenu.py" || return 1
    install_managed /etc/xdg/openbox/menu.xml 644 stock "$DIR/openbox-menu.xml" || return 1
    install_managed /etc/xdg/openbox/autostart 644 stock "$DIR/openbox-autostart.sh" || return 1
    install_managed /usr/local/bin/alpine-desktop-update 755 own update_content || return 1
    if [ ! -e "$session" ]; then
        (umask 022; set -C; cat "$DIR/openbox-lite.desktop" > "$session") || return 1
    fi
    if [ ! -d /etc/lightdm ]; then
        echo 'UNVERIFIED: LightDM is not installed; Openbox Lite is not preselected at login'
    elif [ ! -e "$preselect" ]; then
        mkdir -p /etc/lightdm/lightdm.conf.d || return 1
        (umask 022; set -C; preselect_content > "$preselect") || return 1
    fi
    echo 'PASS: system-wide Openbox menu and panel startup installed for every user'
    echo 'PASS: Openbox Lite login entry ready and preselected for users with no saved choice'
}
configure_user() {
    [ "$(id -u)" != 0 ] || { echo 'FAIL: run user integration as the desktop user'; return 1; }
    config=${XDG_CONFIG_HOME:-$HOME/.config}
    if [ -L "$config" ] || [ -L "$config/openbox" ]; then
        defer 'symlinked Openbox configuration'
    fi
    [ -f "/usr/share/applications/$BROWSER" ] || defer 'packaged Firefox desktop entry missing'
    for manager in xsettingsd gnome-settings-daemon mate-settings-daemon lxsession; do
        if pgrep -u "$(id -u)" -x "(.*/)?$manager" >/dev/null 2>&1; then defer 'another settings manager is running'; fi
    done
    # The menu and panel startup are system-wide defaults installed by root.
    # No per-user copies are made: a user's own files simply take precedence.
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        current=$(xdg-mime query default "$mime") || defer 'cannot query browser association'
        case $current in ''|"$BROWSER"|"$EARLIER_BROWSER") ;; *) defer "custom browser association for $mime";; esac
    done
    # xfsettingsd otherwise clones XFCE application shortcuts, including calls to
    # absent xfdesktop/Thunar. Keep window-manager bindings owned by Openbox.
    # Never erase existing shortcuts, including defaults cloned by an older run.
    shortcuts=$(xfconf-query -c xfce4-keyboard-shortcuts -l) || return 1
    if printf '%s\n' "$shortcuts" | grep '^/commands/custom/' | grep -qv '^/commands/custom/override$'; then
        defer 'existing XFCE application shortcuts require local review'
    fi
    if printf '%s\n' "$shortcuts" | grep -qx '/commands/custom/override'; then
        [ "$(xfconf-query -c xfce4-keyboard-shortcuts -p /commands/custom/override)" = true ] ||
            defer 'existing XFCE shortcut policy requires local review'
    else
        xfconf-query -c xfce4-keyboard-shortcuts -p /commands/custom/override -n -t bool -s true || return 1
    fi
    for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do
        xdg-mime default "$BROWSER" "$mime" || return 1
    done
    xdg-settings set default-web-browser "$BROWSER" || return 1
    echo 'PASS: Firefox associations and shortcut policy configured (also applied automatically at login)'
    echo 'UNVERIFIED: fresh login and functional graphical tests required'
}
# Dispatch. modules/jwm.sh reads the functions above and skips this part.
[ "${OPENBOX_FUNCTIONS_ONLY-}" = 1 ] || case ${1:-inspect} in
    system) configure_system;;
    configure) configure_user;;
    inspect) for mime in text/html application/xhtml+xml x-scheme-handler/http x-scheme-handler/https; do xdg-mime query default "$mime"; done;;
    *) echo 'Usage: openbox.sh inspect|configure' >&2; exit 2;;
esac
