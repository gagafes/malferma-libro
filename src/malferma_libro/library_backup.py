"""Portable, bounded transfer of the local library and its reading records."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile

from .books import file_size_limit
from .i18n import _
from .storage import (
    LibraryError, _CommittedSaveError, _managed_suffix, _read_document,
    _sync_directory, _validate_document,
)
from .tasks import check_cancel


_MANIFEST = "library.json"
_FORMAT = "malferma-libro-library"
_MAX_MANIFEST = 16 * 1024 * 1024
_MAX_BOOKS = 10_000
_BLOCK = tarfile.BLOCKSIZE
_CHUNK = 1024 * 1024
_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_OPEN_REGULAR = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_BOOK_NAME = re.compile(r"[0-9a-f]{64}\.(?:epub|mobi|fb2(?:\.zip)?|txt|pdf|djvu?|html?|xhtml|md|markdown|cbz)")
_BOOK_FIELDS = (
    "id", "title", "author", "format", "added_at", "chapter", "offset", "bookmarks",
    "reading_status", "last_opened_at", "progress_percent", "document_fit", "document_rotation",
)
_MARK_FIELDS = ("chapter", "offset", "label", "note", "page")



def _invalid():
    return LibraryError(_("Invalid library file."))


@contextmanager
def _regular_file(path, *, directory=None):
    fd = os.open(path, _OPEN_REGULAR, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise _invalid()
        yield stream, info.st_size


def _member_name(record):
    name = Path(record["path"]).name
    if not (_BOOK_NAME.fullmatch(name) and name == record["id"] + _managed_suffix(record, "")):
        raise _invalid()
    return name


def _header(name, size):
    header = tarfile.TarInfo(name)
    header.size, header.mode = size, 0o600
    return header


class _ExportReader:
    def __init__(self, stream, cancel):
        self.stream, self.cancel = stream, cancel
        self.digest = hashlib.sha256()

    def read(self, length):
        check_cancel(self.cancel)
        data = self.stream.read(length)
        self.digest.update(data)
        return data


def _publish_archive(source, destination):
    try:
        os.link(source, destination)
        return
    except OSError as error:
        # FAT/exFAT and some mounted filesystems do not support hard links.
        if error.errno not in {errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS}:
            raise
        rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        if rename is None:
            raise

    # Atomic same-directory rename, without ever replacing the user's file.
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(_AT_FDCWD, os.fsencode(source), _AT_FDCWD, os.fsencode(destination), _RENAME_NOREPLACE) != 0:
        problem = ctypes.get_errno()
        raise OSError(problem, os.strerror(problem), destination)


def export_library(library, destination, *, cancel=None):
    """Write a standard uncompressed TAR, without overwriting an existing file."""
    check_cancel(cancel)
    destination = Path(destination).expanduser().absolute()
    if destination.resolve().is_relative_to(library.root):
        raise _invalid()
    with library._lock:
        document = _validate_document(library._data)
        records = []
        if not 0 < len(document["books"]) <= _MAX_BOOKS:
            raise _invalid()
        for record in document["books"]:
            if Path(record["path"]).parent != library.books_dir:
                raise _invalid()
            portable = {key: record[key] for key in _BOOK_FIELDS if key in record}
            portable["bookmarks"] = [{key: mark[key] for key in _MARK_FIELDS if key in mark}
                                     for mark in record["bookmarks"]]
            records.append(dict(portable, path=_member_name(record)))
        manifest = json.dumps({
            "format": _FORMAT, "version": 1, "books": records, "last_book_id": document["last_book_id"],
        }, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(manifest) > _MAX_MANIFEST:
        raise _invalid()

    directory = os.open(library.books_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".malferma-backup-", delete=False) as output:
            temp = Path(output.name)
            with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
                archive.addfile(_header(_MANIFEST, len(manifest)), io.BytesIO(manifest))
                for index, record in enumerate(records, 1):
                    name = record["path"]
                    with _regular_file(name, directory=directory) as (source, size):
                        if size > file_size_limit(name):
                            raise _invalid()
                        reader = _ExportReader(source, cancel)
                        archive.addfile(_header(f"books/{name}", size), reader)
                        if source.read(1) or reader.digest.hexdigest() != record["id"]:
                            raise _invalid()
                    if cancel is not None:
                        cancel.progress(index, len(records))
            output.flush()
            os.fsync(output.fileno())
        check_cancel(cancel)
        _publish_archive(temp, destination)
        _sync_directory(destination.parent)
        return len(records)
    finally:
        os.close(directory)
        if temp is not None:
            temp.unlink(missing_ok=True)


def _read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise _invalid()
    return data


def _read_header(stream, name, maximum):
    # Parse one bounded header, not tarfile's automatic PAX/GNU expansion.
    try:
        header = tarfile.TarInfo.frombuf(_read_exact(stream, _BLOCK), "ascii", "strict")
    except (tarfile.HeaderError, UnicodeError, ValueError) as error:
        raise _invalid() from error
    if header.type != tarfile.REGTYPE or header.name != name or not 0 <= header.size <= maximum:
        raise _invalid()
    return header.size


def _read_manifest(stream, library):
    length = _read_header(stream, _MANIFEST, _MAX_MANIFEST)
    try:
        manifest = json.loads(_read_exact(stream, length))
    except (ValueError, RecursionError, UnicodeError) as error:
        raise _invalid() from error
    _read_exact(stream, -length % _BLOCK)
    if not isinstance(manifest, dict) or manifest.get("format") != _FORMAT or type(manifest.get("version")) is not int:
        raise _invalid()
    if manifest["version"] != 1:
        raise LibraryError(_("Unknown library file version."))
    records = manifest.get("books")
    if not isinstance(records, list) or not 0 < len(records) <= _MAX_BOOKS:
        raise _invalid()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("path"), str) or not _BOOK_NAME.fullmatch(record["path"]):
            raise _invalid()
    with library._lock:
        document = _validate_document(library._data | {
            "books": [dict(record, path=str(library.books_dir / record["path"])) for record in records],
            "last_book_id": manifest.get("last_book_id"),
        })
    for record in document["books"]:
        _member_name(record)
    return document["books"], document["last_book_id"]


def _empty(library):
    if (library.books or library.books_dir.is_symlink() or any(library.books_dir.iterdir())
            or (library.path.exists() and _read_document(library.path)["books"])
            or (library.backup_path.exists() and _read_document(library.backup_path)["books"])):
        raise LibraryError(_("Restore is only available in an empty library."))


def restore_library(library, source, *, cancel=None):
    """Validate all files, then publish into an empty library without replacing anything."""
    check_cancel(cancel)
    with library._lock:
        _empty(library)
    source = Path(source).expanduser().resolve(strict=True)
    with _regular_file(source) as (stream, _size), tempfile.TemporaryDirectory(
            dir=library.root, prefix=".restore-") as work:
        records, last_book_id = _read_manifest(stream, library)
        staging = Path(work)
        for index, record in enumerate(records, 1):
            check_cancel(cancel)
            name = _member_name(record)
            size = _read_header(stream, f"books/{name}", file_size_limit(name))
            remaining, digest = size, hashlib.sha256()
            with (staging / name).open("xb") as target:
                while remaining:
                    check_cancel(cancel)
                    data = _read_exact(stream, min(_CHUNK, remaining))
                    remaining -= len(data)
                    digest.update(data)
                    target.write(data)
                target.flush()
                os.fsync(target.fileno())
            if digest.hexdigest() != record["id"]:
                raise _invalid()
            _read_exact(stream, -size % _BLOCK)
            if cancel is not None:
                cancel.progress(index, len(records))
        terminator = _read_exact(stream, 2 * _BLOCK)
        # Standard TAR writers may pad the last record with zero bytes.
        padding = stream.read(tarfile.RECORDSIZE)
        if any(terminator) or any(padding) or len(padding) >= tarfile.RECORDSIZE:
            raise _invalid()
        with library._lock:
            _empty(library)
            check_cancel(cancel)
            _publish(library, staging, records, last_book_id)
    return len(records)


def _publish(library, staging, records, last_book_id):
    directory = os.open(library.books_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    old = library._data
    linked = []
    try:
        for record in records:
            name = _member_name(record)
            os.link(staging / name, name, dst_dir_fd=directory)
            linked.append(name)
        os.fsync(directory)
        library._data = old | {"books": records, "last_book_id": last_book_id}
        library.save()
    except _CommittedSaveError:
        # Primary metadata already refers to these files; do not roll it back.
        raise
    except Exception:
        library._data = old
        for name in linked:
            os.unlink(name, dir_fd=directory)
        os.fsync(directory)
        raise
    finally:
        os.close(directory)
