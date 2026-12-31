"""Native library sidebar, shelf editor and manual collections."""
from gi.repository import Adw, Gdk, GObject, Gtk, Pango

from .i18n import _
from .dialog_ui import overflow_hint, style_dialog
from .shelves import collection_counts, matches


def action(title, callback):
    button = Gtk.Button(label=title)
    button.connect("clicked", lambda _: callback())
    return button


def column():
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12,
                   margin_bottom=12, margin_start=12, margin_end=12)


def responsive(child, width, *rows, columns=()):
    """Stack rows when a dialog has little room, including at large font sizes."""
    container = Adw.BreakpointBin(child=child, vexpand=True, width_request=270, height_request=160)
    narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {width}sp"))
    for row in rows:
        narrow.add_setter(row, "orientation", Gtk.Orientation.VERTICAL)
    for column in columns:
        narrow.add_setter(column, "orientation", Gtk.Orientation.HORIZONTAL)
    container.add_breakpoint(narrow)
    return container


def dialog(parent, title, role="editor"):
    # A callback may open this editor while another reader dialog is active.
    # Respect the existing modal stack rather than creating a sibling grab.
    if hasattr(parent, "dialog_parent"):
        owner = parent
        parent = owner.dialog_parent(parent)
        owner._dismiss_dialog_popovers(parent)
    window = Gtk.Window(title=title, transient_for=parent, modal=True,
                        destroy_with_parent=True)
    bar = Gtk.HeaderBar()
    bar.add_css_class("libro-bar")
    window.set_titlebar(bar)
    style_dialog(window, role)
    box = column()
    window.set_child(box)
    keys = Gtk.EventControllerKey()

    def dismiss(controller, key, code, modifiers):
        if key == Gdk.KEY_Escape:
            window.close()
            return True
        return False

    keys.connect("key-pressed", dismiss)
    window.add_controller(keys)
    return window, box


def finish_editor(window, box, save, entry):
    actions = Gtk.Box(spacing=8, halign=Gtk.Align.END, css_classes=["dialog-action-area"])
    actions.append(action(_("Cancel"), window.close))
    submit = action(_("Save"), save)
    submit.add_css_class("suggested-action")
    actions.append(submit)
    box.append(actions)
    window.set_default_widget(submit)
    entry.set_activates_default(True)
    window.set_focus(entry)
    window.present()


