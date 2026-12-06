# Screenshots

[`reading-dark.png`](reading-dark.png) shows Malferma Libro 0.5.0 on Debian 13. It is a native GTK window captured under X11 at 100% scale with a demo book. See [capture metadata](capture-manifest.json).

Run **Capture screenshots** in [GitHub Actions](https://github.com/gagafes/malferma-libro/actions/workflows/screenshots.yml) to generate the full set. To capture locally, install the reader's dependencies and `python3-cairo xvfb xauth dbus-x11 imagemagick adwaita-icon-theme fonts-noto-core`, then run:

```sh
xvfb-run -a -s '-screen 0 1920x1200x24' dbus-run-session -- \
  /usr/bin/python3 -B packaging/screenshots.py --output /tmp/malferma-libro-screenshots
```

The [capture script](../../packaging/screenshots.py) uses a temporary library and contains the demo material and source citations. The screenshot and original fixtures use [GPL-3.0-or-later](../../LICENSE).
