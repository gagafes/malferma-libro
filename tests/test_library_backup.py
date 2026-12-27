import errno
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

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
        self.archive = self.root / "backup.zip"
        book = self.root / "Novel.txt"
        self.text = "A book worth keeping.\n" * 20
        book.write_text(self.text, encoding="utf-8")
        self.record = self.source.import_book(book)
        self.source.update_reading_progress(self.record["id"], 0, 27, 21)
        self.source.add_bookmark(self.record["id"], 0, 10, "A bookmark", note="Keep this note")
        self.source.mark_opened(self.record["id"])

    def test_reading_stats_roundtrip(self):
        stats = {"goal": 75, "days": {"2026-12-15": [123, 80, 20]}}
        self.source.save_feature(None, "reading_stats", stats)
        export_library(self.source, self.archive)
        restore_library(self.target, self.archive)
        self.assertEqual(Library(self.target.root).reading_stats, stats)

    def test_roundtrip_into_new_location_preserves_bookmarks_and_progress(self):
        self.target.update_settings({"font_size": 27})
        export_library(self.source, self.archive)
        with zipfile.ZipFile(self.archive) as source:
            manifest = source.read("library.json")
            self.assertTrue(all(info.compress_type == zipfile.ZIP_STORED for info in source.infolist()))
            self.assertNotIn(str(self.source.root).encode(), manifest)
        self.assertEqual(restore_library(self.target, self.archive), 1)
        fresh = Library(self.target.root)
        record = fresh.last_opened_book()
        self.assertEqual(Path(record["path"]).parent, fresh.books_dir)
        self.assertEqual(Path(record["path"]).read_text(), self.text)
        self.assertEqual((record["chapter"], record["offset"]), (0, 27))
        self.assertEqual(record["bookmarks"][0]["note"], "Keep this note")
        self.assertEqual(fresh.settings["font_size"], 27)

    def test_restore_after_deleting_last_book_ignores_stale_rollback_index(self):
        export_library(self.source, self.archive)
        self.source.remove_book(self.record["id"])
        self.assertIn(self.record["id"], self.source.backup_path.read_text())
        self.assertEqual(restore_library(Library(self.source.root), self.archive), 1)
        self.assertEqual(Library(self.source.root).last_opened_book()["offset"], 27)

    def test_explicit_merge_is_idempotent_and_preserves_live_records(self):
        existing = self.target.import_book(self.root / "Novel.txt")
        self.target.update_reading_progress(existing["id"], 0, 7, 5)
        self.target.mark_opened(existing["id"])
        stats = {"goal": 45, "days": {"2026-03-15": [25, 30, 2]}}
        self.target.save_feature(None, "reading_stats", stats)
        self.target.save_feature(None, "shelves", [{"name": "Local", "rules": {}}])
        self.source.save_feature(None, "shelves", [{"name": "Archive", "rules": {}}])
        other = self.root / "New.txt"
        other.write_text("Another title")
        book = self.source.import_book(other)
        self.source.add_bookmark(book["id"], 0, 3, "Marker")
        export_library(self.source, self.archive)
        self.assertEqual(restore_library(self.target, self.archive, merge=True), 1)
        self.assertIs(self.target.find(existing["id"]), existing)
        self.assertEqual(restore_library(self.target, self.archive, merge=True), 0)
        fresh = Library(self.target.root)
        self.assertEqual(len(fresh.books), 2)
        self.assertEqual(fresh.reading_stats, stats)
        self.assertEqual([x["name"] for x in fresh.shelves], ["Local", "Archive"])
        self.assertEqual(fresh.last_opened_book()["offset"], 7)
        self.assertEqual(fresh.find(book["id"])["bookmarks"][0]["label"], "Marker")
        Path(existing["path"]).unlink()
        self.assertEqual(restore_library(fresh, self.archive, merge=True), 1)
        self.assertEqual(Path(existing["path"]).read_text(), self.text)

    def test_merge_failure_and_corrupt_duplicates_do_not_modify_live_library(self):
        other = self.root / "Current.txt"
        other.write_text("Current collection")
        self.target.import_book(other)
        export_library(self.source, self.archive)
        before = self.target.path.read_bytes()
        with patch.object(self.target, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                restore_library(self.target, self.archive, merge=True)
        self.assertEqual(self.target.path.read_bytes(), before)
        self.assertEqual(len(list(self.target.books_dir.iterdir())), 1)
        self.target.import_book(self.root / "Novel.txt")
        self.archive.unlink()
        self.rewrite_archive(lambda entries: [entries[0], (entries[1][0], b"bad")])
        with self.assertRaises(LibraryError):
            restore_library(self.target, self.archive, merge=True)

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
        with zipfile.ZipFile(self.archive) as source:
            members = [(name, source.read(name)) for name in source.namelist()]
        with zipfile.ZipFile(self.archive, "w") as destination:
            for name, body in replacement(members):
                destination.writestr(name, body)

    def test_legacy_tar_restores_by_content_even_after_renaming(self):
        self.rewrite_archive(lambda entries: entries)
        with zipfile.ZipFile(self.archive) as source:
            members = [(name, source.read(name)) for name in source.namelist()]
        with tarfile.open(self.archive, "w", format=tarfile.USTAR_FORMAT) as destination:
            for name, body in members:
                header = tarfile.TarInfo(name)
                header.size = len(body)
                destination.addfile(header, io.BytesIO(body))
        renamed = self.archive.with_suffix(".backup")
        self.archive.rename(renamed)
        self.assertEqual(restore_library(self.target, renamed), 1)
        self.assertEqual(self.target.last_opened_book()["bookmarks"][0]["note"], "Keep this note")

    def test_zip64_archive_and_chunked_manifest_restore(self):
        with patch("zipfile.ZIP64_LIMIT", 256), patch("malferma_libro.library_backup._CHUNK", 128):
            export_library(self.source, self.archive)
            self.assertIn(b"PK\x06\x06", self.archive.read_bytes())
            self.assertEqual(restore_library(self.target, self.archive), 1)
        self.assertEqual(Path(self.target.books[0]["path"]).read_text(), self.text)

    def test_backup_manifest_version_remains_explicit(self):
        self.rewrite_archive(lambda entries: [
            (entries[0][0], entries[0][1].replace(b'"version": 1', b'"version": 9')), entries[1],
        ])
        with self.assertRaisesRegex(LibraryError, "Unknown library file version"):
            restore_library(self.target, self.archive)
        self.assertEqual(list(self.target.books_dir.iterdir()), [])

    def test_truncated_zip_does_not_modify_library(self):
        export_library(self.source, self.archive)
        self.archive.write_bytes(self.archive.read_bytes()[:-12])
        with self.assertRaises(LibraryError):
            restore_library(self.target, self.archive)
        self.assertFalse(self.target.path.exists())
        self.assertEqual(list(self.target.books_dir.iterdir()), [])

    def test_zip_is_identified_by_content_not_extension(self):
        export_library(self.source, self.archive)
        renamed = self.archive.with_suffix(".tar")
        self.archive.rename(renamed)
        self.assertEqual(restore_library(self.target, renamed), 1)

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

    def test_existing_destination_rejects_archive_before_copying_books(self):
        self.archive.write_bytes(b"Previous backup")
        from malferma_libro.library_backup import _copy_verified_book

        with patch("malferma_libro.library_backup._copy_verified_book", wraps=_copy_verified_book) as copy_book:
            with self.assertRaises(FileExistsError):
                export_library(self.source, self.archive)
            copy_book.assert_not_called()
        self.assertEqual(self.archive.read_bytes(), b"Previous backup")
        self.assertEqual(list(self.root.glob(".malferma-backup-*")), [])

    def test_destination_created_during_export_is_never_replaced(self):
        token = OperationToken()
        token.add_progress_callback(lambda *_progress: self.archive.write_bytes(b"Another backup"))
        with self.assertRaises(FileExistsError):
            export_library(self.source, self.archive, cancel=token)
        self.assertEqual(self.archive.read_bytes(), b"Another backup")
        self.assertEqual(list(self.root.glob(".malferma-backup-*")), [])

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

    def test_restore_reuses_verified_unindexed_files_and_leaves_other_files_alone(self):
        export_library(self.source, self.archive)
        orphan = self.target.books_dir / Path(self.record["path"]).name
        orphan.write_text(self.text, encoding="utf-8")
        inode = orphan.stat().st_ino
        other = self.target.books_dir / "another.txt"
        other.write_bytes(b"Unrelated")
        (self.target.books_dir / ".directory").touch()
        with patch.object(self.target, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                restore_library(self.target, self.archive)
        self.assertEqual(orphan.stat().st_ino, inode)
        self.assertEqual(restore_library(self.target, self.archive), 1)
        self.assertEqual(orphan.stat().st_ino, inode)
        self.assertEqual(other.read_bytes(), b"Unrelated")
        self.assertEqual(Library(self.target.root).last_opened_book()["offset"], 27)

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
