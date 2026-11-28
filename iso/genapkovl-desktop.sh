#!/bin/sh
set -eu
# The build input: an absolute folder holding the signed distribution.
case ${DESKTOP_INPUT-} in /*) ;; *) echo 'Expected verified build input' >&2; exit 1;; esac
[ -f "$DESKTOP_INPUT/distribution/release.minisig" ] || { echo 'Expected verified build input' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -r "$work"' EXIT
mkdir -p "$work/etc/apk" "$work/opt/alpine-desktop" "$work/usr/local/bin"
# Ask the native initramfs to retain its normal modloop/hwdrivers services.
# An overlay without this marker suppresses Alpine's default boot setup.
touch "$work/etc/.default_boot_services"
printf '%s\n' alpine-base python3 minisign curl ca-certificates pciutils usbutils util-linux \
    xorg-server xinit xf86-input-libinput eudev mesa-dri-gallium python3-tkinter font-dejavu setxkbmap xsetroot tzdata > "$work/etc/apk/world"
cp "$DESKTOP_INPUT/distribution/"* "$work/opt/alpine-desktop/"
cp "$DESKTOP_INPUT/desktop-media.sh" "$work/usr/local/bin/desktop-media"
cp "$DESKTOP_INPUT/recon.py" "$work/opt/alpine-desktop/recon.py"
chmod 755 "$work/usr/local/bin/desktop-media"
# Graphical installation front-end: started once when the live system is up.
# It only asks questions and then runs Alpine's own installer.
cp "$DESKTOP_INPUT/installer.py" "$work/usr/local/bin/alpine-desktop-installer"
cp "$DESKTOP_INPUT/live-start.sh" "$work/usr/local/bin/alpine-desktop-live"
chmod 755 "$work/usr/local/bin/alpine-desktop-installer" "$work/usr/local/bin/alpine-desktop-live"
mkdir -p "$work/etc/local.d" "$work/etc/runlevels/default"
# Alpine's installer copies /etc to the installed disk, where the live program
# does not exist; there this entry must do nothing.
printf '%s\n' '#!/bin/sh' '[ -x /usr/local/bin/alpine-desktop-live ] || exit 0' \
    'exec /usr/local/bin/alpine-desktop-live auto' > "$work/etc/local.d/alpine-desktop-installer.start"
chmod 755 "$work/etc/local.d/alpine-desktop-installer.start"
ln -s /etc/init.d/local "$work/etc/runlevels/default/local"
case ${DESKTOP_IDENTITY:-TEST_ONLY} in
    PRODUCTION) banner="Alpine Desktop Setup${DESKTOP_VERSION:+ $DESKTOP_VERSION}";;
    *) banner="Alpine Desktop Setup${DESKTOP_VERSION:+ $DESKTOP_VERSION} ${DESKTOP_IDENTITY:-TEST_ONLY} — not a production release.";;
esac
cat > "$work/etc/motd" <<EOF
$banner
The graphical installer is on Ctrl+Alt+F7 when this computer's graphics work.
To install from this text console instead, run: setup-alpine
Use Alpine's native setup-alpine deliberately; no disk is selected automatically.
desktop-media inspect           Read-only environment information.
desktop-media offline PROFILE inspect|configure|verify [INTERFACE]
desktop-media online PROFILE ACTION HTTPS_URL [INTERFACE]
After installation/reboot: mount this trusted medium read-only and follow desktop/README.txt.
EOF
tar --format=ustar --sort=name --mtime="@$SOURCE_DATE_EPOCH" --owner=0 --group=0 -C "$work" -cf - etc opt usr | gzip -n > "$1.apkovl.tar.gz"
