#!/bin/sh
# JWM Ultralight: installed as /usr/local/bin/xfce4-display-settings, in front
# of the packaged Display window. That window promises to restore the previous
# configuration when its "keep this?" question is refused or left unanswered,
# but it restores the saved configuration, and an account that never kept one
# has none: the new resolution simply stayed (seen in J4). While the window is
# open, this watches for exactly that case and puts back what the screen
# showed before. Nothing stays running afterwards, and the user's saved
# display settings are only read. Other desktops are passed on unchanged.
real=/usr/bin/xfce4-display-settings
if [ "${XDG_CURRENT_DESKTOP-}" != JWM ] || ! command -v xrandr >/dev/null 2>&1 ||
    ! command -v xfconf-query >/dev/null 2>&1; then
    exec "$real" "$@"
fi
state() {
    # One line per connected output: name mode rate x y rotation reflection.
    # The mode is "off" for an output that shows nothing, "unknown" if unreadable.
    xrandr --current 2>/dev/null | awk '
        function flush() { if (name != "") print name, (mode != "" ? mode : on ? "unknown" : "off"), rate, x, y, rotation, reflection; name = "" }
        /^[^ \t]+ connected/ {
            flush(); name = $1; mode = ""; rate = ""; x = 0; y = 0; rotation = "normal"; reflection = "normal"; on = 0
            for (i = 3; i <= NF && $i !~ /^\(/; i++) {
                if ($i ~ /^[0-9]+x[0-9]+\+[0-9]+\+[0-9]+$/) { split($i, g, "+"); x = g[2]; y = g[3]; on = 1 }
                else if ($i == "left" || $i == "right" || $i == "inverted") rotation = $i
                else if ($i == "X" && $(i + 1) == "and") reflection = "xy"
                else if ($i == "X" && $(i + 1) == "axis") reflection = "x"
                else if ($i == "Y" && $(i + 1) == "axis" && reflection != "xy") reflection = "y"
            }
            next
        }
        /^[^ \t]/ { flush(); next }
        name != "" && on && /\*/ {
            mode = $1
            for (i = 2; i <= NF; i++) if ($i ~ /\*/) { rate = $i; gsub(/[*+]/, "", rate) }
        }
        END { flush() }'
}
restore() {
    printf '%s\n' "$1" | while read -r name mode rate x y rotation reflection; do
        [ -n "$name" ] || continue
        if [ "$mode" = off ]; then
            xrandr --output "$name" --off
        else
            xrandr --output "$name" --mode "$mode" ${rate:+--rate "$rate"} --pos "${x}x${y}" \
                --rotate "$rotation" --reflect "$reflection" --scale 1x1
        fi
    done
}
kept() {
    # True if the saved configuration names the resolution each screen shows now.
    saved=$(xfconf-query -c displays -l -v 2>/dev/null) || return 1
    printf '%s\n' "$1" | while read -r name mode rest; do
        if [ -z "$name" ] || [ "$mode" = off ]; then continue; fi
        printf '%s\n' "$saved" | awk -v p="/Default/$name/Resolution" -v m="$mode" '$1 == p && $2 == m { found = 1 } END { exit !found }' || exit 1
    done
}
settle() {
    now=$(state)
    case $now in ''|"$before"|*' unknown '*) return 0;; esac
    # The question is open while the window's temporary configuration exists.
    if xfconf-query -c displays -l 2>/dev/null | grep -q '^/Temp/'; then return 0; fi
    if kept "$now"; then
        before=$now
    else
        restore "$before"
    fi
    # Fit the desktop picture to the screen as it is now.
    if command -v alpine-desktop-wallpaper >/dev/null 2>&1; then alpine-desktop-wallpaper; fi
}
before=$(state)
# Without a reading there is nothing to go back to; the window still opens.
case $before in *' unknown '*) before=;; esac
"$real" "$@" &
window=$!
while kill -0 "$window" 2>/dev/null; do
    sleep 1
    if [ -n "$before" ]; then settle; fi
done
wait "$window"
code=$?
if [ -n "$before" ]; then settle; fi
exit "$code"
