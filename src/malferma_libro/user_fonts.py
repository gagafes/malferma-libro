"""Private reader fonts; no system installation or font cache changes."""
from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import os
from pathlib import Path
import tempfile

from .paths import user_data_directory

MAX_FONT_BYTES = 32 * 1024 * 1024


def valid_font_key(key):
    return (isinstance(key, str) and key.startswith("family:")
            and 0 < len(key[7:]) <= 200 and key[7:].strip() == key[7:]
            and all(ord(char) >= 32 and ord(char) != 127 for char in key[7:]))


def custom_font_files():
    directory = user_data_directory() / "fonts"
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.iterdir()
                  if path.suffix.lower() in {".ttf", ".otf"} and path.is_file() and not path.is_symlink())


def font_file_family(path):
    """Ask Fontconfig to parse the actual font, never trust its extension."""
    library = ctypes.util.find_library("fontconfig")
    if not library:
        raise ValueError("Fontconfig is unavailable")
    fc = ctypes.CDLL(library)
    fc.FcFreeTypeQuery.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    fc.FcFreeTypeQuery.restype = ctypes.c_void_p
    fc.FcPatternGetString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
    fc.FcPatternGetString.restype = ctypes.c_int
    fc.FcPatternDestroy.argtypes = [ctypes.c_void_p]
    fc.FcPatternDestroy.restype = None
    count = ctypes.c_int()
    pattern = fc.FcFreeTypeQuery(os.fsencode(path), 0, None, ctypes.byref(count))
    if not pattern:
        raise ValueError("Invalid TTF/OTF font")
    try:
        name = ctypes.c_char_p()
        if fc.FcPatternGetString(pattern, b"family", 0, ctypes.byref(name)) != 0 or not name.value:
            raise ValueError("Font has no family name")
        family = name.value.decode("utf-8")
        if not valid_font_key("family:" + family):
            raise ValueError("Invalid font family name")
        return family
    finally:
        fc.FcPatternDestroy(pattern)


def import_font(source):
    source = Path(source)
    if source.suffix.lower() not in {".ttf", ".otf"}:
        raise ValueError("Choose a TTF or OTF font")
    with source.open("rb") as stream:
        data = stream.read(MAX_FONT_BYTES + 1)
    if not data or len(data) > MAX_FONT_BYTES:
        raise ValueError("Font must be between 1 byte and 32 MiB")
    directory = user_data_directory() / "fonts"
    directory.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".import-", suffix=source.suffix.lower(), dir=directory)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        family = font_file_family(temporary)
        target = directory / (hashlib.sha256(data).hexdigest() + source.suffix.lower())
        os.replace(temporary, target)
        return family
    finally:
        Path(temporary).unlink(missing_ok=True)


def imported_families():
    result = {}
    for path in custom_font_files():
        try:
            result.setdefault(font_file_family(path), []).append(path)
        except (OSError, ValueError, UnicodeError):
            continue
    return result


def remove_font(family):
    for path in imported_families().get(family, []):
        path.unlink()
