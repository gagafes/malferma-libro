"""Check real font fallback through Pango without claiming GTK rendering."""

import ctypes
import ctypes.util
import os
import tempfile
import unittest
from unittest.mock import patch

from malferma_libro.appearance import FONT_FAMILIES, register_fonts


class FontCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = tempfile.TemporaryDirectory(prefix="malferma-font-cache-")
        cls.addClassCleanup(cache.cleanup)
        environment = patch.dict(os.environ, {"XDG_CACHE_HOME": cache.name})
        environment.start()
        cls.addClassCleanup(environment.stop)
        try:
            import gi
            gi.require_version("Pango", "1.0")
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import Pango, PangoCairo
        except (ImportError, ValueError) as error:
            raise unittest.SkipTest(f"Pango/Fontconfig unavailable: {error}") from error
        if not register_fonts():
            raise unittest.SkipTest("Bundled fonts could not be registered through Fontconfig")
        cls.Pango = Pango
        cls.font_map = PangoCairo.FontMap.get_default()

    def test_liberation_serif_disables_hinting_for_cyrillic_strokes(self):
        # Check the resolved face, not the catalogue entry (fontconfig applies
        # rendering policy after matching). GTK coverage here cannot see ink.
        fontconfig = ctypes.CDLL(ctypes.util.find_library("fontconfig"))
        pointer = ctypes.c_void_p
        integer = ctypes.c_int
        functions = {
            "FcNameParse": ([ctypes.c_char_p], pointer),
            "FcConfigSubstitute": ([pointer, pointer, integer], integer),
            "FcDefaultSubstitute": ([pointer], None),
            "FcFontMatch": ([pointer, pointer, ctypes.POINTER(integer)], pointer),
            "FcPatternGetBool": ([pointer, ctypes.c_char_p, integer, ctypes.POINTER(integer)], integer),
            "FcPatternGetInteger": ([pointer, ctypes.c_char_p, integer, ctypes.POINTER(integer)], integer),
            "FcPatternDestroy": ([pointer], None),
        }
        for name, (arguments, result) in functions.items():
            function = getattr(fontconfig, name)
            function.argtypes, function.restype = arguments, result
        request = fontconfig.FcNameParse(b"Liberation Serif:hinting=true:hintstyle=hintfull")
        self.assertTrue(request)
        self.addCleanup(fontconfig.FcPatternDestroy, request)
        self.assertTrue(fontconfig.FcConfigSubstitute(None, request, 0))  # FcMatchPattern
        fontconfig.FcDefaultSubstitute(request)
        value = integer()
        face = fontconfig.FcFontMatch(None, request, ctypes.byref(value))
        self.assertTrue(face)
        self.addCleanup(fontconfig.FcPatternDestroy, face)
        self.assertEqual(fontconfig.FcPatternGetBool(face, b"hinting", 0, ctypes.byref(value)), 0)
        self.assertEqual(value.value, 0)
        self.assertEqual(fontconfig.FcPatternGetInteger(face, b"hintstyle", 0, ctypes.byref(value)), 0)
        self.assertEqual(value.value, 0)  # FC_HINT_NONE

    def test_reader_font_choices_cover_the_supported_scripts(self):
        samples = (
            "Леся Українка — Її вірші; Қазақ тілі: Ә Ғ Қ Ң Ө Ұ Ү Һ І",
            "Esperanto: ĉ ĝ ĥ ĵ ŝ ŭ; Français: œ ç; Deutsch: ä ö ü ß; Łódź",
            "العربية فارسی اردو — پ چ ژ گ",
            "עברית ייִדיש — אָ בּ שׁ",
            "አማርኛ መጽሐፍ",
        )
        for family, (_, css) in FONT_FAMILIES.items():
            if family == "system":
                continue
            description = self.Pango.FontDescription()
            description.set_family(css.replace('"', ''))
            description.set_size(20 * self.Pango.SCALE)
            for sample in samples:
                with self.subTest(font=family, text=sample):
                    layout = self.Pango.Layout.new(self.font_map.create_context())
                    layout.set_font_description(description)
                    layout.set_text(sample, -1)
                    self.assertEqual(layout.get_unknown_glyphs_count(), 0)


if __name__ == "__main__":
    unittest.main()
