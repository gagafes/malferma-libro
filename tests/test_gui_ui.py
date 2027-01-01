"""Native UI checks; run with RUN_GUI_TESTS=1 under a graphical display.

These exercise real GTK widgets and allocations rather than matching source
text. An unavailable GTK runtime/display is reported as a skip.
"""

import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch


def descendants(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from descendants(child)
        child = child.get_next_sibling()


def widget_geometry(widget, relative_to):
    """Expose native allocation details when a layout assertion fails in CI."""
    valid, bounds = widget.compute_bounds(relative_to)
    return {
        "visible": widget.get_visible(), "mapped": widget.get_mapped(),
        "size": (widget.get_width(), widget.get_height()),
        "bounds": (bounds.get_x(), bounds.get_y(), bounds.get_width(), bounds.get_height())
                  if valid else None,
    }


def direct_children(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


def widget_measure(widget, orientation):
    minimum, natural, _minimum_baseline, _natural_baseline = widget.measure(orientation, -1)
    details = {"type": type(widget).__name__, "minimum": minimum, "natural": natural}
    for attribute in ("get_text", "get_label"):
        getter = getattr(widget, attribute, None)
        if getter is not None:
            details[attribute.removeprefix("get_")] = getter()
            break
    return details


class ReaderInterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("RUN_GUI_TESTS") != "1":
            raise unittest.SkipTest("Set RUN_GUI_TESTS=1 to exercise the native GTK interface")
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw, Gdk, GLib, Gtk, Pango
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(f"Native GTK/libadwaita unavailable: {error}") from error
        if not Gtk.init_check():
            raise unittest.SkipTest("Native GTK requires a graphical display")
        Adw.init()
        cls.Gdk, cls.GLib, cls.Gtk, cls.Pango = Gdk, GLib, Gtk, Pango
        from malferma_libro.app import ReaderApplication, ReaderWindow
        cls.ReaderWindow = ReaderWindow
        cls.application = ReaderApplication()
        cls.application.register(None)

    @classmethod
    def tearDownClass(cls):
        cls.application.quit()

    def setUp(self):
        from malferma_libro.storage import Library
        self.temporary = tempfile.TemporaryDirectory(prefix="malferma-ui-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.library = Library(self.root / "library")
        with patch("malferma_libro.app.Library", return_value=self.library):
            self.window = self.ReaderWindow(self.application)
        self.window.present()
        self.pump()
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window.close()
        self.pump(0.05)

    def pump(self, duration=0.15):
        deadline = time.monotonic() + duration
        context = self.GLib.MainContext.default()
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            time.sleep(0.005)

    def wait_for(self, condition, message, duration=4):
        deadline = time.monotonic() + duration
        context = self.GLib.MainContext.default()
        while not condition():
            if time.monotonic() >= deadline:
                self.fail(message)
            if not context.iteration(False):
                time.sleep(0.005)

    def open_text_book(self, author="", repetitions=100):
        from malferma_libro.books import Book, Chapter
        book = Book("Interface fixture", author, [Chapter("One", "Reading text. " * repetitions)], "TXT")
        path = self.root / "fixture.txt"
        path.write_text(book.chapters[0].text)
        record = self.library.import_book(path, book)
        self.window.show_book(record, book)
        self.pump()

    def test_symbolic_controls_with_incomplete_icon_themes(self):
        # Use the application's actual search paths without changing desktop
        # settings. A missing theme exercises hicolor even on Adwaita-only CI.
        Gtk = self.Gtk
        theme = Gtk.IconTheme.new()
        theme.set_search_path(Gtk.IconTheme.get_for_display(self.window.get_display()).get_search_path())
        for desktop in ("breeze", "breeze-dark", "Adwaita", "missing-test-theme"):
            theme.set_theme_name(desktop)
            for name in ("preferences-desktop-appearance", "preferences-desktop-keyboard-shortcuts",
                         "selection-mode", "view-paged", "view-list", "view-reveal", "view-filter",
                         "image-x-generic", "text-x-generic", "libro-library", "libro-quotes",
                         "libro-statistics"):
                icon = name + "-symbolic"
                for size, scale in ((16, 1), (22, 1), (16, 2)):
                    with self.subTest(theme=desktop, icon=icon, size=size, scale=scale):
                        paintable = theme.lookup_icon(icon, None, size, scale, Gtk.TextDirection.LTR,
                                                      Gtk.IconLookupFlags(0))
                        self.assertEqual(paintable.get_icon_name(), icon)
                        self.assertTrue(paintable.is_symbolic())

    def test_direct_pdf_export_and_cancel(self):
        from gi.repository import Gio
        from malferma_libro.books import load_book
        from malferma_libro.pdf_export import export_pdf, suggested_name
        from malferma_libro.tasks import OperationToken, TaskCancelled
        from test_formats import write_pdf

        self.open_text_book(repetitions=800)
        window = self.window
        window.apply_interface_language("ru")
        self.assertEqual(suggested_name("Автор / Книга.PDF"), "Автор _ Книга.pdf")
        target = self.root / "Моя книга"
        with patch("malferma_libro.pdf_export.Gtk.FileChooserNative") as factory:
            chooser = factory.return_value
            chooser.get_file.return_value = Gio.File.new_for_path(str(target))
            for response in (self.Gtk.ResponseType.CANCEL, self.Gtk.ResponseType.ACCEPT):
                window.lookup_action("save-pdf").activate(None)
                self.assertEqual(factory.call_args.kwargs["title"], "Сохранить в PDF…")
                chooser.set_current_name.assert_called_with("Interface fixture.pdf")
                chooser.connect.call_args.args[1](chooser, response)
                self.assertIsNone(window._native_chooser)
                if response == self.Gtk.ResponseType.CANCEL:
                    self.assertFalse(target.with_suffix(".pdf").exists())
            for _ in range(120):
                if not window._tasks:
                    break
                self.pump(.05)
        self.assertGreater(load_book(target.with_suffix(".pdf")).page_document.page_count, 1)
        original = write_pdf(self.root / "original.pdf")
        book = load_book(original)
        before = original.read_bytes()
        args = book, book.page_document, self.library.settings, original
        copy = self.root / "copy.PDF"
        export_pdf(*args, copy)
        self.assertEqual(copy.read_bytes(), before)
        with self.assertRaises(ValueError):
            export_pdf(*args, original, replace=True)
        with self.assertRaises(FileExistsError):
            export_pdf(*args, target, replace=True)
        token = OperationToken()
        token.add_progress_callback(lambda *_: token.cancel())
        copy.write_bytes(b"old")
        with self.assertRaises(TaskCancelled):
            export_pdf(*args, copy, token, replace=True)
        self.assertEqual(copy.read_bytes(), b"old")
        self.assertEqual(original.read_bytes(), before)
        self.assertFalse(list(self.root.glob(".libro-*")))

    def test_timer_visibility_and_print_preview(self):
        from malferma_libro.storage import Library
        self.open_text_book(repetitions=800)
        w = self.window
        w.apply_interface_language("ru")
        w.arm_sleep_timer(0, 15, False)
        w.reader_element_switches["sleep_timer"].set_active(False)
        self.pump()
        self.assertFalse(w.sleep_button.get_visible())
        self.assertIn("sleep_timer", Library(self.library.root).settings["hidden_reader_elements"])
        self.assertIsNotNone(w.sleep_timer)
        w.lookup_action("sleep-timer").activate(None)
        self.assertIsNotNone(w.sleep_window)
        w.sleep_window.close()
        w.reader_element_switches["sleep_timer"].set_active(True)
        self.assertTrue(w.sleep_button.get_visible())
        self.assertTrue(w.key_controller.emit("key-pressed", self.Gdk.KEY_p, 0,
                                               self.Gdk.ModifierType.CONTROL_MASK))
        self.pump()
        win = next(x for x in self.Gtk.Window.get_toplevels()
                   if x.get_transient_for() is w and x.get_title() == "Предпросмотр печати")
        preview = win.preview
        picture = preview.picture
        for page in (1, 2):
            for _ in range(60):
                if picture.get_paintable() is not None:
                    break
                self.pump(.1)
            self.assertIsNotNone(picture.get_paintable(), preview.status.get_label())
            self.assertTrue(preview.submit.get_sensitive())
            if page == 1:
                preview.forward.emit("clicked")
        win.close()

    def test_print_vector_range_and_crop(self):
        import subprocess
        from malferma_libro.books import load_book
        from malferma_libro.printing import Sheets, Options
        from malferma_libro.pdf_export import export_pdf
        from test_formats import write_pdf

        source = write_pdf(self.root / "vector.pdf")
        book = load_book(source)
        args = book, book.page_document, self.library.settings
        sheets = Sheets(*args, options=Options(paper="A5", dpi=0), position=(1, 0))
        sheets.select(current=True)
        self.assertEqual(sheets.sides, [(1,)])
        target = export_pdf(*args, source, self.root / "only.pdf", prepared=sheets)
        text = subprocess.check_output(["pdftotext", str(target), "-"]).decode()
        # Poppler can infer a space after the initial S with substitute fonts.
        self.assertEqual("".join(text.split()), "Secondpage")
        self.assertEqual(load_book(target).page_document.page_count, 1)
        from malferma_libro.print_ui import quote_book
        quotes = quote_book([(dict(title="PDF", author="", path=str(source)),
                              dict(chapter=1, box=[0, 0, .6, .4], text="", note="Caption"))], None)
        self.assertTrue(quotes.chapters[0].images)
        self.assertTrue(Sheets(quotes, None, self.library.settings).preview(0))
        sheets = Sheets(*args, options=Options(region=(1, (0, 0, .6, .4), 90), dpi=150))
        self.assertEqual(sheets.count, 1)
        self.assertTrue(sheets.preview(0).startswith(b"\x89PNG"))
        target = export_pdf(*args, source, self.root / "crop.pdf", prepared=sheets)
        self.assertEqual(subprocess.check_output(["pdftotext", str(target), "-"]).strip(), b"")

    def test_print_booklet_notes_and_chapters(self):
        import subprocess
        from malferma_libro.books import Book, Chapter, Footnote, load_book
        from malferma_libro.printing import Sheets, Options
        from malferma_libro.pdf_export import export_pdf

        chapters = [Chapter("Header", f"Текст {i}[1]", footnotes=[Footnote(7, 10, f"Note{i}")])
                    for i in range(6)]
        book = Book("Book", "Author", chapters, "EPUB")
        args = book, None, self.library.settings
        sheets = Sheets(*args, options=Options(booklet=True, header=True, numbers=True, notes=True,
                                                binding=6, chapters=(0, 2, 3, 5)))
        self.assertEqual(sheets.sides, [(3, 0), (1, 2)])
        target = export_pdf(*args, None, self.root / "fold.pdf", prepared=sheets)
        text = subprocess.check_output(["pdftotext", "-layout", str(target), "-"]).decode().split("\f")
        self.assertLess(text[0].index("Note5"), text[0].index("Note0"))
        self.assertLess(text[1].index("Note2"), text[1].index("Note3"))
        self.assertNotIn("Note1", str(text))
        self.assertIn("Author", text[1])
        self.assertEqual(load_book(target).page_document.page_count, 2)
        long = Chapter("Long", "One[1] " + "abc " * 1000, footnotes=[Footnote(3, 6, "long " * 3000)])
        sheets = Sheets(Book("Test", "", [long], "TXT"), None, self.library.settings,
                        options=Options(notes=True, paper="A5"))
        self.assertGreater(sum(bool(f) for f in sheets.footers), 1)
        for page, footer in zip(sheets.pages, sheets.footers):
            bottom = page[-1][0] + page[-1][1].height if page else sheets.top
            self.assertLessEqual(bottom + sum(line.height for line in footer), sheets.bottom + .01)

    def test_print_controls_and_fragments(self):
        from malferma_libro.print_ui import show_preview, print_quotes, print_image
        from malferma_libro.illustrations import InlineImage, validate_illustration
        from test_formats import png

        self.open_text_book(repetitions=200)
        w = self.window

        def wait_preview():
            self.pump(.4)
            win = next(x for x in self.Gtk.Window.get_toplevels() if getattr(x, "preview", None))
            v = win.preview
            for _ in range(100):
                if v.export.get_sensitive():
                    break
                self.pump(.05)
            self.assertTrue(v.export.get_sensitive(), v.status.get_label())
            self.assertIsNotNone(v.picture.get_paintable())
            return v

        show_preview(w)
        v = wait_preview()
        v.scope.set_selected(4)
        v.booklet.set_active(True)
        v.header.set_active(True)
        v.economy.set_active(True)
        v = wait_preview()
        self.assertTrue(v.sheets.options.duplex)
        self.assertEqual(v.sheets.options.chapters, (w.chapter_index,))
        self.assertTrue(v.sheets.options.booklet)
        v.scope.set_selected(2)
        v.range.set_text("0")
        self.pump(.8)
        self.assertFalse(v.submit.get_sensitive())
        v.range.set_text("1")
        v = wait_preview()
        self.assertEqual(v.sheets.sides, [(None, 0), (None, None)])
        v.win.close()
        w.buffer.select_range(w.buffer.get_start_iter(), w.buffer.get_iter_at_offset(25))
        w.print_selected_text()
        v = wait_preview()
        self.assertEqual(len(v.book.chapters[0].text), 25)
        v.win.close()
        print_image(w, w, InlineImage(0, validate_illustration(png(80, 90))))
        v = wait_preview()
        self.assertEqual(v.sheets.pages[0][0][1].style, "image")
        v.win.close()
        print_quotes(w, w, [(w.record, dict(chapter=0, text="quotation", note="annotation"))])
        v = wait_preview()
        self.assertIn("annotation", v.book.chapters[0].text)
        v.win.close()

    def test_print_text_and_fixed_books_to_pdf(self):
        import subprocess
        import zipfile
        from test_formats import png, write_pdf
        from malferma_libro.books import load_book
        from malferma_libro.printing import Sheets
        from malferma_libro.pdf_export import export_pdf

        text = self.root / "sample.txt"
        text.write_text(" ".join(f"word{i:04d}" for i in range(1000)))
        comic = self.root / "book.cbz"
        with zipfile.ZipFile(comic, "w") as archive:
            archive.writestr("a.png", png(30, 40))
        djvu = self.root / "page.djvu"
        ppm = self.root / "page.ppm"
        ppm.write_bytes(b"P6\n80 120\n255\n" + bytes(80 * 120 * 3))
        subprocess.run(["c44", str(ppm), str(djvu)], check=True, timeout=15)
        pdf = write_pdf(self.root / "original.pdf")
        for path in (text, pdf, comic, djvu):
            with self.subTest(format=path.suffix):
                original = path.read_bytes()
                book = load_book(path)
                sheets = Sheets(book, book.page_document, self.library.settings)
                self.assertTrue(sheets.preview(0).startswith(b"\x89PNG"))
                out = self.root / (path.name + ".printed.pdf")
                result = sheets.print_dialog(self.window, 0, export=out)
                self.assertEqual(result, self.Gtk.PrintOperationResult.APPLY)
                printed = load_book(out)
                self.assertEqual(printed.page_document.page_count, sheets.count)
                direct = export_pdf(book, book.page_document, self.library.settings, path,
                                    self.root / (path.name + ".direct.pdf"))
                self.assertEqual(load_book(direct).page_document.page_count, sheets.count)
                if path == text:
                    actual = subprocess.check_output(["pdftotext", str(direct), "-"]).decode()
                    self.assertEqual(actual.split(), text.read_text().split())
                self.assertEqual(path.read_bytes(), original)
                if path == text:
                    actual = subprocess.check_output(["pdftotext", str(out), "-"]).decode()
                    self.assertEqual(actual.split(), text.read_text().split())
                else:
                    self.assertEqual(sheets.count, book.page_document.page_count)
        book = load_book(pdf)
        book.page_document.print_allowed = False
        with self.assertRaises(ValueError):
            Sheets(book, book.page_document, self.library.settings)

    def test_statistics_compact_calendar_and_retry(self):
        from malferma_libro.storage import _CommittedSaveError, Library
        w = self.window
        w.meter.pending = {"2025-01-01": [42, 0, 0]}
        with patch.object(w, "show_error") as error:
            with patch.object(self.library, "save", side_effect=OSError("disk full")):
                self.assertFalse(w.flush_statistics())
            self.assertTrue(w.meter.pending)
            self.assertFalse(self.library.reading_stats)
            save = self.library.save

            def committed():
                save()
                raise _CommittedSaveError(OSError("sync failed"))

            with patch.object(self.library, "save", side_effect=committed):
                self.assertFalse(w.flush_statistics())
            self.assertEqual(error.call_count, 2)
        self.assertFalse(w.meter.pending)
        self.assertTrue(w.flush_statistics(45))
        self.assertEqual(Library(self.library.root).reading_stats["days"]["2025-01-01"][0], 42)
        w.apply_interface_language("ru")
        w.show_statistics()
        win = w.stats_window
        settings = win.get_settings()
        self.addCleanup(settings.set_property, "gtk-font-name", settings.get_property("gtk-font-name"))
        settings.set_property("gtk-font-name", "DejaVu Sans 12")
        for width in (375, 700, 375):
            win.set_default_size(width, 600)
            self.pump(.25)
            scroll = next(x for x in descendants(win) if isinstance(x, self.Gtk.ScrolledWindow))
            h = scroll.get_hadjustment()
            self.assertLessEqual(h.get_upper(), h.get_page_size() + 1)
        days = [x for x in descendants(win) if x.has_css_class("stats-day")]
        self.assertGreaterEqual(len(days), 28)
        days[-1].emit("clicked")
        self.assertEqual([x for x in days if x.has_css_class("chosen")], [days[-1]])
        amount = next(x for x in descendants(win) if isinstance(x, self.Gtk.SpinButton))
        amount.set_value(55)
        submit = next(x for x in descendants(win) if x.has_css_class("suggested-action"))
        submit.emit("clicked")
        self.assertIsNone(w.stats_window)
        self.assertEqual(Library(self.library.root).reading_stats["goal"], 55)

    def test_statistics_languages(self):
        from malferma_libro.i18n import SUPPORTED_LANGUAGES, translation_for
        w = self.window
        for code in SUPPORTED_LANGUAGES:
            w.apply_interface_language(code)
            w.show_statistics()
            self.assertEqual(w.stats_window.get_title(), translation_for(code).gettext("My statistics"))
            grid = next(x for x in descendants(w.stats_window) if isinstance(x, self.Gtk.Grid))
            self.assertIsNotNone(grid.get_child_at(6, 0))
            w.stats_window.close()
        w.apply_interface_language("en")

    def test_statistics_goal_and_activity(self):
        from malferma_libro.storage import Library
        self.open_text_book(repetitions=800)
        w = self.window
        w.apply_interface_language("ru")
        self.pump(2.9)
        w.lookup_action("statistics").activate(None)
        self.pump()
        win = w.stats_window
        self.assertEqual(win.get_title(), "Моя статистика")
        spin = next(x for x in descendants(win) if isinstance(x, self.Gtk.SpinButton))
        spin.set_value(75)
        next(x for x in descendants(win) if isinstance(x, self.Gtk.Button) and x.get_label() == "‹").emit("clicked")
        save = next(x for x in descendants(win) if isinstance(x, self.Gtk.Button)
                    and x.has_css_class("suggested-action"))
        save.emit("clicked")
        self.pump()
        self.assertIsNone(w.stats_window)
        stats = Library(self.library.root).reading_stats
        self.assertEqual(stats["goal"], 75)
        self.assertGreater(sum(day[0] for day in stats["days"].values()), 0)
        w.stack.set_visible_child_name("library")
        self.pump(2.2)
        w.flush_statistics()
        self.assertEqual(self.library.reading_stats, stats)

    def test_shelves_and_quote_roundtrip(self):
        from malferma_libro.i18n import _

        self.open_text_book()
        w = self.window
        w.buffer.select_range(w.reader_iter_at_offset(0), w.reader_iter_at_offset(12))
        w.quote_at(w.text_view, 140, 50, w.record, 0)
        self.pump()
        pop = w.quote_pop
        self.assertTrue(pop.get_mapped())
        next(x for x in descendants(pop) if isinstance(x, self.Gtk.Entry)).set_text("Memo")
        controls = [x for x in descendants(pop) if isinstance(x, self.Gtk.Button)]
        controls[2].emit("clicked")
        self.pump()
        quote = w.record["quotes"][0]
        self.assertEqual((quote["text"], quote["note"], quote["color"]), ("Reading text", "Memo", 2))
        w.display_chapter(0, 0)
        self.pump()
        self.assertTrue(w.reader_iter_at_offset(3).has_tag(w.quote_tags[2]))
        w.stack.set_visible_child_name("library")
        self.pump()
        w.edit_shelf()
        self.pump()
        def popup():
            return next(x for x in self.Gtk.Window.get_toplevels()
                        if x.get_transient_for() is w and x.get_visible())
        editor = popup()
        inputs = [x for x in descendants(editor) if isinstance(x, self.Gtk.Entry)]
        inputs[0].set_text("Test")
        inputs[-1].set_text("1")
        editor.get_default_widget().emit("clicked")
        self.pump()
        self.assertEqual(self.library.shelves[0]["rules"], {"quotes": "1"})
        self.assertEqual(w.library_list.get_first_child().book_id, w.record["id"])
        w.quote_list()
        self.pump()
        quotes = popup()
        text = next(x for x in descendants(quotes)
                    if isinstance(x, self.Gtk.Label) and x.get_text() == "Memo")
        quote_button = text.get_ancestor(self.Gtk.Button)
        quote_button.emit("clicked")
        menu = next(x for x in descendants(quote_button) if isinstance(x, self.Gtk.Popover))
        self.wait_for(menu.get_mapped, "Quote actions did not open")
        go = next(x for x in descendants(menu) if isinstance(x, self.Gtk.Button)
                  and x.get_label() == _("Go to quote"))
        go.emit("clicked")
        self.wait_for(lambda: w.stack.get_visible_child_name() == "reader",
                      "Going to the quote did not return to the reader")
        self.assertTrue(w.reader_iter_at_offset(4).has_tag(w.quote_tags[2]))

    def test_sleep_timer_clock_and_live_languages(self):
        from datetime import datetime
        from malferma_libro.i18n import SUPPORTED_LANGUAGES, translation_for
        from malferma_libro.sleep_timer import next_alarm
        self.assertEqual(next_alarm(datetime(2026, 12, 31, 23, 57), 0, 5), datetime(2027, 1, 1, 0, 5))
        self.open_text_book()
        w = self.window
        for code in SUPPORTED_LANGUAGES:
            w.apply_interface_language(code)
            self.assertEqual(w.sleep_button.get_tooltip_text(), translation_for(code).gettext("Sleep timer"))
        w.apply_interface_language("en")
        w.arm_sleep_timer(1, 20*60+10, False)
        with patch("malferma_libro.sleep_timer.time.time", return_value=w.sleep_timer.deadline + 1):
            self.assertTrue(w.sleep_due())
        self.assertIsNone(w.sleep_timer)
        self.assertFalse(w.record["bookmarks"])

    def test_sleep_timer_stops_scroll_and_saves_bookmark(self):
        from malferma_libro.sleep_timer import elapsed_clock
        self.open_text_book(repetitions=800)
        w = self.window
        self.assertTrue(w.sleep_button.get_mapped())
        w.sleep_button.emit("clicked")
        self.pump()
        box = w.sleep_window.get_child()
        box.get_last_child().get_last_child().emit("clicked")
        self.assertEqual(w.sleep_timer.value, 30)
        w.toggle_auto_scroll()
        self.assertIsNotNone(w._auto_scroll_tick)
        with patch("malferma_libro.sleep_timer.elapsed_clock", return_value=elapsed_clock()+1810):
            self.pump(.6)
        self.assertIsNone(w._auto_scroll_tick)
        self.assertIsNone(w.sleep_timer)
        self.assertIsNone(w.sleep_source)
        self.assertEqual(len(w.record["bookmarks"]), 1)
        w.sample_reading()
        self.assertIsNone(w.meter.last)
        self.assertFalse(w.meter.pending)
        w.arm_sleep_timer(0, 1, True)
        w.show_sleep_timer()
        w.sleep_window.get_child().get_last_child().get_first_child().emit("clicked")
        self.assertIsNone(w.sleep_timer)
        self.assertIsNone(w.sleep_source)

    def test_sleep_timer_boundaries_and_pending_voice(self):
        from malferma_libro.books import Book, Chapter
        from malferma_libro.reading_state import REFERENCE_PAGE_CHARS
        w = self.window
        path = self.root / "chapters.txt"
        path.write_text("Test")
        book = Book("Timer", "", [Chapter("A", "A " * REFERENCE_PAGE_CHARS), Chapter("B", "B")], "TXT")
        w.show_book(self.library.import_book(path, book), book)
        self.pump()
        w.arm_sleep_timer(2, 1, False)
        w._speech_book = w.record["id"], 0
        w._speech_completion_intent = w._speech_intent
        w.speech_finished()
        self.assertIsNone(w.sleep_timer)
        self.assertEqual(w.chapter_index, 0)
        self.assertEqual(w.record["bookmarks"], [])
        w._speech_offset = 0
        w.arm_sleep_timer(3, 1, True)
        w.speech_range(REFERENCE_PAGE_CHARS, REFERENCE_PAGE_CHARS+3)
        self.assertIsNone(w.sleep_timer)
        self.assertEqual(w.record["bookmarks"][0]["offset"], REFERENCE_PAGE_CHARS)
        w.speech_finished()
        self.assertEqual(w.chapter_index, 0)
        w.arm_sleep_timer(1, 120, False)
        w.clear_open_book()
        self.assertIsNone(w.sleep_source)

    def test_reader_typography_and_wheel(self):
        self.open_text_book()
        w = self.window
        before = w.font_size.get_value()
        w.header_larger.emit("clicked")
        self.assertGreater(w.font_size.get_value(), before)
        w.header_smaller.emit("clicked")
        self.assertEqual(before, w.font_size.get_value())
        for widget in (w.font_size, w.indent_size, w.reader_margin, w.brightness, w.page_contrast):
            for controller in widget.observe_controllers():
                if isinstance(controller, self.Gtk.EventControllerScroll):
                    self.assertEqual(controller.get_propagation_phase(), self.Gtk.PropagationPhase.NONE)
        w.indent_size.set_value(30)
        w.justify_switch.set_active(True)
        self.pump()
        tag = w._reader_direction_tags["ltr"]
        self.assertEqual(tag.props.indent, 30)
        self.assertEqual(tag.props.justification, self.Gtk.Justification.FILL)
        w.set_book_direction(True)
        self.assertEqual(w.toc.get_direction(), self.Gtk.TextDirection.RTL)

    def test_automatic_line_width_follows_font_and_keeps_saved_passage(self):
        window = self.window
        # The GUI test starts ReaderWindow directly, bypassing the launcher
        # that registers bundled fonts before GTK starts. Without registration,
        # a minimal Debian image substitutes Noto for Liberation Serif.
        window.reload_reader_fonts()
        self.open_text_book(repetitions=2000)
        window.set_default_size(1200, 720)
        window.page_layout_options[0].set_active(True)
        window.auto_text_layout_switch.set_active(True)
        window.reader_width.set_value(1200)
        view = window.text_view

        def column_width():
            return view.get_width() - view.get_left_margin() - view.get_right_margin()

        def select_font(key, family):
            window.font_selector.set_selected(window.font_keys.index(key))
            self.pump(0.55)
            context = view.get_pango_context()
            resolved = context.load_font(context.get_font_description())
            self.assertEqual(resolved.describe().get_family(), family)

        select_font("notoserif", "Noto Serif")
        window.restore_position(6000)
        self.pump(0.55)
        anchor = window.current_offset()
        regular = column_width()
        select_font("liberationserif", "Liberation Serif")
        self.assertLess(column_width(), regular - 15)
        first, stop = window.visible_text_offsets()
        self.assertLessEqual(first, anchor)
        self.assertGreater(stop, anchor)

        window.reader_width.set_value(480)
        self.pump(0.55)
        self.assertLessEqual(column_width(), 481)
        window.auto_text_layout_switch.set_active(False)
        window.reader_width.set_value(650)
        self.pump(0.55)
        self.assertAlmostEqual(column_width(), 650, delta=1)
        select_font("notoserif", "Noto Serif")
        self.assertAlmostEqual(column_width(), 650, delta=1)

    def test_automatic_line_width_uses_book_language_not_interface_locale(self):
        self.open_text_book()
        window = self.window
        self.assertFalse(window.reader_hyphens_tag.props.language_set)
        self.assertGreater(window.automatic_text_measure(), 0)
        self.assertEqual(window._reader_measure_cache[0][2], "en")

        # A book language also applies to the font fallback for ideographs.
        window.book.language = "zh-Hant"
        window.display_chapter(0, save=False)
        self.pump(0.5)
        measure = window.automatic_text_measure()
        self.assertEqual(window._reader_measure_cache[0][2], "zh-hant")
        self.assertGreaterEqual(measure, 30 * window.font_size.get_value_as_int())
        window.apply_interface_language("de")
        self.pump(0.5)
        self.assertEqual(window.automatic_text_measure(), measure)
        window.apply_interface_language("en")

    def test_fb2_literary_blocks_style_without_changing_text_positions(self):
        from malferma_libro.books import load_book

        path = self.root / "typography.fb2"
        path.write_text(
            "<FictionBook><body><section><title><p>Chapter</p></title>"
            "<epigraph><p>Opening epigraph</p></epigraph>"
            "<poem><stanza><v>Verse one</v><v>Verse two</v></stanza>"
            "<stanza><v>Verse three</v></stanza></poem>"
            "<cite><p>Some quotation</p></cite><p id='after'>Ordinary prose</p>"
            "</section></body></FictionBook>", encoding="utf-8")
        book = load_book(path)
        chapter = book.chapters[0]
        record = self.library.import_book(path, book)
        bookmark = chapter.anchors["after"]
        self.library.add_bookmark(record["id"], 0, bookmark, "Prose", note="Keep this note")
        window = self.window
        window.show_book(record, book)
        window.justify_switch.set_active(True)
        window.font_size.set_value(window.font_size.get_value() + 4)
        self.pump(0.5)

        for sample, tag in (("Opening epigraph", "epigraph"), ("Some quotation", "quote"),
                            ("Verse one", "stanza"), ("Verse two", "stanza"), ("Verse three", "stanza")):
            iterator = window.reader_iter_at_offset(chapter.text.index(sample), after_images=True)
            self.assertTrue(iterator.has_tag(window.literary_tags[tag]), sample)
        self.assertEqual(window.literary_tags["stanza"].props.justification, self.Gtk.Justification.LEFT)
        self.assertGreater(window.literary_tags["stanza"].props.left_margin, window.text_view.get_left_margin())
        self.assertGreater(window.literary_tags["quote"].props.right_margin, window.text_view.get_right_margin())
        start, end = window.buffer.get_bounds()
        self.assertIn("Verse one\n\nVerse two\n\nVerse three", window.buffer.get_text(start, end, True))
        self.assertIn("Verse one\nVerse two\n\nVerse three", window.buffer.get_text(start, end, False))
        first, second, third = (
            window.text_view.get_iter_location(window.reader_iter_at_offset(chapter.text.index(sample))).y
            for sample in ("Verse one", "Verse two", "Verse three")
        )
        self.assertGreater(second, first)
        self.assertGreater(third - second, second - first)
        self.assertEqual(window.reader_text_offset(window.reader_iter_at_offset(bookmark)), bookmark)
        mark = record["bookmarks"][0]
        self.assertEqual((mark["offset"], mark["note"]), (bookmark, "Keep this note"))
        self.assertEqual(chapter.text[mark["offset"]:], "Ordinary prose")

    def test_document_menu_uses_inline_fit_controls_and_restores_selection(self):
        from malferma_libro.books import load_book
        from test_formats import write_pdf

        w = self.window
        w.apply_interface_language("ru")
        path = write_pdf(self.root / "spread.pdf")
        book = load_book(path)
        record = self.library.import_book(path, book)
        w.page_layout_selector.set_selected(1)
        w.show_book(record, book)
        self.pump(.5)
        w.reader_tools_button.popup()
        self.pump(.3)
        popover = w.reader_tools_popover
        self.assertTrue(popover.get_mapped())
        # A second grabbing popup can strand the parent grab on X11.
        self.assertFalse(any(isinstance(x, self.Gtk.DropDown) for x in descendants(popover)))
        self.assertLessEqual(popover.get_width(), 360)
        width, whole = w.document_fit_buttons
        self.assertTrue(width.get_active())
        with patch.object(self.library, "save", side_effect=OSError("disk full")), \
                patch.object(w, "show_error") as error:
            whole.emit("clicked")
            error.assert_called_once()
        self.assertTrue(width.get_active())
        self.assertFalse(whole.get_active())
        whole.emit("clicked")
        w.document_night.set_active(True)
        self.assertEqual(record["document_fit"], "page")
        self.assertTrue(whole.get_active())
        self.assertFalse(width.get_active())
        w.reader_tools_button.popdown()
        self.pump(.25)
        self.assertFalse(popover.get_mapped())
        self.assertTrue(w.document_picture.night)
        w.apply_interface_language("en")
        self.assertTrue(whole.get_active())
        width.emit("clicked")
        self.assertEqual(record["document_fit"], "width")

    def test_document_night_is_local_to_the_view(self):
        import subprocess
        from zipfile import ZipFile
        from malferma_libro.books import load_book
        from malferma_libro.library_backup import export_library, restore_library
        from malferma_libro.pdf_export import export_pdf
        from malferma_libro.printing import Sheets
        from malferma_libro.storage import Library
        from test_formats import png, write_pdf

        w = self.window
        pdf = write_pdf(self.root / "sample.pdf")
        comic = self.root / "sample.cbz"
        with ZipFile(comic, "w") as archive:
            for i in range(2):
                archive.writestr(f"{i}.png", png(80, 120))
        djvu = self.root / "sample.djvu"
        ppm = self.root / "sample.ppm"
        ppm.write_bytes(b"P6\n80 120\n255\n" + (b"\xff\xff\xff" * 40 + b"\x00\x00\x00" * 40) * 120)
        subprocess.run(["c44", str(ppm), str(djvu)], check=True, timeout=15)
        w.page_layout_selector.set_selected(1)
        for path in (pdf, comic, djvu):
            with self.subTest(format=path.suffix):
                original = path.read_bytes()
                book = load_book(path)
                record = self.library.import_book(path, book)
                w.show_book(record, book)
                for _attempt in range(50):
                    self.pump(.1)
                    if (w._document_ready and not w._document_render_pending and not w._restoring
                            and w._document_resize_source is None
                            and w.document_geometry() == (w._document_view_width, w._document_view_height,
                                                          w._document_view_scale)):
                        break
                else:
                    self.fail("Document geometry did not settle")
                self.assertFalse(w.document_night.get_active())
                self.assertFalse(any(pic.night for pic in w.document_pictures))
                args = book, w.page_document, self.library.settings
                preview = Sheets(*args).preview(0)
                paintable = w.document_picture.get_paintable()
                pixels = paintable.texture.save_to_png_bytes().get_data()
                themes = self.library.settings["theme"], self.library.settings["interface_theme"]
                with patch.object(w, "render_document_page") as render:
                    w.document_night.set_active(True)
                    self.pump(.1)
                    render.assert_not_called()
                self.assertTrue(all(pic.night for pic in w.document_pictures))
                cache = getattr(w, "_night_pages", None)
                if cache is not None and cache.items:
                    self.assertEqual(cache.book, record["id"])
                    self.assertLessEqual(len(cache.items), 4)
                    before = tuple(item[0] for item in cache.items.values())
                    w.document_picture.queue_draw()
                    self.pump(.12)
                    self.assertIn(next(reversed(cache.items.values()))[0], before)
                self.assertTrue(w.reader_surface.has_css_class("document-night"))
                self.assertIs(paintable, w.document_picture.get_paintable())
                self.assertEqual(paintable.texture.save_to_png_bytes().get_data(), pixels)
                self.assertEqual(themes, (self.library.settings["theme"], self.library.settings["interface_theme"]))
                self.assertTrue(Library(self.library.root).find(record["id"])["document_night"])
                self.assertEqual(Sheets(*args).preview(0), preview)

                def exported_pixels(suffix):
                    target = export_pdf(*args, path, self.root / (path.name + suffix + ".pdf"))
                    return subprocess.check_output(["pdftoppm", "-singlefile", "-scale-to", "256",
                                                    str(target)], timeout=15)

                night_export = exported_pixels("-night")
                w.document_night.set_active(False)
                if cache is not None:
                    self.assertFalse(cache.items)
                self.assertEqual(night_export, exported_pixels("-day"))
                self.assertFalse(any(pic.night for pic in w.document_pictures))
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(Path(record["path"]).read_bytes(), original)
                with patch.object(self.library, "save", side_effect=OSError("disk full")), \
                        patch.object(w, "show_error") as error:
                    w.document_night.set_active(True)
                    error.assert_called_once()
                self.assertFalse(w.document_night.get_active())
                self.assertFalse(w.document_picture.night)
                w.document_night.set_active(True)

        self.open_text_book()
        self.assertFalse(w.reader_surface.has_css_class("document-night"))
        self.assertFalse(w.document_toolbar.get_visible())
        w.show_book(record, book)
        self.assertTrue(w.document_night.get_active())
        backup = self.root / "library.zip"
        export_library(self.library, backup)
        restored = Library(self.root / "restored")
        restore_library(restored, backup)
        self.assertTrue(restored.find(record["id"])["document_night"])

    def test_page_turn_keeps_ink_stationary_at_fractional_scale(self):
        from gi.repository import Graphene

        self.open_text_book()
        window = self.window
        turn = window._turn_picture
        self.addCleanup(turn.clear)
        image = window._page_paintable.get_current_image()
        scale = 1.5

        def frame(progress, x):
            turn.advance(progress)
            snapshot = self.Gtk.Snapshot.new()
            snapshot.scale(scale, scale)
            turn.do_snapshot(snapshot)
            # Compare a fixed region of the outgoing text well away from
            # the moving fold. Capture at the same density as the display.
            bounds = Graphene.Rect().init(x, 90, 180, 240)
            texture = window.get_renderer().render_texture(snapshot.to_node(), bounds)
            return texture.save_to_png_bytes().get_data()

        for direction in (1, -1):
            with patch("malferma_libro.page_text_view.display_scale", return_value=scale):
                turn.begin(image, direction, window._turn_paper)
            self.pump()
            x = 120 if direction > 0 else int(turn.get_width() * scale) - 300
            reference = frame(0, x)
            for progress in (.1, .23, .36, .45):
                with self.subTest(direction=direction, progress=progress):
                    self.assertTrue(frame(progress, x) == reference, "Stationary text changed during a turn")
            turn.clear()
            self.assertIsNone(turn.image)

    def test_document_paintable_keeps_static_flags_and_logical_dimensions(self):
        from malferma_libro.app import DocumentPaintable

        texture = self.Gdk.MemoryTexture.new(
            2, 1, self.Gdk.MemoryFormat.R8G8B8A8,
            self.GLib.Bytes.new(b"\xff\xff\xff\xff" * 2), 8)
        paintable = DocumentPaintable(texture, 40, 20)
        self.assertEqual(int(paintable.get_flags()), 3)
        self.assertEqual(paintable.get_intrinsic_width(), 40)
        self.assertEqual(paintable.get_intrinsic_height(), 20)
        self.assertEqual(paintable.get_intrinsic_aspect_ratio(), 2.0)

    def test_open_button_and_shortcut_share_a_single_file_chooser(self):
        class Portal:
            active = False

            def __init__(self, _window, _on_files, _fallback):
                pass

            def open(self):
                self.active = True

            def cancel(self):
                self.active = False

        window = self.window
        with patch("malferma_libro.app.PortalFileChooser", side_effect=Portal) as create:
            window.open_button.emit("clicked")
            window.on_key(None, self.Gdk.KEY_o, 0, self.Gdk.ModifierType.CONTROL_MASK)
            self.assertEqual(create.call_count, 1)
            window._portal_chooser.cancel()
            self.pump()
            self.assertEqual(create.call_count, 1)
            window.on_key(None, self.Gdk.KEY_o, 0, self.Gdk.ModifierType.CONTROL_MASK)
            self.assertEqual(create.call_count, 2)

    def test_manual_scroll_burst_defers_footer_until_layout(self):
        self.open_text_book(repetitions=1200)
        self.pump()
        w = self.window
        adjustment = w.reader_scroll.get_vadjustment()
        self.assertIsNotNone(w._layout_clock)
        with patch.object(w, "update_progress_label", wraps=w.update_progress_label) as refresh:
            for i in range(1, 41):
                adjustment.set_value(i * 10)
            self.assertTrue(w._scroll_progress_pending)
            self.assertGreater(w._reader_last_top, 0)
            refresh.assert_not_called()
            self.pump()
            self.assertFalse(w._scroll_progress_pending)
            self.assertTrue(refresh.called)
            self.assertEqual(refresh.call_args.args[0], w.visible_offset())

    def test_auto_scroll_moves_and_pauses_on_manual_input(self):
        self.library.update_settings({"auto_scroll_speed": 73})
        self.open_text_book(repetitions=800)
        window = self.window
        self.pump()
        adjustment = window.reader_scroll.get_vadjustment()
        self.assertTrue(window.auto_scroll_menu.get_visible())
        self.assertTrue(window.auto_scroll_toggle.get_mapped())
        self.assertIs(window.auto_scroll_toggle.get_parent(), window.auto_scroll_menu.get_parent())
        self.assertIsNone(window._auto_scroll_tick)
        self.assertTrue(window.auto_scroll_speed.get_sensitive())
        space_label = self.Gtk.accelerator_get_label(self.Gdk.KEY_space, self.Gdk.ModifierType(0))
        self.assertIn(space_label, window.auto_scroll_toggle.get_tooltip_text())
        window.auto_scroll_menu.popup()
        self.pump()
        speed = window.auto_scroll_speed
        popup = window.auto_scroll_menu.get_popover()
        self.assertTrue(speed.get_mapped())
        self.assertIs(popup.get_child(), speed)
        self.assertFalse(popup.get_has_arrow())
        self.assertFalse(window.auto_scroll_menu.get_always_show_arrow())
        self.assertFalse(any(isinstance(c, self.Gtk.Scale) for c in descendants(popup)))
        self.assertEqual(speed.get_orientation(), self.Gtk.Orientation.VERTICAL)
        self.assertLess(speed.get_width(), 70)
        self.assertLess(speed.get_height(), 115)
        self.assertEqual(window.auto_scroll_value.get_text(), "73")
        buttons = [c for c in direct_children(speed) if isinstance(c, self.Gtk.Button)]
        self.assertEqual(len(buttons), 2)
        top, bottom = sorted(buttons, key=lambda c: widget_geometry(c, speed)["bounds"][1])
        self.assertLess(widget_geometry(top, speed)["bounds"][1], widget_geometry(bottom, speed)["bounds"][1])
        self.assertTrue(top.has_css_class("up"))
        self.assertTrue(bottom.has_css_class("down"))
        window.auto_scroll_speed.spin(self.Gtk.SpinType.STEP_FORWARD, 1)
        self.assertEqual(window.auto_scroll_value.get_text(), "74")
        window.auto_scroll_speed.spin(self.Gtk.SpinType.STEP_BACKWARD, 1)
        self.assertEqual(window.auto_scroll_value.get_text(), "73")
        self.assertIsNone(window._auto_scroll_tick)
        window.auto_scroll_toggle.emit("clicked")
        self.assertIsNotNone(window._auto_scroll_tick)
        self.assertEqual(window.auto_scroll_speed.get_value_as_int(), 73)
        self.assertTrue(window.auto_scroll_speed.get_sensitive())
        self.pump(0.35)
        self.assertGreater(adjustment.get_value(), 0)
        window.auto_scroll_speed.set_value(120)
        fast_start = adjustment.get_value()
        self.pump(0.35)
        self.assertGreater(adjustment.get_value() - fast_start, 15)
        window.manual_scroll()
        stopped = adjustment.get_value()
        self.pump()
        self.assertEqual(adjustment.get_value(), stopped)
        self.assertIsNone(window._auto_scroll_tick)
        self.assertTrue(window.auto_scroll_speed.get_sensitive())
        self.assertEqual(self.library.settings["auto_scroll_speed"], 120)
        window.on_key(None, self.Gdk.KEY_F8, 0, self.Gdk.ModifierType(0))
        self.assertIsNotNone(window._auto_scroll_tick)
        self.assertEqual(window.auto_scroll_speed.get_value_as_int(), 120)
        window.auto_scroll_toggle.emit("clicked")
        self.assertIsNone(window._auto_scroll_tick)
        stopped = adjustment.get_value()
        self.pump()
        self.assertEqual(adjustment.get_value(), stopped)
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        window.auto_scroll_toggle.emit("clicked")
        self.pump()
        self.assertIsNone(window._auto_scroll_tick)


        window.set_default_size(1200, 750)
        self.pump()
        for layout in (1, 2):
            window.restore_position(0)
            self.pump(.4)
            window.on_key(None, self.Gdk.KEY_F8, 0, self.Gdk.ModifierType(0))
            self.assertIsNotNone(window._auto_scroll_tick)
            window.page_layout_selector.set_selected(layout)
            self.pump()
            self.assertTrue(window.auto_scroll_controls.get_mapped())
            self.assertIsNone(window._auto_scroll_tick)
            window.on_key(None, self.Gdk.KEY_F8, 0, self.Gdk.ModifierType(0))
            self.assertIsNotNone(window._auto_scroll_tick)
            window.page_layout_selector.set_selected(0)
            self.pump()
            self.assertTrue(window.auto_scroll_menu.get_mapped())
            self.assertTrue(window.auto_scroll_toggle.get_sensitive())
            self.assertEqual(window.auto_scroll_speed.get_value_as_int(), 120)

    def test_space_toggles_auto_scroll_without_capturing_other_controls(self):
        self.open_text_book(repetitions=800)
        window = self.window
        key = self.Gdk.KEY_space
        flags = self.Gdk.ModifierType(0)
        window.page_layout_selector.set_selected(0)
        self.pump()
        window.focus_reading_surface()
        with patch.object(window, "toggle_speech") as narration:
            self.assertTrue(window.on_key(None, key, 0, flags))
            self.pump()
            self.assertIsNotNone(window._auto_scroll_tick)
            before = window.reader_scroll.get_vadjustment().get_value()
            self.assertTrue(window.on_key(None, key, 0, flags))  # key repeat
            self.pump(0.25)
            self.assertGreater(window.reader_scroll.get_vadjustment().get_value(), before)
            window.key_controller.emit("key-released", key, 0, flags)
            self.assertTrue(window.on_key(None, key, 0, flags))
            self.assertIsNone(window._auto_scroll_tick)
            window.key_controller.emit("key-released", key, 0, flags)
            narration.assert_not_called()
            self.assertTrue(window.on_key(None, key, 0, self.Gdk.ModifierType.SHIFT_MASK))
            narration.assert_called_once()

        window.open_search()
        self.pump()
        self.assertTrue(window.get_focus().is_ancestor(window.reader_search))
        self.assertFalse(window.on_key(None, key, 0, flags))
        window.search_button.popdown()
        window.page_layout_selector.set_selected(1)
        self.pump()
        window.focus_reading_surface()
        self.assertTrue(window.on_key(None, key, 0, flags))
        self.assertIsNotNone(window._auto_scroll_tick)
        window.pause_auto_scroll()

    def test_spread_scroll_text(self):
        from malferma_libro.books import Book, Chapter

        w = self.window
        text = "Reading text. " * 1200
        path = self.root / "spread.txt"
        path.write_text(text)
        book = Book("Spread", "", [Chapter(str(i), text) for i in range(3)], "TXT")
        w.set_default_size(1120, 650)
        w.page_layout_selector.set_selected(1)
        w.show_book(self.library.import_book(path, book), book)
        self.pump(.7)
        self.assertEqual(w.reading_spread_size(), 2)
        adjustment = w.reader_scroll.get_vadjustment()
        right = w.extra_text_columns[0][1]
        top = adjustment.get_value()
        other = right.get_visible_rect().y
        w.auto_scroll_speed.set_value(120)
        w.toggle_auto_scroll()
        self.wait_for(lambda: adjustment.get_value() > top + 50, "Text did not scroll")
        self.assertGreater(right.get_visible_rect().y, other)
        w.toggle_auto_scroll()
        self.pump()
        rect = w.text_view.get_visible_rect()
        self.assertAlmostEqual(right.get_visible_rect().y, rect.y + rect.height, delta=1)
        self.assertIsNone(w._auto_scroll_tick)
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        w.toggle_auto_scroll()
        self.wait_for(lambda: w.chapter_index != 0, "No chapter transition")
        self.assertEqual(w.chapter_index, 1)
        self.assertIsNotNone(w._auto_scroll_tick)
        w.pause_auto_scroll()

    @unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftoppm"), "Poppler is unavailable")
    def test_spread_scroll_pdf(self):
        from malferma_libro.books import load_book
        from test_converter_quality import make_pdf, line

        w = self.window
        path = self.root / "spread.pdf"
        make_pdf(path, [line(55, 700, f"Page {i}") for i in range(3)])
        book = load_book(path)
        w.page_layout_selector.set_selected(1)
        w.show_book(self.library.import_book(path, book), book)

        def settled(index):
            self.wait_for(lambda: w.chapter_index == index and w._document_ready
                          and not w._document_render_pending and not w._restoring
                          and w._turn_tick is None, "Spread did not settle", duration=10)

        settled(0)
        w.document_fit_buttons[1].emit("clicked")
        settled(0)
        self.assertEqual(w.reading_spread_size(), 2)
        w.toggle_auto_scroll()
        self.pump(.25)
        height = w.reader_scroll.get_vadjustment().get_page_size()
        w._auto_scroll_distance = height
        self.pump(.25)
        self.assertEqual(w.chapter_index, 0)
        w._auto_scroll_distance = height * 2
        settled(2)
        self.pump(.25)
        self.assertIsNotNone(w._auto_scroll_tick)
        w._auto_scroll_distance = height
        self.wait_for(lambda: w._auto_scroll_tick is None, "Did not stop on the final page")

    def test_auto_scroll_moves_when_last_text_is_visible_but_page_has_room(self):
        self.open_text_book(repetitions=800)
        window = self.window
        adjustment = window.reader_scroll.get_vadjustment()
        limit = adjustment.get_upper() - adjustment.get_page_size()
        self.assertGreater(limit, 200)
        length = len(window.book.chapters[0].text)
        # A visible final text line does not mean the page has reached the
        # bottom: the remaining area can contain an illustration or padding.
        with patch.object(window, "visible_text_offsets", return_value=(0, length)):
            window.auto_scroll_menu.popup()
            self.pump()
            adjustment.set_value(min(limit - 120, adjustment.get_upper() - adjustment.get_page_size()))
            before = adjustment.get_value()
            window.auto_scroll_toggle.emit("clicked")
            self.pump(0.35)
            self.assertGreater(adjustment.get_value(), before)
            self.assertIsNotNone(window._auto_scroll_tick)
        window.manual_scroll()

    def test_compact_search_popup_keeps_its_anchor_when_pointer_enters(self):
        self.open_text_book()
        window = self.window
        window.set_default_size(620, 650)
        self.pump(0.35)
        self.assertTrue(window._compact_header)
        self.assertTrue(window.search_button.is_ancestor(window.narrow_document_row))
        self.library.settings["auto_hide_windowed"] = True
        window._immersive_pointer_motion(None, 100, 1)
        self.pump(0.15)
        self.assertTrue(window.search_button.get_mapped())
        window.search_button.popup()
        self.pump()
        self.assertTrue(window.search_popover.get_mapped())
        window.set_focus_visible(False)
        # Native pointer crossing into a popup emits leave on the parent surface.
        window._immersive_pointer_leave(None)
        self.assertTrue(window.search_button.get_mapped())
        self.assertTrue(window.search_popover.get_mapped())
        window.reader_search.set_text("Reading")
        window.reader_search.emit("activate")
        for _attempt in range(20):
            self.pump(0.05)
            if window._book_search_current is not None:
                break
        self.assertTrue(window.search_popover.get_mapped())
        self.assertIsNotNone(window._book_search_current)
        window.search_popover.popdown()
        window.focus_reading_surface()
        window.sync_immersive()
        self.pump()
        self.assertFalse(window.top_bars.get_visible())

    def test_common_word_results_yield_and_replaced_rows_never_reappear(self):
        from malferma_libro.search import DEFAULT_RESULT_LIMIT, BookMatch, SearchReport

        self.open_text_book(repetitions=2000)
        window = self.window
        window.open_search()
        self.pump()
        matches = tuple(BookMatch(0, i * 14, i * 14 + 7, f"Hit {i}", "Reading text.")
                        for i in range(DEFAULT_RESULT_LIMIT))
        window._book_search_report = SearchReport(matches, truncated=True)
        window._show_book_search_results()
        first_rows = list(direct_children(window.book_search_list))
        self.assertGreater(len(first_rows), 0)
        self.assertLess(len(first_rows), len(matches), "GTK must not build 200 result rows in one callback")
        self.assertEqual(first_rows[0].book_match, matches[0])
        self.assertTrue(window.book_search_next.get_sensitive())

        self.pump(0.7)
        self.assertEqual([row.book_match for row in direct_children(window.book_search_list)], list(matches))

        window._show_book_search_results()
        replacement = BookMatch(0, 0, 4, "New result", "Read")
        window._book_search_report = SearchReport((replacement,))
        window._show_book_search_results()
        self.pump(0.7)
        self.assertEqual([row.book_match for row in direct_children(window.book_search_list)], [replacement])

        window._book_search_report = SearchReport(matches)
        window._show_book_search_results()
        window.reset_book_search()
        self.pump(0.7)
        self.assertFalse(window.book_search_scroll.get_visible())
        self.assertEqual(list(direct_children(window.book_search_list)), [])

        # Real search + Enter: the first result is selectable even while the
        # remaining widgets are being built.
        window.reader_search.set_text("Reading")
        window.reader_search.emit("activate")
        for _attempt in range(30):
            self.pump(0.1)
            if window._book_search_current is not None:
                break
        self.assertIsNotNone(window._book_search_current)
        self.assertEqual(window._book_search_current.start, 0)
        self.assertTrue(window._book_search_report.truncated)

    def test_search_shortcut_opens_from_hidden_reader_header(self):
        self.open_text_book()
        window = self.window
        self.library.settings["auto_hide_windowed"] = True
        window._immersive_pointer_leave(None)
        self.pump()
        self.assertFalse(window.search_button.get_mapped())
        self.assertTrue(window.on_key(None, self.Gdk.KEY_f, 0, self.Gdk.ModifierType.CONTROL_MASK))
        self.pump(0.35)
        self.assertTrue(window.search_popover.get_mapped())
        self.assertTrue(window.get_focus().is_ancestor(window.reader_search))
        window.search_popover.popdown()
        window.focus_reading_surface()
        self.pump(0.35)
        self.assertFalse(window.top_bars.get_visible())

    def drop_files(self, target, *paths):
        from gi.repository import Gio
        files = self.Gdk.FileList.new_from_list([Gio.File.new_for_path(str(p)) for p in paths])
        return target.emit("drop", files, 10.0, 10.0)

    def test_library_shelves_overlay_and_pinned_tools(self):
        w = self.window
        w.set_default_size(1100, 650)
        self.pump(.5)
        self.assertFalse(w.shelf_split.get_collapsed())
        self.assertTrue(w.shelf_split.get_show_sidebar())
        w.set_default_size(560, 420)
        self.pump(.5)
        self.assertTrue(w.shelf_split.get_collapsed())
        self.assertFalse(w.shelf_switch.get_active())
        width = w.library_content.get_width()
        w.shelf_switch.set_active(True)
        self.pump(.5)
        self.assertTrue(w.shelf_converter.get_mapped())
        self.assertEqual(width, w.library_content.get_width())
        before = widget_geometry(w.shelf_converter, w)["bounds"]
        self.assertGreater(before[2], 0)
        self.assertLessEqual(before[1] + before[3], w.get_height())
        adj = w.shelf_panel.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        self.pump()
        self.assertGreater(adj.get_value(), 0)
        self.assertEqual(before, widget_geometry(w.shelf_converter, w)["bounds"])
        w._shelf_select_buttons[1].emit("clicked")
        self.pump(.4)
        self.assertFalse(w.shelf_split.get_show_sidebar())
        self.assertEqual(w.library_heading.get_text(), w._shelf_count_rows[1][0]["name"])
        w.set_default_size(1100, 650)
        self.pump(.5)
        self.assertFalse(w.shelf_split.get_collapsed())
        self.assertEqual(w.active_shelf, 1)
        self.assertTrue(w.shelf_switch.get_active())

    def test_library_collection_identity_survives_reordering(self):
        w = self.window
        self.open_text_book()
        w.stack.set_visible_child_name("library")
        key = w.record["id"]
        w.feature_save(key, "collections", "Beta, Gamma")
        w._shelf_select_buttons[w.collection_start].emit("clicked")
        w.library_sort.set_selected(2)
        w.feature_save(key, "collections", "Alpha, Beta, Gamma")
        self.assertEqual(w.library_heading.get_text(), "Beta")
        self.assertEqual(w.active_shelf, w.collection_start + 1)
        w._shelf_select_buttons[w.collection_start].emit("clicked")
        self.assertEqual(w.library_sort.get_selected(), 0)
        w._shelf_select_buttons[w.collection_start + 1].emit("clicked")
        self.assertEqual(w.library_sort.get_selected(), 2)
        w.feature_save(key, "collections", "Alpha, Gamma")
        self.assertEqual(w.active_shelf, 0)

    def test_shelf_converter_reuses_editor_without_selecting_a_shelf(self):
        w = self.window
        w.refresh_library()
        self.pump()
        w._shelf_select_buttons[1].emit("clicked")
        self.pump()
        self.assertEqual(w.active_shelf, 1)
        button = w.shelf_converter
        self.assertIs(button.get_parent(), w.shelf_tools)
        self.assertNotIn(button, w._shelf_select_buttons)
        button.emit("clicked")
        self.pump()
        editor = w._converter_window
        self.assertTrue(editor.get_visible())
        w.show_epub_converter()
        self.assertIs(w._converter_window, editor)
        editor.close()
        self.pump()
        self.assertEqual(w.active_shelf, 1)
        w.refresh_library()
        self.assertIs(w.shelf_converter, button)

    def test_converter_library_drag_batch(self):
        from malferma_libro.books import Book, Chapter
        from malferma_libro.converter_ui import _LibraryDrag

        w, Gtk = self.window, self.Gtk
        for n in range(3):
            title = f"Title {n}"
            path = self.root / f"{n}.txt"
            path.write_text(title)
            self.library.import_book(path, Book(title, "Author", [Chapter("", title)], "TXT"))
        w.refresh_library()
        w.set_default_size(940, 700)
        self.pump(.4)
        w.show_epub_converter()
        editor = w._converter_window
        editor.set_default_size(640, 610)
        self.pump(.45)
        self.assertFalse(editor.get_modal())
        rows = list(w._library_rows())
        self.assertEqual(len(rows), 3)
        queue = next(v for v in descendants(editor) if isinstance(v, Gtk.ListView)).get_model()

        def drop(row):
            _, bounds = row.compute_bounds(w.library_list)
            provider = w.book_drag_source.emit("prepare", bounds.get_x()+50, bounds.get_y()+20)
            self.assertTrue(provider.ref_formats().contain_gtype(_LibraryDrag))
            payload = _LibraryDrag(editor, w._dragged_book_ids(row))
            self.assertTrue(editor.book_drop_target.emit("drop", payload, 0., 0.))

        first, second, third = rows
        for row in (first, second):
            row.conversion_check.set_active(True)
        self.assertEqual(w._dragged_book_ids(third), [third.book_id])
        self.assertEqual(w._dragged_book_ids(second), [first.book_id, second.book_id])
        if os.getenv("LIBRO_X11_DRAG_TEST") == "1":
            import subprocess
            from gi.repository import GdkX11

            def pointer(*args):
                subprocess.run(["xdotool", *map(str, args)], check=True, timeout=3)
                self.pump(.09)

            a = GdkX11.X11Surface.get_xid(w.get_surface())
            b = GdkX11.X11Surface.get_xid(editor.get_surface())
            pointer("windowmove", a, 10, 10)
            pointer("windowmove", b, 1060, 10)

            def center(widget):
                _, rect = widget.compute_bounds(w)
                return int(rect.get_x()+rect.get_width()/2), int(rect.get_y()+rect.get_height()/2)

            for row in (first, second):
                row.conversion_check.set_active(False)
                pointer("mousemove", "--window", a, *center(row.conversion_check))
                pointer("click", 1)
                self.assertTrue(row.conversion_check.get_active())
            x, y = center(first)
            pointer("mousemove", "--window", a, x, y)
            pointer("mousedown", 1)
            try:
                for dx in (12, 24, 44):
                    pointer("mousemove", "--window", a, x+dx, y)
                for dx in (80, 175, 300):
                    pointer("mousemove", "--window", b, dx, 320)
            finally:
                pointer("mouseup", 1)
            self.wait_for(lambda: queue.get_n_items() == 2, "Native drag did not enqueue both books")
            self.assertIsNone(w.book)
        else:
            drop(second)
        self.assertFalse(first.conversion_check.get_active())
        self.assertEqual(queue.get_n_items(), 2)
        drop(first)
        self.assertEqual(queue.get_n_items(), 2)
        drop(third)
        self.assertEqual(queue.get_n_items(), 3)
        for i, row in enumerate(rows):
            record = self.library.find(row.book_id)
            source = queue.get_item(i).source
            self.assertEqual((source.title, source.author), (record["title"], "Author"))
            self.assertTrue(source.path.is_file())
        editor.close()
        self.pump()
        self.assertTrue(all(row.conversion_check is None for row in rows))
        self.assertIsNone(w._converter_window)

    def test_converter_preview_keeps_queue_and_opens_local_note(self):
        from malferma_libro.i18n import _
        from test_converter_multipage import page
        from test_converter_quality import line, make_pdf

        w, Gtk = self.window, self.Gtk
        pdf = self.root / "Preview.pdf"
        make_pdf(pdf, [
            page("See [7].", "[7] A note that continues"),
            page("The second page.", "on the following page."),
            line(55, 650, "Third page."),
            line(55, 650, "Last fragment."),
            "",
        ])
        w.show_epub_converter()
        editor = w._converter_window
        self.assertTrue(self.drop_files(editor.file_drop_target, pdf))
        self.pump()
        before = list(self.library.books)

        def click(window, title):
            control = next(x for x in descendants(window) if isinstance(x, Gtk.Button)
                           and x.get_tooltip_text() == _(title))
            self.assertTrue(control.get_sensitive())
            control.emit("clicked")

        def with_text(window, text):
            return next((x for x in descendants(window) if isinstance(x, Gtk.Label)
                         and text in x.get_text() and x.get_mapped()), None)

        click(editor, "EPUB preview")
        preview = next(x for x in Gtk.Window.get_toplevels()
                       if x.get_transient_for() is editor and x.get_visible())
        self.wait_for(lambda: with_text(preview, "See [7]"), "Missing EPUB preview", 15)
        self.assertTrue(any(isinstance(x, Gtk.Picture) for x in descendants(preview)))
        ref = with_text(preview, "See [7]")
        self.assertIn('href="note-0"', ref.get_label())
        preview.set_default_size(420, 510)
        self.pump(.45)

        def tab(name):
            return next(x for x in descendants(preview) if isinstance(x, Gtk.ToggleButton)
                        and x.get_label() == name and x.get_mapped())

        original, epub = tab(_("Original")), tab("EPUB")
        picture = next(x for x in descendants(preview) if isinstance(x, Gtk.Picture))
        self.assertGreater(min(original.get_height(), epub.get_height()), 10)
        self.assertTrue(epub.get_active() and ref.get_mapped())
        self.assertFalse(picture.get_mapped())
        original.set_active(True)
        self.pump()
        self.assertTrue(picture.get_mapped())
        self.assertFalse(ref.get_mapped())
        epub.set_active(True)
        self.pump()
        self.assertTrue(ref.get_mapped())
        preview.set_default_size(920, 680)
        self.pump(.45)
        self.assertTrue(ref.get_mapped() and picture.get_mapped())
        self.assertFalse(epub.get_mapped())
        ref.emit("activate-link", "note-0")
        self.pump()
        self.assertIsNotNone(with_text(preview, "A note that continues on the following page."))
        click(preview, "Next page")
        self.wait_for(lambda: with_text(preview, "Last fragment."), "Missing next sample", 15)
        self.assertIsNone(with_text(preview, "See [7]"))
        preview.set_default_size(420, 510)
        self.pump(.4)
        control = next(x for x in descendants(preview) if isinstance(x, Gtk.Button)
                       and any(isinstance(v, Gtk.Label) and v.get_text() == _("Check whole book")
                               for v in descendants(x)))
        control.emit("clicked")
        self.wait_for(lambda: with_text(preview, _("Full preview · Temporary EPUB")),
                      "Full preview not ready", 20)
        self.pump()
        pickers = [v for v in descendants(preview) if isinstance(v, Gtk.DropDown) and v.get_mapped()]
        self.assertEqual(len(pickers), 2)
        self.assertLessEqual(preview.get_width(), 420)
        self.assertGreater(pickers[0].get_model().get_n_items(), 1)
        pickers[0].set_selected(1)
        self.wait_for(lambda: with_text(preview, "See [7]"), "Chapter jump failed", 15)
        self.assertTrue(pickers[1].get_sensitive())
        pickers[1].set_selected(pickers[1].get_model().get_n_items() - 1)
        self.wait_for(lambda: with_text(preview, "⚠ " + _("Page {number}").format(number=5)),
                      "Review jump failed", 15)
        self.assertIsNone(with_text(preview, "See [7]"))
        preview.close()
        self.pump()
        self.assertTrue(editor.get_visible())
        queue = next(v for v in descendants(editor) if isinstance(v, Gtk.ListView))
        self.assertEqual(queue.get_model().get_n_items(), 1)
        self.assertEqual(self.library.books, before)
        editor.close()

    def test_converter_contents_dialog(self):
        from malferma_libro.i18n import _
        w, Gtk = self.window, self.Gtk
        text = self.root / "Book.txt"
        text.write_text("First paragraph.\n\nSecond paragraph.")
        w.show_epub_converter()
        editor = w._converter_window
        self.assertTrue(self.drop_files(editor.file_drop_target, text))
        self.pump()

        def click(win, title):
            next(v for v in descendants(win) if isinstance(v, Gtk.Button)
                 and _(title) in (v.get_label(), v.get_tooltip_text())).emit("clicked")
            self.pump()

        def open_editor():
            click(editor, "Edit contents")
            win = next(x for x in Gtk.Window.get_toplevels()
                       if x.get_transient_for() is editor and x.get_visible())
            win.set_default_size(420, 510)
            self.wait_for(lambda: any(isinstance(v, Gtk.DropDown) for v in descendants(win)),
                          "Missing contents editor", 20)
            return win

        win = open_editor()
        entry = next(v for v in descendants(win) if isinstance(v, Gtk.Entry))
        entry.set_text("Custom title")
        click(win, "Add")
        entry.set_text("New child")
        next(v for v in descendants(win) if isinstance(v, Gtk.DropDown)).set_selected(2)
        next(v for v in descendants(win) if isinstance(v, Gtk.SpinButton)).set_value(2)
        click(win, "Apply")
        self.assertFalse(win.get_visible())
        win = open_editor()
        self.assertEqual(next(v for v in descendants(win) if isinstance(v, Gtk.Entry)).get_text(),
                         "Custom title")
        selection = next(v for v in descendants(win) if isinstance(v, Gtk.ListView)
                         and v.get_mapped()).get_model()
        selection.set_selected(1)
        self.pump()
        self.assertEqual(next(v for v in descendants(win) if isinstance(v, Gtk.SpinButton)).get_value_as_int(), 2)
        self.assertEqual(next(v for v in descendants(win) if isinstance(v, Gtk.DropDown)).get_selected(), 2)
        selection.set_selected(0)
        click(win, "Remove contents entry")
        self.assertEqual(next(v for v in descendants(win) if isinstance(v, Gtk.Entry)).get_text(),
                         "New child")
        click(win, "Reset")
        click(win, "Apply")
        self.assertFalse(self.library.books)
        editor.close()

    def test_converter_split_only_for_one_book(self):
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        files = [self.root / name for name in ("first.txt", "second.txt")]
        for path in files:
            path.write_text("One\n\nTwo\n\nThree")
        w.show_epub_converter()
        editor = w._converter_window
        self.assertTrue(self.drop_files(editor.file_drop_target, files[0]))
        self.pump()

        def field(name):
            return next(v.get_mnemonic_widget() for v in descendants(editor)
                        if isinstance(v, Gtk.Label) and v.get_text() == _(name))

        switch = field("Split into volumes")
        self.assertFalse(switch.get_active())
        switch.set_active(True)
        field("Number of volumes").set_value(3)
        with patch.object(w, "start_epub_conversion") as start:
            next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                 and v.get_label() == _("Convert") and v.get_mapped()).emit("clicked")
            self.assertEqual(start.call_args.kwargs["volumes"], 3)
        self.assertTrue(self.drop_files(editor.file_drop_target, files[1]))
        self.pump()
        self.assertFalse(switch.get_active())
        self.assertFalse(switch.get_mapped())
        editor.close()

    def test_converter_collection_selection_and_order(self):
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        files = [self.root / name for name in ("first.txt", "second.txt")]
        for path in files:
            path.write_text(path.stem)
        w.show_epub_converter()
        editor = w._converter_window
        self.assertTrue(self.drop_files(editor.file_drop_target, *files))
        self.pump()
        caption = next(v for v in descendants(editor) if isinstance(v, Gtk.Label)
                       and v.get_text() == _("Combine into one EPUB"))
        switch = caption.get_mnemonic_widget()
        self.assertFalse(switch.get_active())
        switch.set_active(True)
        self.pump()
        entry = next(v for v in descendants(editor) if isinstance(v, Gtk.Entry)
                     and v.get_placeholder_text() == _("Collection"))
        entry.set_text("Stories")
        up = next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                  and v.get_tooltip_text() == _("Move up") and v.get_sensitive())
        up.emit("clicked")
        self.pump()
        with patch.object(w, "start_epub_conversion") as start:
            next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                 and v.get_label() == _("Convert") and v.get_mapped()).emit("clicked")
            chosen, opts = start.call_args.args
            self.assertTrue(start.call_args.kwargs["collection"])
            self.assertEqual(opts.title, "Stories")
            self.assertEqual([source.path for source in chosen], files[::-1])
        editor.close()

    def test_converter_typography_custom_draft_and_validation(self):
        from malferma_libro.converter_css import PRESETS, parse_css
        from malferma_libro.converter_css_ui import TemplateEditor

        Gtk = self.Gtk
        fields = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        editor = TemplateEditor(self.window, fields, lambda _name, widget, box: box.append(widget))
        self.assertEqual(editor.read(), "")
        editor.picker.set_selected(1)
        self.assertEqual(editor.read(), PRESETS[0])
        editor.spins["text-indent"][0].set_value(0.75)
        custom = editor.read()
        self.assertEqual(parse_css(custom)["p"]["text-indent"], "0.75em")
        editor.picker.set_selected(2)
        editor.picker.set_selected(len(PRESETS) + 1)
        self.assertEqual(editor.read(), custom)
        editor.buffer.set_text("body { display: none; }")
        self.assertTrue(editor.error.get_visible())
        self.assertFalse(editor.justify.get_sensitive())
        editor.picker.set_selected(0)
        self.assertFalse(editor.error.get_visible())
        self.assertEqual(editor.read(), "")

    def test_reading_style_scopes_and_reset(self):
        self.open_text_book()
        w = self.window
        w.font_size.set_value(20)
        w.all_styles.set_selected(1)
        self.assertEqual(w._reader_direction_tags["ltr"].props.indent, 26)
        self.assertEqual(w.heading_tags[0].props.justification, self.Gtk.Justification.CENTER)
        w.font_size.set_value(30)
        self.assertEqual(w._reader_direction_tags["ltr"].props.indent, 39)
        w.font_size.set_value(20)
        w.book_styles.set_selected(6)
        w.style_values["indent"].set_value(0.5)
        self.assertEqual(w._reader_direction_tags["ltr"].props.indent, 10)
        self.assertTrue(w.custom_style_group.get_visible())
        w.style_reset.emit("clicked")
        self.assertEqual(w._reader_direction_tags["ltr"].props.indent, 26)
        self.assertEqual(w.all_styles.get_selected(), 1)
        w.style_reset.emit("clicked")
        self.assertEqual(w._reader_direction_tags["ltr"].props.indent, 0)
        self.assertFalse(w.sample_row.get_visible())

    def test_reader_typography_and_texture(self):
        w = self.window
        w.font_size.set_value(20)
        w.paragraph_gap.set_selected(6)
        self.assertEqual(self.library.settings["paragraph_gap"], 5)
        for view in (w.text_view, w.extra_text_columns[0][1]):
            self.assertEqual(view.get_pixels_below_lines(), 10)
        self.assertEqual(w._converted_text_tag.props.pixels_below_lines, 10)
        for index, name in ((3, "parchment"), (4, "canvas"), (2, "linen")):
            w.texture_picker.set_selected(index)
            self.assertEqual(self.library.settings["reader_texture"], name)
        w.set_background("reader_heading_color", "#264568")
        self.assertEqual(self.library.settings["reader_texture"], "linen")
        if not w.style_manager.get_high_contrast():
            self.assertTrue(all(tag.props.foreground_set for tag in w.heading_tags))
            self.assertIn("background-size: 384px 384px", w.css.to_string())
        w.high_contrast_switch.set_active(True)
        self.assertFalse(any(tag.props.foreground_set for tag in w.heading_tags))
        self.assertNotIn("background-size: 384px 384px", w.css.to_string())
        self.assertEqual(self.library.settings["reader_heading_color"], "#264568")
        w.high_contrast_switch.set_active(False)
        w.reset_background_button.emit("clicked")
        self.assertEqual(w.texture_picker.get_selected(), 0)
        self.assertEqual(self.library.settings["reader_heading_color"], "")
        self.assertFalse(any(tag.props.foreground_set for tag in w.heading_tags))
        self.assertEqual(self.library.settings["paragraph_gap"], 5)

    def test_converter_profiles(self):
        from malferma_libro.i18n import _
        from malferma_libro.converter_profiles import Profiles

        w, Gtk = self.window, self.Gtk
        pdf = self.root / "Book.pdf"

        def open_queue():
            w.show_epub_converter()
            editor = w._converter_window
            editor.set_default_size(420, 510)
            self.assertTrue(self.drop_files(editor.file_drop_target, pdf))
            self.pump()
            return editor

        def click(win, text):
            next(v for v in descendants(win) if isinstance(v, Gtk.Button)
                 and _(text) in (v.get_label(), v.get_tooltip_text())).emit("clicked")
            self.pump()

        def name_profile(action, name):
            click(editor, action)
            dialog = next(v for v in Gtk.Window.get_toplevels()
                          if v.get_transient_for() is editor and v.get_visible())
            next(v for v in descendants(dialog) if isinstance(v, Gtk.Entry)).set_text(name)
            click(dialog, "Save")
            self.assertFalse(dialog.get_visible())

        editor = open_queue()
        reflow = next(v for v in descendants(editor) if isinstance(v, Gtk.Switch))
        reflow.set_active(False)
        name_profile("Save as new profile", "Paper")
        self.assertFalse(Profiles(w.library).items["Paper"].reflow)
        name_profile("Rename profile", "Scan")
        click(editor, "Restore defaults")
        self.assertTrue(reflow.get_active())
        picker = next(v for v in descendants(editor) if isinstance(v, Gtk.DropDown)
                      and v.get_model().get_n_items() == 2 and v.get_model().get_string(1) == "Scan")
        picker.set_selected(1)
        self.pump()
        self.assertFalse(reflow.get_active())
        editor.close()
        self.pump()
        editor = open_queue()
        reflow = next(v for v in descendants(editor) if isinstance(v, Gtk.Switch))
        self.assertFalse(reflow.get_active())
        reflow.set_active(True)
        click(editor, "Update profile")
        self.assertTrue(Profiles(w.library).items["Scan"].reflow)
        click(editor, "Delete profile")
        dialog = next(v for v in Gtk.Window.get_toplevels()
                      if v.get_transient_for() is editor and v.get_visible())
        click(dialog, "Delete profile")
        self.assertEqual(Profiles(w.library).items, {})
        editor.close()

    def test_converter_publication_details(self):
        from malferma_libro.i18n import _
        from malferma_libro.books import load_book
        w, Gtk = self.window, self.Gtk
        text = self.root / "Book.txt"
        text.write_text("A story.")
        w.show_epub_converter()
        editor = w._converter_window
        editor.set_default_size(420, 510)
        self.assertTrue(self.drop_files(editor.file_drop_target, text))
        self.pump()
        advanced = next(v for v in descendants(editor) if isinstance(v, Gtk.Expander)
                        and v.get_label() == _("Publication details"))
        advanced.set_expanded(True)
        self.pump()
        covers = next(v for v in descendants(editor) if isinstance(v, Gtk.Expander)
                      and any(isinstance(k, Gtk.Label) and k.get_text() == _("Cover design")
                              for k in descendants(v.get_label_widget())))
        covers.set_expanded(True)
        self.pump()
        style = next(v for v in descendants(covers) if isinstance(v, Gtk.DropDown)
                     and v.get_model().get_n_items() == 5
                     and v.get_model().get_string(2) == _("Midnight"))
        style.set_selected(2)
        fields = [v for v in descendants(advanced) if isinstance(v, Gtk.Entry)]
        self.assertEqual(len(fields), 6)
        for field, value in zip(fields, ("Cycle", "2", "Press", "2020", "0-306-40615-2", "Novel")):
            field.set_text(value)
        note = next(v for v in descendants(advanced) if isinstance(v, Gtk.TextView))
        note.get_buffer().set_text("One\nTwo")
        self.assertTrue(self.drop_files(editor.file_drop_target, self.root / "Other.pdf"))
        self.pump()
        remove = next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                      and v.get_tooltip_text() == _("Remove from queue")
                      and "Other" in v.get_parent().get_tooltip_text())
        remove.emit("clicked")
        self.pump()
        self.assertEqual(fields[0].get_text(), "Cycle")
        self.assertTrue(advanced.get_expanded())
        export = next(v for v in descendants(editor) if isinstance(v, Gtk.CheckButton)
                      and v.get_label() == _("Export"))
        export.set_active(True)
        convert = next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                       and _("Convert") in (v.get_label(), v.get_tooltip_text()))
        with patch.object(w, "_choose_export_folder") as chooser:
            convert.emit("clicked")
            chooser.call_args.args[-1](self.root)
        self.wait_for(lambda: bool(list(self.root.glob("*.epub"))), "Missing metadata export", 20)
        book = load_book(next(self.root.glob("*.epub")))
        from malferma_libro.converter_cover import generate_cover
        self.assertEqual(book.cover, generate_cover(book.title, book.author, book.publication, "night"))
        self.assertEqual(book.publication, dict(series="Cycle", volume="2", publisher="Press",
                         year="2020", isbn="0306406152", genre="Novel", description="One\nTwo"))

    def test_direct_export_dialog(self):
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        w.show_epub_converter()
        editor = w._converter_window
        editor.set_default_size(420, 460)
        text = self.root / "Export.txt"
        text.write_text("A book for export.")
        self.assertTrue(self.drop_files(editor.file_drop_target, text))
        self.pump()
        export = next(v for v in descendants(editor) if isinstance(v, Gtk.CheckButton)
                      and v.get_label() == _("Export"))
        convert = next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                       and _("Convert") in (v.get_label(), v.get_tooltip_text()))
        self.assertFalse(export.get_active())
        export.set_active(True)
        self.pump()
        with patch.object(w, "_choose_export_folder") as chooser:
            convert.emit("clicked")
            chooser.assert_called_once()
            self.assertTrue(editor.get_visible())
            self.assertFalse(list(self.root.glob("*.epub")))
            chooser.call_args.args[-1](self.root)
        self.wait_for(lambda: bool(list(self.root.glob("*.epub"))), "Missing exported file", duration=15)
        self.pump(.5)
        self.assertEqual(self.library.books, [])
        self.assertEqual(len(list(self.root.glob("*.epub"))), 1)

    def test_popovers_have_no_pointer(self):
        w = self.window
        for popup in (w.main_menu_button.get_popover(), w.operation_popover,
                      w.library_controls.get_popover(), w.search_popover,
                      w.reader_tools_popover, w.accessibility_popover, w.page_jump_popover):
            self.assertFalse(popup.get_has_arrow())

    def test_converter_restores_options_only_after_explicit_choice(self):
        from malferma_libro.converter_batch import ConversionSource
        from malferma_libro.converter_resume import QueueJournal, load_saved_queue
        from malferma_libro.epub_converter import ConversionOptions
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        sources = [ConversionSource(self.root / "Book.pdf")]
        options = ConversionOptions(
            document_mode="text", image_width=1600, jpeg_quality=90, first_page=3,
            last_page=12, title="Example", author="Writer", language="fr",
            cover_path=self.root / "Cover.png", ocr_language="fra+deu",
            reflow=False, remove_margins=False, include_images=False,
        )
        QueueJournal(self.library, sources, options)
        with patch.object(w, "start_epub_conversion") as start:
            w.show_epub_converter()
            def response(text):
                next(item for item in descendants(w._converter_window)
                     if isinstance(item, Gtk.Button) and _(text) in
                     (item.get_label(), item.get_tooltip_text(),
                      *(v.get_text() for v in descendants(item) if isinstance(v, Gtk.Label)))).emit("clicked")
            response("Cancel")
            self.assertIsNotNone(load_saved_queue(self.library))
            w.show_epub_converter()
            response("Restore")
            self.pump()
            start.assert_not_called()
            resume = next(
                item for item in descendants(w._converter_window)
                if isinstance(item, Gtk.Button) and item.get_mapped()
                and (item.get_label() == _("Resume") or any(
                    isinstance(child, Gtk.Label) and child.get_text() == _("Resume")
                    for child in descendants(item)
                ))
            )
            resume.emit("clicked")
            start.assert_called_once_with(sources, options)
        w.show_epub_converter()
        w._converter_window.close()
        w.show_epub_converter()
        response("Clear queue")
        self.assertIsNone(load_saved_queue(self.library))
        w._converter_window.close()

    def test_converter_workspace_adapts_and_keeps_source_draft(self):
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        w.show_epub_converter()
        editor = w._converter_window
        editor.set_default_size(960, 620)
        text = self.root / "Book.txt"
        text.write_text("A story")
        self.assertTrue(self.drop_files(editor.file_drop_target, text))
        self.pump(.45)
        queue = next(v for v in descendants(editor) if isinstance(v, Gtk.ListView))
        listing = queue.get_ancestor(Gtk.ScrolledWindow)
        workspace = listing.get_parent()
        settings = listing.get_next_sibling()
        self.assertEqual(workspace.get_orientation(), Gtk.Orientation.HORIZONTAL)
        self.assertGreater(min(listing.get_width(), settings.get_width()), 300)
        entry = next(v for v in descendants(editor) if isinstance(v, Gtk.Entry) and v.get_mapped())
        entry.set_text("Draft")
        self.assertTrue(self.drop_files(editor.file_drop_target, self.root / "Travel.pdf"))
        editor.set_default_size(420, 460)
        self.pump(.5)
        self.assertEqual(workspace.get_orientation(), Gtk.Orientation.VERTICAL)
        self.assertGreater(listing.get_height(), 60)
        self.assertGreater(settings.get_height(), 80)
        remove = next(v for v in descendants(queue) if isinstance(v, Gtk.Button)
                      and v.get_tooltip_text() == _("Remove from queue")
                      and "Travel" in v.get_parent().get_tooltip_text())
        remove.emit("clicked")
        self.pump()
        self.assertEqual(entry.get_text(), "Draft")
        paths = [self.root / f"Book-{i}.txt" for i in range(400)]
        self.assertTrue(self.drop_files(editor.file_drop_target, *paths))
        self.pump()
        self.assertEqual(queue.get_model().get_n_items(), 401)
        # Shared profiles and cover styles also apply to multi-book TXT queues.
        self.assertTrue(settings.get_mapped())
        self.assertTrue(any(isinstance(v, Gtk.Button) and v.get_tooltip_text() == _("Save as new profile")
                            for v in descendants(settings)))
        self.assertTrue(any(v.get_mapped() and isinstance(v, Gtk.Button)
                            and _("Convert") in (v.get_label(), v.get_tooltip_text())
                            for v in descendants(editor)))
        editor.close()

    def test_converter_folder_picker_and_drop(self):
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        folder = self.root / "Collection"
        (folder / "Volume").mkdir(parents=True)
        (folder / "One.txt").write_text("First")
        (folder / "Volume" / "Two.txt").write_text("Second")
        (folder / "Cover.jpg").touch()
        w.show_epub_converter()
        editor = w._converter_window
        self.pump()
        model = next(v for v in descendants(editor) if isinstance(v, Gtk.ListView)).get_model()
        add = next(v for v in descendants(editor) if isinstance(v, Gtk.Button)
                   and v.get_tooltip_text() == _("Add folder…"))
        with patch.object(w, "_choose_export_folder") as chooser:
            add.emit("clicked")
            chooser.call_args.args[2](folder)
        self.wait_for(lambda: editor.folder_scan is None, "Folder search stalled")
        self.assertEqual(model.get_n_items(), 2)
        self.assertTrue(self.drop_files(editor.file_drop_target, folder))
        self.wait_for(lambda: editor.folder_scan is None, "Repeated search stalled")
        self.assertEqual(model.get_n_items(), 2)
        self.assertEqual(editor.pages.get_visible_child_name(), "editor")
        editor.close()

    def test_converter_drop_queue_options_and_metadata(self):
        from malferma_libro.i18n import _

        w, Gtk = self.window, self.Gtk
        w.show_epub_converter()
        dialog = w._converter_window
        dialog.set_default_size(420, 420)
        self.pump()

        def button(text):
            return next(widget for widget in descendants(dialog) if isinstance(widget, Gtk.Button)
                        and _(text) in (widget.get_label(), widget.get_tooltip_text()))

        queue = next(v for v in descendants(dialog) if isinstance(v, Gtk.ListView))
        model = queue.get_model()
        target = dialog.file_drop_target
        text = self.root / "Рассказ.txt"
        text.write_text("A story")
        pdf = self.root / "Travel.pdf"
        self.assertFalse(queue.get_mapped())
        self.assertTrue(self.drop_files(target, text))
        self.pump()
        self.assertTrue(queue.get_mapped())
        title = next(v for v in descendants(dialog) if isinstance(v, Gtk.Entry) and v.get_mapped())
        title.set_text("Draft")
        self.assertTrue(self.drop_files(target, text))
        self.assertEqual(model.get_n_items(), 1)
        self.assertEqual(title.get_text(), "Draft")
        self.assertTrue(self.drop_files(target, pdf))
        self.pump()
        self.assertEqual(model.get_n_items(), 2)
        self.assertFalse(title.get_mapped())
        self.assertEqual(model.get_item(0).source.overrides.title, "Draft")
        self.assertIs(w.open_button.get_next_sibling(), w.converter_button)
        w.converter_button.emit("clicked")
        self.assertIs(w._converter_window, dialog)

        def book_dialog():
            button("Settings").emit("clicked")
            self.pump()
            return next(win for win in Gtk.Window.get_toplevels()
                        if win.get_transient_for() is dialog and win.get_visible())

        def finish_book(win, action):
            # Cover reset is a different control inside the metadata pane.
            apply = next(v for v in descendants(win) if isinstance(v, Gtk.Button) and
                         _("Apply") in (v.get_label(), v.get_tooltip_text()) and v.get_mapped())
            next(v for v in descendants(apply.get_parent()) if isinstance(v, Gtk.Button) and
                 _(action) in (v.get_label(), v.get_tooltip_text()) and v.get_mapped()).emit("clicked")
            self.pump()

        win = book_dialog()
        entry = next(v for v in descendants(win) if isinstance(v, Gtk.Entry) and v.get_mapped())
        entry.set_text("Custom title")
        finish_book(win, "Apply")
        self.assertEqual(model.get_item(0).source.overrides.title, "Custom title")
        self.assertIsNone(model.get_item(1).source.overrides)
        with patch.object(w, "start_epub_conversion") as start:
            button("Convert").emit("clicked")
            chosen, shared = start.call_args.args
            self.assertEqual(chosen[0].overrides.title, "Custom title")
            self.assertEqual(shared.title, "")
        finish_book(book_dialog(), "Reset")
        self.assertIsNone(model.get_item(0).source.overrides)
        self.assertTrue(any(v.get_mapped() for v in descendants(dialog) if isinstance(v, Gtk.Switch)))
        button("Remove from queue").emit("clicked")
        self.assertEqual(model.get_n_items(), 1)
        button("Clear queue").emit("clicked")
        self.assertEqual(model.get_n_items(), 0)
        self.assertTrue(self.drop_files(target, text))
        self.pump()
        self.assertEqual(title.get_text(), "")
        title.set_text("A new title")
        with patch.object(w, "start_epub_conversion") as start:
            button("Convert").emit("clicked")
            chosen, options = start.call_args.args
            self.assertEqual([source.path for source in chosen], [text])
            self.assertEqual(options.title, "A new title")

    def test_restore_menu_after_removing_last_book(self):
        from gi.repository import Gio
        from malferma_libro.library_backup import export_library
        from malferma_libro.storage import Library

        w, Gtk = self.window, self.Gtk
        path = self.root / "Story.txt"
        path.write_text("Once upon a time")
        record = self.library.import_book(path)
        self.library.add_bookmark(record["id"], 0, 4, "Here")
        archive = self.root / "backup.zip"
        export_library(self.library, archive)
        self.library.remove_book(record["id"])
        with patch.object(Gtk.FileChooserNative, "show"):
            w.lookup_action("restore-library").activate(None)
            chooser = w._native_chooser
            file = Gio.File.new_for_path(str(archive))
            with patch.object(chooser, "get_file", return_value=file):
                chooser.emit("response", Gtk.ResponseType.ACCEPT)
        prompt = next(d for d in Gtk.Window.get_toplevels()
                      if isinstance(d, Gtk.MessageDialog) and d.get_transient_for() is w)
        self.assertFalse(self.library.books)
        prompt.response(Gtk.ResponseType.ACCEPT)
        for _i in range(100):
            self.pump(.05)
            if not w._tasks:
                break
        restored = Library(self.library.root).find(record["id"])
        self.assertEqual(restored["bookmarks"][0]["label"], "Here")

    def test_library_drop_copies_books_keeps_library_and_distinguishes_fb2_zip(self):
        from zipfile import ZipFile
        from test_books import FB2
        from malferma_libro.storage import Library

        window = self.window
        target = window.library_drop_target
        self.assertEqual(target.get_actions(), self.Gdk.DragAction.COPY)
        text = self.root / "Рассказ 1.txt"
        text.write_text("Test book")
        fb2 = self.root / "poem.FB2.ZIP"
        with ZipFile(fb2, "w") as archive:
            archive.writestr("poem.fb2", FB2)
        window.library_search.set_text("unrelated")
        for paths in ((text, fb2, text), (text,)):
            self.assertTrue(self.drop_files(target, *paths))
            for _i in range(100):
                self.pump(.05)
                if not window._tasks:
                    break
            self.assertEqual(len(self.library.books), 2)
            self.assertEqual(window.stack.get_visible_child_name(), "library")
            self.assertEqual(window.library_content.get_visible_child_name(), "books")
            self.assertEqual(window.library_search.get_text(), "")
        self.assertIsNone(window.book)
        text.unlink()
        fb2.unlink()
        fresh = Library(self.library.root)
        self.assertEqual(len(fresh.books), 2)
        self.assertTrue(all(Path(r["path"]).is_file() for r in fresh.books))

    def test_dropped_backup_requires_confirmation_and_preserves_current_books(self):
        from malferma_libro.storage import Library
        from malferma_libro.library_backup import export_library

        w = self.window
        first, second = self.root / "current.txt", self.root / "archived.txt"
        first.write_text("Current collection")
        second.write_text("Old collection")
        current = self.library.import_book(first)
        source = Library(self.root / "source")
        archived = source.import_book(second)
        archive = self.root / "Архив.zip"
        export_library(source, archive)
        with patch.object(w, "show_error") as error:
            self.assertFalse(self.drop_files(w.library_drop_target, first, archive))
            error.assert_called_once()
        for response in (self.Gtk.ResponseType.CANCEL, self.Gtk.ResponseType.ACCEPT):
            self.assertTrue(self.drop_files(w.library_drop_target, archive))
            self.pump()
            prompt = next(d for d in self.Gtk.Window.get_toplevels()
                          if isinstance(d, self.Gtk.MessageDialog) and d.get_transient_for() is w)
            self.assertIsNone(self.library.find(archived["id"]))
            prompt.response(response)
            for _i in range(100):
                self.pump(.05)
                if not w._tasks:
                    break
        self.assertIs(self.library.find(current["id"]), current)
        self.assertIsNotNone(self.library.find(archived["id"]))
        self.assertTrue(archive.exists())

    def test_library_backup_and_restore_run_through_reader_window(self):
        from malferma_libro.storage import Library

        self.open_text_book()
        original = self.window
        self.assertIsNotNone(original.lookup_action("backup-library"))
        self.assertIsNotNone(original.lookup_action("restore-library"))
        record = original.record
        self.library.add_bookmark(record["id"], 0, 0, "Opening", note="Keep this note")
        backup = self.root / "library.zip"
        self.assertEqual(original.transfer_library_backup(backup.with_suffix(""), restore=False).result(timeout=5), 1)
        self.pump()
        self.assertTrue(backup.is_file())

        arriving = Library(self.root / "arriving")
        with patch("malferma_libro.app.Library", return_value=arriving):
            window = self.ReaderWindow(self.application)
        self.addCleanup(window.close)
        window.present()
        self.pump()
        self.assertEqual(window.transfer_library_backup(backup, restore=True).result(timeout=5), 1)
        self.pump(0.35)
        self.assertEqual(window.stack.get_visible_child_name(), "library")
        self.assertEqual(window.library_content.get_visible_child_name(), "books")
        self.assertEqual(arriving.last_opened_book()["bookmarks"][0]["note"], "Keep this note")

    def test_markdown_footnote_opens_without_return_link_or_reader_jump(self):
        from malferma_libro.markup import load_markdown

        path = self.root / "footnotes.md"
        path.write_text("# Start\n\nRead the note[^one].\n\n[^one]: First note.\n", encoding="utf-8")
        book = load_markdown(path)
        window = self.window
        window.page_layout_selector.set_selected(0)
        record = self.library.import_book(path, book)
        window.show_book(record, book)
        self.pump(0.35)
        note, = book.chapters[0].footnotes
        before = window.current_offset()
        iterator = window.reader_iter_at_offset(note.start)
        self.assertTrue(window.show_footnote_at(iterator))
        self.pump()
        dialog = window.note_popup
        self.assertIs(dialog.get_parent(), window.text_view)
        buffer = next(w for w in descendants(dialog) if isinstance(w, self.Gtk.TextView)).get_buffer()
        self.assertEqual(buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False), "First note.")
        dialog.popdown()
        self.pump()
        self.assertEqual(window.current_offset(), before)

    def test_footnote_popup_grows_then_scrolls_without_moving_the_book(self):
        from malferma_libro.books import Footnote

        self.open_text_book()
        window = self.window
        self.assertFalse(window._restoring)
        chapter = window.book.chapters[0]
        iterator = window.reader_iter_at_offset(1)
        window.buffer.apply_tag(window.footnote_tag, window.reader_iter_at_offset(0),
                                window.reader_iter_at_offset(7))
        initial = window.current_offset()
        sizes = []
        for note_text in ("Short note.", "A somewhat longer line with more text.\n" * 7,
                          "A long note that needs room.\n" * 400):
            chapter.footnotes[:] = [Footnote(0, 7, note_text)]
            self.assertTrue(window.show_footnote_at(iterator))
            self.pump(0.35)
            dialog = window.note_popup
            scroll = next(w for w in descendants(dialog) if isinstance(w, self.Gtk.ScrolledWindow))
            adjustment = scroll.get_vadjustment()
            can_scroll = adjustment.get_upper() > adjustment.get_page_size() + 1
            sizes.append((dialog.get_width(), dialog.get_height(), can_scroll))
            dialog.popdown()
            self.pump()
            self.assertIsNone(window.note_popup)
            self.assertEqual(window.current_offset(), initial)
        short, medium, long = sizes
        self.assertEqual(short[0], medium[0], sizes)
        self.assertLess(short[1], medium[1], sizes)
        self.assertLess(medium[1], long[1], sizes)
        self.assertLessEqual(long[1], window.get_height(), sizes)
        self.assertFalse(short[2])
        self.assertFalse(medium[2], sizes)
        self.assertTrue(long[2])

    def test_markdown_contents_link_opens_outline_without_changing_text(self):
        from malferma_libro.markup import load_markdown

        path = self.root / "contents.md"
        path.write_text("[TOC]\n\n# First\n\nSome text.\n\n# Second\n\nAnother passage.",
                        encoding="utf-8")
        book = load_markdown(path)
        window = self.window
        window.page_layout_selector.set_selected(0)
        window.show_book(self.library.import_book(path, book), book)
        self.pump()
        window.reader_split.set_show_sidebar(False)
        content = window.text_view.get_buffer()
        self.assertTrue(window.show_footnote_at(content.get_iter_at_offset(1)))
        self.assertTrue(window.reader_split.get_show_sidebar())
        self.assertTrue(book.chapters[0].text.startswith("[TOC]"))

    def test_reading_recovers_position_on_startup_or_explicit_action(self):
        window = self.window
        self.open_text_book(repetitions=2000)
        record = window.record
        for auto in (True, False):
            with self.subTest(auto=auto):
                window.stack.set_visible_child_name("library")
                window.clear_open_book()
                self.library.update_reading_progress(record["id"], 0, 6043, 21)
                self.library.settings["reopen_last_book"] = auto
                window._startup_handled = False
                window.maybe_reopen_last_book()
                self.assertEqual(window.stack.get_visible_child_name(), "library")
                if not auto:
                    self.assertIsNone(window.book)
                    window.reading_button.emit("clicked")
                serial = window._book_serial
                window.reading_button.emit("clicked")
                self.assertEqual(window._book_serial, serial)
                self.pump(0.7)
                self.assertIs(window.record, record)
                self.assertEqual(window.stack.get_visible_child_name(), "reader")
                start, end = window.visible_text_offsets()
                self.assertLessEqual(start, 6043)
                self.assertGreater(end, 6043)

    def test_reading_with_no_previous_book_keeps_library_visible(self):
        self.window.reading_button.emit("clicked")
        self.pump()
        self.assertEqual(self.window.stack.get_visible_child_name(), "library")

    def test_ui_round_trip_keeps_main_loop_responsive(self):
        w = self.window
        self.open_text_book()
        stamps = [time.monotonic()]

        def pulse():
            stamps.append(time.monotonic())
            return True

        timer = self.GLib.timeout_add(25, pulse)
        try:
            for width in (580, 1120, 620, 1040):
                w.stack.set_visible_child_name("library")
                w.set_default_size(width, 560)
                self.pump(.35)
                self.assertTrue(w.library_list.get_mapped())
                w.show_epub_converter()
                editor = w._converter_window
                editor.set_default_size(width, 480)
                self.assertTrue(self.drop_files(editor.file_drop_target, self.root / "fixture.txt"))
                self.pump(.25)
                self.assertTrue(editor.get_mapped())
                editor.close()
                self.pump(.15)
                self.assertIsNone(w._converter_window)
                w.show_preferences()
                prefs = w.preferences_window
                prefs.set_default_size(width, 490)
                prefs.set_visible_page(w.reading_preferences_page)
                self.pump(.35)
                self.assertTrue(w.font_selector.get_mapped())
                prefs.close()
                self.pump(.15)
                w.reading_button.emit("clicked")
                self.pump(.35)
                self.assertTrue(w.text_view.get_mapped())
                self.assertEqual(w.book.title, "Interface fixture")
                self.assertFalse(any(x.get_visible() and x.get_transient_for() is w
                                     for x in self.Gtk.Window.get_toplevels()))
        finally:
            self.GLib.source_remove(timer)
        stamps.append(time.monotonic())
        self.assertGreater(len(stamps), 20)
        delays = sorted(b - a for a, b in zip(stamps, stamps[1:]))
        print(f"UI pulse 25ms: p95={delays[int(.95 * len(delays))]*1000:.1f}ms "
              f"max={delays[-1]*1000:.1f}ms", flush=True)
        self.assertLess(delays[-1], 1.0, "Main loop blocked for a second")

    def test_library_layout_and_continue_card_follow_width_and_sort(self):
        from malferma_libro.books import Book, Chapter

        self.open_text_book()
        window = self.window
        recent_id = window.record["id"]
        for title in ("A first", "Z last"):
            path = self.root / f"{title}.txt"
            path.write_text(title)
            self.library.import_book(path, Book(title, "", [Chapter("One", title)], "TXT"))
        window.set_default_size(1100, 700)
        window.stack.set_visible_child_name("library")
        self.pump(0.5)

        first, second, third = direct_children(window.library_list)
        self.assertEqual(first.book_id, recent_id)
        self.assertEqual(first.cover_thumbnail.cover_size, (44, 60))
        self.assertFalse(window.continue_button.get_visible())
        first_bounds, second_bounds, third_bounds = (
            row.compute_bounds(window.library_list)[1] for row in (first, second, third)
        )
        self.assertEqual(first_bounds.get_y(), second_bounds.get_y())
        self.assertGreater(second_bounds.get_x(), first_bounds.get_x())
        self.assertGreater(third_bounds.get_y(), first_bounds.get_y())

        menu = next(widget for widget in descendants(first) if isinstance(widget, self.Gtk.MenuButton))
        menu_bounds = menu.compute_bounds(first)[1]
        self.assertAlmostEqual(first.get_width() - menu_bounds.get_x() - menu_bounds.get_width(), 6, delta=3)
        self.assertAlmostEqual(menu_bounds.get_y(), 5, delta=3)
        window.reading_button.emit("clicked")
        self.assertEqual(window.stack.get_visible_child_name(), "reader")
        self.assertEqual(window.record["id"], recent_id)
        window.stack.set_visible_child_name("library")
        self.pump()
        first, second, third = direct_children(window.library_list)
        with patch.object(window, "open_library_book") as open_book:
            window.library_list.emit("child-activated", first)
            open_book.assert_called_once_with(recent_id)

        for width in (840, 560):
            window.set_default_size(width, 600)
            self.pump(0.5)
            first_bounds, second_bounds = (
                row.compute_bounds(window.library_list)[1] for row in (first, second)
            )
            self.assertEqual(first_bounds.get_x(), second_bounds.get_x())
            self.assertGreater(second_bounds.get_y(), first_bounds.get_y())

        window.library_sort.set_selected(2)
        self.pump()
        self.assertTrue(window.continue_button.get_mapped())
        self.assertLess(window.continue_button.get_height(), 180)
        valid, bounds = window.continue_cover.compute_bounds(window.continue_button)
        self.assertTrue(valid)
        self.assertLess(bounds.get_x(), 48)
        self.assertLessEqual(bounds.get_width(), 80)
        window.library_filter.set_selected(1)
        self.pump()
        self.assertFalse(window.continue_button.get_visible())
        window.library_search.set_text("No matching book")
        window.refresh_library()
        self.pump()
        self.assertEqual(window.library_content.get_visible_child_name(), "no-results")

    def test_recently_added_sort_keeps_the_continue_reading_card(self):
        from malferma_libro.live_i18n import localized as _

        self.open_text_book()
        last_opened = self.window.record["id"]
        path = self.root / "Just added.txt"
        path.write_text("Not yet opened")
        newest = self.library.import_book(path)
        window = self.window
        window.stack.set_visible_child_name("library")
        window.refresh_library()
        self.pump()
        self.assertEqual(next(direct_children(window.library_list)).book_id, last_opened)
        self.assertFalse(window.continue_button.get_visible())

        model = window.library_sort.get_model()
        labels = [model.get_string(index) for index in range(model.get_n_items())]
        self.assertIn(str(_("Recently added")), labels)
        window.library_sort.set_selected(labels.index(str(_("Recently added"))))
        self.pump()
        self.assertEqual(next(direct_children(window.library_list)).book_id, newest["id"])
        self.assertTrue(window.continue_button.get_mapped())
        window.continue_button.emit("clicked")
        self.pump()
        self.assertEqual(window.stack.get_visible_child_name(), "reader")
        self.assertEqual(window.record["id"], last_opened)

    def test_book_actions_scroll_escape_and_overflow_hints(self):
        from unittest.mock import Mock
        from malferma_libro.dialog_ui import _show_overflow_hint

        Gtk, w = self.Gtk, self.window
        author = "<Writer> & " + "Long name " * 60
        self.open_text_book(author=author)
        w.stack.set_visible_child_name("library")
        self.wait_for(w.library_list.get_mapped, "Library did not open")
        self.pump(.4)
        w.set_default_size(580, 420)
        self.pump(.4)
        row = w.library_list.get_first_child()

        def find_label(value):
            return next(x for x in descendants(row) if isinstance(x, Gtk.Label)
                        and x.get_text() == value)

        hint = Mock()
        long_label = find_label(author)
        self.assertTrue(long_label.get_has_tooltip())
        self.assertTrue(_show_overflow_hint(long_label, 0, 0, False, hint))
        hint.set_text.assert_called_once_with(author)
        short = find_label("Interface fixture")
        short.set_text("A")
        self.pump(.4)
        self.assertFalse(_show_overflow_hint(short, 0, 0, False, hint))
        menu = next(x for x in descendants(row) if isinstance(x, Gtk.MenuButton))
        with patch.dict(w._format_groups, {w.record["id"]: [w.record] * 18}):
            menu.popup()
            self.pump(.35)
            pop = menu.get_popover()
            self.assertIs(w._book_actions, pop)
            scroll = pop.get_child()
            adj = scroll.get_vadjustment()
            self.assertGreater(adj.get_upper(), adj.get_page_size())
            self.assertLess(scroll.get_height(), w.get_height())
            adj.set_value(adj.get_upper())
            self.pump()
            self.assertGreater(adj.get_value(), 0)
            w.set_focus(None)
            self.assertTrue(w.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0)))
            self.pump(.35)
            self.assertFalse(pop.get_mapped())
            self.assertIsNone(w._book_actions)

    def test_collection_and_shelf_editors_cancel_and_default(self):
        from malferma_libro.i18n import _

        Gtk, w = self.Gtk, self.window
        self.open_text_book()
        with patch.object(w, "feature_save", return_value=True) as save:
            for launch in (w.edit_shelf, lambda: w.edit_collections(w.record)):
                launch()
                self.pump()
                editor = next(x for x in Gtk.Window.get_toplevels()
                              if x.get_transient_for() is w and x.get_visible())
                self.assertTrue(editor.get_modal())
                entry = next(x for x in descendants(editor) if isinstance(x, Gtk.Entry))
                self.assertTrue(entry.get_activates_default())
                self.assertTrue(editor.get_default_widget().has_css_class("suggested-action"))
                entry.set_text("Draft")
                cancel = next(x for x in descendants(editor) if isinstance(x, Gtk.Button)
                              and x.get_label() == _("Cancel"))
                cancel.emit("clicked")
                self.pump()
                self.assertFalse(editor.get_visible())
                save.assert_not_called()
            w.edit_collections(w.record)
            self.pump()
            editor = next(x for x in Gtk.Window.get_toplevels()
                          if x.get_transient_for() is w and x.get_visible())
            entry = next(x for x in descendants(editor) if isinstance(x, Gtk.Entry))
            entry.set_text("Travel")
            entry.get_delegate().emit("activate")
            self.pump(.45)
            save.assert_called_once_with(w.record["id"], "collections", "Travel")
            self.assertFalse(editor.get_visible())

    def test_reader_context_menu_tracks_selection(self):
        w = self.window
        self.open_text_book()
        w.show_reader_context_menu(80, 90)
        self.pump(.3)
        pop = w.reading_context_popover
        self.assertTrue(pop.get_mapped())
        self.assertTrue(w.select_context_button.get_mapped())
        self.assertFalse(w.copy_context_button.get_mapped())
        pop.popdown()
        self.pump(.3)
        w.buffer.select_range(w.buffer.get_start_iter(), w.buffer.get_iter_at_offset(5))
        w.show_reader_context_menu(80, 90)
        self.pump(.3)
        self.assertTrue(w.copy_context_button.get_mapped())
        self.assertTrue(w.print_context_button.get_mapped())
        pop.popdown()

    def test_library_book_can_be_removed_from_its_menu(self):
        from malferma_libro.live_i18n import localized as _

        self.open_text_book()
        window = self.window
        book_id, managed = window.record["id"], Path(window.record["path"])
        window.stack.set_visible_child_name("library")
        self.pump()
        row = window.library_list.get_first_child()
        menu_button = next(widget for widget in descendants(row) if isinstance(widget, self.Gtk.MenuButton))

        self.assertIsNone(menu_button.get_popover())

        def respond(response):
            menu_button.popup()
            popover = menu_button.get_popover()
            remove = next(widget for widget in descendants(popover) if widget.has_css_class("destructive-action"))
            remove.emit("clicked")
            windows = self.Gtk.Window.get_toplevels()
            dialog = next(item for item in windows if isinstance(item, self.Gtk.MessageDialog)
                          and item.get_visible() and item.get_property("text") == str(_("Delete book")))
            dialog.response(response)
            self.pump()

        respond(self.Gtk.ResponseType.CANCEL)
        self.assertTrue(managed.is_file())
        self.assertIsNotNone(self.library.find(book_id))
        respond(self.Gtk.ResponseType.ACCEPT)
        self.assertIsNone(self.library.find(book_id))
        self.assertFalse(managed.exists())
        self.assertTrue((self.root / "fixture.txt").is_file())
        self.assertIsNone(window.book)
        self.assertFalse(window.continue_button.get_visible())
        self.assertEqual(window.library_content.get_visible_child_name(), "empty")

    def test_text_size_has_one_group_in_accessibility_menu(self):
        window = self.window
        buttons = (window.text_size_decrease, window.text_size_reset, window.text_size_increase)
        for control in buttons:
            self.assertIs(control.get_parent(), window.text_size_actions)
            self.assertTrue(control.is_ancestor(window.accessibility_content))
        # A MenuButton's popover remains in the header's widget ancestry even
        # though it is displayed in a separate surface. Check its actual owner.
        self.assertTrue(window.text_size_actions.is_ancestor(window.accessibility_popover))
        for obsolete in ("text_size_menu_button", "compact_text_size_buttons", "accessibility_text_increase"):
            self.assertFalse(hasattr(window, obsolete))
        self.open_text_book()
        self.assertEqual(window.font_size.get_value_as_int(), 20)
        window.text_size_increase.emit("clicked")
        self.assertEqual(window.font_size.get_value_as_int(), 22)
        window.text_size_reset.emit("clicked")
        self.assertEqual(window.font_size.get_value_as_int(), 20)
        self.assertFalse(window.text_size_reset.get_sensitive())
        window.font_size.set_value(96)
        self.assertFalse(window.text_size_increase.get_sensitive())

    def test_toc_is_the_single_chapter_list_and_tools_are_document_only(self):
        self.open_text_book()
        self.assertFalse(hasattr(self.window, "chapter_dropdown"))
        self.assertFalse(hasattr(self.window, "compact_previous_button"))
        self.assertTrue(self.window.book_start.get_visible())
        self.assertTrue(self.window.book_end.get_visible())
        self.assertFalse(self.window.reader_tools_button.get_visible())
        self.assertIsNotNone(self.window.toc.get_first_child())

    def test_accessibility_does_not_repeat_the_settings_button(self):
        from malferma_libro.live_i18n import localized
        settings = str(localized("Settings"))
        buttons = [widget for widget in descendants(self.window.accessibility_content)
                   if isinstance(widget, self.Gtk.Button) and widget.get_label() == settings]
        self.assertEqual(buttons, [])
        self.assertIsNotNone(self.window.lookup_action("preferences"))

    def test_shelf_and_quote_languages(self):
        from malferma_libro.i18n import SUPPORTED_LANGUAGES, translation_for
        w = self.window
        self.open_text_book()
        for code in SUPPORTED_LANGUAGES:
            with self.subTest(language=code):
                w.apply_interface_language(code)
                catalog = translation_for(code)
                tr = catalog.gettext
                self.assertEqual(w.shelf_toggle.get_label(), tr("Show shelves"))
                converter_label = next(x for x in descendants(w.shelf_converter)
                                       if isinstance(x, self.Gtk.Label))
                self.assertEqual(converter_label.get_text(), tr("EPUB converter"))
                quote_label = next(x for x in descendants(w.quick_quotes) if isinstance(x, self.Gtk.Label))
                self.assertEqual(quote_label.get_text(), tr("Quotes"))
                self.assertEqual(w.color_names(), list(map(tr, ("Yellow", "Green", "Blue", "Pink", "Violet"))))
                for show, key in ((w.edit_shelf, "Smart shelf"), (w.quote_list, "My quotes")):
                    show()
                    self.pump(0.03)
                    popup = next(item for item in self.Gtk.Window.get_toplevels()
                                 if item.get_transient_for() is w and item.get_visible())
                    self.assertEqual(popup.get_title(), tr(key))
                    popup.destroy()
        w.apply_interface_language("en")

    def test_interface_catalogs_switch_live(self):
        self.open_text_book()
        window = self.window
        for language, expected in (("en", "Read aloud"), ("ru", "Озвучить"), ("de", "Vorlesen"),
                                   ("uk", "Озвучити"), ("sr", "Читај наглас"), ("sr_Latn", "Read aloud"),
                                   ("ja", "読み上げる"), ("zh", "朗读"), ("ko", "낭독"), ("en", "Read aloud")):
            with self.subTest(language=language):
                window.apply_interface_language(language)
                self.pump()
                self.assertEqual(window.speech_play.get_tooltip_text(), expected)
                self.assertIsInstance(window.speech_play.get_child(), self.Gtk.Image)
                self.assertEqual(window.book.title, "Interface fixture")

    def test_page_spacing_is_shared_and_persistent(self):
        from gi.repository import Adw
        from malferma_libro.storage import Library

        self.open_text_book(repetitions=800)
        w = self.window
        w.apply_interface_language("ru")
        w.show_preferences()
        self.pump()
        control = w.page_line_spacing
        self.assertEqual(control.get_ancestor(Adw.PreferencesGroup).get_title(), "Типографика")
        self.assertEqual(control.get_ancestor(Adw.ActionRow).get_title(), "Межстрочный интервал")
        initial = w.text_view.get_pixels_inside_wrap()
        with patch.object(self.library, "update_settings", wraps=self.library.update_settings) as save:
            control.set_value(1.7)
            save.assert_called_once()
        self.assertGreater(w.text_view.get_pixels_inside_wrap(), initial)
        self.assertAlmostEqual(w.accessibility_line_spacing.get_value(), 1.7)
        self.assertAlmostEqual(Library(self.library.root).settings["line_spacing"], 1.7)
        w.accessibility_line_spacing.set_value(1.4)
        self.assertAlmostEqual(control.get_value(), 1.4)
        with patch.object(self.library, "update_settings", side_effect=OSError("disk full")), patch.object(w, "show_error"):
            control.set_value(1.9)
        for spin in (control, w.line_spacing, w.accessibility_line_spacing):
            self.assertAlmostEqual(spin.get_value(), 1.4)
        w.preferences_window.close()

    def test_reader_layout_and_panel_preferences_apply_live(self):
        from malferma_libro.books import Book, Chapter

        window = self.window
        text = "\n".join(f"Paragraph {i}. " + "A line of text in the book. " * 7 for i in range(120))
        book = Book("Spread fixture", "", [Chapter("Opening", text)], "TXT", language="de-DE")
        path = self.root / "spread.txt"
        path.write_text(text)
        record = self.library.import_book(path, book)
        window.show_book(record, book)
        window.auto_text_layout_switch.set_active(True)
        self.assertTrue(window.reader_width.get_sensitive())
        self.assertFalse(window.reader_margin.get_sensitive())
        self.assertFalse(window.reader_hyphens_tag.get_property("insert-hyphens"))
        window.text_hyphenation_switch.set_active(True)
        self.assertEqual(window.reader_hyphens_tag.get_property("language"), "de-de")
        self.assertTrue(window.page_layout_button.is_ancestor(window.header))
        window.page_layout_button.popup()
        self.pump()
        window.page_layout_options[1].set_active(True)
        self.pump(0.7)
        self.assertEqual(window.page_layout_selector.get_selected(), 1)
        self.assertTrue(window.text_columns.has_css_class("reader-spread"))
        views = [window.text_view, *(view for _scroll, view in window.extra_text_columns)]
        self.assertEqual(window.text_columns.get_spacing(), 10)
        self.assertEqual(window.text_columns.get_margin_start(), 14)
        self.assertEqual(window.text_columns.get_margin_end(), 14)
        self.assertEqual(window.text_columns.get_margin_top(), window.text_columns.get_spacing())
        self.assertEqual(window.text_columns.get_margin_bottom(), window.text_columns.get_spacing())
        self.assertEqual(len(window.page_layout_options), 3)
        self.assertIsNone(window.text_columns.get_next_sibling())
        self.assertTrue(all(view.get_mapped() and view.get_opacity() > 0 for view in views))
        tops = [view.get_visible_rect().y for view in views]
        self.assertEqual(tops, sorted(set(tops)))
        from malferma_libro.book_pagination import reference_page_range
        previous_end = None
        for view, number in zip(views, window.text_page_numbers):
            self.assertTrue(number.get_mapped())
            self.assertEqual(number.get_opacity(), 1)
            start, end = window.visible_text_offsets(view)
            if previous_end is not None:
                self.assertEqual(start, previous_end)
            previous_end = end
            span = reference_page_range(window._reading_progress_index, 0, start, end)
            expected = str(span.first) if span.first == span.last else f"{span.first}–{span.last}"
            self.assertEqual(number.get_label(), expected)
        scrollers = [window.reader_scroll, *(scroll for scroll, _view in window.extra_text_columns)]
        self.assertTrue(all(scroll.get_policy()[1] == self.Gtk.PolicyType.EXTERNAL for scroll in scrollers))
        first, stop = window.visible_text_offsets()
        self.assertGreater(stop, first)
        window.change_chapter(1)
        self.pump(0.7)
        next_start, next_stop = window.visible_text_offsets()
        self.assertEqual(next_start, stop)
        self.assertGreater(next_stop, next_start)
        window.change_chapter(-1)
        self.pump(0.7)
        self.assertEqual(window.visible_text_offsets()[0], first)
        adjustment = window.reader_scroll.get_vadjustment()
        adjustment.set_value(adjustment.get_page_size() / 2)
        self.pump()
        self.assertGreater(window.visible_text_offsets()[0], first)
        self.assertTrue(window.reader_hyphens_tag.get_property("insert-hyphens"))
        self.assertEqual(window.page_scale.get_adjustment().get_upper(), window._current_page_span.pages)
        self.assertEqual(self.library.settings["pages_per_view"], 2)
        for key in ("search", "sidebar_title", "slider", "page_count", "percentage", "narration", "auto_scroll"):
            window.reader_element_switches[key].set_active(False)
        self.pump()
        self.assertFalse(window.search_button.get_visible())
        self.assertFalse(window.contents_heading.get_visible())
        self.assertTrue(window.sleep_button.get_visible())
        self.assertTrue(window.reader_footer.get_visible())
        window.reader_element_switches["sleep_timer"].set_active(False)
        self.pump()
        self.assertFalse(window.sleep_button.get_visible())
        self.assertFalse(window.reader_footer.get_visible())
        self.assertTrue(window.main_menu_button.get_visible())
        window.stack.set_visible_child_name("library")
        self.pump()
        self.assertTrue(window.search_button.get_visible())
        self.assertFalse(window.page_layout_button.get_visible())
        heading = window.header_titles.get_visible_child()
        self.assertEqual(heading.get_orientation(), self.Gtk.Orientation.HORIZONTAL)
        self.assertIn("1", window.library_count.get_label())

    def test_reader_panel_sizes_apply_and_persist(self):
        from malferma_libro.storage import Library

        self.open_text_book()
        window = self.window
        window.reader_split.set_show_sidebar(True)
        sizes = window.reader_panel_sizes
        sizes["reader_header_height"].set_value(52)
        sizes["reader_footer_height"].set_value(54)
        sizes["reader_sidebar_width"].set_value(264)
        self.pump(0.5)
        self.assertAlmostEqual(window.header.get_height(), 52, delta=2)
        tall_header = window.header.get_height()
        self.assertAlmostEqual(window.reader_footer.get_height(), 54, delta=2)
        self.assertAlmostEqual(window.reader_split.get_sidebar().get_width(), 264, delta=2)
        sizes["reader_sidebar_width"].set_value(152)
        self.pump(0.4)
        self.assertAlmostEqual(window.reader_split.get_sidebar().get_width(), 152, delta=2)
        sizes["reader_header_height"].set_value(28)
        sizes["reader_footer_height"].set_value(32)
        self.pump()
        self.assertEqual(window.header.get_size_request()[1], 28)
        # Native decorations can make the smallest usable bar taller than
        # the requested minimum. It must still shrink from the tall preset.
        self.assertLess(window.header.get_height(), tall_header)
        self.assertLess(window.reader_footer.get_height(), 36)
        sizes["reader_header_height"].set_value(52)
        sizes["reader_footer_height"].set_value(54)
        settings = Library(self.root / "library").settings
        self.assertEqual(settings["reader_header_height"], 52)
        self.assertEqual(settings["reader_footer_height"], 54)
        self.assertEqual(settings["reader_sidebar_width"], 152)

    def test_panel_icons_follow_compact_and_tall_sizes(self):
        self.open_text_book()
        self.pump(0.4)
        window = self.window
        top_icon = window.open_button.get_child()
        bottom_icon = window.speech_play.get_child()
        layout_icon = next(item for item in descendants(window.page_layout_button)
                           if isinstance(item, self.Gtk.Image) and item.get_mapped())
        icons = top_icon, bottom_icon, layout_icon
        normal = [icon.get_width() for icon in icons]
        sizes = window.reader_panel_sizes
        sizes["reader_header_height"].set_value(18)
        sizes["reader_footer_height"].set_value(20)
        self.pump(0.5)
        self.assertAlmostEqual(window.header.get_height(), 18, delta=1)
        self.assertAlmostEqual(window.reader_footer.get_height(), 20, delta=1)
        self.assertTrue(all(icon.get_width() < width for icon, width in zip(icons, normal)))
        sizes["reader_header_height"].set_value(64)
        sizes["reader_footer_height"].set_value(64)
        settings = self.Gtk.Settings.get_default()
        previous = settings.get_property("gtk-decoration-layout")
        self.addCleanup(settings.set_property, "gtk-decoration-layout", previous)
        settings.set_property("gtk-decoration-layout", "icon:minimize,maximize,close")
        window.set_default_size(900, 600)
        self.pump(0.4)
        self.assertLessEqual(window.header.measure(self.Gtk.Orientation.HORIZONTAL, -1)[0],
                             window.get_width())
        window.set_default_size(560, 520)
        self.pump(0.5)
        self.assertAlmostEqual(window.header.get_height(), 64, delta=1)
        self.assertLessEqual(window.header.measure(self.Gtk.Orientation.HORIZONTAL, -1)[0],
                             window.get_width())
        self.assertTrue(window.page_jump.is_ancestor(window.narrow_document_row))
        self.assertLessEqual(window.narrow_document_row.measure(self.Gtk.Orientation.HORIZONTAL, -1)[0],
                             window.get_width())
        self.assertAlmostEqual(window.reader_footer.get_height(), 64, delta=1)
        for name, icon, width in zip(("open", "play", "layout"), icons, normal):
            self.assertGreater(icon.get_width(), width, name)
        self.assertLessEqual(window.get_width(), 560)

    def test_page_slider_and_labels_follow_footer_height(self):
        self.open_text_book(repetitions=360)
        self.pump(0.4)
        window = self.window
        scale = window.page_scale
        track = next(item for item in descendants(scale) if item.get_css_name() == "trough")
        thumb = next(item for item in descendants(scale) if item.get_css_name() == "slider")
        self.assertTrue(thumb.get_mapped())
        normal_track, normal_thumb = track.get_height(), thumb.get_width()
        self.assertAlmostEqual(normal_thumb, 16, delta=2)
        expected = self.Gdk.RGBA()
        expected.parse("#557585")
        for control in (scale, window.high_contrast_switch):
            found, accent = control.get_style_context().lookup_color("accent_bg_color")
            self.assertTrue(found)
            self.assertTrue(accent.equal(expected), accent.to_string())
        labels = (window.page_number_label, window.reading_progress)
        normal_labels = [label.measure(self.Gtk.Orientation.VERTICAL, -1)[0] for label in labels]
        height = window.reader_panel_sizes["reader_footer_height"]
        height.set_value(20)
        self.pump(0.5)
        self.assertAlmostEqual(window.reader_footer.get_height(), 20, delta=1)
        self.assertLess(track.get_height(), normal_track)
        self.assertLess(thumb.get_width(), normal_thumb)
        for label, normal in zip(labels, normal_labels):
            self.assertLess(label.measure(self.Gtk.Orientation.VERTICAL, -1)[0], normal)
        height.set_value(64)
        self.pump(0.5)
        self.assertGreater(track.get_height(), normal_track)
        self.assertGreater(thumb.get_width(), normal_thumb)
        for label, normal in zip(labels, normal_labels):
            self.assertGreater(label.measure(self.Gtk.Orientation.VERTICAL, -1)[0], normal)

    def test_windowed_bars_reserve_space_only_when_revealed(self):
        self.open_text_book()
        window = self.window
        window.focus_reading_surface()
        window.windowed_hide_switch.set_active(True)
        window._immersive_pointer_leave(None)
        self.pump()
        full_height = window.reader_surface.get_height()
        for edge, bar in ((1, window.top_bars), (window.get_height() - 1, window.bottom_bars)):
            window._immersive_pointer_motion(None, 100, edge)
            self.pump()
            self.assertTrue(bar.get_mapped())
            self.assertEqual(bar.get_opacity(), 1)
            self.assertLess(window.reader_surface.get_height(), full_height)
            window._immersive_pointer_motion(None, 100, window.get_height() // 2)
            self.pump()
            self.assertEqual(window.reader_surface.get_height(), full_height)

    def test_fullscreen_bars_hide_and_pin_independently(self):
        self.open_text_book()
        window = self.window
        window.set_focus_visible(False)
        with patch.object(window, "is_fullscreen", return_value=True):
            with patch("malferma_libro.immersive.time.monotonic", return_value=100):
                window.sync_immersive()
            with patch("malferma_libro.immersive.time.monotonic", return_value=103):
                window.sync_immersive()
                self.assertFalse(window.top_bars.get_visible())
                self.assertFalse(window.bottom_bars.get_visible())
                window._immersive_pointer_motion(None, 0, window.get_height() - 1)
                self.assertFalse(window.top_bars.get_visible())
                self.assertTrue(window.bottom_bars.get_visible())
                window._immersive_pointer_leave(None)
                window.pin_header_switch.set_active(True)
            with patch("malferma_libro.immersive.time.monotonic", return_value=106):
                window.sync_immersive()
                self.assertTrue(window.top_bars.get_visible())
                self.assertFalse(window.bottom_bars.get_visible())
                window.pin_footer_switch.set_active(True)
                self.assertTrue(window.bottom_bars.get_visible())
            self.assertFalse(self.library.settings["auto_hide_header"])
            self.assertFalse(self.library.settings["auto_hide_footer"])

    def test_catalog_full_search_is_not_a_recent_section(self):
        from malferma_libro.opds import Acquisition, CatalogEntry, CatalogPage

        w = self.window
        with patch.object(w, "restore_catalog"):
            w.navigate_section("catalogs")
        w.catalog_search_scope.set_selected(1)
        w.catalog_search.set_text("Private")
        book = Acquisition("https://example.org/a", "text/plain", "TXT")
        page = CatalogPage("Private", [CatalogEntry("Book", "", "", None, [book])],
                           "https://example.org/next", None)
        with patch.object(w._catalog_session, "search", return_value=(page, "https://example.org/find/Private")):
            w.catalog_search.emit("activate")
            for _ in range(30):
                self.pump(.1)
                if not w._tasks:
                    break
        group = w.catalog_list.get_first_child().get_child()
        w.catalog_grid.set_active(True)
        self.assertTrue(hasattr(group.get_last_child().get_prev_sibling().get_first_child(), "cards"))
        group.get_last_child().emit("clicked")
        self.assertIs(w.catalog_page, page)
        self.assertEqual(self.library.settings["catalog_recent"], [])
        self.assertFalse(w.catalog_crumbs.get_visible())

    def test_catalog_pins_paths_and_grid(self):
        from malferma_libro.opds import Acquisition, CatalogEntry, CatalogPage

        w = self.window
        with patch.object(w, "restore_catalog"):
            w.navigate_section("catalogs")
        root = self.library.catalogs[1]["url"]
        row = w.catalog_sources.get_row_at_index(1)
        row.get_child().get_last_child().emit("clicked")
        self.assertEqual(w.catalog_sources.get_row_at_index(0).source_index, 1)
        w.open_catalog(root, reset_history=True, prepared=CatalogPage("Root", [], None, None))
        self.assertEqual(w.catalog_sources.get_selected_row().source_index, 1)
        formats = [Acquisition(root + "/a", "text/plain", "TXT"), Acquisition(root + "/b", "application/pdf", "PDF")]
        page = CatalogPage("Page", [CatalogEntry("Book", "Author", "", None, formats)], None, None)
        url = "https://example.org/books"
        w.open_catalog(url, prepared=page, section_title="Books")
        self.assertEqual(w.catalog_trail[-1], (url, "Books"))
        w.catalog_list.get_first_child().catalog_data[2].set_selected(1)
        w.catalog_grid.set_active(True)
        self.pump()
        card = w.catalog_list.get_first_child().cards.get_first_child().get_child()
        self.assertEqual(card.catalog_data[2].get_selected(), 1)
        w.catalog_grid.set_active(False)
        self.assertEqual(w.catalog_list.get_first_child().catalog_data[2].get_selected(), 1)
        with patch.object(w._catalog_session, "load") as load:
            w.catalog_crumbs.get_first_child().emit("clicked")
            self.assertEqual(w.catalog_url, root)
            w.catalog_recent.popup()
            self.pump()
            content = w.catalog_recent.get_popover().get_child()
            content.get_last_child().emit("clicked")
            self.assertEqual(self.library.settings["catalog_recent"], [])
            w.catalog_go_back(None)
            self.assertEqual(w.catalog_url, url)
            load.assert_not_called()

    def test_catalog_add_keeps_results_and_read_opens_the_book(self):
        from malferma_libro.opds import Acquisition, CatalogEntry, CatalogPage

        window = self.window
        self.window.set_default_size(1100, 700)
        with patch.object(window, "restore_catalog"):
            window.navigate_section("catalogs")
        acquisitions = [Acquisition(f"https://example.org/{i}.txt", "text/plain", "TXT")
                        for i in range(3)]
        alternative = Acquisition("https://example.org/alt.epub", "application/epub+zip", "EPUB")
        page = CatalogPage("Results", [
            CatalogEntry("First", "", "", None, [alternative, acquisitions[0]]),
            CatalogEntry("Second", "", "", None, [acquisitions[1]]),
            CatalogEntry("Third", "", "", None, [acquisitions[2]]),
        ], None, None)
        window.render_catalog(page)
        self.pump()
        window.catalog_search.set_text("example")
        rows = [window.catalog_list.get_row_at_index(i) for i in range(3)]
        window.set_default_size(620, 560)
        self.pump(0.5)
        self.assertTrue(window.catalog_split.get_collapsed())
        self.assertTrue(all(row.get_width() <= window.get_width() for row in rows))

        def click(row, text):
            labels = [child for child in descendants(row) if isinstance(child, self.Gtk.Button)]
            button = next((child for child in labels if any(
                isinstance(label, self.Gtk.Label) and label.get_text() == text
                for label in descendants(child))), None)
            self.assertIsNotNone(button, text)
            button.emit("clicked")

        def local_download(acquisition, directory, *, cancel):
            cancel.check()
            path = directory / acquisition.url.rsplit("/", 1)[-1]
            path.write_text(f"Reading from {path.name}. " * 10)
            return path

        def settle():
            for _attempt in range(40):
                self.pump(0.1)
                if not window._tasks:
                    break
            self.assertFalse(window._tasks)

        format_choice = next((child for child in descendants(rows[0])
                              if isinstance(child, self.Gtk.DropDown)), None)
        self.assertIsNotNone(format_choice)
        format_choice.set_selected(1)
        with patch("malferma_libro.app.download_book", side_effect=local_download) as download:
            click(rows[0], "Add to My Books")
            click(rows[1], "Add to My Books")
            settle()
            self.assertEqual(len(self.library.books), 2)
            self.assertEqual(window.stack.get_visible_child_name(), "catalogs")
            self.assertEqual(window.catalog_search.get_text(), "example")
            self.assertIs(window.catalog_list.get_row_at_index(0), rows[0])
            self.assertIsNone(self.library.last_opened_book())
            self.assertCountEqual([c.args[0] for c in download.call_args_list], acquisitions[:2])
            mark = next(m for m in window._catalog_marks if m.is_ancestor(rows[0]))
            self.assertTrue(mark.get_parent().get_visible())
            format_choice.set_selected(0)
            self.assertFalse(mark.get_parent().get_visible())
            format_choice.set_selected(1)
            click(rows[0], "Add to My Books")
            settle()
            self.assertEqual(len(self.library.books), 2)
            self.assertEqual(window.stack.get_visible_child_name(), "catalogs")

            self.assertEqual(download.call_count, 2)
            click(rows[2], "Download and read")
            settle()
            self.assertEqual(len(self.library.books), 3)
            self.assertEqual(window.stack.get_visible_child_name(), "reader")
            self.assertIn("Reading from 2.txt.", window.book.chapters[0].text)

    def test_show_all_search_results_reuses_the_received_page(self):
        from malferma_libro.opds import CatalogEntry, CatalogPage

        window = self.window
        with patch.object(window, "restore_catalog"):
            window.navigate_section("catalogs")
        window.catalog_search_scope.set_selected(1)
        window.catalog_search.set_text("Keyword")
        page = CatalogPage("Matching books", [CatalogEntry(
            f"Match {index}", "", "", None, []) for index in range(31)
        ], "https://example.org/search?page=2", None)
        with patch.object(window._catalog_session, "search", return_value=(page, "https://example.org/search")):
            window.search_catalog(None)
            for _attempt in range(30):
                self.pump(0.1)
                if not window._tasks:
                    break
        row = window.catalog_list.get_row_at_index(0)
        control = next(child for child in descendants(row) if isinstance(child, self.Gtk.Button))
        with patch.object(window._catalog_session, "load") as load:
            control.emit("clicked")
            self.pump()
            load.assert_not_called()
        self.assertIs(window.catalog_page, page)
        self.assertEqual(len(list(direct_children(window.catalog_list))), 31)
        self.assertTrue(window.catalog_next.get_sensitive())

    def test_catalogue_back_restores_search_rows_scope_and_scroll_without_network(self):
        from malferma_libro.opds import CatalogEntry, CatalogPage

        window = self.window
        window.set_default_size(1120, 620)
        with patch.object(window, "restore_catalog"):
            window.navigate_section("catalogs")
        self.pump()
        window.catalog_search_scope.set_selected(2)
        window.catalog_search.set_text("Original query")
        detail_url = "https://example.org/details"
        page = CatalogPage("Results", [
            CatalogEntry(f"Match {index}", "", "", detail_url, []) for index in range(25)
        ], None, None)
        with patch.object(window._catalog_session, "search", return_value=(page, "https://example.org/search")):
            window.catalog_search.emit("activate")
            for _attempt in range(30):
                self.pump(0.1)
                if not window._tasks:
                    break
        adjust = window.catalog_results_scroll.get_vadjustment()
        self.assertGreater(adjust.get_upper() - adjust.get_page_size(), 200)
        adjust.set_value(210)
        self.pump()
        rows = window.catalog_list
        first_group = rows.get_first_child()
        button = next(child for child in descendants(first_group) if isinstance(child, self.Gtk.Button))
        detail = CatalogPage("Details", [], None, None)
        with patch.object(window._catalog_session, "load", return_value=detail) as load:
            button.emit("clicked")
            for _attempt in range(30):
                self.pump(0.1)
                if not window._tasks:
                    break
            self.assertIs(window.catalog_page, detail)
            self.assertTrue(window.catalog_back.get_sensitive())
            window.catalog_search.set_text("Unsubmitted edit")
            window.catalog_search_scope.set_selected(0)
            window.catalog_back.emit("clicked")
            self.pump(0.5)
            self.assertEqual(load.call_count, 1)
        self.assertIs(window.catalog_list, rows)
        self.assertIs(window.catalog_list.get_first_child(), first_group)
        self.assertEqual(window.catalog_search.get_text(), "Original query")
        self.assertEqual(window.catalog_search_scope.get_selected(), 2)
        self.assertAlmostEqual(adjust.get_value(), 210, delta=1)
        self.assertFalse(window.catalog_back.get_sensitive())

    def test_catalogue_back_finishes_rendering_retained_search_rows(self):
        from malferma_libro.opds import CatalogEntry, CatalogPage

        window = self.window
        with patch.object(window, "restore_catalog"):
            window.navigate_section("catalogs")
        self.pump()
        source = self.library.catalogs[0]["url"]
        window._catalog_search_sources = {source}
        original = window.catalog_list
        entries = self.Gtk.ListBox()
        original.append(entries)
        items = [CatalogEntry(str(index), "", "", None, []) for index in range(12)]
        callbacks = []
        with patch.object(self.GLib, "idle_add", side_effect=lambda callback: callbacks.append(callback)):
            with patch.object(self.GLib, "get_monotonic_time", side_effect=iter([0, 4000])):
                window.append_catalog_entries(entries, items, source_url=source)
        self.assertEqual(len(list(direct_children(entries))), 1)
        self.assertEqual(len(callbacks), 1)
        detail = "https://example.org/details"
        window.open_catalog(detail, source_url=source, prepared=CatalogPage("Details", [], None, None))
        window.catalog_go_back(None)
        self.assertIs(window.catalog_list, original)
        while callbacks[0]():
            pass
        self.assertEqual(len(list(direct_children(entries))), len(items))

    def test_catalogue_search_scope_survives_removing_a_different_catalogue(self):
        window = self.window
        self.assertGreaterEqual(len(self.library.catalogs), 2)
        window.catalog_search_scope.set_selected(2)
        chosen = self.library.catalogs[1]["url"]
        window.delete_catalog_url(self.library.catalogs[0]["url"])
        index = window.catalog_search_scope.get_selected()
        self.assertNotEqual(index, 0)
        self.assertEqual(self.library.catalogs[index - 1]["url"], chosen)

    def test_fast_opds_result_downloads_and_opens_while_another_source_waits(self):
        self._opds_result_downloads_and_opens(1)

    def test_fast_opds2_result_downloads_and_opens_while_another_source_waits(self):
        self._opds_result_downloads_and_opens(2)

    def _opds_result_downloads_and_opens(self, protocol):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import json
        from threading import Event, Thread

        waiting, release = Event(), Event()

        class CatalogFixture(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                content_type = "application/atom+xml"
                if self.path == "/slow":
                    waiting.set()
                    release.wait(10)
                    body = b"<feed><title>Slow catalog</title></feed>"
                elif self.path == "/fast" and protocol == 2:
                    content_type = "application/opds+json"
                    body = json.dumps({"navigation": [], "links": [
                        {"rel": "search", "href": "/find{?query}", "type": content_type, "templated": True},
                    ]}).encode()
                elif self.path == "/find?query=Kafka" and protocol == 2:
                    content_type = "application/opds+json"
                    body = json.dumps({"publications": [{
                        "metadata": {"title": "Kafka fixture"},
                        "links": [{"rel": "download", "href": "/story.txt", "type": "text/plain"}],
                    }]}).encode()
                elif self.path == "/fast" and protocol == 1:
                    body = b'<feed><link rel="search" href="/find?q={searchTerms}"/></feed>'
                elif self.path == "/find?q=Kafka" and protocol == 1:
                    body = b"""<feed><entry><title>Kafka fixture</title><link
                        rel="http://opds-spec.org/acquisition/open-access"
                        type="text/plain" href="/story.txt"/></entry></feed>"""
                elif self.path == "/story.txt":
                    content_type = "text/plain"
                    body = b"The book opened directly from the OPDS search."
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1", 0), CatalogFixture) as server:
            serving = Thread(target=server.serve_forever, daemon=True)
            serving.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                for catalog in tuple(self.library.catalogs):
                    self.window.delete_catalog_url(catalog["url"])
                self.library.add_catalog("Slow fixture", base + "/slow")
                self.library.add_catalog("Fast fixture", base + "/fast")
                window = self.window
                window.refresh_catalogs()
                with patch.object(window, "restore_catalog"):
                    window.navigate_section("catalogs")
                window.catalog_search.set_text("Kafka")
                window.catalog_search.emit("activate")
                self.assertTrue(waiting.wait(5))

                def found_button():
                    for child in descendants(window.catalog_list):
                        if isinstance(child, self.Gtk.Button) and any(
                            isinstance(label, self.Gtk.Label) and label.get_text() == "Download and read"
                            for label in descendants(child)
                        ):
                            return child
                    return None

                for _attempt in range(50):
                    self.pump(0.1)
                    if found_button() is not None:
                        break
                control = found_button()
                self.assertIsNotNone(control)
                self.assertFalse(release.is_set())
                control.emit("clicked")
                for _attempt in range(50):
                    self.pump(0.1)
                    if window.stack.get_visible_child_name() == "reader":
                        break
                self.assertEqual(window.stack.get_visible_child_name(), "reader")
                self.assertIn("The book opened directly", window.book.chapters[0].text)
                self.assertEqual(len(self.library.books), 1)
            finally:
                release.set()
                server.shutdown()
                serving.join(timeout=3)

    def test_catalogue_has_one_search_entry_point_at_both_widths(self):
        window = self.window
        with patch.object(window, "restore_catalog"):
            window.navigate_section("catalogs")
        self.addCleanup(window.search_popover.popdown)
        for width in (1100, 560):
            with self.subTest(width=width):
                window.set_default_size(width, 600)
                self.pump(0.35)
                shelf = window.catalog_sidebar_button.get_parent()
                self.assertTrue(window.search_button.is_ancestor(window.header))
                self.assertFalse(window.narrow_document_row.get_visible())
                self.assertFalse(any(
                    isinstance(item, self.Gtk.Button) and item.get_mapped()
                    and (item.get_tooltip_text() or "").startswith("Search")
                    for item in descendants(shelf)
                ), "The catalogue shelf must not repeat the search control")
                buttons = [
                    child for child in direct_children(shelf)
                    if isinstance(child, self.Gtk.Button) and child.get_mapped()
                ]
                self.assertGreaterEqual(len(buttons), 3)
                sizes = {(c.get_width(), c.get_height()) for c in buttons}
                self.assertEqual(len(sizes), 1, sizes)
                window.search_button.popup()
                self.pump(0.2)
                focus = window.get_focus()
                self.assertTrue(focus is window.catalog_search or focus.is_ancestor(window.catalog_search))
                self.assertEqual(window.catalog_search_scope.get_selected(), 0)
                window.catalog_search.set_text("Kafka")
                sources = self.library.catalogs
                with patch.object(window, "search_one_catalog") as search:
                    window.catalog_search_scope.set_selected(0)
                    window.catalog_search_button.emit("clicked")
                    self.assertCountEqual([c.args[1] for c in search.call_args_list],
                                          [source["url"] for source in sources])
                    search.reset_mock()
                    window.open_search()
                    self.pump(0.15)
                    window.catalog_search_scope.set_selected(1)
                    window.catalog_search.emit("activate")
                    search.assert_called_once()
                    self.assertEqual(search.call_args.args[1], sources[0]["url"])
                self.assertFalse(window.search_popover.get_visible())
                window.catalog_search_scope.set_selected(0)

    def test_catalogue_search_dismisses_without_grabbing_the_window(self):
        window = self.window
        with patch.object(window, "restore_catalog"):
            window.navigate_section("catalogs")
        self.addCleanup(window.search_popover.popdown)
        for width in (1080, 560):
            with self.subTest(width=width):
                window.set_default_size(width, 700)
                self.pump(0.35)
                window.search_button.popup()
                self.pump()
                self.assertTrue(window.search_popover.get_mapped())
                self.assertFalse(window.search_popover.get_autohide(),
                                 "The outer catalogue popup must not grab beside the scope dropdown")
                focus = window.get_focus()
                self.assertTrue(focus is window.catalog_search or focus.is_ancestor(window.catalog_search))
                window.catalog_search.set_text("Kafka")
                scope_button = next(w for w in descendants(window.catalog_search_scope)
                                    if isinstance(w, self.Gtk.ToggleButton))
                scope_button.set_active(True)
                self.pump()
                scope_popup = next(w for w in descendants(window.catalog_search_scope)
                                   if isinstance(w, self.Gtk.Popover))
                self.assertTrue(scope_popup.get_mapped())
                self.assertTrue(window.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0)))
                self.pump()
                self.assertFalse(scope_popup.get_mapped())
                self.assertTrue(window.search_popover.get_mapped())
                self.assertTrue(window.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0)))
                self.pump()
                self.assertFalse(window.search_popover.get_mapped())
                window.open_search()
                self.pump()
                self.assertEqual(window.catalog_search.get_text(), "Kafka")
                self.assertTrue(window.search_popover.get_mapped())
                window.navigate_section("library")
                self.pump()
                self.assertFalse(window.search_popover.get_mapped())
                self.assertTrue(window.search_popover.get_autohide())
                with patch.object(window, "restore_catalog"):
                    window.navigate_section("catalogs")
                self.pump()

    def test_catalogue_section_row_opens_once_and_preserves_history(self):
        from malferma_libro.opds import CatalogEntry, CatalogPage

        w = self.window
        with patch.object(w, "restore_catalog"):
            w.navigate_section("catalogs")
        url = "https://example.org/authors"
        page = CatalogPage("Test source", [CatalogEntry("По авторам", "", "Описание", url, [])], None, None)
        w.catalog_page = page
        w.render_catalog(page)
        self.pump()
        self.assertTrue(w.catalog_section_bar.get_visible())
        self.assertEqual(w.catalog_section_count.get_label(), "1")
        self.assertEqual(w.catalog_source_count.get_label(), str(len(self.library.catalogs)))
        row = w.catalog_list.get_row_at_index(0)
        control = row.get_child()
        self.assertIsInstance(control, self.Gtk.Button)
        self.assertTrue(control.has_css_class("catalog-section"))
        self.assertGreaterEqual(control.get_width(), row.get_width() - 40)
        icons = [item.get_icon_name() for item in descendants(control) if isinstance(item, self.Gtk.Image)]
        self.assertEqual(icons, ["avatar-default-symbolic", "go-next-symbolic"])
        detail = CatalogPage("Authors", [], None, None)
        with patch.object(w._catalog_session, "load", return_value=detail) as load:
            control.emit("clicked")
            self.pump(.4)
            load.assert_called_once()
            self.assertIs(w.catalog_page, detail)
            self.assertFalse(w.catalog_section_bar.get_visible())
            w.catalog_go_back(None)
            self.assertIs(w.catalog_page, page)
            self.assertTrue(w.catalog_section_bar.get_visible())
            load.assert_called_once()

    def test_catalogue_search_scope_and_remove_dialog(self):
        from malferma_libro.opds import CatalogEntry, CatalogPage

        window = self.window
        self.library.add_catalog("Test source", "https://example.org/opds")
        window.refresh_catalogs()
        self.assertTrue(window.online_libraries_button.get_mapped())
        self.assertIs(window.online_libraries_button.get_parent(), window.file_controls)
        self.assertIs(window.online_libraries_button.get_next_sibling(), window.my_books_button)
        icon = window.online_libraries_button.get_child()
        self.assertIsInstance(icon, self.Gtk.Image)
        self.assertEqual(icon.get_gicon().get_names()[0], "network-server-symbolic")
        self.assertTrue(window.online_libraries_button.get_tooltip_text())
        with patch.object(window, "restore_catalog"):
            window.online_libraries_button.emit("clicked")
        self.assertEqual(window.stack.get_visible_child_name(), "catalogs")
        self.pump()
        index = len(self.library.catalogs) - 1
        window.set_default_size(1100, 700)
        self.pump()
        first = window.catalog_sources.get_row_at_index(0)
        source = window.catalog_sources.get_row_at_index(index)
        frame = window.catalog_split
        self.assertTrue(source.get_mapped())
        first_bounds = first.compute_bounds(window.catalog_sources)[1]
        source_bounds = source.compute_bounds(window.catalog_sources)[1]
        self.assertEqual(first_bounds.get_x(), source_bounds.get_x())
        self.assertGreater(source_bounds.get_y(), first_bounds.get_y())
        shelf_bounds = frame.get_sidebar().compute_bounds(frame)[1]
        content_bounds = window.catalog_content.compute_bounds(frame)[1]
        self.assertLessEqual(shelf_bounds.get_x() + shelf_bounds.get_width(), content_bounds.get_x())
        actions = (window.catalog_sidebar_button, window.catalog_add_button, window.catalog_remove_button)
        shelf_toolbar = actions[0].get_parent()
        self.assertEqual(len({control.compute_bounds(shelf_toolbar)[1].get_y() for control in actions}), 1)
        with patch.object(window, "open_catalog") as open_catalog:
            window.catalog_sources.emit("row-activated", source)
            open_catalog.assert_called_once_with("https://example.org/opds", remember=False, reset_history=True)
        self.assertIs(window.catalog_sources.get_selected_row(), source)
        page = CatalogPage("Test source", [
            CatalogEntry(f"Section {number}", "Test author", "Test description", "https://example.org/section", [])
            for number in range(20)
        ], None, None)
        window.render_catalog(page)
        self.pump()
        heading = window.catalog_heading
        book_title = next(widget for widget in descendants(window.catalog_list)
                          if isinstance(widget, self.Gtk.Label) and widget.get_text() == "Section 0")
        author = book_title.get_next_sibling()
        description = author.get_next_sibling()
        for widget in (heading, book_title, source.get_child(), first.get_child(), author, description):
            self.assertEqual(widget.get_pango_context().get_font_description().get_weight(),
                             self.Pango.Weight.NORMAL)
        header_size = window.reader_panel_sizes["reader_header_height"]
        original_height = header_size.get_value()
        sizes = []
        for height in (18, 32, 54):
            header_size.set_value(height)
            self.pump()
            self.assertTrue(heading.get_mapped())
            self.assertLessEqual(heading.get_height(), window.header.get_height())
            sizes.append(heading.get_pango_context().get_font_description().get_size())
        self.assertEqual(sizes, sorted(set(sizes)))
        header_size.set_value(original_height)
        self.pump()
        results = window.catalog_results_scroll.get_vadjustment()
        sources = frame.get_sidebar().get_vadjustment()
        self.assertIsNot(results, sources)
        results.set_value(results.get_upper() - results.get_page_size())
        self.assertGreater(results.get_value(), 0)
        self.assertEqual(sources.get_value(), 0)
        window.set_default_size(560, 480)
        self.pump(0.5)
        self.assertTrue(frame.get_collapsed())
        self.assertFalse(frame.get_show_sidebar())
        self.assertTrue(window.online_libraries_button.get_mapped())
        window.catalog_sidebar_button.set_active(True)
        self.pump(0.5)
        self.assertTrue(source.get_mapped())
        with patch.object(window, "open_catalog"):
            window.catalog_sources.emit("row-activated", source)
        self.assertFalse(frame.get_show_sidebar())
        window.search_button.popup()
        self.pump()
        self.assertTrue(window.search_popover.get_visible())
        window.catalog_search_scope.set_selected(index + 1)
        self.assertEqual(window.catalog_search_button.get_tooltip_text(), "Search one catalogue")
        window.search_popover.popdown()
        window.catalog_remove_button.emit("clicked")
        self.pump()
        dialog = next(item for item in self.Gtk.Window.get_toplevels()
                      if isinstance(item, self.Gtk.Dialog) and item.get_visible())
        dialog.response(self.Gtk.ResponseType.ACCEPT)
        self.pump()
        self.assertNotIn("Test source", [source["name"] for source in self.library.catalogs])

    def test_automatic_page_layout_keeps_text_visible_when_window_narrows(self):
        from malferma_libro.books import Book, Chapter

        text = "".join(f"Paragraph {i}. " + "A line of text in the book. " * 7 + "\n" for i in range(150))
        book = Book("Automatic layout", "", [Chapter("Opening", text)], "TXT")
        path = self.root / "automatic.txt"
        path.write_text(text)
        window = self.window
        window.set_default_size(1440, 800)
        window.show_book(self.library.import_book(path, book), book)
        window.page_layout_selector.set_selected(2)
        self.pump(0.7)
        self.assertEqual(window.reading_spread_size(), 2)
        window.restore_position(6000)
        self.pump(0.5)
        anchor = window.current_offset()
        window.set_default_size(560, 800)
        self.pump(0.7)
        self.assertEqual(window.reading_spread_size(), 1)
        start, stop = window.visible_text_offsets()
        self.assertLessEqual(start, anchor)
        self.assertGreater(stop, anchor)
        window.set_default_size(1440, 800)
        self.pump(0.7)
        self.assertEqual(window.reading_spread_size(), 2)

    def test_escape_dismisses_only_narrow_reader_outline_without_moving(self):
        self.open_text_book()
        window = self.window
        split = window.reader_split
        window.set_default_size(850, 570)
        self.pump(0.5)
        self.assertTrue(split.get_collapsed())
        window.restore_position(650)
        self.pump(0.5)
        offset = window.current_offset()
        window.toc_button.set_active(True)
        self.pump()
        self.assertTrue(split.get_show_sidebar())
        self.assertTrue(window.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0)))
        self.pump()
        self.assertFalse(split.get_show_sidebar())
        self.assertFalse(window.toc_button.get_active())
        self.assertEqual(window.current_offset(), offset)

        window.set_default_size(1050, 570)
        self.pump(0.5)
        self.assertFalse(split.get_collapsed())
        window.toc_button.set_active(True)
        self.pump()
        window.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0))
        self.assertTrue(split.get_show_sidebar())

    def test_reopening_epub_restores_saved_passage_after_first_layout(self):
        from malferma_libro.books import load_book
        from malferma_libro.storage import Library
        from test_books import write_epub

        path = write_epub(self.root / "resume.epub", overrides={"OPS/chapter.xhtml": (
            '<html xmlns:epub="http://www.idpf.org/2007/ops"><body><h1>Chapter</h1>'
            '<blockquote epub:type="epigraph">A distinctive epigraph.</blockquote>'
            '<div epub:type="z3998:poem">First line<br/>Second line</div>'
            '<blockquote>A distinctive quotation.</blockquote>'
            '<p>Early prose. ' + 'Some everyday reading. ' * 65 + '</p>'
            '<p id="later">Distinct later text. ' + 'Another line follows. ' * 65 + '</p></body></html>'
        )})
        book = load_book(path)
        chapter = book.chapters[0]
        record = self.library.import_book(path, book)
        bookmark = chapter.text.index("A distinctive quotation.")
        saved_passage = chapter.anchors["later"]
        self.library.add_bookmark(record["id"], 0, bookmark, "Quotation", note="Keep this note")
        self.library.update_settings({"font_size": 24})
        self.library.update_reading_progress(record["id"], 0, saved_passage, 53)
        self.library.mark_opened(record["id"])
        reopened = Library(self.library.root)
        with patch("malferma_libro.app.Library", return_value=reopened):
            window = self.ReaderWindow(self.application)
        self.addCleanup(window.close)
        window.set_default_size(1100, 700)
        window.present()
        self.pump(0.5)
        window.show_book(reopened.last_opened_book(), book)
        self.pump(0.8)
        start, end = window.visible_text_offsets()
        self.assertLessEqual(start, saved_passage)
        self.assertGreater(end, saved_passage)
        self.assertEqual(window.current_offset(), saved_passage)
        saved = reopened.last_opened_book()["bookmarks"][0]
        self.assertEqual((saved["offset"], saved["note"]), (bookmark, "Keep this note"))

    @unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftoppm"), "Poppler is unavailable")
    def test_first_text_frame_after_pdf_does_not_span_the_entire_book(self):
        from sys import _getframe

        from malferma_libro.books import load_book
        from test_books import write_epub
        from test_document_links import linked_pdf

        window = self.window
        window.set_default_size(1100, 720)

        def open_path(path):
            book = load_book(path)
            record = self.library.import_book(path, book)
            window.show_book(record, book)
            for _attempt in range(60):
                self.pump(0.06)
                if not window._restoring and (not window.is_paged() or window._document_ready):
                    return
            self.fail(f"Book did not settle: {path.name}")

        paragraph = ("каменная арка ведёт через двор к библиотеке. "
                     "Читатель сверяет примечания, перелистывает страницу и отмечает важный отрывок. ")
        body = "".join(f"<p>{i:05d} {paragraph}</p>" for i in range(220))
        epub = write_epub(self.root / "before.epub", overrides={
            "OPS/chapter.xhtml": f"<html><body><h1>Chapter</h1>{body}</body></html>",
        })
        open_path(epub)
        self.assertTrue(window.text_view.get_mapped())
        pdf = linked_pdf(self.root / "switch.pdf")
        open_path(pdf)
        window.move_reading_spread(1)
        for _attempt in range(60):
            self.pump(0.06)
            if window._document_ready and not window._restoring and window.chapter_index == 1:
                break
        self.assertEqual(window.chapter_index, 1)
        self.assertTrue(window._document_ready)

        text = self.root / "large.txt"
        text.write_text("".join(f"{i:05d} {paragraph}\n\n" for i in range(10_000)), encoding="utf-8")
        view = window.text_view
        original = view.page_lines
        visible_ranges = []

        def observe():
            first, last, top, bottom = original()
            if (_getframe(1).f_code.co_name == "do_snapshot"
                    and bottom > top and window.book.format == "TXT"):
                visible_ranges.append((first.get_offset(), last.get_offset()))
            return first, last, top, bottom

        with patch.object(view, "page_lines", new=observe):
            open_path(text)
            self.pump(0.25)
        self.assertTrue(visible_ranges)
        self.assertLess(max(last - first for first, last in visible_ranges), 5_000,
                        f"A viewport near the start must not include the chapter tail: {visible_ranges[:20]}")
        self.assertEqual(window.current_offset(), 0)
        self.assertIs(window.reader_scroll.get_child(), view)
        self.assertIs(view.get_buffer(), window.buffer)

    @unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftoppm"), "Poppler is unavailable")
    def test_click_before_first_text_frame_does_not_cancel_loading_after_pdf(self):
        from malferma_libro.books import load_book
        from test_document_links import linked_pdf

        window = self.window
        path = linked_pdf(self.root / "switch.pdf")
        book = load_book(path)
        window.show_book(self.library.import_book(path, book), book)
        self.pump()
        self.assertTrue(window.is_paged())

        text = self.root / "reading.txt"
        text.write_text("A page of ordinary reading.\n\n" * 100, encoding="utf-8")
        book = load_book(text)
        record = self.library.import_book(text, book)
        window.show_book(record, book)
        self.assertEqual(window.buffer.get_char_count(), 0)
        # Deliver input to the real reader controller before GTK's frame tick.
        for controller in window.reader_scroll.observe_controllers():
            if isinstance(controller, self.Gtk.GestureClick):
                controller.emit("pressed", 1, 5., 5.)
        self.pump(0.35)
        self.assertEqual(window.buffer.get_char_count(), len(book.chapters[0].text))

    def test_long_book_search_delivers_rows_while_native_layout_is_pending(self):
        from malferma_libro.books import load_book

        window = self.window
        path = self.root / "long-search.txt"
        paragraph = "каменная арка ведёт через двор к библиотеке. Commonneedle. "
        path.write_text("".join(
            f"{index:05d} {paragraph * 2}"
            + (" Historiographneedle." if index == 9_200 else "") + "\n\n"
            for index in range(10_000)
        ), encoding="utf-8")
        book = load_book(path)
        window.show_book(self.library.import_book(path, book), book)
        context = self.GLib.MainContext.default()

        def wait_until(condition, seconds=4):
            deadline = time.monotonic() + seconds
            while not condition() and time.monotonic() < deadline:
                context.iteration(False)
                time.sleep(0.001)
            return condition()

        self.assertTrue(wait_until(lambda: not window._restoring and window.text_view.get_mapped()))
        window.open_search()
        self.assertTrue(wait_until(window.reader_search.get_mapped))

        # Deterministically model a lengthy GTK validation pass, for which an
        # ordinary idle callback may have no opportunity to deliver results.
        # Let the real event loop dispatch keyboard/default-priority sources.
        validation = self.GLib.idle_add(lambda: True, priority=self.GLib.PRIORITY_HIGH_IDLE)
        try:
            def assert_search(query, expected):
                window.reader_search.set_text(query)
                self.assertTrue(wait_until(lambda: window._book_search_query == query))
                self.assertTrue(wait_until(lambda: window._book_search_future is None),
                                f"Search result delivery stalled for {query}")
                self.assertEqual(len(window._book_search_report.matches), expected)
                self.assertTrue(wait_until(lambda: window._book_search_rows_source is None),
                                f"Search rows stalled for {query}")
                if expected:
                    self.assertTrue(window.book_search_scroll.get_visible())
                    self.assertIsNotNone(window.book_search_list.get_row_at_index(expected - 1))
                    self.assertIsNone(window.book_search_list.get_row_at_index(expected))
                else:
                    self.assertFalse(window.book_search_scroll.get_visible())
                    self.assertIsNone(window.book_search_list.get_first_child())

            assert_search("Commonneedle", 200)
            assert_search("Missingneedle", 0)
            assert_search("Historiographneedle", 1)
        finally:
            self.GLib.source_remove(validation)

        row = window.book_search_list.get_first_child()
        self.assertTrue(wait_until(row.get_mapped))
        window.book_search_list.emit("row-activated", row)
        self.assertEqual(window._book_search_current, row.book_match)
        start, end = window.buffer.get_selection_bounds()
        self.assertEqual(window.buffer.get_text(start, end, False), "Historiographneedle")
        target = row.book_match.start
        self.assertTrue(wait_until(lambda: window.visible_text_offsets()[0] <= target
                                  < window.visible_text_offsets()[1]),
                        f"Result offset {target} is outside {window.visible_text_offsets()}")

    def test_reader_does_not_poll_layout_on_unrelated_animation_frames(self):
        from malferma_libro.books import load_book
        from test_formats import write_pdf

        window = self.window
        self.open_text_book(repetitions=2000)
        for kind in ("text", "pdf"):
            with self.subTest(kind=kind):
                if kind == "pdf":
                    path = write_pdf(self.root / "idle.pdf")
                    book = load_book(path)
                    window.show_book(self.library.import_book(path, book), book)
                self.pump(.8)
                clock = window.reader_scroll.get_frame_clock()
                layouts = set()
                checks = set()
                preferred = window.preferred_spread_size

                def check():
                    checks.add(clock.get_frame_counter())
                    return preferred()

                # Another widget can keep the clock running without changing
                # the reader's allocation. Avoid depending on the refresh rate.
                handler = clock.connect("layout", lambda c: layouts.add(c.get_frame_counter()))
                before = clock.get_frame_counter()
                clock.begin_updating()
                try:
                    with patch.object(window, "preferred_spread_size", side_effect=check):
                        self.pump(.3)
                finally:
                    clock.end_updating()
                    clock.disconnect(handler)
                self.assertGreater(clock.get_frame_counter(), before)
                self.assertFalse(checks - layouts, (checks, layouts))

    def test_resize_round_trip_preserves_first_line_without_queued_scroll(self):
        self.open_text_book(repetitions=2000)
        window = self.window
        window.page_layout_selector.set_selected(2)
        window.set_default_size(1200, 700)
        self.pump(0.5)
        window.restore_position(6017)
        self.pump(0.5)
        anchor = window.visible_offset()
        with patch.object(window, "restore_position", wraps=window.restore_position) as restore:
            for width in (960, 660, 570, 780, 1100, 1200):
                window.set_default_size(width, 700)
                self.pump(0.25)
                first, stop = window.visible_text_offsets()
                self.assertLessEqual(first, anchor)
                self.assertGreater(stop, anchor)
                self.assertEqual(window._reader_visible_anchor, anchor)
            restore.assert_not_called()
        self.assertEqual(window.visible_offset(), anchor)

    def test_resize_paints_current_passage_and_aligned_spread_on_every_frame(self):
        from malferma_libro.books import Book, Chapter

        text = "\n\n".join(f"Section {i}. " + "Part of a variable length paragraph. " * (1 + i % 9)
                           for i in range(160))
        book = Book("Resize fixture", "", [Chapter("One", text)], "TXT")
        path = self.root / "resize.txt"
        path.write_text(text)
        window = self.window
        window.page_layout_selector.set_selected(2)
        window.set_default_size(1200, 715)
        window.show_book(self.library.import_book(path, book), book)
        self.pump(0.65)
        window.restore_position(text.index("Section 88."))
        self.pump(0.55)
        anchor = window._reader_visible_anchor
        self.assertIsNotNone(anchor)
        self.assertGreater(anchor, len(text) // 3)
        view = window.text_view
        clock = view.get_frame_clock()
        frames = []

        def observe(_clock):
            first, next_line, _top, _bottom = view.page_lines()
            wanted = view.get_iter_location(window.reader_iter_at_offset(anchor)).y
            painted = view.get_iter_location(first).y
            expected_right = window.reader_text_offset(next_line)
            right = next((window.text_view_start_offset(v) for scroll, v in window.extra_text_columns
                          if scroll.get_visible() and scroll.get_opacity() > 0), None)
            geometry = (view.get_width(), view.get_height())
            frames.append((geometry, wanted - painted, expected_right, right))

        handler = clock.connect_after("after-paint", observe)
        try:
            for width, height in ((960, 585), (630, 760), (550, 675), (780, 530),
                                  (1080, 820), (1200, 715)):
                window.set_default_size(width, height)
                self.pump(0.17)
        finally:
            clock.disconnect(handler)

        self.assertGreaterEqual(len(set(frame[0] for frame in frames)), 5, frames)
        self.assertTrue(any(frame[3] is not None for frame in frames), frames)
        self.assertEqual([frame for frame in frames if abs(frame[1]) > 1
                          or (frame[3] is not None and frame[2] != frame[3])], [], frames)

    def test_arrows_after_using_toolbar_and_page_scale(self):
        self.open_text_book(repetitions=2000)
        window = self.window
        self.pump(0.4)
        with patch.object(window, "move_reading_spread") as turn:
            for control in (window.open_button, window.page_scale):
                self.assertTrue(control.grab_focus())
                for key, direction in ((self.Gdk.KEY_Left, -1), (self.Gdk.KEY_Right, 1)):
                    self.assertTrue(window.on_key(None, key, 0, 0))
                    turn.assert_called_once_with(direction)
                    turn.reset_mock()
            window.open_search()
            self.pump()
            self.assertFalse(window.on_key(None, self.Gdk.KEY_Right, 0, 0))
            turn.assert_not_called()

    def test_centered_page_keeps_frame_and_turns_with_arrows(self):
        from malferma_libro.books import Book, Chapter

        text = "A page of ordinary text for reading. " * 4 + "\n"
        book = Book("Centered page", "", [Chapter("Opening", text * 130)], "TXT")
        path = self.root / "centered.txt"
        path.write_text(text * 130)
        window = self.window
        window.set_default_size(1200, 800)
        window.show_book(self.library.import_book(path, book), book)
        window.page_layout_options[0].set_active(True)
        self.pump(0.7)
        self.assertEqual(window.reading_spread_size(), 1)
        self.assertTrue(window.text_columns.has_css_class("reader-spread"))
        self.assertTrue(window.text_page_numbers[0].get_mapped())
        self.assertTrue(window.text_page_numbers[0].get_label())
        self.assertFalse(window.text_page_numbers[1].get_visible())
        self.assertEqual(window.reader_scroll.get_policy()[1], self.Gtk.PolicyType.EXTERNAL)
        self.assertTrue(window.page_scale.get_mapped())
        self.assertFalse(any(scroll.get_visible() for scroll, _view in window.extra_text_columns))
        page = widget_geometry(window.text_columns, window.reader_surface)["bounds"]
        self.assertEqual(page[0], 14)
        self.assertAlmostEqual(page[0] * 2 + page[2], window.reader_surface.get_width(), delta=2)
        self.assertAlmostEqual(page[1], 10, delta=1)
        self.assertAlmostEqual(page[3] + 2 * page[1], window.reader_surface.get_height(), delta=2)
        self.assertGreater(window.reader_scroll.get_parent().get_style_context().get_border().top, 0)
        padding = window.reader_scroll.get_style_context().get_padding()
        self.assertEqual(padding.top, padding.bottom)
        self.assertGreater(padding.left, 0)
        self.assertEqual(padding.left, padding.right)
        view = window.text_view
        for extra in range(0, 24, 3):
            window.set_default_size(1200, 800 + extra)
            self.pump()
            visible = view.get_visible_rect()
            _start, next_line, _top, bottom = view.page_lines()
            if bottom < visible.y + visible.height:
                break
        else:
            self.fail("The fixture did not produce a cut-off display line")
        self.assertEqual(view.get_iter_location(next_line).y, bottom)
        self.assertEqual(window.visible_text_offsets()[1], window.reader_text_offset(next_line))
        first, stop = window.visible_text_offsets()
        window.focus_reading_surface()
        self.assertTrue(window.key_controller.emit("key-pressed", self.Gdk.KEY_Right, 0, self.Gdk.ModifierType(0)))
        self.pump(0.7)
        self.assertEqual(window.visible_text_offsets()[0], stop)
        self.assertTrue(window.key_controller.emit("key-pressed", self.Gdk.KEY_Left, 0, self.Gdk.ModifierType(0)))
        self.pump(0.7)
        self.assertEqual(window.visible_text_offsets()[0], first)
        self.assertEqual(self.library.settings["pages_per_view"], 1)

    def test_wrapped_headings_keep_size_and_start_alignment(self):
        from malferma_libro.books import load_book

        path = self.root / "headings.html"
        path.write_text("<html><body><h1>" + "Long heading with many words " * 7
                        + "</h1><p>" + "Body text " * 50 + "</p></body></html>")
        book = load_book(path)
        w = self.window
        w.show_book(self.library.import_book(path, book), book)
        w.justify_switch.set_active(False)
        self.pump(.5)
        chapter = book.chapters[0]
        start, end, _ = chapter.headings[0]
        heading = w.reader_iter_at_offset(start)
        self.assertTrue(heading.has_tag(w.heading_tags[0]))
        view = w.text_view
        self.assertGreater(view.get_iter_location(w.reader_iter_at_offset(end-1)).y,
                           view.get_iter_location(heading).y)

        def positions():
            return [view.get_iter_location(w.reader_iter_at_offset(i)).x for i in range(start, end)]

        before = positions()
        w.justify_switch.set_active(True)
        self.pump(.5)
        self.assertEqual(positions(), before)
        paragraph = w._reader_direction_tags["ltr"]
        self.assertEqual(paragraph.props.justification, self.Gtk.Justification.FILL)
        for tag in w.heading_tags:
            self.assertGreater(tag.get_priority(), paragraph.get_priority())
            self.assertFalse(tag.props.scale_set)
            self.assertEqual(tag.props.weight, self.Pango.Weight.BOLD)
            self.assertEqual(tag.props.justification, self.Gtk.Justification.LEFT)
        w.bold_text_switch.set_active(True)
        self.assertEqual(w.heading_tags[0].props.weight, self.Pango.Weight.HEAVY)

    def test_epub_heading_moves_with_body_on_page_and_spread(self):
        from malferma_libro.books import load_book
        from test_books import write_epub

        path = write_epub(self.root / "headings.epub", overrides={"OPS/chapter.xhtml": (
            "<html><body>" + "<p>Ordinary short paragraph.</p>" * 8
            + "<h2>Section heading</h2><h3>Section subtitle</h3>"
            + "<p>First line of the section. " + "More body text. " * 120 + "</p></body></html>"
        )})
        book = load_book(path)
        chapter = book.chapters[0]
        self.assertEqual(len(chapter.headings), 2)
        heading = chapter.headings[0][0]
        subtitle = chapter.headings[1][0]
        body = chapter.text.index("First line of the section.")
        window = self.window
        window.set_default_size(1200, 740)
        window.show_book(self.library.import_book(path, book), book)
        view = window.text_view
        for layout in (0, 1):
            with self.subTest(layout=layout):
                window.page_layout_options[layout].set_active(True)
                self.pump(0.5)
                position = view.get_iter_location(window.reader_iter_at_offset(body))
                rectangle = view.get_visible_rect()
                # Target the middle of the first body line. Both headings fit
                # on the old page, but the first body line does not.
                height = window.get_height() + position.y + position.height // 2 - rectangle.y - rectangle.height
                window.set_default_size(1200, height)
                self.pump(0.5)
                rectangle = view.get_visible_rect()
                end_y = rectangle.y + rectangle.height
                heading_rect = view.get_iter_location(window.reader_iter_at_offset(subtitle))
                position = view.get_iter_location(window.reader_iter_at_offset(body))
                self.assertLessEqual(heading_rect.y + heading_rect.height, end_y)
                self.assertLess(end_y, position.y + position.height)
                self.assertEqual(window.visible_text_offsets(view), (0, heading))
                _start, _stop, _top, clip_bottom = view.page_lines()
                self.assertEqual(clip_bottom, view.get_iter_location(window.reader_iter_at_offset(heading)).y)

                if layout == 0:
                    window.toggle_auto_scroll()
                    self.assertGreater(window.visible_text_offsets(view)[1], heading)
                    window.pause_auto_scroll()
                    self.assertEqual(window.visible_text_offsets(view), (0, heading))
                    window.move_reading_spread(1)
                    self.pump(0.6)
                    next_page = view
                else:
                    next_page = window.extra_text_columns[0][1]
                start, stop = window.visible_text_offsets(next_page)
                self.assertEqual(start, heading)
                self.assertGreater(stop, body)
                if layout == 0:
                    window.move_reading_spread(-1)
                    self.pump(0.6)
                    self.assertEqual(window.visible_text_offsets(view), (0, heading))

    def test_oversized_epub_heading_does_not_leave_a_blank_page(self):
        from malferma_libro.books import load_book
        from test_books import write_epub

        path = write_epub(self.root / "large-heading.epub", overrides={"OPS/chapter.xhtml": (
            "<html><body><p>Previous paragraph.</p><h2>" + "Long chapter heading " * 120
            + "</h2><p>Start of the body. " + "More text. " * 180 + "</p></body></html>"
        )})
        book = load_book(path)
        chapter = book.chapters[0]
        heading, heading_end, _level = chapter.headings[0]
        window = self.window
        window.set_default_size(1100, 650)
        window.show_book(self.library.import_book(path, book), book)
        window.page_layout_options[0].set_active(True)
        self.pump(0.7)
        start, stop = window.visible_text_offsets()
        self.assertEqual(start, 0)
        self.assertLess(heading, stop)
        self.assertLess(stop, heading_end)
        window.move_reading_spread(1)
        self.pump(0.6)
        start, end = window.visible_text_offsets()
        self.assertEqual(start, stop)
        self.assertGreater(end, start)

    def test_document_page_spread_stops_at_end_of_document(self):
        from malferma_libro.books import load_book
        from test_formats import png
        from zipfile import ZipFile

        path = self.root / "spread.cbz"
        with ZipFile(path, "w") as archive:
            for index in range(7):
                archive.writestr(f"{index}.png", png(80 + index, 320))
        book = load_book(path)
        record = self.library.import_book(path, book)
        window = self.window
        window.page_layout_selector.set_selected(1)
        window.show_book(record, book)

        def expect_spread(first, last):
            for _attempt in range(30):
                self.pump(0.1)
                if window._document_ready and not window._restoring and not window._document_render_pending:
                    break
            self.assertTrue(window._document_ready)
            span = window.current_page_span()
            self.assertEqual((span.first, span.last), (first, last))
            for picture in window.sheet_widgets:
                self.assertIsNone(picture.get_next_sibling())

        expect_spread(1, 2)
        self.assertFalse(window.speech_frame.get_visible())
        self.assertFalse(any(scroll.get_visible() for scroll, _view in window.extra_text_columns))
        self.assertEqual(window.reader_scroll.get_policy()[1], self.Gtk.PolicyType.EXTERNAL)
        window.change_chapter(1)
        expect_spread(3, 4)
        window.focus_reading_surface()
        self.assertTrue(window.handle_reader_navigation("Right", frozenset()))
        expect_spread(5, 6)
        window.change_chapter(1)
        expect_spread(7, 7)
        window.page_scale.set_value(2)
        self.pump(0.3)
        expect_spread(3, 4)
        window.page_layout_selector.set_selected(1)
        expect_spread(3, 4)
        window.change_chapter(-1)
        expect_spread(1, 2)
        self.assertFalse(window.speech_frame.get_visible())
        window.page_layout_selector.set_selected(0)
        self.pump(0.5)
        expect_spread(1, 1)

        window.document_zoom.set_value(125)
        window.document_fit_buttons[1].emit("clicked")
        self.assertEqual(window.document_zoom.get_value(), 100)
        self.pump(0.6)
        picture = window.document_picture
        portrait = picture.get_paintable()
        self.assertLess(portrait.get_intrinsic_width(), portrait.get_intrinsic_height())
        self.assertLessEqual(portrait.get_intrinsic_height(), window.reader_scroll.get_height())
        self.assertTrue(window.page_rotation_button.get_mapped())
        self.assertTrue(window.page_rotation_button.get_sensitive())
        self.assertIs(window.page_rotation_button.get_ancestor(type(window.header)), window.header)
        self.assertTrue(window.document_rotation.get_sensitive())
        window.page_rotation_button.emit("clicked")
        self.pump(0.6)
        landscape = picture.get_paintable()
        self.assertGreater(landscape.get_intrinsic_width(), landscape.get_intrinsic_height())
        self.assertGreater(landscape.texture.get_width(), landscape.texture.get_height())
        from malferma_libro.storage import Library
        saved = Library(self.library.root).find(record["id"])
        self.assertEqual((saved["document_fit"], saved["document_rotation"]), ("page", 90))
        self.assertEqual(window.document_rotation.get_selected(), 1)
        window.rotation_direction.set_selected(1)
        window.page_rotation_button.emit("clicked")
        self.pump(0.6)
        self.assertEqual(record["document_rotation"], 0)
        window.document_rotation.set_selected(3)
        self.pump(0.6)
        self.assertEqual(record["document_rotation"], 270)
        window.page_layout_selector.set_selected(0)
        self.pump(0.7)
        expect_spread(1, 1)
        self.assertGreater(window.document_picture.get_style_context().get_border().top, 0)
        window.focus_reading_surface()
        self.assertTrue(window.handle_reader_navigation("Right", frozenset()))
        expect_spread(2, 2)

    def test_interface_font_is_larger_without_changing_book_font(self):
        self.open_text_book()
        # An unattached label has the native system font and no window rule.
        # Compare visible plain labels; Adwaita gives headings a separate size.
        baseline = self.Gtk.Label(label="System font")
        baseline_font = baseline.get_pango_context().get_font_description()
        interface_label = self.Gtk.Label(label="Interface font")
        self.window.reader_navigation.append(interface_label)
        self.pump()
        interface_font = interface_label.get_pango_context().get_font_description()
        self.window.reader_navigation.remove(interface_label)
        original, actual = baseline_font.get_size(), interface_font.get_size()
        font_details = {
            "baseline": baseline_font.to_string(), "interface": interface_font.to_string(),
            "gtk-font-name": self.Gtk.Settings.get_default().get_property("gtk-font-name"),
        }
        self.assertAlmostEqual(actual / original, 1.15, delta=0.04, msg=font_details)
        # Popover copy uses the unscaled system font. Use a plain label because
        # Adwaita styles the accessibility section's heading independently.
        menu_label = self.Gtk.Label(label="Menu font")
        self.window.accessibility_content.append(menu_label)
        self.window.accessibility_popover.popup()
        self.pump()
        menu_font = menu_label.get_pango_context().get_font_description()
        self.window.accessibility_content.remove(menu_label)
        menu_size = menu_font.get_size()
        self.assertAlmostEqual(menu_size / original, 1.0, delta=0.04,
                               msg={**font_details, "menu": menu_font.to_string()})
        self.assertEqual(self.window.font_size.get_value_as_int(), 20)
        self.window.preferences_window.present()
        self.pump()
        preference_font = self.window.interface_language_selector.get_pango_context().get_font_description()
        preference_size = preference_font.get_size()
        self.assertAlmostEqual(preference_size / actual, 1.0, delta=0.04,
                               msg={**font_details, "preferences": preference_font.to_string()})

    def test_scrollbar_has_its_own_space_in_ltr_and_rtl(self):
        window = self.window
        window.set_default_size(560, 420)
        self.open_text_book()
        for language in ("en", "he"):
            with self.subTest(language=language):
                window.apply_interface_language(language)
                window.accessibility_popover.popup()
                self.pump()
                scroll = window.accessibility_scroll
                self.assertFalse(scroll.get_overlay_scrolling())
                bar = scroll.get_vscrollbar()
                self.assertGreater(bar.get_width(), 0)
                content_ok, content_bounds = window.accessibility_content.compute_bounds(scroll)
                bar_ok, bar_bounds = bar.compute_bounds(scroll)
                self.assertTrue(content_ok and bar_ok)
                geometry = {name: widget_geometry(widget, scroll) for name, widget in (
                    ("content", window.accessibility_content), ("viewport", scroll.get_child()),
                    ("scrollbar", bar), ("scroller", scroll),
                )}
                horizontal = self.Gtk.Orientation.HORIZONTAL
                geometry.update({
                    "min_content_width": scroll.get_min_content_width(),
                    "max_content_width": scroll.get_max_content_width(),
                    "scroll_size_request": scroll.get_size_request(),
                    "popover": widget_geometry(window.accessibility_popover, window),
                    "window": widget_geometry(window, window),
                    "content_measure": widget_measure(window.accessibility_content, horizontal),
                    "rows": [
                        {**widget_measure(row, horizontal),
                         "children": [widget_measure(child, horizontal) for child in direct_children(row)]}
                        for row in direct_children(window.accessibility_content)
                    ],
                })
                self.assertTrue(
                    content_bounds.get_x() + content_bounds.get_width() <= bar_bounds.get_x() + 1
                    or bar_bounds.get_x() + bar_bounds.get_width() <= content_bounds.get_x() + 1,
                    msg={"language": language, **geometry},
                )
                self.assertLessEqual(scroll.get_height(), window.get_height() - 80)
                window.accessibility_popover.popdown()

    def test_toolbar_stays_within_a_narrow_window(self):
        self.open_text_book()
        self.assertLess(self.window.header.get_height(), 45)
        self.window.set_default_size(560, 420)
        self.window.operation_count.set_label("12")
        self.window.operation_slot.set_visible_child_name("active")
        self.pump()
        self.assertLessEqual(self.window.get_width(), 560)
        header_width = self.window.header.get_width()
        for control in (self.window.open_button, self.window.converter_button, self.window.online_libraries_button, self.window.toc_button,
                        self.window.book_start, self.window.page_jump, self.window.book_end,
                        self.window.search_button, self.window.bookmarks_button,
                        self.window.day_night_button, self.window.fullscreen_button,
                        self.window.page_layout_button,
                        self.window.accessibility_button, self.window.operation_button,
                        self.window.main_menu_button):
            mapped, bounds = control.compute_bounds(self.window.header)
            self.assertTrue(mapped)
            self.assertAlmostEqual(bounds.get_width(), 28, delta=0.5)
            self.assertAlmostEqual(bounds.get_height(), 28, delta=0.5)
            self.assertGreaterEqual(bounds.get_x(), -1)
            self.assertLessEqual(bounds.get_x() + bounds.get_width(), header_width + 1)
        previous = self.window.book_start.compute_bounds(self.window.header)[1]
        following = self.window.book_end.compute_bounds(self.window.header)[1]
        left, right = sorted((previous, following), key=lambda bounds: bounds.get_x())
        self.assertGreater(right.get_x(), left.get_x() + left.get_width())
        footer = self.window.reader_footer
        self.assertAlmostEqual(footer.get_height(), 36, delta=2)
        for control in (self.window.page_scale, self.window.speech_frame, self.window.speech_menu_button):
            mapped, bounds = control.compute_bounds(footer)
            self.assertTrue(mapped)
            self.assertGreaterEqual(bounds.get_height(), 26)
            self.assertGreaterEqual(bounds.get_x(), -1)
            self.assertLessEqual(bounds.get_x() + bounds.get_width(), footer.get_width() + 1)
        for control in (self.window.speech_play, self.window.speech_stop, self.window.speech_menu_button):
            mapped, bounds = control.compute_bounds(footer)
            self.assertTrue(mapped)
            self.assertAlmostEqual(bounds.get_width(), 26, delta=0.5)
            self.assertAlmostEqual(bounds.get_height(), 26, delta=0.5)

    def test_footer_follows_paper_edges_in_single_page_and_spread(self):
        window = self.window
        self.open_text_book(repetitions=800)
        for width, pages, rtl, pinned in (
            (1200, 1, False, True), (1200, 2, False, True),
            (1200, 2, True, True), (620, 1, False, False),
        ):
            with self.subTest(width=width, pages=pages, rtl=rtl):
                window.set_default_size(width, 740)
                window.page_layout_selector.set_selected(pages - 1)
                window.set_book_direction(rtl)
                self.pump(0.5)
                window.reader_split.set_show_sidebar(pinned)
                self.pump(0.55)
                self.assertEqual(window.reader_split.get_collapsed(), not pinned)
                self.assertEqual(window.reading_spread_size(), pages)
                page = widget_geometry(window.text_columns, window)["bounds"]
                footer = widget_geometry(window.reader_footer, window)["bounds"]
                self.assertTrue(window.reader_footer.get_mapped())
                self.assertAlmostEqual(footer[0], page[0], delta=1)
                self.assertAlmostEqual(footer[0] + footer[2], page[0] + page[2], delta=1)
                self.assertTrue(window.page_scale.get_mapped())

    def test_page_number_is_inside_the_same_frame_as_the_text(self):
        window = self.window
        self.open_text_book(repetitions=800)
        window.set_default_size(1200, 740)
        window.page_layout_selector.set_selected(1)
        self.pump(0.7)
        for scroll, number in zip(
                (window.reader_scroll, window.extra_text_columns[0][0]),
                window.text_page_numbers):
            with self.subTest(page=number.get_text()):
                sheet = scroll.get_parent()
                self.assertIs(number.get_parent(), sheet)
                sheet_border = sheet.get_style_context().get_border()
                self.assertGreater(sheet_border.bottom, 0)
                self.assertEqual(sheet_border.top, sheet_border.bottom)
                self.assertEqual(sheet_border.left, sheet_border.right)
                self.assertEqual(scroll.get_style_context().get_border().bottom, 0)
                body = widget_geometry(scroll, sheet)["bounds"]
                folio = widget_geometry(number, sheet)["bounds"]
                self.assertAlmostEqual(body[0], folio[0], delta=1)
                self.assertAlmostEqual(body[2], folio[2], delta=1)

    def test_compact_panels_keep_title_and_room_for_seeking(self):
        from malferma_libro.book_pagination import PageSpan
        self.open_text_book(author="Author " * 22, repetitions=600)
        w = self.window
        w.page_layout_selector.set_selected(0)
        w.set_default_size(560, 440)
        self.pump(.6)
        self.assertTrue(w.compact_book_title.get_mapped())
        self.assertEqual(w.compact_book_title.get_text(), w.reader_title.get_text())
        self.assertEqual(w.compact_book_title.get_tooltip_text(), w.reader_title.get_text())
        self.assertGreater(w.compact_book_title.get_width(), 40)
        self.assertTrue(w._compact_footer)
        for height in (36, 64):
            w.reader_panel_sizes["reader_footer_height"].set_value(height)
            self.pump(.45)
            self.assertGreater(w.page_scale.get_width(), 100)
            self.assertLessEqual(w.get_width(), 560)
            for box, items in ((w.narrow_document_row, (w.reader_navigation, w.compact_book_title,
                                                        w.document_controls)),
                               (w.reader_footer, (w.page_scale, w.page_position, w.speech_frame,
                                                  w.auto_scroll_controls, w.sleep_button))):
                bounds = sorted(widget_geometry(item, box)["bounds"] for item in items if item.get_mapped())
                self.assertGreaterEqual(bounds[0][0], -1)
                for a, b in zip(bounds, bounds[1:]):
                    self.assertLessEqual(a[0] + a[2], b[0] + 1)
                self.assertLessEqual(bounds[-1][0] + bounds[-1][2], box.get_width() + 1)
        w.bind_page_number(PageSpan(12, 13, 320), False)
        self.assertEqual(w.page_number_label.get_label(), "12–13 / 320")
        self.assertIn(str(w.page_number_text(PageSpan(12, 13, 320))), w.page_number_label.get_tooltip_text())
        w.reader_element_switches["slider"].set_active(False)
        w.reader_element_switches["title"].set_active(False)
        self.pump(.3)
        self.assertFalse(w.compact_book_title.get_mapped())
        self.assertTrue(w.footer_space.get_mapped())
        w.reader_element_switches["slider"].set_active(True)
        w.reader_element_switches["title"].set_active(True)
        w.set_default_size(1200, 700)
        self.pump(.6)
        self.assertFalse(w._compact_footer)
        self.assertTrue(w.reader_title.get_mapped())
        self.assertFalse(w.compact_book_title.get_mapped())
        self.assertFalse(w.footer_space.get_mapped())
        self.assertEqual(w.page_number_label.get_label(), w.page_number_text(w._current_page_span))

    def test_title_and_reading_progress_are_on_separate_bars(self):
        window = self.window
        window.set_default_size(1100, 700)
        self.open_text_book(author="Franz Kafka")
        self.assertIs(window.header_titles.get_visible_child(), window.reader_title)
        self.assertEqual(window.reader_title.get_text(), "Interface fixture · Franz Kafka")
        self.assertTrue(window.reader_title.get_single_line_mode())
        self.assertTrue(window.reading_progress.is_ancestor(window.reader_footer))
        self.assertIs(window.reading_progress.get_parent(), window.page_number_label.get_parent())
        offset = len(window.book.chapters[0].text) // 2
        window.refresh_reading_progress(offset)
        self.assertEqual(window.reading_progress.get_text(), "50%")
        self.assertIn("50%", window.reading_progress.get_tooltip_text())
        window.set_default_size(560, 420)
        self.pump()
        mapped, bounds = window.reading_progress.compute_bounds(window.reader_footer)
        self.assertTrue(window.reading_progress.get_mapped())
        self.assertTrue(mapped)
        self.assertGreater(bounds.get_width(), 0)
        self.assertLessEqual(bounds.get_x() + bounds.get_width(), window.reader_footer.get_width() + 1)

    def test_sidebar_uses_less_width_in_a_wide_reader(self):
        self.open_text_book()
        window = self.window
        window.set_default_size(1120, 700)
        self.pump()
        window.reader_split.set_show_sidebar(True)
        self.pump()
        width = window.reader_split.get_sidebar().get_width()
        self.assertGreaterEqual(width, 148)
        self.assertLessEqual(width, 196)

    def test_preferences_can_resize_and_close_while_checking_voice_files(self):
        from threading import Event

        window = self.window
        prefs = window.preferences_window
        started, release = Event(), Event()
        original = window.voice_manager.voices_for

        def slow_voice_files(language):
            started.set()
            if not release.wait(5):
                raise TimeoutError("Settings blocked on voice files")
            return original(language)

        with (patch.object(window.voice_manager, "voices_for", side_effect=slow_voice_files),
              patch.object(window, "_apply_voice_choices", wraps=window._apply_voice_choices) as apply):
            try:
                prefs.set_default_size(480, 640)
                prefs.present()
                self.assertTrue(started.wait(1))
                self.pump()
                self.assertTrue(prefs.get_mapped())
                prefs.set_default_size(1000, 750)
                self.pump()
                self.assertGreaterEqual(prefs.get_width(), 900)
                prefs.close()
                self.pump()
                self.assertFalse(prefs.get_visible())
                apply.assert_not_called()
            finally:
                release.set()
            window._voice_open_refresh.result(timeout=2)
            self.pump()
            apply.assert_not_called()
            prefs.present()
            window._voice_open_refresh.result(timeout=2)
            self.pump()
            self.assertTrue(prefs.get_mapped())
            apply.assert_called_once()
            prefs.close()

    def test_preferences_reopen_current_page_and_respect_voice_shortcut(self):
        from gi.repository import Adw

        w = self.window
        prefs = w.preferences_window
        self.addCleanup(prefs.set_visible, False)
        w.show_preferences()
        self.pump()
        self.assertIs(prefs.get_visible_page(), w.general_preferences_page)
        prefs.set_visible_page(w.reading_preferences_page)
        self.pump(.4)
        prefs.close()
        self.pump()
        w.show_preferences()
        self.pump()
        self.assertIs(prefs.get_visible_page(), w.reading_preferences_page)
        typography = w.line_spacing.get_ancestor(Adw.PreferencesGroup)
        for widget in (w.indent_size, w.justify_switch, w.text_hyphenation_switch):
            self.assertIs(widget.get_ancestor(Adw.PreferencesGroup), typography)
        navigation = w.turn_animation_selector.get_ancestor(Adw.PreferencesGroup)
        self.assertIs(w.mouse_gestures_switch.get_ancestor(Adw.PreferencesGroup), navigation)
        self.assertIsNot(w.reader_margin.get_ancestor(Adw.PreferencesGroup), navigation)
        prefs.close()
        self.pump()
        w.show_voice_settings()
        self.pump(.45)
        self.assertIs(prefs.get_visible_page(), w.narration_page)

    def test_preferences_font_actions_fit_small_windows(self):
        w, Gtk = self.window, self.Gtk
        prefs = w.preferences_window
        self.addCleanup(prefs.set_visible, False)
        prefs.set_visible_page(w.reading_preferences_page)
        prefs.present()
        actions = w.remove_font_button.get_parent()
        for language in ("ru", "de", "he"):
            w.apply_interface_language(language)
            for width in (420, 720, 420):
                with self.subTest(language=language, width=width):
                    prefs.set_default_size(width, 480)
                    self.pump(.35)
                    self.assertLessEqual(prefs.get_width(), width + 10)
                    for control in (actions, w.font_preview):
                        fields = control.get_parent()
                        self.assertEqual(fields.get_orientation(), Gtk.Orientation.VERTICAL
                                         if width < 540 else Gtk.Orientation.HORIZONTAL)
                        mapped, bounds = control.compute_bounds(prefs)
                        self.assertTrue(mapped)
                        self.assertGreaterEqual(bounds.get_x(), 0)
                        self.assertLessEqual(bounds.get_x() + bounds.get_width(), prefs.get_width())
                    for action in (actions.get_first_child(), w.remove_font_button):
                        self.assertGreater(action.get_width(), 40)

    def test_wide_preferences_controls_stack_in_narrow_windows(self):
        window = self.window
        prefs = window.preferences_window
        prefs.set_default_size(480, 640)
        prefs.present()
        self.pump()
        for language in ("de", "he"):
            with self.subTest(language=language):
                window.apply_interface_language(language)
                self.pump()
                for control in (window.interface_language_selector,
                                window.font_selector, window.brightness, window.speech_voice):
                    if control is window.speech_voice:
                        target = window.narration_page
                    elif control in (window.font_selector, window.brightness):
                        target = window.reading_preferences_page
                    else:
                        target = window.general_preferences_page
                    if prefs.get_visible_page() is not target:
                        prefs.set_visible_page(target)
                        self.pump(0.35)
                    layout = control.get_parent()
                    title = layout.get_first_child()
                    self.assertEqual(layout.get_orientation(), self.Gtk.Orientation.VERTICAL)
                    mapped, bounds = control.compute_bounds(layout)
                    self.assertTrue(mapped)
                    self.assertGreaterEqual(bounds.get_y(), title.get_height())
                    self.assertGreaterEqual(bounds.get_x(), -1)
                    self.assertLessEqual(bounds.get_x() + bounds.get_width(), layout.get_width() + 1)
                self.assertEqual(window.voice_preview_button.get_parent().get_orientation(),
                                 self.Gtk.Orientation.VERTICAL)
        with patch.object(window, "_voice_ui_syncing", True):
            window.speech_voice.set_model(self.Gtk.StringList.new(["W" * 160]))
        prefs.set_default_size(640, 660)
        layout = window.speech_voice.get_parent()
        self.wait_for(lambda: layout.get_orientation() == self.Gtk.Orientation.HORIZONTAL,
                      "Voice row did not switch to the wide layout")
        # Let the breakpoint transition finish before measuring its children.
        self.pump(.35)
        self.assertEqual(layout.get_orientation(), self.Gtk.Orientation.HORIZONTAL)
        self.assertTrue(window.speech_voice.get_mapped())
        self.assertLess(window.speech_voice.get_width(), layout.get_width() - 40,
                        (prefs.get_width(), layout.get_width(), layout.get_first_child().get_width()))
        prefs.set_visible(False)

    def assert_visible_settings_label(self, labels, description):
        self.assertTrue(labels, description)
        for label in labels:
            layout = label.get_layout()
            width, height = layout.get_pixel_size()
            if (not layout.is_ellipsized() and width <= label.get_width() + 1
                    and height <= label.get_height() + 1):
                return
        self.fail(f"Settings label does not fit: {description}")

    def test_preferences_tab_titles_fit_at_compact_widths(self):
        window = self.window
        prefs = window.preferences_window
        prefs.present()
        self.addCleanup(prefs.set_visible, False)
        for language in ("ru", "uk", "de", "he"):
            window.apply_interface_language(language)
            for width in (640, 480):
                with self.subTest(width=width, language=language):
                    prefs.set_default_size(width, 660)
                    self.pump(0.35)
                    for page in (window.general_preferences_page, window.reading_preferences_page,
                                 window.accessibility_preferences_page, window.narration_page,
                                 window.shortcut_preferences_page):
                        labels = [
                            widget for widget in descendants(prefs)
                            if isinstance(widget, self.Gtk.Label) and widget.get_mapped()
                            and widget.get_text() == page.get_title()
                            and widget.get_ancestor(self.Gtk.ToggleButton) is not None
                        ]
                        self.assert_visible_settings_label(labels, page.get_title())

    def test_selected_page_layout_names_fit_in_settings(self):
        window = self.window
        prefs = window.preferences_window
        control = window.page_layout_selector
        self.addCleanup(prefs.set_visible, False)
        prefs.set_visible_page(window.reading_preferences_page)
        prefs.present()
        for language in ("ru", "de", "he"):
            window.apply_interface_language(language)
            for width in (640, 480):
                prefs.set_default_size(width, 660)
                self.pump(0.25)
                for index in range(control.get_model().get_n_items()):
                    with self.subTest(language=language, width=width, selection=index):
                        control.set_selected(index)
                        self.pump(0.10)
                        selected = control.get_selected_item().get_string()
                        labels = [
                            widget for widget in descendants(control)
                            if isinstance(widget, self.Gtk.Label) and widget.get_mapped()
                            and widget.get_text() == selected
                        ]
                        self.assert_visible_settings_label(labels, selected)

    def test_voice_preferences_leave_space_between_button_rows(self):
        window = self.window
        prefs = window.preferences_window
        prefs.set_visible_page(window.narration_page)
        prefs.present()
        for width, orientation in ((640, self.Gtk.Orientation.HORIZONTAL),
                                   (480, self.Gtk.Orientation.VERTICAL)):
            with self.subTest(width=width):
                prefs.set_default_size(width, 660)
                self.pump()
                actions = window.voice_download_button.get_parent()
                playback = window.voice_preview_button.get_parent()
                details = actions.get_parent()
                self.assertEqual(actions.get_orientation(), orientation)
                self.assertEqual(playback.get_orientation(), orientation)
                voice_row = window.speech_voice.get_ancestor(self.Gtk.ListBoxRow)
                self.assertIsNotNone(voice_row)
                rows = (voice_row, window.voice_model_status, actions, playback, details.get_last_child())
                previous = None
                for row in rows:
                    mapped, bounds = row.compute_bounds(prefs)
                    self.assertTrue(mapped)
                    if previous is not None:
                        self.assertGreaterEqual(bounds.get_y() - previous, 8)
                    previous = bounds.get_y() + bounds.get_height()
        prefs.set_visible(False)

    def test_preferences_controls_have_compact_height(self):
        from gi.repository import Adw

        window = self.window
        prefs = window.preferences_window
        prefs.set_visible_page(window.narration_page)
        prefs.present()
        self.pump()
        header = next(widget for widget in descendants(prefs)
                      if isinstance(widget, Adw.HeaderBar) and widget.get_mapped())
        compact_header = header.get_height()
        controls = (window.voice_import_button, window.speech_voice, window.speech_rate)
        compact = [widget.measure(self.Gtk.Orientation.VERTICAL, -1)[0] for widget in controls]
        self.assertTrue(all(22 <= height <= 29 for height in compact), compact)
        prefs.remove_css_class("reader-preferences")
        self.pump()
        standard = [widget.measure(self.Gtk.Orientation.VERTICAL, -1)[0] for widget in controls]
        # Header height also includes theme-specific padding and title
        # controls. Compare the controls themselves across styles.
        self.assertLessEqual(compact_header, 44)
        self.assertTrue(all(small < large for small, large in zip(compact, standard)),
                        (compact, standard))
        prefs.set_visible(False)

    def test_reading_profile_apply_and_cancel(self):
        from malferma_libro.appearance import theme_settings

        self.open_text_book()
        w = self.window
        for mode, value in (("light", 96), ("evening", 79), ("dark", 70)):
            editor = w.edit_reading_profile(mode)
            self.pump()
            fields = [child for child in descendants(editor) if isinstance(child, self.Gtk.SpinButton)]
            fields[0].set_value(value)
            fields[2].set_value(1.4)
            editor.response(self.Gtk.ResponseType.APPLY)
            self.pump()
            self.assertEqual(self.library.settings["quick_theme"], mode)
            self.assertEqual(theme_settings(self.library.settings)["brightness"], value / 100)
        editor = w.edit_reading_profile("light")
        editor.response(self.Gtk.ResponseType.CANCEL)
        self.assertEqual(self.library.settings["quick_theme"], "dark")
        w.select_theme("evening")
        self.assertEqual(theme_settings(self.library.settings)["brightness"], .79)

    def test_optical_edges_paragraph_splits_and_note_positions(self):
        from malferma_libro.books import Book, Chapter, Footnote

        w = self.window
        w.set_default_size(1120, 720)
        w.page_layout_options[1].set_active(True)
        w.text_hyphenation_switch.set_active(True)
        text = ("«Соборы»[1]\n" + "Удивительные особенности архитектуры. " * 9 + "\n") * 20
        index = text.rindex("[1]")
        chapter = Chapter("One", text, footnotes=[Footnote(index, index + 3, "Body")])
        book = Book("Prose", "", [chapter], "TXT", language="ru")
        path = self.root / "prose.txt"
        path.write_text(text)
        w.show_book(self.library.import_book(path, book), book)
        self.pump(.7)
        self.assertTrue(w._soft_breaks)
        self.assertTrue(w.reader_iter_at_offset(index).has_tag(w.footnote_tag))
        for x in (*w._soft_breaks[:30], index, len(text)):
            self.assertEqual(w.reader_text_offset(w.reader_iter_at_offset(x)), x)
        view = w.text_view
        first, stop = view.page_lines()[:2]
        self.assertTrue(any(shift < 0 for *_, shift in view.optical_edges(first, stop)))
        line = w.reader_iter_at_offset(text.index("Удивительные"))
        lines = []
        while line.get_line() == 1:
            lines.append(line.copy())
            if not view.forward_display_line(line):
                break
        self.assertGreaterEqual(len(lines), 4)
        self.assertEqual(view.balance_paragraph(first, lines[1]).get_offset(), lines[0].get_offset())
        self.assertEqual(view.balance_paragraph(first, lines[-1]).get_offset(), lines[-2].get_offset())
        self.assertIsNone(view.balance_paragraph(lines[0], lines[1]))
        for _ in range(3):
            start, end = w.visible_text_offsets()
            self.assertGreater(end, start)
            w.move_reading_spread(1)
            self.pump(.55)
            self.assertEqual(w.visible_text_offsets()[0], end)
        w.text_hyphenation_switch.set_active(False)
        self.pump(.45)
        self.assertFalse(w._soft_breaks)
        self.assertTrue(w.reader_iter_at_offset(index).has_tag(w.footnote_tag))

    def test_five_theme_choices_and_custom_restoration(self):
        window = self.window
        window.set_background("reader_texture", "linen")
        window.set_background("reader_page_color", "#456789")
        self.assertEqual(len(window.theme_choices), 5)
        window.theme_choices["light"][3].emit("clicked")
        self.pump()
        self.assertEqual(window.day_night_button.get_icon_name(), "weather-clear-symbolic")
        self.assertTrue(window.day_night_button.has_css_class("day-mode-icon"))
        self.assertNotIn("background-size: 384px 384px", window.css.to_string())
        window.toggle_day_night()
        self.pump()
        self.assertEqual(window._resolved_reader_theme(), "sepia")
        window.toggle_day_night()
        self.pump()
        self.assertEqual(window.day_night_button.get_icon_name(), "weather-clear-night-symbolic")
        self.assertFalse(window.day_night_button.has_css_class("day-mode-icon"))
        window.select_theme("default")
        self.assertEqual(window._resolved_reader_theme(), "default")
        window.select_theme("user")
        self.pump()
        self.assertEqual(self.library.settings["reader_page_color"], "#456789")
        self.assertEqual(self.library.settings["reader_texture"], "linen")
        if not window.style_manager.get_high_contrast():
            self.assertIn("background-size: 384px 384px", window.css.to_string())

    def test_bookmark_outline_and_backspace(self):
        from malferma_libro.books import Book, Chapter, NavigationEntry

        w = self.window
        path = self.root / "places.txt"
        path.write_text("Start\nMiddle\nEnd")
        chapters = [Chapter(title, (title + " paragraph. ") * 320) for title in ("Start", "Middle", "End")]
        book = Book("Places", "", chapters, "TXT",
                    outline=[NavigationEntry(ch.title, i) for i, ch in enumerate(chapters)])
        record = self.library.import_book(path, book)
        w.show_book(record, book)
        self.pump(.65)
        self.library.add_bookmark(record["id"], 2, 0, "End")
        w.jump_to_bookmark(record["id"], record["bookmarks"][0])
        self.pump(.55)
        self.assertEqual(w.link_past, [(0, 0)])
        row = next(r for r in w._outline_rows_by_order.values() if r.chapter_index == 1)
        w.outline_selected(row)
        self.pump(.6)
        self.assertEqual(w.link_past, [(0, 0), (2, 0)])
        w.focus_reading_surface()
        self.assertTrue(w.on_key(None, self.Gdk.KEY_BackSpace, 0, self.Gdk.ModifierType(0)))
        self.pump(.6)
        self.assertEqual(w.chapter_index, 2)
        self.assertTrue(w.on_key(None, self.Gdk.KEY_BackSpace, 0, self.Gdk.ModifierType.SHIFT_MASK))
        self.pump(.6)
        self.assertEqual(w.chapter_index, 1)

    def test_navigation_history_round_trip_and_clear(self):
        from malferma_libro.books import Book, Chapter
        from malferma_libro.search import BookMatch
        from malferma_libro.storage import Library

        w = self.window
        chapters = [Chapter("Section " + str(i), ("Sample paragraph. " * 200)) for i in range(4)]
        book = Book("History", "", chapters, "TXT")
        path = self.root / "history.txt"
        path.write_text("A test book")
        record = self.library.import_book(path, book)
        w.show_book(record, book)
        self.pump(.6)
        self.assertFalse(w.history_button.get_visible())
        w.move_reading_spread(1)
        self.pump(.6)
        self.assertFalse(w.link_past)
        initial = w.visible_offset()
        self.assertGreater(initial, 0)
        w.go_book_edge(True)
        self.pump(.6)
        self.assertEqual(w.link_past, [(0, initial)])
        w._show_book_search_match(BookMatch(1, 50, 56, "Section 1", "Sample"))
        self.pump(.6)
        self.assertEqual(w.chapter_index, 1)
        self.assertEqual([x[0] for x in w.link_past], [0, 3])
        self.assertTrue(w.history_button.get_visible())
        dialog = w.show_navigation_history()
        self.pump(.25)
        items = next(child for child in descendants(dialog) if isinstance(child, self.Gtk.ListBox))
        items.emit("row-activated", items.get_row_at_index(1))
        self.pump(.6)
        self.assertEqual(w.chapter_index, 0)
        self.assertEqual(w.visible_offset(), initial)
        self.assertEqual([x[0] for x in w.link_future], [1, 3])
        w.save_progress()
        self.assertEqual(Library(self.library.root).find(record["id"])["navigation_history"]["future"],
                         w.link_future)
        self.open_text_book()
        self.pump(.4)
        self.assertFalse(w.link_future or w.link_past)
        w.show_book(record, book)
        self.pump(.6)
        self.assertTrue(w.visit_history(True))
        self.pump(.5)
        self.assertEqual(w.chapter_index, 3)
        w.jump_quote({"chapter": 2, "start": 10})
        self.pump(.5)
        self.assertFalse(w.link_future)
        self.assertEqual(w.chapter_index, 2)
        dialog = w.show_navigation_history()
        self.pump()
        erase = next(b for b in descendants(dialog) if isinstance(b, self.Gtk.Button)
                     and b.get_label() == "Clear history")
        erase.emit("clicked")
        self.pump()
        self.assertFalse(w.history_button.get_visible())
        self.assertNotIn("navigation_history", Library(self.library.root).find(record["id"]))
        self.assertEqual(w.chapter_index, 2)

    def test_footer_history_and_panel_visibility(self):
        self.open_text_book()
        w = self.window
        w.has_notes = True
        w.link_past.append((0, 0))
        w.update_link_buttons()
        self.pump()
        self.assertTrue(w.link_navigation.is_ancestor(w.reader_footer))
        for name, widget in (("converter", w.converter_button), ("appearance", w.day_night_button),
                             ("accessibility", w.accessibility_button), ("notes", w.notes_button),
                             ("note_previous", w.note_previous), ("note_next", w.note_next),
                             ("link_back", w.link_back), ("history", w.history_button), ("link_forward", w.link_forward),
                             ("auto_scroll", w.auto_scroll_controls)):
            switch = w.reader_element_switches[name]
            switch.set_active(False)
            self.assertFalse(widget.get_visible())
            switch.set_active(True)
            self.assertTrue(widget.get_visible())

    def test_title_and_custom_background_follow_reader_preferences(self):
        from malferma_libro.appearance import PAGE_THEMES, reading_palette
        from malferma_libro.storage import Library

        self.open_text_book()
        window = self.window
        window.set_default_size(1200, 800)
        title = window.reader_title
        size = window.reader_panel_sizes["reader_header_height"]
        sizes = []
        for height in (18, 32, 54):
            size.set_value(height)
            self.pump(0.3)
            self.assertTrue(title.get_mapped())
            sizes.append(title.get_pango_context().get_font_description().get_size())
            window.stack.set_visible_child_name("library")
            self.pump()
            heading = window.header_titles.get_visible_child()
            self.assertEqual(heading.get_orientation(), self.Gtk.Orientation.HORIZONTAL)
            for label in direct_children(heading):
                self.assertTrue(label.get_mapped())
                self.assertLessEqual(label.get_height(), window.header.get_height())
                self.assertEqual(label.get_pango_context().get_font_description().get_size(), sizes[-1])
            window.stack.set_visible_child_name("reader")
            self.pump()
        self.assertEqual(sizes, sorted(set(sizes)))
        self.assertFalse(window.page_rotation_button.get_visible())
        self.assertFalse(window.page_rotation_button.get_sensitive())
        self.assertIs(window.page_rotation_button.get_ancestor(type(window.header)), window.header)
        self.assertEqual(self.library.settings["interface_theme"], "system")
        self.assertEqual(window._turn_paper, "#ffffff")
        self.assertFalse(window.reset_background_button.get_sensitive())
        for key, value in (("reader_page_color", "#102030"), ("reader_surround_color", "#406080")):
            control, reset = window.background_controls[key]
            colour = self.Gdk.RGBA()
            colour.parse(value)
            control.set_rgba(colour)
            control.emit("color-set")
            self.assertTrue(reset.get_sensitive())
            self.assertEqual(Library(self.library.root).settings[key], value)
        self.assertEqual(reading_palette("light", 1.0, False, "#102030", "#406080"),
                         ("#102030", "#ffffff", "#406080"))
        window.background_controls["reader_surround_color"][1].emit("clicked")
        self.assertEqual(self.library.settings["reader_surround_color"], "")
        self.assertEqual(self.library.settings["reader_page_color"], "#102030")
        window.set_background("reader_surround_color", "#406080")
        # Preserve a theme saved by an older release when resetting page colors.
        self.library.update_settings({"interface_theme": "dark"})
        window.theme_selector.set_selected(PAGE_THEMES.index("sepia"))
        window.reset_background_button.emit("clicked")
        restored = Library(self.library.root).settings
        self.assertEqual(restored["theme"], "default")
        self.assertEqual(restored["interface_theme"], "dark")
        self.assertEqual(restored["reader_page_color"], "")
        self.assertEqual(restored["reader_surround_color"], "")
        for key, value in (("reader_page_color", "#ffffff"), ("reader_surround_color", "#557585")):
            swatch = self.Gdk.RGBA()
            self.assertTrue(swatch.parse(value))
            self.assertTrue(window.background_controls[key][0].get_rgba().equal(swatch))
        self.assertEqual(window._turn_paper, "#ffffff")
        self.assertFalse(window.reset_background_button.get_sensitive())
        window.page_contrast.set_value(75)
        self.pump()
        self.assertEqual(Library(self.library.root).settings["page_contrast"], 75)
        normal = reading_palette("light", 1.0, False)
        softer = reading_palette("light", 1.0, False, contrast=75)
        stronger = reading_palette("light", 1.0, False, contrast=150)
        self.assertGreater(softer[1], normal[1])
        self.assertLess(stronger[1], normal[1])
        self.assertEqual(softer[::2], normal[::2])
        window.high_contrast_switch.set_active(True)
        self.assertFalse(window.page_contrast.get_sensitive())
        self.assertEqual(window.page_contrast.get_value(), 75)


    def test_shortcut_lists_include_fixed_keys_and_respect_custom_bindings(self):
        window = self.window
        window.apply_interface_language("en")
        window.show_shortcuts()
        self.pump()
        labels = {title.get_text(): key.get_accelerator()
                  for _group, _item, _custom, _row, key, title in window.shortcuts_window.rows}
        self.assertEqual(labels["Close a menu, cancel a gesture or exit fullscreen"], "Escape")
        self.assertEqual(labels["Next search result"], "Return")
        self.assertEqual(labels["Previous search result"], "<Shift>Return")
        fixed = {item.action: row for _group, item, custom, row, _key, _title
                 in window.shortcuts_window.rows if not custom}
        self.assertTrue(fixed["book-start"].get_visible())
        self.assertTrue(window.save_settings({
            "shortcut_mode": "custom",
            "custom_shortcuts": {"search": {"key": "Home", "modifiers": ["control"]}},
        }))
        window.shortcut_bindings_changed()
        self.assertFalse(fixed["book-start"].get_visible())
        self.assertTrue(fixed["book-end"].get_visible())
        window.shortcuts_window.search.set_text("scroll down")
        self.pump(0.35)
        self.assertTrue(fixed["line-down"].get_visible())
        self.assertFalse(fixed["book-end"].get_visible())
        window.shortcuts_window.set_visible(False)

    def test_header_navigation_and_narration_follow_pdf_text_layer(self):
        from malferma_libro.books import load_book
        from test_formats import write_pdf

        path = write_pdf(self.root / "mixed.pdf")
        path.write_bytes(path.read_bytes().replace(b"Second page", b" " * 11))
        book = load_book(path)
        w = self.window
        w.page_layout_selector.set_selected(0)
        w.show_book(self.library.import_book(path, book), book)

        def at(index):
            for _ in range(60):
                self.pump(0.1)
                if (w.chapter_index == index and w._document_ready
                        and not w._document_render_pending and not w._restoring):
                    return
            self.fail(f"Did not reach page {index+1}")

        at(0)
        self.assertTrue(w.speech_frame.get_visible())
        w.page_jump.popup()
        self.pump()
        self.assertEqual(w.page_jump_entry.get_text(), "1")
        for value in ("0", "3", "abc", ""):
            w.page_jump_entry.set_text(value)
            w.page_jump_entry.emit("activate")
            self.assertTrue(w.page_jump_popover.get_visible())
            self.assertEqual(w.chapter_index, 0)
        w.page_jump_entry.set_text("2")
        w.page_jump_entry.emit("activate")
        at(1)
        self.assertFalse(w.speech_frame.get_visible())
        w.book_start.emit("clicked")
        at(0)
        self.assertTrue(w.speech_frame.get_visible())
        w.book_end.emit("clicked")
        at(1)
        self.assertFalse(w.speech_frame.get_visible())
        w.header_larger.emit("clicked")
        self.assertTrue(w.header_reset.get_sensitive())
        w.header_reset.emit("clicked")
        self.assertEqual(w.document_zoom.get_value(), 100)
        self.assertFalse(w.header_reset.get_sensitive())
        at(1)

    def test_short_title_leaf_can_turn_and_seek_into_next_chapter(self):
        from malferma_libro.books import Book, Chapter, NavigationEntry

        window = self.window
        path = self.root / "title-leaf.txt"
        path.write_text("Title\n\nBody")
        book = Book("Book", "", [Chapter("Title", "Title"), Chapter("Body", "Body")],
                    "TXT", outline=[NavigationEntry("Title", 0)])
        window.show_book(self.library.import_book(path, book), book)
        self.pump()
        self.assertEqual(window.page_scale.get_adjustment().get_upper(), 2)
        window.header_larger.emit("clicked")
        window.header_reset.emit("clicked")
        self.assertEqual(window.font_size.get_value(), 20)
        self.pump()
        window.book_end.emit("clicked")
        self.pump()
        self.assertEqual(window.chapter_index, 1)
        window.page_layout_selector.set_selected(1)
        self.pump()
        window.page_scale.set_value(1)
        self.pump(0.35)
        self.assertEqual(window.chapter_index, 0)
        window.change_chapter(1)
        self.pump()
        self.assertEqual(window.chapter_index, 1)

    def test_page_slider_jumps_between_chapters_and_tracks_navigation(self):
        from malferma_libro.books import Book, Chapter

        text = "Reading across pages.\n" * 250
        book = Book("Page slider fixture", "", [Chapter("One", text), Chapter("Two", text)], "EPUB")
        path = self.root / "slider.epub"
        path.write_text(text)
        record = self.library.import_book(path, book)
        window = self.window
        window.show_book(record, book)
        self.pump()
        scale = window.page_scale
        self.assertEqual(scale.get_value(), 1)
        self.assertEqual(scale.get_adjustment().get_upper(), 8)
        scale.set_value(3)
        scale.set_value(5)
        self.pump(0.55)
        self.assertEqual(window.chapter_index, 1)
        self.assertEqual(window.link_past, [(0, 0)])
        self.assertEqual(scale.get_value(), 5, msg=(
            window._current_page_span, window.visible_offset(),
            window._pending_offset, window._restoring, window._page_seek_target,
        ))
        self.assertLessEqual(window._current_page_span.first, 5)
        self.assertGreaterEqual(window._current_page_span.last, 5)
        window.display_chapter(0)
        self.pump()
        self.assertEqual(scale.get_value(), 1)
        scale.set_value(5)
        window.display_chapter(0)
        self.pump(0.3)
        self.assertEqual(window.chapter_index, 0)
        self.assertEqual(scale.get_value(), 1)

    @unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftoppm"), "Poppler is unavailable")
    def test_pdf_auto_scroll_waits_turns_pauses_and_stops(self):
        from malferma_libro.books import load_book
        from test_formats import write_pdf

        w = self.window
        path = write_pdf(self.root / "automatic.pdf")
        book = load_book(path)
        record = self.library.import_book(path, book)
        w.page_layout_selector.set_selected(0)
        w.show_book(record, book)

        def settled(index):
            self.wait_for(lambda: w.chapter_index == index and w._document_ready
                          and not w._document_render_pending and not w._restoring,
                          f"PDF page {index + 1} was not ready", duration=10)

        settled(0)
        self.assertTrue(w.auto_scroll_menu.get_visible())
        w.document_fit_buttons[1].emit("clicked")
        settled(0)
        w.on_key(None, self.Gdk.KEY_F8, 0, self.Gdk.ModifierType(0))
        self.pump(.25)
        self.assertIsNotNone(w._auto_scroll_tick)
        self.assertEqual(w.chapter_index, 0)
        w.manual_scroll()
        self.assertIsNone(w._auto_scroll_tick)
        w.document_fit_buttons[0].emit("clicked")
        w.document_zoom.set_value(300)
        settled(0)
        adjustment = w.reader_scroll.get_vadjustment()
        self.assertGreater(adjustment.get_upper(), adjustment.get_page_size())
        w.auto_scroll_menu.popup()
        self.pump()
        self.assertTrue(w.auto_scroll_speed.get_mapped())
        w.auto_scroll_speed.set_value(52)
        w.auto_scroll_toggle.emit("clicked")
        self.assertEqual(w.auto_scroll_speed.get_value_as_int(), 52)
        w.auto_scroll_menu.popup()
        self.pump()
        w.auto_scroll_speed.set_value(140)
        self.assertEqual(w.auto_scroll_value.get_text(), "140")
        self.assertIsNotNone(w._auto_scroll_tick)
        w.auto_scroll_menu.popdown()
        self.wait_for(lambda: adjustment.get_value() > 0, "PDF auto-scroll did not start")
        self.assertEqual(w.chapter_index, 0)
        adjustment.set_value(adjustment.get_upper())
        settled(1)
        self.assertIsNotNone(w._auto_scroll_tick)
        self.assertEqual(w.auto_scroll_speed.get_value_as_int(), 140)
        adjustment.set_value(adjustment.get_upper())
        self.wait_for(lambda: w._auto_scroll_tick is None, "Auto-scroll continued after the last page")
        self.assertEqual(w.chapter_index, 1)
        w.display_chapter(0)
        settled(0)
        w.arm_sleep_timer(2, 1, False)
        w.toggle_auto_scroll()
        adjustment.set_value(adjustment.get_upper())
        self.wait_for(lambda: w._auto_scroll_tick is None, "The page sleep timer did not stop auto-scroll")
        self.assertEqual(w.chapter_index, 0)

        # A prefetched second sheet must not extend the current page's
        # sleep boundary to the end of the entire scrollable strip.
        self.wait_for(lambda: w._strip is not None and 1 in w._strip,
                      "The next PDF page was not prepared", duration=10)
        end = w.strip_height(0) - adjustment.get_page_size()
        self.assertGreater(end, 0)
        self.assertLess(end, adjustment.get_upper() - adjustment.get_page_size())
        adjustment.set_value(end - 2)
        w.arm_sleep_timer(3, 1, False)
        w.toggle_auto_scroll()
        self.wait_for(lambda: w._auto_scroll_tick is None, "The sleep timer ran past the first PDF page")
        self.assertEqual(w.chapter_index, 0)
        self.assertAlmostEqual(adjustment.get_value(), end, delta=0.5)

        w.page_layout_selector.set_selected(1)
        settled(0)
        w.arm_sleep_timer(3, 2, False)
        self.assertFalse(w.sleep_due(end=True))
        self.assertTrue(w.sleep_due(end=True, pages=w.reading_spread_size()))

    @unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftoppm"), "Poppler is unavailable")
    def test_page_slider_jumps_to_physical_pdf_page(self):
        from malferma_libro.books import load_book
        from test_formats import write_pdf

        path = write_pdf(self.root / "slider.pdf")
        book = load_book(path)
        record = self.library.import_book(path, book)
        window = self.window
        window.show_book(record, book)
        for _attempt in range(50):
            self.pump(0.1)
            if window._document_ready and not window._restoring and not window._document_render_pending:
                break
        self.assertTrue(window._document_ready)
        self.assertEqual(window.page_scale.get_adjustment().get_upper(), 2)
        self.assertTrue(window.auto_scroll_menu.get_visible())
        window.page_scale.set_value(2)
        for _attempt in range(50):
            self.pump(0.1)
            # A rendered PDF can be ready before scroll restoration updates the footer.
            if (window.chapter_index == 1 and window._document_ready and not window._document_render_pending
                    and not window._restoring):
                break
        self.assertFalse(window._restoring)
        self.assertEqual(window.chapter_index, 1)
        self.assertEqual(window._current_page_span.first, 2)
        self.assertEqual(window.page_scale.get_value(), 2)

    def test_accessibility_menu_fits_resized_window_and_observes_only_while_mapped(self):
        window = self.window
        window.set_default_size(900, 820)
        # GTK closes an existing popup while its native window is resized.
        # Finish the initial resize before testing the popup's own observer.
        self.pump()
        window.accessibility_popover.popup()
        self.pump()
        self.assertTrue(window.accessibility_popover.get_visible())
        self.assertTrue(window.accessibility_popover.get_mapped())
        self.assertIsNotNone(window._accessibility_resize_tick, msg={
            "popover": widget_geometry(window.accessibility_popover, window),
            "button": widget_geometry(window.accessibility_button, window),
            "window": widget_geometry(window, window),
            "allocation": window._accessibility_allocation,
        })
        self.assertEqual(window._accessibility_allocation, (window.get_width(), window.get_height()))
        window.set_default_size(560, 420)
        self.pump()
        if not window.accessibility_popover.get_mapped():
            # Native GTK may close a popup while resizing its parent window.
            # Its observer must stop, and reopening must use the new allocation.
            self.assertIsNone(window._accessibility_resize_tick)
            window.accessibility_popover.popup()
            self.pump()
        self.assertTrue(window.accessibility_popover.get_visible())
        self.assertTrue(window.accessibility_popover.get_mapped())
        self.assertIsNotNone(window._accessibility_resize_tick)
        self.assertEqual(window._accessibility_allocation, (window.get_width(), window.get_height()))
        self.assertEqual(window.accessibility_scroll.get_max_content_height(),
                         max(120, min(560, window.get_height() - 96)))
        window.accessibility_popover.popdown()
        self.pump()
        self.assertIsNone(window._accessibility_resize_tick)

    def test_task_slot_keeps_zoom_controls_stationary(self):
        from threading import Event

        self.open_text_book()
        w = self.window
        self.pump(.2)

        def position():
            ok, bounds = w.header_larger.compute_bounds(w.header)
            self.assertTrue(ok)
            return bounds.get_x(), bounds.get_width()

        initial = position()
        gate = Event()
        self.assertFalse(w.operation_button.get_mapped())
        w.run_task(lambda: gate.wait(5), lambda _: None, "Render")
        try:
            self.pump(.2)
            self.assertTrue(w.operation_button.get_mapped())
            self.assertEqual(position(), initial)
        finally:
            gate.set()
        self.pump(.3)
        self.assertFalse(w.operation_button.get_mapped())
        self.assertEqual(position(), initial)

    def test_finished_background_task_releases_its_render_payload(self):
        import gc
        import weakref

        class Payload:
            pass

        window = self.window
        delivered = []
        future = window.run_task(Payload, lambda result: delivered.append(weakref.ref(result)), "Render test")
        task = next(item for item in window._tasks.values() if item.future is future)
        future.result(timeout=3)
        for _attempt in range(30):
            self.pump(0.1)
            if delivered:
                break
        self.assertEqual(len(delivered), 1)
        self.assertFalse(window._tasks)
        del future
        gc.collect()
        self.assertIsNone(delivered[0]())
        self.assertIsNone(task.future)

    def test_removed_task_does_not_keep_its_cancel_callback_or_widgets(self):
        import gc
        import weakref

        class BookPayload:
            pass

        window = self.window
        before = len(window._task_bindings._bindings)
        payload = BookPayload()
        payload_ref = weakref.ref(payload)
        future = window.run_task(lambda: True, lambda _result: None, "Search",
                                 on_cancel=lambda retained=payload: retained)
        task = next(item for item in window._tasks.values() if item.future is future)
        del payload, future
        for _attempt in range(30):
            self.pump(0.1)
            if task.identifier not in window._tasks:
                break
        self.assertNotIn(task.identifier, window._tasks)
        gc.collect()
        self.assertIsNone(payload_ref(), "The detached task retains its cancellation context")
        self.assertEqual(len(window._task_bindings._bindings), before)

    def test_escape_closes_library_and_operation_menus_without_focus(self):
        window = self.window
        # Both menus can still be visible while keyboard focus belongs to the
        # toolbar button. Escape must close them before the fullscreen action.
        window.operation_slot.set_visible_child_name("active")
        window.operation_button.set_sensitive(True)
        for popover in (window.library_controls.get_popover(), window.operation_popover):
            with self.subTest(popover=popover):
                popover.popup()
                self.pump()
                self.assertTrue(popover.get_visible())
                window.set_focus(None)
                self.assertTrue(window.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0)))
                self.pump()
                self.assertFalse(popover.get_visible())


    def test_empty_library_survives_repeated_window_growth_and_shrink(self):
        window = self.window
        self.assertIsNone(window.book)
        self.assertEqual(window.stack.get_visible_child_name(), "library")
        widths = []
        for width, height in ((560, 420), (800, 580), (1040, 720),
                              (1200, 800), (1040, 720), (800, 580),
                              (560, 420), (1080, 760)):
            with self.subTest(width=width, height=height):
                window.set_default_size(width, height)
                self.pump(0.25)
                self.assertTrue(window.get_mapped())
                self.assertTrue(window.header.get_mapped())
                self.assertIsNone(window.book)
                self.assertFalse(window._closing)
                self.assertGreater(window.get_width(), 0)
                self.assertGreater(window.get_height(), 0)
                widths.append(window.get_width())
        self.assertGreater(max(widths), min(widths))
        self.assertEqual(window.stack.get_visible_child_name(), "library")

    def test_text_zoom_renders_each_step_with_unicode_book(self):
        from malferma_libro.books import Book, Chapter

        text = ("Українська кирилиця, Latin words and emoji 🙂. "
                "עברית العربية. A long paragraph wraps as the font grows.\n\n") * 80
        book = Book("Unicode reflow fixture", "", [Chapter("One", text)], "EPUB")
        path = self.root / "unicode-reflow.txt"
        path.write_text(text, encoding="utf-8")
        record = self.library.import_book(path, book)
        window = self.window
        window.show_book(record, book)
        self.pump(0.25)
        window.accessibility_popover.popup()
        self.pump()
        previous = window.text_view.get_pango_context().get_font_description().get_size()
        for expected in (22, 24, 26):
            with self.subTest(font_size=expected):
                window.text_size_increase.emit("clicked")
                self.pump(0.25)
                self.assertEqual(window.font_size.get_value_as_int(), expected)
                actual = window.text_view.get_pango_context().get_font_description().get_size()
                self.assertGreater(actual, previous)
                previous = actual
                self.assertTrue(window.text_view.get_mapped())
                self.assertFalse(window._closing)
                self.assertEqual(window.buffer.get_text(window.buffer.get_start_iter(),
                                                       window.buffer.get_end_iter(), True), text)
                self.assertGreaterEqual(window.current_offset(), 0)
                self.assertLessEqual(window.current_offset(), len(text))
        window.text_size_reset.emit("clicked")
        self.pump(0.25)
        self.assertEqual(window.font_size.get_value_as_int(), 20)
        self.assertFalse(window.text_size_reset.get_sensitive())
        window.accessibility_popover.popdown()
        for width in (560, 1080, 800, 1200):
            window.set_default_size(width, 700)
            self.pump(0.25)
            self.assertTrue(window.text_view.get_mapped())
            self.assertEqual(window.buffer.get_char_count(), len(text))

    def test_narration_toolbar_has_one_transport_and_tracks_playback(self):
        from malferma_libro.live_i18n import localized as _

        self.open_text_book()
        window = self.window
        self.assertIs(window.speech_play.get_parent(), window.speech_controls)
        self.assertIs(window.speech_stop.get_parent(), window.speech_controls)
        self.assertIs(window.speech_menu_button.get_parent(), window.speech_controls)
        self.assertIs(window.speech_controls.get_parent(), window.speech_frame)
        self.assertTrue(window.speech_frame.is_ancestor(window.reader_footer))
        for control in (window.speech_play, window.speech_stop, window.speech_menu_button):
            self.assertFalse(control.is_ancestor(window.accessibility_content))
            self.assertTrue(control.get_mapped())
        window.speech_menu_button.emit("clicked")
        self.pump()
        self.assertTrue(window.preferences_window.get_mapped())
        self.assertIs(window.preferences_window.get_visible_page(), window.narration_page)
        self.assertTrue(window.speech_voice.get_mapped())
        self.assertTrue(window.speech_voice.has_focus() or window.preferences_window.get_focus().is_ancestor(window.speech_voice))
        window.preferences_window.close()

        with patch.object(window.speech, "state", "idle"):
            window._speech_offset = None
            window.speech_state("idle", "")
            self.assertTrue(window.speech_play.get_sensitive())
            self.assertFalse(window.speech_stop.get_sensitive())
            self.assertEqual(window.speech_play.get_tooltip_text(), str(_("Read aloud")))
            with patch.object(window, "start_speech") as start:
                window.speech_play.emit("clicked")
                start.assert_called_once_with(None)

            window.speech.state = "speaking"
            window._speech_offset = 12
            window.speech_state("speaking", "")
            self.assertTrue(window.speech_stop.get_sensitive())
            self.assertEqual(window.speech_play.get_tooltip_text(), str(_("Pause")))
            with patch.object(window.speech, "pause") as pause:
                window.speech_play.emit("clicked")
                pause.assert_called_once_with()

            window.speech.state = "paused"
            window.speech_state("paused", "")
            self.assertTrue(window.speech_stop.get_sensitive())
            self.assertEqual(window.speech_play.get_tooltip_text(), str(_("Resume")))
            with patch.object(window.speech, "resume") as resume:
                window.speech_play.emit("clicked")
                resume.assert_called_once_with()

            with patch.object(window.speech, "stop") as stop:
                window.speech_stop.emit("clicked")
                stop.assert_called_once_with()
            self.assertIsNone(window._speech_offset)

            for state in ("idle", "error", "unavailable"):
                with self.subTest(state=state):
                    window.speech.state = state
                    window.speech_state(state, "")
                    self.assertFalse(window.speech_stop.get_sensitive())
                    self.assertTrue(window.speech_play.get_sensitive())

    def test_narration_setup_errors_offer_persistent_actions(self):
        from malferma_libro.live_i18n import localized as _

        self.open_text_book()
        window = self.window
        cases = (
            ("unavailable", "Piper runtime is missing", _("Piper installation"), "show_manual"),
            ("error", "Voice model is missing", _("Piper voices"), "show_voice_settings"),
        )
        with patch.object(window.speech, "state", "idle"):
            for state, message, title, method in cases:
                with self.subTest(state=state), patch.object(window, method) as setup:
                    window.speech.state = state
                    window.speech_state(state, message)
                    self.pump(0.05)
                    toast = window._speech_setup_toast
                    self.assertIsNotNone(toast)
                    self.assertEqual(toast.get_timeout(), 0)
                    self.assertEqual(toast.get_button_label(), str(title))
                    self.assertFalse(window.speech_stop.get_sensitive())
                    toast.emit("button-clicked")
                    setup.assert_called_once()

                    window.speech.state = "speaking"
                    window.speech_state("speaking", "")
                    self.pump(0.05)
                    self.assertIsNone(window._speech_setup_toast)

    def test_repeated_narration_setup_error_connects_action_once(self):
        self.open_text_book()
        window = self.window
        with patch.object(window.speech, "state", "error"):
            with patch.object(window, "show_voice_settings") as setup:
                window.speech_state("error", "Voice model is missing")
                window.speech_state("error", "Voice model is missing")
                toast = window._speech_setup_toast
                self.assertIsNotNone(toast)
                toast.emit("button-clicked")
                setup.assert_called_once()


if __name__ == "__main__":
    unittest.main()
