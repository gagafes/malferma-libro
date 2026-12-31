Malferma Libro 0.9.0 adds batch EPUB conversion, tools for reading scanned books and an Arch Linux package.

## Reading and documents

- Read PDF, DjVu and CBZ in night mode or as a continuous strip. Crop scan margins, split spreads and adjust brightness and contrast. Scan settings are saved per book.
- Start and stop auto-scroll directly from the bottom bar. The adjacent arrow opens a vertical speed slider, and the reader remembers the speed.
- Page turns and scrolling do less rendering work, and inline illustrations stay visible while the reader prepares higher-resolution copies. KDE Plasma gets improved scaling and toolbar layout under X11 and Wayland, plus icons for Breeze and Breeze Dark.
- New profiles use white pages with a Ceratopsian surround. Restore both colors in Reading preferences. Window appearance follows the system by default.

## EPUB conversion and the library

- Convert multiple books from the library or from files, including DOCX and ODT. Choose reflowable text or image pages when converting documents. OCR uses the optional Tesseract engine.
- Set a cover and metadata for individual books. EPUB output includes EPUB 3 and NCX navigation and preserves original document page numbers where available.
- Drop books into My books to keep independent copies. Drop a ZIP or legacy TAR backup separately to restore it. When the library already contains books, add the missing titles while keeping local bookmarks, reading positions and statistics.

## Downloads

| Platform or format | Asset |
| --- | --- |
| Debian 13 and Ubuntu 24.04 | `malferma-libro_0.9.0-2_all.deb` |
| Arch Linux | `malferma-libro-0.9.0-2-any.pkg.tar.zst` |
| Fedora 45 | `malferma-libro-0.9.0-2.noarch.rpm` |
| Nura Linux edge (ARM64) | Native Alpine package ending in `_nura_aarch64.apk` |
| AppImage | x86_64 and aarch64 |
| Portable .run | x86_64 and aarch64 |
| Source archives | tar.gz and ZIP |

Verify the downloaded file with the matching entry in `SHA256SUMS`. Install the DEB with `sudo apt install ./malferma-libro_0.9.0-2_all.deb`, the Arch package with `sudo pacman -U ./malferma-libro-0.9.0-2-any.pkg.tar.zst`, or the RPM with `sudo dnf install ./malferma-libro-0.9.0-2.noarch.rpm`. Use the matching .run file on systems without FUSE.

The Nura package is an unsigned local Linux package for apk-tools 3. Verify its SHA-256 before installation. It is unrelated to Android.

Close the reader before upgrading. Existing libraries and preferences can be used after the upgrade. The package revision is 2 so users of the local test packages can also upgrade in place.

[Full changelog](https://github.com/gagafes/malferma-libro/blob/v0.9.0-2/CHANGELOG.md) · [English user guide](https://github.com/gagafes/malferma-libro/blob/v0.9.0-2/docs/MANUAL.en.md)
