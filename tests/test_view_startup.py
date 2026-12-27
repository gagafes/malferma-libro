"""Eager startup must never bind unvalidated PDFs or leak workers."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from malferma_libro.importing import import_books, preparing_view
from malferma_libro.pdf import PdfDocument
from malferma_libro.tasks import OperationToken, TaskCancelled


class ViewStartupTests(unittest.TestCase):
    def test_worker_handoff_is_one_shot_and_does_not_send_credentials(self):
        path = Path("example.PDF")
        with patch("malferma_libro.pdf._local_file", return_value=(path, SimpleNamespace(st_size=1))), \
                patch.object(PdfDocument, "_info", return_value="Pages: 1\nPage size: 100 x 200 pts"), \
                patch("malferma_libro.importing.Session") as factory:
            worker = factory.return_value
            with preparing_view(path) as attach:
                worker.launch.assert_called_once_with()
                document = PdfDocument(path, password="hello")
                attach(SimpleNamespace(pdf_document=document))
            self.assertIs(document.with_path(path)._session, worker)
            self.assertIsNot(document.with_path(path)._session, worker)
            worker.transfer.assert_not_called()
            worker.close.assert_not_called()

    def test_cancel_reaps_unbound_process(self):
        with patch("malferma_libro.importing.Session") as factory:
            with self.assertRaises(TaskCancelled):
                with preparing_view("example.pdf"):
                    raise TaskCancelled()
            factory.return_value.close.assert_called_once_with()

    def test_batch_and_duplicate_do_not_keep_spare_workers(self):
        record = {"id": "known"}
        book = SimpleNamespace(pdf_document=SimpleNamespace())
        library = SimpleNamespace(books=[record], import_book_with_content=lambda *a, **k: (record, book))
        with patch("malferma_libro.importing.Session") as factory:
            _, errors = import_books(library, ["a.pdf", "b.pdf"], OperationToken())
            self.assertFalse(errors)
            factory.assert_not_called()
            _, errors = import_books(library, ["a.pdf"], OperationToken())
            self.assertFalse(errors)
            factory.return_value.close.assert_called_once_with()
            self.assertFalse(hasattr(book.pdf_document, "_pending_session"))
