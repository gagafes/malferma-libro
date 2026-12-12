Malferma Libro 0.6.0 adds support for DRM-free MOBI books, facing pages, and automatic scrolling. You can also import your own fonts and search across nine built-in OPDS catalogs.

**Upgrading from 0.5.0-4?** The reader will reopen your last book at its saved position, even if you previously turned this option off. To start in the library instead, turn off **Open the last book at startup** in Settings. Your choice will be saved.

## Reading

- Choose a single page, two facing pages, or an automatic layout that adapts to the window width.
- Press **F8** to start or pause auto-scroll in continuous text mode. Adjust the speed from the bottom bar.
- Follow internal links and use Back and Forward to retrace your steps.
- Rotate PDF, DjVu, and CBZ pages or fit them to the window. The reader remembers the rotation for each document.
- Preview installed fonts, import TTF or OTF files, and adjust margins, hyphenation, page colors, and toolbar sizes.

## Library and interface

- Resume a book from the **Continue reading** card. The library switches to two columns in wider windows.
- Search a single OPDS catalog or all catalogs that support search. Removing a catalog keeps your downloaded books.
- Open Piper narration settings from the **⏏** button. Voice models are installed separately.
- Choose from 31 interface languages, including Japanese, Simplified Chinese, and Korean.

## Download and install

**Debian 13 and Ubuntu 24.04** — Download `malferma-libro_0.6.0-1_all.deb` and `SHA256SUMS`. Run these commands in the download directory.

```sh
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./malferma-libro_0.6.0-1_all.deb
```

**Portable Linux builds** — Run `uname -m` to choose `x86_64` or `aarch64` (ARM64). Download the matching AppImage, or choose the self-extracting `.run` file if FUSE is unavailable. Verify the file with the checksum command above, make it executable, and launch it. This example launches the x86_64 AppImage.

```sh
chmod +x malferma-libro_0.6.0-1_x86_64.AppImage
./malferma-libro_0.6.0-1_x86_64.AppImage
```

[User guide](https://github.com/gagafes/malferma-libro/blob/v0.6.0-1/docs/MANUAL.en.md) · [Changes since 0.5.0-4](https://github.com/gagafes/malferma-libro/compare/v0.5.0-4...v0.6.0-1)
