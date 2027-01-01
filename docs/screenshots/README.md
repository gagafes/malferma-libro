# Screenshots

The [README screenshot](ivanhoe.webp) shows Walter Scott’s *Ivanhoe* in facing pages in Malferma Libro 0.10.0. The [previous screenshot](moby-dick.png) shows an illustrated spread from Herman Melville’s *Moby-Dick* with an illustration by A. Burnham Shute. The [earlier screenshot](facing-pages.png) shows William Shakespeare’s *Romeo and Juliet*. The maintainer supplied all three reading views. The [library view](library-light.png) uses a temporary demonstration library. See the [dimensions and checksums](capture-manifest.json).

## Capture demo screenshots

Run **Capture screenshots** in [GitHub Actions](https://github.com/gagafes/malferma-libro/actions/workflows/screenshots.yml) to generate demo images. For local captures, install the reader's dependencies and `python3-gi-cairo python3-cairo xvfb xauth dbus-x11 imagemagick adwaita-icon-theme fonts-noto-core`. Run the following command from the project root.

```sh
xvfb-run -a -s '-screen 0 1920x1200x24' dbus-run-session -- \
  /usr/bin/python3 -B packaging/screenshots.py --output /tmp/malferma-libro-screenshots
```

The [capture script](../../packaging/screenshots.py) uses a temporary library and contains the demo material and source citations. The screenshot and original fixtures use [GPL-3.0-or-later](../../LICENSE).
