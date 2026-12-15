Malferma Libro 0.7.0 improves reading continuity and brings library backups, embedded PDF and DjVu links, and a simpler online library.

## Reading

- Keep your place when reopening an EPUB or resizing the reading window. One-page and facing-page layouts stay aligned. Clicking before a text chapter appears after a PDF no longer leaves the reader blank.
- Completed background operations no longer retain page images or text from a closed book.
- Adjust font size from the toolbar, set paragraph indentation and justification, and search without diacritics. Book headings, verse and right-to-left layouts are easier to read.
- Follow embedded links in PDF and DjVu and use Back and Forward to revisit your reading position. External HTTP(S) links open only when clicked.
- EPUB and FB2 show explicit illustration captions. Save the original image as PNG, JPEG or WebP from the viewer without re-encoding it.
- Footnote windows fit short notes and scroll long ones without moving the book. Markdown `[^1]` notes and marked HTML/XHTML footnotes open the same way, without return links in the window.
- Markdown lists, quotes, code, tables and heading links are easier to read. A standalone `[TOC]` opens the contents. Whole-book search displays results in batches without waiting for layout to finish.

- In continuous single-page reading, Space or F8 toggles auto-scroll. It starts at 14 px/s, can be adjusted while running, and moves continuously past illustrations. Shift+Space controls narration.

## My Books and online libraries

- Back up imported books, bookmarks, notes, and reading positions to one ZIP. An existing ZIP name is reported before copying books, without overwriting the file. Older TAR backups can still be restored. Restore into an empty library; preferences, added fonts, and Piper voices are not included.
- Sort My Books by recently added. Browse and search public OPDS 1.x and 2.0 catalogs.
- Use one search control for all OPDS sources or just one. Results appear as catalogs respond. Add a book without leaving the results, or download and open it directly. The search popup dismisses correctly after using the catalogue selector.

## Download and install

On Debian 13 or Ubuntu 24.04, download the DEB and `SHA256SUMS` from this release. In the download directory, replace `VERSION` with the full package version from the downloaded filename.

```sh
file=malferma-libro_VERSION_all.deb
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo apt install "./$file"
```

On Fedora 45, verify the RPM against this release's `SHA256SUMS`, then install it:

```sh
file=malferma-libro-0.7.0-1.noarch.rpm
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo dnf install "./$file"
```

DRM-free MOBI needs the optional `mobitool` helper on Fedora. The portable
bundles include it.

Choose the portable AppImage or `.run` for your architecture (`x86_64` or `aarch64`) and verify its own entry in `SHA256SUMS` before running it. Use `.run` if FUSE is unavailable. Portable builds include their own document libraries; download a new bundle when those libraries are updated. The DEB uses the libraries supplied by your distribution. Keep them up to date.

See the [English user guide](https://github.com/gagafes/malferma-libro/blob/main/docs/MANUAL.en.md) and [changelog](https://github.com/gagafes/malferma-libro/blob/main/CHANGELOG.md).
