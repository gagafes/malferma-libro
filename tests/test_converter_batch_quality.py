"""Cancellation, duplicate handling, and real converter progress."""

import tempfile
import unittest
from pathlib import Path

from malferma_libro.converter_batch import ConversionSource, convert_into_library
from malferma_libro.storage import Library
from malferma_libro.tasks import OperationToken, TaskCancelled


class BatchQualityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lib = Library(self.root / "library")

    def source(self, name, text):
        p = self.root / (name + ".txt")
        p.write_text(text)
        return ConversionSource(p)

    def test_termination_during_progress_does_not_deadlock(self):
        import subprocess
        import sys

        # A regression must fail on timeout rather than hang the test runner.
        script = """
import signal
from malferma_libro.converter_worker import _worker_token
from malferma_libro.tasks import TaskCancelled
token = _worker_token()
signal.signal(signal.SIGTERM, token.request_stop)
with token._lock:
    signal.raise_signal(signal.SIGTERM)
    signal.raise_signal(signal.SIGTERM)
try:
    token.check()
except TaskCancelled:
    pass
else:
    raise AssertionError("SIGTERM was lost")
"""
        subprocess.run([sys.executable, "-c", script], check=True, timeout=5)

    def test_batch_duplicate_is_reported_without_new_record(self):
        source = self.source("same", "Some unique content.")
        one = convert_into_library(self.lib, [source])
        two = convert_into_library(self.lib, [source])
        self.assertEqual(len(self.lib.books), 1)
        self.assertEqual(one.duplicates, 0)
        self.assertEqual(two.duplicates, 1)
        self.assertEqual(one.imported[0]["id"], two.imported[0]["id"])

    def test_batch_cancel_after_committed_book_keeps_that_book(self):
        one = self.source("one", "First source.")
        two = self.source("two", "Second source.")
        token = OperationToken()
        token.add_progress_callback(
            lambda done, total: token.cancel() if done >= 1 else None
        )
        with self.assertRaises(TaskCancelled):
            convert_into_library(self.lib, [one, two], cancel=token)
        self.assertEqual(len(self.lib.books), 1)
        self.assertEqual(one.path.read_text(), "First source.")
        self.assertEqual(two.path.read_text(), "Second source.")
        self.assertFalse(
            any(p.name.startswith(".import-") for p in self.lib.books_dir.iterdir())
        )

    def test_batch_progress_is_monotonic_and_independent_of_failures(self):
        first = self.source("one", "First source.")
        broken = self.root / "bad.fb2"
        broken.write_text("invalid")
        last = self.source("two", "Second source.")
        token = OperationToken()
        values = []
        token.add_progress_callback(lambda done, total: values.append((done, total)))
        result = convert_into_library(
            self.lib, [first, ConversionSource(broken), last], cancel=token
        )
        self.assertEqual(len(result.imported), 2)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(values[0], (0, 3))
        self.assertEqual(values[-1], (3, 3))
        self.assertEqual([x[0] for x in values], sorted(x[0] for x in values))

    def test_worker_returns_image_warning_to_batch_result(self):
        p = self.root / "missing.fb2"
        p.write_text(
            '<FictionBook xmlns:l="http://www.w3.org/1999/xlink"><body><section><p>Text.</p><image l:href="#missing.png"/></section></body></FictionBook>'
        )
        result = convert_into_library(self.lib, [ConversionSource(p)])
        self.assertEqual(len(result.imported), 1)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.warnings), 1)

    def test_cancel_from_pause_leaves_remaining_sources(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from malferma_libro.converter_batch import BatchToken
        from malferma_libro.converter_resume import load_saved_queue

        sources = [self.source(str(i), f"Book {i}.") for i in range(3)]
        paused = Event()
        token = BatchToken()

        def watch(done, total):
            requested, waiting, _, _ = token.status(done, total)
            if waiting:
                paused.set()
            elif done == 1 and not requested:
                token.toggle_pause()

        token.add_progress_callback(watch)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(convert_into_library, self.lib, sources, cancel=token)
            try:
                self.assertTrue(paused.wait(10))
                self.assertFalse(future.done())
                saved = load_saved_queue(self.lib)
                self.assertEqual(saved.sources, sources[1:])
                self.assertEqual(saved.completed, (self.lib.books[0]["id"],))
            finally:
                token.cancel()
            with self.assertRaises(TaskCancelled):
                future.result(timeout=3)

    def test_resume_and_time_excludes_idle_period(self):
        from unittest.mock import patch
        from malferma_libro.converter_batch import BatchToken

        token = BatchToken()
        with patch("malferma_libro.converter_batch.time.monotonic", side_effect=[10, 12, 72, 76]):
            token.begin_book(0, 400)
            token.end_book()
            self.assertEqual(token.status(1, 400)[3], 798)
            token.toggle_pause()
            token.add_progress_callback(lambda *_: token.toggle_pause())
            token.begin_book(1, 400)
            token.end_book()
        self.assertEqual(token.status(2, 400), (False, False, 2, 1194))

    def test_retry_just_missing_source_and_export_distinct_files(self):
        from malferma_libro.converter_batch import export_batch

        first = self.source("first", "First text.")
        missing = ConversionSource(self.root / "second.txt")
        prior = convert_into_library(self.lib, [first, missing])
        self.assertEqual(prior.failed_sources, [missing])
        first.path.unlink()
        missing.path.write_text("Second text.")
        result = convert_into_library(self.lib, prior.failed_sources).with_previous(prior)
        self.assertFalse(result.failures)
        self.assertEqual(len(result.reports), 2)
        records = [dict(r, title="Example") for r in result.imported]
        output = self.root / "out"
        output.mkdir()
        (output / "Example.epub").write_bytes(b"keep")
        (output / "Example (2).epub").symlink_to(self.root / "absent")
        paths, errors = export_batch(records + records, output)
        self.assertFalse(errors)
        self.assertEqual([p.name for p in paths], ["Example (3).epub", "Example (4).epub"])
        self.assertEqual((output / "Example.epub").read_bytes(), b"keep")
        self.assertFalse((self.root / "absent").exists())
        self.assertEqual([p.read_bytes() for p in paths], [Path(r["path"]).read_bytes() for r in records])

    def test_export_continues_after_missing_file_and_cancel_stops_next(self):
        from malferma_libro.converter_batch import export_batch

        result = convert_into_library(self.lib, [self.source("a", "One."), self.source("b", "Two.")])
        token = OperationToken()
        token.add_progress_callback(lambda n, _: token.cancel() if n == 1 else None)
        with self.assertRaises(TaskCancelled):
            export_batch(result.imported, self.root, cancel=token)
        self.assertEqual(len(list(self.root.glob("*.epub"))), 1)
        records = [dict(result.imported[0], path=self.root / "gone.epub"),
                   dict(result.imported[1], title="../" + "Я" * 200)]
        saved, errors = export_batch(records, self.root)
        self.assertEqual((len(saved), len(errors)), (1, 1))
        self.assertEqual(saved[0].parent, self.root)

    def test_export_rejects_source_modified_during_copy(self):
        import os

        from malferma_libro.converter_batch import export_epub
        from malferma_libro.epub_converter import ConversionError, convert_epub

        src = self.root / "source.epub"
        dst = self.root / "export.epub"
        convert_epub(self.source("chapter", "Original book.").path, src)
        checks = 0

        def update():
            nonlocal checks
            checks += 1
            if checks == 2:
                stamp = src.stat().st_mtime_ns + 2_000_000_000
                os.utime(src, ns=(stamp, stamp))

        with self.assertRaises(ConversionError):
            export_epub(src, dst, cancel=update)
        self.assertFalse(dst.exists())
