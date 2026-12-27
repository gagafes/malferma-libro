# Malferma Libro artwork

Editable SVGs and PNGs are in [assets/branding](src/malferma_libro/assets/branding). Desktop icons are in [data/icons/hicolor](data/icons/hicolor).

The Ceratopsian Dark palette uses `#25343c`, `#272727`, `#f7f7f7` and `#8eacbc`. The app and desktop resources use the identifier `io.github.malferma_libro.Reader` and the launch command `malferma-libro`.

The launcher uses the full-color emblem. Plasma can select its [symbolic tray variant](data/icons/hicolor/scalable/status/io.github.malferma_libro.Reader-symbolic.svg) and apply the panel foreground color. Both use the same StatusNotifierItem icon name.

GTK looks for control icons in the active theme first. Keep fallback SVGs in the [private hicolor tree](src/malferma_libro/assets/branding/hicolor/scalable) so they follow the widget foreground without affecting other applications.

See the [license grant and asset checksums](LOGO_LICENSE.md).
