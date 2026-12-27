"""Import a cancellable batch while preserving exact paths for retry."""

from contextlib import contextmanager
from pathlib import Path

from .decoder_session import Session
from .tasks import TaskCancelled


@contextmanager
def preparing_view(path, *, pdf_session=None):
    """Prepare a foreground decoder while loading metadata and laying out GTK."""
    pending = None
    if path and Path(path).suffix.lower() == ".pdf":
        pending = pdf_session or Session(pdf=True)
        try:
            if pdf_session is None:
                pending.launch()
        except OSError:
            # The viewer can retry on demand, as it does for batch imports.
            pending.close()
            pending = None

    def attach(book, chapter=None):
        nonlocal pending
        djvu = getattr(book, "djvu_document", None)
        if djvu is not None and chapter is not None:
            djvu.prepare_page(chapter)
        document = getattr(book, "pdf_document", None)
        if pending is not None and document is not None:
            document._pending_session = pending
            pending = None

    try:
        yield attach
    finally:
        if pending is not None:
            pending.close()


def import_books(library, paths, token, *, open_after=True):
    """Return successful (record, book, duplicate) entries and (path, error).

    A failed book does not discard earlier imports. Cancellation stops the
    remaining batch; transactions already committed by the library remain.
    """
    paths = tuple(paths)
    known_ids = {record["id"] for record in library.books}
    imported, errors = [], []
    for index, path in enumerate(paths):
        token.check()
        token.progress(index, len(paths))
        try:
            with preparing_view(path if open_after and len(paths) == 1 else None) as attach:
                record, book = library.import_book_with_content(path, cancel=token)
                opening = open_after and len(paths) == 1 and record["id"] not in known_ids
                if opening:
                    attach(book, 0)
            # Library drops keep only the records, even for large batches.
            imported.append((record, book if open_after else None, record["id"] in known_ids))
            del book
            known_ids.add(record["id"])
        except TaskCancelled:
            raise
        except Exception as error:
            errors.append((path, error))
        token.progress(index + 1, len(paths))
    return imported, errors
