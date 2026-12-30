"""Sequential, cancellable conversion and transactional library import."""

import logging
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Condition

LOG = logging.getLogger(__name__)

from .converter_metadata import EMPTY
from .converter_process import run_converter
from .converter_resume import QueueJournal, QueueWriteError, clear_saved_queue
from .epub_converter import (
    FIXED_SUFFIXES,
    ConversionOptions,
    source_suffix,
)
from .i18n import _
from .tasks import OperationToken, TaskCancelled, check_cancel


@dataclass(frozen=True)
class ConversionSource:
    path: Path
    title: str = ""
    author: str = ""
    source_name: str | None = None
    toc: dict | None = None
    overrides: ConversionOptions | None = None


@dataclass
class ConversionBatch:
    imported: list
    failures: list
    duplicates: int = 0
    warnings: list = field(default_factory=list)
    reports: list = field(default_factory=list)
    failed_sources: list = field(default_factory=list)
    exported: list = field(default_factory=list)

    def with_previous(self, previous):
        """Keep successful copies for a single export, replacing old errors."""
        return ConversionBatch(
            imported=previous.imported + self.imported,
            failures=self.failures,
            duplicates=previous.duplicates + self.duplicates,
            warnings=previous.warnings + self.warnings,
            reports=previous.reports + self.reports,
            failed_sources=self.failed_sources,
            exported=previous.exported + self.exported,
        )


class BatchToken(OperationToken):
    """Pause only between library transactions, never inside a decoder."""
    def __init__(self):
        super().__init__()
        self._gate = Condition()
        self._requested = self._waiting = False
        self._seconds = 0.0
        self._finished = 0

    def toggle_pause(self):
        with self._gate:
            self._requested = not self._requested
            self._gate.notify_all()

    def cancel(self):
        changed = super().cancel()
        with self._gate:
            self._gate.notify_all()
        return changed

    def begin_book(self, index, total):
        with self._gate:
            self._waiting = self._requested
            waiting = self._waiting
        if waiting:
            self.progress(index, total)
        with self._gate:
            if self._waiting:
                self._gate.wait_for(lambda: not self._requested or self.cancelled)
                self._waiting = False
            self.check()
            self._started = time.monotonic()

    def end_book(self):
        with self._gate:
            self._seconds += time.monotonic() - self._started
            self._finished += 1

    def status(self, done, total):
        with self._gate:
            remaining = None
            if self._finished and total and done < total:
                remaining = max(1, round(self._seconds / self._finished * (total - done)))
            return self._requested, self._waiting, self._finished, remaining


class _BookProgress:
    def __init__(self, token, index, total):
        self.token, self.index, self.total = token, index, total
        self.fraction = 0.0
        callback = getattr(token, "on_cover", None)
        self.on_cover = (lambda *args: callback(index, *args)) if callback else None

    def check(self):
        self.token.check()

    def progress(self, done, total=None):
        if total:
            self.fraction = max(self.fraction, min(0.96, done / total * 0.96))
            self.token.progress(self.index + self.fraction, self.total)


def source_options(source, options, *, single):
    if source.overrides is not None:
        options, single = source.overrides, True
    # Managed file basenames are hashes, not the book's actual metadata.
    # Apply the library's title/author by default. Per-job explicit
    # overrides only apply to a single selected source.
    local = replace(
        options,
        title=(options.title if single else "") or source.title,
        author=(options.author if single else "") or source.author,
        cover_path=options.cover_path if single else "",
        **({} if single else EMPTY),
    )
    if source_suffix(source.path) not in FIXED_SUFFIXES:
        local = replace(
            local,
            document_mode="auto",
            ocr_language="",
            first_page=1,
            last_page=None,
        )
    return local


