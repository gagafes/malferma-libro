#!/bin/sh
# Build the native Nura (postmarketOS edge) test package with apk-tools 3.
# Run from a clean checkout in the disposable Alpine ARM64 build container.
set -eu
test "$(apk --print-arch)" = aarch64
release=${2:?expected upstream version and revision}
version=${release%-*}
revision=${release##*-}
case "$revision" in ''|*[!0-9]*) exit 1 ;; esac
case "$version" in ''|*[!0-9._a-z]*) exit 1 ;; esac
out=${1:-dist-nura}
mkdir -p "$out"
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
share="$root/usr/share"
app="$share/malferma-libro/malferma_libro"
mkdir -p "$share/malferma-libro" "$share/doc/malferma-libro"
cp -R src/malferma_libro "$app"
find "$app" -name __pycache__ -type d -prune -exec rm -rf '{}' ';'
sed -i "s/^__version__ = .*/__version__ = \"$version\"/" "$app/__init__.py"
install -Dm755 packaging/malferma-libro "$root/usr/bin/malferma-libro"
cp -R data/applications data/icons data/metainfo "$share/"
cp LICENSE packaging/copyright README.md MANUAL.md "$share/doc/malferma-libro/"
for lang in '' de uk; do
    install -Dm644 "data/$lang/malferma-libro.1" "$share/man/$lang/man1/malferma-libro.1"
done
test -z "$(find "$root" -type l -print)"
deps="python3>=3.11 py3-gobject3 py3-cairo py3-defusedxml py3-markdown-it-py py3-mdit-py-plugins"
deps="$deps gtk4.0 libadwaita fontconfig hicolor-icon-theme librsvg poppler-utils poppler-glib djvulibre"
file="malferma-libro_${release}_nura_aarch64.apk"
apk mkpkg --files "$root" --output "$out/$file" \
    -I name:malferma-libro -I version:"$version-r$revision" -I arch:aarch64 \
    -I 'description:GTK ebook reader and EPUB converter' \
    -I 'license:GPL-3.0-or-later AND CC0-1.0 AND OFL-1.1-RFN AND OFL-1.1-no-RFN' \
    -I url:https://github.com/gagafes/malferma-libro -I "depends:$deps"
(cd "$out" && sha256sum "$file" > SHA256SUMS)
