#!/bin/bash
# Exercise the real GTK Wayland backend with a private headless compositor.
set -euo pipefail
export XDG_RUNTIME_DIR
XDG_RUNTIME_DIR=$(mktemp -d)
export WAYLAND_DISPLAY=malferma-test GDK_BACKEND=wayland
unset DISPLAY
mkdir -p performance-results/wayland
weston --backend=headless-backend.so --socket="$WAYLAND_DISPLAY" --width=1920 --height=1200 \
    --idle-time=0 --no-config --log=performance-results/wayland/weston.log &
compositor=$!
cleanup() {
    kill "$compositor" 2>/dev/null || true
    wait "$compositor" || true
    rm -rf -- "$XDG_RUNTIME_DIR"
}
trap cleanup EXIT
for ((i=0; i<100; i++)); do
    if [[ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]]; then
        PYTHONPATH=src dbus-run-session -- /usr/bin/python3 -B tests/benchmark_reader.py \
            --formats epub djvu --output performance-results/wayland
        exit 0
    fi
    kill -0 "$compositor" || break
    sleep 0.1
done
cat performance-results/wayland/weston.log >&2
exit 1
