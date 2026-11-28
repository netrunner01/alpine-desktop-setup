#!/bin/sh
# Every check CI runs. Linux or WSL: sh tests/check.sh
set -eu
cd "$(dirname "$0")/.."
PYTHON=${PYTHON:-python3}
fail() { echo "CHECK FAILED: $*" >&2; exit 1; }
command -v "$PYTHON" >/dev/null 2>&1 || fail "$PYTHON not found"
command -v shellcheck >/dev/null 2>&1 || fail 'shellcheck not found'
case $(uname -s) in Linux) ;; *) fail 'run on Linux or inside WSL';; esac

echo '== unit tests'
"$PYTHON" -m unittest discover -s tests --buffer

echo '== shell syntax'
for script in setup-xfce.sh setup-lxqt.sh setup-openbox.sh setup-mate.sh modules/*.sh build/*.sh iso/*.sh tests/check.sh; do
    sh -n "$script" || fail "syntax: $script"
done

echo '== ShellCheck'
shellcheck setup-xfce.sh setup-lxqt.sh setup-openbox.sh setup-mate.sh \
    modules/audio.sh modules/desktop.sh modules/memory.sh modules/openbox.sh \
    modules/openbox-autostart.sh modules/storage.sh modules/software.sh modules/software-helper.sh \
    build/make-iso.sh tests/check.sh
# Two argument-count comparisons there intentionally fall through to an error.
shellcheck -s sh -e SC2015 iso/desktop-media.sh
shellcheck -s sh iso/live-start.sh

echo '== Python compile'
"$PYTHON" -m compileall -q bootstrap.py build tests iso/installer.py iso/install-local.py iso/recon.py modules/software.py modules/openbox-appmenu.py

echo 'ALL CHECKS PASSED'
