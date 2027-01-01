# Malferma Libro 0.10.0

![Malferma Libro 0.10.0 showing an illustrated spread from Walter Scott’s Ivanhoe, with a jousting scene on the left and text on the right](https://raw.githubusercontent.com/gagafes/malferma-libro/v0.10.0-1/docs/screenshots/ivanhoe.webp)

## From the library to EPUB

Drag books into the converter, compare the original with the preview, edit the table of contents and check the whole book before saving. Choose a folder to keep the result outside your library. You can also combine books, split a volume or reopen an unfinished queue.

For scans, the converter handles columns, joins paragraphs across pages and reconnects unambiguous footnotes. Check complex tables, formulas and uncertain OCR results against the original. OCR requires Tesseract and local language data.

## Reading

After jumping to a chapter or search result, click the clock between the double arrows on the bottom bar to return to a passage. Each book keeps up to 128 jumps. Footnotes open beside the text and pause auto-scroll. Try the editable Evening profile, choose a page texture or set a reading style for just one book.

## Installation

Close Malferma Libro and back up your library before upgrading. Choose one package. Match its SHA-256 against `SHA256SUMS` from this release.

| Platform or purpose | Download |
| --- | --- |
| Debian 13 and Ubuntu 24.04 | [malferma-libro_0.10.0-1_all.deb](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_all.deb) |
| Arch Linux and Manjaro | [malferma-libro-0.10.0-1-any.pkg.tar.zst](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro-0.10.0-1-any.pkg.tar.zst) |
| Fedora 45 | [malferma-libro-0.10.0-1.noarch.rpm](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro-0.10.0-1.noarch.rpm) |
| Nura Linux edge, ARM64 | [malferma-libro_0.10.0-1_nura_aarch64.apk](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_nura_aarch64.apk) |
| Portable Linux, x86_64 | [malferma-libro_0.10.0-1_x86_64.AppImage](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_x86_64.AppImage) |
| Portable Linux, x86_64 | [malferma-libro_0.10.0-1_x86_64.run](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_x86_64.run) |
| Portable Linux, aarch64 | [malferma-libro_0.10.0-1_aarch64.AppImage](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_aarch64.AppImage) |
| Portable Linux, aarch64 | [malferma-libro_0.10.0-1_aarch64.run](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_aarch64.run) |
| Source | [malferma-libro_0.10.0-1_source.tar.gz](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_source.tar.gz) |
| Source | [malferma-libro_0.10.0-1_source.zip](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/malferma-libro_0.10.0-1_source.zip) |
| SHA-256 checksums | [SHA256SUMS](https://github.com/gagafes/malferma-libro/releases/download/v0.10.0-1/SHA256SUMS) |

Nura uses an unsigned local Linux package for apk-tools 3. The ARM64 installation check runs on Alpine edge. Use the native APK on musl. For portable glibc systems without FUSE, use the matching `.run` bundle.

[Installation instructions](https://github.com/gagafes/malferma-libro/blob/main/README.md#installation-and-launch) · [User guide](https://github.com/gagafes/malferma-libro/blob/main/docs/MANUAL.en.md) · [Changes](https://github.com/gagafes/malferma-libro/blob/main/CHANGELOG.md)
