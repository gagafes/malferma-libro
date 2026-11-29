# Application screenshots

The README screenshots show the full Xfce 4.20 desktop at 1280 × 800, with
the Ceratopsian wallpaper, the Xfce panel and Malferma Libro in dark mode.
They were captured in a live X11 session using an isolated demonstration library.

- `moby-dick-xfce-dark.png` shows chapter LXVIII, “The Blanket,” from Herman Melville’s
  *Moby-Dick* (1851) in the original English, from the
  [Standard Ebooks edition](https://standardebooks.org/ebooks/herman-melville/moby-dick).
- `opds-xfce-dark.png` shows the OPDS catalog menu, including the selector and
  the controls for connecting, adding and removing catalogs, over the public
  [Unglue.it catalog](https://unglue.it/api/help).

The four application-window captures below were made with an X11 virtual
display at scale 100% on Debian 13. The Skovoroda scene uses the Ukrainian
interface. The other three use English.

- `reading-light.png`: the day reading theme, an inline illustration and contents.
- `reading-dark.png`: the same book in the night theme.
- `library-light.png`: local EPUB and FB2 demonstration books with covers.
- `skovoroda-dark.png`: Hryhorii Skovoroda’s Ukrainian prose in the dark reading theme.
- `capture-manifest.json`: capture date, interface language, runtime versions,
  dimensions and SHA-256 for each image.

## Sample content and licensing

The Ukrainian poem *Надія* (1880) is by Lesya Ukrainka (1871–1913).
Its historical spelling and accents follow the
[1892 edition transcription](https://uk.wikisource.org/wiki/Сторінка:Леся_Українка._На_крилах_пісень._1892.pdf/28).
The original poem is in the public domain. The original printed ornament
and other artwork from that edition are not included.

The Skovoroda scene shows a short modern Ukrainian adaptation of
«Бджола та Шершень», fable 27 from *Байки Харківські*. The adaptation follows
the original text in the [academic edition, pp. 171–172](https://skovoroda.man.gov.ua/storage/files/Povna_akademichna_zbirka_tvoriv_zbirka.pdf).

The sample book covers, landscape illustration, English demonstration prose
and Ukrainian adaptation in `packaging/screenshots.py` use GPL-3.0-or-later.
They are demonstration material for the reader. The screenshots and capture
script use the project's GPL-3.0-or-later license; existing font and UI library
licenses remain unchanged. No personal library or external catalog is used.

## Reproducing the captures

Install the application's regular Debian dependencies first (see the main
README), then the additional capture tools:

```sh
sudo apt install python3-cairo xvfb xauth dbus-x11 imagemagick adwaita-icon-theme fonts-noto-core
xvfb-run -a --server-args='-screen 0 1920x1200x24' dbus-run-session -- \
  /usr/bin/python3 -B packaging/screenshots.py --output docs/screenshots
```

Each scene runs in a fresh process with temporary XDG data, configuration,
cache and runtime directories. The regular personal library is not opened.
The script waits for each scene’s covers, illustration or prose before capturing.
Native shadow and window extents may differ with GTK versions; the manifest
records the actual PNG and content dimensions. Rendering may vary with the
distribution's GTK, fonts and image libraries.

The manual **Capture screenshots** GitHub Actions workflow reproduces this
process in a `debian:13` container. The
[2026-10-19 capture run](https://github.com/gagafes/malferma-libro/actions/runs/39259007086)
produced the three original gallery scenes with version 0.1.1 and checked the
native interface geometry.
At capture time, the published DEB was 0.1.1-1. The capture uncovered a GTK
flag-alias compatibility issue and excessive expansion of library cover/card
widgets; the fixes are included in Debian package 0.1.1-2. Earlier release
assets remain unchanged.
