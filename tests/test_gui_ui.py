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

    def open_text_book(self, author=""):
        from malferma_libro.books import Book, Chapter
        book = Book("Interface fixture", author, [Chapter("One", "Reading text. " * 100)], "TXT")
        path = self.root / "fixture.txt"
        path.write_text(book.chapters[0].text)
        record = self.library.import_book(path, book)
        self.window.show_book(record, book)
        self.pump()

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

    def test_library_covers_and_continue_card_keep_compact_geometry(self):
        self.open_text_book()
        window = self.window
        window.stack.set_visible_child_name("library")
        window.refresh_library()
        self.pump(0.4)
        self.assertTrue(window.continue_button.get_mapped())
        self.assertLess(window.continue_button.get_height(), 180)
        valid, bounds = window.continue_cover.compute_bounds(window.continue_button)
        self.assertTrue(valid)
        self.assertLess(bounds.get_x(), 48)
        self.assertLessEqual(bounds.get_width(), 80)

    def test_library_book_can_be_removed_from_its_menu(self):
        from malferma_libro.live_i18n import localized as _

        self.open_text_book()
        window = self.window
        book_id, managed = window.record["id"], Path(window.record["path"])
        window.stack.set_visible_child_name("library")
        self.pump()
        row = window.library_list.get_first_child()
        menu_button = next(widget for widget in descendants(row) if isinstance(widget, self.Gtk.MenuButton))

        def respond(response):
            menu_button.popup()
            popover = menu_button.get_popover()
            remove = next(widget for widget in descendants(popover) if widget.has_css_class("destructive-action"))
            remove.emit("clicked")
            windows = self.Gtk.Window.get_toplevels()
            dialog = next(item for item in windows if isinstance(item, self.Gtk.MessageDialog)
                          and item.get_visible() and item.get_property("text") == str(_("Удалить книгу")))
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
        self.assertTrue(self.window.previous_button.get_visible())
        self.assertTrue(self.window.next_button.get_visible())
        self.assertFalse(self.window.reader_tools_button.get_visible())
        self.assertIsNotNone(self.window.toc.get_first_child())

    def test_accessibility_does_not_repeat_the_settings_button(self):
        from malferma_libro.live_i18n import localized
        settings = str(localized("Настройки"))
        buttons = [widget for widget in descendants(self.window.accessibility_content)
                   if isinstance(widget, self.Gtk.Button) and widget.get_label() == settings]
        self.assertEqual(buttons, [])
        self.assertIsNotNone(self.window.lookup_action("preferences"))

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
        # Compare inherited sizes on plain labels. Adwaita styles the
        # accessibility section's heading independently on some GTK versions.
        menu_label = self.Gtk.Label(label="Menu font")
        self.window.accessibility_content.append(menu_label)
        self.window.accessibility_popover.popup()
        self.pump()
        menu_font = menu_label.get_pango_context().get_font_description()
        self.window.accessibility_content.remove(menu_label)
        menu_size = menu_font.get_size()
        self.assertAlmostEqual(menu_size / actual, 1.0, delta=0.04,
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
        self.window.operation_button.set_visible(True)
        self.pump()
        self.assertLessEqual(self.window.get_width(), 560)
        header_width = self.window.header.get_width()
        for control in (self.window.open_button, self.window.toc_button,
                        self.window.previous_button, self.window.next_button,
                        self.window.search_button, self.window.bookmarks_button,
                        self.window.day_night_button, self.window.fullscreen_button,
                        self.window.accessibility_button, self.window.operation_button,
                        self.window.main_menu_button):
            mapped, bounds = control.compute_bounds(self.window.header)
            self.assertTrue(mapped)
            self.assertAlmostEqual(bounds.get_width(), 28, delta=0.5)
            self.assertAlmostEqual(bounds.get_height(), 28, delta=0.5)
            self.assertGreaterEqual(bounds.get_x(), -1)
            self.assertLessEqual(bounds.get_x() + bounds.get_width(), header_width + 1)
        previous = self.window.previous_button.compute_bounds(self.window.header)[1]
        following = self.window.next_button.compute_bounds(self.window.header)[1]
        left, right = sorted((previous, following), key=lambda bounds: bounds.get_x())
        self.assertGreater(right.get_x(), left.get_x() + left.get_width())
        footer = self.window.reader_footer
        self.assertAlmostEqual(footer.get_height(), 36, delta=2)
        for control in (self.window.page_scale, self.window.speech_frame, self.window.speech_menu_button):
            mapped, bounds = control.compute_bounds(footer)
            self.assertTrue(mapped)
            self.assertGreaterEqual(bounds.get_height(), 28)
            self.assertGreaterEqual(bounds.get_x(), -1)
            self.assertLessEqual(bounds.get_x() + bounds.get_width(), footer.get_width() + 1)
        for control in (self.window.speech_play, self.window.speech_stop, self.window.speech_menu_button):
            mapped, bounds = control.compute_bounds(footer)
            self.assertTrue(mapped)
            self.assertAlmostEqual(bounds.get_width(), 28, delta=0.5)
            self.assertAlmostEqual(bounds.get_height(), 28, delta=0.5)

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
                for control in (window.interface_language_selector, window.interface_selector,
                                window.font_selector, window.brightness, window.speech_voice):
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
        self.pump()
        layout = window.speech_voice.get_parent()
        self.assertEqual(layout.get_orientation(), self.Gtk.Orientation.HORIZONTAL)
        self.assertLess(window.speech_voice.get_width(), layout.get_width() - 40)
        prefs.set_visible(False)

    def test_voice_preferences_leave_space_between_button_rows(self):
        window = self.window
        prefs = window.preferences_window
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
        self.assertEqual(scale.get_adjustment().get_upper(), 7)
        scale.set_value(3)
        scale.set_value(5)
        self.pump(0.55)
        self.assertEqual(window.chapter_index, 1)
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
    def test_page_slider_jumps_to_physical_pdf_page(self):
        from malferma_libro.books import load_book
        from test_formats import write_pdf

        path = write_pdf(self.root / "slider.pdf")
        book = load_book(path)
        record = self.library.import_book(path, book)
        window = self.window
        window.show_book(record, book)
        self.pump()
        self.assertEqual(window.page_scale.get_adjustment().get_upper(), 2)
        window.page_scale.set_value(2)
        self.pump(0.55)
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

    def test_escape_closes_library_and_operation_menus_without_focus(self):
        window = self.window
        # Both menus can still be visible while keyboard focus belongs to the
        # toolbar button. Escape must close them before the fullscreen action.
        window.operation_button.set_visible(True)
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
        self.assertEqual(window.speech_menu_button.get_icon_name(), "media-eject-symbolic")
        window.speech_menu_button.popup()
        self.pump()
        menu = window.speech_menu_button.get_popover()
        self.assertTrue(menu.get_mapped())
        self.assertEqual(menu.get_position(), self.Gtk.PositionType.TOP)
        self.assertLess(menu.get_offset()[0], 0)
        self.assertTrue(window.speech_menu_language.get_mapped())
        self.assertTrue(window.speech_menu_rate.get_mapped())
        self.assertTrue(window.on_key(None, self.Gdk.KEY_Escape, 0, self.Gdk.ModifierType(0)))
        self.assertFalse(window.speech_menu_button.get_popover().get_visible())

        with patch.object(window.speech, "state", "idle"):
            window._speech_offset = None
            window.speech_state("idle", "")
            self.assertTrue(window.speech_play.get_sensitive())
            self.assertFalse(window.speech_stop.get_sensitive())
            self.assertEqual(window.speech_play.get_tooltip_text(), str(_("Озвучить")))
            with patch.object(window, "start_speech") as start:
                window.speech_play.emit("clicked")
                start.assert_called_once_with(None)

            window.speech.state = "speaking"
            window._speech_offset = 12
            window.speech_state("speaking", "")
            self.assertTrue(window.speech_stop.get_sensitive())
            self.assertEqual(window.speech_play.get_tooltip_text(), str(_("Пауза")))
            with patch.object(window.speech, "pause") as pause:
                window.speech_play.emit("clicked")
                pause.assert_called_once_with()

            window.speech.state = "paused"
            window.speech_state("paused", "")
            self.assertTrue(window.speech_stop.get_sensitive())
            self.assertEqual(window.speech_play.get_tooltip_text(), str(_("Продолжить")))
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
            ("unavailable", "Piper runtime is missing", _("Установка Piper"), "show_manual"),
            ("error", "Voice model is missing", _("Голоса Piper"), "show_voice_settings"),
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
