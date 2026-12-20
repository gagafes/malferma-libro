#!/bin/bash
# Smoke-test a portable executable in an isolated profile under Xvfb.
set -euo pipefail

bundle=$(realpath -- "$1")
version=$2
scratch=$(mktemp -d)
pid=
cleanup() {
    if [[ -n "$pid" ]]; then
        kill -TERM -- "-$pid" 2>/dev/null || true
        wait "$pid" || true
    fi
    rm -rf -- "$scratch"
}
trap cleanup EXIT

if [[ ${CHECK_FUSE:-0} == 1 ]]; then
    unset APPIMAGE_EXTRACT_AND_RUN
else
    export APPIMAGE_EXTRACT_AND_RUN=1
fi
export XDG_CONFIG_HOME="$scratch/config" XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache"
export GDK_BACKEND=x11 GTK_A11Y=none
mkdir -p "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME"
test "$("$bundle" --version)" = "Malferma Libro ${version%%-*}"

book="$scratch/Portable smoke.md"
printf '# Portable smoke\n\nA **Markdown** passage[^1].\n\n[^1]: Portable reading check.\n' > "$book"
setsid "$bundle" "$book" > "$scratch/reader.log" 2>&1 &
pid=$!
for attempt in $(seq 1 100); do
    if xdotool search --onlyvisible --pid "$pid" --name 'Portable smoke' >/dev/null 2>&1 \
            || xdotool search --onlyvisible --name 'Portable smoke' >/dev/null 2>&1; then
        printf 'Opened a book using %s\n' "$(basename -- "$bundle")"
        exit 0
    fi
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.3
done
cat "$scratch/reader.log" >&2
exit 1
