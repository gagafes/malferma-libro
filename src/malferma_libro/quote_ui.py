"""Text highlights use chapter offsets, never rendered page numbers."""
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from .appearance import quote_palette, quote_swatches
from .i18n import _
from .region_ui import RegionMixin
from .regions import MAX_TEXT_QUOTE_BOXES, rotate_box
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
        hit = [q for q in marks if "box" not in q and "text_boxes" not in q and q["chapter"] == chapter and q["start"] < end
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
        pop = self.quote_pop = Gtk.Popover(has_arrow=False)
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

    def show_fixed_text_quote(self, picture, x, y, selection):
        """Create a real text quote from the PDF's native character geometry."""
        if (self._closing or not self.is_paged() or self._document_render_pending
                or picture.text_selection is not selection or selection[0] is not picture.sheet
                or not picture.get_mapped() or picture.sheet[0] is not self.record):
            return GLib.SOURCE_REMOVE
        sheet,text,boxes,start = selection
        if not text.strip() or len(text) > 16000 or not 1 <= len(boxes) <= MAX_TEXT_QUOTE_BOXES:
            self.set_status(_("Select up to 16,000 characters"))
            return GLib.SOURCE_REMOVE
        end = start + len(text)
        hits = [q for q in self.record.get("quotes", []) if "text_boxes" in q
                and q["chapter"] == sheet[1] and q["start"] < end
                and start < q["start"] + len(q["text"])]
        if len(hits)>1 or (hits and (start < hits[0]["start"] or end > hits[0]["start"]+len(hits[0]["text"]))):
            self.set_status(_("Selection overlaps a quote"))
            return GLib.SOURCE_REMOVE
        quote = hits[0] if hits else dict(chapter=sheet[1], start=start, color=0, text=text,
                                         text_boxes=[list(box) for box in boxes])
        self.fixed_quote_editor(picture, quote, x, y, existing=bool(hits))
        return GLib.SOURCE_REMOVE

    def save_selected_fixed_quote(self, *_args):
        self.reading_context_popover.popdown()
        for picture in self.sheet_widgets:
            selection = picture.text_selection
            if selection and selection[0] is picture.sheet:
                box = rotate_box(selection[2][-1], picture.sheet[2]) if selection[2] else None
                if box is None:
                    return
                left,top,w,h=self.fixed_picture_bounds(picture)
                x,y=left+(box[0]+box[2])*w/2,top+box[3]*h
                GLib.idle_add(self.show_fixed_text_quote,picture,x,y,selection)
                return

    def fixed_quote_editor(self, picture, quote, x, y, *, existing=False):
        sheet = picture.sheet
        record = sheet[0]
        if self.quote_pop:
            self.quote_pop.popdown()
        pop = self.quote_pop = Gtk.Popover(has_arrow=False)
        pop._pdf_quote_popup = True
        pop.set_parent(self.reader_scroll)
        origin = picture.translate_coordinates(self.reader_scroll, x, y)
        if origin is None:
            pop.unparent()
            self.quote_pop = None
            return
        rect = Gdk.Rectangle()
        rect.x = max(0,min(self.reader_scroll.get_width()-1,round(origin[0])))
        rect.y = max(0,min(self.reader_scroll.get_height()-1,round(origin[1])))
        rect.width = rect.height = 1
        pop.set_pointing_to(rect)
        box = column()
        palette = Gtk.Box(spacing=4, homogeneous=True)
        choices = []
        for i, color in enumerate(quote_swatches(self.style_manager.get_dark())):
            btn = Gtk.ToggleButton(tooltip_text=self.color_names()[i])
            if choices:
                btn.set_group(choices[0])
            btn.set_child(Gtk.Label(use_markup=True,label=f'<span foreground="{color}" size="large">●</span>'))
            btn.set_active(quote["color"]==i)
            choices.append(btn)
            palette.append(btn)
        box.append(palette)
        note = Gtk.Entry(text=quote.get("note", ""),placeholder_text=_("Note"),max_length=2000)
        box.append(note)
        marks = list(record.get("quotes", []))

        def apply(remove=False):
            if (self.record is not record or picture.sheet is not sheet
                    or marks != record.get("quotes", [])):
                pop.popdown()
                return
            color = next((i for i,button in enumerate(choices) if button.get_active()),quote["color"])
            replacement = dict(quote,color=color,note=note.get_text())
            updated = [replacement if mark is quote and not remove else mark
                       for mark in marks if not (mark is quote and remove)]
            if not existing and not remove:
                updated.append(replacement)
            pop.popdown()
            if self.feature_save(record["id"], "quotes", updated):
                self.clear_fixed_text_selection()
                self.paint_quotes(reset=True)
                for page in self.sheet_widgets:
                    page.queue_draw()

        def copy():
            self.get_clipboard().set(quote["text"])
            pop.popdown()

        def open_list():
            pop.popdown()
            def show():
                if not self._closing:
                    self.quote_list()
                return GLib.SOURCE_REMOVE
            GLib.idle_add(show)

        tools = Gtk.Box(spacing=4,homogeneous=True)
        save = action(_("Save quote"),apply)
        save.add_css_class("suggested-action")
        tools.append(save)
        tools.append(action(_("Copy"),copy))
        if existing:
            tools.append(action(_("Remove"),lambda:apply(True)))
        box.append(tools)
        box.append(action(_("My quotes"),open_list))
        note.connect("activate", lambda _:apply())
        pop.set_child(box)

        def key(_controller, key, _code, state):
            if key in (Gdk.KEY_c,Gdk.KEY_C) and state & Gdk.ModifierType.CONTROL_MASK:
                if not note.get_selection_bounds():
                    copy()
                    return True
            if key == Gdk.KEY_Escape:
                pop.popdown()
                self.clear_fixed_text_selection()
                return True
            return False

        keys=Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed",key)
        pop.add_controller(keys)

        def closed(widget):
            if self.quote_pop is widget:
                self.quote_pop=None
            def detach():
                if widget.get_parent() is not None:
                    widget.unparent()
                return GLib.SOURCE_REMOVE
            GLib.idle_add(detach)

        pop.connect("closed",closed)
        pop.popup()

    def quote_list(self):
        win, box = dialog(self, _("My quotes"), "workspace")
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
        loaded = 0
        more_control = None
        active_popup = None

        def current(book, quote):
            # A row may be stale after a library refresh. Match the precise
            # stored object, even if another quote has identical text.
            return (win.get_visible() and self.library.find(book["id"]) is book
                    and any(item is quote for item in book.get("quotes", [])))

        def close_popup():
            nonlocal active_popup
            popup, active_popup = active_popup, None
            if popup is not None:
                popup.popdown()
                if popup.get_parent() is not None:
                    popup.unparent()

        def jump(b, q):
            if not current(b, q):
                return
            win.destroy()
            if self.record is b:
                self.stack.set_visible_child_name("reader")
                self.jump_quote(q)
            else:
                self.open_library_book(b["id"], quote=q)

        def update_quote(book, quote, replacement, anchor):
            if not current(book, quote):
                return
            updated = []
            for item in book.get("quotes", []):
                if item is quote:
                    if replacement is not None:
                        updated.append(replacement)
                else:
                    updated.append(item)
            if self.feature_save(book["id"], "quotes", updated):
                if self.record is book and self.book is not None:
                    self.paint_quotes(reset=True)
                    for picture in self.sheet_widgets:
                        picture.queue_draw()
                update_visible_quote(book, quote, replacement, anchor)

        def show_actions(anchor, book, quote):
            nonlocal active_popup
            if not current(book, quote):
                return
            close_popup()
            pop = active_popup = Gtk.Popover(has_arrow=False, autohide=True)
            pop.set_parent(anchor)
            stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
            menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            stack.add_named(menu, "menu")
            pending = None

            def choose(callback):
                # Defer navigation, printing or a list rebuild until the popup
                # has relinquished its input grab and unparented itself.
                nonlocal pending
                if pending is None:
                    pending = callback
                    pop.popdown()

            def closed(widget):
                nonlocal active_popup
                if active_popup is widget:
                    active_popup = None

                def finish():
                    if widget.get_parent() is not None:
                        widget.unparent()
                    if pending is not None and current(book, quote):
                        pending()
                    return GLib.SOURCE_REMOVE

                GLib.idle_add(finish)

            def menu_action(title, callback):
                btn = action(title, callback)
                btn.add_css_class("flat")
                menu.append(btn)
                return btn

            menu_action(_("Go to quote"), lambda: choose(lambda: jump(book, quote)))
            copied = quote["text"] or quote.get("note", "")
            menu_action(_("Copy"), lambda: choose(lambda: self.get_clipboard().set(copied))).set_sensitive(bool(copied))
            menu_action(_("Edit note and color"), lambda: stack.set_visible_child_name("edit"))

            from .print_ui import print_quotes
            menu_action(_("Print"), lambda: choose(lambda: print_quotes(self, win, [(book, quote)])))
            menu_action(_("Export"), lambda: choose(lambda: save([(book, quote)])))
            remove = menu_action(_("Remove quote"), lambda: stack.set_visible_child_name("remove"))
            remove.add_css_class("destructive-action")

            edit = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=6,
                           margin_bottom=6, margin_start=6, margin_end=6)
            edit.append(Gtk.Label(label=_("Quote color"), xalign=0))
            palette = Gtk.Box(spacing=4, homogeneous=True)
            choices = []
            for index, color in enumerate(quote_swatches(self.style_manager.get_dark())):
                btn = Gtk.ToggleButton(tooltip_text=self.color_names()[index])
                if choices:
                    btn.set_group(choices[0])
                btn.set_child(Gtk.Label(use_markup=True, label=f'<span foreground="{color}" size="large">●</span>'))
                btn.set_active(index == quote["color"])
                choices.append(btn)
                palette.append(btn)
            edit.append(palette)
            note = Gtk.Entry(text=quote.get("note", ""), placeholder_text=_("Note"), max_length=2000)
            edit.append(note)

            def apply():
                color = next((i for i, button in enumerate(choices) if button.get_active()), quote["color"])
                replacement = dict(quote, note=note.get_text(), color=color)
                choose(lambda: update_quote(book, quote, replacement, anchor))

            note.connect("activate", lambda _: apply())
            buttons = Gtk.Box(spacing=4, homogeneous=True)
            buttons.append(action(_("Cancel"), lambda: stack.set_visible_child_name("menu")))
            commit = action(_("Save"), apply)
            commit.add_css_class("suggested-action")
            buttons.append(commit)
            edit.append(buttons)
            stack.add_named(edit, "edit")

            confirm = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6,
                              margin_bottom=6, margin_start=6, margin_end=6)
            confirm.append(Gtk.Label(label=_("Remove quote?"), wrap=True))
            buttons = Gtk.Box(spacing=4, homogeneous=True)
            buttons.append(action(_("Cancel"), lambda: stack.set_visible_child_name("menu")))
            delete = action(_("Remove quote"), lambda: choose(lambda: update_quote(book, quote, None, anchor)))
            delete.add_css_class("destructive-action")
            buttons.append(delete)
            confirm.append(buttons)
            stack.add_named(confirm, "remove")

            def escape(_controller, key, _code, modifiers):
                if key == Gdk.KEY_Escape:
                    if stack.get_visible_child_name() != "menu":
                        stack.set_visible_child_name("menu")
                    else:
                        pop.popdown()
                    return True
                return False

            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", escape)
            pop.add_controller(keys)
            stack.set_visible_child_name("menu")
            pop.set_child(stack)
            pop.connect("closed", closed)
            pop.popup()

        def quote_body(b, q):
            body = column()
            location = _("Page {page}").format(page=q["chapter"]+1) if b["format"].upper() in {"PDF", "DJVU", "CBZ"} else f'§ {q["chapter"]+1}'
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
            return body

        def quote_filter():
            query = search.get_text().strip().casefold()
            color = colors.get_selected()-1
            return lambda b, q: ((color < 0 or q["color"] == color)
                                 and query in " ".join((b["title"], b["author"], q["text"], q.get("note", ""))).casefold())

        def update_summary():
            count.set_label(str(len(rows)))
            export.set_sensitive(bool(rows))
            print_button.set_sensitive(bool(rows))

        def show_empty():
            listing.append(Gtk.Image(icon_name="edit-find-symbolic", pixel_size=36,
                                     margin_top=36, css_classes=["dim-label"]))
            listing.append(Gtk.Label(label=_("No results found."), wrap=True, css_classes=["dim-label"]))

        def sync_more():
            nonlocal more_control
            if len(rows) > loaded and more_control is None:
                more_control = action(_("More"), more)
                listing.append(more_control)
            elif len(rows) <= loaded and more_control is not None:
                listing.remove(more_control)
                more_control = None

        def more():
            nonlocal loaded, more_control
            if more_control is not None:
                listing.remove(more_control)
                more_control = None
            for b, q in rows[loaded:loaded+60]:
                btn = Gtk.Button()
                btn.quote_handler = btn.connect("clicked", show_actions, b, q)
                btn.set_child(quote_body(b, q))
                listing.append(btn)
                loaded += 1
            sync_more()

        def update_visible_quote(book, old, replacement, anchor):
            nonlocal loaded
            index = next((i for i, (b, q) in enumerate(rows) if b is book and q is old), None)
            if index is None or anchor.get_parent() is not listing or index >= loaded:
                refresh()
                return
            if replacement is not None and quote_filter()(book, replacement):
                rows[index] = book, replacement
                anchor.disconnect(anchor.quote_handler)
                anchor.quote_handler = anchor.connect("clicked", show_actions, book, replacement)
                # Change just the edited row; do not jump to the first 60.
                anchor.set_child(quote_body(book, replacement))
            else:
                del rows[index]
                listing.remove(anchor)
                loaded -= 1
            sync_more()
            update_summary()
            if not rows:
                show_empty()

        def refresh(*args):
            nonlocal loaded, more_control
            close_popup()
            self.clear_list(listing)
            loaded = 0
            more_control = None
            visible = quote_filter()
            rows[:] = [(b, q) for b in self.library.books for q in b.get("quotes", [])
                       if visible(b, q)]
            update_summary()
            if rows:
                more()
            else:
                show_empty()

        def save(selected=None):
            fmt = ("txt", "md", "html")[formats.get_selected()]
            chooser = Gtk.FileChooserNative(title=_("Export"), transient_for=win,
                                            modal=True, action=Gtk.FileChooserAction.SAVE)
            chooser.set_current_name("Malferma-Libro." + fmt)
            win.chooser = chooser
            content = export_text(rows if selected is None else selected, fmt).encode("utf-8")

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

        export = action(_("Export"), lambda: save())
        export.set_hexpand(True)
        output.append(export)
        from .print_ui import print_quotes
        print_button = action(_("Print"), lambda: print_quotes(self, win, rows))
        output.append(print_button)
        search.connect("search-changed", refresh)
        colors.connect("notify::selected", refresh)
        win.connect("notify::visible", lambda window, _prop: close_popup() if not window.get_visible() else None)
        refresh()
        win.present()
