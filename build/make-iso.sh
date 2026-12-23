#!/bin/sh
# Build an installation ISO from this checkout with Alpine's own mkimage.
#
#   sh build/make-iso.sh [OUTPUT_FOLDER]
#
# Run as an ordinary user on Alpine 3.24 x86_64 (a machine, VM or container).
# On 32-bit x86 Alpine it builds the 32-bit ISO, which offers LXQt and JWM Ultralight.
# The ISO is labeled UNOFFICIAL and signed with your own key: a new one is
# made in OUTPUT_FOLDER/keys unless SIGNING_KEY and SIGNING_PUBKEY name an
# existing passwordless minisign key pair. Packages come from Alpine's
# repositories at build time. Set MKIMAGE_SCRIPTS to a folder that already
# holds Alpine's mkimage scripts (in scripts/) to skip their download.
set -eu

fail() { echo "make-iso: $*" >&2; exit 1; }

case ${1-} in -*) echo 'usage: sh build/make-iso.sh [OUTPUT_FOLDER]' >&2; exit 2;; esac
[ "$#" -le 1 ] || { echo 'usage: sh build/make-iso.sh [OUTPUT_FOLDER]' >&2; exit 2; }

root=$(cd "$(dirname "$0")/.." && pwd)
[ "$(id -u)" != 0 ] || fail 'run as an ordinary user, not root'
case $(cat /etc/alpine-release 2>/dev/null) in
    3.24.[0-9]*) ;;
    *) fail 'this needs Alpine Linux 3.24';;
esac
version=$(cat /etc/alpine-release)
arch=$(apk --print-arch)
case $arch in x86_64|x86) ;; *) fail 'this needs an x86_64 or x86 machine';; esac

packages='abuild alpine-conf fakeroot syslinux xorriso squashfs-tools mtools grub grub-efi python3 minisign openssl'
missing=
for tool in python3 minisign openssl fakeroot xorriso mksquashfs mformat grub-mkimage; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
done
[ -f /usr/share/abuild/functions.sh ] || missing="$missing abuild"
[ -z "$missing" ] || fail "missing:$missing. As root: apk add $packages"

out=${1:-iso-out}
[ ! -e "$out" ] || fail "$out already exists; name a new folder"
mkdir -p "$out"
out=$(cd "$out" && pwd)
work=$out/work
input=$work/input
keys=$out/keys
mkdir -p "$input" "$work/tmp"
(umask 077; mkdir "$keys")

# 1. The key that signs the setup files. The installer on this ISO trusts it.
if [ -n "${SIGNING_KEY-}" ]; then
    if [ ! -f "$SIGNING_KEY" ] || [ ! -f "${SIGNING_PUBKEY-}" ]; then
        fail 'SIGNING_KEY and SIGNING_PUBKEY must both name existing files'
    fi
    secret=$SIGNING_KEY
    public=$SIGNING_PUBKEY
else
    secret=$keys/release.key
    public=$keys/release.pub
    (umask 077; minisign -G -W -s "$secret" -p "$public" >/dev/null)
fi

# 2. Pack the setup files, sign them, and check the result.
release=unofficial-$(date -u +%Y%m%d%H%M)
(cd "$root" && python3 -m build.release make --source "$root" --output "$input/distribution" \
    --release "$release" --identity UNOFFICIAL --architecture "$arch" --public-key "$public" --secret-key "$secret") ||
    fail 'the setup files could not be signed and checked'
for name in desktop-media.sh recon.py install-local.py README.txt; do
    cp "$root/iso/$name" "$input/distribution/$name"
done
for name in desktop-media.sh recon.py installer.py live-start.sh genapkovl-desktop.sh; do
    cp "$root/iso/$name" "$input/$name"
done
chmod 755 "$input/genapkovl-desktop.sh"

# 3. Alpine's mkimage scripts, checked against their pinned hashes.
if [ -n "${MKIMAGE_SCRIPTS-}" ]; then
    mkdir "$input/upstream"
    cp -R "$MKIMAGE_SCRIPTS/scripts" "$input/upstream/scripts"
fi
(cd "$root" && python3 -m build.upstream fetch "$input/upstream") || fail "Alpine's mkimage scripts are not available"
scripts=$input/upstream/scripts
cp "$root/iso/mkimg.desktop.sh" "$scripts/mkimg.desktop.sh"
chmod 755 "$scripts"/*.sh

# 4. The key Alpine's tools use to sign the package index on the medium.
export PACKAGER_PRIVKEY="$keys/alpine-desktop-build.rsa"
export PACKAGER_PUBKEY="$PACKAGER_PRIVKEY.pub"
(umask 077; openssl genrsa -out "$PACKAGER_PRIVKEY" 2048 2>/dev/null)
openssl rsa -in "$PACKAGER_PRIVKEY" -pubout -out "$PACKAGER_PUBKEY" 2>/dev/null

# 5. Alpine's mkimage does all the image work.
export DESKTOP_INPUT="$input"
export DESKTOP_IDENTITY=UNOFFICIAL
DESKTOP_VERSION=$(sed -n "s/^VERSION = '\([0-9.]*\)'  # PROJECT_VERSION\$/\1/p" "$input/distribution/bootstrap.py")
[ -n "$DESKTOP_VERSION" ] || fail 'the setup files carry no project version'
export DESKTOP_VERSION
export TMPDIR="$work/tmp"
SOURCE_DATE_EPOCH=$(date +%s)
export SOURCE_DATE_EPOCH
cd "$input"
sh "$scripts/mkimage.sh" --tag "$version" --arch "$arch" --profile desktop \
    --outdir "$out" --workdir "$work/mkimage" --checksum \
    --repository https://dl-cdn.alpinelinux.org/alpine/v3.24/main \
    --repository https://dl-cdn.alpinelinux.org/alpine/v3.24/community

iso=
for file in "$out"/alpine-desktop-UNOFFICIAL-*.iso; do
    [ -f "$file" ] && iso=$file
done
[ -n "$iso" ] || fail 'mkimage finished without an ISO'
echo
echo "ISO:     $iso"
echo "SHA-256: $(sha256sum "$iso" | cut -d' ' -f1)"
echo "Keys:    $keys (keep release.key private; delete it if you will not sign again)"
