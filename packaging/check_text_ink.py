#!/usr/bin/python3
"""Check a Cyrillic glyph's actual ink in the native X11 reading view.

Run under Xvfb with ImageMagick, as for packaging/screenshots.py.
SPDX-License-Identifier: GPL-3.0-or-later
"""

import argparse
from html import escape
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from screenshots import _epub, _pump, _wait

FAMILY = "Malferma Test Serif"
SAMPLE = (
    "Паладин и рыцари читали примечания, потом продолжали путь. "
    "Роман с предисловием и сносками остался в библиотеке. "
)


def _check_top_stroke(window, image, gi_modules):
    GdkPixbuf, Graphene, Gtk = gi_modules
    view = window.text_view
    buffer = view.get_buffer()
    found = buffer.get_start_iter().forward_search("Вернуться", Gtk.TextSearchFlags.TEXT_ONLY, None)
    if found is None:
        raise AssertionError("The test link is absent from the reader")
    rect = view.get_iter_location(found[0])
    x, y = view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, rect.x, rect.y)
    ok, origin = view.compute_point(window, Graphene.Point().init(x, y))
    if not ok or not 8 <= rect.width <= 16:
        raise AssertionError(f"Unexpected glyph allocation: width={rect.width}, height={rect.height}")
    scale = view.get_scale_factor()
    pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(image))
    data = pixbuf.get_pixels()
    stride, channels = pixbuf.get_rowstride(), pixbuf.get_n_channels()

    def ink(x1, y1):
        offset = y1 * stride + x1 * channels
        return sum(data[offset:offset + 3]) < 3 * 170

    surface_x, surface_y = window.get_surface_transform()
    x0 = round((origin.x + surface_x) * scale)
    y0 = round((origin.y + surface_y) * scale)
    width, height = rect.width * scale, rect.height * scale
    if not (0 <= x0 < x0 + width <= pixbuf.get_width() and 0 <= y0 < y0 + height <= pixbuf.get_height()):
        raise AssertionError("The glyph is outside the visible page")
    # В has a left stem and a top bowl. Use the stem to locate the first row
    # of ink; a missing top stroke leaves the centre empty for several rows.
    first = next((y1 for y1 in range(y0, y0 + height // 2)
                  if any(ink(x1, y1) for x1 in range(x0, x0 + max(2, width // 3)))), None)
    if first is None or not any(
        ink(x1, y1) for y1 in range(first, first + 2 * scale)
        for x1 in range(x0 + width // 3, x0 + (7 * width + 11) // 12)
    ):
        raise AssertionError("Cyrillic В is missing its upper stroke in the actual GTK render")


def _run(profile, output, pages):
    # Register exactly the shipped font under a different family to exercise
    # the system/imported font path without any additional font dependency.
    import gi

    for name in ("Gtk", "GdkX11"):
        gi.require_version(name, "4.0")
    gi.require_version("Adw", "1")
    from malferma_libro.appearance import _FONT_DIRECTORY, register_fonts

    fonts = profile / "fonts"
    fonts.mkdir()
    font = fonts / "InkFixture.ttf"
    shutil.copyfile(_FONT_DIRECTORY / "LiberationSerif-Regular.ttf", font)
    configuration = profile / "fonts.conf"
    configuration.write_text(f"""<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
 <include>/etc/fonts/fonts.conf</include>
 <dir>{escape(str(fonts))}</dir>
 <match target="scan">
  <test name="file" compare="eq"><string>{escape(str(font))}</string></test>
  <edit name="family" mode="assign_replace"><string>{FAMILY}</string></edit>
 </match>
</fontconfig>""", encoding="utf-8")
    os.environ["FONTCONFIG_FILE"] = str(configuration)
    os.environ["XDG_DATA_HOME"] = str(profile / "data")
    os.environ["XDG_CACHE_HOME"] = str(profile / "cache")
    if not register_fonts():
        raise AssertionError("Bundled fonts could not be registered")
    from gi.repository import Adw, GdkPixbuf, GdkX11, Gio, GLib, Graphene, Gtk
    if not Gtk.init_check():
        raise RuntimeError("Run this regression on an X11 display")
    Adw.init()
    from malferma_libro.app import ReaderApplication
    from malferma_libro.books import load_book
    from malferma_libro.storage import Library

    source = profile / "ink.epub"
    body = '<p><a href="#note">Вернуться</a></p><h2 id="note">3</h2>' + f"<p>{SAMPLE * 18}</p>"
    _epub(source, "Glyph ink", "Reading test", [("Примечания", body)], b"", language="ru")
    book = load_book(source)
    library = Library()
    library.settings.update({"font_family": f"family:{FAMILY}", "font_size": 18,
                             "auto_page_layout": False, "reader_width": 1300, "pages_per_view": pages,
                             "reader_margin": 20, "reader_page_color": "#e2e2e2",
                             "auto_hide_header": False, "interface_theme": "dark",
                             "justify_text": True, "line_spacing": 1.7})
    record = library.import_book(source, book)
    application = ReaderApplication()
    application.set_flags(application.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    application.register(None)
    application.activate_window(restore=False)
    window = application.window
    try:
        window.set_default_size(1082, 762)
        window.show_book(record, book)
        window.reader_split.set_show_sidebar(False)
        window.set_focus(None)
        _wait(GLib, lambda: window.text_view.get_mapped() and not window._restoring,
              "Book did not finish opening")
        _pump(GLib, 0.5)
        context = window.text_view.get_pango_context()
        font = context.load_font(context.get_font_description())
        if font is None or font.describe().get_family() != FAMILY:
            raise AssertionError("Reader substituted the test font")
        if window.reading_spread_size() != pages:
            raise AssertionError("Reader did not enter the requested page layout")
        xid = GdkX11.X11Surface.get_xid(window.get_surface())
        subprocess.run(["import", "-window", str(xid), str(output)], check=True, timeout=15)
        _check_top_stroke(window, output, (GdkPixbuf, Graphene, Gtk))
    finally:
        window.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pages", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="malferma-ink-") as directory:
        _run(Path(directory), args.output.resolve(), args.pages)
    print("Cyrillic В: upper stroke present in the native reader")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
