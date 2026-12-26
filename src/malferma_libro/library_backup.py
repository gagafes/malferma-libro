"""Portable, bounded transfer of the local library and its reading records."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import tarfile
import tempfile
import zipfile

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
_MAX_ZIP_DIRECTORY = 2 * 1024 * 1024
_BLOCK = tarfile.BLOCKSIZE
_CHUNK = 1024 * 1024
_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_OPEN_REGULAR = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_BOOK_NAME = re.compile(r"[0-9a-f]{64}\.(?:epub|mobi|fb2(?:\.zip)?|txt|pdf|djvu?|html?|xhtml|md|markdown|cbz)")
_BOOK_FIELDS = (
    "favorite", "quotes", "collections", "pages",
    "id", "title", "author", "format", "added_at", "chapter", "offset", "bookmarks",
    "reading_status", "last_opened_at", "progress_percent", "document_fit", "document_rotation", "document_night", "document_continuous", "document_scan", "document_scan_half", "source_name",
)
_MARK_FIELDS = ("chapter", "offset", "label", "note", "page", "scan_half")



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
    """Write a standard ZIP without recompressing books or replacing existing files."""
    check_cancel(cancel)
    destination = Path(destination).expanduser().absolute()
    if destination.resolve().is_relative_to(library.root):
        raise _invalid()
    # The save chooser may append .zip after the user chose a name. Check
    # the final path before copying, but keep atomic no-replace publication
    # for a destination that appears while the archive is being written.
    try:
        destination.lstat()
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), destination)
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
            "reading_stats": document.get("reading_stats", {}),
            "format": _FORMAT, "version": 1, "shelves": document.get("shelves", []), "books": records, "last_book_id": document["last_book_id"],
        }, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(manifest) > _MAX_MANIFEST:
        raise _invalid()

    directory = os.open(library.books_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".malferma-backup-", delete=False) as output:
            temp = Path(output.name)
            with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr(_MANIFEST, manifest)
                for index, record in enumerate(records, 1):
                    name = record["path"]
                    with _regular_file(name, directory=directory) as (source, size):
                        if size > file_size_limit(name):
                            raise _invalid()
                        member = zipfile.ZipInfo(f"books/{name}")
                        member.file_size = size
                        member.external_attr = (stat.S_IFREG | 0o600) << 16
                        with archive.open(member, "w") as target:
                            _copy_verified_book(source, target, size, record["id"], cancel)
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


def _parse_manifest(data, library):
    try:
        manifest = json.loads(data)
    except (ValueError, RecursionError, UnicodeError) as error:
        raise _invalid() from error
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
            "reading_stats": manifest.get("reading_stats", library.reading_stats),
            "shelves": manifest.get("shelves", []), "last_book_id": manifest.get("last_book_id"),
        })
    for record in document["books"]:
        _member_name(record)
    return document["books"], document["last_book_id"], document["shelves"], document["reading_stats"]


def _empty(library):
    # The rollback index still lists the last removed book. It is active
    # only if the primary index is missing, just as on normal startup.
    index = library.path if library.path.exists() else library.backup_path
    if library.books or (index.exists() and _read_document(index)["books"]):
        raise LibraryError(_("Restore is only available in an empty library."))


def _copy_verified_book(source, target, size, book_id, cancel, *, check_end=True):
    remaining, digest = size, hashlib.sha256()
    while remaining:
        check_cancel(cancel)
        data = _read_exact(source, min(_CHUNK, remaining))
        remaining -= len(data)
        digest.update(data)
        if target is not None:
            target.write(data)
    if (check_end and source.read(1)) or digest.hexdigest() != book_id:
        raise _invalid()


@contextmanager
def _tar_member(stream, name, maximum):
    size = _read_header(stream, name, maximum)
    yield stream, size
    _read_exact(stream, -size % _BLOCK)


class _BoundedZipStream:
    """Bound ZIP directory allocation while preserving ZIP64 support."""

    def __init__(self, stream):
        self._stream = stream
        self.seek, self.tell, self.seekable = stream.seek, stream.tell, stream.seekable

    def read(self, size=-1):
        # ZipFile reads the entire central directory in a single call, and
        # may ask to read through EOF while locating its end record.
        if size > _MAX_ZIP_DIRECTORY:
            raise _invalid()
        data = self._stream.read(_MAX_ZIP_DIRECTORY + 1 if size < 0 else size)
        if len(data) > _MAX_ZIP_DIRECTORY:
            raise _invalid()
        return data


@contextmanager
def _zip_member(archive, name, maximum):
    info = archive.getinfo(name)
    mode = stat.S_IFMT(info.external_attr >> 16)
    if (info.filename != info.orig_filename or info.is_dir() or mode not in {0, stat.S_IFREG}
            or info.flag_bits & 1 or info.compress_type != zipfile.ZIP_STORED
            or info.compress_size != info.file_size or not 0 <= info.file_size <= maximum):
        raise _invalid()
    with archive.open(info) as member:
        yield member, info.file_size


def _stage_books(library, staging, member, cancel, *, zip_members=None):
    with member(_MANIFEST, _MAX_MANIFEST) as (stream, size):
        records, last_book_id, shelves, stats = _parse_manifest(
            b"".join(_read_exact(stream, min(_CHUNK, size - start)) for start in range(0, size, _CHUNK)),
            library,
        )
    if zip_members is not None:
        expected = {_MANIFEST, *(f"books/{_member_name(record)}" for record in records)}
        if len(zip_members) != len(expected) or set(zip_members) != expected:
            raise _invalid()
    for index, record in enumerate(records, 1):
        check_cancel(cancel)
        name = _member_name(record)
        with member(f"books/{name}", file_size_limit(name)) as (stream, size):
            with (staging / name).open("xb") as target:
                _copy_verified_book(stream, target, size, record["id"], cancel,
                                    check_end=zip_members is not None)
                target.flush()
                os.fsync(target.fileno())
        if cancel is not None:
            cancel.progress(index, len(records))
    return records, last_book_id, shelves, stats


def _stage_archive(library, staging, stream, cancel):
    signature = stream.read(4)
    stream.seek(0)
    if signature == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(_BoundedZipStream(stream)) as archive:
                return _stage_books(library, staging, lambda *args: _zip_member(archive, *args),
                                    cancel, zip_members=archive.namelist())
        except LibraryError:
            raise
        except (zipfile.BadZipFile, KeyError, ValueError, EOFError, NotImplementedError, struct.error) as error:
            raise _invalid() from error

    result = _stage_books(library, staging, lambda *args: _tar_member(stream, *args), cancel)
    terminator = _read_exact(stream, 2 * _BLOCK)
    # Legacy TAR writers may pad the last record with zero bytes.
    padding = stream.read(tarfile.RECORDSIZE)
    if any(terminator) or any(padding) or len(padding) >= tarfile.RECORDSIZE:
        raise _invalid()
    return result


def restore_library(library, source, *, cancel=None, merge=False):
    """Verify every entry before publishing. Merging requires explicit opt-in."""
    check_cancel(cancel)
    with library._lock:
        if library.books_dir.is_symlink():
            raise _invalid()
        if not merge:
            _empty(library)
    source = Path(source).expanduser().resolve(strict=True)
    with _regular_file(source) as (stream, _size), tempfile.TemporaryDirectory(
            dir=library.root, prefix=".restore-") as work:
        staging = Path(work)
        records, last_book_id, shelves, stats = _stage_archive(library, staging, stream, cancel)
        with library._lock:
            check_cancel(cancel)
            if not merge:
                _empty(library)
                additions = records
            else:
                # Take the latest live state after staging. Keep identities of
                # records used by open reader windows and never replace files.
                current = {r["id"]: r for r in library.books}
                additions = [r for r in records if r["id"] not in current]
                repairs = [r for r in records if r["id"] in current
                           and current[r["id"]]["path"] == r["path"]
                           and not Path(r["path"]).exists()]
                records = additions + repairs
                if not records:
                    return 0
                names = {s["name"].casefold() for s in library.shelves}
                combined = list(library.shelves)
                for shelf in shelves:
                    key = shelf["name"].casefold()
                    if key not in names:
                        names.add(key)
                        combined.append(shelf)
                shelves = combined
                stats = library.reading_stats
                last_book_id = library._data.get("last_book_id")
            _publish(library, staging, records, additions, last_book_id, shelves, stats, cancel)
    return len(records)


def _publish(library, staging, records, additions, last_book_id, shelves, stats, cancel):
    directory = os.open(library.books_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    old = library._data
    linked = []
    try:
        for record in records:
            check_cancel(cancel)
            name = _member_name(record)
            try:
                os.link(staging / name, name, dst_dir_fd=directory)
            except FileExistsError:
                # A crash can leave managed files without an index. Reuse
                # only matching content and never unlink it on rollback.
                try:
                    with _regular_file(name, directory=directory) as (stream, size):
                        if size != (staging / name).stat().st_size:
                            raise _invalid()
                        _copy_verified_book(stream, None, size, record["id"], cancel)
                except (LibraryError, OSError) as error:
                    raise LibraryError(_("A different file already exists in the library: {name}. Nothing was overwritten.").format(
                        name=name)) from error
            else:
                linked.append(name)
        os.fsync(directory)
        check_cancel(cancel)
        library._data = old | {"reading_stats": stats, "shelves": shelves,
                               "books": old["books"] + additions, "last_book_id": last_book_id}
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
