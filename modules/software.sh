#!/bin/sh
# Installs "Software and updates", a graphical front-end to Alpine's apk, for
# every desktop. It adds one program, one root-only helper and one menu
# entry. No polkit rule is added: the helper runs through pkexec's standard
# action, which asks for an administrator password every time.
set -u
export LC_ALL=C
SELF=$(readlink -f "$0"); DIR=${SELF%/*}
PROGRAM=/usr/local/bin/alpine-desktop-software
HELPER=/usr/local/libexec/alpine-desktop-software-helper
ENTRY=/usr/share/applications/alpine-desktop-software.desktop
say() { printf '%s: %s\n' "$1" "$2"; }
defer() { say UNVERIFIED "$*; existing file retained"; exit 42; }
entry_content() {
    echo '[Desktop Entry]'
    echo 'Type=Application'
    echo 'Name=Software and updates'
    echo 'Comment=Install, remove and update software with Alpine apk'
    echo "Exec=$PROGRAM"
    echo 'Icon=system-software-install'
    echo 'Terminal=false'
    # "System" alone: LXQt keeps anything also marked PackageManager out of its
    # System Tools menu, so the entry appeared under Other.
    echo 'Categories=System;'
}
install_own() {
    # install_own TARGET MODE SOURCE: SOURCE is a file or a function printing
    # the content. Replaces only a file this project installed earlier and
    # whose recorded hash still matches; anything else is left alone.
    target=$1; record=$1.alpine-desktop-sha256; new=$1.alpine-desktop-new
    if [ -L "${target%/*}" ] || [ -L "$target" ] || [ -L "$record" ] || [ -L "$new" ]; then
        defer "symlinked $target"
    fi
    # Setup runs with a private file-creation mask. A folder created here must
    # still be readable by ordinary users, or they cannot reach the program.
    (umask 022; mkdir -p "${target%/*}") || return 1
    if [ -f "$3" ]; then (umask 077; cat "$3" > "$new") || return 1
    else (umask 077; "$3" > "$new") || return 1; fi
    if [ -f "$target" ] && cmp -s "$target" "$new"; then
        rm -f "$new"
    else
        if [ -e "$target" ]; then
            if [ ! -f "$target" ] || [ ! -f "$record" ] ||
                [ "$(sha256sum < "$target")" != "$(cat "$record")" ]; then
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
present() {
    bad=0
    for path in "$PROGRAM" "$HELPER" "$ENTRY"; do
        if [ -f "$path" ] && [ ! -L "$path" ]; then say PASS "installed $path"
        else say FAIL "missing $path"; bad=1; fi
    done
    if [ -f "$HELPER" ] && [ "$(stat -c '%u:%a' "$HELPER" 2>/dev/null)" != 0:755 ]; then
        say FAIL "$HELPER must be owned by root and not writable by others"; bad=1
    fi
    # Regression: the folder was once created 0700, so no user could run the helper.
    for path in "${PROGRAM%/*}" "${HELPER%/*}" "${ENTRY%/*}"; do
        case $(stat -c '%a' "$path" 2>/dev/null) in
            755|775) ;;
            *) say FAIL "$path is not readable by ordinary users"; bad=1;;
        esac
    done
    for package in python3 python3-tkinter polkit font-wqy-zenhei; do
        if apk info -e "$package" >/dev/null 2>&1; then say PASS "package $package"
        else say FAIL "package $package missing"; bad=1; fi
    done
    return "$bad"
}
configure() {
    [ "$(id -u)" = 0 ] || { say FAIL 'run as root'; return 1; }
    case $(cat /etc/alpine-release 2>/dev/null) in 3.24.*) ;; *) defer 'requires Alpine v3.24';; esac
    # nano: a simple text editor on every desktop.
    # It is a convenience, so "verify" does not fail without it.
    # Shared Chinese glyph fallback. Keep each desktop's default font.
    for package in python3 python3-tkinter polkit font-wqy-zenhei nano; do
        if ! apk info -e "$package" >/dev/null 2>&1; then
            timeout 300 apk add "$package" || { say FAIL "could not install $package; correct repository access and rerun"; return 1; }
        fi
    done
    install_own "$PROGRAM" 755 "$DIR/software.py" || return 1
    install_own "$HELPER" 755 "$DIR/software-helper.sh" || return 1
    install_own "$ENTRY" 644 entry_content || return 1
    say PASS 'Software and updates installed; changes always ask for an administrator password'
    say UNVERIFIED 'installing, removing and updating need an observed test in a real session'
}
# Dispatch
case ${1:-inspect} in
    inspect) present || :; say UNVERIFIED 'presence is not proof that installing or updating works';;
    configure) configure;;
    verify) present;;
    *) echo 'Usage: sh software.sh inspect|configure|verify' >&2; exit 2;;
esac
