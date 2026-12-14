#!/bin/sh
# Alpine-native swap completion. Never creates or changes disk swap.
set -u
export LC_ALL=C
CONF=/etc/conf.d/zram-init
PRISTINE=29b6985d86467a7694ef863bdb259da892514ef3b789569f57d4b77b88a4a09d
defer() { echo "UNVERIFIED: $*; existing configuration preserved" >&2; exit 42; }
fail() { echo "FAIL: $*" >&2; exit 1; }
tier() {
    # Zram as large as the installed RAM, never more than 8 GiB, on every
    # machine. The kernel reports a little less
    # than the installed amount, so round up to the next 512 MiB: that gives
    # exactly 2048 and 4096 on 2 GiB and 4 GiB machines.
    memory=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
    case $memory in ''|*[!0-9]*) defer 'cannot determine RAM';; esac
    [ "$memory" -gt 0 ] || defer 'cannot determine RAM'
    steps=$(( (memory + 524287) / 524288 ))  # whole 512 MiB steps, rounded up
    size=$((steps * 512))
    [ "$size" -le 8192 ] || size=8192
}
desired() {
    cat <<EOF
# Alpine Desktop Setup: one native swap device; no filesystem mounts.
load_on_start=yes
unload_on_stop=no
num_devices=1
type0=swap
size0=$size
algo0=lz4
flag0=16383
labl0=desktop_zram
args0=-k
EOF
}
configuration() {
    config_state=absent
    if [ -e "$CONF" ] || [ -L "$CONF" ]; then
        if [ ! -f "$CONF" ] || [ -L "$CONF" ]; then
            defer 'nonregular zram configuration'
        fi
        if desired | cmp -s - "$CONF"; then config_state=managed
        elif [ "$(sha256sum "$CONF" | awk '{print $1}')" = "$PRISTINE" ]; then config_state=pristine
        elif resized; then config_state=resized
        else defer 'custom or unaudited zram configuration'; fi
    fi
}
resized() {
    # The project's own file, written when this computer had a different amount
    # of RAM: identical apart from the size line, and a size tier() can produce.
    # Anything else that differs is somebody's own configuration.
    old=$(sed -n 's/^size0=\([0-9][0-9]*\)$/\1/p' "$CONF")
    case $old in ''|0*|*[!0-9]*) return 1;; esac
    [ "$old" -le 8192 ] && [ $((old % 512)) = 0 ] || return 1
    wanted=$size; size=$old
    desired | cmp -s - "$CONF"; same=$?
    size=$wanted
    return "$same"
}
pending_restart() {
    # The running device is the project's own, sized for the earlier amount of
    # RAM. It is never reset here; the configured size applies at the next start.
    current=$(cat /sys/block/zram0/disksize 2>/dev/null) || return 1
    case $current in ''|0*|*[!0-9]*) return 1;; esac
    [ "$current" -le 8589934592 ] && [ $((current % 536870912)) = 0 ] || return 1
    wanted=$size; size=$((current / 1048576))
    runtime; same=$?
    size=$wanted
    return "$same"
}
later() {
    echo "PASS: memory compression (zram) is set to $size MiB for the installed RAM; the new size takes effect at the next start"
}
inactive() {
    for block in /sys/block/zram*; do
        [ -e "$block" ] || continue
        [ "$(cat "$block/disksize")" = 0 ] || defer 'existing initialized zram; no reset or swapoff permitted'
    done
}
block_device() { [ -b "$1" ]; }
disk_policy() {
    disk_bytes=0
    awk '!/^[[:space:]]*#/ && $3=="swap" {
        n=split($4,options,",")
        for(i=1;i<=n;i++) {
            if(options[i] ~ /^pri=[0-9]+$/) {
                split(options[i],priority,"="); if(priority[2]>=16383) bad=1
            } else if(options[i]!="defaults" && options[i]!="sw" && options[i]!="discard") bad=1
        }
    } END {exit bad}' /etc/fstab || defer 'custom or conflicting persistent swap policy'
    # Persistent but inactive entries are not a legitimate no-swap baseline.
    entries=$(awk '!/^#/ && $3=="swap" {print $1}' /etc/fstab) || return 1
    for entry in $entries; do
        case $entry in UUID=*|LABEL=*) device=$(findfs "$entry" 2>/dev/null) || defer 'unresolved persistent swap';;
            /dev/*) device=$(readlink -f "$entry") || defer 'unresolved swap path';;
            *) defer 'swapfile or unsupported persistent swap layout';;
        esac
        awk -v dev="$device" 'NR>1 && $1==dev {found=1} END {exit !found}' /proc/swaps || defer 'persistent swap is inactive'
    done
    disks=$(awk 'NR>1 && $1 !~ /^\/dev\/zram[0-9]+$/ {print $1}' /proc/swaps) || return 1
    for device in $disks; do
        block_device "$device" || defer 'active swapfile or unknown device'
        found=no
        for entry in $entries; do
            case $entry in UUID=*|LABEL=*) resolved=$(findfs "$entry" 2>/dev/null) || return 1;;
                *) resolved=$(readlink -f "$entry") || return 1;; esac
            [ "$resolved" != "$device" ] || found=yes
        done
        [ "$found" = yes ] || defer 'active disk swap without matching persistence'
        priority=$(awk -v dev="$device" '$1==dev {print $5}' /proc/swaps)
        [ "$priority" -lt 16383 ] || defer 'disk swap priority conflicts with zram'
        capacity=$(awk -v dev="$device" '$1==dev {printf "%.0f", $3*1024}' /proc/swaps)
        disk_bytes=$((disk_bytes + capacity))
    done
}
platform() {
    case $(cat /etc/alpine-release 2>/dev/null) in 3.24.*) ;; *) defer 'requires Alpine v3.24';; esac
    case $(apk --print-arch) in x86_64|x86) ;; *) defer 'requires x86_64 or x86';; esac
    awk '!/^#/ && NF && $0 !~ /^https:\/\/[^ ]+\/v3\.24\/(main|community)\/?$/ {bad=1} END {exit bad}' /etc/apk/repositories || defer 'unsupported repositories'
}
custom_policy() {
    # Do not source or log arbitrary custom policy or encryption configuration.
    for path in /etc/sysctl.conf /etc/sysctl.d/*.conf; do
        [ -f "$path" ] || continue
        if grep -Eq '^[[:space:]]*vm\.(swappiness|page-cluster|overcommit_|min_free_kbytes)' "$path"; then defer 'custom memory tuning'; fi
    done
    for path in /etc/conf.d/zram /etc/systemd/zram-generator.conf /etc/default/zramswap; do
        if [ -e "$path" ] || [ -L "$path" ]; then
            defer 'alternate swap manager configuration'
        fi
    done
    if grep -Eq '^[^#]*zram' /etc/fstab; then defer 'custom zram persistence'; fi
    if [ -f /etc/conf.d/swap ] && grep -Eq '^[[:space:]]*[^#[:space:]]' /etc/conf.d/swap; then
        defer 'custom native swap service policy'
    fi
}
lz4_available() {
    tr '[]' '  ' < /sys/block/zram0/comp_algorithm | grep -qw lz4
}
runtime() {
    [ -r /sys/block/zram0/disksize ] || return 1
    [ "$(cat /sys/block/zram0/disksize)" = "$((size * 1048576))" ] || return 1
    grep -q '\[lz4\]' /sys/block/zram0/comp_algorithm || return 1
    awk 'NR>1 && $1=="/dev/zram0" && $5==16383 {found=1} END {exit !found}' /proc/swaps || return 1
    for block in /sys/block/zram*; do
        [ "$block" = /sys/block/zram0 ] || [ "$(cat "$block/disksize")" = 0 ] || return 1
    done
    ! grep -Eq '^/dev/zram' /proc/mounts
}
verify() {
    platform; tier; configuration; custom_policy; disk_policy || return 1
    [ "$config_state" != resized ] || defer 'zram is sized for a different amount of RAM; run setup again, then restart'
    [ "$config_state" = managed ] || defer 'native configuration not project-managed'
    runtime || { echo 'FAIL: runtime zram size, LZ4, activation or exclusivity mismatch' >&2; return 1; }
    rc-service zram-init status >/dev/null 2>&1 || return 1
    [ -L /etc/runlevels/boot/zram-init ] && [ -x /etc/init.d/zram-init ] || return 1
    [ "$(readlink -f /etc/runlevels/boot/zram-init)" = /etc/init.d/zram-init ] || return 1
    mode=ZRAM_ONLY; disk_status=N/A; priority_status=N/A; target=false
    if [ "$disk_bytes" -gt 0 ]; then mode=HYBRID; disk_status=PASS; priority_status=PASS; fi
    [ "$disk_bytes" -ne 4294967296 ] || target=true
    printf '{"configuration_mode":"%s","zram_status":"PASS","disk_swap_status":"%s","disk_swap_capacity_bytes":%s,"disk_swap_target_met":%s,"swap_priority_status":"%s","reboot_persistence":"UNVERIFIED","pressure_test":"UNVERIFIED","safe_configuration":"PASS","boot_registration":"PASS","zram_logical_capacity_bytes":%s}\n' "$mode" "$disk_status" "$disk_bytes" "$target" "$priority_status" "$((size * 1048576))"
}
inspect() {
    echo 'Inspection only; no services or swap changed.'
    cat /etc/alpine-release /proc/meminfo /proc/swaps /etc/fstab || return 1
    command -v swapon >/dev/null && swapon --show 2>&1
    rc-update show
    df -T
    for block in /sys/block/zram*; do
        [ -e "$block" ] || continue
        for field in disksize comp_algorithm mm_stat; do echo "$block/$field"; cat "$block/$field"; done
    done
    for path in "$CONF" /etc/conf.d/swap /etc/conf.d/dmcrypt /etc/crypttab; do
        if [ -f "$path" ] && [ ! -L "$path" ]; then sha256sum "$path"; fi
    done
    echo 'UNVERIFIED: encryption protection, reboot and workload require separate evidence'
}
configure() {
    [ "$(id -u)" = 0 ] || defer 'system memory configuration requires root'
    platform; tier; custom_policy; disk_policy || fail 'disk inventory failed'
    configuration
    mkdir /run/alpine-desktop-memory.lock 2>/dev/null || defer 'configuration lock exists; check for live operator before local recovery'
    temporary=''
    trap '[ -z "$temporary" ] || rm -f -- "$temporary"; rmdir /run/alpine-desktop-memory.lock' EXIT
    trap 'exit 1' HUP INT TERM
    if [ "$config_state" = managed ] && runtime; then verify; return $?; fi
    # RAM was added or removed since the project wrote its file: write the new
    # size and leave the running device alone (no reset or swapoff).
    if [ "$config_state" = managed ] && pending_restart; then later; return 0; fi
    if [ "$config_state" = resized ]; then
        temporary=$(mktemp /etc/conf.d/.desktop-memory.XXXXXX) || return 1
        if ! desired > "$temporary" || ! chmod 644 "$temporary"; then fail 'cannot prepare native configuration'; fi
        # Compare once more before replacing only the project's own earlier file.
        configuration
        [ "$config_state" = resized ] || defer 'zram configuration changed during configuration'
        mv "$temporary" "$CONF" || fail 'cannot publish native configuration'
        temporary=''
        later; return 0
    fi
    inactive
    if [ "$config_state" != managed ]; then
        rc-service zram-init status >/dev/null 2>&1 && defer 'preexisting zram service running'
        for link in /etc/runlevels/*/zram-init; do
            if [ -e "$link" ] || [ -L "$link" ]; then
                defer 'preexisting service registration'
            fi
        done
    fi
    if ! apk info -e zram-init zram-init-openrc >/dev/null 2>&1; then
        apk add zram-init zram-init-openrc || fail 'native package installation failed'
    fi
    configuration
    # Loading an unconfigured device does not allocate its logical capacity.
    modprobe zram num_devices=1 || fail 'kernel zram unavailable'
    inactive
    lz4_available || defer 'kernel LZ4 unavailable'
    if [ "$config_state" != managed ]; then
        temporary=$(mktemp /etc/conf.d/.desktop-memory.XXXXXX) || return 1
        if ! desired > "$temporary" || ! chmod 644 "$temporary"; then fail 'cannot prepare native configuration'; fi
        # Compare once more before replacing only the audited package default.
        configuration
        [ "$config_state" = pristine ] || defer 'native default changed during configuration'
        mv "$temporary" "$CONF" || fail 'cannot publish native configuration'
        temporary=''
    fi
    rc-update add zram-init boot || fail 'native boot registration failed'
    rc-service zram-init start || fail 'native service start failed'
    # Native start may hide device errors. Runtime checks are mandatory.
    verify || fail 'native runtime verification failed; do not reset active devices'
}

# Dispatch
case ${1:-inspect} in
    inspect) inspect;;
    configure) configure;;
    verify) verify;;
    *) echo 'Usage: sh modules/memory.sh inspect|configure|verify' >&2; exit 2;;
esac
