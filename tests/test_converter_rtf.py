"""RTF conversion from source bytes through to the reopened EPUB."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from test_formats import png

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_rtf import load_rtf
from malferma_libro.epub_converter import ConversionOptions, convert_epub
from malferma_libro.storage import Library
from malferma_libro.tasks import TaskCancelled


def encoded(text, codepage="cp1251"):
    return "".join(f"\\'{b:02x}" for b in text.encode(codepage))


class RTFTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "Книга.RTF"
        self.output = self.root / "book.epub"

    def convert(self, content, options=None):
        data = content if isinstance(content, bytes) else content.encode("ascii")
        self.source.write_bytes(data)
        book = convert_epub(self.source, self.output, options)
        self.assertEqual(self.source.read_bytes(), data)
        with ZipFile(self.output) as z:
            self.xhtml = "".join(
                z.read(name).decode() for name in z.namelist() if "chapter-" in name
            )
            self.nav = z.read("EPUB/nav.xhtml").decode()
        self.text = "\n".join(ch.text for ch in book.chapters)
        return book

    def test_cyrillic_info_font_selection_and_stylesheet(self):
        book = self.convert(
            r"{\rtf1\ansi\ansicpg1252\deff1\deflang1049"
            r"{\fonttbl{\f0\fcharset0 Arial;}{\f1\fcharset204 Times New Roman;}}"
            r"{\stylesheet{\s1 Heading 1;}{\s2\outlinelevel1 Subtitle;}}"
            r"{\info{\title "
            + encoded("Ветер")
            + r"}{\author "
            + encoded("Иван Петров")
            + r"}}"
            r"\pard\s1 "
            + encoded("Глава первая")
            + r"\par\pard "
            + encoded("Ёжик и ґанок")
            + r" {\f0 Caf\'e9}\par\pard\s2 "
            + encoded("Раздел")
            + r"\par\pard Fin.}"
        )
        self.assertEqual((book.title, book.author), ("Ветер", "Иван Петров"))
        self.assertEqual(book.language.casefold(), "ru-ru")
        self.assertIn("Ёжик и ґанок Café", self.text)
        self.assertNotIn("Arial", self.text)
        self.assertIn("Глава первая", self.nav)
        self.assertIn("Раздел", self.nav)
        self.assertIn("<h2", self.xhtml)

    def test_unicode_signed_surrogates_fallback_scoping_and_controls(self):
        self.convert(
            r"{\rtf1\ansi\uc1 \u1040\'c0{\uc2\u1041??}\u1042?"
            r"{\uc0\u1031\u1111} \u-10179?\u-8704?\par "
            r"\{text\} \\ \emdash end\line next\par last}"
        )
        self.assertIn("АБВЇї 😀", self.text)
        self.assertIn(r"{text} \ —end", self.text)
        self.assertIn("<br", self.xhtml)
        self.assertNotIn("?", self.text)

    def test_nested_formatting_and_escaped_markup(self):
        self.convert(
            r"{\rtf1\ansi Plain {\b bold {\i both} again} end.\par "
            r"\ul under\ulnone \strike old\strike0 x{\super 2} H{\sub 2}O "
            r"<script>alert(1)</script> & text}"
        )
        for tag, text in (
            ("strong", "bold"),
            ("u", "under"),
            ("s", "old"),
            ("sup", "2"),
            ("sub", "2"),
        ):
            self.assertIn(f"<{tag}>{text}", self.xhtml)
        self.assertIn("<em><strong>both</strong></em>", self.xhtml)
        self.assertIn("&lt;script&gt;", self.xhtml)
        self.assertNotIn("<script>", self.xhtml)
        self.assertIn("bold both again end.", self.text)

    def test_notes_and_field_result_without_executing_instructions(self):
        book = self.convert(
            r'{\rtf1\ansi See {\field{\*\fldinst{HYPERLINK "https://example.org/"}}'
            r"{\fldrslt{\ul site}}}.{\super\chftn}{\*\footnote\chftn\~\plain Note text.}"
            r'{\field{\*\fldinst INCLUDEPICTURE "file:///tmp/never.png"}{\fldrslt Placeholder}}'
            r"{\object{\objdata 012345}{\result Secret}}{\*\unknown Hidden}{\v Private}"
            r"{\header Header}{\footer Footer} End.}"
        )
        self.assertIn('href="https://example.org/"', self.xhtml)
        self.assertIn("Placeholder", self.text)
        self.assertEqual(book.chapters[0].footnotes[0].text, "Note text.")
        for word in (
            "Secret",
            "Private",
            "Header",
            "Footer",
            "Hidden",
            "file:",
            "INCLUDEPICTURE",
        ):
            self.assertNotIn(word, self.xhtml)

    def test_hex_and_binary_embedded_images(self):
        first, second = png(24, 18), png(13, 17)
        book = self.convert(
            rb"{\rtf1\ansi Text\par{\*\shppict{\pict\pngblip\picw24 "
            + (first.hex()[:3] + "\r\n" + first.hex()[3:]).encode()
            + rb"}}{\nonshppict{\pict\wmetafile8 010203}}\par"
            + rb"{\pict\pngblip\bin"
            + str(len(second)).encode()
            + b" "
            + second
            + rb"}\par End.}"
        )
        self.assertEqual(
            [x.image.data for x in book.chapters[0].images], [first, second]
        )
        self.assertFalse(book.conversion_warnings)
        self.assertIn("End.", self.text)

    def test_unsupported_image_reports_warning_but_keeps_text(self):
        book = self.convert(rb"{\rtf1\ansi Start{\pict\wmetafile8 01234567} end.}")
        self.assertEqual(len(book.conversion_warnings), 1)
        self.assertIn("Start end.", self.text)

    def test_raw_legacy_text_and_manual_metadata(self):
        options = ConversionOptions(title="Название", author="Автор", language="uk")
        book = self.convert(
            r"{\rtf1\ansi\ansicpg1251{\info{\title Other}}Привіт!}".encode("cp1251"),
            options,
        )
        self.assertEqual(
            (book.title, book.author, book.language), ("Название", "Автор", "uk")
        )
        self.assertIn("Привіт!", self.text)

    def test_rejects_bad_headers_groups_payloads_and_no_visible_text(self):
        for data in (
            b"not RTF",
            rb"{\rtf1 missing",
            rb"{\rtf1 text}junk",
            rb"{\rtf1 abc\'xy}",
            rb"{\rtf1\bin42 xyz}",
            rb"{\rtf1\uc-1 x}",
            rb"{\rtf1\ansicpg99999 x}",
            rb"{\rtf1{\*\hidden abc}}",
            rb"{\rtf1" + b"{" * 128 + b"x" + b"}" * 129,
        ):
            with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                self.convert(data)
            self.assertFalse(self.output.exists())

    def test_image_limits_and_cancellation(self):
        with (
            patch("malferma_libro.converter_rtf.MAX_IMAGE_BYTES", 2),
            self.assertRaises(ValueError),
        ):
            self.convert(rb"{\rtf1 Text{\pict\pngblip 000000}}")
        self.source.write_bytes(rb"{\rtf1 " + rb"\u1040?" * 4000 + b"}")
        probes = iter((False, False, True))
        with self.assertRaises(TaskCancelled):
            load_rtf(self.source, self.root, lambda: next(probes))

    def test_isolated_worker_continues_after_corrupt_rtf(self):
        self.source.write_bytes(rb"{\rtf1\ansi{\info{\title Example}}Body.}")
        bad = self.root / "bad.rtf"
        bad.write_bytes(b"bad")
        lib = Library(self.root / "library")
        result = convert_into_library(
            lib, [ConversionSource(bad), ConversionSource(self.source)]
        )
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(len(lib.books), 1)
        self.assertEqual(lib.books[0]["title"], "Example")
        self.assertEqual(lib.books[0]["format"], "EPUB")

    def test_unicode_destination_does_not_duplicate_ansi_alternative(self):
        self.convert(rb"{\rtf1\ansi {\upr{wrong}{\*\ud \u1040?}} end.}")
        self.assertEqual(self.text, "А end.")

    def test_binary_object_is_skipped_without_parsing_braces_or_fields(self):
        data = b"}{\\}{"
        self.convert(
            rb"{\rtf1 Start{\object{\objdata\bin"
            + str(len(data)).encode()
            + b" "
            + data
            + rb"}} end.}"
        )
        self.assertEqual(self.text, "Start end.")
