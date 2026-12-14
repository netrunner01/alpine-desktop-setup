# Additive native mkimage profile. No installer commands run here.
profile_desktop() {
    profile_standard
    # SOURCE_DATE_EPOCH fixes volume dates but otherwise retains staging mtimes.
    # Use native xorrisofs metadata handling; signed file bytes are unchanged.
    iso_opts="$iso_opts --set_all_file_dates $(date -u -d "@${SOURCE_DATE_EPOCH:?Build epoch required}" +%Y%m%d%H%M%S00)"
    # TEST_ONLY is the project's own test build, UNOFFICIAL is anyone else's,
    # and PRODUCTION is a published release, which carries no label.
    case ${DESKTOP_IDENTITY:=TEST_ONLY} in
        TEST_ONLY|UNOFFICIAL)
            title="Alpine Desktop Setup $DESKTOP_IDENTITY"
            desc="Native Alpine installer with authenticated desktop delivery; not production."
            image_name="alpine-desktop-$DESKTOP_IDENTITY"
            # Also the disc's volume label ("alpine-desktop-test ...") and the
            # live system's name.
            profile_abbrev="desktop-test"
            hostname="alpine-desktop-test"
            ;;
        PRODUCTION)
            title="Alpine Desktop Setup"
            desc="Native Alpine installer with authenticated desktop delivery."
            image_name="alpine-desktop"
            profile_abbrev="desktop"
            hostname="alpine-desktop"
            ;;
        *) echo 'DESKTOP_IDENTITY must be TEST_ONLY, UNOFFICIAL or PRODUCTION' >&2; return 1;;
    esac
    # The project's own version, read by the build from the signed entry file.
    # File name: alpine-desktop[-LABEL]-<Alpine release>-v<version>-<architecture>.iso
    # mkimage sets ARCH to the one it is building. Alpine calls 32-bit "x86";
    # the file name says x86_32 so it cannot be mistaken for x86_64.
    case ${ARCH:-x86_64} in x86) file_arch=x86_32;; *) file_arch=${ARCH:-x86_64};; esac
    case ${DESKTOP_VERSION-} in
        ''|*[!0-9.]*|.*|*.) echo 'DESKTOP_VERSION must be the project version, such as 2.0' >&2; return 1;;
    esac
    output_filename="$image_name-${RELEASE:?Alpine release tag required}-v$DESKTOP_VERSION-$file_arch.iso"
    arch="x86_64 x86"
    kernel_cmdline="$kernel_cmdline console=ttyS0,115200"
    syslinux_serial="0 115200"
    apks="$apks python3 minisign curl ca-certificates pciutils usbutils util-linux"
    # Graphical installation front-end on the live medium: an X server, the Tk
    # toolkit and a font. No desktop, browser or window manager is added.
    apks="$apks xorg-server xinit xf86-input-libinput eudev mesa-dri-gallium python3-tkinter font-dejavu setxkbmap xsetroot tzdata"
    apkovl="genapkovl-desktop.sh"
}

build_desktop_distribution() {
    mkdir -p "$DESTDIR/desktop"
    cp "$DESKTOP_INPUT/distribution/"* "$DESTDIR/desktop/"
}

section_desktop_distribution() {
    [ "$PROFILE" = desktop ] || return 0
    build_section desktop_distribution "$(sha256sum "$DESKTOP_INPUT/distribution/"* | checksum)"
}
