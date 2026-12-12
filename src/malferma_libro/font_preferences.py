"""System font selection and private TTF/OTF import for the reader."""
import gi

gi.require_version("PangoFc", "1.0")
from gi.repository import Gtk, Pango, PangoFc

from .appearance import FONT_FAMILIES, register_fonts
from .live_i18n import localized as _
from .user_fonts import import_font, imported_families, remove_font, valid_font_key


class FontPreferencesMixin:
    def font_choices(self):
        names = {family.get_name() for family in self.get_pango_context().list_families()}
        names.update(imported_families())
        saved = self.library.settings.get("font_family", "notoserif")
        if valid_font_key(saved):
            names.add(saved[7:])
        names = sorted((name for name in names if valid_font_key("family:" + name)), key=str.casefold)
        return [*FONT_FAMILIES, *("family:" + name for name in names)]

    def font_labels(self):
        return [_(FONT_FAMILIES[key][0]) if key in FONT_FAMILIES else key[7:] for key in self.font_keys]

    def refresh_font_choices(self, selected=None):
        previous = self._syncing_preferences
        self._syncing_preferences = True
        try:
            self.font_keys = self.font_choices()
            # Update translated_dropdown's source labels as well as its model.
            from .app import translated_strings
            self.font_selector.set_model(translated_strings(self.font_labels()))
            key = selected or self.library.settings["font_family"]
            self.font_selector.set_selected(self.font_keys.index(key) if key in self.font_keys else 1)
        finally:
            self._syncing_preferences = previous
        self.update_font_preview()

    def update_font_preview(self, *_args):
        if not hasattr(self, "font_preview"):
            return
        index = self.font_selector.get_selected()
        if index >= len(self.font_keys):
            return
        key = self.font_keys[index]
        family = key[7:] if key.startswith("family:") else FONT_FAMILIES[key][1].split(",")[0].strip('"')
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_family_new(family))
        attributes.insert(Pango.attr_size_new(18 * Pango.SCALE))
        self.font_preview.set_attributes(attributes)
        self.remove_font_button.set_sensitive(key.startswith("family:") and key[7:] in imported_families())

    def reload_reader_fonts(self):
        if not register_fonts():
            raise ValueError(_("Could not load reader fonts."))
        font_map = self.get_pango_context().get_font_map()
        if isinstance(font_map, PangoFc.FontMap):
            font_map.config_changed()
        elif font_map is not None:
            font_map.changed()

    def choose_reader_font(self, *_args):
        if getattr(self, "_font_dialog", None) is not None:
            self._font_dialog.show()
            return
        from .app import bind
        chooser = Gtk.FileChooserNative.new(_("Add font…"), self.preferences_window,
            Gtk.FileChooserAction.OPEN, _("Open…"), _("Cancel"))
        bind(chooser, title=_("Add font…"))
        font_filter = Gtk.FileFilter()
        font_filter.set_name("TTF / OTF")
        for pattern in ("*.ttf", "*.otf", "*.TTF", "*.OTF"):
            font_filter.add_pattern(pattern)
        chooser.add_filter(font_filter)
        self._font_dialog = chooser

        def response(dialog, result):
            selected = dialog.get_file() if result == Gtk.ResponseType.ACCEPT else None
            self._font_dialog = None
            dialog.destroy()
            if selected is None:
                return
            try:
                if not selected.get_path():
                    raise ValueError(_("Choose a local TTF or OTF file."))
                self.import_reader_font(selected.get_path())
            except (OSError, ValueError) as error:
                self.show_error(_("Could not add font"), error)
        chooser.connect("response", response)
        chooser.show()

    def import_reader_font(self, path):
        family = import_font(path)
        self.reload_reader_fonts()
        self.refresh_font_choices("family:" + family)
        self.style_changed()

    def remove_reader_font(self, *_args):
        key = self.font_keys[self.font_selector.get_selected()]
        if not key.startswith("family:") or key[7:] not in imported_families():
            return
        if not self.save_settings({"font_family": "notoserif"}):
            return
        try:
            remove_font(key[7:])
            self.reload_reader_fonts()
        except (OSError, ValueError) as error:
            self.show_error(_("Could not remove font"), error)
        self.refresh_font_choices("notoserif")
        self.style_changed()
