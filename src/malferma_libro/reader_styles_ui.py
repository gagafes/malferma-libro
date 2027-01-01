"""Reading presets for reflowable books. No author CSS is executed by GTK."""

from gi.repository import Adw, Gtk, Pango

from .converter_css_ui import sample_buffer
from .live_i18n import localized as _
from .reading_styles import (
    BOOK_STYLES,
    CUSTOM_FIELDS,
    STYLES,
    active_style,
    normalize_style,
    style_rules,
)


def style_tags(headings, quote, rules, converted, size):
    for level, (tag, factor) in enumerate(zip(headings, (1.4, 1.25, 1.18, 1.14, 1.1, 1.08)), 1):
        props = rules.get(f"h{level}", {})
        if "font-size" in props:
            tag.props.scale = float(props["font-size"][:-2])
        elif converted:
            tag.props.scale = factor
        elif tag.props.scale_set:
            tag.props.scale_set = False
        centered = props.get("text-align") == "center"
        tag.props.justification = Gtk.Justification.CENTER if centered else Gtk.Justification.LEFT
        for key, prop, default in (("margin-top", "pixels-above-lines", 8),
                                   ("margin-bottom", "pixels-below-lines", 6)):
            tag.set_property(prop, round(size * float(props[key][:-2])) if key in props else default)
    if rules.get("blockquote", {}).get("font-style") == "italic":
        quote.props.style = Pango.Style.ITALIC
    else:
        quote.props.style_set = False


class ReadingStylesMixin:
    def add_reading_styles(self, page, row):
        from .app import accessible_label, button, translated, translated_dropdown

        group = translated(Adw.PreferencesGroup, title=_("Reading style"))
        self.style_reset = button(_("Reset"), self.reset_reading_style)
        group.set_header_suffix(self.style_reset)
        page.add(group)
        names = [_("Default"), _("Classic"), _("Compact"), _("Spacious"), _("Modern"), _("Custom")]
        self.all_styles = translated_dropdown(names)
        self.book_styles = translated_dropdown([_("Use global style"), *names])
        row(group, _("All books"), self.all_styles)
        row(group, _("This book"), self.book_styles)
        self.style_sample = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                         left_margin=12, right_margin=12, top_margin=8, bottom_margin=8)
        accessible_label(self.style_sample, _("Font preview"))
        self.sample_row = Adw.PreferencesRow(activatable=False, selectable=False, child=self.style_sample)
        group.add(self.sample_row)
        self.custom_style_group = translated(Adw.PreferencesGroup, title=_("Custom"))
        page.add(self.custom_style_group)
        self.style_values = {}
        labels = (_("Line spacing"), _("First-line indent, em"), _("Paragraph spacing, em"))
        for (key, low, high, _default), title in zip(CUSTOM_FIELDS, labels, strict=True):
            spin = Gtk.SpinButton.new_with_range(low, high, 0.05)
            spin.set_digits(2)
            self.style_values[key] = spin
            row(self.custom_style_group, title, spin)
            spin.connect("value-changed", self.change_reading_style)
        self.style_justify = Gtk.Switch()
        row(self.custom_style_group, _("Justify text"), self.style_justify)
        self.style_justify.connect("notify::active", self.change_reading_style)
        for picker in (self.all_styles, self.book_styles):
            picker.connect("notify::selected", self.change_reading_style)

    def sync_reading_styles(self):
        previous = self._syncing_preferences
        self._syncing_preferences = True
        try:
            settings = self.library.settings
            local = normalize_style((self.record or {}).get("reading_style"), book=True)
            fixed = self.is_paged()
            self.all_styles.set_selected(STYLES.index(settings["reading_style"]["name"]))
            self.book_styles.set_sensitive(bool(self.record) and not fixed)
            self.book_styles.set_selected(0 if fixed else BOOK_STYLES.index(local["name"]))
            style = active_style(settings, None if fixed else self.record)
            self.style_reset.set_sensitive(style["name"] != "default" or self.book_styles.get_selected() != 0)
            rules = style_rules(style)
            # Expose just one set of spacing controls for the active style.
            for control in (self.line_spacing, self.indent_size, self.paragraph_gap, self.justify_switch):
                row = control.get_ancestor(Adw.PreferencesRow)
                if row:
                    row.set_visible(not rules or (control is self.line_spacing and settings["high_contrast"]))
            self.sample_row.set_visible(bool(rules))
            if rules:
                self.style_sample.set_buffer(sample_buffer(rules))
            custom = style["name"] == "custom"
            self.custom_style_group.set_visible(custom)
            if custom:
                for key, spin in self.style_values.items():
                    spin.set_value(style[key])
                self.style_justify.set_active(style["justify"])
        finally:
            self._syncing_preferences = previous

    def reset_reading_style(self, *_args):
        # Clearing an override must never reset other books.
        picker = self.book_styles if self.book_styles.get_selected() else self.all_styles
        picker.set_selected(0)

    def change_reading_style(self, widget, *_args):
        if self._syncing_preferences:
            return
        local = self.record if not self.is_paged() else None
        book = bool(local) and (widget is self.book_styles or
                                (widget is not self.all_styles and self.book_styles.get_selected() != 0))
        target = local if book else self.library.settings
        data = normalize_style(target.get("reading_style"), book=book)
        if widget in (self.book_styles, self.all_styles):
            names = BOOK_STYLES if book else STYLES
            if widget.get_selected() >= len(names):
                return
            data["name"] = names[widget.get_selected()]
        else:
            data.update({key: round(spin.get_value(), 2) for key, spin in self.style_values.items()})
            data["justify"] = self.style_justify.get_active()
        before = active_style(self.library.settings, local)
        offset = self.current_offset() if local else None
        if book:
            self.feature_save(local["id"], "reading_style", data)
        else:
            self.save_settings({"reading_style": data})
        self.sync_reading_styles()
        if self.is_paged() or before == active_style(self.library.settings, local):
            return
        self.refresh_reader_style()
        if local:
            after = active_style(self.library.settings, local)
            if (before["name"] == "default") != (after["name"] == "default"):
                self.sync_prose_separators(self.book.chapters[self.chapter_index])
            self.refresh_reader_layout(offset)
