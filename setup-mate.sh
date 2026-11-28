#!/bin/sh
# Native Alpine MATE completion; no display-manager replacement or network handoff.
SELF=$(readlink -f "$0")
exec sh "${SELF%/*}/modules/desktop.sh" mate "$@"
