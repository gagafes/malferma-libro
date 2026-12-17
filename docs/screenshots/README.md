# Screenshots

The [README screenshot](facing-pages.png) shows William Shakespeare’s *Romeo and Juliet* in the two-page view.
The project maintainer supplied the original PNG. See its [dimensions and checksum](capture-manifest.json).

## Capture demo screenshots

Run **Capture screenshots** in [GitHub Actions](https://github.com/gagafes/malferma-libro/actions/workflows/screenshots.yml) to generate demo images. For local captures, install the reader's dependencies and `python3-cairo xvfb xauth dbus-x11 imagemagick adwaita-icon-theme fonts-noto-core`. Run the following command from the project root.

```sh
xvfb-run -a -s '-screen 0 1920x1200x24' dbus-run-session -- \
  /usr/bin/python3 -B packaging/screenshots.py --output /tmp/malferma-libro-screenshots
```

The [capture script](../../packaging/screenshots.py) uses a temporary library and contains the demo material and source citations. The screenshot and original fixtures use [GPL-3.0-or-later](../../LICENSE).
