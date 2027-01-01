"""Reader settings, contrast and layout without a display server."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from malferma_libro import appearance
from malferma_libro.appearance import (
    PAGE_TEXTURES,
    PAGE_THEMES,
    _luminance,
    heading_ink,
    paragraph_pixels,
    reading_palette,
    texture_css,
)
from malferma_libro.storage import Library, _normalize_settings


class ReaderAppearanceTests(unittest.TestCase):
    def test_spacing_respects_original_and_converted_books(self):
        self.assertEqual(paragraph_pixels(-1, 20, 4), (8, 4))
        self.assertEqual(paragraph_pixels(-1, 12, 0), (8, 2))
        for size in (12, 20, 36, 60):
            self.assertEqual(paragraph_pixels(0, size, 4), (0, 0))
            self.assertEqual(paragraph_pixels(5, size, 1), (size // 2,) * 2)
            self.assertEqual(paragraph_pixels(20, size, 8), (2 * size,) * 2)

    def test_old_or_invalid_settings(self):
        for data in ({}, {"reader_heading_color": "red", "reader_texture": "url(file)", "paragraph_gap": 21},
                     {"reader_heading_color": None, "reader_texture": [], "paragraph_gap": True}):
            settings = _normalize_settings(data)
            self.assertEqual(settings["reader_heading_color"], "")
            self.assertEqual(settings["reader_texture"], "none")
            self.assertEqual(settings["paragraph_gap"], -1)

    def test_preferences_survive_restart(self):
        with TemporaryDirectory() as root:
            library = Library(Path(root))
            library.update_settings({"reader_heading_color": "#6600BB", "reader_texture": "linen",
                                     "paragraph_gap": 0})
            saved = Library(Path(root)).settings
            self.assertEqual(saved["reader_heading_color"], "#6600bb")
            self.assertEqual(saved["reader_texture"], "linen")
            self.assertEqual(saved["paragraph_gap"], 0)

    def test_page_textures_are_distinct_and_persist(self):
        styles = set()
        with TemporaryDirectory() as root:
            for name in ("paper", "linen", "parchment", "canvas"):
                with self.subTest(texture=name):
                    Library(Path(root)).update_settings({"reader_texture": name})
                    saved = Library(Path(root)).settings["reader_texture"]
                    self.assertEqual(saved, name)
                    styles.add(texture_css(saved, "#393939", False))
        self.assertEqual(len(styles), 4)

    def test_surround_is_independent_of_page_palette(self):
        for theme in PAGE_THEMES:
            for surround in ("", "#406080"):
                for page in ("", "#102030", "#ffeedd"):
                    for brightness in (0.3, 1):
                        with self.subTest(theme=theme, surround=surround, page=page, brightness=brightness):
                            _, _, actual = reading_palette(theme, brightness, False, page, surround)
                            self.assertEqual(actual, surround or "#557585")

    def test_heading_contrast_across_themes(self):
        self.assertEqual(heading_ink("#003366", "#ffffff", 1, False), "#003366")
        self.assertIsNone(heading_ink("", "#ffffff", 1, False))
        self.assertIsNone(heading_ink("#003366", "#ffffff", 1, True))
        for theme in PAGE_THEMES:
            for brightness in (0.3, 0.65, 1):
                for custom in ("", "#777777", "#1a1d30", "#fff3bb"):
                    paper = reading_palette(theme, brightness, False, custom)[0]
                    for ink in (paper, "#334477", "#fffffe", "#000001", "#88aa99"):
                        actual = heading_ink(ink, paper, brightness, False)
                        low, high = sorted((_luminance(paper), _luminance(actual)))
                        self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5)

    def test_textures_stay_local_and_high_contrast_is_plain(self):
        self.assertFalse(texture_css("none", "#000000", False))
        for name in PAGE_TEXTURES[1:]:
            self.assertFalse(texture_css(name, "#222222", True))
            css = texture_css(name, "#ffffff", False)
            self.assertIn(".text-page-scroll", css)
            tile = Path(appearance.__file__).resolve().parent / "assets/textures" / f"{name}.png"
            self.assertTrue(tile.is_file())
            self.assertIn(f'url("{tile.as_uri()}")', css)
            self.assertIn("background-repeat: repeat", css)
        self.assertFalse(texture_css("../outside", "#ffffff", False))


class TextBufferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Gtk
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(str(error)) from error
        cls.Gtk = Gtk

    def test_bundled_page_tiles_decode_at_css_size(self):
        from gi.repository import Gdk, Gio

        for name in PAGE_TEXTURES[1:]:
            css = texture_css(name, "#222222", False)
            uri = css.split('url("', 1)[1].split('")', 1)[0]
            tile = Gdk.Texture.new_from_file(Gio.File.new_for_uri(uri))
            self.assertEqual((tile.get_width(), tile.get_height()), (384, 384))

    def test_native_texture_parser(self):
        provider = self.Gtk.CssProvider()
        errors = []
        provider.connect("parsing-error", lambda _provider, _section, error: errors.append(str(error)))
        for texture in PAGE_TEXTURES:
            css = texture_css(texture, "#393939", False)
            if hasattr(provider, "load_from_string"):
                provider.load_from_string(css)
            else:
                provider.load_from_data(css.encode())
        self.assertEqual(errors, [])

    def test_prose_separators_keep_offsets_and_stanzas(self):
        from types import SimpleNamespace

        from malferma_libro.app import ReaderWindow
        from malferma_libro.books import Chapter

        text = "Apple\n\nPear\n\nA verse\n\nAnother"
        chapter = Chapter("Fruit", text, literary_blocks=[(text.index("A verse"), len(text), "stanza")])
        buffer = self.Gtk.TextBuffer()
        buffer.set_text(text)
        reader = SimpleNamespace(
            book=SimpleNamespace(compact_paragraphs=False),
            library=SimpleNamespace(settings={}),
            buffer=buffer,
            _prose_separator_tag=buffer.create_tag(None, invisible=True),
            reader_iter_at_offset=lambda pos, **_kw: buffer.get_iter_at_offset(pos),
        )
        for gap in (0, -1, 5):
            reader.library.settings["paragraph_gap"] = gap
            ReaderWindow.sync_prose_separators(reader, chapter)
            self.assertEqual(buffer.get_text(*buffer.get_bounds(), True), text)
            visible = text if gap == -1 else text.replace("Apple\n\n", "Apple\n")
            self.assertEqual(buffer.get_text(*buffer.get_bounds(), False), visible)
