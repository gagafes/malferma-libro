"""Shared, offline help and legal text for the CLI and the GTK interface."""

from __future__ import annotations

from importlib.resources import files

from . import APP_NAME, __version__
from .i18n import N_, resolve_language, translation_for


MANUAL_LANGUAGES = ("ru", "en", "de", "uk")


def _document(name: str) -> str:
    return files(__package__).joinpath("assets", "docs", name).read_text(encoding="utf-8")


def manual_language(language: str = "system") -> str:
    """Resolve manual language from the CLI environment or an interface code.

    The interface has more translations than the complete manual. A locale
    without its own manual gets English, without consulting GUI preferences.
    """
    resolved = resolve_language(language)
    return resolved if resolved in MANUAL_LANGUAGES else "en"


def manual_text(language: str = "system") -> str:
    """Read a complete bundled manual without opening a browser or GUI."""
    code = manual_language(language)
    return _document("MANUAL.md" if code == "ru" else f"MANUAL.{code}.md")


def license_text() -> str:
    """Return the unabridged GNU GPL v3 text distributed with the code."""
    return _document("LICENSE")


def short_help(language: str = "system") -> str:
    """Return CLI help with the manual's supported languages and fallback."""
    message = N_("""{APP_NAME} {__version__} — EPUB, MOBI, FB2, TXT, HTML/XHTML, Markdown, PDF, DjVu and CBZ reader

Usage: malferma-libro [OPTIONS] [--] [FILE ...]

  -h, --help       Show this help without starting the graphical interface
      --manual     Print the full manual for the locale (English fallback)
      --manual=CODE Manual language: ru, en, de or uk
      --license    Print the full GNU GPL v3 license text in the terminal
      --version    Print application name and version
      --           Treat all following arguments as filenames

Examples:
  malferma-libro "Book with spaces.epub" "Another book.fb2"
  malferma-libro -- -book.txt
  malferma-libro --manual
  malferma-libro --manual=en

The manual is also available in the application menu, with F1 by default,
and in man malferma-libro.
""")
    return translation_for(manual_language(language)).gettext(message).format(
        APP_NAME=APP_NAME, __version__=__version__,
    )
