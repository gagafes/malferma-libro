"""Lazy DjVuLibre streaming decoder with a command-line compatibility path.

Page indices are zero based. Only self-contained single-page or bundled DjVu
files are accepted: indirect multi-file books need to be bundled before import.
The decoder sees an isolated copy so included components cannot read nearby
files. Original page images are retained; text is optional and needs a text layer.
"""

from __future__ import annotations

from collections import OrderedDict
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import tempfile
import threading
import zlib

from .view_cache import raster_budget
from .i18n import _
from .decoder_session import Session
from .native_process import find_native_tool, run_native_command


MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_PAGES = 10_000
MAX_RENDER_DIMENSION = 4096
MAX_RENDER_PIXELS = 12 * 1024 * 1024
MAX_TEXT_BYTES = 16 * 1024 * 1024
MAX_INFO_BYTES = 256 * 1024
MAX_IMAGE_BYTES = 64 * 1024 * 1024
PROCESS_TIMEOUT = 30


def _engine_help() -> str:
    return _("To read DjVu, install the djvulibre-bin package: sudo apt install djvulibre-bin.")


class DjvuError(ValueError):
    """A DjVu document is unreadable, unsupported or exceeds a resource limit."""


def _local_file(path: Path | str) -> tuple[Path, os.stat_result]:
    try:
        resolved = Path(path).expanduser().resolve(strict=True)
        details = resolved.stat()
    except (OSError, ValueError, RuntimeError) as exc:
        raise DjvuError(_("Could not open the DjVu file")) from exc
    if not stat.S_ISREG(details.st_mode):
        raise DjvuError(_("Select a regular DjVu file"))
    if not 0 < details.st_size <= MAX_FILE_BYTES:
        raise DjvuError(_("The DjVu file is empty or exceeds the 64 MiB size limit"))
    return resolved, details


def _validate_container(data: bytes) -> None:
    """Check IFF bounds and reject indirect or path-based component references."""
    if len(data) < 16 or data[:8] != b"AT&TFORM":
        raise DjvuError(_("The file is not a DjVu document"))
    end = 12 + int.from_bytes(data[8:12], "big")
    if end < 16 or end > len(data) or len(data) - end > 1:
        raise DjvuError(_("The DjVu file structure is damaged"))
    kind = data[12:16]
    if kind not in (b"DJVU", b"DJVM"):
        raise DjvuError(_("Unsupported DjVu document type"))
    bundled = kind == b"DJVM"
    directories = 0
    pages = 0
    chunks = 0

    def walk(start: int, limit: int, form: bytes, depth: int = 0) -> None:
        nonlocal directories, pages, chunks
        if depth > 8:
            raise DjvuError(_("The DjVu document structure is too complex"))
        has_info = False
        if form == b"DJVU":
            pages += 1
            if pages > MAX_PAGES:
                raise DjvuError(_("The DjVu must contain no more than {max_pages} pages").format(max_pages=MAX_PAGES))
        position = start
        while position < limit:
            chunks += 1
            if chunks > 200_000 or position + 8 > limit:
                raise DjvuError(_("The DjVu file structure is damaged"))
            tag = data[position:position + 4]
            length = int.from_bytes(data[position + 4:position + 8], "big")
            body = position + 8
            tail = body + length
            if tail > limit:
                raise DjvuError(_("The DjVu file structure is damaged"))
            if tag == b"FORM":
                if length < 4 or data[body:body + 4] not in (b"DJVU", b"DJVI", b"THUM"):
                    raise DjvuError(_("Unsupported DjVu document structure"))
                walk(body + 4, tail, data[body:body + 4], depth + 1)
            elif tag == b"DIRM":
                directories += 1
                if not bundled or depth != 0 or length < 3 or not data[body] & 0x80:
                    raise DjvuError(
                        _("Multi-file DjVu documents are not supported. First combine the book into one file using djvmcvt -b.")
                    )
                count = int.from_bytes(data[body + 1:body + 3], "big")
                version = data[body] & 0x7f
                if version not in (0, 1):
                    raise DjvuError(_("Unsupported DjVu directory version"))
                stride = 7 if version == 0 else 4
                if count < 1 or length < 3 + count * stride:
                    raise DjvuError(_("The DjVu page directory is damaged"))
                for entry in range(count):
                    at = body + 3 + entry * stride
                    offset = int.from_bytes(data[at:at + 4], "big")
                    if offset < 16 or offset + 12 > end or data[offset:offset + 4] != b"FORM":
                        raise DjvuError(_("The DjVu page directory is damaged"))
            elif tag == b"INFO" and form == b"DJVU":
                if length < 5 or not all(struct.unpack(">HH", data[body:body + 4])):
                    raise DjvuError(_("Invalid DjVu page dimensions"))
                has_info = True
            elif tag == b"INCL":
                reference = data[body:tail].rstrip(b"\x00")
                if (
                    not bundled or not reference or reference in (b".", b"..")
                    or any(character in reference for character in (b"/", b"\\", b":", b"\x00"))
                ):
                    raise DjvuError(_("DjVu documents with external files are not supported"))
            position = tail + (length & 1)
        if position > limit + 1 or (form == b"DJVU" and not has_info):
            raise DjvuError(_("The DjVu page structure is damaged"))

    walk(16, end, kind)
    if (bundled and directories != 1) or not pages:
        raise DjvuError(_("No valid page directory was found in the DjVu"))