def convert_into_library(library, sources, options=None, *, cancel=None, completed=(), folder=None):
    """Publish verified EPUBs to the library or directly to a folder; continue after individual failures."""
    token = cancel or OperationToken()
    options = options or ConversionOptions()
    sources = list(sources)
    result = ConversionBatch([], [])
    if not sources:
        return result
    next_number = {}
    if folder is not None:
        folder = Path(folder).absolute()
    journal = QueueJournal(library, sources, options, completed, folder=folder)
    token.progress(0, len(sources))
    for index, source in enumerate(sources):
        check_cancel(token)
        if isinstance(token, BatchToken):
            token.begin_book(index, len(sources))
        progress = _BookProgress(token, index, len(sources))
        local = source_options(source, options, single=len(sources) == 1)
        try:
            with tempfile.TemporaryDirectory(prefix="libro-convert-") as directory:
                dest = Path(directory) / "converted.epub"
                summary = run_converter(
                    source.path,
                    Path(directory),
                    local,
                    cancel=progress,
                    source_name=source.source_name,
                    **({"toc": source.toc} if source.toc else {}),
                    interface_language=library.settings.get("interface_language", "en"),
                )
                check_cancel(token)
                if folder is not None:
                    title = summary.get("title") or source.title or source.path.stem
                    path = _save_unique(dest, title, folder, token, next_number)
                    result.exported.append(path)
                    key = str(path)
                    journal.exported(index)
                else:
                    previous = library.find(summary["sha256"])
                    already_present = (
                        previous is not None and Path(previous["path"]).is_file()
                    )
                    journal.before_import(index, summary["sha256"])
                    record = library.import_verified_epub(dest, summary, cancel=token)
                    journal.completed[record["id"]] = None
                    result.imported.append(record)
                    key = record["id"]
                    if already_present and record is previous:
                        result.duplicates += 1
                if summary.get("quality"):
                    result.reports.append((key, source.title or source.path.name, summary["quality"]))
                warnings = summary.get("warnings", [])
                if isinstance(warnings, list):
                    for warning in warnings[:10]:
                        if isinstance(warning, str):
                            result.warnings.append(
                                (source.title or source.path.name, warning[:1024])
                            )
        except (TaskCancelled, QueueWriteError):
            raise
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            journal.failure(index)
            result.failed_sources.append(source)
            result.failures.append((source.title or source.path.name, str(error)))
        except Exception as error:
            LOG.exception("Unexpected EPUB conversion failure")
            journal.failure(index)
            result.failed_sources.append(source)
            result.failures.append((source.title or source.path.name, str(error)))
        if isinstance(token, BatchToken):
            token.end_book()
        token.progress(index + 1, len(sources))
    clear_saved_queue(library)
    return result


def export_epub(source, destination, *, cancel=None):
    """Save an EPUB from the library outside the managed collection."""
    import os
    import stat

    from .books import MAX_FILE_BYTES
    from .epub_converter import ConversionError, _atomic_output

    source = Path(source).resolve(strict=True)
    if source.suffix.casefold() != ".epub":
        raise ConversionError(_("Choose an EPUB book."))

    def copy(staged):
        fd = os.open(source, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
        with os.fdopen(fd, "rb") as incoming, staged.open("xb") as outgoing:
            info = os.fstat(incoming.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE_BYTES:
                raise ConversionError(_("The source book is empty or too large."))
            copied = 0
            while chunk := incoming.read(1024 * 1024):
                check_cancel(cancel)
                copied += len(chunk)
                if copied > MAX_FILE_BYTES:
                    raise ConversionError(_("The source book is empty or too large."))
                outgoing.write(chunk)

    return _atomic_output(destination, copy, cancel)


def _save_unique(source, title, folder, token, next_number):
    stem = re.sub(r"[\x00-\x1f/\\:*?\"<>|]", "_", title).strip(" .")
    stem = stem.encode("utf-8")[:200].decode("utf-8", "ignore") or "book"
    number = next_number.get(stem, 1)
    while True:
        token.check()
        path = folder / (stem + (f" ({number})" if number > 1 else "") + ".epub")
        number += 1
        try:
            export_epub(source, path, cancel=token)
        except FileExistsError:
            if path.exists() or path.is_symlink():
                continue
            raise
        next_number[stem] = number
        return path


def export_batch(records, folder, *, cancel=None):
    """Copy each distinct library EPUB once, with atomic no-replace publication."""
    folder = Path(folder).resolve(strict=True)
    if not folder.is_dir():
        raise NotADirectoryError(str(folder))
    token = cancel or OperationToken()
    unique = {record["id"]: record for record in records}
    saved, failures, next_number = [], [], {}
    token.progress(0, len(unique))
    for index, record in enumerate(unique.values(), 1):
        token.check()
        title = record["title"]
        try:
            saved.append(_save_unique(record["path"], title, folder, token, next_number))
        except (OSError, ValueError, RuntimeError) as error:
            failures.append((title, str(error)))
        token.progress(index, len(unique))
    return saved, failures
