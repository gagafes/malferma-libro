"""Recovery boundaries for the local EPUB batch converter."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.converter_resume import (
    QueueJournal,
    QueueWriteError,
    clear_saved_queue,
    load_saved_queue,
)
from malferma_libro.epub_converter import ConversionOptions
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken, TaskCancelled


class ConversionRecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.library = Library(self.root / "library")
        self.sources = []
        for i in range(3):
            path = self.root / f"Текст {i}.txt"
            path.write_text(f"Unique content {i}.")
            self.sources.append(
                ConversionSource(path, f"Книга {i}", "Автор", path.name)
            )
        self.path = self.library.root / "conversion-queue.json"

    def restart(self):
        self.library = Library(self.library.root)
        return load_saved_queue(self.library)

    def test_book_settings_survive_recovery_and_retry(self):
        from dataclasses import replace

        from malferma_libro.converter_batch import source_options

        shared = ConversionOptions(cover_style="linen")
        local = ConversionOptions(title="Custom", author="Writer", cover_style="night", reflow=False)
        sources = [self.sources[0], replace(self.sources[1], overrides=local)]
        journal = QueueJournal(self.library, sources, shared)
        saved = self.restart()
        self.assertEqual(source_options(saved.sources[0], saved.options, single=False).title, "Книга 0")
        self.assertEqual(source_options(saved.sources[1], saved.options, single=False), local)
        journal.exported(0)
        remaining = self.restart()
        self.assertEqual(source_options(remaining.sources[0], remaining.options, single=True), local)
        result = convert_into_library(self.library, remaining.sources, remaining.options)
        self.assertEqual(result.failures, [])
        self.assertEqual(result.imported[0]["title"], "Custom")
        self.assertEqual(result.imported[0]["author"], "Writer")

    def test_corrupt_book_settings_are_rejected(self):
        QueueJournal(self.library, self.sources, ConversionOptions())
        data = json.loads(self.path.read_text())
        data["sources"][0]["overrides"] = dict(data["options"], cover_path="relative.png")
        self.path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.restart()

    def test_folder_export_preserves_originals_and_existing_names(self):
        from malferma_libro.books import load_book

        existing = self.root / "Книга 0.epub"
        existing.write_bytes(b"untouched")
        with patch.object(self.library, "import_verified_epub", side_effect=AssertionError):
            result = convert_into_library(self.library, self.sources[:1] * 2, folder=self.root)
        self.assertEqual(result.failures, [])
        self.assertEqual(self.library.books, [])
        self.assertEqual(existing.read_bytes(), b"untouched")
        self.assertEqual([p.name for p in result.exported], ["Книга 0 (2).epub", "Книга 0 (3).epub"])
        self.assertIn("Unique content 0", load_book(result.exported[0]).chapters[0].text)
        self.assertEqual(self.sources[0].path.read_text(), "Unique content 0.")
        self.assertFalse(self.path.exists())

    def test_folder_collision_during_publication_keeps_both_files(self):
        from malferma_libro.books import load_book

        folder = self.root / "Мои книги"
        folder.mkdir()
        original = QueueJournal.before_export
        existing = folder / "Книга 0.epub"

        def competing_writer(journal, index, staged, destination):
            original(journal, index, staged, destination)
            if destination == existing:
                destination.write_bytes(b"other writer")

        with patch.object(QueueJournal, "before_export", competing_writer):
            result = convert_into_library(self.library, self.sources[:1], folder=folder)
        saved = folder / "Книга 0 (2).epub"
        self.assertEqual(result.exported, [saved])
        self.assertEqual(existing.read_bytes(), b"other writer")
        self.assertIn("Unique content 0", load_book(saved).chapters[0].text)
        self.assertCountEqual(folder.iterdir(), [existing, saved])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.library.books, [])

    def test_cancel_staged_export_resumes_in_original_folder(self):
        folder = self.root / "Экспорт"
        folder.mkdir()
        token = OperationToken()
        original = QueueJournal.before_export

        def cancel_staged(journal, index, staged, destination):
            original(journal, index, staged, destination)
            token.cancel()

        with (
            patch.object(QueueJournal, "before_export", cancel_staged),
            self.assertRaises(TaskCancelled),
        ):
            convert_into_library(self.library, self.sources[:1], folder=folder, cancel=token)
        self.assertEqual(list(folder.iterdir()), [])
        saved = self.restart()
        self.assertEqual(saved.folder, folder)
        self.assertEqual(saved.sources, self.sources[:1])
        result = convert_into_library(self.library, saved.sources, saved.options, folder=saved.folder)
        self.assertEqual(result.exported, [folder / "Книга 0.epub"])
        self.assertEqual(list(folder.iterdir()), result.exported)
        self.assertEqual(self.library.books, [])
        self.assertFalse(self.path.exists())

    def test_folder_resume_does_not_import_or_repeat(self):
        token = OperationToken()
        token.add_progress_callback(lambda done, total: token.cancel() if done >= 1 else None)
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.library, self.sources, folder=self.root, cancel=token)
        saved = self.restart()
        self.assertEqual(saved.folder, self.root)
        self.assertEqual(saved.sources, self.sources[1:])
        result = convert_into_library(self.library, saved.sources, saved.options, folder=saved.folder)
        self.assertEqual(result.failures, [])
        self.assertEqual(len(list(self.root.glob("*.epub"))), 3)
        self.assertEqual(self.library.books, [])

    def test_missing_folder_never_falls_back_to_import(self):
        folder = self.root / "missing"
        result = convert_into_library(self.library, self.sources[:1], folder=folder)
        self.assertEqual(result.failed_sources, self.sources[:1])
        self.assertFalse(result.exported)
        folder.mkdir()
        retry = convert_into_library(self.library, result.failed_sources, folder=folder)
        self.assertEqual(len(retry.with_previous(result).exported), 1)
        self.assertEqual(self.library.books, [])

    def test_cancel_reopen_and_resume_only_unfinished_books(self):
        token = OperationToken()
        token.add_progress_callback(
            lambda done, total: token.cancel() if done >= 1 else None
        )
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.library, self.sources, cancel=token)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(b"Unique content", self.path.read_bytes())
        saved = self.restart()
        self.assertEqual(saved.sources, self.sources[1:])
        self.assertEqual(len(self.library.books), 1)
        self.sources[0].path.unlink()
        result = convert_into_library(self.library, saved.sources, saved.options)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.imported), 2)
        self.assertEqual(result.duplicates, 0)
        self.assertEqual(len(self.library.books), 3)
        self.assertIsNone(self.restart())
        self.assertFalse(self.path.exists())

    def test_crash_before_commit_restarts_current_book_with_all_options(self):
        opts = ConversionOptions(
            document_mode="text",
            image_width=1600,
            jpeg_quality=90,
            ocr_language="rus+eng",
            reflow=False,
            remove_margins=False,
            include_images=False,
            first_page=3,
            last_page=7,
            title="Название",
            author="Имя",
            language="ru",
            cover_path=self.root / "Обложка.png",
        )
        source = ConversionSource(self.root / "Книга.pdf")
        with (
            patch(
                "malferma_libro.converter_batch.run_converter",
                return_value={"sha256": "a" * 64},
            ),
            patch.object(self.library, "import_verified_epub", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            convert_into_library(self.library, [source], opts)
        saved = self.restart()
        self.assertEqual(saved.sources, [source])
        self.assertEqual(saved.options, opts)
        self.assertEqual(saved, self.restart())
        clear_saved_queue(self.library)
        self.assertIsNone(self.restart())

    def test_crash_after_commit_does_not_repeat_the_last_book(self):
        original = self.library.import_verified_epub

        def crash(*args, **kwargs):
            original(*args, **kwargs)
            raise SystemExit

        with (
            patch.object(self.library, "import_verified_epub", side_effect=crash),
            self.assertRaises(SystemExit),
        ):
            convert_into_library(self.library, self.sources[:1])
        self.assertIsNone(self.restart())
        self.assertEqual(len(self.library.books), 1)
        self.assertFalse(self.path.exists())

    def test_interruption_keeps_previous_failure_and_current_source(self):
        self.sources[0].path.unlink()
        token = OperationToken()
        token.add_progress_callback(
            lambda done, total: token.cancel() if done >= 2 else None
        )
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.library, self.sources, cancel=token)
        saved = self.restart()
        self.assertEqual(saved.sources, [self.sources[0], self.sources[2]])
        self.assertEqual(len(self.library.books), 1)
        result = convert_into_library(self.library, saved.sources, saved.options)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(len(result.imported), 1)
        self.assertFalse(self.path.exists())

    def test_missing_managed_file_is_not_treated_as_complete(self):
        token = OperationToken()
        token.add_progress_callback(
            lambda done, total: token.cancel() if done >= 1 else None
        )
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.library, self.sources, cancel=token)
        Path(self.library.books[0]["path"]).unlink()
        self.assertEqual(self.restart().sources, self.sources)

    def test_damage_is_reported_without_reading_sources_or_deleting_data(self):
        QueueJournal(self.library, self.sources, ConversionOptions())
        data = json.loads(self.path.read_bytes())
        for raw in (
            b"{",
            b"[]",
            b'{"version":2}',
            json.dumps(dict(data, importing=[10, "z"])).encode(),
            json.dumps(dict(data, sources=[{"path": "relative.pdf"}])).encode(),
            json.dumps(
                dict(data, options=dict(data["options"], jpeg_quality=500))
            ).encode(),
        ):
            with self.subTest(raw=raw[:15]):
                self.path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    self.restart()
                self.assertEqual(self.path.read_bytes(), raw)
        clear_saved_queue(self.library)
        self.assertTrue(all(source.path.is_file() for source in self.sources))

    def test_storage_error_stops_before_publication(self):
        from malferma_libro.storage import _atomic_write

        def write(path, data):
            if path.exists():
                raise OSError("full")
            _atomic_write(path, data)

        with (
            patch("malferma_libro.converter_resume._atomic_write", side_effect=write),
            self.assertRaises(QueueWriteError),
        ):
            convert_into_library(self.library, self.sources)
        self.assertEqual(self.restart().sources, self.sources)
        self.assertFalse(self.library.books)

    def test_large_queue_preserves_order_and_can_be_discarded(self):
        sources = [ConversionSource(self.root / f"Часть {i}.pdf") for i in range(400)]
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.library, sources, cancel=token)
        self.assertEqual(self.restart().sources, sources)
        clear_saved_queue(self.library)
        self.assertIsNone(self.restart())

    def test_remaining_book_does_not_inherit_single_book_overrides(self):
        token = OperationToken()
        token.add_progress_callback(
            lambda done, total: token.cancel() if done >= 1 else None
        )
        opts = ConversionOptions(
            title="Other book",
            author="Other author",
            cover_path=self.root / "other.png",
        )
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.library, self.sources[:2], opts, cancel=token)
        saved = self.restart()
        self.assertEqual(saved.sources, self.sources[1:2])
        self.assertEqual(saved.options, ConversionOptions())

    def test_target_size_and_older_queues(self):
        QueueJournal(self.library, self.sources, ConversionOptions(target_mib=7))
        self.assertEqual(self.restart().options.target_mib, 7)
        data = json.loads(self.path.read_text())
        del data["options"]["target_mib"]
        self.path.write_text(json.dumps(data))
        self.assertEqual(self.restart().options.target_mib, 0)
