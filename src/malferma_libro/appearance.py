"""Reader colours and bundled fonts, usable without GTK or a display."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import math
import os
from pathlib import Path

from .i18n import N_


LOG = logging.getLogger(__name__)

# Built-in choices retain their script fallbacks. Dynamic family names are
# validated and escaped before being placed in CSS.
FONT_FAMILIES = {
    # Translators: shared by font and interface-language choices; keep it neutral.
    "system": (N_("System"), "serif"),
    "notoserif": ("Noto Serif", '"Noto Serif", "Noto Naskh Arabic", "Noto Serif Hebrew", "Noto Serif Ethiopic", serif'),
    "notosans": ("Noto Sans", '"Noto Sans", "Noto Sans Arabic", "Noto Sans Hebrew", "Noto Sans Ethiopic", sans-serif'),
    "liberationserif": ("Liberation Serif", '"Liberation Serif", "Noto Naskh Arabic", "Noto Serif Hebrew", "Noto Serif Ethiopic", serif'),
}

DEFAULT_PAGE_THEME = "default"
PROFILE_PALETTES = {"light": "light", "evening": "sepia", "dark": "dark"}
QUICK_THEMES = (*PROFILE_PALETTES, "user", "default")


def reading_profile(mode, saved=None):
    """Validate an independent palette. Missing spacing follows the book style."""
    data = saved if isinstance(saved, dict) else {}
    theme = data.get("theme")
    result = {"theme": theme if theme in ("light", "sepia", "dark") else PROFILE_PALETTES[mode],
              "brightness": 0.88 if mode == "evening" else 1.0, "page_contrast": 100}
    for key, low, high in (("brightness", 0.3, 1), ("page_contrast", 60, 150), ("line_spacing", 1, 2)):
        value = data.get(key)
        if type(value) in (float, int) and low <= value <= high:
            result[key] = round(value) if key == "page_contrast" else value
    return result


def theme_settings(settings):
    """Apply a toolbar palette without overwriting the user's saved appearance."""
    mode = settings.get("quick_theme", "user")
    if mode == "user":
        return settings
    palette = {"theme": "default", "brightness": 1.0, "page_contrast": 100}
    if mode in PROFILE_PALETTES:
        palette = reading_profile(mode, settings.get("reading_profiles", {}).get(mode))
        if settings.get("high_contrast"):
            palette.pop("line_spacing", None)
    scheme = {"default": "system", "sepia": "light"}.get(palette["theme"], palette["theme"])
    return settings | palette | {
        "interface_theme": scheme,
        "reader_page_color": "", "reader_heading_color": "",
        "reader_texture": "none",
    }


PAGE_THEMES = ("system", "light", "sepia", "dark", DEFAULT_PAGE_THEME)
_DEFAULT_SURROUND_COLOR = "#557585"

_PALETTES = {
    "light": ("#faf9f6", "#242424"),
    "sepia": ("#f1e4cc", "#493b2c"),
    "dark": ("#24282d", "#e8e5df"),
    DEFAULT_PAGE_THEME: ("#ffffff", "#242424"),
}
_FONT_DIRECTORY = Path(__file__).parent / "assets" / "fonts"
_LATIN_FONT_FILES = ("NotoSerif-Regular.ttf", "NotoSans-Regular.ttf", "LiberationSerif-Regular.ttf")
_SCRIPT_FONT_FILES = ("NotoNaskhArabic-Regular.ttf", "NotoSansArabic-Regular.ttf",
                      "NotoSerifHebrew-Regular.ttf", "NotoSansHebrew-Regular.ttf",
                      "NotoSerifEthiopic-Regular.ttf", "NotoSansEthiopic-Regular.ttf")
_FONT_FILES = _LATIN_FONT_FILES + _SCRIPT_FONT_FILES


def font_css(key: str) -> str:
    """Return a trusted CSS font-family value, falling back to Noto Serif."""
    from .user_fonts import valid_font_key

    if valid_font_key(key):
        name = key[len("family:"):]
        escaped = "".join(char if char.isalnum() or char in " -_" else f"\\{ord(char):x} " for char in name)
        return f'"{escaped}", serif'
    if not isinstance(key, str) or key not in FONT_FAMILIES:
        key = "notoserif"
    return FONT_FAMILIES[key][1]


