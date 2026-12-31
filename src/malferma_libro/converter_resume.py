"""One private, crash-recoverable queue per local library.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import json
import os
import re
import stat
from dataclasses import asdict, dataclass
from pathlib import Path

from .converter_metadata import EMPTY
from .epub_converter import NATIVE_SUFFIXES, ConversionOptions, source_suffix
from .i18n import _
from .storage import _atomic_write, _sync_directory

_MAX_BYTES = 8 * 1024 * 1024


class QueueWriteError(OSError):
    """Stop the batch if we cannot persist its next import boundary."""


@dataclass(frozen=True)
class SavedQueue:
    sources: list
    options: ConversionOptions
    completed: tuple = ()
    folder: Path | None = None


def _path(library):
    return library.root / "conversion-queue.json"


def clear_saved_queue(library):
    path = _path(library)
    try:
        path.unlink()
    except FileNotFoundError:
        return
    _sync_directory(path.parent)


class QueueJournal:
    def __init__(self, library, sources, options, completed=(), *, folder=None):
        self.folder = os.path.abspath(folder) if folder is not None else None
        self.completed = dict.fromkeys(completed)
        self.path = _path(library)
        self.options = asdict(options)
        # A batch may shrink to one book on restart. Never activate ignored
        # single-book overrides on that remaining source.
        if len(sources) > 1:
            self.options.update(title="", author="", cover_path="", **EMPTY)
        elif options.cover_path:
            self.options["cover_path"] = os.path.abspath(options.cover_path)
        self.rows = [dict(asdict(s), path=os.path.abspath(s.path)) for s in sources]
        for row in self.rows:
            local = row.get("overrides")
            if local and local["cover_path"]:
                local["cover_path"] = os.path.abspath(local["cover_path"])
        self.failed = []
        self._save(self.rows, None)

    def before_import(self, index, digest):
        # Record the output identity BEFORE publishing. If the process dies
        # inside import, the library itself tells us whether it committed.
        self._save(self.failed + self.rows[index:], digest)

    def before_export(self, index, staged, destination):
        # The staged inode is preserved by both link and no-replace rename.
        # Record it before publication so a restart never relies on a name alone.
        info = staged.stat()
        export = [len(self.failed), destination.name, info.st_dev, info.st_ino,
                  info.st_size, info.st_mtime_ns]
        self._save(self.failed + self.rows[index:], None, export)

    def exported(self, index):
        self._save(self.failed + self.rows[index + 1:], None)

    def failure(self, index):
        self.failed.append(self.rows[index])

    def _save(self, rows, digest, export=None):
        data = {
            "version": 1,
            "folder": self.folder,
            "exporting": export,
            "completed": list(self.completed),
            "sources": rows,
            "options": self.options,
            "importing": [len(self.failed), digest] if digest else None,
        }
        raw = json.dumps(data, separators=(",", ":")).encode()
        try:
            if len(raw) > _MAX_BYTES:
                raise ValueError
            _atomic_write(self.path, raw)
        except (ValueError, OSError) as exc:
            raise QueueWriteError(_("Could not save the conversion queue.")) from exc


def _string(value):
    return isinstance(value, str) and "\0" not in value


def _parse(data, library):
    from .converter_batch import ConversionSource

    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int
        or data["version"] != 1
    ):
        raise ValueError
    options = _parse_options(data["options"])
    rows = data["sources"]
    if not isinstance(rows, list) or (not rows and data.get("folder") is None):
        raise ValueError
    sources = []
    for row in rows:
        if not isinstance(row, dict) or not _string(row.get("path")):
            raise ValueError
        from .converter_toc import validate_edits

        validate_edits(row.get("toc"))
        if row.get("overrides") is not None:
            row = dict(row, overrides=_parse_options(row["overrides"]))
        source = ConversionSource(**{**row, "path": Path(row["path"])})
        if (
            not source.path.is_absolute()
            or source_suffix(source.path) not in NATIVE_SUFFIXES
            or not _string(source.title)
            or not _string(source.author)
            or (source.source_name is not None and not _string(source.source_name))
        ):
            raise ValueError
        sources.append(source)
    completed = data.get("completed", [])
    if not isinstance(completed, list) or not all(
        isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) for key in completed
    ):
        raise ValueError
    folder = data.get("folder")
    if folder is not None:
        if not _string(folder) or not Path(folder).is_absolute() or data["importing"] is not None:
            raise ValueError
        folder = Path(folder)
    export = data.get("exporting")
    if export is not None:
        if not isinstance(export, list) or len(export) != 6 or folder is None:
            raise ValueError
        index, name, *expected = export
        if (type(index) is not int or not 0 <= index < len(sources)
                or not _string(name) or Path(name).name != name or not name.endswith(".epub")
                or not all(type(n) is int for n in expected)):
            raise ValueError
        try:
            info = (folder / name).lstat()
        except OSError:
            pass  # Absent or inaccessible output: keep this job recoverable.
        else:
            if stat.S_ISREG(info.st_mode) and expected == [
                info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
            ]:
                sources.pop(index)
    if data["importing"] is not None:
        index, digest = data["importing"]
        if (
            type(index) is not int
            or not 0 <= index < len(sources)
            or not re.fullmatch("[0-9a-f]{64}", digest)
        ):
            raise ValueError
        record = library.find(digest)
        if record and record["format"] == "EPUB" and Path(record["path"]).is_file():
            sources.pop(index)
            completed.append(digest)
    return SavedQueue(sources, options, tuple(dict.fromkeys(completed)), folder)


def load_saved_queue(library):
    """Never start conversion or touch source paths during recovery."""
    try:
        fd = os.open(_path(library), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(_("Could not read the conversion queue."))
        raw = stream.read(_MAX_BYTES + 1)
    try:
        if len(raw) > _MAX_BYTES:
            raise ValueError
        saved = _parse(json.loads(raw), library)
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        raise ValueError(_("Could not read the conversion queue.")) from exc
    if not saved.sources:
        clear_saved_queue(library)
        return None
    return saved


def _parse_options(settings):
    if isinstance(settings, dict):
        # Queues written before the optional size target used automatic mode.
        settings = {"cover_style": "source", "target_mib": 0, "css_template": "", **EMPTY, **settings}
    if (
        not isinstance(settings, dict)
        or settings.keys() != asdict(ConversionOptions()).keys()
    ):
        raise ValueError
    options = ConversionOptions(**settings)
    if not all(
        _string(s)
        for s in (options.title, options.author, options.language, options.ocr_language)
    ):
        raise ValueError
    if options.cover_path and not Path(options.cover_path).is_absolute():
        raise ValueError
    return options
