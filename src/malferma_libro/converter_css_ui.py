"""Typography editor. Only validated properties reach GTK text tags."""

from gi.repository import Gtk, Pango

from .converter_css import MAX_CSS, PRESETS, format_rules, parse_css
from .live_i18n import localized as _


def sample_buffer(rules):
    buffer = Gtk.TextBuffer()
    body = rules.get("body", {})
    for selector, text in (("h1", _("Chapter {number}").format(number=1)),
                           ("p", _("The quick brown fox jumps over the lazy dog."))):
        props = body | rules.get(selector, {})
        heading = selector == "h1"
        scale = float(body.get("font-size", "1em").removesuffix("em"))
        scale *= float(rules.get(selector, {}).get("font-size", "1.4em" if heading else "1em").removesuffix("em"))
        size = 14 * scale
        tag = buffer.create_tag(
            None, family=props.get("font-family", "serif"), scale=scale,
            weight=700 if props.get("font-weight", "bold" if heading else "normal") == "bold" else 400,
            style=Pango.Style.ITALIC if props.get("font-style") == "italic" else Pango.Style.NORMAL,
            line_height=float(props.get("line-height", 1.0)),
            indent=round(size * float(props.get("text-indent", "0").removesuffix("em"))),
            pixels_above_lines=round(size * float(props.get("margin-top", "0").removesuffix("em"))),
            pixels_below_lines=round(size * float(props.get("margin-bottom", ".2em").removesuffix("em"))),
            justification={"justify": Gtk.Justification.FILL, "center": Gtk.Justification.CENTER,
                           "right": Gtk.Justification.RIGHT}.get(props.get("text-align"), Gtk.Justification.LEFT),
        )
        buffer.insert_with_tags(buffer.get_end_iter(), text + "\n" if heading else text + "\n" + text, tag)
    return buffer


class TemplateEditor:
    def __init__(self, owner, fields, row):
        from .app import accessible_label, label, translated_dropdown

        self.busy = False
        self.draft = "body { line-height: 1.3; }\np { text-indent: 1.2em; }"
        self.owner = owner
        self.picker = translated_dropdown([_("Default"), _("Classic"), _("Compact"), _("Spacious"),
                                           _("Modern"), _("Custom")])
        owner._fit_preference_dropdown(self.picker)
        row(_("Style"), self.picker, fields)
        self.sample = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                   left_margin=10, right_margin=10, top_margin=8, bottom_margin=8)
        accessible_label(self.sample, _("Font preview"))
        fields.append(Gtk.Frame(child=self.sample))
        self.spins = {}
        for title, selector, key, low, high, default in (
            (_("Line spacing"), "body", "line-height", 1, 2, 1),
            (_("First-line indent, em"), "p", "text-indent", 0, 3, 1.2),
            (_("Paragraph spacing, em"), "p", "margin-bottom", 0, 3, 0.2),
        ):
            spin = Gtk.SpinButton.new_with_range(low, high, 0.05)
            spin.set_digits(2)
            self.spins[key] = (spin, selector, default)
            row(title, spin, fields)
            spin.connect("value-changed", self.adjust, key)
        self.justify = Gtk.Switch()
        row(_("Justify text"), self.justify, fields)
        self.justify.connect("notify::active", lambda *_args: self.adjust(self.justify, "text-align"))
        self.code = Gtk.TextView(monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        accessible_label(self.code, _("CSS templates"))
        scroll = Gtk.ScrolledWindow(min_content_height=150, child=self.code)
        self.details = Gtk.Expander(label="CSS", child=scroll)
        fields.append(self.details)
        self.error = label("", "error", True)
        fields.append(self.error)
        self.buffer = self.code.get_buffer()
        self.buffer.connect("changed", self.changed)
        self.picker.connect("notify::selected", self.choose)
        self.restore("")

    def read(self):
        if self.buffer.get_char_count() > MAX_CSS:
            raise ValueError(_("Invalid CSS template (maximum {limit} characters).").format(limit=MAX_CSS))
        return self.buffer.get_text(*self.buffer.get_bounds(), False)

    def choose(self, picker, _param):
        if self.owner._syncing_preferences:
            self.changed(self.buffer)
        elif not self.busy and picker.get_selected() <= len(PRESETS) + 1:
            self.restore(("", *PRESETS, self.draft)[picker.get_selected()])

    def restore(self, css):
        self.busy = True
        try:
            self.buffer.set_text(css)
        finally:
            self.busy = False
        self.changed(self.buffer)

    def changed(self, _buffer):
        if self.busy:
            return
        self.busy = True
        try:
            css = self.read()
            index = PRESETS.index(css) + 1 if css in PRESETS else len(PRESETS) + 1 if css else 0
            self.picker.set_selected(index)
            if index > len(PRESETS):
                self.draft = css
            rules = parse_css(css)
            self.sample.set_buffer(sample_buffer(rules))
            for key, (spin, selector, default) in self.spins.items():
                value = rules.get(selector, {}).get(key, str(default))
                if key == "line-height":
                    value = rules.get("p", {}).get(key, value)
                spin.set_value(float(value.removesuffix("em")))
            self.justify.set_active(rules.get("p", {}).get("text-align") == "justify")
            self.error.set_visible(False)
        except ValueError as exc:
            self.error.set_text(str(exc))
            self.error.set_visible(True)
            self.details.set_expanded(True)
        finally:
            self.busy = False
            for control in [self.justify, self.sample, *(s[0] for s in self.spins.values())]:
                control.set_sensitive(not self.error.get_visible())

    def adjust(self, control, key):
        if self.busy or self.error.get_visible():
            return
        rules = parse_css(self.read())
        if key == "text-align":
            rules.setdefault("p", {})[key] = "justify" if control.get_active() else "start"
        else:
            selector = self.spins[key][1]
            if key == "line-height" and key in rules.get("p", {}):
                selector = "p"
            props = rules.setdefault(selector, {})
            if key == "margin-bottom":
                props["margin-top"] = "0em"
            props[key] = f"{control.get_value():.3f}".rstrip("0").rstrip(".") + ("" if key == "line-height" else "em")
        self.restore(format_rules(rules))
