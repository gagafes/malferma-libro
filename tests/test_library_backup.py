import errno
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from malferma_libro.library_backup import export_library, restore_library
from malferma_libro.storage import Library, LibraryError, _CommittedSaveError
from malferma_libro.tasks import OperationToken, TaskCancelled


class LibraryBackupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = Library(self.root / "source")
        self.target = Library(self.root / "target")
        self.archive = self.root / "backup.tar"
        book = self.root / "Novel.txt"
        self.text = "A book worth keeping.\n" * 20
        book.write_text(self.text, encoding="utf-8")
        self.record = self.source.import_book(book)
        self.source.update_reading_progress(self.record["id"], 0, 27, 21)
        self.source.add_bookmark(self.record["id"], 0, 10, "A bookmark", note="Keep this note")
        self.source.mark_opened(self.record["id"])

    def test_roundtrip_into_new_location_preserves_bookmarks_and_progress(self):
        self.target.update_settings({"font_size": 27})
        export_library(self.source, self.archive)
        with tarfile.open(self.archive) as source:
            manifest = source.extractfile("library.json").read()
            self.assertNotIn(str(self.source.root).encode(), manifest)
        self.assertEqual(restore_library(self.target, self.archive), 1)
        fresh = Library(self.target.root)
        record = fresh.last_opened_book()
        self.assertEqual(Path(record["path"]).parent, fresh.books_dir)
        self.assertEqual(Path(record["path"]).read_text(), self.text)
        self.assertEqual((record["chapter"], record["offset"]), (0, 27))
        self.assertEqual(record["bookmarks"][0]["note"], "Keep this note")
        self.assertEqual(fresh.settings["font_size"], 27)

    def test_nonempty_destination_is_unchanged(self):
        export_library(self.source, self.archive)
        existing = self.root / "Existing.txt"
        existing.write_text("Another book.\n")
        record = self.target.import_book(existing)
        before = self.target.path.read_bytes()
        with self.assertRaises(LibraryError):
            restore_library(self.target, self.archive)
        self.assertEqual(self.target.path.read_bytes(), before)
        self.assertEqual(self.target.books[0]["id"], record["id"])

    def rewrite_archive(self, replacement):
        export_library(self.source, self.archive)
        with tarfile.open(self.archive) as source:
            members = [(member.name, source.extractfile(member).read()) for member in source]
        with tarfile.open(self.archive, "w", format=tarfile.USTAR_FORMAT) as destination:
            for name, body in replacement(members):
                header = tarfile.TarInfo(name)
                header.size = len(body)
                destination.addfile(header, io.BytesIO(body))

    def test_corrupt_content_is_rejected_before_publication(self):
        self.rewrite_archive(lambda entries: [entries[0], (entries[1][0], b"Corrupted copy")])
        with self.assertRaises(LibraryError):
            restore_library(self.target, self.archive)
        self.assertFalse(self.target.path.exists())
        self.assertEqual(list(self.target.books_dir.iterdir()), [])

    def test_unexpected_and_unsafe_member_names_are_rejected(self):
        self.rewrite_archive(lambda entries: [entries[0], ("../escaped", entries[1][1])])
        with self.assertRaises(LibraryError):
            restore_library(self.target, self.archive)
        self.assertFalse((self.root / "escaped").exists())
        self.assertEqual(list(self.target.books_dir.iterdir()), [])

    def test_failed_commit_rolls_back_restored_books(self):
        export_library(self.source, self.archive)
        with patch.object(self.target, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                restore_library(self.target, self.archive)
        self.assertEqual(self.target.books, [])
        self.assertEqual(list(self.target.books_dir.iterdir()), [])
        self.assertEqual(restore_library(self.target, self.archive), 1)

    def test_cancellation_and_existing_archive_do_not_lose_data(self):
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            export_library(self.source, self.archive, cancel=token)
        self.assertFalse(self.archive.exists())
        export_library(self.source, self.archive)
        before = self.archive.read_bytes()
        with self.assertRaises(FileExistsError):
            export_library(self.source, self.archive)
        self.assertEqual(self.archive.read_bytes(), before)
        with self.assertRaises(TaskCancelled):
            restore_library(self.target, self.archive, cancel=token)
        self.assertEqual(list(self.target.books_dir.iterdir()), [])

    def test_export_without_hardlink_support_still_never_replaces_existing_archive(self):
        unsupported = OSError(errno.EOPNOTSUPP, "filesystem has no hardlinks")
        with patch("malferma_libro.library_backup.os.link", side_effect=unsupported):
            self.assertEqual(export_library(self.source, self.archive), 1)
            before = self.archive.read_bytes()
            with self.assertRaises(FileExistsError):
                export_library(self.source, self.archive)
            self.assertEqual(self.archive.read_bytes(), before)
        self.assertEqual(restore_library(self.target, self.archive), 1)
        self.assertEqual(list(self.root.glob(".malferma-backup-*")), [])

    def test_existing_unindexed_book_file_blocks_restore(self):
        export_library(self.source, self.archive)
        orphan = self.target.books_dir / Path(self.record["path"]).name
        orphan.write_bytes(b"Unindexed book")
        with self.assertRaises(LibraryError):
            restore_library(self.target, self.archive)
        self.assertEqual(orphan.read_bytes(), b"Unindexed book")

    def test_cancellation_after_copying_does_not_publish(self):
        export_library(self.source, self.archive)
        token = OperationToken()
        token.add_progress_callback(lambda *_progress: token.cancel())
        with self.assertRaises(TaskCancelled):
            restore_library(self.target, self.archive, cancel=token)
        self.assertEqual(list(self.target.books_dir.iterdir()), [])
        self.assertFalse(self.target.path.exists())

    def test_metadata_published_before_io_failure_keeps_book_files(self):
        export_library(self.source, self.archive)
        save = self.target.save

        def late_error():
            save()
            raise _CommittedSaveError(OSError("directory sync failed"))

        with patch.object(self.target, "save", side_effect=late_error):
            with self.assertRaises(_CommittedSaveError):
                restore_library(self.target, self.archive)
        fresh = Library(self.target.root)
        self.assertEqual(Path(fresh.last_opened_book()["path"]).read_text(), self.text)
