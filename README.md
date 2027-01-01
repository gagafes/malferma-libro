![Malferma Libro 0.10.0 showing an illustrated spread from Walter Scott’s Ivanhoe, with a jousting scene on the left and text on the right](docs/screenshots/ivanhoe.webp)

# Malferma Libro

Malferma Libro is a GTK 4 reader for Linux. Read offline, organize your books, download titles from OPDS catalogs and convert books to EPUB locally.

**Reading formats** · EPUB, DRM-free MOBI, FB2, FB2.ZIP, TXT, PDF, DjVu, HTML, XHTML, Markdown and CBZ. The converter also accepts DOCX, ODT and RTF.

## What's new in 0.10.0

- **Compare a book with its EPUB.** Drop books or a folder into the converter, edit the contents, inspect the preview and check the whole book. Export to a folder or add the result to your library.
- **Work with scanned books.** Reflow columns, join paragraphs across pages and recover clearly matched notes. Optional Tesseract OCR uses installed language data.
- **Return to a passage.** After your first jump, the clock appears between the double arrows on the bottom bar. It opens up to 128 locations per book. Use Backspace or Shift+Backspace in the reading area. Opening a pop-up footnote pauses auto-scroll without adding a jump.
- **Set up your reading view.** Edit the Day, Evening and Night profiles. Choose paper, linen, parchment or canvas and adjust the surround separately. Auto-scroll works in spreads.
- **Use Nura on ARM64.** A native Linux APK joins the existing packages and portable builds.

The interface has 30 translations. See the [release notes](packaging/release-notes.md), [changelog](CHANGELOG.md) and [latest release].

## Installation and launch

Download the package and `SHA256SUMS` from the **same** [GitHub release][latest release]. The examples below use the 0.10.0-1 filenames. Use the exact name from your download if the package revision differs. Close the reader before upgrading and keep a backup of your library.

On Debian 13 or Ubuntu 24.04, save the DEB and `SHA256SUMS` to the same directory.

```sh
file=malferma-libro_0.10.0-1_all.deb
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo apt install "./$file" &&
  malferma-libro
```

On Arch Linux or Manjaro, download the package and `SHA256SUMS` to the same directory.

```sh
file=malferma-libro-0.10.0-1-any.pkg.tar.zst
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo pacman -U "./$file" &&
  malferma-libro
```

On Fedora 45, download the RPM and `SHA256SUMS` to the same directory.

```sh
file=malferma-libro-0.10.0-1.noarch.rpm
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo dnf install "./$file" &&
  malferma-libro
```

The Fedora RPM needs `mobitool` for DRM-free MOBI. Use a portable bundle if
that helper is unavailable. The portable bundles include it.

On **Nura Linux edge (aarch64)**, use the native APK for apk-tools 3. It uses system Python and GTK on musl. The glibc portable builds target other systems. The local APK is unsigned. Only install it from a trusted release after checking its digest. The option below applies to this installation only.

```sh
file=malferma-libro_0.10.0-1_nura_aarch64.apk
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo apk add --allow-untrusted "./$file" &&
  malferma-libro
```

For a portable installation, download the **AppImage** or **.run** for your
architecture (`x86_64` or `aarch64`). These builds include Python, GTK and the
document tools. Portable editions bundle markdown-it-py 4.4.0 and mdit-py-plugins 0.8.0.
DEB and RPM packages use the distribution libraries. CI builds target glibc 2.39 or later. Local Debian 13 builds may require glibc 2.41.

```sh
file=malferma-libro_0.10.0-1_x86_64.AppImage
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
