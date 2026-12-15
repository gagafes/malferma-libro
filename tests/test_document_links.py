"""Fixed-layout link geometry and real Poppler annotations."""

from pathlib import Path
import tempfile
import unittest


def linked_pdf(path, *, source_rotation=0):
    """Three native PDF pages; cropped sources, named and direct targets."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Names << /Dests << /Names [(chapter) [5 0 R /XYZ 15 160 null]] >> >> >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 220 450] /CropBox [10 20 210 420] /Annots [6 0 R 7 0 R 8 0 R] /Rotate "
        + str(source_rotation).encode() + b" >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 400] /Annots [9 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 400] >>",
        b"<< /Type /Annot /Subtype /Link /Rect [30 340 90 380] /A << /S /GoTo /D (chapter) >> >>",
        b"<< /Type /Annot /Subtype /Link /Rect [90 240 190 270] /A << /S /URI /URI (https://example.org/ref) >> >>",
        b"<< /Type /Annot /Subtype /Link /Rect [30 100 90 130] /A << /S /URI /URI (file:///unopened.pdf) >> >>",
        b"<< /Type /Annot /Subtype /Link /Rect [20 340 80 360] /Dest [5 0 R /XYZ 30 180 null] >>",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, item in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + item + b"\nendobj\n")
    tail = len(data)
    data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    data.extend(b"".join(f"{p:010d} 00000 n \n".encode() for p in offsets))
    data.extend(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{tail}\n%%EOF\n".encode())
    path.write_bytes(data)
    return path


class PdfLinkTests(unittest.TestCase):
    def test_native_named_direct_and_web_links_use_crop_coordinates(self):
        import shutil
        from malferma_libro.pdf import PdfDocument

        if shutil.which("pdfinfo") is None:
            self.skipTest("poppler-utils is not installed")
        try:
            import gi
            gi.require_version("Poppler", "0.18")
        except (ImportError, ValueError):
            self.skipTest("Poppler GLib typelib is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = linked_pdf(Path(tmp) / "links.pdf")
            doc = PdfDocument(path)
            links = doc.page_links(0)
            self.assertEqual(len(links), 2)
            internal = next(link for link in links if link.page is not None)
            self.assertEqual((internal.page, internal.left, internal.top), (2, 0.075, 0.6))
            for actual, expected in zip((internal.x1, internal.y1, internal.x2, internal.y2),
                                        (0.1, 0.1, 0.4, 0.2)):
                self.assertAlmostEqual(actual, expected)
            self.assertEqual(next(link.url for link in links if link.url), "https://example.org/ref")
            direct, = doc.page_links(1)
            self.assertEqual((direct.page, direct.left, direct.top), (2, 0.15, 0.55))
            self.assertEqual(doc.page_links(2), ())
            rotated = PdfDocument(linked_pdf(Path(tmp) / "rotated.pdf", source_rotation=90))
            rotated_link = next(link for link in rotated.page_links(0) if link.page is not None)
            for actual, expected in zip((rotated_link.x1, rotated_link.y1, rotated_link.x2, rotated_link.y2),
                                        (0.8, 0.1, 0.9, 0.4)):
                self.assertAlmostEqual(actual, expected)

    def test_hit_respects_rotation_and_letterbox(self):
        from malferma_libro.document_links import DocumentLink, link_at_point

        link = DocumentLink(.1, .2, .3, .4, page=2)
        for degrees, point in [(0, (.2, .3)), (90, (.7, .2)),
                               (180, (.8, .7)), (270, (.3, .8))]:
            x, y = point
            self.assertEqual(link_at_point([link], x * 200 + 50, y * 200,
                                           (50, 0, 200, 200), degrees), link)
        self.assertIsNone(link_at_point([link], 40, 50, (50, 0, 200, 200), 0))
