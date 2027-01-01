"""Read-only sample conversion through the actual isolated worker."""

from pathlib import Path
from shutil import which
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from malferma_libro.converter_batch import ConversionSource, source_options
from malferma_libro.converter_preview import preview_markup, preview_sample
from malferma_libro.epub_converter import (
    ConversionError,
    ConversionOptions,
    convert_epub,
)
from malferma_libro.tasks import OperationToken, TaskCancelled
from test_converter_multipage import page
from test_converter_quality import line, make_pdf
from test_formats import png


class PreviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source.pdf"

    def preview(self, start=1, **kw):
        return preview_sample(
            ConversionSource(self.source),
            ConversionOptions(**kw),
            start,
            OperationToken(),
            "en",
        )

    def test_full_review_uses_original_page_numbers_and_cached_result(self):
        from malferma_libro.converter_preview_index import PreviewSession

        make_pdf(self.source, [line(55, 650, f"Source {i}.") if i != 5 else ""
                               for i in range(1, 8)])
        session = PreviewSession()
        self.addCleanup(session.close)
        source = ConversionSource(self.source)
        opts = ConversionOptions(first_page=2, last_page=6)
        first = preview_sample(source, opts, 2, OperationToken(), "en", session=session)
        self.assertIn(5, first["issues"])
        self.assertEqual(first["limit"], 6)
        self.assertIn("links", first["quality"])
        self.source.unlink()
        with patch("malferma_libro.converter_preview_index.run_converter", side_effect=AssertionError):
            last = preview_sample(source, opts, 5, OperationToken(), "en", session=session)
        self.assertEqual([p["number"] for p in last["original"]], [5, 6])
        self.assertIn("Source 6.", last["chapters"][-1]["text"])
        self.assertTrue(last["chapters"][0]["images"])
        self.assertEqual(last["contents"], [])
        session.close()
        self.assertFalse(session.snapshot.exists())

    def test_full_preview_honours_edited_toc_paragraph_and_checks_notes(self):
        from malferma_libro.converter_preview_index import PreviewSession
        from malferma_libro.converter_toc import inspect_contents

        path = self.root / "example.txt"
        path.write_text("Первый абзац.\n\nВторой абзац.\n\nПоследняя строка.")
        opts = ConversionOptions()
        data = inspect_contents(ConversionSource(path), opts, OperationToken(), "en")
        target = next(i for i, t in enumerate(data["labels"]) if "Второй" in t)
        source = ConversionSource(path, toc=dict(signature=data["signature"],
                                  rows=[["Начало", 0, 0], ["Финал", target, 1]]))
        session = PreviewSession()
        self.addCleanup(session.close)
        result = preview_sample(source, opts, 1, OperationToken(), "en", session=session)
        title, page, chapter, offset = result["contents"][1]
        self.assertEqual(title, "Финал")
        result = preview_sample(source, opts, page, OperationToken(), "en",
                                session=session, target=(chapter, offset))
        self.assertTrue(result["chapters"][0]["text"].startswith("Второй абзац."))
        self.assertEqual(result["quality"]["notes"], 0)

    def test_full_review_marks_only_suspect_character_and_escapes_text(self):
        from malferma_libro.converter_preview_index import PreviewSession

        path = self.root / "example.txt"
        path.write_text("Some words <b> & more. " * 480 + "Damaged: \ufffd.")
        session = PreviewSession()
        self.addCleanup(session.close)
        source = ConversionSource(path)
        opts = ConversionOptions()
        result = preview_sample(source, opts, 1, OperationToken(), "en", session=session)
        self.assertGreater(result["issues"][0], 3)
        last = preview_sample(source, opts, result["issues"][0], OperationToken(), "en", session=session)
        chapter = last["chapters"][0]
        markup = preview_markup(chapter, 0, len(chapter["text"]))
        self.assertIn(">\ufffd</span>", markup)
        self.assertIn("&lt;b&gt;", markup)

    def test_full_preview_resolves_companion_image_next_to_html(self):
        from malferma_libro.converter_preview_index import PreviewSession

        session = PreviewSession()
        self.addCleanup(session.close)
        path = self.root / "example.html"
        (self.root / "photo.png").write_bytes(png(32, 48))
        path.write_text('<html><body><p>Example.</p><img src="photo.png"/></body></html>')
        result = preview_sample(ConversionSource(path), ConversionOptions(), 1,
                                OperationToken(), "en", session=session)
        self.assertEqual(result["quality"]["images"], 1)
        self.assertTrue(any(c["images"] for c in result["chapters"]))

    def test_selected_three_pages_match_real_epub_and_leave_no_files(self):
        make_pdf(
            self.source, [line(55, 650, f"Original passage {i}.") for i in range(1, 9)]
        )
        before = self.source.read_bytes()
        with patch(
            "malferma_libro.converter_preview.TemporaryDirectory",
            side_effect=lambda **kw: tempfile.TemporaryDirectory(dir=self.root, **kw),
        ):
            preview = self.preview(3, first_page=2, last_page=7)
        self.assertEqual(preview["limit"], 7)
        self.assertEqual([x["number"] for x in preview["original"]], [3, 4, 5])
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.assertEqual(before, self.source.read_bytes())
        normal = convert_epub(
            self.source,
            self.root / "control.epub",
            ConversionOptions(first_page=3, last_page=5),
        )
        self.assertEqual(
            [ch["text"] for ch in preview["chapters"]],
            [ch.text for ch in normal.chapters],
        )
        for w, h, data in preview["rasters"]:
            self.assertEqual(len(data), w * h * 4)
            self.assertLessEqual(w, 1000)
            self.assertLessEqual(h, 1400)

    def test_text_mode_ignores_blank_pages_outside_sample(self):
        make_pdf(self.source, ["", line(55, 650, "Visible."), ""])
        preview = self.preview(2, first_page=2, last_page=2, document_mode="text")
        self.assertEqual(preview["chapters"][0]["text"], "Visible.")
        self.assertEqual(preview["last"], 2)
        with self.assertRaises(ConversionError):
            self.preview(1, first_page=2, last_page=2)

    def test_caption_and_clickable_multipage_note(self):
        make_pdf(
            self.source,
            [
                line(55, 755, "Before")
                + "q 160 0 0 140 55 570 cm /Im1 Do Q\n"
                + line(55, 550, "Fig. 1. West", 10)
                + line(55, 510, "Text after."),
                page("See [7].", "[7] See also the note"),
                page("Body.", "on the next page."),
            ],
            with_image=True,
        )
        preview = self.preview()
        figure, body = preview["chapters"]
        offset, key = figure["images"][0]
        self.assertEqual(preview["rasters"][key][:2], (64, 64))
        self.assertIn(
            "<i>Fig. 1. West</i>", preview_markup(figure, offset, len(figure["text"]))
        )
        self.assertEqual(body["notes"], [[4, 7, "See also the note on the next page."]])
        self.assertIn(
            '<a href="note-0">[7]</a>', preview_markup(body, 0, len(body["text"]))
        )

    def test_only_local_note_markup_is_active(self):
        ch = {
            "text": '[2] <a href="https://example.com">link</a> &',
            "captions": [[0, 3]],
            "notes": [[0, 3, "Note"]],
        }
        markup = preview_markup(ch, 0, len(ch["text"]))
        self.assertEqual(markup.count("<a "), 1)
        self.assertIn('<a href="note-0"><i>[2]</i></a>', markup)
        self.assertIn("&lt;a href=", markup)
        self.assertIn("&amp;", markup)

    def test_cbz_image_mode_respects_end_of_selection(self):
        self.source = self.root / "comic.cbz"
        with ZipFile(self.source, "w") as archive:
            for i in range(6):
                archive.writestr(f"{i}.png", png(85 + i, 110))
        result = self.preview(4, document_mode="images", first_page=2, last_page=5)
        self.assertEqual([p["number"] for p in result["original"]], [4, 5])
        self.assertEqual([ch["text"] for ch in result["chapters"]], ["", ""])
        self.assertEqual([w for w, h, data in result["rasters"]], [88, 89, 88, 89])

    def test_txt_reflow_identity_and_selection(self):
        self.source = self.root / "sample.txt"
        text = "Произве-\nдение. Произведение."
        self.source.write_text(
            text + "\n\n" + "Длинный текст. " * 2000 + "Последняя строка."
        )
        preview = self.preview()
        self.assertIn(text, preview["original"][0]["text"])
        self.assertIn("Произведение. Произведение.", preview["chapters"][0]["text"])
        self.assertNotIn("Последняя строка.", preview["chapters"][0]["text"])
        last = self.preview(preview["limit"])
        self.assertIn("Последняя строка.", last["chapters"][0]["text"])
        self.assertIn(text, self.preview(reflow=False)["chapters"][0]["text"])

    def test_mixed_queue_settings(self):
        source = ConversionSource(self.root / "sample.txt", "Title", "Author")
        options = ConversionOptions(
            first_page=7,
            last_page=8,
            ocr_language="rus",
            title="Override",
            cover_path="cover.png",
        )
        local = source_options(source, options, single=False)
        self.assertEqual(
            (local.title, local.author, local.cover_path), ("Title", "Author", "")
        )
        self.assertEqual(
            (local.first_page, local.last_page, local.ocr_language), (1, None, "")
        )
        self.assertEqual(source_options(source, options, single=True).title, "Override")
        self.assertEqual(options.first_page, 7)

    def test_cancel_before_launch_and_reject_invalid_range(self):
        make_pdf(self.source, [line(55, 710, "Original")])
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            preview_sample(
                ConversionSource(self.source), ConversionOptions(), 1, token, "en"
            )
        with self.assertRaises(ConversionError):
            self.preview(2)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_oversized_pixels_rejected(self):
        with patch(
            "malferma_libro.converter_preview.run_converter",
            return_value={"rasters": [[1001, 501, 4004]]},
        ):
            with self.assertRaises(ConversionError):
                self.preview()

    @unittest.skipUnless(
        all(which(name) for name in ("c44", "djvused", "djvutxt", "ddjvu")),
        "DjVuLibre tools required",
    )
    def test_real_djvu_sample(self):
        self.source = self.root / "sample.djvu"
        (self.root / "scan.ppm").write_bytes(
            b"P6\n300 400\n255\n" + bytes(300 * 400 * 3)
        )
        (self.root / "text.txt").write_text(
            '(page 0 0 300 400 (line 10 200 290 240 "A sample sentence."))\n'
        )
        subprocess.run(
            ["c44", "scan.ppm", "sample.djvu"], cwd=self.root, check=True, timeout=15
        )
        subprocess.run(
            ["djvused", "-s", "-e", "select 1; set-txt text.txt", "sample.djvu"],
            cwd=self.root,
            check=True,
            timeout=15,
        )
        result = self.preview()
        self.assertEqual(result["rasters"][0][:2], (300, 400))
        self.assertEqual(result["chapters"][0]["text"], "A sample sentence.")
