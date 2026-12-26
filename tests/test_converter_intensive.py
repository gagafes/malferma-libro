"""Regression cases found during corpus and structural EPUB testing."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from malferma_libro.books import Book, BookLink, Chapter, load_book
from malferma_libro.epub_converter import convert_epub, write_epub

NS = {"h": "http://www.w3.org/1999/xhtml"}


class IntensiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def html(self, source):
        p = self.root / "source.html"
        p.write_text(source)
        dest = self.root / "out.epub"
        convert_epub(p, dest)
        return self.chapter(dest)

    def chapter(self, dest):
        with zipfile.ZipFile(dest) as z:
            return ET.fromstring(z.read("EPUB/chapter-00001.xhtml"))

    def test_cross_paragraph_link(self):
        text = "One two\n\nThree four"
        dest = self.root / "out.epub"
        write_epub(
            Book(
                "Links",
                "",
                [
                    Chapter(
                        "A",
                        text,
                        links=[BookLink(0, len(text), url="https://example.com")],
                    )
                ],
                "FB2",
            ),
            dest,
        )
        links = self.chapter(dest).findall(".//h:a", NS)
        self.assertEqual(
            ["".join(a.itertext()) for a in links], ["One two", "Three four"]
        )

    def test_root_direction(self):
        root = self.html('<html lang="ar" dir="rtl"><body><p>العربية</p></body></html>')
        self.assertTrue(any(x.get("dir") == "rtl" for x in root.iter()))

    def test_block_anchor(self):
        root = self.html('<a href="#end"><p>A</p><p>B</p></a><p id="end">End</p>')
        self.assertEqual(
            [
                "".join(a.itertext())
                for a in root.findall(".//h:a", NS)
                if a.get("href")
            ],
            ["AB"],
        )

    def test_figure_caption_last(self):
        root = self.html(
            "<figure><p>A</p><figcaption>Caption</figcaption><p>B</p></figure>"
        )
        figure = root.find(".//h:figure", NS)
        self.assertIn(
            "".join(figure.itertext()), ("ACaptionB", "ABCaption", "CaptionAB")
        )
        for i, element in enumerate(figure):
            if element.tag.endswith("figcaption"):
                self.assertIn(i, (0, len(figure) - 1))

    def test_mixed_tables_are_regularized(self):
        root = self.html(
            "<table><tr><td>A</td></tr><tbody><tr><td>B</td></tr></tbody><caption>C</caption><caption>D</caption></table>"
        )
        table = root.find(".//h:table", NS)
        self.assertLessEqual(len(table.findall("h:caption", NS)), 1)
        self.assertEqual(table[0].tag, "{" + NS["h"] + "}caption")
        self.assertFalse(table.findall("h:tr", NS) and table.findall("h:tbody", NS))
        self.assertEqual("".join(sorted("".join(table.itertext()))), "ABCD")

    def test_txt_explicit_chapters_preserve_all_text_and_skip_contents(self):
        p = self.root / "source.txt"
        body = "A paragraph with the narrative. " * 10
        p.write_text(
            "Contents\n\nCHAPTER 1. First\n\nCHAPTER 2. Second\n\nCHAPTER 1. First\n\n"
            + body
            + "\n\nCHAPTER 2. Second\n\n"
            + body
        )
        dest = self.root / "out.epub"
        book = convert_epub(p, dest)
        self.assertEqual(
            "\n\n".join(c.text for c in book.chapters), load_book(p).chapters[0].text
        )
        self.assertEqual(
            [x.title for x in book.outline][-2:],
            ["CHAPTER 1. First", "CHAPTER 2. Second"],
        )
        self.assertGreaterEqual(len(book.chapters), 3)

    def test_txt_conservative(self):
        p = self.root / "source.txt"
        p.write_text(
            "We discuss chapter 1 in class.\n\nChapter 2 is not ready.\n\nEnd."
        )
        dest = self.root / "out.epub"
        book = convert_epub(p, dest)
        self.assertEqual(len(book.chapters), 1)

    def test_external_output_rejects_resource_loads(self):
        from malferma_libro.epub_converter import ConversionError, _validate_external

        p = self.root / "source.txt"
        p.write_text("Some text.")
        good = self.root / "good.epub"
        convert_epub(p, good)
        cases = [
            ("file-css", "body{background:url(file:///etc/passwd)}", None),
            ("escaping-css", "body{background:url(../../outside.png)}", None),
            ("escaping-image", None, '<img alt="" src="../../outside.png"/>'),
            (
                "escaped-css",
                r"body{background:u\72l(h\74tps://example.com/image)}",
                None,
            ),
            ("absolute-css", "body{background:url(/tmp/host.png)}", None),
            (
                "image-set",
                'body{background:image-set("https://example.com/a.png" 1x)}',
                None,
            ),
            (
                "meta-refresh",
                None,
                '<meta http-equiv="refresh" content="0;url=https://example.com"/>',
            ),
            ("srcset", None, '<img alt="" srcset="https://example.com/a.png 1x"/>'),
        ]
        for name, css, markup in cases:
            with self.subTest(name=name):
                output = self.root / (name + ".epub")
                with zipfile.ZipFile(good) as z, zipfile.ZipFile(output, "w") as new:
                    for info in z.infolist():
                        data = z.read(info)
                        if css and info.filename.endswith("style.css"):
                            data = css.encode()
                        if markup and info.filename.endswith("chapter-00001.xhtml"):
                            data = data.replace(
                                b"</body>", markup.encode() + b"</body>"
                            )
                        new.writestr(info, data)
                with self.assertRaises(ConversionError):
                    _validate_external(output, None)

    def test_txt_multiline_chapter_titles(self):
        p = self.root / "source.txt"
        body = "The story contains a proper paragraph. " * 12
        p.write_text(
            "CHAPTER I.\nTHE FIRST ADVENTURE\n\n"
            + body
            + "\n\nCHAPTER II.\nTHE SECOND ADVENTURE\n\n"
            + body
        )
        result = convert_epub(p, self.root / "out.epub")
        self.assertEqual(len(result.chapters), 2)
        self.assertEqual(
            " ".join(result.outline[0].title.split()), "CHAPTER I. THE FIRST ADVENTURE"
        )
        self.assertEqual(
            "\n\n".join(c.text for c in result.chapters), load_book(p).chapters[0].text
        )

    def test_epub_style_ranges_only_for_conversion(self):
        from malferma_libro.books import _html_details

        raw = b"<html><body><p>One <b>bold</b> <i>italic</i> <sup>2</sup>.</p></body></html>"
        normal = _html_details(raw, "chapter.xhtml")
        conversion = _html_details(raw, "chapter.xhtml", for_conversion=True)
        self.assertEqual(normal.text, conversion.text)
        self.assertEqual(normal.conversion_styles, [])
        self.assertEqual(
            [(conversion.text[a:b], tag) for a, b, tag in conversion.conversion_styles],
            [("bold", "strong"), ("italic", "em"), ("2", "sup")],
        )

    def test_native_markup_strips_unsafe_link_without_losing_text(self):
        root = self.html(
            '<p><a href="/nonexistent.html">Broken</a> <a href="https://example.com">Valid</a></p>'
        )
        self.assertIn("Broken", "".join(root.itertext()))
        self.assertEqual(
            [x.get("href") for x in root.findall(".//h:a", NS) if x.get("href")],
            ["https://example.com"],
        )

    def test_explicit_contents_table_and_semantic_headings(self):
        p = self.root / "source.html"
        p.write_text(
            '<h1>Contents</h1><table data-summary="Contents"><tr><td>I.</td><td>First adventure</td><td><a href="#p1">1</a></td></tr><tr><td>II.</td><td>Second adventure</td><td><a href="#p2">12</a></td></tr></table><div id="p1" class="chapter">CHAPTER I</div><p>Text.</p><div id="p2" role="heading" aria-level="2">CHAPTER II</div><p>More.</p>'
        )
        result = convert_epub(p, self.root / "out.epub")
        self.assertIn("I. First adventure", [x.title for x in result.outline])
        self.assertIn("II. Second adventure", [x.title for x in result.outline])
        chapter = self.chapter(self.root / "out.epub")
        self.assertTrue(
            any(
                "CHAPTER I" in "".join(h.itertext())
                for h in chapter.findall(".//h:h2", NS)
            )
        )
        self.assertTrue(
            any(
                "CHAPTER II" in "".join(h.itertext())
                for h in chapter.findall(".//h:h2", NS)
            )
        )

    def test_explicit_html_cover_kept(self):
        import struct
        import zlib

        def chunk(name, data):
            return (
                struct.pack(">I", len(data))
                + name
                + data
                + struct.pack(">I", zlib.crc32(name + data) & 0xFFFFFFFF)
            )

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + b"\xff\xee\xdd" * 8) * 8))
            + chunk(b"IEND", b"")
        )
        (self.root / "cover.png").write_bytes(png)
        source = self.root / "source.html"
        source.write_text(
            '<html><head><link rel="icon" type="image/x-cover" href="cover.png"></head><body><h1>Book</h1><img src="cover.png" alt="Cover"><p>Text.</p></body></html>'
        )
        b = convert_epub(source, self.root / "out.epub")
        self.assertIsNotNone(b.cover)
        self.assertEqual(sum(len(c.images) for c in b.chapters), 1)

    def test_epub_same_chapter_contents_uses_live_buffer(self):
        from types import SimpleNamespace

        from malferma_libro.outline_ui import OutlineMixin

        called = []
        fake = SimpleNamespace(
            _outline_selecting=False,
            _chapter_switch=False,
            _closing=False,
            _outline_generation=1,
            book=SimpleNamespace(format="EPUB"),
            chapter_index=0,
            reader_split=SimpleNamespace(get_collapsed=lambda: False),
            jump_to_link=lambda *args: called.append(("jump", args)),
            display_chapter=lambda *args: called.append(("reload", args)),
        )
        row = SimpleNamespace(
            outline_generation=1, chapter_index=0, outline_offset=1234
        )
        OutlineMixin.outline_selected(fake, row)
        self.assertEqual(called, [("jump", (0, 1234))])
