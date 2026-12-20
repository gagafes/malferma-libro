Malferma Libro 0.8.0 brings smart shelves, color highlights and print preview to the Linux reader.

## From your library to the printed page

- Pick a book from a smart shelf, a collection or your favorites. Pin an OPDS catalog and open books you already own directly from the results.
- Mark passages in five colors and add notes. Search your quotes, jump to the original passage or export a selection as plain text, Markdown or HTML.
- Select text in PDF and DjVu when a text layer is present. For scans and CBZ comics, drag a rectangle to copy an image, save a PNG or recognize text locally. OCR requires Tesseract and the appropriate language packs.
- Press Ctrl+P to preview pages, chapters, footnotes or a booklet. Save the preview as PDF or export the whole book from the main menu. For booklets, check short-edge duplex and leave the printer's own booklet imposition off.

## Everyday reading

Track a daily goal and reading streak locally. Set the sleep timer to stop narration or auto-scroll after a set time, a page count or a chapter. Headings and captions now keep their natural spacing in justified books. Project Gutenberg EPUBs with footnote blocks now open notes in place, including repeated references. Some EPUB files with unlinked numbered notes now support navigation when a chapter and its notes can be matched.

## Narration and Markdown

Piper 1.9.2 is now supported alongside 1.8.0. Existing voices can stay in place. The optional speech engine is installed separately. Portable builds include markdown-it-py 4.4.0 and mdit-py-plugins 0.8.0. The DEB and RPM use the distribution packages.

## Upgrading from 0.7.0-1

Close the reader and install the new package over the old one. Keep your existing profile. For an extra copy, export a library ZIP before updating. New backups include shelves, highlights, statistics and the reading goal. Preferences, imported fonts and Piper voices remain separate from library backups.

## Download and install

On Debian 13 or Ubuntu 24.04, download the DEB and `SHA256SUMS` from this release.

```sh
file=malferma-libro_0.8.0-1_all.deb
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo apt install "./$file"
```

On Fedora 45, verify the RPM against this release's `SHA256SUMS`, then install it:

```sh
file=malferma-libro-0.8.0-1.noarch.rpm
awk -v file="$file" '$2 == file' SHA256SUMS | sha256sum --check --strict - &&
  sudo dnf install "./$file"
```

DRM-free MOBI needs the optional `mobitool` helper on Fedora. The portable
bundles include it.

Choose the portable AppImage or `.run` for your architecture (`x86_64` or `aarch64`) and verify its own entry in `SHA256SUMS` before running it. Use `.run` if FUSE is unavailable. Portable builds include their own document libraries; download a new bundle when those libraries are updated. The DEB uses the libraries supplied by your distribution. Keep them up to date.

See the [English user guide](https://github.com/gagafes/malferma-libro/blob/main/docs/MANUAL.en.md) and [changelog](https://github.com/gagafes/malferma-libro/blob/main/CHANGELOG.md).
