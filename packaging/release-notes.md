# Malferma Libro 0.10.0

## From the library to EPUB

Drag books into the converter, compare the original with the preview, edit the table of contents and check the whole book before saving. Choose a folder to keep the result outside your library. You can also combine books, split a volume or reopen an unfinished queue.

For scans, the converter handles columns, joins paragraphs across pages and reconnects unambiguous footnotes. Check complex tables, formulas and uncertain OCR results against the original. OCR requires Tesseract and local language data.

## Reading

Use the clock on the bottom bar to revisit a passage. Each book keeps up to 128 jumps. Footnotes open beside the text and pause auto-scroll. Try the editable Evening profile, choose a page texture or set a reading style for just one book.

## Installation

Close Malferma Libro and back up your library before upgrading. Choose one package. Match its SHA-256 against `SHA256SUMS` from this release.

| Platform | File for package revision 1 |
| --- | --- |
| Debian 13 and Ubuntu 24.04 | `malferma-libro_0.10.0-1_all.deb` |
| Arch Linux and Manjaro | `malferma-libro-0.10.0-1-any.pkg.tar.zst` |
| Fedora 45 | `malferma-libro-0.10.0-1.noarch.rpm` |
| Nura Linux edge, ARM64 | `malferma-libro_0.10.0-1_nura_aarch64.apk` |
| Portable Linux, x86_64 and aarch64 | AppImage or .run for each architecture |
| Source | tar.gz and ZIP |

Nura uses an unsigned local Linux package for apk-tools 3. The ARM64 installation check runs on Alpine edge. Use the native APK on musl. For portable glibc systems without FUSE, use the matching `.run` bundle.

[Installation instructions](https://github.com/gagafes/malferma-libro/blob/main/README.md#installation-and-launch) · [User guide](https://github.com/gagafes/malferma-libro/blob/main/docs/MANUAL.en.md) · [Changes](https://github.com/gagafes/malferma-libro/blob/main/CHANGELOG.md)
