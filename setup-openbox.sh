#!/bin/sh
set -u
SELF=$(readlink -f "$0")
exec sh "${SELF%/*}/modules/desktop.sh" openbox "$@"
