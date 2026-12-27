"""Read DRM-free Mobipocket books through a bounded native conversion."""

import os
from pathlib import Path
import stat
import subprocess
import tempfile

from .books import BookError, MAX_FILE_BYTES, _Archive, _epub, file_size_error
from .i18n import _
from .native_process import find_native_tool, native_process_cancellation, run_native_command
from .tasks import check_cancel


class _MobiArchive(_Archive):
    def read(self, name: str, *, limit=None) -> bytes:
        data = super().read(name) if limit is None else super().read(name, limit=limit)
        if data.endswith(b"\0"):
            # Palm records can pad images to a four-byte boundary. Pass only
            # zero padding after an image terminator through this adapter;
            # the ordinary EPUB image validators still validate every byte.
            suffix_length = len(data[-3:]) - len(data[-3:].rstrip(b"\0"))
            end = len(data) - suffix_length
            if (data.startswith(b"\xff\xd8") and data[end - 2:end] == b"\xff\xd9"
                    or data.startswith(b"\x89PNG\r\n\x1a\n") and data[end - 8:end] == b"IEND\xaeB`\x82"):
                return data[:end]
        return data


def load_mobi(path: Path, *, cancel=None, for_conversion=False):
    """Use the EPUB reader for converted chapters, covers and illustrations."""
    with tempfile.TemporaryDirectory(prefix="reader-mobi-") as temporary:
        root = Path(temporary)
        source = root / "book.mobi"
        original = path.resolve(strict=True)
        with os.fdopen(os.open(original, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            details = os.fstat(stream.fileno())
            if not stat.S_ISREG(details.st_mode):
                raise BookError(_("The specified path is not a file"))
            if details.st_size > MAX_FILE_BYTES:
                raise BookError(file_size_error(path))
            header = stream.read(78)
            if len(header) != 78 or header[60:68] not in {b"BOOKMOBI", b"TEXtREAd"}:
                raise BookError(_("This file is not a MOBI book."))
            record_count = int.from_bytes(header[76:78], "big")
            first = int.from_bytes(stream.read(4), "big")
            if not record_count or not 78 + 8 * record_count <= first <= details.st_size - 16:
                raise BookError(_("This file is not a MOBI book."))
            stream.seek(first + 12)
            if int.from_bytes(stream.read(2), "big"):
                raise BookError(_("This MOBI book is protected by DRM."))
            stream.seek(0)
            with source.open("wb") as target:
                remaining = MAX_FILE_BYTES
                while True:
                    check_cancel(cancel)
                    data = stream.read(min(1024 * 1024, remaining + 1))
                    if not data:
                        break
                    if len(data) > remaining:
                        raise BookError(file_size_error(path))
                    target.write(data)
                    remaining -= len(data)
        engine = find_native_tool("mobitool")
        if engine is None:
            raise BookError(_("MOBI support requires libmobi-tools."))
        try:
            with native_process_cancellation(cancel):
                result = run_native_command(
                    [engine, "-e", "-o", str(root), str(source)],
                    timeout=45, cwd=root, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
        except subprocess.TimeoutExpired as error:
            raise BookError(_("Reading the MOBI book timed out.")) from error
        except FileNotFoundError as error:
            raise BookError(_("MOBI support requires libmobi-tools.")) from error
        if result.returncode == 127:
            raise BookError(_("MOBI support requires libmobi-tools."))
        converted = root / "book.epub"
        if result.returncode or not converted.is_file():
            raise BookError(_("Could not open this MOBI book. The file may be damaged or protected by DRM."))
        check_cancel(cancel)
        book = _epub(converted, cancel=cancel, archive_type=_MobiArchive, for_conversion=for_conversion)
        if book.title == converted.stem:
            book.title = path.stem
        book.format = "MOBI"
        return book
