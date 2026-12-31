"""Verify caption ownership in the exported XHTML and in the reopened reader."""

from base64 import b64encode
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.books import load_book
from malferma_libro.epub_converter import convert_epub
from test_formats import png
from test_converter_quality import make_pdf, line


class CaptionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.picture = png(23, 18)
        (self.root / "pic.png").write_bytes(self.picture)

    def convert(self, source, expected):
        path = self.root / "converted.epub"
        convert_epub(source, path)
        book = load_book(path)
        got = []
        for chapter in book.chapters:
            for image in chapter.images:
                got.append(
                    chapter.text[slice(*image.caption)] if image.caption else None
                )
        self.assertEqual(got, expected)
        with ZipFile(path) as archive:
            root = ET.fromstring(archive.read("EPUB/chapter-00001.xhtml"))
            self.assertEqual(
                len(root.findall(".//{*}figcaption")), sum(bool(s) for s in expected)
            )
            self.assertFalse(root.findall(".//{*}p//{*}figure"))
            for figure in root.findall(".//{*}figure"):
                self.assertEqual(len(figure.findall(".//{*}img")), 1)
                self.assertEqual(len(figure.findall("{*}figcaption")), 1)
        return root, book.chapters[0]

    def markup(self, text, expected, suffix="html"):
        source = self.root / ("source." + suffix)
        source.write_text(text)
        return self.convert(source, expected)

    def fb2(self, body, expected):
        return self.markup(
            '<FictionBook xmlns:l="http://www.w3.org/1999/xlink">'
            "<description><title-info><book-title>Book</book-title></title-info></description>"
            "<body><section><title><p>Chapter</p></title>"
            + body
            + '</section></body><binary id="i" content-type="image/png">'
            + b64encode(self.picture).decode()
            + "</binary></FictionBook>",
            expected,
            "fb2",
        )

    def test_fb2_titles_and_duplicate_paragraph(self):
        root, ch = self.fb2(
            '<p>До</p><image l:href="#i" title="А &amp; Б" alt="Фасад"/>'
            '<p>Далее</p><image l:href="#i" title="Таблица II"/>'
            '<p><emphasis>Таблица II</emphasis></p><image l:href="#i" title="Конец"/>',
            ["А & Б", "Таблица II", "Конец"],
        )
        self.assertEqual(ch.images[0].alt, "Фасад")
        self.assertEqual(ch.text.count("Таблица II"), 1)
        self.assertIsNotNone(root.find(".//{*}figcaption//{*}em"))
        self.assertLess(ch.text.index("А & Б"), ch.text.index("Далее"))

    def test_fb2_untitled_block_and_inline_icon(self):
        _, ch = self.fb2(
            '<p>До</p><image l:href="#i"/><p>Рис. 1. Портал</p>'
            '<p>Иконка <image l:href="#i" title="icon"/> в тексте.</p>'
            "<p>Рис. 2. Независимый текст</p>",
            ["Рис. 1. Портал", None],
        )
        self.assertNotIn("icon", ch.text)

    def test_html_caption_keeps_link_and_emphasis(self):
        root, ch = self.markup(
            '<p><a href="#cap">Go</a></p><p><img src="pic.png" alt="Photo"/></p>'
            '<p id="cap" class="wp-caption-text"><em>Собор</em> в Париже</p>'
            "<p>После.</p>",
            ["Собор в Париже"],
        )
        self.assertIsNotNone(root.find(".//{*}figcaption//{*}em"))
        self.assertEqual(ch.links[0].offset, ch.text.index("Собор"))
        self.assertEqual(ch.images[0].alt, "Photo")

    def test_markdown_numbered_caption(self):
        self.markup(
            "![A](pic.png)\n\n*Fig. 2: Detail*\n\nAfter.", ["Fig. 2: Detail"], "md"
        )

    def test_existing_figure_and_ordinary_text(self):
        _, ch = self.markup(
            '<figure><figcaption>Above</figcaption><img src="pic.png"/></figure>'
            '<p><img src="pic.png" alt="Hidden"/></p><p>Обычный абзац</p>'
            '<p>Text <img src="pic.png"/> text.</p><p class="caption">Separate</p>',
            ["Above", None, None],
        )
        self.assertNotIn("Hidden", ch.text)
        self.assertIn("Separate", ch.text)

    def test_pdf_two_plates(self):
        path = self.root / "source.pdf"
        make_pdf(
            path,
            [
                line(55, 755, "Before")
                + "q 160 0 0 140 55 570 cm /Im1 Do Q\n"
                + line(55, 550, "Fig. 1. West", 10, True)
                + "q 160 0 0 140 55 310 cm /Im1 Do Q\n"
                + line(55, 290, "Figure 2: East", 10)
                + line(55, 230, "After")
            ],
            with_image=True,
        )
        root, ch = self.convert(path, ["Fig. 1. West", "Figure 2: East"])
        self.assertEqual(ch.text.count("West"), 1)
        self.assertIsNotNone(root.find(".//{*}figcaption//{*}strong"))

    def test_pdf_reject_prose_and_other_column(self):
        path = self.root / "source.pdf"
        make_pdf(
            path,
            [
                line(55, 735, "Before")
                + "q 160 0 0 160 55 450 cm /Im1 Do Q\n"
                + line(330, 430, "Fig. 2. Not here", 10)
                + line(55, 420, "Figure 1 shows a cathedral.", 10)
            ],
            with_image=True,
        )
        self.convert(path, [None])

    def test_docx_named_caption(self):
        path = self.root / "example.docx"
        with ZipFile(path, "w") as archive:
            archive.writestr("word/media/pic.png", self.picture)
            archive.writestr(
                "word/_rels/document.xml.rels",
                '<Relationships><Relationship Id="rel1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/pic.png"/></Relationships>',
            )
            archive.writestr(
                "word/document.xml",
                '<document><body><p><r><drawing><blip embed="rel1"/></drawing></r></p>'
                '<p><pPr><pStyle val="Caption"/></pPr><r><t>West facade</t></r></p></body></document>',
            )
        self.convert(path, ["West facade"])

    def test_existing_figure_with_wrapped_caption(self):
        self.markup(
            '<figure><div class="caption"><p>North <em>door</em></p></div>'
            '<img src="pic.png"/></figure>',
            ["North door"],
        )

    def test_odt_caption(self):
        path = self.root / "example.odt"
        with ZipFile(path, "w") as archive:
            archive.writestr(
                "content.xml",
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0">'
                "<office:body><office:text><text:p>Before</text:p>"
                "<text:p><draw:frame><draw:image><office:binary-data>"
                + b64encode(self.picture).decode()
                + "</office:binary-data></draw:image></draw:frame></text:p>"
                '<text:p text:style-name="Caption">West facade</text:p>'
                "</office:text></office:body></office:document-content>",
            )
        self.convert(path, ["West facade"])

    def test_pdf_label_above(self):
        path = self.root / "source.pdf"
        make_pdf(
            path,
            [
                line(55, 755, "Before")
                + line(55, 630, "Plate I. Detail", 10)
                + "q 160 0 0 160 55 450 cm /Im1 Do Q\n"
                + line(55, 330, "After")
            ],
            with_image=True,
        )
        root, _ = self.convert(path, ["Plate I. Detail"])
        figure = root.find(".//{*}figure")
        self.assertTrue(figure[0].tag.endswith("figcaption"))

    def test_pdf_two_candidates_are_left_as_text(self):
        path = self.root / "source.pdf"
        make_pdf(
            path,
            [
                line(55, 755, "Before")
                + line(55, 630, "Plate I. Detail", 10)
                + "q 160 0 0 160 55 450 cm /Im1 Do Q\n"
                + line(55, 430, "Plate II. Side view", 10)
            ],
            with_image=True,
        )
        _, ch = self.convert(path, [None])
        self.assertIn("Plate I.", ch.text)
        self.assertIn("Plate II.", ch.text)

    def test_adjacent_fb2_images_preserve_order_and_caption_ownership(self):
        _, ch = self.fb2(
            '<p>До</p><image l:href="#i" alt="A"/>'
            '<image l:href="#i" title="Б"/><image l:href="#i" title="В"/>'
            '<image l:href="#i" alt="Г"/><p>Рис. 4. Портал</p><p>После</p>',
            [None, "Б", "В", "Рис. 4. Портал"],
        )
        self.assertEqual([im.alt for im in ch.images], ["A", "Б", "В", "Г"])
