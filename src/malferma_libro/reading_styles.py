"""Resolve typography without rewriting book files or the user's base preferences."""

import math

from .converter_css import PRESETS, parse_css

STYLES = ("default", "classic", "compact", "spacious", "modern", "custom")
BOOK_STYLES = ("inherit", *STYLES)
_RULES = {name: parse_css(css) for name, css in zip(STYLES[1:-1], PRESETS, strict=True)}
CUSTOM_FIELDS = (("spacing", 1, 2, 1.3), ("indent", 0, 3, 1.2), ("gap", 0, 3, 0.2))


def normalize_style(value, *, book=False):
    names = BOOK_STYLES if book else STYLES
    data = value if isinstance(value, dict) else {}
    name = data.get("name")
    result = {"name": name if name in names else names[0]}
    for key, low, high, default in CUSTOM_FIELDS:
        v = data.get(key, default)
        result[key] = v if type(v) in (float, int) and low <= v <= high and math.isfinite(v) else default
    result["justify"] = data.get("justify") is True
    return result


def active_style(settings, record=None):
    local = (record or {}).get("reading_style", {})
    if local.get("name", "inherit") != "inherit":
        return local
    return settings.get("reading_style", {"name": "default"})


def style_rules(style):
    if style["name"] == "custom":
        return {
            "body": {"line-height": str(style["spacing"])},
            "p": {"text-indent": f'{style["indent"]}em', "margin-bottom": f'{style["gap"]}em',
                  "text-align": "justify" if style["justify"] else "start"},
        }
    return _RULES.get(style["name"], {})


def typography(settings, record=None, *, fixed=False):
    rules = {} if fixed else style_rules(active_style(settings, record))
    if not rules:
        return settings
    body, paragraph = rules["body"], rules["p"]
    family = {"serif": "notoserif", "sans-serif": "notosans"}.get(body.get("font-family"), settings["font_family"])
    spacing = float(body["line-height"])
    if settings["high_contrast"]:
        family = settings["font_family"]
        spacing = max(spacing, settings["line_spacing"])
    return settings | {
        "font_family": family,
        "line_spacing": spacing,
        "paragraph_indent": round(settings["font_size"] * float(paragraph["text-indent"][:-2])),
        "paragraph_gap": 10 * float(paragraph["margin-bottom"][:-2]),
        "justify_text": paragraph.get("text-align") == "justify",
    }