def _engine(name: str) -> str:
    if program := find_native_tool(name):
        return program
    raise DjvuError(_engine_help())


def _run(
    path: Path, name: str, arguments: list[str], *, limit: int = MAX_INFO_BYTES,
    output: str | None = None,
) -> bytes:
    """Run one bounded native operation on an isolated validated document copy."""
    source, _details = _local_file(path)
    try:
        with source.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise DjvuError(_("The DjVu file exceeds the 64 MiB size limit"))
        _validate_container(data)
        environment = os.environ.copy()
        environment["LC_ALL"] = "C.UTF-8"
        with tempfile.TemporaryDirectory(prefix="djvu-decode-") as directory:
            document = Path(directory) / "document.djvu"
            document.write_bytes(data)
            command = [_engine(name), *arguments, str(document)]
            rendered = Path(directory) / output if output else None
            if rendered is not None:
                command.append(str(rendered))
            with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
                try:
                    result = run_native_command(
                        command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                        cwd=directory, timeout=PROCESS_TIMEOUT, check=False, env=environment,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise DjvuError(_("DjVu processing timed out")) from exc
                except FileNotFoundError as exc:
                    raise DjvuError(_engine_help()) from exc
                if result.returncode:
                    raise DjvuError(_("Could not read the DjVu: the file is damaged or has an unsupported structure"))
                if rendered is not None:
                    if not rendered.is_file() or rendered.stat().st_size > limit:
                        raise DjvuError(_("The DjVu page image exceeds the size limit"))
                    return rendered.read_bytes()
                if stdout.tell() > limit:
                    raise DjvuError(_("The DjVu page data exceeds the size limit"))
                stdout.seek(0)
                return stdout.read(limit + 1)
    except DjvuError:
        raise
    except (OSError, ValueError, RuntimeError) as exc:
        raise DjvuError(_("Could not process the DjVu. ") + _engine_help()) from exc


def _metadata_fields(data: bytes) -> dict[str, str]:
    fields = {}
    for line in data.decode("utf-8", errors="replace").splitlines():
        match = re.fullmatch(r'\s*([\w-]+)\s+"((?:[^"\\]|\\.)*)"\s*', line)
        if not match:
            continue
        raw = match.group(2).encode("utf-8")
        value = re.sub(
            rb'\\([0-7]{1,3}|.)',
            lambda item: bytes([int(item.group(1), 8) & 255])
            if re.fullmatch(rb'[0-7]{1,3}', item.group(1))
            else {b"n": b"\n", b"r": b"\r", b"t": b"\t"}.get(item.group(1), item.group(1)),
            raw,
        ).decode("utf-8", errors="replace").strip()
        fields[match.group(1).casefold()] = value
    return fields


def _ppm_rgb(data: bytes):
    """Validate the fallback decoder's P6 raster."""
    position = 0

    def token() -> bytes:
        nonlocal position
        while position < len(data):
            if data[position:position + 1] == b"#":
                newline = data.find(b"\n", position)
                position = newline + 1 if newline >= 0 else len(data)
            elif data[position] in b" \t\r\n\v\f":
                position += 1
            else:
                break
        start = position
        while position < len(data) and data[position] not in b" \t\r\n\v\f#":
            position += 1
        return data[start:position]

    try:
        if token() != b"P6":
            raise ValueError("not RGB PPM")
        width, height, depth = (int(token()) for _index in range(3))
        if (
            not 0 < width <= MAX_RENDER_DIMENSION or not 0 < height <= MAX_RENDER_DIMENSION
            or width * height > MAX_RENDER_PIXELS or depth != 255
            or position >= len(data) or data[position] not in b" \t\r\n\v\f"
        ):
            raise ValueError("invalid PPM geometry")
        position += 2 if data[position:position + 2] == b"\r\n" else 1
        if len(data) - position != width * height * 3:
            raise ValueError("invalid PPM data size")
    except (ValueError, OverflowError) as exc:
        raise DjvuError(_("The DjVu processor produced an invalid page image")) from exc

    return width, height, data[position:]


def _rgb_png(width, height, data):
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    compressor = zlib.compressobj()
    compressed = bytearray()
    stride = width * 3
    for row in range(height):
        at = row * stride
        compressed += compressor.compress(b"\x00" + data[at:at + stride])
    compressed += compressor.flush()
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", bytes(compressed)) + chunk(b"IEND", b"")
    )


