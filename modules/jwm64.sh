#!/bin/sh
# Sourced by jwm.sh for Alpine 3.24 x86 and x86_64.
jwm64_wifi() {
    printf '%s\n' '[General]' 'EnableNetworkConfiguration=true' '' '[Network]' 'NameResolvingService=resolvconf'
}
jwm64_wallpaper() {
    cat <<'WALL'
#!/bin/sh
[ "$#" = 1 ] && [ -f "$1" ] || exit 1
exec pcmanfm --set-wallpaper="$1" --wallpaper-mode=fit
WALL
}
jwm64_files() {
    install_managed /usr/local/libexec/jwm-wifi 700 own "$DIR/jwm64-wifi.py" || return 1
    install_managed /usr/local/libexec/jwm-interfaces.awk 644 own "$DIR/network-interfaces.awk" || return 1
    install_managed /etc/iwd/main.conf 644 stock jwm64_wifi || return 1
    install_managed /usr/local/bin/ul-volume 755 own "$DIR/jwm64-volume.py" || return 1
    install_managed /usr/local/bin/ul-network 755 own "$DIR/jwm64-network.py" || return 1
    install_managed /usr/local/bin/jwm-settings 755 own "$DIR/jwm64-settings.py" || return 1
    install_managed /usr/local/bin/alpine-desktop-appmenu 755 own "$DIR/openbox-appmenu.py" || return 1
    install_managed /usr/local/bin/alpine-desktop-update 755 own update_content || return 1
    install_managed /usr/local/libexec/alpine-desktop-jwm-autostart 755 own "$DIR/jwm-autostart.sh" || return 1
    install_managed /usr/local/bin/alpine-desktop-wallpaper 755 own jwm64_wallpaper || return 1
    install_managed /usr/share/file-manager/actions/alpine-desktop-wallpaper.desktop 644 own "$DIR/jwm-wallpaper-action.desktop" || return 1
    install_managed /usr/local/bin/xarchiver 755 own "$DIR/jwm-archiver.sh" || return 1
    install_managed /etc/xdg/menus/lxde-applications.menu 644 own "$DIR/jwm-applications.menu" || return 1
    install_managed /etc/system.jwmrc 644 stock "$DIR/jwm64.jwmrc" || return 1
}
jwm64_system() {
    # Preserve native wired DHCP. Do not take wireless away from an existing manager.
    transfer=no
    if [ -s /run/jwm-installer-wifi ] && [ -e /etc/runlevels/boot/wpa_supplicant ] &&
       [ ! -e /etc/runlevels/default/wpa_supplicant ] &&
       grep -Fxq '# Written by the Alpine Desktop Setup installer: one Wi-Fi network.' /etc/wpa_supplicant/wpa_supplicant.conf; then
        transfer=yes
    fi
    for service in networkmanager wpa_supplicant connman; do
        if [ -e "/etc/runlevels/default/$service" ] || [ -e "/etc/runlevels/boot/$service" ]; then
            if [ "$service" = wpa_supplicant ] && [ "$transfer" = yes ]; then continue; fi
            defer "existing $service network policy"
        fi
    done
    for package in jwm pcmanfm firefox lxterminal mousepad gpicview xarchiver zip unzip xdg-user-dirs \
        arandr xrefresh xterm xrandr xsetroot xset xinput setxkbmap xfce-polkit xfce4-power-manager adwaita-icon-theme \
        mate-icon-theme font-dejavu xdg-utils python3 python3-tkinter garcon \
        alsa-utils iwd iwd-openrc openresolv xsettingsd htop; do
        if ! apk info -e "$package" >/dev/null 2>&1; then
            timeout 300 apk add "$package" || return 1
        fi
    done
    configure_power || return 1
    jwm_page_lists || return 1
    jwm64_files || return 1
    if [ "$transfer" = no ]; then rc-update add iwd default || return 1; fi
}
