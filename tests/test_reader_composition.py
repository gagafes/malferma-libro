"""Reader profile persistence and source-preserving typographic hints."""

from pathlib import Path
import tempfile
import unittest

from malferma_libro.appearance import theme_settings
from malferma_libro.books import Chapter, Footnote
from malferma_libro.storage import Library, _normalize_settings
from malferma_libro.textlayout import discretionary_breaks, with_discretionary_breaks


class CompositionTests(unittest.TestCase):
    def test_profile_roundtrip_and_fallbacks(self):
        with tempfile.TemporaryDirectory() as root:
            library = Library(Path(root))
            library.update_settings({"quick_theme": "evening", "reading_profiles": {
                "evening": {"brightness": .75, "page_contrast": 92, "line_spacing": 1.4},
                "light": {"brightness": .94}, "dark": {"brightness": .67},
            }})
            original = Library(Path(root)).settings
            evening = theme_settings(original)
            self.assertEqual((evening["brightness"], evening["page_contrast"], evening["line_spacing"]),
                             (.75, 92, 1.4))
            self.assertEqual(evening["theme"], "sepia")
            for key, value in (("dark", .67), ("light", .94), ("user", 1.0)):
                self.assertEqual(theme_settings(original | {"quick_theme": key})["brightness"], value)
            self.assertEqual(theme_settings(original | {"high_contrast": True})["line_spacing"],
                             original["line_spacing"])
        for invalid in ([], {"dark": None}, {"dark": {"brightness": float("nan"), "theme": []}}):
            mode = theme_settings(_normalize_settings({"reading_profiles": invalid, "quick_theme": "dark"}))
            self.assertEqual((mode["theme"], mode["brightness"]), ("dark", 1.0))

    def test_russian_hints_exclude_code_verse_and_references(self):
        word = "удивительный"
        step = len(word) + 1
        chapter = Chapter("One", " ".join([word] * 4), code_ranges=[(step, step*2-1)],
                          literary_blocks=[(step*2, step*3-1, "verse")],
                          footnotes=[Footnote(step*3, step*4-1, "Body")])
        hints = discretionary_breaks(chapter, "ru-RU")
        self.assertTrue(hints)
        for pos in hints:
            self.assertTrue(3 <= pos <= len(word) - 3)
            self.assertNotIn(word[pos], "ьъй")
        self.assertEqual(discretionary_breaks(chapter, "bg"), ())
        self.assertEqual(with_discretionary_breaks(chapter.text, hints).replace("\u00ad", ""), chapter.text)
