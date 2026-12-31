"""Generated jackets are embedded resources, never additional reading pages."""

from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from malferma_libro.converter_batch import ConversionSource
from malferma_libro.converter_cover import PALETTES, generate_cover
from malferma_libro.converter_preview import preview_sample
from malferma_libro.covers import extract_cover, load_thumbnail
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.tasks import OperationToken
from test_formats import png


class GeneratedCoverTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "Book.txt"
        self.source.write_text("Body text.")

    def convert(self, style, **kwargs):
        out = self.root / f"{style}.epub"
        book = convert_epub(
            self.source, out, ConversionOptions(cover_style=style, **kwargs)
        )
        self.assertEqual(book.cover, extract_cover(out))
        return book

    def test_worker_sends_bounded_cover_only_when_available(self):
        from malferma_libro.converter_process import run_converter, _read_cover

        token = OperationToken()
        received = []
        token.on_cover = lambda w, h, data: received.append((w, h, len(data)))
        for style in ("source", "night"):
            folder = self.root / style
            folder.mkdir()
            run_converter(self.source, folder, ConversionOptions(cover_style=style), cancel=token)
        self.assertEqual(received, [(288, 432, 288 * 432 * 4)])
        broken = self.root / "truncated"
        broken.write_bytes(bytes.fromhex("012001b000"))
        _read_cover(broken, self.fail)
        self.assertEqual(len(received), 1)

    def test_styles(self):
        covers = set()
        for style in PALETTES:
            book = self.convert(
                style,
                title="Тайна соборов",
                author="Фулканелли",
                series="Классика",
                volume="1",
            )
            self.assertEqual(
                book.cover,
                generate_cover(book.title, book.author, book.publication, style),
            )
            covers.add(book.cover.data)
            thumb = load_thumbnail(book.cover)
            self.assertEqual((thumb.get_width(), thumb.get_height()), (160, 240))
            self.assertEqual([ch.text for ch in book.chapters], ["Body text."])
            with ZipFile(self.root / f"{style}.epub") as z:
                self.assertEqual(z.read("EPUB/package.opf").count(b"cover-image"), 1)
        self.assertEqual(len(covers), 3)

    def test_auto_and_disabled(self):
        self.assertIsNone(self.convert("source").cover)
        self.assertIsNotNone(self.convert("auto", title="Длинноеназвание" * 16).cover)
        with self.assertRaises(ConversionError):
            ConversionOptions(cover_style="bad")

    def test_precedence(self):
        self.source = self.root / "source.html"
        image = self.root / "original.png"
        image.write_bytes(png(40, 60))
        self.source.write_text(
            '<html><head><link type="image/x-cover" href="original.png"/></head><body><p>Text</p></body></html>'
        )
        self.assertEqual(self.convert("auto").cover.data, image.read_bytes())
        self.assertNotEqual(self.convert("garnet").cover.data, image.read_bytes())
        self.assertEqual(
            self.convert("night", cover_path=image).cover.data, image.read_bytes()
        )

    def test_preview(self):
        result = preview_sample(
            ConversionSource(self.source),
            ConversionOptions(cover_style="linen"),
            1,
            OperationToken(),
            "en",
        )
        self.assertEqual(result["rasters"][result["cover"]][:2], (264, 396))
        self.assertEqual(list(self.root.iterdir()), [self.source])
