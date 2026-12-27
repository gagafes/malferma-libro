"""Sequential, cancellable conversion and transactional library import."""

import logging
import subprocess
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

LOG = logging.getLogger(__name__)

from .converter_process import run_converter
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


@dataclass
class ConversionBatch:
    imported: list
    failures: list
    duplicates: int = 0
    warnings: list = field(default_factory=list)


class _BookProgress:
    def __init__(self, token, index, total):
        self.token, self.index, self.total = token, index, total
        self.fraction = 0.0

    def check(self):
        self.token.check()

    def progress(self, done, total=None):
        if total:
            self.fraction = max(self.fraction, min(0.96, done / total * 0.96))
            self.token.progress(self.index + self.fraction, self.total)


def convert_into_library(library, sources, options=None, *, cancel=None):
    """Import only fully validated EPUBs; continue after individual failures."""
    token = cancel or OperationToken()
    options = options or ConversionOptions()
    sources = list(sources)
    result = ConversionBatch([], [])
    if sources:
        token.progress(0, len(sources))
    for index, source in enumerate(sources):
        check_cancel(token)
        progress = _BookProgress(token, index, len(sources))
        # Managed file basenames are hashes, not the book's actual metadata.
        # Apply the library's title/author by default. Per-job explicit
        # overrides only apply to a single selected source.
        local = replace(
            options,
            title=(options.title if len(sources) == 1 else "") or source.title,
            author=(options.author if len(sources) == 1 else "") or source.author,
            cover_path=options.cover_path if len(sources) == 1 else "",
        )
        if source_suffix(source.path) not in FIXED_SUFFIXES:
            local = replace(
                local,
                document_mode="auto",
                ocr_language="",
                first_page=1,
                last_page=None,
            )
        try:
            with tempfile.TemporaryDirectory(prefix="libro-convert-") as directory:
                dest = Path(directory) / "converted.epub"
                summary = run_converter(
                    source.path,
                    Path(directory),
                    local,
                    cancel=progress,
                    source_name=source.source_name,
                    interface_language=library.settings.get("interface_language", "en"),
                )
                check_cancel(token)
                previous = library.find(summary["sha256"])
                already_present = (
                    previous is not None and Path(previous["path"]).is_file()
                )
                record = library.import_verified_epub(dest, summary, cancel=token)
                result.imported.append(record)
                warnings = summary.get("warnings", [])
                if isinstance(warnings, list):
                    for warning in warnings[:10]:
                        if isinstance(warning, str):
                            result.warnings.append(
                                (source.title or source.path.name, warning[:1024])
                            )
                if already_present and record is previous:
                    result.duplicates += 1
        except TaskCancelled:
            raise
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            result.failures.append((source.title or source.path.name, str(error)))
        except Exception as error:
            LOG.exception("Unexpected EPUB conversion failure")
            result.failures.append((source.title or source.path.name, str(error)))
        token.progress(index + 1, len(sources))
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
