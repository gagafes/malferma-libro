# Malferma Libro

Open-source GTK 4 / libadwaita ebook reader for Debian 13 and Ubuntu 24.04, with a local library and OPDS catalogs.

- **Formats** — EPUB, FB2/FB2.ZIP, TXT, PDF, DjVu, HTML/XHTML, Markdown and CBZ.
- **Reading** — bookmarks, notes, search, adjustable fonts, themes, fullscreen, keyboard and mouse controls, and accessibility tools. EPUB and FB2 support zoomable illustrations. The interface supports 49 languages and writing variants.
- **Limits** — PDF/DjVu search and narration require a text layer. OCR and DRM are unsupported. Narration requires [Piper and voice models](docs/MANUAL.en.md#narration), installed separately.

## Installation and launch

[Get the latest release](https://github.com/gagafes/malferma-libro/releases/latest) and download its DEB. The release page also provides the source archives and `SHA256SUMS`.

Run these commands from the download directory, replacing `VERSION` with the version in the downloaded filename.

```sh
sudo apt install ./malferma-libro_VERSION_all.deb
malferma-libro
```

Library data lives in `$XDG_DATA_HOME/malferma-libro` when `XDG_DATA_HOME` is an absolute path, and in `~/.local/share/malferma-libro` otherwise.

## Run from source

```sh
sudo apt install make python3 python3-gi python3-markdown-it python3-defusedxml \
  gir1.2-gtk-4.0 gir1.2-adw-1 poppler-utils djvulibre-bin librsvg2-common
make run
```

Run these commands from the source directory. See [Contributing](CONTRIBUTING.md) for development checks and release builds.

## Documentation

- User guides in [English](docs/MANUAL.en.md), [Russian](MANUAL.md), [German](docs/MANUAL.de.md) and [Ukrainian](docs/MANUAL.uk.md).
- CLI reference via `malferma-libro --help`, `malferma-libro --manual=en` or `man malferma-libro`.
- [Recovery](docs/RECOVERY.en.md) · [Validation](VALIDATION.md) · [Security review](docs/SECURITY_REVIEW.md) · [More screenshots](docs/screenshots/README.md)

![Malferma Libro in dark mode on Xfce 4.20, with the desktop panel and wallpaper visible, reading chapter 68 of Moby-Dick in English](docs/screenshots/moby-dick-xfce-dark.png)

![Malferma Libro on the same Xfce desktop with the OPDS catalog menu open, showing the catalog selector and controls to connect, add or remove a catalog](docs/screenshots/opds-xfce-dark.png)

[GPL-3.0-or-later](LICENSE) · [Asset and dependency licenses](LICENSE_AUDIT.md)

Project by Andrey Popovich, developed with assistance from OpenAI Codex.
