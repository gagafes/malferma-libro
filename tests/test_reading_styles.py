"""Reading style persistence, effective layout and real GTK text tags."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from malferma_libro.converter_css import PRESETS, parse_css
from malferma_libro.reading_styles import (
    STYLES,
    active_style,
    normalize_style,
    style_rules,
    typography,
)
from malferma_libro.storage import Library, _normalize_settings


class ReadingStylesTests(unittest.TestCase):
    def test_shared_presets_and_base_preferences(self):
        base = _normalize_settings({"font_size": 20, "paragraph_indent": 17, "paragraph_gap": 9})
        for name, css, expected in zip(STYLES[1:-1], PRESETS, (
            (26, 1.32, 0, True), (20, 1.16, 0.6, False), (0, 1.55, 6.5, False), (0, 1.4, 4, False),
        ), strict=True):
            with self.subTest(style=name):
                settings = base | {"reading_style": normalize_style({"name": name})}
                self.assertEqual(style_rules(active_style(settings)), parse_css(css))
                current = typography(settings)
                self.assertEqual(tuple(current[k] for k in (
                    "paragraph_indent", "line_spacing", "paragraph_gap", "justify_text")), expected)
                self.assertIs(typography(settings, fixed=True), settings)
                self.assertEqual(settings["paragraph_indent"], 17)
                self.assertEqual(settings["paragraph_gap"], 9)
        self.assertEqual(current["font_family"], "notosans")
        self.assertIs(typography(base), base)

    def test_local_style_round_trip_no_file_changes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "sample.txt"
            path.write_text("A paragraph.\n\nAnother paragraph.")
            library = Library(root / "library")
            book = library.import_book(path)
            library.update_progress(book["id"], 0, 14)
            library.update_settings({"reading_style": {"name": "modern"}})
            local = {"name": "custom", "gap": 0.35, "spacing": 1.65, "indent": 0.75, "justify": True}
            library.save_feature(book["id"], "reading_style", local)
            library = Library(library.root)
            saved = library.find(book["id"])
            self.assertEqual(saved["offset"], 14)
            self.assertEqual(active_style(library.settings, saved), local)
            self.assertEqual(typography(library.settings, saved)["line_spacing"], 1.65)
            self.assertEqual(typography(library.settings, {})["line_spacing"], 1.4)
            library.save_feature(book["id"], "reading_style", {"name": "default"})
            self.assertIs(typography(library.settings, saved), library.settings)
            library.save_feature(book["id"], "reading_style", {"name": "inherit"})
            self.assertEqual(active_style(library.settings, saved)["name"], "modern")
            self.assertEqual(path.read_text(), "A paragraph.\n\nAnother paragraph.")

    def test_bad_values_and_high_contrast(self):
        for value in (None, [], {"name": []}, {"name": "unknown"}):
            self.assertEqual(normalize_style(value)["name"], "default")
            self.assertEqual(normalize_style(value, book=True)["name"], "inherit")
        self.assertEqual(normalize_style({"indent": True, "gap": float("nan"), "spacing": -1}),
                         normalize_style(None))
        base = _normalize_settings({"high_contrast": True, "font_family": "notosans",
                                    "line_spacing": 1.8, "reading_style": {"name": "classic"}})
        self.assertEqual(typography(base)["font_family"], "notosans")
        self.assertEqual(typography(base)["line_spacing"], 1.8)


class ReaderTagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Gtk
        except (ValueError, ImportError) as error:
            raise unittest.SkipTest(str(error)) from error
        cls.Gtk = Gtk

    def test_indent_rescales_with_font_size_and_clears_on_fixed_pages(self):
        from malferma_libro.reader_preferences import ReaderPreferencesMixin

        tag = self.Gtk.TextBuffer().create_tag(None)
        window = Mock(_reader_direction_tags={"ltr": tag})
        for size, expected in ((20, 26), (30, 39)):
            settings = _normalize_settings({"font_size": size, "reading_style": {"name": "classic"}})
            ReaderPreferencesMixin.apply_paragraph_style(window, typography(settings), False)
            self.assertEqual(tag.props.indent, expected)
        ReaderPreferencesMixin.apply_paragraph_style(window, settings, True)
        self.assertEqual(tag.props.indent, 0)

    def test_real_text_tags_restore_after_switch(self):
        from malferma_libro.reader_styles_ui import style_tags

        buffer = self.Gtk.TextBuffer()
        buffer.set_text("Chapter\nParagraph")
        headings = [buffer.create_tag(None) for _ in range(6)]
        quote = buffer.create_tag(None)
        style_tags(headings, quote, parse_css(PRESETS[0]), False, 20)
        self.assertEqual(headings[0].props.justification, self.Gtk.Justification.CENTER)
        self.assertAlmostEqual(headings[0].props.scale, 1.55)
        self.assertTrue(quote.props.style_set)
        style_tags(headings, quote, {}, False, 20)
        self.assertFalse(quote.props.style_set)
        self.assertFalse(headings[0].props.scale_set)
        self.assertEqual(headings[0].props.justification, self.Gtk.Justification.LEFT)
        self.assertEqual(buffer.get_text(*buffer.get_bounds(), True), "Chapter\nParagraph")

    def test_style_callback_preserves_offset_and_skips_fixed_pages(self):
        from malferma_libro.reader_styles_ui import ReadingStylesMixin

        window = Mock(_syncing_preferences=False, record={"id": "test"}, chapter_index=0)
        window.book.chapters = [Mock()]
        window.library.settings = _normalize_settings({})
        window.save_settings.side_effect = window.library.settings.update
        window.is_paged.return_value = False
        window.current_offset.return_value = 456
        window.all_styles.get_selected.return_value = 2
        ReadingStylesMixin.change_reading_style(window, window.all_styles)
        window.refresh_reader_layout.assert_called_once_with(456)
        window.is_paged.return_value = True
        window.all_styles.get_selected.return_value = 3
        ReadingStylesMixin.change_reading_style(window, window.all_styles)
        window.refresh_reader_layout.assert_called_once_with(456)