class ShelfMixin:
    def feature_save(self, book_id, key, value):
        try:
            self.library.save_feature(book_id, key, value)
        except (ValueError, KeyError, OSError) as error:
            self.show_error(_("Could not save the library"), error)
            return False
        # Quote metadata affects only quote-related shelf counts and possible
        # membership of one book. A full redraw destroys every cover and moves
        # the user's library scroll position beneath the quote editor.
        if key == "quotes":
            self.refresh_quote_library(book_id)
        elif key not in ("document_continuous", "reading_style"):
            self.refresh_library()
        return True

    def shelf_layout(self, page, controls):
        self.active_shelf = 0
        self.shelf_order = {}
        from .app import accessible_label, button, translated
        from .live_i18n import localized

        self.shelf_buttons = column()
        self.shelf_buttons.add_css_class("shelf-nav")
        self.shelf_buttons.set_spacing(3)
        self.shelf_panel = Gtk.ScrolledWindow(child=self.shelf_buttons, vexpand=True,
                                              hscrollbar_policy=Gtk.PolicyType.NEVER)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["sidebar"])
        sidebar.append(self.shelf_panel)
        sidebar.append(Gtk.Separator())
        self.shelf_tools = column()
        self.shelf_tools.set_spacing(4)
        self.shelf_tools.add_css_class("shelf-nav")
        sidebar.append(self.shelf_tools)

        def tool(title, callback, icon):
            control = button(title, callback, tooltip=title, icon=icon)
            line = control.get_child()
            line.set_halign(Gtk.Align.FILL)
            line.set_spacing(10)
            caption = line.get_last_child()
            caption.set_ellipsize(Pango.EllipsizeMode.END)
            caption.set_single_line_mode(True)
            control.add_css_class("flat")
            self.shelf_tools.append(control)
            return control

        tool(localized("Quotes"), lambda _: self.quote_list(), "libro-quotes-symbolic")
        tool(localized("My statistics"), self.show_statistics, "libro-statistics-symbolic")
        self.shelf_converter = tool(localized("EPUB converter"), self.show_epub_converter, "view-paged-symbolic")
        self.shelf_converter.remove_css_class("flat")
        self.shelf_converter.add_css_class("accent")

        self.shelf_split = Adw.OverlaySplitView(sidebar=sidebar, content=page, show_sidebar=True,
                                               min_sidebar_width=224, max_sidebar_width=268,
                                               sidebar_width_fraction=0.23)
        self.shelf_toggle = Gtk.CheckButton()
        self.shelf_switch = translated(Gtk.ToggleButton, icon_name="sidebar-show-symbolic",
                                       tooltip_text=localized("Show shelves"))
        accessible_label(self.shelf_switch, localized("Show shelves"))
        for toggle in (self.shelf_toggle, self.shelf_switch):
            self.shelf_split.bind_property("show-sidebar", toggle, "active",
                GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        controls.append(Gtk.Separator())
        controls.append(self.shelf_toggle)
        self.quick_quotes = button(localized("Quotes"), lambda _: self.quote_list(), icon="libro-quotes-symbolic")
        controls.append(self.quick_quotes)
        # Keep library layout independent from reader toolbar preferences.
        layout = Adw.BreakpointBin(child=self.shelf_split, width_request=270, height_request=160)
        compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 900px or max-width: 900sp"))
        # OverlaySplitView hides an unpinned sidebar as it collapses. A
        # second visibility transition can animate the dimmer before layout.
        compact.add_setter(self.shelf_split, "collapsed", True)
        compact.add_setter(self.library_list, "min-children-per-line", 1)
        compact.add_setter(self.library_list, "max-children-per-line", 1)
        layout.add_breakpoint(compact)
        return layout

    def shelf_filter(self, books):
        from .paired_formats import cards

        families = getattr(self, "_format_groups", {})

        def shelf_count(shelf):
            matching = [b for b in self.library.books if matches(b, shelf)] if shelf["rules"] else self.library.books
            return len(cards(matching, families))

        self.shelf_toggle.set_label(_("Show shelves"))
        definitions = [
            (_("All books"), {}),
            (_("In progress"), {"status": "reading"}),
            (_("Not started"), {"status": "unread"}),
            (_("Finished"), {"status": "finished"}),
            ('★ ' + _("Favorites"), {"favorite": "1"}),
            (_("Nearly finished"), {"minimum": "60", "maximum": "99", "status": "reading"}),
            (_("New \u00b7 14 days"), {"recent": "14"}),
            (_("Paused \u00b7 30 days"), {"forgotten": "30", "status": "reading"}),
            (_("Short \u00b7 \u2264 150 pp."), {"pages": "150"}),
            (_("With quotes"), {"quotes": "1"}),
            (_("With notes"), {"notes": "1"}),
        ]
        self.custom_start = len(definitions)
        collections = collection_counts(self.library.books, families)
        shelves = [dict(name=n, rules=r) for n, r in definitions] + self.library.shelves
        previous_start = getattr(self, "collection_start", None)
        self.collection_start = len(shelves)
        shelves.extend(dict(name=n, rules={"collection": n}) for n in collections)
        # A collection inserted earlier in the alphabet must not silently
        # switch the selected collection or transfer its sort to a neighbour.
        if previous_start is not None:
            rows = self._shelf_count_rows
            if previous_start <= self.active_shelf < len(rows):
                selected = rows[self.active_shelf][0]["name"].casefold()
                self.active_shelf = next((i for i, name in enumerate(collections, self.collection_start)
                                          if name.casefold() == selected), 0)
        if self.active_shelf >= len(shelves):
            self.active_shelf = 0
        # Most library mutations only change counts. Keep existing sidebar
        # widgets (and its independent scroll position) if its structure has
        # not changed.
        signature = (self.library.settings.get("interface_language"),
                     tuple((shelf["name"], tuple(sorted(shelf["rules"].items())), shelf.get("any"))
                           for shelf in shelves))
        if signature == getattr(self, "_shelf_signature", None):
            for i, (shelf, count_label) in enumerate(self._shelf_count_rows):
                count = (collections[shelf["name"]] if i >= self.collection_start else
                         shelf_count(shelf))
                new_count = str(count)
                if new_count != count_label.get_label():
                    count_label.set_label(new_count)
                btn = self._shelf_select_buttons[i]
                active = i == self.active_shelf
                btn.remove_css_class("flat" if active else "suggested-action")
                btn.add_css_class("suggested-action" if active else "flat")
            return [b for b in books if matches(b, shelves[self.active_shelf])] if self.active_shelf else books

        self._shelf_signature = signature
        self.clear_list(self.shelf_buttons)
        self._shelf_count_rows = []
        self._shelf_select_buttons = []
        from .app import button

        def order_key(i):
            return shelves[i]["name"].casefold() if i >= self.collection_start else i

        def select(i):
            self.shelf_order[order_key(self.active_shelf)] = self.library_sort.get_selected()
            self.active_shelf = i
            # Updating both selectors should schedule a single library render.
            self._library_refreshing = True
            try:
                self.library_sort.set_selected(self.shelf_order.get(order_key(i), 0))
                self.library_filter.set_selected(0)
            finally:
                self._library_refreshing = False
            self.refresh_library()
            if self.shelf_split.get_collapsed():
                self.shelf_split.set_show_sidebar(False)

        for i, shelf in enumerate(shelves):
            if i == self.collection_start:
                self.shelf_buttons.append(Gtk.Label(label=_("Collections"), xalign=0, css_classes=["shelf-title"]))
            elif i in (0, 5, len(definitions)):
                title = {0: _("Library"), 5: _("Smart shelves"),
                         len(definitions): _("My shelves")}[i]
                self.shelf_buttons.append(Gtk.Label(label=title, xalign=0, css_classes=["shelf-title"]))
            row = Gtk.Box(spacing=3)
            btn = action("", lambda index=i: select(index))
            self._shelf_select_buttons.append(btn)
            btn.set_hexpand(True)
            line = Gtk.Box(spacing=6)
            line.append(Gtk.Label(label=shelf["name"], hexpand=True, xalign=0, single_line_mode=True,
                                  ellipsize=Pango.EllipsizeMode.END))
            count = (collections[shelf["name"]] if i >= self.collection_start else
                     shelf_count(shelf))
            count_label = Gtk.Label(label=str(count), valign=Gtk.Align.CENTER, css_classes=["shelf-count"])
            self._shelf_count_rows.append((shelf, count_label))
            line.append(count_label)
            btn.set_child(line)
            btn.set_tooltip_text(shelf["name"])
            btn.add_css_class("suggested-action" if i == self.active_shelf else "flat")
            row.append(btn)
            if len(definitions) <= i < self.collection_start:
                edit = action("⋯", lambda index=i-len(definitions): self.edit_shelf(index))
                edit.add_css_class("flat")
                row.append(edit)
            self.shelf_buttons.append(row)
        self.shelf_buttons.append(Gtk.Separator(margin_top=6, margin_bottom=6))
        self.shelf_buttons.append(button(_("New shelf"), lambda _: self.edit_shelf(), icon="list-add-symbolic"))
        return [b for b in books if matches(b, shelves[self.active_shelf])] if self.active_shelf else books

    def edit_shelf(self, index=None):
        items = list(self.library.shelves)
        old = items[index] if index is not None else {"rules": {}}
        win, box = dialog(self, _("Smart shelf"), "editor")
        name = Gtk.Entry(text=old.get("name", ""), max_length=64, placeholder_text=_("Name"))
        box.append(name)
        mode = Gtk.DropDown.new_from_strings([_("All conditions"), _("Any condition")])
        mode.set_selected(int(old.get("any", False)))
        box.append(mode)
        fields = column()
        box.append(Gtk.ScrolledWindow(child=fields, vexpand=True))
        controls = {}
        signals = []
        for key, title in [
            ("collection", _("Collection")), ("author", _("Author contains")),
            ("title", _("Title contains")), ("format", _("Format")),
            ("pages", _("Max. pages")),
            ("status", _("Status")), ("minimum", _("Read from %")),
            ("maximum", _("Read up to %")), ("quotes", _("Min. quotes")),
            ("color", _("Quote color")), ("favorite", _("Favorites")),
            ("notes", _("With notes"))]:
            row = Gtk.Box(spacing=6)
            row.append(Gtk.Label(label=title, hexpand=True, xalign=0, wrap=True))
            value = old["rules"].get(key, "")
            if key in ("status", "color"):
                options = (["unread", "reading", "finished"] if key == "status" else list("01234"))
                labels = ([_("Not started"), _("In progress"), _("Finished")] if key == "status" else self.color_names())
                widget = Gtk.DropDown.new_from_strings(["—"] + labels)
                widget.set_selected(options.index(value)+1 if value in options else 0)
                controls[key] = lambda w=widget, opts=[""]+options: opts[w.get_selected()]
            elif key in ("favorite", "notes"):
                widget = Gtk.CheckButton(active=bool(value))
                controls[key] = lambda w=widget: "1" if w.get_active() else ""
            else:
                widget = Gtk.Entry(text=value, max_length=128, width_chars=12)
                controls[key] = lambda w=widget: w.get_text().strip()
            signals.append((widget, "notify::selected" if key in ("status", "color")
                            else "toggled" if key in ("favorite", "notes") else "changed"))
            row.append(widget)
            fields.append(row)
        message = Gtk.Label(wrap=True)
        box.append(message)

        def proposal():
            rules = {k: v for k, read in controls.items() if (v := read())}
            if not rules or any(
                    not rules[k].isdecimal() or int(rules[k]) > (100 if k not in ("quotes", "pages") else 99999)
                    for k in ("minimum", "maximum", "quotes", "pages") if k in rules):
                return None
            if not mode.get_selected() and int(rules.get("minimum", 0)) > int(rules.get("maximum", 100)):
                return None
            return {"name": name.get_text().strip(), "rules": rules, "any": bool(mode.get_selected())}

        def preview(*args):
            item = proposal()
            if item:
                count = sum(matches(book, item) for book in self.library.books)
                message.set_label(_("Matching books") + " · " + str(count))
            else:
                message.set_label(_("Choose valid conditions"))

        for widget, signal in signals:
            widget.connect(signal, preview)
        mode.connect("notify::selected", preview)
        preview()

        def save(remove=False):
            item = proposal()
            if not remove and (not item or not item["name"]):
                message.set_label(_("Check name and conditions"))
                return
            updated = list(items)
            if remove:
                updated.pop(index)
            elif index is None:
                updated.append(item)
            else:
                updated[index] = item
            if self.feature_save(None, "shelves", updated):
                self.active_shelf = 0 if remove else self.custom_start + (len(items) if index is None else index)
                self.shelf_order.clear()
                self.library_filter.set_selected(0)
                self.refresh_library()
                win.destroy()

        if index is not None:
            def move(delta):
                updated = list(items)
                updated.insert(index + delta, updated.pop(index))
                if self.feature_save(None, "shelves", updated):
                    self.active_shelf = self.custom_start + index + delta
                    self.shelf_order.clear()
                    self.refresh_library()
                    win.destroy()

            tools = Gtk.Box(spacing=8)
            if index:
                tools.append(action("↑", lambda: move(-1)))
            if index+1 < len(items):
                tools.append(action("↓", lambda: move(1)))
            tools.append(action(_("Remove shelf"), lambda: save(True)))
            box.append(tools)
        finish_editor(win, box, save, name)

    def edit_collections(self, item):
        win, box = dialog(self, _("Collections"), "compact")
        title = Gtk.Label(label=item["title"], xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE,
                          single_line_mode=True, css_classes=["heading"])
        box.append(overflow_hint(title))
        caption = Gtk.Label(label=_("Collection names, separated by commas"), wrap=True, xalign=0)
        box.append(caption)
        entry = Gtk.Entry(text=item.get("collections", ""), max_length=1024)
        caption.set_mnemonic_widget(entry)
        box.append(entry)

        def save():
            if self.feature_save(item["id"], "collections", entry.get_text()):
                win.destroy()

        finish_editor(win, box, save, entry)
