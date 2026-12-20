"""Text highlights use chapter offsets, never rendered page numbers."""
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from .appearance import quote_palette, quote_swatches
from .i18n import _
from .region_ui import RegionMixin
from .shelves import COLORS, export_text
from .shelf_ui import action, column, dialog, responsive


class QuoteMixin(RegionMixin):
    def color_names(self):
        return [_("Yellow"), _("Green"), _("Blue"), _("Pink"), _("Violet")]

    def init_quotes(self):
        self.quote_tags = [self.buffer.create_tag(f"quote-{i}", background=color, foreground="#242124")
                           for i, color in enumerate(COLORS)]
        self.quote_pop = None

    def style_quotes(self, paper, ink):
        if getattr(self, "_quote_style", None) == (paper, ink):
            return
        self._quote_style = paper, ink
        for tag, (fill, text) in zip(self.quote_tags, quote_palette(paper, ink)):
            tag.set_property("background", fill)
            tag.set_property("foreground", text)

    def paint_quotes(self, *, reset=False):
        if not self.record or not self.book:
            return
        text = self.book.chapters[self.chapter_index].text
        if reset:
            for tag in self.quote_tags:
                self.buffer.remove_tag(tag, *self.buffer.get_bounds())
        for q in self.record.get("quotes", []):
            start = q["start"]
            if "box" not in q and q["chapter"] == self.chapter_index and text.startswith(q["text"], start):
                self.buffer.apply_tag(self.quote_tags[q["color"]], self.reader_iter_at_offset(start, after_images=True),
                                      self.reader_iter_at_offset(start + len(q["text"])))

    def watch_quotes(self, view):
        click = Gtk.GestureClick(button=1)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def pressed(controller, count, x, y):
            # TextView claims drags before GestureClick emits released.
            # Wait for the initiating button, leaving GTK selection unmodified.
            device = controller.get_current_event_device()
            record, chapter = self.record, self.chapter_index
            surface = view.get_native().get_surface()
            self.quote_press = token = object()

            def after_selection():
                if self._closing or not view.get_mapped() or self.quote_press is not token:
                    return False
                inside, px, py, state = surface.get_device_position(device)
                if state & Gdk.ModifierType.BUTTON1_MASK:
                    return True
                origin = view.translate_coordinates(view.get_native(), 0, 0)
                if inside and origin:
                    self.quote_at(view, px-origin[0], py-origin[1], record, chapter)
                return False

            GLib.timeout_add(60, after_selection)

        click.connect("pressed", pressed)
        view.add_controller(click)

    def quote_at(self, view, x, y, record, chapter):
        if (self._closing or not record or record is not self.record or self.chapter_index != chapter
                or not view.get_mapped()):
            return
        bounds = self.buffer.get_selection_bounds()
        if bounds:
            start, end = [max(0, self.reader_text_offset(it)) for it in bounds]
        else:
            coords = view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
            found, it, trailing = view.get_iter_at_position(*coords)
            if not found or it.has_tag(self.footnote_tag):
                return
            start = self.reader_text_offset(it)
            end = start + 1
        marks = record.get("quotes", [])
        hit = [q for q in marks if "box" not in q and q["chapter"] == chapter and q["start"] < end
               and start < q["start"] + len(q["text"])]
        if not bounds and not hit:
            return
        if len(hit) > 1 or (hit and bounds and (start < hit[0]["start"] or end > hit[0]["start"] + len(hit[0]["text"]))):
            self.set_status(_("Selection overlaps a quote"))
            return
        text = self.book.chapters[chapter].text[start:min(end, start+16001)]
        if not hit and (not text.strip() or len(text) > 16000):
            self.set_status(_("Select up to 16,000 characters"))
            return
        q = hit[0] if hit else dict(chapter=chapter, start=start, text=text, color=0)
        if self.quote_pop:
            self.quote_pop.popdown()
        pop = self.quote_pop = Gtk.Popover()
        pop.set_parent(view)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        box = column()
        palette = Gtk.Box(spacing=4)
        box.append(palette)

        def apply(color):
            if record is not self.record or chapter != self.chapter_index or marks != record.get("quotes", []):
                return
            updated = [m for m in marks if m is not q]
            if color is not None:
                updated.append(dict(q, color=color, note=note.get_text()))
            pop.popdown()
            if self.feature_save(record["id"], "quotes", updated):
                self.buffer.place_cursor(self.reader_iter_at_offset(q["start"], after_images=True))
                self.paint_quotes(reset=True)

        for i, color in enumerate(quote_swatches(self.style_manager.get_dark())):
            btn = action("", lambda index=i: apply(index))
            symbol = "◉" if hit and q["color"] == i else "●"
            btn.set_child(Gtk.Label(use_markup=True, label=f'<span foreground="{color}" size="xx-large">{symbol}</span>'))
            btn.set_tooltip_text(self.color_names()[i])
            palette.append(btn)
        note = Gtk.Entry(text=q.get("note", ""), placeholder_text=_("Note"), max_length=2000)
        note.connect("activate", lambda _: apply(q["color"]))
        box.append(note)
        tools = Gtk.Box(spacing=4)
        tools.append(action(_("Save"), lambda: apply(q["color"])))
        tools.append(action(_("Copy"), lambda: self.get_clipboard().set(q["text"])))
        from .print_ui import print_selection
        if not self.page_document or getattr(self.page_document, "print_allowed", True):
            tools.append(action(_("Print"), lambda: print_selection(self, q["text"])))
        if hit:
            tools.append(action(_("Remove"), lambda: apply(None)))
        box.append(tools)
        box.append(action(_("My quotes"), lambda: (pop.popdown(), self.quote_list())))
        pop.set_child(box)

        def closed(widget):
            if self.quote_pop is widget:
                self.quote_pop = None
            GLib.idle_add(widget.unparent)

        pop.connect("closed", closed)
        pop.popup()

    def quote_list(self):
        win, box = dialog(self, _("My quotes"), 700, 600)
        search = Gtk.SearchEntry(placeholder_text=_("Book, author, quote, note"))
        box.append(search)
        row = Gtk.Box(spacing=8)
        colors = Gtk.DropDown.new_from_strings([_("All colors")] + self.color_names())
        filters = Gtk.Box(spacing=8)
        row.append(filters)
        filters.append(colors)
        count = Gtk.Label(hexpand=True)
        filters.append(count)
        formats = Gtk.DropDown.new_from_strings(["TXT", "Markdown", "HTML"])
        output = Gtk.Box(spacing=8)
        row.append(output)
        output.append(formats)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.append(row)
        box.append(responsive(content, 460, row))
        listing = column()
        content.append(Gtk.ScrolledWindow(child=listing, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        rows = []

        def jump(b, q):
            win.destroy()
            if self.record is b:
                self.stack.set_visible_child_name("reader")
                self.jump_quote(q)
            else:
                self.open_library_book(b["id"], quote=q)

        def more(first):
            if first:
                listing.remove(listing.get_last_child())
            for b, q in rows[first:first+60]:
                btn = action("", lambda book=b, mark=q: jump(book, mark))
                body = column()
                location = _("Page {page}").format(page=q["chapter"]+1) if "box" in q else f'§ {q["chapter"]+1}'
                title = " · ".join(filter(None, (b["title"], b["author"], location)))
                header = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
                header.set_markup(f'<span foreground="{quote_swatches(self.style_manager.get_dark())[q["color"]]}">●</span>  {GLib.markup_escape_text(title)}')
                body.append(header)
                for value in (q["text"], q.get("note")):
                    if value:
                        line = Gtk.Label(label=value, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, xalign=0)
                        if value != q["text"]:
                            line.add_css_class("dim-label")
                        body.append(line)
                btn.set_child(body)
                listing.append(btn)
            if len(rows) > first+60:
                listing.append(action(_("More"), lambda: more(first+60)))

        def refresh(*args):
            self.clear_list(listing)
            query = search.get_text().strip().casefold()
            color = colors.get_selected()-1
            rows[:] = [(b, q) for b in self.library.books for q in b.get("quotes", [])
                       if (color < 0 or q["color"] == color)
                       and query in " ".join((b["title"], b["author"], q["text"], q.get("note", ""))).casefold()]
            count.set_label(str(len(rows)))
            export.set_sensitive(bool(rows))
            print_button.set_sensitive(bool(rows))
            if rows:
                more(0)
            else:
                listing.append(Gtk.Image(icon_name="edit-find-symbolic", pixel_size=36,
                                         margin_top=36, css_classes=["dim-label"]))
                listing.append(Gtk.Label(label=_("No results found."), wrap=True, css_classes=["dim-label"]))

        def save():
            fmt = ("txt", "md", "html")[formats.get_selected()]
            chooser = Gtk.FileChooserNative(title=_("Export"), transient_for=win,
                                            modal=True, action=Gtk.FileChooserAction.SAVE)
            chooser.set_current_name("Malferma-Libro." + fmt)
            win.chooser = chooser
            content = export_text(rows, fmt).encode("utf-8")

            def done(dialog, response):
                file = dialog.get_file() if response == Gtk.ResponseType.ACCEPT else None
                dialog.destroy()
                win.chooser = None
                if file is not None:
                    try:
                        file.replace_contents(content, None, False, Gio.FileCreateFlags.PRIVATE, None)
                    except GLib.Error as error:
                        self.show_error(_("Export"), error)

            chooser.connect("response", done)
            chooser.show()

        export = action(_("Export"), save)
        export.set_hexpand(True)
        output.append(export)
        from .print_ui import print_quotes
        print_button = action(_("Print"), lambda: print_quotes(self, win, rows))
        output.append(print_button)
        search.connect("search-changed", refresh)
        colors.connect("notify::selected", refresh)
        refresh()
        win.present()
