"""Regression tests for the standalone converter, including difficult PDF structure."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from malferma_libro.epub_converter import (
    ConversionOptions,
    convert_epub,
)


def make_pdf(
    path, page_streams, title="Structure sample", with_image=False, with_link=False
):
    # Tiny valid PDF with two core fonts; no test-only PDF dependency.
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    xobject = ""
    if with_image:
        data = bytes([80, 120, 180]) * 64 * 64
        objects.append(
            f"<< /Type /XObject /Subtype /Image /Width 64 /Height 64 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Length {len(data)} >>\nstream\n".encode()
            + data
            + b"\nendstream"
        )
        xobject = "/XObject << /Im1 5 0 R >>"
    kids = []
    for stream in page_streams:
        page = len(objects) + 1
        kids.append(f"{page} 0 R")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> {xobject} >> /Contents {page + 1} 0 R >>".encode()
        )
        data = stream.encode("ascii")
        objects.append(
            f"<< /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"
        )
    if with_link:
        page_nr = int(kids[0].split()[0])
        target_nr = int(kids[-1].split()[0])
        annotation = len(objects) + 1
        objects[page_nr - 1] = (
            objects[page_nr - 1][:-2]
            + f" /Annots [{annotation} 0 R {annotation + 1} 0 R] >>".encode()
        )
        objects.append(
            b"<< /Type /Annot /Subtype /Link /Rect [55 694 133 714] /A << /S /URI /URI (https://example.com) >> >>"
        )
        objects.append(
            f"<< /Type /Annot /Subtype /Link /Rect [55 654 150 674] /Dest [{target_nr} 0 R /Fit] >>".encode()
        )
    objects[1] = (
        f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>".encode()
    )
    objects.append(f"<< /Title ({title}) /Author (Test Author) >>".encode())
    data = b"%PDF-1.4\n"
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{n} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    data += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {len(objects)} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(data)


def line(x, y, text, size=12, bold=False):
    return f"BT /F{2 if bold else 1} {size} Tf 1 0 0 1 {x} {y} Tm ({text}) Tj ET\n"


class QualityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_reject_removed_engine(self):
        with self.assertRaises((ValueError, TypeError)):
            ConversionOptions(engine="calibre")

    def test_pdf_columns_and_real_paragraphs(self):
        source = self.root / "columns.pdf"
        streams = []
        for i in range(1, 5):
            s = line(240, 770, "RUNNING HEADER", 10)
            s += line(55, 730, f"CHAPTER {i}", 18, True)
            for x, name in [(55, "LEFT"), (330, "RIGHT")]:
                s += line(x + 15, 680, name + " paragraph starts with an indent.")
                s += line(x, 665, name + " continues on the following line.")
                s += line(x + 15, 650, name + " new paragraph starts here.")
                s += line(x, 635, name + " ends.")
            s += line(290, 30, str(100 + i), 10)
            streams.append(s)
        make_pdf(source, streams)
        original = source.read_bytes()
        dest = self.root / "converted.epub"
        book = convert_epub(source, dest)
        text = "\n\n".join(ch.text for ch in book.chapters)
        self.assertNotIn("RUNNING HEADER", text)
        self.assertNotIn("\n101\n", text)
        self.assertNotIn("Page 1", text)
        self.assertIn(
            "LEFT paragraph starts with an indent. LEFT continues on the following line.\n\nLEFT new paragraph starts here. LEFT ends.",
            text,
        )
        self.assertLess(text.index("LEFT ends."), text.index("RIGHT paragraph"))
        self.assertEqual(
            [x.title for x in book.outline],
            ["CHAPTER 1", "CHAPTER 2", "CHAPTER 3", "CHAPTER 4"],
        )
        self.assertEqual(book.title, "Structure sample")
        self.assertEqual(source.read_bytes(), original)
        with zipfile.ZipFile(dest) as z:
            chapter = ET.fromstring(z.read("EPUB/chapter-00001.xhtml"))
        self.assertEqual(
            "".join(
                chapter.find(
                    "./{http://www.w3.org/1999/xhtml}body//{http://www.w3.org/1999/xhtml}h1"
                ).itertext()
            ),
            "CHAPTER 1",
        )

    def test_pdf_keeps_unique_top_text_and_verse(self):
        source = self.root / "poem.pdf"
        make_pdf(
            source,
            [
                line(55, 770, "Unique title")
                + line(70, 680, "The sea is wide")
                + line(70, 665, "The moon is high")
                + line(70, 650, "The stars will guide")
            ],
        )
        book = convert_epub(source, self.root / "out.epub")
        text = "\n".join(c.text for c in book.chapters)
        self.assertIn("Unique title", text)
        self.assertIn("The sea is wide\nThe moon is high\nThe stars will guide", text)

    def test_pdf_reflow_joins_physical_page_continuation(self):
        source = self.root / "continued.pdf"
        make_pdf(
            source,
            [
                line(55, 680, "Here is an extended sentence that continues")
                + line(55, 665, "over the edge of this page and carries"),
                line(55, 680, "on into the next page without a forced break.")
                + line(70, 650, "A new paragraph starts here."),
            ],
        )
        book = convert_epub(source, self.root / "out.epub")
        self.assertEqual(len(book.chapters), 1)
        self.assertIn("carries on into the next page", book.chapters[0].text)
        self.assertIn("break.\n\nA new paragraph", book.chapters[0].text)

    def test_pdf_preserve_lines_mode(self):
        source = self.root / "keep.pdf"
        make_pdf(
            source,
            [
                line(55, 770, "Header")
                + line(55, 680, "First line")
                + line(55, 665, "Second line")
            ],
        )
        book = convert_epub(
            source, self.root / "keep.epub", ConversionOptions(reflow=False)
        )
        self.assertIn("First line\nSecond line", book.chapters[0].text)
        self.assertIn("Header", book.chapters[0].text)

    def test_native_docx_preserves_metadata_structure_and_formatting(self):
        source = self.root / "source.docx"
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        document = f"""<w:document xmlns:w="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>
        <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Chapter One</w:t></w:r></w:p>
        <w:p><w:r><w:t xml:space="preserve">Normal </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>bold</w:t></w:r><w:hyperlink r:id="rId1"><w:r><w:t> link</w:t></w:r></w:hyperlink></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Cell B</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        <w:p><w:r><w:footnoteReference w:id="1"/></w:r></w:p>
        </w:body></w:document>"""
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("word/document.xml", document)
            archive.writestr(
                "word/_rels/document.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://example.com" TargetMode="External"/></Relationships>',
            )
            archive.writestr(
                "word/footnotes.xml",
                f'<w:footnotes xmlns:w="{ns}"><w:footnote w:id="1"><w:p><w:r><w:t>Note content</w:t></w:r></w:p></w:footnote></w:footnotes>',
            )
            archive.writestr(
                "docProps/core.xml",
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Native DOCX</dc:title><dc:creator>Author Name</dc:creator><dc:language>en</dc:language></cp:coreProperties>',
            )
        out = self.root / "out.epub"
        book = convert_epub(source, out)
        self.assertEqual((book.title, book.author), ("Native DOCX", "Author Name"))
        with zipfile.ZipFile(out) as archive:
            body = archive.read("EPUB/chapter-00001.xhtml").decode()
        self.assertIn("<strong>bold</strong>", body)
        self.assertIn("<table>", body)
        self.assertIn("https://example.com", body)
        self.assertIn("Note content", body)
        self.assertIn("Chapter One", [item.title for item in book.outline])

    def test_native_odt_preserves_text_tables_and_metadata(self):
        source = self.root / "source.odt"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr(
                "content.xml",
                """<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"><office:body><office:text><text:h text:outline-level="1">Заголовок</text:h><text:p>Первый<text:s text:c="2"/>абзац<text:line-break/>строка.</text:p><table:table><table:table-row><table:table-cell><text:p>Ячейка</text:p></table:table-cell></table:table-row></table:table></office:text></office:body></office:document-content>""",
            )
            archive.writestr(
                "meta.xml",
                """<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta><dc:title>Native ODT</dc:title><dc:creator>Author</dc:creator><dc:language>ru</dc:language></office:meta></office:document-meta>""",
            )
        out = self.root / "out.epub"
        book = convert_epub(source, out)
        self.assertEqual(book.title, "Native ODT")
        text = "\n".join(ch.text for ch in book.chapters)
        self.assertIn("Ячейка", text)
        self.assertIn("Первый абзац\nстрока.", text)
        self.assertIn("Заголовок", [x.title for x in book.outline])

    def test_native_office_rejects_external_image_and_traversal(self):
        source = self.root / "hostile.docx"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Text</w:t></w:r></w:p></w:body></w:document>',
            )
            archive.writestr(
                "word/_rels/document.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="file:///etc/passwd" TargetMode="External"/></Relationships>',
            )
        with self.assertRaises(ValueError):
            convert_epub(source, self.root / "out.epub")
        self.assertFalse((self.root / "out.epub").exists())

    def test_pdf_text_and_real_image_survive_in_order(self):
        source = self.root / "illustrated.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "Text before illustration")
                + "q 160 0 0 160 55 450 cm /Im1 Do Q\n"
                + line(55, 400, "Text after illustration")
            ],
            with_image=True,
        )
        out = self.root / "illustrated.epub"
        book = convert_epub(source, out)
        self.assertEqual(sum(len(ch.images) for ch in book.chapters), 1)
        with zipfile.ZipFile(out) as archive:
            chapter = archive.read("EPUB/chapter-00001.xhtml").decode()
        self.assertLess(
            chapter.index("Text before illustration"), chapter.index("<img")
        )
        self.assertLess(chapter.index("<img"), chapter.index("Text after illustration"))

    def test_long_markup_is_split_without_breaking_cross_chapter_links(self):
        source = self.root / "long.html"
        source.write_text(
            '<html><body><h1 id="first">Chapter I</h1><p><a href="#second">Next chapter</a></p>'
            + "<p>"
            + ("The first chapter contains ordinary reading text. " * 450)
            + "</p>"
            + '<h1 id="second">Chapter II</h1><p><a href="#first">Previous chapter</a></p>'
            + "<p>"
            + ("The second chapter contains ordinary reading text. " * 450)
            + "</p></body></html>"
        )
        destination = self.root / "long.epub"
        book = convert_epub(source, destination)
        self.assertEqual(len(book.chapters), 2)
        self.assertEqual([x.title for x in book.outline], ["Chapter I", "Chapter II"])
        with zipfile.ZipFile(destination) as z:
            one = z.read("EPUB/chapter-00001.xhtml").decode()
            two = z.read("EPUB/chapter-00002.xhtml").decode()
        self.assertIn('href="chapter-00002.xhtml#', one)
        self.assertIn('href="chapter-00001.xhtml#', two)
        self.assertTrue(any(x.chapter == 1 for x in book.chapters[0].links))

    def test_pdf_printed_footnotes_are_active(self):
        source = self.root / "notes.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "Chapter text with [1] and [2] references.")
                + line(55, 685, "A normal paragraph continues here.")
                + line(55, 130, "[1] The first printed note.", 9)
                + line(55, 115, "[2] The second printed note.", 9)
            ],
        )
        out = self.root / "notes.epub"
        book = convert_epub(source, out)
        notes = [
            (ch.text[n.start : n.end], n.text)
            for ch in book.chapters
            for n in ch.footnotes
        ]
        self.assertIn(("[1]", "The first printed note."), notes)
        self.assertIn(("[2]", "The second printed note."), notes)
        with zipfile.ZipFile(out) as z:
            chapter = z.read("EPUB/chapter-00001.xhtml").decode()
        self.assertIn('epub:type="noteref"', chapter)

    def test_html_conventional_footnotes_survive(self):
        source = self.root / "notes.html"
        source.write_text(
            '<p>Some text<a id="ref1" href="#fn1">[1]</a>.</p><div class="footnotes"><p id="fn1" class="footnote">Actual note. <a class="footnote-backref" href="#ref1">Return</a></p></div>'
        )
        book = convert_epub(source, self.root / "out.epub")
        notes = [n.text for ch in book.chapters for n in ch.footnotes]
        self.assertIn("Actual note.", notes)

    def test_fb2_illustration_caption_and_active_note(self):
        import base64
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
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + bytes([20, 100, 150]) * 4) * 4))
            + chunk(b"IEND", b"")
        )
        xml = f"""<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><book-title>Book</book-title><author><first-name>Test</first-name><last-name>Writer</last-name></author><lang>ru</lang></title-info></description><body><section><title><p>Chapter</p></title><p>Before <a l:href="#n1" type="note">[1]</a>.</p><image l:href="#image.png" title="Caption"/><p>After illustration.</p></section></body><body name="notes"><section id="n1"><title><p>1</p></title><p>Footnote body.</p></section></body><binary id="image.png" content-type="image/png">{base64.b64encode(png).decode()}</binary></FictionBook>"""
        source = self.root / "book.fb2"
        source.write_text(xml)
        out = self.root / "book.epub"
        book = convert_epub(source, out)
        self.assertEqual(sum(len(c.images) for c in book.chapters), 1)
        self.assertTrue(
            any("Footnote body." in n.text for c in book.chapters for n in c.footnotes)
        )
        with zipfile.ZipFile(out) as z:
            self.assertIn("Caption", z.read("EPUB/chapter-00001.xhtml").decode())

    def test_pdf_links_remain_clickable_after_reflow_and_merge(self):
        source = self.root / "links.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "External link and text")
                + line(55, 660, "Internal link to page two"),
                line(55, 700, "Target page content"),
            ],
            with_link=True,
        )
        book = convert_epub(source, self.root / "links.epub")
        links = [
            (c.text[l.start : l.end], l.chapter, l.offset, l.url)
            for c in book.chapters
            for l in c.links
        ]
        self.assertTrue(
            any(
                "External" in t and url == "https://example.com"
                for t, _, _, url in links
            ),
            links,
        )
        self.assertTrue(
            any(
                "Internal" in t
                and target is not None
                and "Target page" in book.chapters[target].text[offset:]
                for t, target, offset, _ in links
            ),
            links,
        )

    def test_legacy_gutenberg_footnote_with_separate_anchor(self):
        source = self.root / "legacy.html"
        source.write_text(
            '<p>Before <a id="linknoteref-1.101" href="#linknote-1.101">101</a> after.</p><p><a id="linknote-1.101"><!-- Note --></a></p><p class="foot">101 (<a href="#linknoteref-1.101">return</a>)<br> [ Actual legacy note.]</p>'
        )
        book = convert_epub(source, self.root / "legacy.epub")
        notes = [n.text for c in book.chapters for n in c.footnotes]
        self.assertTrue(
            any("Actual legacy note." in n and "return" not in n for n in notes), notes
        )

    def test_markup_splits_repeated_secondary_headings_after_title(self):
        source = self.root / "chapters.html"
        source.write_text(
            "<h1>Title</h1>"
            + "".join(
                '<div class="chapter"><a id="a'
                + str(i)
                + '"></a><h2>Chapter '
                + str(i)
                + "</h2><p>"
                + ("A long passage with text. " * 400)
                + "</p></div>"
                for i in range(1, 4)
            )
        )
        book = convert_epub(source, self.root / "chapters.epub")
        self.assertGreaterEqual(len(book.chapters), 3)
        self.assertEqual(
            [x.title for x in book.outline if x.title.startswith("Chapter ")],
            ["Chapter 1", "Chapter 2", "Chapter 3"],
        )

    def test_pdf_vector_diagram_preserved_without_duplicate_text_image(self):
        source = self.root / "diagram.pdf"
        commands = (
            line(55, 700, "Before diagram")
            + "0.15 0.4 0.6 rg 80 460 180 130 re f\n0 0 0 RG 2 w 80 460 m 260 590 l S\n"
            + line(55, 400, "After diagram")
        )
        make_pdf(source, [commands])
        book = convert_epub(source, self.root / "diagram.epub")
        self.assertEqual(sum(len(c.images) for c in book.chapters), 1)
        self.assertIn("Before diagram", book.chapters[0].text)
        self.assertIn("After diagram", book.chapters[0].text)

    def test_pdf_pure_text_does_not_create_spurious_illustrations(self):
        source = self.root / "plain.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "Body text first line.")
                + line(55, 680, "Body text second line.")
                + line(55, 660, "Text third line.")
            ],
        )
        book = convert_epub(source, self.root / "plain.epub")
        self.assertEqual(sum(len(c.images) for c in book.chapters), 0)

    def test_managed_html_missing_companion_images_does_not_silently_succeed(self):
        source = self.root / "managed.html"
        source.write_text(
            '<p>Before</p><img src="pictures/figure.png" alt="important graphic"><p>After</p>'
        )
        with self.assertRaises(ValueError):
            convert_epub(source, self.root / "managed.epub", source_name="source.html")
        self.assertFalse((self.root / "managed.epub").exists())

    def test_ocr_tsv_preserves_paragraphs_and_rejects_garbage(self):
        from malferma_libro.epub_converter import _ocr_text_from_tsv

        header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        rows = [
            "5\t1\t1\t1\t1\t1\t1\t1\t4\t4\t90\tFirst",
            "5\t1\t1\t1\t1\t2\t6\t1\t8\t4\t92\tparagraph.",
            "5\t1\t1\t2\t1\t1\t1\t20\t4\t4\t89\tSecond",
            "5\t1\t1\t2\t1\t2\t6\t20\t8\t4\t91\tparagraph.",
        ]
        text, confidence = _ocr_text_from_tsv(header + "\n".join(rows))
        self.assertEqual(text, "First paragraph.\n\nSecond paragraph.")
        self.assertGreater(confidence, 85)
        raw = header + "\n".join(
            row.replace("\t90\t", "\t10\t")
            .replace("\t92\t", "\t9\t")
            .replace("\t89\t", "\t20\t")
            .replace("\t91\t", "\t12\t")
            for row in rows
        )
        self.assertLess(_ocr_text_from_tsv(raw)[1], 40)

    def test_native_docx_inherited_list_style(self):
        source = self.root / "list.docx"
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr(
                "word/document.xml",
                f'<w:document xmlns:w="{ns}"><w:body><w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>First item</w:t></w:r></w:p><w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr><w:r><w:t>Second item</w:t></w:r></w:p></w:body></w:document>',
            )
            archive.writestr(
                "word/styles.xml",
                f'<w:styles xmlns:w="{ns}"><w:style w:styleId="ListBullet"><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style></w:styles>',
            )
            archive.writestr(
                "word/numbering.xml",
                f'<w:numbering xmlns:w="{ns}"><w:abstractNum w:abstractNumId="2"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="2"/></w:num></w:numbering>',
            )
        out = self.root / "list.epub"
        convert_epub(source, out)
        with zipfile.ZipFile(out) as archive:
            body = archive.read("EPUB/chapter-00001.xhtml").decode()
        self.assertIn("<ul><li>", body)
        self.assertEqual(body.count("<li>"), 2)

    def test_native_odt_numbered_list(self):
        source = self.root / "list.odt"
        with zipfile.ZipFile(source, "w") as z:
            z.writestr(
                "content.xml",
                """<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"><office:automatic-styles><text:list-style style:name="Numbered"><text:list-level-style-number text:level="1" style:num-format="1"/></text:list-style></office:automatic-styles><office:body><office:text><text:list text:style-name="Numbered"><text:list-item><text:p>One</text:p></text:list-item><text:list-item><text:p>Two</text:p></text:list-item></text:list></office:text></office:body></office:document-content>""",
            )
        out = self.root / "list.epub"
        convert_epub(source, out)
        with zipfile.ZipFile(out) as archive:
            body = archive.read("EPUB/chapter-00001.xhtml").decode()
        self.assertIn("<ol><li>", body)
        self.assertEqual(body.count("<li>"), 2)

    def test_html_explicit_metadata_and_override(self):
        source = self.root / "source.html"
        source.write_text(
            '<html><head><title>Filename title</title><meta name="dc.title" content="Actual title"><meta name="dc.creator" content="Actual author"><meta name="dc.language" content="de"></head><body><p>Text</p></body></html>'
        )
        book = convert_epub(source, self.root / "out.epub")
        self.assertEqual(
            (book.title, book.author, book.language),
            ("Actual title", "Actual author", "de"),
        )
        overridden = convert_epub(
            source,
            self.root / "override.epub",
            ConversionOptions(title="My title", author="My author", language="ru"),
        )
        self.assertEqual(
            (overridden.title, overridden.author, overridden.language),
            ("My title", "My author", "ru"),
        )

    def test_pdf_reflow_joins_word_wrapped_at_hyphen_without_erasing_it(self):
        source = self.root / "hyphen.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "A sentence containing a well-")
                + line(55, 685, "known expression continues on this line.")
            ],
        )
        book = convert_epub(source, self.root / "hyphen.epub")
        self.assertIn("well-known expression", book.chapters[0].text)
        self.assertNotIn("well- known", book.chapters[0].text)

    def test_txt_explicit_gutenberg_front_matter_metadata(self):
        source = self.root / "file.txt"
        source.write_text(
            "*** START OF THE PROJECT GUTENBERG EBOOK 123 ***\n\nTHE SEA;\n\nor, A TALE OF THE WAVES.\n\nBy Test Author\n\nCHAPTER I.\n\n"
            + "A narrative passage. " * 20
        )
        book = convert_epub(source, self.root / "out.epub")
        self.assertEqual(book.author, "Test Author")
        self.assertEqual(book.title, "THE SEA; or, A TALE OF THE WAVES.")
        self.assertIn("PROJECT GUTENBERG", book.chapters[0].text)

    def test_pdf_linked_endnote_becomes_active_footnote(self):
        source = self.root / "endnote.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "Chapter text")
                + line(55, 660, "[1]")
                + line(200, 660, "See note."),
                line(55, 700, "Notes", 18, True)
                + line(55, 650, "[1] The linked endnote explanation."),
            ],
            with_link=True,
        )
        book = convert_epub(source, self.root / "endnote.epub")
        notes = [
            (c.text[n.start : n.end], n.text)
            for c in book.chapters
            for n in c.footnotes
        ]
        self.assertIn(("[1]", "The linked endnote explanation."), notes)

    def test_pdf_bibliography_links_are_not_misclassified_as_notes(self):
        source = self.root / "references.pdf"
        make_pdf(
            source,
            [
                line(55, 700, "Chapter text")
                + line(55, 660, "[1]")
                + line(200, 660, "See citation."),
                line(55, 700, "References", 18, True)
                + line(55, 650, "[1] A bibliography reference."),
            ],
            with_link=True,
        )
        book = convert_epub(source, self.root / "references.epub")
        self.assertFalse(any(c.footnotes for c in book.chapters))
        self.assertTrue(
            any(l.chapter is not None for c in book.chapters for l in c.links)
        )

    def test_large_markup_refines_secondary_subheadings_for_responsive_reading(self):
        source = self.root / "large-subsections.html"
        text = "<h1>Title</h1>"
        for part in range(2):
            text += f"<h2>Part {part}</h2>"
            for chapter in range(4):
                text += (
                    f"<h3>Chapter {part}-{chapter}</h3><p>"
                    + ("A long well-structured reading passage. " * 1200)
                    + "</p>"
                )
        source.write_text(text)
        book = convert_epub(source, self.root / "out.epub")
        self.assertGreaterEqual(len(book.chapters), 8)
        self.assertLess(max(len(c.text) for c in book.chapters), 100000)

    def test_pdf_preserves_bold_run_in_readable_text(self):
        source = self.root / "bold.pdf"
        commands = "BT /F1 12 Tf 1 0 0 1 55 700 Tm (Ordinary ) Tj /F2 12 Tf (bold) Tj /F1 12 Tf ( text.) Tj ET"
        make_pdf(source, [commands])
        out = self.root / "bold.epub"
        convert_epub(source, out)
        with zipfile.ZipFile(out) as z:
            chapter = z.read("EPUB/chapter-00001.xhtml").decode()
        self.assertIn("<strong>bold</strong>", chapter)
        self.assertIn("Ordinary ", chapter)

    def test_invalid_fb2_illustration_is_reported_instead_of_silent_loss(self):
        source = self.root / "missing-image.fb2"
        source.write_text(
            '<FictionBook xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><book-title>Book</book-title></title-info></description><body><section><p>Text.</p><image l:href="#missing.png"/></section></body></FictionBook>'
        )
        book = convert_epub(source, self.root / "out.epub")
        self.assertTrue(book.conversion_warnings)

    def test_native_odt_embedded_raster_and_repeated_table_cells(self):
        import base64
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
            + chunk(b"IDAT", zlib.compress((b"\x00" + bytes([20, 100, 150]) * 8) * 8))
            + chunk(b"IEND", b"")
        )
        source = self.root / "inline.odt"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr(
                "content.xml",
                f"""<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"><office:body><office:text><text:p>Before</text:p><text:p><draw:frame><draw:image><office:binary-data>{base64.b64encode(png).decode()}</office:binary-data></draw:image></draw:frame></text:p><table:table><table:table-row><table:table-cell table:number-columns-repeated="2"><text:p>Repeated cell</text:p></table:table-cell></table:table-row></table:table><text:p>After</text:p></office:text></office:body></office:document-content>""",
            )
        out = self.root / "out.epub"
        book = convert_epub(source, out)
        self.assertEqual(sum(len(c.images) for c in book.chapters), 1)
        with zipfile.ZipFile(out) as z:
            markup = z.read("EPUB/chapter-00001.xhtml").decode()
        self.assertEqual(markup.count("Repeated cell"), 2)

    def _kindle_intermediate(self, name, svg):
        import struct
        import zlib

        def chunk(name, data):
            return (struct.pack(">I", len(data)) + name + data
                    + struct.pack(">I", zlib.crc32(name + data) & 0xFFFFFFFF))

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress((b"\x00" + bytes([20, 100, 150]) * 8) * 8))
               + chunk(b"IEND", b""))
        raw = self.root / name
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr(
                "META-INF/container.xml",
                '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="package.opf"/></rootfiles></container>',
            )
            archive.writestr(
                "package.opf",
                '<package xmlns="http://www.idpf.org/2007/opf">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Test</dc:title></metadata>'
                '<manifest><item id="text" href="chapter.html" media-type="application/xhtml+xml"/>'
                '<item id="svg" href="cover.svg" media-type="image/svg+xml"/>'
                '<item id="png" href="cover.png" media-type="image/png"/></manifest>'
                '<spine><itemref idref="text"/></spine></package>',
            )
            archive.writestr(
                "chapter.html",
                '<html><body><p>Text <a id="linknoteref-1.1a" href="#linknote-1.1a">1a</a>.</p>'
                '<p><a id="linknote-1.1a"></a></p>'
                '<p class="foot">1 (<a href="#linknoteref-1.1a">return</a>)<br/> Actual footnote.</p>'
                '<img src="cover.svg" alt="Cover"/></body></html>',
            )
            archive.writestr("cover.svg", svg)
            archive.writestr("cover.png", png)
        return raw

    def test_mobi_intermediate_epub_legacy_footnote_and_svg_raster_wrapper(self):
        from malferma_libro.books import load_book

        source = self._kindle_intermediate(
            "intermediate.epub",
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
            ' viewBox="0 0 8 8"><image width="8" height="8" xlink:href="cover.png"/></svg>',
        )
        book = load_book(source, for_conversion=True)
        self.assertEqual(sum(len(c.images) for c in book.chapters), 1)
        self.assertFalse(book.conversion_warnings)
        notes = [n.text for c in book.chapters for n in c.footnotes]
        self.assertIn("1\nActual footnote.", notes)

    def test_mobi_intermediate_reject_active_or_external_svg(self):
        from malferma_libro.books import load_book

        for index, markup in enumerate((
            '<image href="https://example.invalid/cover.png"/>',
            '<image href="../../cover.png"/>',
            '<image href="cover.png"/><script>alert(1)</script>',
            '<image href="cover.png" onload="alert(1)"/>',
            '<image href="cover.png" xml:base="https://example.invalid/"/>',
        )):
            with self.subTest(markup=markup):
                source = self._kindle_intermediate(
                    f"unsafe-{index}.epub",
                    f'<svg xmlns="http://www.w3.org/2000/svg">{markup}</svg>',
                )
                book = load_book(source, for_conversion=True)
                self.assertEqual(sum(len(c.images) for c in book.chapters), 0)
                self.assertTrue(book.conversion_warnings)

    def test_legacy_html_explicit_publisher_title_and_author(self):
        source = self.root / "old-publisher.html"
        source.write_text(
            '<html lang="en"><head><title>The Project Gutenberg eBook of Sample Book, by By Author Name.</title>'
            '</head><body><pre>Project Gutenberg\'s Sample Book\n\nTitle: Sample Book\n'
            '       Illustrated by Another Person\n\nAuthor: Author Name\n\n'
            '*** START OF THIS PROJECT GUTENBERG EBOOK SAMPLE BOOK ***\n\n</pre>'
            '<h1>Chapter 1</h1><p>Text.</p></body></html>'
        )
        book = convert_epub(source, self.root / "out.epub")
        self.assertEqual((book.title, book.author), ("Sample Book", "Author Name"))
        self.assertIn("Illustrated by Another Person", "\n".join(c.text for c in book.chapters))