def reader_theme(key: str, desktop_dark: bool) -> str:
    """Resolve the book page palette without changing the application theme.

    The desktop preference is supplied by the caller independently of a forced
    light or dark application window. A saved page choice therefore survives
    changes to the surrounding interface.
    """
    if isinstance(key, str) and key in _PALETTES:
        return key
    return "dark" if desktop_dark else "light"


def _brightness(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 1.0
    try:
        result = float(value)
    except OverflowError:
        return 1.0
    if not math.isfinite(result):
        return 1.0
    return max(0.3, min(1.0, result))


def _dim(colour: str, brightness: float) -> str:
    # Work in linear light instead of scaling sRGB bytes: 50% brightness means
    # half the emitted luminance and retains the intended colour balance.
    channels = []
    for offset in (1, 3, 5):
        encoded = int(colour[offset : offset + 2], 16) / 255.0
        linear = encoded / 12.92 if encoded <= 0.04045 else ((encoded + 0.055) / 1.055) ** 2.4
        linear *= brightness
        encoded = 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055
        channels.append(round(encoded * 255))
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def _luminance(colour: str) -> float:
    channels = [int(colour[offset:offset + 2], 16) / 255 for offset in (1, 3, 5)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
              for value in channels]
    return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrasting_text(colour: str) -> str:
    """Choose the higher-contrast text against an opaque sRGB colour."""
    return "#000000" if _luminance(colour) >= 0.179 else "#ffffff"


PAGE_TEXTURES = ("none", "paper", "linen", "parchment", "canvas")
# Tenths of an em. Automatic preserves the book-specific spacing of earlier releases.
PARAGRAPH_GAPS = (-1, *range(21))


def paragraph_pixels(gap, size, leading):
    if gap < 0:
        return max(8, round(size * 0.4)), max(2, leading)
    pixels = round(size * gap / 10)
    return pixels, pixels


def heading_ink(colour, paper, brightness, high_contrast):
    """Retain the chosen hue where possible, without changing the saved swatch."""
    if not colour or high_contrast:
        return None
    ink = _dim(colour, _brightness(brightness))
    level = _luminance(paper)
    target = 0 if level >= 0.179 else 255
    channels = bytes.fromhex(ink[1:])
    for step in range(21):
        candidate = "#" + bytes(round(v + (target - v) * step / 20) for v in channels).hex()
        low, high = sorted((level, _luminance(candidate)))
        if (high + 0.05) >= 4.5 * (low + 0.05):
            return candidate
    return contrasting_text(paper)


def texture_css(texture, ink, high_contrast):
    """Paint the paper once underneath the text, independent of scrolling."""
    if high_contrast or texture not in PAGE_TEXTURES[1:]:
        return ""
    # Only bundled seamless tiles. Their low alpha preserves the page colour
    # and keeps the grain fixed as text scrolls across it.
    tile = Path(__file__).resolve().parent / "assets" / "textures" / f"{texture}.png"
    return (
        f'.reader-spread .text-page-scroll {{ background-image: url("{tile.as_uri()}"); '
        'background-repeat: repeat; background-size: 384px 384px; }\n'
        ".text-page-scroll textview.reader-text, .text-page-scroll textview.reader-text text "
        "{ background-color: transparent; background-image: none; }\n"
    )


# Stable order used by stored quotes: ochre, sage, blue, rose, lavender.
LIGHT_MARKS = ("#eadcae", "#c3dac4", "#c3d6e5", "#e8c9c6", "#d9cce5")
DARK_MARKS = ("#61563b", "#38574a", "#384f65", "#65464c", "#534963")


def quote_swatches(dark):
    # Small dots need more definition than a large area behind text.
    if dark:
        return ("#d5bd80", "#99bda1", "#98b6d2", "#d6a5a4", "#baa7d1")
    return ("#a48439", "#59856a", "#597fa3", "#ac696c", "#886ba3")


def quote_palette(paper, ink):
    """Match the actual dimmed page, independently of the desktop theme."""
    level = _luminance(paper)
    dark = level < 0.179
    palette = DARK_MARKS if dark else LIGHT_MARKS
    # Carry some of the paper tint into the marker. With midtone paper,
    # move away from its brightness so even a matching hue stays visible.
    base = 40 if dark else 250
    # On a grey or coloured midtone, a darker mark on light paper (or
    # vice versa) could approach the ink. Reverse the direction there.
    lighten = level < 0.045 or 0.179 <= level < 0.49
    result = []
    for pigment in palette:
        channels = []
        for i in (1, 3, 5):
            tint = int(paper[i:i+2], 16) - base
            value = int(pigment[i:i+2], 16) + round(tint * 0.24)
            channels.append(min(255, max(0, value)))
        fill = "#" + bytes(channels).hex()
        target = (level + 0.05) * (1.22 if lighten else 1 / 1.22) - 0.05
        direction = 1 if lighten else -1
        while direction * (_luminance(fill) - target) < 0:
            channels = [max(0, min(255, v + direction * 3)) for v in channels]
            fill = "#" + bytes(channels).hex()
        low, high = sorted((_luminance(fill), _luminance(ink)))
        text = ink if (high + 0.05) / (low + 0.05) >= 4.5 else contrasting_text(fill)
        result.append((fill, text))
    return result


def reading_palette(theme, brightness, high_contrast, page_colour="", surround_colour="", contrast=100):
    background, foreground = reader_colors(theme, brightness, high_contrast)
    if page_colour and not high_contrast:
        background = _dim(page_colour, _brightness(brightness))
        foreground = contrasting_text(background)
    # The area outside the paper has its own colour, independent of page styles.
    surround = surround_colour or _DEFAULT_SURROUND_COLOR
    if not high_contrast and contrast != 100:
        if contrast < 100:
            target, blend = background, (100 - contrast) / 100
        else:
            target = _dim(contrasting_text(background), _brightness(brightness))
            blend = (contrast - 100) / 50
        foreground = "#" + "".join(
            f"{round(int(foreground[i:i + 2], 16) * (1 - blend) + int(target[i:i + 2], 16) * blend):02x}"
            for i in (1, 3, 5)
        )
    return background, foreground, surround


def reader_colors(theme: str, brightness: float, high_contrast: bool = False) -> tuple[str, str]:
    """Return page background and text colours at a clamped page brightness.

    The caller resolves the system theme to light or dark. Unknown theme keys
    use the light palette. This changes the reader only, never hardware screen
    brightness or colours in other applications. High contrast uses pure white
    and black, independent of page dimming, to retain maximum text contrast.
    The saved palette and brightness remain available when it is disabled.
    """
    if high_contrast is True:
        return ("#000000", "#ffffff") if theme == "dark" else ("#ffffff", "#000000")
    palette = _PALETTES.get(theme, _PALETTES["light"]) if isinstance(theme, str) else _PALETTES["light"]
    amount = _brightness(brightness)
    return _dim(palette[0], amount), _dim(palette[1], amount)


def register_fonts() -> bool:
    """Register packaged fonts with the current process before Pango starts.

    Fontconfig application fonts are process-local. No files are installed in
    the user's font directory and no system font cache is modified. Missing
    fontconfig or font files leave GTK's ordinary font fallback available.
    """
    try:
        library_path = ctypes.util.find_library("fontconfig")
        if not library_path:
            LOG.warning("Fontconfig is unavailable; using system font fallbacks")
            return False
        fontconfig = ctypes.CDLL(library_path)
        fontconfig.FcConfigGetCurrent.argtypes = []
        fontconfig.FcConfigGetCurrent.restype = ctypes.c_void_p
        fontconfig.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fontconfig.FcConfigAppFontAddFile.restype = ctypes.c_int
        fontconfig.FcConfigBuildFonts.argtypes = [ctypes.c_void_p]
        fontconfig.FcConfigBuildFonts.restype = ctypes.c_int
        config = fontconfig.FcConfigGetCurrent()
        if not config:
            LOG.warning("Fontconfig could not open its current configuration")
            return False
        from .user_fonts import custom_font_files

        fontconfig.FcConfigAppFontClear.argtypes = [ctypes.c_void_p]
        fontconfig.FcConfigAppFontClear.restype = None
        fontconfig.FcConfigAppFontClear(config)
        success = True
        paths = [*(_FONT_DIRECTORY / name for name in _FONT_FILES), *custom_font_files()]
        for path in paths:
            if not path.is_file() or not fontconfig.FcConfigAppFontAddFile(config, os.fsencode(path)):
                LOG.warning("Could not register bundled reader font: %s", path)
                success = False
        if not fontconfig.FcConfigBuildFonts(config):
            LOG.warning("Fontconfig could not rebuild application fonts")
            return False
        return success
    except (AttributeError, OSError, ValueError):
        LOG.warning("Bundled fonts could not be registered; using system font fallbacks", exc_info=True)
        return False
