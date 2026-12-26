![Malferma Libro displaying an illustrated spread from Herman Melville’s Moby-Dick, with a whale illustration on the left and footnote 22 on the right](docs/screenshots/moby-dick.png)

# Malferma Libro

Free GTK 4 ebook reader for Linux, with DEB packages for Debian 13 and Ubuntu 24.04, an Arch Linux package, an RPM for Fedora 45, and portable bundles. Read offline, organize a local library, and download books from OPDS catalogs.

**Formats** · EPUB, MOBI (DRM-free), FB2, FB2.ZIP, TXT, PDF, DjVu, HTML, XHTML, Markdown and CBZ.

## What's new in 0.9

- **Read scans and comics.** Use continuous scrolling or night mode with PDF, DjVu and CBZ. Crop margins, split spreads and adjust brightness and contrast for each book.
- **Convert books to EPUB.** Add files to a batch, choose how to handle document pages and set a cover for individual books. The converter supports DOCX and ODT, with optional OCR for scanned pages.
- **Add books by dragging them into the library.** Drop a backup separately to restore missing books and keep the progress and bookmarks for titles you already have.
- **Start and stop auto-scroll from the bottom bar.** Use the adjacent vertical slider to set the speed. The release also improves page rendering and toolbar layout on KDE Plasma under X11 and Wayland.

The interface is available in English and 30 translations. See the [release notes](packaging/release-notes.md), [changelog](CHANGELOG.md) and [latest release].

## Installation and launch

**Malferma Libro 0.9.0** · [DEB][deb] · [Arch Linux][arch] · [RPM][rpm] · [SHA256SUMS][checksums].

On Debian 13 or Ubuntu 24.04, save the DEB and `SHA256SUMS` to the same directory:

```sh
file=01-malferma-libro_0.9.0-2_all.deb
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo apt install "./$file" &&
  malferma-libro
```

On Arch Linux, download the package and `SHA256SUMS` to the same directory.

```sh
file=02-malferma-libro-0.9.0-2-any.pkg.tar.zst
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo pacman -U "./$file" &&
  malferma-libro
```

On Fedora 45, download the RPM and `SHA256SUMS` to the same directory.

```sh
file=03-malferma-libro-0.9.0-2.noarch.rpm
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo dnf install "./$file" &&
  malferma-libro
```

The Fedora RPM needs `mobitool` for DRM-free MOBI; use a portable bundle if
that helper is unavailable. The portable bundles include it.

For a portable installation, download the **AppImage** or **.run** for your
architecture (`x86_64` or `aarch64`). These builds include Python, GTK and the
document tools. Portable editions bundle markdown-it-py 4.4.0 and mdit-py-plugins 0.8.0.
DEB and RPM packages use the distribution libraries. CI builds target glibc 2.39 or later. Local Debian 13 builds may require glibc 2.41.

```sh
file=04-malferma-libro_0.9.0-2_x86_64.AppImage
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  chmod +x "$file" && "./$file"
```

On systems without FUSE, use the matching `.run` file or set
`APPIMAGE_EXTRACT_AND_RUN=1` when launching the AppImage.

## User guides

[English](docs/MANUAL.en.md) · [Українська](docs/MANUAL.uk.md) · [Русский](MANUAL.md) · [Deutsch](docs/MANUAL.de.md)

The guides cover library backups, accessibility, and optional [Piper narration](docs/MANUAL.en.md#narration). For command-line help, use `malferma-libro --help` or `man malferma-libro`.

## Run from source

```sh
sudo apt install make python3 python3-gi python3-gi-cairo python3-markdown-it python3-mdit-py-plugins python3-defusedxml \
  gir1.2-gtk-4.0 gir1.2-adw-1 poppler-utils gir1.2-poppler-0.18 djvulibre-bin libmobi-tools librsvg2-common libfontconfig1
make run
```

[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Validation](VALIDATION.md) · [License](LICENSE) · [Asset and dependency licenses](LICENSE_AUDIT.md)

Project by Andrey Popovich, developed with assistance from OpenAI Codex.

[latest release]: https://github.com/gagafes/malferma-libro/releases/latest
[deb]: https://github.com/gagafes/malferma-libro/releases/download/v0.9.0-2/01-malferma-libro_0.9.0-2_all.deb
[arch]: https://github.com/gagafes/malferma-libro/releases/download/v0.9.0-2/02-malferma-libro-0.9.0-2-any.pkg.tar.zst
[rpm]: https://github.com/gagafes/malferma-libro/releases/download/v0.9.0-2/03-malferma-libro-0.9.0-2.noarch.rpm
[checksums]: https://github.com/gagafes/malferma-libro/releases/download/v0.9.0-2/SHA256SUMS
