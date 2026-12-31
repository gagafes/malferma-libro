"""Publication records must survive export and isolated conversion."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from malferma_libro.converter_batch import ConversionSource, source_options
from malferma_libro.converter_metadata import FIELDS, isbn_number
from malferma_libro.converter_resume import QueueJournal, load_saved_queue
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.storage import Library


class PublicationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.out = self.root / "result.epub"
        self.values = dict(
            series="A & B",
            volume="2",
            publisher="Пресс",
            year="2021",
            isbn="9780306406157",
            description="Один <два>\nТри & четыре",
            genre="Эссе",
        )

    def convert(self, ext, text, **fields):
        source = self.root / ("source." + ext)
        source.write_text(text)
        return convert_epub(source, self.out, ConversionOptions(**fields))

    def test_roundtrip(self):
        book = self.convert("txt", "Text", **self.values)
        self.assertEqual(book.publication, self.values)
        with ZipFile(self.out) as z:
            opf = ET.fromstring(z.read("EPUB/package.opf"))
            ids = {
                node.get("id"): node.text for node in opf.findall(".//{*}identifier")
            }
            self.assertEqual(ids["isbn"], "urn:isbn:9780306406157")
            self.assertTrue(ids[opf.get("unique-identifier")].startswith("urn:sha256:"))
            self.assertEqual(
                opf.find(".//{*}meta[@property='group-position']").get("refines"),
                "#series",
            )

    def test_fb2_defaults_and_manual_override(self):
        book = self.convert(
            "fb2",
            """<FictionBook><description><title-info>
        <genre>adventure</genre><book-title>Book</book-title>
        <annotation><p>One</p><p>Two</p></annotation>
        <sequence name="Cycle" number="3"/></title-info>
        <publish-info><publisher>Press</publisher><year>1999</year>
        <isbn>0-306-40615-2</isbn></publish-info></description>
        <body><section><p>Text</p></section></body></FictionBook>""",
            publisher="New",
        )
        self.assertEqual(
            book.publication,
            dict(
                series="Cycle",
                volume="3",
                publisher="New",
                year="1999",
                isbn="0306406152",
                description="One\nTwo",
                genre="adventure",
            ),
        )

    def test_html_import(self):
        book = self.convert(
            "html",
            """<html><head><meta name="dc.publisher" content="Press">
        <meta name="dc.date" content="2020-05-01"><meta name="dc.identifier" content="not ISBN">
        <meta name="description" content="Original"></head><body><p>Text</p></body></html>""",
            description="My text",
        )
        self.assertEqual(
            book.publication,
            dict(publisher="Press", year="2020", description="My text"),
        )

    def test_validation(self):
        self.assertEqual(isbn_number("0-8044-2957-x"), "080442957X")
        for fields in (
            dict(year="0000"),
            dict(year="202A"),
            dict(isbn="9780306406156"),
            dict(isbn="0306406153"),
            dict(volume="-2"),
            dict(genre="a\x00b"),
            dict(description="x" * 16001),
        ):
            with self.assertRaises(ConversionError):
                ConversionOptions(**fields)
        with self.assertRaises(ValueError):
            self.convert("txt", "Book", volume="2")
        self.assertFalse(self.out.exists())

    def test_queue_and_batch_isolation(self):
        library = Library(self.root / "lib")
        first = ConversionSource(self.root / "a.txt")
        second = ConversionSource(self.root / "b.txt")
        opts = ConversionOptions(**self.values)
        QueueJournal(library, [first], opts)
        self.assertEqual(load_saved_queue(library).options, opts)
        QueueJournal(library, [first, second], opts)
        for settings in (
            load_saved_queue(library).options,
            source_options(second, opts, single=False),
        ):
            self.assertTrue(all(not getattr(settings, key) for key in FIELDS))
