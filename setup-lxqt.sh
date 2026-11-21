#!/bin/sh
# Native Alpine LXQt completion; no display-manager replacement or network handoff.
SELF=$(readlink -f "$0")
exec sh "${SELF%/*}/modules/desktop.sh" lxqt "$@"
