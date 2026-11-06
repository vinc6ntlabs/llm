#!/usr/bin/env bash
# Ensure Pi is discoverable without inheriting an editor terminal's PATH.
set -euo pipefail

for mode in -lc -ic; do
    env -i HOME="$HOME" USER="$(id -un)" LOGNAME="$(id -un)" \
        SHELL=/bin/bash TERM=xterm-256color PATH=/usr/local/bin:/usr/bin:/bin \
        /bin/bash "$mode" '
            set -e
            test "$(command -v pi)" = "$HOME/.local/bin/pi"
            pi --version
        '
    printf 'PASS: Pi starts in a clean Bash %s shell\n' "$mode"
done
