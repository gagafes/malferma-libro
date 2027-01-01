"""Local book library with managed copies and atomic, recoverable metadata."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
import unicodedata
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from .appearance import DEFAULT_PAGE_THEME, PAGE_TEXTURES, PAGE_THEMES, PARAGRAPH_GAPS, PROFILE_PALETTES, QUICK_THEMES, reading_profile
from .i18n import _, N_, INTERFACE_LANGUAGE_CODES, LANGUAGE_CHOICES, SPEECH_LANGUAGE_CODES
from .navigation_history import normalize_history
from .reading_styles import normalize_style
from .shortcuts import normalize_custom_shortcuts
from .tasks import check_cancel

if TYPE_CHECKING:
    from .books import Book


SCHEMA_VERSION = 1
GUTENBERG_CATALOG_NAME = "Project Gutenberg"
GUTENBERG_CATALOG_URL = "https://www.gutenberg.org/ebooks/search.opds/"
BUILTIN_CATALOGS = (
    ("gutenberg_catalog_initialized", GUTENBERG_CATALOG_NAME, GUTENBERG_CATALOG_URL),
    ("wikisource_catalog_initialized", "Wikisource (English)",
     "https://ws-export.wmcloud.org/opds/en/Ready_for_export.xml"),
    ("unglue_catalog_initialized", "Unglue.it", "https://unglue.it/api/opds/"),
    ("manybooks_catalog_initialized", "ManyBooks", "https://manybooks.net/opds"),
    ("fireside_folio_catalog_initialized", "Fireside Folio", "https://firesidefolio.com/opds/catalog"),
    ("ebooks_gratuits_catalog_initialized", "Ebooks libres et gratuits", "https://www.ebooksgratuits.com/opds/"),
    ("textos_info_catalog_initialized", "textos.info", "https://www.textos.info/catalogo.atom"),
    ("wolne_lektury_catalog_initialized", "Wolne Lektury", "https://wolnelektury.pl/opds/"),
    ("bokselskap_catalog_initialized", "Bokselskap",
     "https://www.bokselskap.no/wp-content/themes/bokselskap/tekster/opds/root.xml"),
)
FONT_SIZE_MIN, FONT_SIZE_MAX = 12, 96
READER_WIDTH_MIN, READER_WIDTH_MAX = 480, 2400
READER_MARGIN_MAX = 80
DOCUMENT_FIT_MODES = ("width", "page")
DOCUMENT_ROTATIONS = (0, 90, 180, 270)
LINE_SPACING_MIN, LINE_SPACING_MAX = 1.0, 2.0
READER_ELEMENTS = frozenset({
    "open", "contents", "navigation", "title", "search", "bookmarks", "appearance", "fullscreen", "page_layout", "rotation",
    "converter", "notes", "note_previous", "note_next", "link_back", "link_forward", "history", "auto_scroll", "accessibility",
    "sidebar_title", "sidebar_groups", "sidebar_notes", "slider", "page_count", "percentage", "narration", "sleep_timer",
})
PANEL_SIZE_LIMITS = {
    "reader_header_height": (18, 80),
    "reader_sidebar_width": (148, 360),
    "reader_footer_height": (20, 80),
}
PAGE_TURN_DURATIONS_US = {"off": 0, "fast": 240_000, "smooth": 380_000, "slow": 540_000}

DEFAULT_SETTINGS = {
    "page_turn_animation": "smooth",
    "font_size": 20,
    "auto_scroll_speed": 14,
    "theme": DEFAULT_PAGE_THEME,
    "quick_theme": "user",
    "reading_profiles": {},
    "reader_page_color": "",
    "reader_heading_color": "",
    "reader_texture": "none",
    "reading_style": normalize_style(None),
    "paragraph_gap": -1,
    "reader_surround_color": "",
    "rotation_direction": "clockwise",
    "interface_theme": "system",
    "interface_language": "system",
    "icon_theme": "system",
    "reader_width": 760,
    "pages_per_view": 1,
    "auto_page_layout": False,
    "auto_hide_windowed": False,
    "auto_text_layout": False,
    "text_hyphenation": False,
    "reader_margin": 20,
    "paragraph_indent": 0,
    "justify_text": False,
    "hidden_reader_elements": [],
    "reader_header_height": 32,
    "reader_sidebar_width": 176,
    "reader_footer_height": 36,
    "font_family": "notoserif",
    "brightness": 1.0,
    "page_contrast": 100,
    "high_contrast": False,
    "bold_text": False,
    "line_spacing": 1.2,
    "mouse_gestures": True,
    "reopen_last_book": True,
    "auto_hide_header": True,
    "auto_hide_footer": True,
    "close_to_tray": False,
    "last_catalog_url": "",
    "catalog_pins": [],
    "catalog_recent": [],
    "catalog_grid": False,
    "speech_rate": 180,
    "speech_language": "auto",
    "speech_voice": "auto",
    "shortcut_mode": "default",
    "custom_shortcuts": {},
}


def _recent_paths(paths):
    for path in paths[:20] if isinstance(paths, list) else ():
        if not isinstance(path, list) or not 1 <= len(path) <= 12:
            continue
        try:
            if all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair)
                   and len(pair[0]) <= 2048 and not urlsplit(pair[0]).query and not urlsplit(pair[0]).fragment
                   and _catalog_url(pair[0]) == pair[0] for pair in path):
                yield [[url, name[:160]] for url, name in path]
        except ValueError:
            continue


def _normalize_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Fill optional settings without discarding books from older libraries."""
    legacy_hyphenation = settings.get("auto_text_layout") is True
    settings = {"text_hyphenation": legacy_hyphenation} | settings
    settings = DEFAULT_SETTINGS | settings
    profiles = settings["reading_profiles"]
    settings["reading_profiles"] = {
        mode: reading_profile(mode, profiles[mode]) for mode in PROFILE_PALETTES
        if isinstance(profiles, dict) and isinstance(profiles.get(mode), dict)
    }
    pins = settings["catalog_pins"]
    settings["catalog_pins"] = [x for x in pins if isinstance(x, str)] if isinstance(pins, list) else []
    settings["catalog_grid"] = settings["catalog_grid"] is True
    settings["catalog_recent"] = list(_recent_paths(settings["catalog_recent"]))
    if type(settings["font_size"]) is not int or settings["font_size"] <= 0:
        raise LibraryError(_("Invalid font size."))
    scroll_speed = settings["auto_scroll_speed"]
    settings["auto_scroll_speed"] = (max(8, min(160, scroll_speed)) if type(scroll_speed) is int
                                     else DEFAULT_SETTINGS["auto_scroll_speed"])
    settings["font_size"] = max(FONT_SIZE_MIN, min(FONT_SIZE_MAX, settings["font_size"]))
    for key, allowed in (
        ("page_turn_animation", PAGE_TURN_DURATIONS_US),
        ("theme", PAGE_THEMES),
        ("quick_theme", QUICK_THEMES),
        ("reader_texture", PAGE_TEXTURES),
        ("rotation_direction", {"clockwise", "counterclockwise"}),
        ("interface_theme", {"system", "light", "dark"}),
        ("interface_language", INTERFACE_LANGUAGE_CODES),
        # Old elementary preferences migrate to the desktop's native icons.
        ("icon_theme", {"system"}),
        ("speech_language", SPEECH_LANGUAGE_CODES),
        ("shortcut_mode", {"default", "custom"}),
    ):
        if not isinstance(settings[key], str) or settings[key] not in allowed:
            settings[key] = "en" if key == "interface_language" else DEFAULT_SETTINGS[key]
    settings["reading_style"] = normalize_style(settings["reading_style"])
    gap = settings["paragraph_gap"]
    if type(gap) is not int or gap not in PARAGRAPH_GAPS:
        settings["paragraph_gap"] = DEFAULT_SETTINGS["paragraph_gap"]
    for key in ("reader_page_color", "reader_surround_color", "reader_heading_color"):
        value = settings[key]
        settings[key] = value.lower() if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else ""
    from .user_fonts import valid_font_key

    font = settings["font_family"]
    if not isinstance(font, str) or (font not in {"system", "notoserif", "notosans", "liberationserif"} and not valid_font_key(font)):
        settings["font_family"] = DEFAULT_SETTINGS["font_family"]
    width = settings["reader_width"]
    settings["reader_width"] = max(READER_WIDTH_MIN, min(READER_WIDTH_MAX, width)) if type(width) is int else DEFAULT_SETTINGS["reader_width"]
    indent = settings["paragraph_indent"]
    settings["paragraph_indent"] = min(120, max(0, indent)) if type(indent) is int else 0
    for key in ("justify_text", "high_contrast", "bold_text", "mouse_gestures", "reopen_last_book", "auto_hide_header", "auto_hide_footer", "close_to_tray"):
        if type(settings[key]) is not bool:
            settings[key] = DEFAULT_SETTINGS[key]
    pages = settings["pages_per_view"]
    settings["pages_per_view"] = 2 if type(pages) is int and pages in (2, 3) else 1
    if settings.pop("centered_page", False) is True:
        settings["pages_per_view"] = 1
        settings["auto_page_layout"] = False
    hidden = settings["hidden_reader_elements"]
    settings["hidden_reader_elements"] = (
        sorted({key for key in hidden if isinstance(key, str) and key in READER_ELEMENTS})
        if isinstance(hidden, list) else []
    )
    for key, (minimum, maximum) in PANEL_SIZE_LIMITS.items():
        value = settings[key]
        settings[key] = max(minimum, min(maximum, value)) if type(value) is int else DEFAULT_SETTINGS[key]
    for key in ("auto_page_layout", "auto_hide_windowed", "auto_text_layout", "text_hyphenation"):
        if type(settings[key]) is not bool:
            settings[key] = DEFAULT_SETTINGS[key]
    margin = settings["reader_margin"]
    settings["reader_margin"] = (max(0, min(READER_MARGIN_MAX, margin))
                                 if type(margin) is int else DEFAULT_SETTINGS["reader_margin"])
    line_spacing = settings["line_spacing"]
    try:
        valid_line_spacing = type(line_spacing) in (int, float) and math.isfinite(line_spacing)
    except OverflowError:
        valid_line_spacing = False
    settings["line_spacing"] = (
        max(LINE_SPACING_MIN, min(LINE_SPACING_MAX, line_spacing))
        if valid_line_spacing else DEFAULT_SETTINGS["line_spacing"]
    )
    brightness = settings["brightness"]
    # JSON permits nonfinite numbers in Python, but the UI must never receive
    # NaN/Infinity, booleans, or coercions of arbitrary strings.
    try:
        valid_brightness = type(brightness) in (int, float) and math.isfinite(brightness)
    except OverflowError:
        valid_brightness = False
    settings["brightness"] = max(0.3, min(1.0, brightness)) if valid_brightness else DEFAULT_SETTINGS["brightness"]
    contrast = settings["page_contrast"]
    settings["page_contrast"] = max(60, min(150, contrast)) if type(contrast) is int else 100
    rate = settings["speech_rate"]
    settings["speech_rate"] = max(80, min(450, rate)) if type(rate) is int else DEFAULT_SETTINGS["speech_rate"]
    voice = settings["speech_voice"]
    if not isinstance(voice, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", voice):
        settings["speech_voice"] = "auto"
    settings["custom_shortcuts"] = normalize_custom_shortcuts(settings["custom_shortcuts"])
    return settings


class LibraryError(ValueError):
    """A library cannot safely be loaded or updated."""


class _NewerSchema(LibraryError):
    pass


class _PublishedWriteError(OSError):
    """A replacement succeeded, but syncing its directory failed."""

    def __init__(self, error: OSError):
        super().__init__(*error.args)
        self.filename = error.filename
        self.filename2 = error.filename2


class _CommittedSaveError(_PublishedWriteError):
    """The primary already contains the changed in-memory library."""


def _position(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(_("The position in the book must be a nonnegative integer."))
    return value


READING_STATUSES = frozenset({"unread", "reading", "finished"})


def _percent(value: Any) -> float:
    try:
        valid = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(_("Invalid book metadata."))
    return max(0.0, min(100.0, float(value)))


def _timestamp(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _source_name(name: Any, format_name: str) -> str | None:
    suffixes = {".html", ".htm", ".xhtml"} if format_name.casefold() == "html" else (
        {".md", ".markdown"} if format_name.casefold() == "markdown" else set())
    if (suffixes and isinstance(name, str) and 0 < len(name) <= 255 and "/" not in name
            and "\\" not in name and not any(ord(char) < 32 or ord(char) == 127 for char in name)
            and Path(name).suffix.lower() in suffixes):
        return name
    return None


def _book_metadata(book: dict[str, Any]) -> dict[str, Any]:
    """Normalize optional additions without invalidating an older library."""
    result = dict(book)
    if "navigation_history" in book:
        result["navigation_history"] = normalize_history(book["navigation_history"])
    if "reading_style" in book:
        result["reading_style"] = normalize_style(book["reading_style"], book=True)
    if "format_copies" in book:
        copies = book["format_copies"]
        result["format_copies"] = ([v for v in copies if isinstance(v, str) and len(v) <= 128]
                                   if isinstance(copies, list) else [])
    if (book["format"] != "EPUB" or not isinstance(book.get("source_pdf_id"), str)
            or not re.fullmatch("[0-9a-f]{64}", book["source_pdf_id"])):
        result.pop("source_pdf_id", None)
    if "catalog_keys" in book:
        keys = book["catalog_keys"]
        result["catalog_keys"] = [k for k in keys[:8] if isinstance(k, str) and len(k) == 64
                                  and all(c in "0123456789abcdef" for c in k)] if isinstance(keys, list) else []
    if source_name := _source_name(book.get("source_name"), book["format"]):
        result["source_name"] = source_name
    else:
        result.pop("source_name", None)
    default_status = "reading" if book["chapter"] or book["offset"] else "unread"
    status = book.get("reading_status")
    result["reading_status"] = status if isinstance(status, str) and status in READING_STATUSES else default_status
    opened = book.get("last_opened_at", "")
    result["last_opened_at"] = opened if _timestamp(opened) is not None else ""
    try:
        result["progress_percent"] = _percent(book.get("progress_percent", 0.0))
    except ValueError:
        result["progress_percent"] = 0.0
    for flag in ("document_night", "document_continuous"):
        if flag in result and type(result[flag]) is not bool:
            result.pop(flag)
    if "document_rotation" in result or "document_fit" in result:
        result.update(_document_view(book.get("document_fit"), book.get("document_rotation")))
    if "document_scan" in result:
        from .scan_view import normalize_scan
        result["document_scan"] = normalize_scan(result["document_scan"])
    if type(result.get("document_scan_half")) is not int or result.get("document_scan_half") not in (0, 1):
        result.pop("document_scan_half", None)
    return result


def _document_view(fit, rotation):
    return {
        "document_fit": fit if fit in DOCUMENT_FIT_MODES else "width",
        "document_rotation": rotation if type(rotation) is int and rotation in DOCUMENT_ROTATIONS else 0,
    }


def _catalog_url(value: str) -> str:
    value = value.strip()
    if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(_("Enter the full OPDS catalog address: https://example.org/opds."))
    try:
        parsed = urlsplit(value)
        # Accessing port also validates malformed ports, even when none is needed.
        parsed.port
        valid = (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not any(char.isspace() for char in parsed.netloc)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(_("The catalog address must begin with http:// or https:// and contain no password."))
    return value


def _validate_document(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise LibraryError(_("Invalid library file."))
    version = value.get("schema_version")
    if isinstance(version, int) and not isinstance(version, bool) and version > SCHEMA_VERSION:
        raise _NewerSchema(_("The library was created with a newer version of the application. Please update the application."))
    if type(version) is not int or version != SCHEMA_VERSION:
        raise LibraryError(_("Unknown library file version."))
    if not isinstance(value.get("books"), list):
        raise LibraryError(_("Invalid book list."))
    from .reading_stats import valid_stats
    if not valid_stats(value.get("reading_stats", {})):
        raise LibraryError(_("Invalid library file."))
    from .shelves import valid_marks, valid_shelves
    if not valid_shelves(value.get("shelves", [])):
        raise LibraryError(_("Invalid library file."))
    seen = set()
    books = []
    for book in value["books"]:
        if not isinstance(book, dict):
            raise LibraryError(_("Invalid book entry."))
        book_id = book.get("id")
        if not isinstance(book_id, str) or not re.fullmatch(r"[0-9a-f]{64}", book_id) or book_id in seen:
            raise LibraryError(_("Invalid book ID."))
        seen.add(book_id)
        if not all(isinstance(book.get(key), str) for key in ("title", "author", "format", "path", "added_at")):
            raise LibraryError(_("Invalid book metadata."))
        if not os.path.isabs(book["path"]):
            raise LibraryError(_("Invalid book path."))
        _position(book.get("chapter"))
        _position(book.get("offset"))
        if not isinstance(book.get("bookmarks"), list):
            raise LibraryError(_("Invalid bookmark list."))
        bookmarks = []
        for bookmark in book["bookmarks"]:
            if not isinstance(bookmark, dict) or not isinstance(bookmark.get("label"), str):
                raise LibraryError(_("Invalid bookmark."))
            _position(bookmark.get("chapter"))
            _position(bookmark.get("offset"))
            bookmark = dict(bookmark)
            if "note" in bookmark and not isinstance(bookmark["note"], str):
                bookmark["note"] = ""
            if "page" in bookmark and (type(bookmark["page"]) is not int or bookmark["page"] < 1):
                bookmark.pop("page")
            if type(bookmark.get("scan_half")) is not int or bookmark.get("scan_half") not in (0, 1):
                bookmark.pop("scan_half", None)
            bookmarks.append(bookmark)
        if not valid_marks(book):
            raise LibraryError(_("Invalid book metadata."))
        book = _book_metadata(book)
        book["bookmarks"] = bookmarks
        books.append(book)
    settings = value.get("settings")
    if not isinstance(settings, dict):
        raise LibraryError(_("Invalid library settings."))
    settings = _normalize_settings(settings)
    if not isinstance(value.get("catalogs"), list):
        raise LibraryError(_("Invalid catalog list."))
    for catalog in value["catalogs"]:
        if not isinstance(catalog, dict) or not all(isinstance(catalog.get(key), str) for key in ("name", "url")):
            raise LibraryError(_("Invalid catalog."))
        _catalog_url(catalog["url"])
    if not any(item["url"] == settings["last_catalog_url"] for item in value["catalogs"]):
        settings["last_catalog_url"] = ""
    last_book_id = value.get("last_book_id")
    if not isinstance(last_book_id, str) or last_book_id not in seen:
        last_book_id = None
    return value | {"settings": settings, "books": books, "last_book_id": last_book_id}


def _read_document(
    path: Path, warnings: list[tuple[str, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except RecursionError as error:
        raise LibraryError(_("Invalid library file.")) from error
    document = _validate_document(raw)
    previous_language = raw["settings"].get("speech_language")
    names = dict(LANGUAGE_CHOICES)
    if (warnings is not None and isinstance(previous_language, str)
            and previous_language in names and previous_language not in SPEECH_LANGUAGE_CODES):
        warnings.append((
            N_("The read-aloud language “{language}” is no longer supported. Automatic language detection has been selected."),
            {"language": names[previous_language]},
        ))
    return document


def _managed_suffix(record: dict[str, Any], fallback: str) -> str:
    path = Path(record["path"])
    suffix = ".fb2.zip" if path.name.lower().endswith(".fb2.zip") else path.suffix.lower()
    supported = {
        "EPUB": (".epub",), "MOBI": (".mobi",), "FB2": (".fb2", ".fb2.zip"), "TXT": (".txt",),
        "PDF": (".pdf",), "DJVU": (".djvu", ".djv"),
        "HTML": (".html", ".htm", ".xhtml"), "MARKDOWN": (".md", ".markdown"), "CBZ": (".cbz",),
    }.get(record["format"].upper())
    if supported is not None:
        return suffix if suffix in supported else supported[0]
    return suffix or fallback


def _sync_directory(path: Path) -> None:
    """Persist published names before metadata can refer to their files."""
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, data: bytes) -> None:
    temp_path = None
    published = False
    try:
        with tempfile.NamedTemporaryFile(prefix=f".{path.name}-", dir=path.parent, delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        published = True
        temp_path = None
        # Also persist the directory entry after replacement on Linux.
        _sync_directory(path.parent)
    except OSError as error:
        if published:
            raise _PublishedWriteError(error) from error
        raise
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


class Library:
    """A single-process library. Public records are edited by the GUI thread.

    Mutating methods serialize their writes, including imports performed by a
    worker. A second application process must not write the same library.
    """

    def __init__(self, root: Path | None = None):
        if root is None:
            from .paths import user_data_directory

            root = user_data_directory()
        self.root = Path(root).expanduser().resolve()
        self.books_dir = self.root / "books"
        self.downloads_dir = self.root / "downloads"
        self.path = self.root / "library.json"
        self.backup_path = self.root / "library.json.bak"
        self._lock = threading.RLock()
        self._validated_primary: bytes | None = None
        self._warnings: list[tuple[str, dict[str, Any]]] = []
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.books_dir.mkdir(exist_ok=True, mode=0o700)
        self.downloads_dir.mkdir(exist_ok=True, mode=0o700)
        self._data: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "books": [],
            "settings": _normalize_settings({}),
            "catalogs": [],
        }
        if not self.path.exists() and self.backup_path.exists():
            # A missing primary is recoverable too: do not silently start an
            # empty library while a saved book list and positions still exist.
            try:
                self._data = _read_document(self.backup_path, self._warnings)
            except _NewerSchema:
                raise
            except (ValueError, UnicodeError):
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                preserved = self.root / f"library.json.corrupt-{stamp}"
                shutil.copy2(self.backup_path, preserved)
                self._warnings.append((N_("The library file is damaged. The original file was preserved: {preserved}"), {"preserved": preserved}))
                self._warnings.append((N_("An empty library was created. Book files remain in the books folder and can be imported again."), {}))
            else:
                self._warnings.append((N_("The book list and settings were restored from the latest backup."), {}))
        elif self.path.exists():
            try:
                self._data = _read_document(self.path, self._warnings)
            except _NewerSchema:
                raise
            except (ValueError, UnicodeError):
                # Leave the original in place until the next successful save;
                # preserve a separate copy even if recovery is unavailable.
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                preserved = self.root / f"library.json.corrupt-{stamp}"
                shutil.copy2(self.path, preserved)
                self._warnings.append((N_("The library file is damaged. The original file was preserved: {preserved}"), {"preserved": preserved}))
                try:
                    self._data = _read_document(self.backup_path, self._warnings)
                except _NewerSchema:
                    raise
                except (ValueError, UnicodeError, FileNotFoundError):
                    self._warnings.append((N_("An empty library was created. Book files remain in the books folder and can be imported again."), {}))
                else:
                    self._warnings.append((N_("The book list and settings were restored from the latest backup."), {}))

        # Older releases wrote False for every profile, even without a
        # preference change. Switch existing readers once, then honor opt-out.
        if self._data.get("resume_on_start_migrated") is not True:
            if self._data.get("last_book_id"):
                self.settings["reopen_last_book"] = True
            self._data["resume_on_start_migrated"] = True

        # Record each built-in separately so later additions preserve removals.
        catalog_urls = {item["url"].rstrip("/") for item in self.catalogs}
        for marker, name, url in BUILTIN_CATALOGS:
            if self._data.get(marker) is not True:
                if url.rstrip("/") not in catalog_urls:
                    self.catalogs.append({"name": name, "url": url})
                self._data[marker] = True

    @property
    def warnings(self) -> list[str]:
        # The saved interface language is applied after library recovery.
        return [_(message).format(**values) for message, values in self._warnings]

    @property
    def warning(self) -> str | None:
        warnings = self.warnings
        return "\n".join(warnings) if warnings else None

    @property
    def books(self) -> list[dict[str, Any]]:
        return self._data["books"]

    @property
    def settings(self) -> dict[str, Any]:
        return self._data["settings"]

    @property
    def catalogs(self) -> list[dict[str, str]]:
        return self._data["catalogs"]

    def save(self) -> None:
        with self._lock:
            # Persist normalized optional values as well as keeping the live
            # settings dictionary safe for subsequent UI updates.
            document = _validate_document(self._data)
            self.settings.update(document["settings"])
            self._data["last_book_id"] = document["last_book_id"]
            for book, normalized in zip(self.books, document["books"]):
                # Public records and bookmarks are held by open GUI controls.
                # Normalize their optional fields without replacing identities.
                for key in ("reading_status", "last_opened_at", "progress_percent"):
                    book[key] = normalized[key]
                for bookmark, normalized_mark in zip(book["bookmarks"], normalized["bookmarks"]):
                    if "note" in normalized_mark:
                        bookmark["note"] = normalized_mark["note"]
                    if "page" not in normalized_mark:
                        bookmark.pop("page", None)
            serialized = (json.dumps(self._data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            # Never replace a known-good backup with damaged metadata.
            try:
                previous = self.path.read_bytes()
                # Bytes published by this instance have already passed the
                # same validation. Reparse external replacements/corruption,
                # but avoid a second whole-library JSON decode on each save.
                if previous != self._validated_primary:
                    _validate_document(json.loads(previous))
            except _NewerSchema:
                # Another version may have replaced the primary since this
                # instance opened it. Never downgrade that document on save.
                raise
            except (ValueError, UnicodeError, RecursionError, FileNotFoundError):
                pass
            else:
                _atomic_write(self.backup_path, previous)
            try:
                _atomic_write(self.path, serialized)
            except _PublishedWriteError as error:
                self._validated_primary = serialized
                # Keep live records aligned with the primary after publication.
                # A caller must still see the durability error, but rolling its
                # mutation back would make a later save erase committed data.
                raise _CommittedSaveError(error) from error
            self._validated_primary = serialized

    def update_settings(self, changes: dict[str, Any]) -> None:
        """Normalize and save one preference change under the metadata lock.

        GUI callbacks must use this method instead of editing ``settings``
        before ``save``: an import worker could otherwise replace a freshly
        selected value with its older normalization snapshot. Failures before
        publication restore the previous values without replacing the public
        dictionary. A post-publication durability error keeps committed values.
        """
        with self._lock:
            previous = dict(self.settings)
            normalized = _normalize_settings(previous | changes)
            # Widget notifications also fire when a preference is unchanged.
            # Avoid serializing/fsyncing the whole library for those events.
            if normalized == previous:
                return
            self.settings.clear()
            self.settings.update(normalized)
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                self.settings.clear()
                self.settings.update(previous)
                raise

    def find(self, book_id: str) -> dict[str, Any] | None:
        with self._lock:
            return next((book for book in self.books if book["id"] == book_id), None)

    def filtered_books(
        self, query: str = "", status: str = "all", sort: str = "recent",
    ) -> list[dict[str, Any]]:
        """Return records in a deterministic order without mutating the library."""
        if status != "all" and status not in READING_STATUSES:
            raise ValueError(_("Invalid book metadata."))
        if sort not in {"recent", "author", "title", "added"}:
            raise ValueError(_("Invalid book metadata."))

        def text(value: str) -> str:
            return unicodedata.normalize("NFC", value).casefold()

        needle = text(query.strip())
        with self._lock:
            books = [book for book in self.books
                     if (status == "all" or book.get("reading_status", "unread") == status)
                     and (not needle or any(needle in text(book[key]) for key in ("title", "author", "format")))]

            def key(book: dict[str, Any]) -> tuple[Any, ...]:
                title, author = text(book["title"]), text(book["author"])
                if sort == "author":
                    return author, title, book["id"]
                if sort == "title":
                    return title, author, book["id"]
                added = _timestamp(book["added_at"])
                by_added = (added is None, -(added if added is not None else 0.0), title, author, book["id"])
                if sort == "added":
                    return by_added
                opened = _timestamp(book.get("last_opened_at"))
                # An actually opened book precedes never-opened imports,
                # including pre-epoch dates or malformed legacy added_at.
                return (opened is None, -(opened if opened is not None else 0.0), *by_added)

            books.sort(key=key)
            return books

    def last_opened_book(self) -> dict[str, Any] | None:
        with self._lock:
            last = self.find(self._data.get("last_book_id"))
            if last is not None:
                return last
            return next((book for book in self.filtered_books()
                         if _timestamp(book.get("last_opened_at")) is not None), None)

    def mark_opened(self, book_id: str, pages=None) -> None:
        """Remember a successful opening; imports alone never replace it."""
        with self._lock:
            book = self._require_book(book_id)
            previous = dict(book)
            had_last = "last_book_id" in self._data
            previous_last = self._data.get("last_book_id")
            if pages is not None:
                book["pages"] = pages
            book["last_opened_at"] = datetime.now(timezone.utc).isoformat()
            if book.get("reading_status", "unread") == "unread":
                book["reading_status"] = "reading"
            self._data["last_book_id"] = book_id
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                book.clear()
                book.update(previous)
                if had_last:
                    self._data["last_book_id"] = previous_last
                else:
                    self._data.pop("last_book_id", None)
                raise

    @property
    def shelves(self):
        return self._data.get("shelves", [])

    @property
    def reading_stats(self):
        return self._data.get("reading_stats", {})

    def record_acquisition(self, book_id, key):
        with self._lock:
            keys = self._require_book(book_id).get("catalog_keys", [])
            if key not in keys:
                self.save_feature(book_id, "catalog_keys", [key, *keys[:7]])

    def save_feature(self, book_id, key, value):
        if key not in (("favorite", "quotes", "collections", "catalog_keys", "document_night", "document_continuous", "document_scan", "reading_style") if book_id else ("shelves", "reading_stats")):
            raise ValueError(key)
        if key == "reading_style":
            value = normalize_style(value, book=True)
        if key == "document_scan":
            from .scan_view import normalize_scan
            value = normalize_scan(value)
        with self._lock:
            target = self._require_book(book_id) if book_id else self._data
            previous = target.get(key)
            target[key] = value
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                if previous is None:
                    target.pop(key)
                else:
                    target[key] = previous
                raise

    def set_reading_status(self, book_id: str, status: str) -> None:
        if not isinstance(status, str) or status not in READING_STATUSES:
            raise ValueError(_("Invalid book metadata."))
        with self._lock:
            book = self._require_book(book_id)
            previous = book.get("reading_status", "unread")
            if previous == status:
                return
            book["reading_status"] = status
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                book["reading_status"] = previous
                raise

    def remove_book(self, book_id: str) -> None:
        """Remove the record and, for an app-managed book, its private copy."""
        with self._lock:
            book = self._require_book(book_id)
            path = Path(book["path"])
            managed = (path.parent == self.books_dir
                       and path.name == book_id + _managed_suffix(book, "")
                       and not any(other is not book and Path(other["path"]) == path for other in self.books))
            directory = None
            if managed and not self.books_dir.is_symlink():
                try:
                    directory = os.open(self.books_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                except FileNotFoundError:
                    pass
            try:
                position = self.books.index(book)
                previous_last = self._data.get("last_book_id")
                self.books.pop(position)
                try:
                    self.save()
                except _CommittedSaveError:
                    raise
                except Exception:
                    self.books.insert(position, book)
                    self._data["last_book_id"] = previous_last
                    raise
                # Publish metadata first. A failed save must leave the book
                # readable, and a failed unlink leaves a recoverable orphan.
                if directory is not None:
                    try:
                        os.unlink(path.name, dir_fd=directory)
                    except FileNotFoundError:
                        pass
                    else:
                        os.fsync(directory)
            finally:
                if directory is not None:
                    os.close(directory)

    def import_book(self, path: Path, book: Book | None = None) -> dict[str, Any]:
        """Import a snapshot, optionally trusting metadata supplied by a caller."""
        record, content = self._import_book(path, book)
        self._cache_book_cover(record, content)
        return record

    def import_verified_epub(self, path: Path, summary: dict, *, cancel=None):
        """Commit a generated EPUB already opened in the isolated converter.

        Bind the metadata to the exact SHA-256 verified by the child. No
        untrusted input is allowed to bypass normal parsing through this path.
        """
        from .books import Book
        digest = summary.get("sha256")
        pages = summary.get("pages")
        title, author = summary.get("title"), summary.get("author")
        if (not isinstance(digest, str) or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
                or type(pages) is not int or not 1 <= pages <= 1_000_000
                or not isinstance(title, str) or not isinstance(author, str)
                or len(title) > 4096 or len(author) > 4096
                or Path(path).suffix.casefold() != ".epub"):
            raise ValueError(_("Invalid converted EPUB metadata."))
        book = Book(title, author, [], "EPUB")
        origin = summary.get("source_pdf_id")
        if isinstance(origin, str) and re.fullmatch("[0-9a-f]{64}", origin):
            book.source_pdf_id = origin
        record, _content = self._import_book(path, book, cancel=cancel,
                                             verified_digest=digest, verified_pages=pages)
        return record

    def import_book_with_content(self, path: Path, *, cancel: Any = None) -> tuple[dict[str, Any], Book]:
        """Return a managed record and content parsed from the same snapshot.

        Copying and parsing run without the metadata lock. GUI imports should
        use this method instead of parsing the original, which could change
        between reading its metadata and copying its bytes.
        """
        record, book = self._import_book(path, cancel=cancel)
        if book.format.casefold() != record["format"].casefold():
            # Content hashes intentionally ignore filenames. A duplicate may
            # arrive with another supported suffix (e.g. FB2 XML as TXT), but
            # its chapter indices must match the format saved in the library.
            # Parse the managed copy outside the metadata lock in that case.
            from .books import load_book

            options = {"cancel": cancel} if cancel is not None else {}
            if source_name := record.get("source_name"):
                options["source_name"] = source_name
            book = load_book(record["path"], **options)
        if book.pdf_document is not None:
            book.pdf_document = book.pdf_document.with_path(record["path"])
        if book.djvu_document is not None:
            book.djvu_document = book.djvu_document.with_path(record["path"])
        if book.cbz_document is not None:
            book.cbz_document = book.cbz_document.with_path(record["path"])
        self._cache_book_cover(record, book)
        return record, book

    def _cache_book_cover(self, record: dict[str, Any], book: Book) -> None:
        """A disposable cover cache must never undo a committed book import."""
        cover = getattr(book, "cover", None)
        if cover is None:
            return
        from .covers import CoverCache

        try:
            CoverCache(self.root / "covers").store(record["id"], cover)
        except OSError:
            # The managed book and its metadata are already durable. A full
            # disk or unwritable image cache simply leaves a placeholder.
            pass

    def _import_book(self, path: Path, book: Book | None = None, *, cancel: Any = None,
                     verified_digest=None, verified_pages=None) -> tuple[dict[str, Any], Book]:
        from .books import file_size_limit, file_size_error, load_book

        check_cancel(cancel)
        source = Path(path).expanduser().resolve(strict=True)
        if not source.is_file():
            raise ValueError(_("Select a book file."))
        limit = file_size_limit(source)
        if source.stat().st_size > limit:
            raise ValueError(file_size_error(source))
        suffix = ".fb2.zip" if source.name.lower().endswith(".fb2.zip") else source.suffix.lower()
        staging = None
        temporary = None
        try:
            digest = hashlib.sha256()
            # Preserve the original basename while parsing: TXT files and
            # books without metadata use it as their displayed title.
            staging = Path(tempfile.mkdtemp(dir=self.books_dir, prefix=".import-"))
            temporary = staging / source.name
            copied = 0
            # Validate the opened object, not only the earlier pathname: a
            # download/sync process can replace a selected file before this
            # worker opens it. Nonblocking open avoids hanging on a swapped
            # FIFO; refusing a new final symlink preserves the resolved choice.
            descriptor = os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "rb") as incoming, temporary.open("xb") as output:
                details = os.fstat(incoming.fileno())
                if not stat.S_ISREG(details.st_mode):
                    raise ValueError(_("Select a book file."))
                if details.st_size > limit:
                    raise ValueError(file_size_error(source))
                while chunk := incoming.read(min(1024 * 1024, limit - copied + 1)):
                    check_cancel(cancel)
                    copied += len(chunk)
                    # Enforce the budget during copying as well: a regular file
                    # can grow after the initial size check, even with metadata
                    # already supplied by a caller.
                    if copied > limit:
                        raise ValueError(file_size_error(source))
                    digest.update(chunk)
                    output.write(chunk)
                check_cancel(cancel)
                output.flush()
                os.fsync(output.fileno())
            book_id = digest.hexdigest()
            if verified_digest is not None and book_id != verified_digest:
                raise ValueError(_("The converted EPUB changed before import."))
            if book is None:
                with self._lock:
                    existing = self.find(book_id)
                    parse_suffix = _managed_suffix(existing, suffix) if existing is not None else suffix
                if parse_suffix != suffix:
                    # A known digest keeps its saved interpretation, including
                    # compressed FB2, even if the incoming file was renamed.
                    canonical = staging / (source.stem + parse_suffix)
                    temporary = temporary.rename(canonical)
                options = {"cancel": cancel} if cancel is not None else {}
                if existing and (source_name := existing.get("source_name")):
                    options["source_name"] = source_name
                book = load_book(temporary, **options)
            check_cancel(cancel)
            with self._lock:
                # This is the last cancellation boundary. A completed commit
                # must be delivered to the caller, even if Cancel arrives next.
                check_cancel(cancel)
                existing = self.find(book_id)
                if existing is not None:
                    if book.source_pdf_id and existing["format"] == "EPUB" and not existing.get("source_pdf_id"):
                        existing["source_pdf_id"] = book.source_pdf_id
                        try:
                            self.save()
                        except _CommittedSaveError:
                            raise
                        except Exception:
                            existing.pop("source_pdf_id", None)
                            raise
                    # Repair a missing managed copy when the user imports it again.
                    managed = Path(existing["path"])
                    if not managed.is_file():
                        managed = self.books_dir / (book_id + _managed_suffix(existing, suffix))
                        os.replace(temporary, managed)
                        _sync_directory(self.books_dir)
                        temporary = None
                        previous_path = existing["path"]
                        existing["path"] = str(managed)
                        try:
                            self.save()
                        except _CommittedSaveError:
                            raise
                        except Exception:
                            existing["path"] = previous_path
                            raise
                    if (not existing.get("source_name")
                            and (source_name := _source_name(source.name, existing["format"]))):
                        existing["source_name"] = source_name
                        try:
                            self.save()
                        except _CommittedSaveError:
                            raise
                        except Exception:
                            existing.pop("source_name", None)
                            raise
                    return existing, book
                managed = self.books_dir / (book_id + suffix)
                os.replace(temporary, managed)
                _sync_directory(self.books_dir)
                temporary = None
                from .reading_state import ReadingProgressIndex
                record = {
                    "pages": verified_pages if verified_pages is not None else ReadingProgressIndex.from_book(book).reference_pages[-1],
                    "id": book_id,
                    "title": book.title.strip() or source.stem,
                    "author": book.author,
                    "format": book.format,
                    "path": str(managed),
                    "added_at": datetime.now(timezone.utc).isoformat(),
                    "chapter": 0,
                    "offset": 0,
                    "bookmarks": [],
                    "reading_status": "unread",
                    "last_opened_at": "",
                    "progress_percent": 0.0,
                }
                if book.format == "EPUB" and book.source_pdf_id:
                    record["source_pdf_id"] = book.source_pdf_id
                if source_name := _source_name(source.name, book.format):
                    record["source_name"] = source_name
                self.books.append(record)
                try:
                    self.save()
                except _CommittedSaveError:
                    raise
                except Exception:
                    self.books.remove(record)
                    # Keep the managed book: metadata failure must never delete
                    # the only available copy, including a recovered orphan.
                    raise
                return record, book
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            if staging is not None:
                staging.rmdir()

    def _require_book(self, book_id: str) -> dict[str, Any]:
        book = self.find(book_id)
        if book is None:
            raise KeyError(_("Book not found: {book_id}").format(book_id=book_id))
        return book

    def update_progress(self, book_id: str, chapter: int, offset: int) -> None:
        with self._lock:
            chapter, offset = _position(chapter), _position(offset)
            book = self._require_book(book_id)
            if (book["chapter"], book["offset"]) != (chapter, offset):
                previous = book["chapter"], book["offset"]
                book.update(chapter=chapter, offset=offset)
                try:
                    self.save()
                except _CommittedSaveError:
                    raise
                except Exception:
                    book.update(chapter=previous[0], offset=previous[1])
                    raise

    def update_document_view(self, book_id: str, fit: str, rotation: int) -> None:
        with self._lock:
            book = self._require_book(book_id)
            changes = _document_view(fit, rotation)
            if all(book.get(key) == value for key, value in changes.items()):
                return
            previous = dict(book)
            book.update(changes)
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                book.clear()
                book.update(previous)
                raise

    def update_reading_progress(self, book_id: str, chapter: int, offset: int, percent: float, *, scan_half=None, continuous=None, history=None) -> None:
        """Persist a position and its display progress in one transaction.

        Reaching the final position does not silently mark a book as finished:
        the user's explicit reading status is independent of current position.
        """
        chapter, offset, percent = _position(chapter), _position(offset), _percent(percent)
        with self._lock:
            book = self._require_book(book_id)
            previous = book["chapter"], book["offset"], book.get("progress_percent", 0.0)
            previous_half = book.get("document_scan_half")
            half = scan_half if type(scan_half) is int and scan_half in (0, 1) else previous_half
            previous_continuous = book.get("document_continuous")
            adopt_continuous = continuous is True and previous_continuous is None
            previous_history = book.get("navigation_history")
            updated = normalize_history(history) if history is not None else previous_history
            if (previous == (chapter, offset, percent) and previous_half == half and not adopt_continuous
                    and (updated or {}) == (previous_history or {})):
                return
            if updated:
                book["navigation_history"] = updated
            else:
                book.pop("navigation_history", None)
            book.update(chapter=chapter, offset=offset, progress_percent=percent)
            if half is not None:
                book["document_scan_half"] = half
            if adopt_continuous:
                book["document_continuous"] = True
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                book.update(chapter=previous[0], offset=previous[1], progress_percent=previous[2])
                if previous_history is None:
                    book.pop("navigation_history", None)
                else:
                    book["navigation_history"] = previous_history
                if previous_half is None:
                    book.pop("document_scan_half", None)
                else:
                    book["document_scan_half"] = previous_half
                if adopt_continuous:
                    book.pop("document_continuous", None)
                raise

    def merge_format_marks(self, target, transfer):
        """One transaction. Existing annotations, including edited notes, win."""
        with self._lock:
            if self.find(target["id"]) is not target:
                return
            marks = list(target["bookmarks"])
            quotes = list(target.get("quotes", []))
            positions = {(m["chapter"], m["offset"]) for m in marks}
            seen = set(target.get("format_copies", ()))
            for mark in transfer.bookmarks:
                if mark.get("paired_key") in seen:
                    continue
                key = mark["chapter"], mark["offset"]
                if key not in positions:
                    marks.append(mark)
                    positions.add(key)
                    if "paired_key" in mark:
                        seen.add(mark["paired_key"])
            for quote in transfer.quotes:
                if quote.get("paired_key") in seen:
                    continue
                a = quote["start"]
                b = a + len(quote["text"])
                if not any(q["chapter"] == quote["chapter"] and "box" not in q
                           and q["start"] < b and a < q["start"] + len(q["text"]) for q in quotes):
                    quotes.append(quote)
                    if "paired_key" in quote:
                        seen.add(quote["paired_key"])
            if marks == target["bookmarks"] and quotes == target.get("quotes", []):
                return
            previous = dict(target)
            target.update(bookmarks=marks, quotes=quotes, format_copies=sorted(seen))
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                target.clear()
                target.update(previous)
                raise

    def add_bookmark(
        self, book_id: str, chapter: int, offset: int, label: str, *, note: str = "", page: int | None = None, scan_half=None,
    ) -> None:
        if not isinstance(note, str) or (page is not None and (type(page) is not int or page < 1)):
            raise ValueError(_("Invalid bookmark."))
        bookmark = {"chapter": _position(chapter), "offset": _position(offset), "label": str(label).strip()}
        if note.strip():
            bookmark["note"] = note.strip()
        if page is not None:
            bookmark["page"] = page
        if type(scan_half) is int and scan_half in (0, 1):
            bookmark["scan_half"] = scan_half
        with self._lock:
            book = self._require_book(book_id)
            bookmarks = book["bookmarks"]
            existing = next((mark for mark in bookmarks
                             if (mark["chapter"], mark["offset"], mark.get("scan_half")) == (chapter, offset, bookmark.get("scan_half"))), None)
            if existing is not None:
                previous = dict(existing)
                existing.update(bookmark)
                if existing == previous:
                    return
                try:
                    self.save()
                except _CommittedSaveError:
                    raise
                except Exception:
                    existing.clear()
                    existing.update(previous)
                    raise
                return
            bookmarks.append(bookmark)
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                bookmarks.pop()
                raise

    def edit_bookmark(self, book_id: str, index: int, note: str) -> None:
        if not isinstance(note, str):
            raise ValueError(_("Invalid bookmark."))
        with self._lock:
            _position(index)
            bookmark = self._require_book(book_id)["bookmarks"][index]
            previous = dict(bookmark)
            if note.strip():
                bookmark["note"] = note.strip()
            else:
                bookmark.pop("note", None)
            if bookmark == previous:
                return
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                bookmark.clear()
                bookmark.update(previous)
                raise

    def remove_bookmark(self, book_id: str, index: int) -> None:
        with self._lock:
            _position(index)
            bookmarks = self._require_book(book_id)["bookmarks"]
            bookmark = bookmarks.pop(index)
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                bookmarks.insert(index, bookmark)
                raise

    def add_catalog(self, name: str, url: str) -> None:
        name, url = name.strip(), _catalog_url(url)
        if not name:
            raise ValueError(_("Enter a catalog name."))
        with self._lock:
            if any(catalog["url"] == url for catalog in self.catalogs):
                raise ValueError(_("This catalog has already been added."))
            self.catalogs.append({"name": name, "url": url})
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                self.catalogs.pop()
                raise

    def remove_catalog(self, index: int) -> None:
        with self._lock:
            _position(index)
            catalog = self.catalogs.pop(index)
            previous = self.settings["last_catalog_url"]
            if previous == catalog["url"]:
                self.settings["last_catalog_url"] = ""
            try:
                self.save()
            except _CommittedSaveError:
                raise
            except Exception:
                self.settings["last_catalog_url"] = previous
                self.catalogs.insert(index, catalog)
                raise
