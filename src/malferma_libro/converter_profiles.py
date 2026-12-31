"""Named conversion preferences. Never include book metadata or paths."""

import unicodedata

from .epub_converter import ConversionOptions
from .i18n import _

KEY = "epub_profiles"
DEFAULT = ConversionOptions(cover_style="auto")
FIELDS = (
    "document_mode",
    "image_width",
    "jpeg_quality",
    "target_mib",
    "ocr_language",
    "reflow",
    "remove_margins",
    "include_images",
    "cover_style",
    "css_template",
)


def profile_values(options):
    return {key: getattr(options, key) for key in FIELDS}


def _name(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 80
        or not value.isprintable()
    ):
        raise ValueError(_("Enter a profile name of up to 80 characters."))
    return unicodedata.normalize("NFC", value.strip())


class Profiles:
    def __init__(self, library):
        self.library = library
        self.reload()

    def reload(self):
        raw = self.library.settings.get(KEY)
        raw = raw if isinstance(raw, dict) else {}
        items = raw.get("items")
        self.items = {}
        seen = set()
        if isinstance(items, dict):
            for name, data in items.items():
                try:
                    name = _name(name)
                    if not isinstance(data, dict) or name.casefold() in seen:
                        continue
                    values = {k: data[k] for k in FIELDS if k in data}
                    if not values or any(
                        type(v) is not type(getattr(DEFAULT, k))
                        for k, v in values.items()
                    ):
                        continue
                    self.items[name] = ConversionOptions(
                        **(profile_values(DEFAULT) | values)
                    )
                    seen.add(name.casefold())
                except (TypeError, ValueError):
                    continue
        selected = raw.get("selected")
        self.selected = (
            selected if isinstance(selected, str) and selected in self.items else ""
        )

    def _commit(self, items, selected):
        state = {
            "selected": selected,
            "items": {k: profile_values(v) for k, v in items.items()},
        }
        try:
            self.library.update_settings({KEY: state})
        finally:
            self.reload()

    def select(self, name):
        if name and name not in self.items:
            raise ValueError(_("Invalid conversion options."))
        self._commit(self.items, name)

    def save(self, name, options, *, previous=None):
        name = _name(name)
        if previous is not None and previous not in self.items:
            raise ValueError(_("Invalid conversion options."))
        if any(n != previous and n.casefold() == name.casefold() for n in self.items):
            raise ValueError(_("A profile with this name already exists."))
        if name.casefold() == _("Default").casefold():
            raise ValueError(_("A profile with this name already exists."))
        items = dict(self.items)
        if previous and previous != name:
            del items[previous]
        items[name] = ConversionOptions(**profile_values(options))
        self._commit(items, name)

    def delete(self, name):
        items = dict(self.items)
        del items[name]
        self._commit(items, "" if self.selected == name else self.selected)
