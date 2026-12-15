# Malferma Libro

Free GTK 4 ebook reader for Linux, with DEB packages for Debian 13 and Ubuntu 24.04, an RPM for Fedora 45, and portable bundles. Read offline, organize a local library, and download books from OPDS catalogs.

**Formats** · EPUB, MOBI (DRM-free), FB2, FB2.ZIP, TXT, PDF, DjVu, HTML, XHTML, Markdown and CBZ.

## What's new in 0.7.0

Reading keeps its place more reliably when you resize the window or reopen an EPUB. PDF and DjVu support embedded links, and EPUB and FB2 illustrations can be saved from the viewer. The online library has one search control for one source or all sources. Library backups are ZIP archives; existing TAR backups can still be restored.

The interface offers 31 languages. See the [release notes](packaging/release-notes.md) and [changelog](CHANGELOG.md). These notes describe 0.7.0. For other versions, see the [latest release].

## Installation and launch

**Malferma Libro 0.7.0:** [Download DEB for Debian 13 and Ubuntu 24.04][deb 0.7.0] · [Download RPM for Fedora 45][rpm 0.7.0] · [SHA256SUMS][checksums 0.7.0].

On Debian 13 or Ubuntu 24.04, save the DEB and `SHA256SUMS` to the same directory:

```sh
file=malferma-libro_0.7.0-1_all.deb
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo apt install "./$file" &&
  malferma-libro
```

On Fedora 45, save the RPM and the same `SHA256SUMS` file to one directory:

```sh
file=malferma-libro-0.7.0-1.noarch.rpm
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo dnf install "./$file" &&
  malferma-libro
```

The Fedora RPM needs `mobitool` for DRM-free MOBI; use a portable bundle if
that helper is unavailable. The portable bundles include it.

For a portable installation, download the **AppImage** or **.run** for your
architecture (`x86_64` or `aarch64`). These builds include Python, GTK and the
document tools. CI builds target glibc 2.39 or later. Local Debian 13 builds may require glibc 2.41.

```sh
file=malferma-libro_VERSION_x86_64.AppImage
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  chmod +x "$file" && "./$file"
```

On systems without FUSE, use the matching `.run` file or set
`APPIMAGE_EXTRACT_AND_RUN=1` when launching the AppImage.

## User guides

[English](docs/MANUAL.en.md) · [Українська](docs/MANUAL.uk.md) · [Русский](MANUAL.md) · [Deutsch](docs/MANUAL.de.md)

The guides cover library backups, accessibility, and optional [Piper narration](docs/MANUAL.en.md#narration). For command-line help, use `malferma-libro --help` or `man malferma-libro`.

## Screenshot

![Malferma Libro showing two facing pages of Jane Austen’s Pride and Prejudice](docs/screenshots/facing-pages.png)

## Run from source

```sh
sudo apt install make python3 python3-gi python3-markdown-it python3-mdit-py-plugins python3-defusedxml \
  gir1.2-gtk-4.0 gir1.2-adw-1 poppler-utils gir1.2-poppler-0.18 djvulibre-bin libmobi-tools librsvg2-common libfontconfig1
make run
```

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Validation](VALIDATION.md) · [License](LICENSE) · [Asset and dependency licenses](LICENSE_AUDIT.md)

Project by Andrey Popovich, developed with assistance from OpenAI Codex.

[latest release]: https://github.com/gagafes/malferma-libro/releases/latest
[deb 0.7.0]: https://github.com/gagafes/malferma-libro/releases/download/v0.7.0-1/malferma-libro_0.7.0-1_all.deb
[rpm 0.7.0]: https://github.com/gagafes/malferma-libro/releases/download/v0.7.0-1/malferma-libro-0.7.0-1.noarch.rpm
[checksums 0.7.0]: https://github.com/gagafes/malferma-libro/releases/download/v0.7.0-1/SHA256SUMS
