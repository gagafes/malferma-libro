"""Round-trip checks for automatic EPUB image selection."""

import random
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib

from malferma_libro.converter_images import optimize_png
from malferma_libro.epub_converter import ConversionOptions, convert_epub
from malferma_libro.illustrations import decode_illustration, validate_illustration
from malferma_libro.tasks import TaskCancelled


def raster(raw, width, height, alpha=False, kind="png"):
    pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(raw),
        GdkPixbuf.Colorspace.RGB,
        alpha,
        8,
        width,
        height,
        width * (4 if alpha else 3),
    )
    ok, data = pixbuf.save_to_bufferv(kind, [], [])
    assert ok
    return validate_illustration(bytes(data))


class ConverterImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Continuous colour with fine luminance grain, no external fixtures.
        rng = random.Random(7)
        raw = bytearray()
        for y in range(300):
            for x in range(400):
                noise = rng.randint(-7, 7)
                raw.extend((20 + x // 2 + noise, 50 + y // 2 + noise, 130 + noise))
        cls.raw = bytes(raw)
        cls.photo = raster(cls.raw, 400, 300)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "book.epub"

    def comic(self, image, **options):
        comic = self.root / "pages.cbz"
        with ZipFile(comic, "w") as archive:
            archive.writestr("001." + image.kind, image.data)
        return convert_epub(
            comic, self.output, ConversionOptions(document_mode="images", **options)
        )

    def test_repeated_html_photo_saved_once_with_bounded_error(self):
        original = self.root / "photo.png"
        original.write_bytes(self.photo.data)
        source = self.root / "article.html"
        source.write_text(
            '<p>Start</p><img src="photo.png"><p>Again</p><img src="photo.png">'
        )
        book = convert_epub(source, self.output)
        self.assertEqual(original.read_bytes(), self.photo.data)
        images = book.chapters[0].images
        self.assertEqual(len(images), 2)
        photo = images[0].image
        self.assertEqual(photo, images[1].image)
        self.assertEqual((photo.kind, photo.width, photo.height), ("jpeg", 400, 300))
        with ZipFile(self.output) as epub:
            entries = [
                e for e in epub.infolist() if e.filename.startswith("EPUB/image-")
            ]
            self.assertEqual(len(entries), 1)
            self.assertLess(
                entries[0].compress_size, 0.85 * len(zlib.compress(self.photo.data))
            )
            self.assertIn(b"image/jpeg", epub.read("EPUB/package.opf"))
        pixels = decode_illustration(photo, 400, 300).get_pixels()
        error = sum((x - y) ** 2 for x, y in zip(pixels, self.raw, strict=True))
        self.assertLess(error / len(pixels), 25)

    def test_native_jpeg_can_still_fit_the_book_limit(self):
        jpeg = raster(self.raw, 400, 300, kind="jpeg")
        with patch("malferma_libro.epub_converter.MAX_TOTAL_IMAGE_BYTES", len(jpeg.data) - 1):
            book = self.comic(jpeg, jpeg_quality=50)
        image = book.chapters[0].images[0].image
        self.assertLess(len(image.data), len(jpeg.data))
        self.assertEqual((image.width, image.height), (400, 300))
        self.assertEqual(book.cover.data, image.data)

    def test_native_jpeg_is_shared_by_cover_and_page(self):
        jpeg = raster(self.raw, 400, 300, kind="jpeg")
        book = self.comic(jpeg)
        self.assertEqual(book.cover.data, jpeg.data)
        self.assertEqual(book.chapters[0].images[0].image, jpeg)
        with ZipFile(self.output) as epub:
            self.assertEqual(sum(name.endswith(".jpg") for name in epub.namelist()), 1)
            self.assertFalse(any(name.endswith(".png") for name in epub.namelist()))

    def test_transparent_comic_keeps_alpha_even_after_resizing(self):
        data = bytearray(random.Random(1).randbytes(800 * 400 * 4))
        data[3::4] = bytes([123]) * (800 * 400)
        image = raster(bytes(data), 800, 400, alpha=True)
        self.assertIs(optimize_png(image), image)
        page = self.comic(image, image_width=600).chapters[0].images[0].image
        self.assertEqual((page.kind, page.width, page.height), ("png", 600, 300))
        self.assertTrue(decode_illustration(page, 600, 300).get_has_alpha())

    def test_small_palette_illustration_remains_lossless(self):
        rng = random.Random(2)
        raw = b"".join(bytes((v, 0, 0)) for v in rng.randbytes(400 * 300))
        diagram = raster(raw, 400, 300)
        self.assertGreater(len(diagram.data), 65536)
        self.assertEqual(self.comic(diagram).chapters[0].images[0].image, diagram)

    def test_excessive_colour_error_keeps_source(self):
        # Gradual colours with strong chroma variation harmful to subsampling.
        rng = random.Random(3)
        colour = raster(bytes(80 + rng.randrange(96) for _ in self.raw), 400, 300)
        self.assertIs(optimize_png(colour), colour)

    def test_optional_encoder_failure_and_cancellation(self):
        with patch("malferma_libro.converter_images.encode_jpeg", return_value=None):
            self.assertIs(optimize_png(self.photo), self.photo)
        with self.assertRaises(TaskCancelled):
            optimize_png(self.photo, cancel=lambda: True)

    def test_isolated_pdf_extractor_optimizes_embedded_photo(self):
        import cairo
        from io import BytesIO

        source = self.root / "example.pdf"
        with cairo.PDFSurface(str(source), 600, 800) as surface:
            ctx = cairo.Context(surface)
            ctx.set_font_size(16)
            ctx.move_to(50, 50)
            ctx.show_text("Before the photograph.")
            photo = cairo.ImageSurface.create_from_png(BytesIO(self.photo.data))
            ctx.set_source_surface(photo, 50, 100)
            ctx.paint()
            ctx.set_source_rgb(0, 0, 0)
            ctx.move_to(50, 450)
            ctx.show_text("After the photograph.")
            ctx.show_page()
        book = convert_epub(source, self.output)
        chapter = book.chapters[0]
        self.assertIn("Before the photograph.", chapter.text)
        self.assertIn("After the photograph.", chapter.text)
        self.assertEqual(len(chapter.images), 1)
        image = chapter.images[0].image
        self.assertEqual((image.kind, image.width, image.height), ("jpeg", 400, 300))

    def test_automatic_jpeg_budget_and_size_bounds(self):
        from malferma_libro.converter_images import fit_page
        from malferma_libro.epub_converter import ConversionError

        jpeg = raster(self.raw, 400, 300, kind="jpeg")
        self.assertIs(fit_page(jpeg, len(jpeg.data), 90, None), jpeg)
        smaller = fit_page(jpeg, 100, 90, None)
        self.assertLess(len(smaller.data), len(jpeg.data))
        self.assertEqual((smaller.width, smaller.height), (400, 300))
        for value in (True, -1, 33):
            with self.assertRaises(ConversionError):
                ConversionOptions(target_mib=value)

    def test_comic_in_auto_mode_does_not_expect_a_text_layer(self):
        comic = self.root / "pages.cbz"
        with ZipFile(comic, "w") as archive:
            archive.writestr("001.png", self.photo.data)
        book = convert_epub(comic, self.output)
        self.assertEqual(book.conversion_report["review"], [])