class DjvuDocument:
    """A self-contained DjVu with lazy page decoding and bounded raster output.

    Page sizes are native image pixels. ``fit_width`` fits that many output
    pixels across before applying ``scale``. Both options preserve aspect ratio.
    """

    def __init__(self, path: Path | str, *, session=None):
        self.path, details = _local_file(path)
        self._file_size = details.st_size
        self._lock = threading.RLock()
        self._sizes: dict[int, tuple[float, float]] = {}
        self._text: OrderedDict[int, str] = OrderedDict()
        self._links = OrderedDict()
        self._page_ids = None
        self._session = session or Session()
        self._screen = OrderedDict()
        count = self._session.request(self, b'C', 0, 0)
        if count is not None:
            self.page_count = count
            from .djvu_links import _forms, _string
            fields = {}
            for form in _forms(self._annotations(0)):
                if form and form[0] == b"metadata":
                    for pair in form[1:]:
                        if (isinstance(pair, list) and len(pair) == 2
                                and all(isinstance(part, bytes) for part in pair)):
                            fields[pair[0].decode("utf-8", "replace").casefold()] = _string(pair[1]).strip()
        else:
            count = _run(self.path, "djvused", ["-u", "-e", "n"]).decode("ascii", errors="replace").strip()
            try:
                self.page_count = int(count)
            except ValueError as exc:
                raise DjvuError(_("Invalid DjVu page count")) from exc
            if not 1 <= self.page_count <= MAX_PAGES:
                raise DjvuError(_("The DjVu must contain between 1 and {max_pages} pages").format(max_pages=MAX_PAGES))
            fields = _metadata_fields(
                _run(self.path, "djvused", ["-u", "-e", "select 1; print-meta"])
            )
        self.title = fields.get("title", "") or self.path.stem
        self.author = fields.get("author", "") or fields.get("authors", "")

    def with_path(self, path: Path | str) -> DjvuDocument:
        """Reuse metadata for the caller's identical managed copy without a CLI."""
        target, details = _local_file(path)
        if details.st_size != self._file_size:
            raise DjvuError(_("DjVu copying was not completed: the book's size changed"))
        relocated = object.__new__(type(self))
        relocated.path = target
        relocated._file_size = self._file_size
        relocated.title, relocated.author = self.title, self.author
        relocated.page_count = self.page_count
        with self._lock:
            relocated._sizes = dict(self._sizes)
            relocated._text = OrderedDict(self._text)
            relocated._links = OrderedDict(self._links)
            relocated._page_ids = self._page_ids
        # with_path is called for the identical managed copy. Reuse the
        # validated immutable stream, including DjVuLibre's shared dictionary.
        relocated._session = self._session
        relocated._screen = OrderedDict()
        relocated._lock = threading.RLock()
        return relocated

    def _check_index(self, index: int) -> None:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < self.page_count:
            raise DjvuError(_("DjVu page number out of range"))

    def prepare_page(self, index: int) -> None:
        """Hint the opening page from the loader thread; never wait for pixels."""
        if 0 <= index < self.page_count:
            try:
                self._session.request(self, b'P', index, 0)
            except DjvuError:
                # A failed hint must not prevent a regular render from retrying.
                pass

    def page_size(self, index: int) -> tuple[float, float]:
        self._check_index(index)
        with self._lock:
            size = self._sizes.get(index)
        if size is None:
            raw = self._session.request(self, b'S', index, 8)
            if raw is not None:
                size = struct.unpack("!II", raw)
                if not all(0 < value <= 65535 for value in size):
                    raise DjvuError(_("Could not determine the DjVu page dimensions"))
                with self._lock:
                    self._sizes[index] = size
                return size
            result = _run(self.path, "djvused", ["-u", "-e", f"select {index + 1}; size"])
            match = re.search(rb"width\s*=\s*(\d+)\s+height\s*=\s*(\d+)", result)
            if not match or not all(0 < int(value) <= 65_535 for value in match.groups()):
                raise DjvuError(_("Could not determine the DjVu page dimensions"))
            size = tuple(float(value) for value in match.groups())
            rotation = re.search(rb"\brotation\s*=\s*(\d+)", result)
            if rotation and int(rotation.group(1)) % 2:
                size = size[1], size[0]
            with self._lock:
                self._sizes[index] = size
        return size

    def _annotations(self, index):
        data = self._session.request(self, b'A', index, MAX_INFO_BYTES)
        if data is None:
            return _run(self.path, "djvused", ["-u", "-e", f"select {index + 1}; print-merged-ant"])
        return data

    def page_links(self, index: int):
        """Read merged page/link annotations in reader coordinates."""
        from .djvu_links import parse_links

        self._check_index(index)
        with self._lock:
            if index in self._links:
                self._links.move_to_end(index)
                return self._links[index]
        data = self._annotations(index)
        result = parse_links(data, index, self.page_count, self.page_size(index), self._page_index_for_id) if data.strip() else ()
        with self._lock:
            self._links[index] = result
            while len(self._links) > 8:
                self._links.popitem(last=False)
        return result

    def _page_index_for_id(self, identifier):
        with self._lock:
            if self._page_ids is None:
                try:
                    raw = self._session.request(self, b'I', 0, 2 * 1024 * 1024)
                    if raw is not None:
                        mapping = json.loads(raw)
                        if not isinstance(mapping, dict):
                            return None
                        self._page_ids = {name: n for name, n in mapping.items()
                                          if type(n) is int and 0 <= n < self.page_count}
                        return self._page_ids.get(identifier)
                    rows = _run(self.path, "djvused", ["-u", "-e", "ls"], limit=2 * 1024 * 1024)
                except (ValueError, RecursionError):
                    # Named targets are optional; retain numeric and web links.
                    rows = b""
                pages, titles = {}, {}
                for line in rows.decode("utf-8", errors="replace").splitlines():
                    if match := re.match(r"^\s*([0-9]{1,5})\s+P\s+[0-9]+\s+(.*)$", line):
                        page = int(match[1]) - 1
                        if 0 <= page < self.page_count:
                            name, separator, title = match[2].partition(" T=")
                            pages[name.strip()] = page
                            if separator and title.strip():
                                titles.setdefault(title.strip(), page)
                self._page_ids = titles | pages
            return self._page_ids.get(identifier)

    def page_text(self, index: int) -> str:
        self._check_index(index)
        with self._lock:
            if index in self._text:
                self._text.move_to_end(index)
                return self._text[index]
        data = self._session.request(self, b'T', index, MAX_TEXT_BYTES)
        if data is None:
            data = _run(self.path, "djvutxt", [f"--page={index + 1}"], limit=MAX_TEXT_BYTES)
        text = data.decode("utf-8", errors="replace").strip()
        with self._lock:
            self._text[index] = text
            self._text.move_to_end(index)
            while len(self._text) > 8:
                self._text.popitem(last=False)
        return text

    def screen_rgb(self, index, *, scale=1.0, fit_width=None):
        self._check_index(index)
        try:
            scale = float(scale)
        except (TypeError, ValueError, OverflowError) as exc:
            raise DjvuError(_("Invalid DjVu zoom")) from exc
        if not math.isfinite(scale) or scale <= 0:
            raise DjvuError(_("DjVu zoom must be a positive number"))
        if fit_width is not None and (
            isinstance(fit_width, bool) or not isinstance(fit_width, int) or fit_width < 1
        ):
            raise DjvuError(_("The DjVu page width must be a positive integer"))
        width, height = self.page_size(index)
        longest, shortest = max(width, height), min(width, height)
        ratio = shortest / longest
        capped = min(MAX_RENDER_DIMENSION, int(math.sqrt(MAX_RENDER_PIXELS / ratio)))
        while capped * max(1, math.ceil(capped * ratio)) > MAX_RENDER_PIXELS:
            capped -= 1
        try:
            factor = scale if fit_width is None else fit_width / width * scale
            desired = longest * factor
        except OverflowError:
            desired = math.inf
        dimension = max(1, min(capped, math.ceil(desired) if desired < capped else capped))
        pixel_width = max(1, math.ceil(dimension * width / longest))
        pixel_height = max(1, math.ceil(dimension * height / longest))
        key = index, pixel_width, pixel_height
        with self._lock:
            if key in self._screen:
                self._screen.move_to_end(key)
                return self._screen[key]
        length = pixel_width * pixel_height * 3
        data = self._session.request(self, b'R', index, length, pixel_width, pixel_height)
        if data is None:
            ppm = _run(
                self.path, "ddjvu",
                ["-format=ppm", f"-page={index + 1}", f"-size={pixel_width}x{pixel_height}",
                 "-aspect=yes", "-mode=color"],
                limit=MAX_IMAGE_BYTES, output="page.ppm",
            )
            return _ppm_rgb(ppm)
        result = pixel_width, pixel_height, data
        budget = raster_budget()
        if length <= budget:
            with self._lock:
                self._screen[key] = result
                while len(self._screen) > 6 or sum(len(entry[2]) for entry in self._screen.values()) > budget:
                    self._screen.popitem(last=False)
        return result

    def render_page(
        self, index: int, output: Path | str, *, scale: float = 1.0, fit_width: int | None = None,
    ) -> Path:
        try:
            target = Path(output).expanduser().resolve()
            if target == self.path:
                raise DjvuError(_("A page image cannot replace the book file"))
            png = _rgb_png(*self.screen_rgb(index, scale=scale, fit_width=fit_width))
            with tempfile.TemporaryDirectory(prefix=".djvu-render-", dir=target.parent) as temporary:
                rendered = Path(temporary) / "page.png"
                rendered.write_bytes(png)
                rendered.replace(target)
        except DjvuError:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            raise DjvuError(_("Could not save the DjVu page image")) from exc
        return target
