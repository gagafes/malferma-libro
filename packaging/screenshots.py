#!/usr/bin/python3
"""Capture the real GTK application with an isolated demonstration library.

Run from a graphical X11 session, or with:
  xvfb-run -a -s '-screen 0 1600x1200x24' dbus-run-session -- \
    /usr/bin/python3 -B packaging/screenshots.py

Dependencies: the application's GTK4/libadwaita runtime, python3-cairo,
Xvfb (for headless capture), and ImageMagick's import command. No network,
personal library, external artwork, desktop mock-up, or modified UI is used.
Each scene runs in a fresh process with temporary XDG directories.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
# XML escaping serializes data and does not parse untrusted XML.
from xml.sax.saxutils import escape  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SKOVORODA_SCENE = "skovoroda-dark"
CHECKS = ("markdown", "fb2-dark", "rtl", "search", "preferences", "compact", "hidpi-dark")
SCENES = ("reading-light", "reading-dark", "library-light", SKOVORODA_SCENE, *CHECKS)
WIDTH, HEIGHT = 1440, 1000
POEM_SOURCE = "https://uk.wikisource.org/wiki/Сторінка:Леся_Українка._На_крилах_пісень._1892.pdf/28"
POEM = """Ні долі ні волі у ме́не нема
Зосталася тілько надія одна:

Надія вернутись ще раз на Вкраїну,
Поглянуть іще раз на рідну країну,

Поглянуть іще раз на синій Дніпро, —
Там жити, чі вмерти, мені все їдно;

Поглянуть іще раз на степ, могилки́,
В останнє згадати палкиї гадки́....

Ні долі, ні волі у мене нема,
Зосталася тілько надія одна.
"""
SKOVORODA_SOURCE = "https://skovoroda.man.gov.ua/storage/files/Povna_akademichna_zbirka_tvoriv_zbirka.pdf"
SKOVORODA_PROSE = """— Скажи, Бджоло, навіщо ти й досі збираєш мед? Плоди твоєї праці більше служать
людям, ніж тобі самій. Буває, що за мед ви платите життям. А вас багато, і всі,
мов зачаровані, летите по нього знову.

— От і порадник знайшовся! — відповіла Бджола. — Мед любить і ведмідь. Ви,
шершні, теж добуваєте його хитрощами. Якби й нас вабив самий мед, ми могли б
красти його, як часом робить і наша братія. Та нам куди радісніше збирати мед,
ніж їсти.

