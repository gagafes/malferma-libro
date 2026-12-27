"""DjVu links: parsed, clipped and resolved without executing the annotations."""

from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
import unittest

from malferma_libro.djvu import DjvuDocument
from malferma_libro.djvu_links import parse_links


class DjvuLinkTests(unittest.TestCase):
    def test_bounds_and_relative_page_references(self):
        data = (b'(metadata (description "(maparea badly escaped)"))\n'
                b'(maparea (url "#+1" "_blank") "label (with parentheses)" (rect -2 5 7 20))\n'
                b'(maparea "#-2" "out of range" (rect 0 0 5 7))\n'
                b'(maparea "file:///tmp/other.djvu" "ignored" (rect 0 0 5 7))\n'
                b'(maparea "#named" "ignores empty area" (rect 1 1 0 4))\n')
        link, = parse_links(data, 0, 3, (20, 40), lambda _: 2)
        self.assertEqual((link.page, link.x1, link.y1, link.x2, link.y2), (1, 0, .375, .25, .875))

    def test_oval_and_polygon_do_not_activate_outside_the_shape(self):
        from malferma_libro.document_links import link_at_point

        regions = parse_links(b'(maparea "#2" "" (oval 0 0 40 40))'
                              b'(maparea "#3" "" (poly 50 0 90 0 90 40))',
                              0, 3, (100, 100), lambda _: None)
        bounds = (0, 0, 100, 100)
        self.assertEqual(link_at_point(regions, 20, 80, bounds, 0).page, 1)
        self.assertEqual(link_at_point(regions, 85, 80, bounds, 0).page, 2)
        self.assertIsNone(link_at_point(regions, 1, 61, bounds, 0))
        self.assertIsNone(link_at_point(regions, 51, 61, bounds, 0))

    @unittest.skipUnless(all(which(name) for name in ("c44", "djvm", "djvused")), "DjVuLibre tools required")
    def test_merged_links_in_real_two_page_document(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "page.ppm").write_bytes(b"P6\n80 100\n255\n" + bytes(80 * 100 * 3))

            def run(*args):
                subprocess.run(args, cwd=root, check=True, timeout=15, capture_output=True)

            run("c44", "page.ppm", "front.djvu")
            run("c44", "page.ppm", "last.djvu")
            run("djvm", "-c", "both.djvu", "front.djvu", "last.djvu")
            (root / "shared.ant").write_text(
                '(maparea "https://example.org/" "Shared" (rect 0 0 8 10) (none))\n', encoding="ascii")
            (root / "first.ant").write_text(
                '(maparea "#last.djvu" "Second" (rect 8 20 24 30) (none))\n'
                '(maparea "#2" "Second by number" (rect 40 20 8 30) (none))\n', encoding="ascii")
            run("djvused", "-s", "-e", "create-shared-ant; set-ant shared.ant; select 1; set-ant first.ant",
                "both.djvu")
            book = DjvuDocument(root / "both.djvu")
            links = book.page_links(0)
            self.assertEqual([link.url for link in links if link.url], ["https://example.org/"])
            self.assertEqual([link.page for link in links if link.page is not None], [1, 1])
            named = next(link for link in links if link.x1 == .1)
            self.assertEqual((named.x2, named.y1, named.y2), (.4, .5, .8))
            self.assertEqual([link.url for link in book.page_links(1)], ["https://example.org/"])
            run("djvused", "-s", "-e", 'select 1; set-rotation 1; set-page-title "First plate"', "both.djvu")
            rotated = DjvuDocument(root / "both.djvu")
            self.assertEqual(rotated.page_size(0), (100, 80))
            rotated.prepare_page(1)
            self.assertEqual(rotated.screen_rgb(0)[:2], (100, 80))
            named = next(link for link in rotated.page_links(0) if link.x1 == .08)
            self.assertEqual((named.page, named.x2, named.y1, named.y2), (1, .32, .375, .75))

    @unittest.skipUnless(all(which(name) for name in ("c44", "ddjvu", "djvused")), "DjVuLibre tools required")
    def test_native_rgb_stream_text_and_worker_recovery(self):
        from unittest.mock import patch
        from malferma_libro.djvu import DjvuError, _ppm_rgb
        from malferma_libro.native_process import native_process_cancellation
        from malferma_libro.tasks import OperationToken, TaskCancelled

        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "layer.djvu"
            (root / "page.ppm").write_bytes(b"P6\n80 120\n255\n" + b"\xff\0\0"*4800 + b"\0\0\xff"*4800)
            (root / "layer").write_text('(page 0 0 80 120 (word 5 5 50 15 "Книга"))', encoding="utf-8")
            (root / "meta").write_text('Title "Example"\nAuthor "Writer"\n')
            for cmd in (["c44", "page.ppm", "layer.djvu"],
                        ["djvused", "-s", "-e", "select 1; set-meta meta; set-txt layer", "layer.djvu"],
                        ["ddjvu", "-format=ppm", "-size=80x120", "layer.djvu", "reference.ppm"]):
                subprocess.run(cmd, check=True, timeout=15, cwd=root, capture_output=True)
            with patch("malferma_libro.djvu._run", side_effect=AssertionError("unexpected CLI")):
                document = DjvuDocument(path)
                self.assertEqual((document.title, document.author), ("Example", "Writer"))
                document.prepare_page(0)
                managed = document.with_path(path)
                process = document._session.process
                self.assertEqual(managed.page_text(0), "Книга")
                self.assertEqual(managed.screen_rgb(0), _ppm_rgb((root/"reference.ppm").read_bytes()))
                self.assertEqual(managed.screen_rgb(0, fit_width=40)[:2], (40, 60))
                self.assertIs(managed._session.process, process)
                process.kill()
                process.wait(timeout=5)
                with self.assertRaises(DjvuError):
                    managed.screen_rgb(0, fit_width=60)
                self.assertEqual(managed.screen_rgb(0, fit_width=60)[:2], (60, 90))
                token = OperationToken()
                with native_process_cancellation(token):
                    token.cancel()
                    with self.assertRaises(TaskCancelled):
                        managed.screen_rgb(0, fit_width=70)
                self.assertEqual(managed.screen_rgb(0, fit_width=70)[:2], (70, 105))
