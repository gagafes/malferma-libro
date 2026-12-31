"""Portable, bounded typography templates and non-destructive EPUB styling."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_css import PRESETS, compile_css, parse_css
from malferma_libro.converter_profiles import Profiles
from malferma_libro.converter_resume import QueueJournal, load_saved_queue
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.storage import Library


class TemplateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "source.txt"
        self.src.write_text("Chapter 1\n\n" + "A long sentence. " * 12 + "\n\nSecond paragraph.")
        self.lib = Library(self.root / "lib")

    def test_presets_and_both_writers(self):
        html = self.root / "article.html"
        html.write_text("<h1>Test</h1><p>First</p><p>Second</p>")
        for i, template in enumerate(("", *PRESETS)):
            for source in (self.src, html):
                out = self.root / f"{source.stem}{i}.epub"
                convert_epub(source, out, ConversionOptions(css_template=template))
                with ZipFile(out) as archive:
                    sheet = archive.read("EPUB/style.css").decode()
                    self.assertIn(".stanza p", sheet)
                    if template:
                        self.assertIn(compile_css(template), sheet)
                    else:
                        self.assertNotIn("line-height", sheet)

    def test_reject_unsafe_and_invalid_rules(self):
        for css in ("@import 'x';", "p{background:url(file:///etc/passwd)}", "p{display:none}",
                    "p{font-size:0}", "body{line-height:0.1}", "body{margin-left:95%}",
                    "x{font-weight:bold}", "p{font-family:serif} </style>", "p{color:red",
                    "p{margin-top:-2em}", "p{font-style:italic;bad}", "x" * 5000, [], 1):
            with self.subTest(css=str(css)[:40]), self.assertRaises(ConversionError):
                ConversionOptions(css_template=css)

    def test_custom_comments_and_selectors(self):
        rules = parse_css("/* My headings */ h1, h2 {text-align: center; font-size: 1.4em}")
        self.assertEqual(rules["h1"]["text-align"], "center")
        self.assertEqual(rules["h2"]["font-size"], "1.4em")

    def test_profiles_queue_worker_and_override(self):
        opts = ConversionOptions(css_template=PRESETS[0])
        custom = ConversionOptions(css_template="p { line-height: 1.67; }")
        profiles = Profiles(self.lib)
        profiles.save("My style", custom)
        self.assertEqual(Profiles(Library(self.lib.root)).items["My style"], custom)
        second = self.root / "second.txt"
        second.write_text("Another chapter")
        sources = [ConversionSource(self.src), ConversionSource(second, overrides=custom)]
        QueueJournal(self.lib, sources, opts)
        saved = load_saved_queue(self.lib)
        self.assertEqual(saved.options, opts)
        self.assertEqual(saved.sources[1].overrides, custom)
        result = convert_into_library(self.lib, saved.sources, saved.options, folder=self.root)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.exported), 2)
        for file, option in zip(result.exported, (opts, custom), strict=True):
            with ZipFile(file) as z:
                self.assertIn(compile_css(option.css_template), z.read("EPUB/style.css").decode())

    def test_existing_book_preserves_original_styles_and_changes_only_own_rules(self):
        from test_books import write_epub

        src = write_epub(self.root / "author.epub", extra=[("OPS/author.css", "p{color:navy}")])
        original = src.read_bytes()
        first, second = self.root / "first.epub", self.root / "second.epub"
        book = convert_epub(src, first, ConversionOptions(css_template=PRESETS[0]))
        changed = convert_epub(first, second, ConversionOptions(css_template=PRESETS[1]))
        self.assertEqual(book.outline, changed.outline)
        self.assertEqual(src.read_bytes(), original)
        with ZipFile(src) as old, ZipFile(second) as archive:
            for name in ("OPS/nav.xhtml", "OPS/author.css"):
                self.assertEqual(old.read(name), archive.read(name))
            chapter = archive.read("OPS/chapter.xhtml")
            self.assertIn(b"line-height: 1.16", chapter)
            self.assertNotIn(b"line-height: 1.32", chapter)

    def test_restyle_generated_book_is_idempotent(self):
        one, two = self.root / "one.epub", self.root / "two.epub"
        convert_epub(self.src, one, ConversionOptions(css_template=PRESETS[0]))
        convert_epub(one, two, ConversionOptions(css_template=PRESETS[2]))
        with ZipFile(one) as old, ZipFile(two) as new:
            self.assertEqual(old.read("EPUB/chapter-00001.xhtml"), new.read("EPUB/chapter-00001.xhtml"))
            sheet = new.read("EPUB/style.css")
            self.assertNotIn(b"line-height: 1.32", sheet)
            self.assertEqual(sheet.count(b"line-height: 1.55"), 1)

    def test_legacy_queue(self):
        journal = QueueJournal(self.lib, [ConversionSource(self.src)], ConversionOptions())
        data = json.loads(journal.path.read_text())
        del data["options"]["css_template"]
        journal.path.write_text(json.dumps(data))
        self.assertEqual(load_saved_queue(self.lib).options.css_template, "")

    def test_fixed_page_excluded(self):
        from test_formats import png

        comic = self.root / "comic.cbz"
        with ZipFile(comic, "w") as archive:
            archive.writestr("page.png", png(80, 120))
        opts = ConversionOptions(document_mode="images", css_template=PRESETS[0])
        one, two = self.root / "one.epub", self.root / "two.epub"
        convert_epub(comic, one, opts)
        convert_epub(one, two, ConversionOptions(css_template=PRESETS[0]))
        for output in (one, two):
            with ZipFile(output) as archive:
                self.assertNotIn(b"line-height", archive.read("EPUB/style.css"))
                self.assertNotIn(b"line-height", archive.read("EPUB/chapter-00001.xhtml"))
