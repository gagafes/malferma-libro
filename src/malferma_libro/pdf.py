"""Lazy PDF metadata, text and original-layout rendering through Poppler.

No GTK objects or PDF executable content are evaluated by the reader.  Each
operation invokes a bounded Poppler helper without a shell, for a single
local document and (for text/rendering/link maps) a single requested page.
Page indices are zero based; page sizes use PDF points at 72 points per inch.
Saved reading positions belong to the viewport, not to extracted text offsets.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile
import threading

from .view_cache import raster_budget
from .i18n import _
from .decoder_session import Session
from .native_process import find_native_tool, run_native_command
from .document_links import checked_link


MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_PAGES = 10_000
MAX_RENDER_DIMENSION = 4096
MAX_RENDER_PIXELS = 12 * 1024 * 1024
MAX_TEXT_BYTES = 16 * 1024 * 1024
MAX_INFO_BYTES = 256 * 1024
SCREEN_CACHE_BYTES = 32 * 1024 * 1024
MAX_PNG_BYTES = 64 * 1024 * 1024
PROCESS_TIMEOUT = 30
_PAGE_SIZE = re.compile(
    r"^Page(?:\s+\d+)?\s+size:\s*([\d.+eE-]+)\s+x\s+([\d.+eE-]+)\s+pts\b",
    re.MULTILINE,
)
_PAGE_ROTATION = re.compile(r"^Page(?:\s+\d+)?\s+rot:\s*(-?\d+)", re.MULTILINE)


def _engine_help() -> str:
    return _("To read PDF, install the poppler-utils package: sudo apt install poppler-utils.")


class PdfError(ValueError):
    """A PDF is unreadable, unsupported or exceeds a resource limit."""


class PdfPasswordRequired(PdfError):
    """The PDF requires a password, or the supplied password was rejected."""


@dataclass(frozen=True)
class PdfMetadata:
    title: str
    author: str
    page_count: int


def _local_file(path: Path | str) -> tuple[Path, os.stat_result]:
    try:
        resolved = Path(path).expanduser().resolve(strict=True)
        details = resolved.stat()
    except (OSError, ValueError, RuntimeError) as exc:
        raise PdfError(_("Could not open the PDF file")) from exc
    if not stat.S_ISREG(details.st_mode):
        raise PdfError(_("Select a regular PDF file"))
    if not 0 < details.st_size <= MAX_FILE_BYTES:
        raise PdfError(_("The PDF file is empty or exceeds the 64 MiB size limit"))
    return resolved, details


def _engine(name: str) -> str:
    if program := find_native_tool(name):
        return program
    raise PdfError(_engine_help())


def _run(name: str, arguments: list[str], *, limit: int = MAX_INFO_BYTES) -> bytes:
    """Capture output on disk so an unusually large page cannot fill RAM."""
    environment = os.environ.copy()
    environment["LC_ALL"] = "C"
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            result = run_native_command(
                [_engine(name), *arguments],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                timeout=PROCESS_TIMEOUT,
                check=False,
                env=environment,
            )
        except subprocess.TimeoutExpired as exc:
            raise PdfError(_("PDF processing timed out")) from exc
        except FileNotFoundError as exc:
            raise PdfError(_engine_help()) from exc
        except OSError as exc:
            raise PdfError(_("Could not start the PDF processor. ") + _engine_help()) from exc
        if result.returncode:
            errors.seek(0)
            diagnostic = errors.read(8192).decode("utf-8", errors="replace")
            if "password" in diagnostic.lower():
                raise PdfPasswordRequired(
                    _("The PDF is password protected. Open an unencrypted copy of the book.")
                )
            if "permission" in diagnostic.lower() or "copying of text" in diagnostic.lower():
                raise PdfError(_("The PDF author has disabled text extraction for this document"))
            raise PdfError(_("Could not read the PDF: the file is damaged or has an unsupported structure"))
        if output.tell() > limit:
            raise PdfError(_("The PDF page data exceeds the size limit"))
        output.seek(0)
        return output.read(limit + 1)


def _size_from_info(info: str) -> tuple[float, float]:
    match = _PAGE_SIZE.search(info)
    if not match:
        raise PdfError(_("Could not determine the PDF page dimensions"))
    try:
        width, height = map(float, match.groups())
    except ValueError as exc:
        raise PdfError(_("Invalid PDF page dimensions")) from exc
    if not all(math.isfinite(value) and value > 0 for value in (width, height)):
        raise PdfError(_("Invalid PDF page dimensions"))
    rotation = _PAGE_ROTATION.search(info)
    if rotation and int(rotation.group(1)) % 180:
        width, height = height, width
    return width, height


class PdfDocument:
    """A local PDF with lazy per-page operations and a small text cache.

    ``scale=1`` renders at 72 dpi.  With ``fit_width`` the page first fits that
    many pixels across, then ``scale`` applies zoom.  Both paths retain the
    aspect ratio, page rotation, illustrations and typography, subject to the
    same raster limits.  Text extraction is optional: scans still render.
    """

    def __init__(self, path: Path | str, password: str | None = None):
        self.path, details = _local_file(path)
        self._file_size = details.st_size
        # Bound the actual argv bytes before Poppler sees an R6 password
        # (CVE-2026-107705). Character counts do not bound UTF-8 passwords.
        if password is not None and (
            not isinstance(password, str) or "\x00" in password
            or len(os.fsencode(password)) > 127
        ):
            raise PdfError(_("Invalid PDF password"))
        self._password = password
        self._sizes: dict[int, tuple[float, float]] = {}
        self._rotations: dict[int, int] = {}
        self._session = None
        self._pending_session = None
        self._screen = OrderedDict()
        self._text: OrderedDict[int, str] = OrderedDict()
        self._lock = threading.RLock()
        info = self._info()
        fields = dict(
            (key.strip(), value.strip())
            for line in info.splitlines()
            if ":" in line
            for key, value in [line.split(":", 1)]
        )
        try:
            self.page_count = int(fields.get("Pages", "0"))
        except ValueError as exc:
            raise PdfError(_("Invalid PDF page count")) from exc
        if not 1 <= self.page_count <= MAX_PAGES:
            raise PdfError(_("The PDF must contain between 1 and {max_pages} pages").format(max_pages=MAX_PAGES))
        restrictions = fields.get("Encrypted", "no").lower()
        self.print_allowed = restrictions == "no" or "print:yes" in restrictions
        self.title = fields.get("Title", "").strip() or self.path.stem
        self.author = fields.get("Author", "").strip()
        self._sizes[0] = _size_from_info(info)
        match = _PAGE_ROTATION.search(info)
        self._rotations[0] = int(match.group(1)) % 360 if match else 0

    def with_path(self, path: Path | str) -> PdfDocument:
        """Relocate metadata to the caller's identical managed copy, without CLI.

        The caller has already copied this document's bytes.  Size validation
        catches an incomplete copy; this method deliberately does not reparse
        the PDF or hash a potentially large book on the GTK main thread.
        """
        target, details = _local_file(path)
        if details.st_size != self._file_size:
            raise PdfError(_("PDF copying was not completed: the book's size changed"))
        relocated = object.__new__(type(self))
        relocated.path = target
        relocated._file_size = self._file_size
        relocated._password = self._password
        relocated.print_allowed = self.print_allowed
        relocated.title = self.title
        relocated.author = self.author
        relocated.page_count = self.page_count
        with self._lock:
            relocated._sizes = dict(self._sizes)
            relocated._rotations = dict(self._rotations)
            relocated._text = OrderedDict(self._text)
            # Only transfer an unbound worker, never an open document.
            relocated._session = self._pending_session or Session(pdf=True)
            self._pending_session = None
        relocated._pending_session = None
        relocated._screen = OrderedDict()
        relocated._lock = threading.RLock()
        return relocated

    def _password_arguments(self) -> list[str]:
        return ["-upw", self._password] if self._password is not None else []

    def _info(self, index: int | None = None) -> str:
        arguments = ["-enc", "UTF-8", *self._password_arguments()]
        if index is not None:
            last = min(self.page_count, index + 12) if self._session is not None else index + 1
            arguments.extend(["-f", str(index + 1), "-l", str(last)])
        arguments.append(str(self.path))
        return _run("pdfinfo", arguments).decode("utf-8", errors="replace")

    def _check_index(self, index: int) -> None:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < self.page_count:
            raise PdfError(_("PDF page number out of range"))

    def page_size(self, index: int) -> tuple[float, float]:
        """Return the displayed page width/height in points, including rotation."""
        self._check_index(index)
        with self._lock:
            size = self._sizes.get(index)
        if size is None:
            info = self._info(index)
            # Amortize pdfinfo while preserving intrinsic rotation (not
            # exposed by Poppler.Page in the supported GI versions).
            if self._session is not None:
                rows = {}
                for line in info.splitlines():
                    match = re.match(r"^Page\s+(\d{1,5})\s+(?:size|rot):", line)
                    if match and index < int(match[1]) <= min(index + 12, self.page_count):
                        rows.setdefault(int(match[1]) - 1, []).append(line)
                for page, lines in rows.items():
                    entry = "\n".join(lines)
                    angle = _PAGE_ROTATION.search(entry)
                    if not angle:
                        continue
                    try:
                        dimensions = _size_from_info(entry)
                    except PdfError:
                        continue
                    with self._lock:
                        self._sizes[page] = dimensions
                        self._rotations[page] = int(angle[1]) % 360
                if index in rows:
                    info = "\n".join(rows[index])
            size = _size_from_info(info)
            match = _PAGE_ROTATION.search(info)
            with self._lock:
                self._sizes[index] = size
                self._rotations[index] = int(match.group(1)) % 360 if match else 0
        return size

    def page_rotation(self, index: int) -> int:
        self.page_size(index)
        with self._lock:
            return self._rotations.get(index, 0)

    def page_links(self, index: int) -> tuple:
        """Read one page's clickable regions, without touching its raster."""
        self._check_index(index)
        if self._session is not None:
            try:
                raw = self._session.request(self, b"A", index, 3 * 1024 * 1024)
                if raw is not None:
                    data = json.loads(raw)
                    return tuple(link for fields in data[:256] if (link := checked_link(fields, self.page_count)))
            except (ValueError, TypeError, RecursionError):
                return ()
        with tempfile.TemporaryFile() as request, tempfile.TemporaryFile() as response:
            request.write(json.dumps([index, self._password]).encode())
            request.seek(0)
            try:
                result = run_native_command(
                    [sys.executable, "-I", str(Path(__file__).with_name("pdf_links_worker.py")), str(self.path)],
                    stdin=request, stdout=response, stderr=subprocess.DEVNULL,
                    timeout=8, check=False,
                )
                if result.returncode or response.tell() > 3 * 1024 * 1024:
                    return ()
                response.seek(0)
                data = json.loads(response.read(3 * 1024 * 1024 + 1))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return ()
        if not isinstance(data, list):
            return ()
        return tuple(link for fields in data[:256] if (link := checked_link(fields, self.page_count)))

    def page_text_layout(self, index: int):
        """Get bounded Unicode geometry from the isolated Poppler worker."""
        from .pdf_text_selection import TextLayout, MAX_TEXT_LAYOUT_BYTES

        self._check_index(index)
        if self._session is not None:
            try:
                raw = self._session.request(self, b"T", index, MAX_TEXT_LAYOUT_BYTES)
                if raw is not None:
                    return TextLayout.from_data(json.loads(raw))
            except (ValueError, TypeError, RecursionError):
                return None
        with tempfile.TemporaryFile() as request, tempfile.TemporaryFile() as response:
            request.write(json.dumps([index, self._password]).encode())
            request.seek(0)
            try:
                result = run_native_command(
                    [sys.executable, "-I", str(Path(__file__).with_name("pdf_links_worker.py")),
                     str(self.path), "--text-layout"],
                    stdin=request, stdout=response, stderr=subprocess.DEVNULL,
                    timeout=8, check=False,
                )
                if result.returncode or response.tell() > MAX_TEXT_LAYOUT_BYTES:
                    return None
                response.seek(0)
                return TextLayout.from_data(json.loads(response.read(MAX_TEXT_LAYOUT_BYTES + 1)))
            except (OSError, ValueError, TypeError, RecursionError, subprocess.TimeoutExpired):
                return None

    def page_text(self, index: int) -> str:
        """Extract one page's UTF-8 text, or return empty text for an image scan."""
        self._check_index(index)
        with self._lock:
            if index in self._text:
                self._text.move_to_end(index)
                return self._text[index]
        page = str(index + 1)
        text = _run(
            "pdftotext",
            ["-f", page, "-l", page, "-enc", "UTF-8", "-layout", "-nopgbrk",
             *self._password_arguments(), str(self.path), "-"],
            limit=MAX_TEXT_BYTES,
        ).decode("utf-8", errors="replace").strip()
        with self._lock:
            self._text[index] = text
            self._text.move_to_end(index)
            while len(self._text) > 8:
                self._text.popitem(last=False)
        return text

    def _render_dimension(self, index, scale, fit_width):
        self._check_index(index)
        try:
            scale = float(scale)
        except (TypeError, ValueError, OverflowError) as exc:
            raise PdfError(_("Invalid PDF zoom")) from exc
        if not math.isfinite(scale) or scale <= 0:
            raise PdfError(_("PDF zoom must be a positive number"))
        if fit_width is not None and (
            isinstance(fit_width, bool) or not isinstance(fit_width, int) or fit_width < 1
        ):
            raise PdfError(_("The PDF page width must be a positive integer"))
        width, height = self.page_size(index)
        longest, shortest = max(width, height), min(width, height)
        ratio = shortest / longest
        # Limit dimensions *before* Poppler allocates its page raster, including
        # the short-axis rounding that happens for very unusual page shapes.
        capped = MAX_RENDER_DIMENSION
        if ratio > MAX_RENDER_PIXELS / (MAX_RENDER_DIMENSION * MAX_RENDER_DIMENSION):
            capped = min(capped, int(math.sqrt(MAX_RENDER_PIXELS / ratio)))
        while capped * max(1, math.ceil(capped * ratio)) > MAX_RENDER_PIXELS:
            capped -= 1
        try:
            factor = scale if fit_width is None else (fit_width / width) * scale
            desired = longest * factor
        except OverflowError:
            desired = math.inf
        dimension = max(1, min(capped, math.ceil(desired) if desired < capped else capped))
        return dimension

    def screen_rgb(self, index, *, fit_width, scale, speculative=False, display_size=None):
        """Use the managed viewer's Poppler session, with a bounded PPM fallback."""
        dimension = self._render_dimension(index, scale, fit_width)
        # Round directly to the allocated device pixels. Rounding the long
        # edge up and deriving the short edge can resample glyphs on every frame.
        w, h = self.page_size(index)
        width, height = (max(1, min(dimension, math.ceil(dimension * (side / max(w, h)))))
                         for side in (w, h))
        if display_size is not None:
            dw, dh = display_size
            if (0 < dw <= MAX_RENDER_DIMENSION and 0 < dh <= MAX_RENDER_DIMENSION
                    and dw * dh <= MAX_RENDER_PIXELS):
                width, height = dw, dh
        key = index, dimension, width, height
        with self._lock:
            if key in self._screen:
                self._screen.move_to_end(key)
                return self._screen[key]
        budget = min(SCREEN_CACHE_BYTES, raster_budget())
        if speculative and dimension * dimension * 3 > budget // 2:
            return None
        pixels = None
        if self._session is not None:
            size = width * height * 3
            if size <= MAX_RENDER_PIXELS * 3:
                try:
                    pixels = self._session.request(self, b"R", index, size, width, height)
                except PdfError:
                    # An unsupported Cairo page can still be displayed by Splash.
                    pixels = None
        if pixels is None:
            result = self._ppm_screen(index, dimension)
            size = len(result[2])
        else:
            result = width, height, pixels
        if size <= budget:
            with self._lock:
                self._screen[key] = result
                self._screen.move_to_end(key)
                while len(self._screen) > 6 or sum(len(entry[2]) for entry in self._screen.values()) > budget:
                    self._screen.popitem(last=False)
        return result

    def _ppm_screen(self, index, dimension):
        page = str(index + 1)
        raw = _run("pdftoppm", ["-f", page, "-l", page, "-singlefile", "-cropbox", "-r", "72",
                                "-scale-to", str(dimension), *self._password_arguments(), str(self.path)],
                   limit=MAX_RENDER_PIXELS * 3 + 64)
        # Match exactly the header emitted by pdftoppm. The first pixel may
        # itself contain whitespace and must never be stripped.
        header = re.match(rb"P6\n([0-9]{1,4}) ([0-9]{1,4})\n255\n", raw)
        if not header:
            raise PdfError(_("The PDF processor produced an invalid image"))
        width, height = map(int, header.groups())
        size = width * height * 3
        if not (0 < width <= MAX_RENDER_DIMENSION and 0 < height <= MAX_RENDER_DIMENSION
                and size <= MAX_RENDER_PIXELS * 3 and len(raw) == header.end() + size):
            raise PdfError(_("The PDF processor produced an invalid image"))
        return width, height, raw[header.end():]

    def render_page(
        self, index: int, output: Path | str, *, scale: float = 1.0, fit_width: int | None = None,
    ) -> Path:
        """Atomically write a single bounded PNG; leave existing output on error."""
        dimension = self._render_dimension(index, scale, fit_width)
        try:
            target = Path(output).expanduser().resolve()
            if target == self.path:
                raise PdfError(_("A page image cannot replace the book file"))
            with tempfile.TemporaryDirectory(prefix=".pdf-render-", dir=target.parent) as temporary:
                prefix = Path(temporary) / "page"
                page = str(index + 1)
                _run(
                    "pdftoppm",
                    ["-f", page, "-l", page, "-singlefile", "-png", "-cropbox", "-r", "72",
                     "-scale-to", str(dimension), *self._password_arguments(),
                     str(self.path), str(prefix)],
                )
                rendered = prefix.with_suffix(".png")
                if not rendered.is_file() or not 24 <= rendered.stat().st_size <= MAX_PNG_BYTES:
                    raise PdfError(_("The PDF processor did not produce a page image"))
                with rendered.open("rb") as image:
                    header = image.read(24)
                if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
                    raise PdfError(_("The PDF processor produced an invalid image"))
                pixel_width, pixel_height = struct.unpack(">II", header[16:24])
                if not (
                    0 < pixel_width <= MAX_RENDER_DIMENSION
                    and 0 < pixel_height <= MAX_RENDER_DIMENSION
                    and pixel_width * pixel_height <= MAX_RENDER_PIXELS
                ):
                    raise PdfError(_("The PDF page image exceeds the size limit"))
                rendered.replace(target)
        except PdfError:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            raise PdfError(_("Could not save the PDF page image")) from exc
        return target


def metadata(path: Path | str, password: str | None = None) -> PdfMetadata:
    """Read document metadata without extracting text or rendering any page."""
    document = PdfDocument(path, password)
    return PdfMetadata(document.title, document.author, document.page_count)
