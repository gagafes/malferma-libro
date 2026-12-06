# Malferma Libro

Free GTK 4 ebook reader for Debian 13 and Ubuntu 24.04. Read offline, organize a local library, and download books from OPDS catalogs.

**Formats** · EPUB, FB2, FB2.ZIP, TXT, PDF, DjVu, HTML, XHTML, Markdown and CBZ.

## Installation and launch

Download the DEB and `SHA256SUMS` from the [latest release]. In the download directory, replace `VERSION` with the version in the filename.

```sh
sha256sum --ignore-missing --check SHA256SUMS
sudo apt install ./malferma-libro_VERSION_all.deb
malferma-libro
```

## User guides

[English](docs/MANUAL.en.md) · [Українська](docs/MANUAL.uk.md) · [Русский](MANUAL.md) · [Deutsch](docs/MANUAL.de.md)

The guides cover library backups, accessibility, and optional [Piper narration](docs/MANUAL.en.md#narration). For command-line help, use `malferma-libro --help` or `man malferma-libro`.

## Screenshots

**Reading in dark mode.** The title and author are in the header, and the reading percentage is next to the page counter.

![Malferma Libro reading view with Franz Kafka’s Die Verwandlung and 28% reading progress in the footer](docs/screenshots/reading-dark.webp)

**OPDS browsing.** The catalog view shows the user’s configured sources and books from Unglue.it.

![Malferma Libro OPDS view with configured catalogs, covers, descriptions, and download controls](docs/screenshots/opds-catalogs.webp)

## Run from source

```sh
sudo apt install make python3 python3-gi python3-markdown-it python3-defusedxml \
  gir1.2-gtk-4.0 gir1.2-adw-1 poppler-utils djvulibre-bin librsvg2-common
make run
```

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Validation](VALIDATION.md) · [License](LICENSE) · [Asset and dependency licenses](LICENSE_AUDIT.md)

Project by Andrey Popovich, developed with assistance from OpenAI Codex.

[latest release]: https://github.com/gagafes/malferma-libro/releases/latest