Поки живемо, доти й літатимемо по мед: для цього ми з’явилися на світ.
Без цієї праці навіть серед повних стільників життя було б нам за смерть.
"""
SKOVORODA_MORAL = (
    "Шершень уособлює тих, хто живе з чужої праці й дбає лише про їжу та питво. "
    "Бджола нагадує мудру людину, яка знайшла своє сродне діло. Хіба не "
    "занудьгує бджола серед повних стільників, якщо замкнути її саме тоді, "
    "коли розквітають луки?"
)


def _art(path: Path, *, cover: bool = False, variant: int = 0) -> bytes:
    """Draw original geometric artwork, never artwork from a book edition."""
    import cairo

    width, height = (360, 500) if cover else (1200, 300)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    context = cairo.Context(surface)
    palettes = (("#102e47", "#f3d999", "#388788"),
                ("#494338", "#eee1ba", "#91ad8e"),
                ("#423e63", "#eee2be", "#9a9fc3"))

    def colour(value):
        context.set_source_rgb(*(int(value[index:index + 2], 16) / 255
                                 for index in (1, 3, 5)))

    background, gold, accent = palettes[variant % len(palettes)]
    colour(background)
    context.paint()
    if cover:
        colour(gold)
        context.set_line_width(2)
        context.rectangle(23, 23, width - 46, height - 46)
        context.stroke()
        context.arc(width / 2, 190, 72, 0, 6.283185307)
        context.fill()
        colour(accent)
        context.move_to(48, 330)
        context.curve_to(100, 270, 120, 285, 180, 310)
        context.curve_to(240, 285, 260, 270, 312, 330)
        context.line_to(312, 370)
        context.curve_to(250, 330, 235, 330, 180, 350)
        context.curve_to(125, 330, 110, 330, 48, 370)
        context.close_path()
        context.fill()
        colour(gold)
        context.select_font_face("Noto Sans", cairo.FONT_SLANT_NORMAL,
                                 cairo.FONT_WEIGHT_NORMAL)
        context.set_font_size(18)
        title = ("НАДІЯ", "QUIET PAGES", "SMALL ATLAS")[variant % 3]
        extents = context.text_extents(title)
        context.move_to((width - extents.width) / 2 - extents.x_bearing, 425)
        context.show_text(title)
    else:
        colour(gold)
        context.arc(890, 95, 54, 0, 6.283185307)
        context.fill()
        colour(accent)
        context.move_to(0, 185)
        context.curve_to(260, 105, 360, 215, 590, 175)
        context.curve_to(860, 90, 980, 235, 1200, 130)
        context.line_to(1200, height)
        context.line_to(0, height)
        context.close_path()
        context.fill()
        colour(gold)
        context.set_line_width(5)
        context.move_to(0, 245)
        context.curve_to(340, 145, 490, 285, 720, 218)
        context.curve_to(940, 155, 1080, 215, 1200, 195)
        context.stroke()
    surface.write_to_png(str(path))
    return path.read_bytes()


def _epub(path: Path, title: str, author: str, chapters, cover: bytes,
          illustration: bytes | None = None, *, language="en") -> None:
    manifest = ''.join(f'<item id="c{index}" href="chapter{index}.xhtml" '
                       'media-type="application/xhtml+xml"/>'
                       for index in range(len(chapters)))
    spine = ''.join(f'<itemref idref="c{index}"/>' for index in range(len(chapters)))
    nav = ''.join(f'<li><a href="chapter{index}.xhtml">{escape(heading)}</a></li>'
                  for index, (heading, _body) in enumerate(chapters))
    package = ('<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
               'unique-identifier="book"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
               f'<dc:identifier id="book">urn:malferma-demo:{escape(path.stem)}</dc:identifier>'
               f'<dc:title>{escape(title)}</dc:title><dc:creator>{escape(author)}</dc:creator>'
               f'<dc:language>{language}</dc:language>'
               '<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>'
               f'<manifest>{manifest}<item id="nav" href="nav.xhtml" '
               'media-type="application/xhtml+xml" properties="nav"/>'
               '<item id="cover" href="cover.png" media-type="image/png" properties="cover-image"/>'
               + ('<item id="landscape" href="landscape.png" media-type="image/png"/>'
                  if illustration else '')
               + f'</manifest><spine>{spine}</spine></package>')
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", '<container version="1.0" '
                         'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                         '<rootfiles><rootfile full-path="OPS/book.opf" '
                         'media-type="application/oebps-package+xml"/></rootfiles></container>')
        archive.writestr("OPS/book.opf", package)
        archive.writestr("OPS/nav.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml" '
                         'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Contents</title>'
                         f'</head><body><nav epub:type="toc"><ol>{nav}</ol></nav></body></html>')
        for index, (heading, body) in enumerate(chapters):
            archive.writestr(f"OPS/chapter{index}.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml">'
                             f'<head><title>{escape(heading)}</title></head><body>{body}</body></html>')
        archive.writestr("OPS/cover.png", cover)
        if illustration:
            archive.writestr("OPS/landscape.png", illustration)


def _fixture_library(root: Path):
    from malferma_libro.books import load_book
    from malferma_libro.storage import Library

    library = Library()
    cover = _art(root / "nadia-cover.png", cover=True)
    landscape = _art(root / "landscape.png")
    body = '<h1>Надія</h1><p><img src="landscape.png" alt="Стилізований річковий краєвид"/></p><p>'
    body += '<br/>'.join(escape(line) for line in POEM.strip().splitlines()) + '</p>'
    notes = ('<h1>Про видання</h1><p>Леся Українка. «Надія» (1880).</p>'
             '<p>Оригінальний український текст. Ілюстрацію та обкладинку створено '
             'спеціально для демонстрації Malferma Libro; вони не належать до історичного видання.</p>')
    path = root / "Надія.epub"
    _epub(path, "Надія", "Леся Українка", [("Надія", body), ("Про видання", notes)],
          cover, landscape, language="uk")
    book = load_book(path)
    record = library.import_book(path, book)

    quiet_cover = _art(root / "quiet-cover.png", cover=True, variant=1)
    quiet = root / "Quiet Pages.fb2"
    quiet.write_text('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" '
                     'xmlns:xlink="http://www.w3.org/1999/xlink"><description><title-info>'
                     '<author><first-name>Malferma Libro</first-name><last-name>demo</last-name></author>'
                     '<book-title>Quiet Pages</book-title><lang>en</lang>'
                     '<coverpage><image xlink:href="#cover"/></coverpage></title-info></description>'
                     '<body><section><title><p>A place to read</p></title>'
                     '<p>The window is open. Somewhere outside, a branch taps softly against the wall. '
                     'There is time for another page, and then perhaps a cup of tea.</p>'
                     '<p>This is an original demonstration text for Malferma Libro.</p></section></body>'
                     '<binary id="cover" content-type="image/png">'
                     + base64.b64encode(quiet_cover).decode("ascii") + '</binary></FictionBook>',
                     encoding="utf-8")
    library.import_book(quiet)
    atlas = root / "A Small Atlas.epub"
    _epub(atlas, "A Small Atlas", "Malferma Libro demo",
          [("Lines and shapes", '<h1>Lines and shapes</h1><p>A circle marks a beginning. '
            'A line carries the eye across the page. A little space makes room for both.</p>'
            '<p>This is an original demonstration text for Malferma Libro.</p>')],
          _art(root / "atlas-cover.png", cover=True, variant=2))
    library.import_book(atlas)
    return library, record, book


def _skovoroda_library(root: Path):
    from malferma_libro.books import load_book
    from malferma_libro.storage import Library

    title = "Бджола та Шершень"
    prose = "".join(f"<p>{escape(' '.join(paragraph.splitlines()))}</p>"
                    for paragraph in SKOVORODA_PROSE.strip().split("\n\n"))
    path = root / f"{title}.fb2"
    path.write_text('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
                    '<description><title-info><author><first-name>Григорій</first-name>'
                    '<last-name>Сковорода</last-name></author>'
                    '<book-title>Байка 27</book-title><lang>uk</lang></title-info></description>'
                    f'<body><section><title><p>{title}</p></title>'
                    f'{prose}<subtitle>Сила</subtitle><p>{escape(SKOVORODA_MORAL)}</p></section>'
                    '<section><title><p>Про текст</p></title>'
                    '<p>Григорій Сковорода. «Байки Харківські», байка 27.</p>'
                    '<p>Адаптований уривок сучасною українською мовою.</p>'
                    '</section></body></FictionBook>', encoding="utf-8")
    library = Library()
    book = load_book(path)
    return library, library.import_book(path, book), book


def _pump(GLib, duration=0.1):
    deadline = time.monotonic() + duration
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        time.sleep(0.005)


def _wait(GLib, condition, message, timeout=15):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        _pump(GLib)
    if not condition():
        raise RuntimeError(message)


def _check_fixture(root, scene):
    from malferma_libro.books import load_book
    from malferma_libro.storage import Library

    library = Library()
    prose = ("Ранним утром город ещё спал. Свет падал на крыши домов, "
             "и на пустой площади открывали первое кафе. " * 4)
    if scene == "fb2-dark":
        path = root / "Morning.fb2"
        content = ('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
                   '<body><section><title><p>Утро в городе</p></title>'
                   '<epigraph><p>Город ещё спал.</p></epigraph>'
                   '<poem><stanza><v>Свет на крышах домов,</v><v>тихий шаг за окном.</v></stanza>'
                   '<stanza><v>На пустой площади утро.</v></stanza></poem>'
                   '<cite><p>В знакомом квартале открывалось первое кафе.</p></cite>'
                   + f"<p>{prose}</p>" * 10 + "</section></body></FictionBook>")
    else:
        path = root / "Morning.md"
        if scene == "rtl":
            content = "# الصباح في المدينة\n\n## الفصل الأول\n\n" + (
                "كانت المدينة هادئة في الصباح الباكر. أشرقت الشمس وفتحت المقاهي أبوابها. " * 5 + "\n\n") * 8
        else:
            content = ("[TOC]\n\n# Город\n\n## Утро\n\nCafé, café, CAFÉ.\n\n"
                       + prose * 4 + "\n\n## Утро\n\n" + (prose + "\n\n") * 8)
    path.write_text(content, encoding="utf-8")
    book = load_book(path)
    return library, library.import_book(path, book), book


def _check_wheel(window, GLib, Gtk, GdkX11):
    window.show_preferences()
    target = window.preferences_window
    _pump(GLib, 0.6)
    scale = window.page_contrast
    scroll = scale.get_ancestor(Gtk.ScrolledWindow)
    adjustment = scroll.get_vadjustment()
    valid, bounds = scale.compute_bounds(scroll)
    assert valid
    adjustment.set_value(adjustment.get_value() + bounds.get_y() - scroll.get_height() / 3)
    _pump(GLib, 0.4)
    valid, bounds = scale.compute_bounds(target)
    assert valid and 0 < bounds.get_y() < target.get_height()
    before = adjustment.get_value()
    value = scale.get_value()
    xid = GdkX11.X11Surface.get_xid(target.get_surface())
    subprocess.run(["xdotool", "mousemove", "--window", str(xid),
                    str(int(bounds.get_x() + bounds.get_width()/2)),
                    str(int(bounds.get_y() + bounds.get_height()/2)), "click", "5"],
                   check=True, timeout=5)
    _pump(GLib, 0.5)
    assert scale.get_value() == value, "Wheel changed contrast"
    assert adjustment.get_value() > before, "Preferences did not scroll"
    return target


def _capture(scene: str, output: Path) -> dict:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("GdkX11", "4.0")
    from gi.repository import Adw, Gdk, GdkX11, Gio, GLib, Gtk

    if not Gtk.init_check():
        raise RuntimeError("A graphical X11 display is required; use xvfb-run.")
    Adw.init()
    from malferma_libro import __version__
    from malferma_libro.app import ReaderApplication, ReaderWindow

    root = Path(os.environ["XDG_DATA_HOME"]).parent
    skovoroda = scene == SKOVORODA_SCENE
    language = "uk" if skovoroda else "en"
    library, record, book = _skovoroda_library(root) if skovoroda else _fixture_library(root)
    if scene in CHECKS:
        language = "ru"
        library, record, book = _check_fixture(root, scene)
        library.settings.update({"paragraph_indent": 28, "justify_text": scene != "rtl",
                                 "auto_page_layout": False, "pages_per_view": 1})
    theme = "dark" if scene.endswith("dark") else "light"
    library.settings.update({"interface_language": language, "theme": theme,
                             "interface_theme": theme, "auto_hide_header": False})
    if skovoroda:
        library.settings.update({"font_size": 26, "reader_width": 880})
    library.save()
    application = ReaderApplication()
    application.set_flags(application.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    application.register(None)
    window = ReaderWindow(application)
    try:
        compact = scene in ("compact", "hidpi-dark")
        window.set_default_size(900 if compact else 1120 if scene == "markdown" else WIDTH,
                                570 if compact else HEIGHT)
        window.present()
        _pump(GLib, 0.3)
        window.show_book(record, book)
        target = window
        if scene in CHECKS:
            window.reader_split.set_show_sidebar(True)
            _pump(GLib, 0.6)
            if compact:
                assert window.reader_split.get_collapsed(), "Expected an overlay in the compact layout"
                before = window.current_offset()
                assert window.on_key(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))
                _pump(GLib, 0.6)
                assert not window.reader_split.get_show_sidebar()
                assert window.current_offset() == before, "Closing the outline moved the reading position"
            elif scene == "preferences":
                target = _check_wheel(window, GLib, Gtk, GdkX11)
            elif scene == "search":
                window.open_search()
                window.ignore_diacritics.set_active(True)
                window.reader_search.set_text("cafe")
                _wait(GLib, lambda: len(window._book_search_report.matches) == 3, "Missing accents")
            elif scene == "markdown":
                window.header_larger.emit("clicked")
                assert len(book.outline) == 3
                _pump(GLib, 0.6)
                row = window.toc.get_row_at_index(2)
                assert row.outline_offset == book.outline[2].offset
                window.toc.emit("row-activated", row)
                _pump(GLib, 0.8)
                assert window.current_offset() > 0, "Second duplicate heading did not navigate"
                window.toc.emit("row-activated", window.toc.get_row_at_index(0))
                _pump(GLib, 0.7)
                if window.reader_split.get_collapsed():
                    window.reader_split.set_show_sidebar(False)
            elif scene == "rtl":
                assert window.toc.get_direction() == Gtk.TextDirection.RTL
            elif scene == "fb2-dark":
                assert window.buffer.get_start_iter().has_tag(window.heading_tags[0])
        elif skovoroda:
            window.reader_split.set_show_sidebar(True)
            _wait(GLib, lambda: window.text_view.get_mapped() and window.buffer.get_char_count() > 0,
                  "The demonstration prose did not finish loading")
        elif scene.startswith("library"):
            window.stack.set_visible_child_name("library")
            window.refresh_library()
            def covers_ready():
                visible = [widget for widget in window._cover_targets if widget.get_mapped()]
                return len(visible) >= 3 and all(widget.cover_loaded for widget in visible)

            _wait(GLib, covers_ready, "Visible covers did not finish loading")
        else:
            _wait(GLib, lambda: bool(window._illustration_resident),
                  "The demonstration illustration did not finish loading")
        if window._status_toast is not None:
            window._status_toast.dismiss()
        if scene != "search":
            window.set_focus(None)
        _pump(GLib, 0.7)
        # GTK's X11 client-side decorations can subtract their shadow extents
        # from the default content size. Keep the native allocation intact.
        window_width, window_height = target.get_width(), target.get_height()
        if scene not in CHECKS and not (1200 <= window_width <= WIDTH and 800 <= window_height <= HEIGHT):
            raise RuntimeError(f"Unexpected window dimensions: {window_width}×{window_height}")
        xid = GdkX11.X11Surface.get_xid(target.get_surface())
        if scene == "search":
            xid = "root"
        subprocess.run(["import", "-window", str(xid), "-strip", str(output)],
                       check=True, timeout=30)
        data = output.read_bytes()
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError("The native screenshot was not saved as PNG")
        width, height = struct.unpack(">II", data[16:24])
        scale = window.get_scale_factor()
        if compact:
            assert scale == (2 if scene == "hidpi-dark" else 1)
            assert width <= 1920 and height <= 1200
            assert window.text_view.get_mapped()
        return {"scale": scale, "file": output.name, "scene": scene, "width": width, "height": height,
                "window_width": window_width, "window_height": window_height,
                "sha256": hashlib.sha256(data).hexdigest(),
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "interface_language": language,
                "application_version": __version__, "gtk_version": '.'.join(map(str, (
                    Gtk.get_major_version(), Gtk.get_minor_version(), Gtk.get_micro_version()))),
                "libadwaita_version": '.'.join(map(str, (
                    Adw.get_major_version(), Adw.get_minor_version(), Adw.get_micro_version())))}
    finally:
        window.close()
        _pump(GLib, 0.1)
        application.quit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "screenshots",
                        help="Destination directory (default: docs/screenshots)")
    parser.add_argument("--scene", choices=SCENES, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    sys.path.insert(0, str(ROOT / "src"))
    output = arguments.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if arguments.scene:
        print(json.dumps(_capture(arguments.scene, output / f"{arguments.scene}.png"), ensure_ascii=False))
        return 0
    if shutil.which("import") is None:
        parser.error("ImageMagick's import command is required (Debian package: imagemagick)")
    captures = []
    failed = []
    for scene in SCENES:
        with tempfile.TemporaryDirectory(prefix="malferma-screenshot-") as temporary:
            root = Path(temporary)
            environment = os.environ.copy()
            environment.update({"XDG_DATA_HOME": str(root / "data"),
                                "XDG_CONFIG_HOME": str(root / "config"),
                                "XDG_CACHE_HOME": str(root / "cache"),
                                "XDG_RUNTIME_DIR": str(root / "runtime"),
                                "GDK_BACKEND": "x11", "GDK_SCALE": "1",
                                "GDK_DPI_SCALE": "1", "GSK_RENDERER": "cairo",
                                "GSETTINGS_BACKEND": "memory", "GTK_CSD": "1",
                                "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "LANGUAGE": "en"})
            environment.pop("GTK_THEME", None)
            environment["GDK_SCALE"] = "2" if scene == "hidpi-dark" else "1"
            (root / "runtime").mkdir(mode=0o700)
            # Scene is one of the literal SCENES names and is passed without a shell.
            result = subprocess.run(  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args
                [sys.executable, "-B", str(Path(__file__).resolve()),  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args
                                     "--scene", scene, "--output", str(output)],
                                    env=environment, capture_output=True, text=True, timeout=60)
            if result.returncode:
                sys.stderr.write(result.stdout + result.stderr)
                failed.append(scene)
                continue
            captures.append(json.loads(result.stdout.strip().splitlines()[-1]))
            print(f"Captured {scene}.png", flush=True)
    manifest = {"capture_method": "Unaltered native X11 window captured with ImageMagick import",
                "screenshots": captures,
                "content": {"poem": "Леся Українка. Надія (1880), original Ukrainian text",
                            "poem_source": POEM_SOURCE,
                            "poem_license": "Public domain (author died in 1913)",
                            "skovoroda": "Григорій Сковорода. Бджола та Шершень, adapted excerpt in Ukrainian",
                            "skovoroda_source": SKOVORODA_SOURCE,
                            "demo_prose_and_artwork": "Original fixtures generated by packaging/screenshots.py",
                            "demo_license": "GPL-3.0-or-later"}}
    (output / "capture-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
