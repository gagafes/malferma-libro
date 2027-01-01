"""A bounded navigation trail for explicit jumps in the current book."""

from gi.repository import Gtk, Pango

from .book_pagination import reference_page_range
from .bookmark_text import compact_snippet
from .live_i18n import localized as _
from .navigation_history import LIMIT, normalize_history, traverse


class HistoryMixin:
    def reset_link_history(self, book=None, record=None):
        data = normalize_history((record or {}).get("navigation_history"), book)
        self.link_past = data.get("past", [])
        self.link_future = data.get("future", [])
        self._note_cursor = None
        self.update_link_buttons()

    def history_position(self):
        if not self.is_paged():
            return self.chapter_index, self.visible_offset()
        # A link may be on the adjacent sheet. Restore the source viewport.
        return (self._layout_page_anchor, self.current_offset(),
                self.fixed_horizontal_fraction(), self._scan_half if self.scan_split_active() else None,
                (self.document_zoom.get_value(), self._scan_original))

    def remember_jump(self, chapter, offset, *, force=False):
        if not self.book or self._restoring or (self.is_paged() and not self._document_ready):
            return
        origin = self.history_position()
        if not force and origin[:2] == (chapter, offset):
            return
        if not self.link_past or self.link_past[-1] != origin:
            self.link_past.append(origin)
            del self.link_past[:-LIMIT]
        self.link_future.clear()
        self.update_link_buttons()
        self.queue_progress_save()

    def visit_history(self, forward, steps=1):
        if self._restoring or not self.book or (self.is_paged() and not self._document_ready):
            return False
        source, other = (self.link_future, self.link_past) if forward else (self.link_past, self.link_future)
        if not source:
            return False
        target = traverse(source, other, self.history_position(), steps)
        if target is None:
            return False
        self.update_link_buttons()
        self.jump_to_link(*target, forward=forward)
        return True

    def show_navigation_history(self, _button=None):
        from .app import button, margins, translated, translated_dialog_button
        from .dialog_ui import style_dialog

        if not self.book or not (self.link_past or self.link_future):
            return
        book = self.book
        dialog = translated(Gtk.Dialog, title=_("Navigation history"), transient_for=self,
                            modal=True, use_header_bar=False)
        style_dialog(dialog, "compact")
        translated_dialog_button(dialog, _("Close"), Gtk.ResponseType.CLOSE)
        dialog.connect("response", lambda w, _response: w.destroy())
        content = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 10)
        dialog.get_content_area().append(content)
        items = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        items.add_css_class("boxed-list")
        scroll = Gtk.ScrolledWindow(child=items, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_min_content_height(max(140, min(420, self.get_height() - 230)))
        content.append(scroll)
        dialog.set_default_size(max(240, min(500, self.get_width() - 40)), -1)

        for forward, stack in ((False, self.link_past), (True, self.link_future)):
            for steps, position in enumerate(reversed(stack), 1):
                index, offset = position[:2]
                chapter = book.chapters[index]
                page = index + 1 if self.is_paged() else reference_page_range(
                    self._reading_progress_index, index, offset).first
                title = str(_("Page {page}").format(page=page))
                if not self.is_paged() and chapter.title:
                    title += "  ·  " + compact_snippet(chapter.title, limit=70)
                line = margins(Gtk.Box(spacing=10), 8)
                icon = Gtk.Image(icon_name="go-next-symbolic" if forward else "go-previous-symbolic")
                line.append(icon)
                column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
                line.append(column)
                column.append(Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                        css_classes=["heading"]))
                excerpt = (f"{offset / 1000:.1f}%" if self.is_paged()
                           else compact_snippet(chapter.text, offset, limit=110))
                if excerpt:
                    column.append(Gtk.Label(label=excerpt, xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                            css_classes=["dim-label"]))
                row = Gtk.ListBoxRow(child=line)
                row.set_tooltip_text(str(_("Link history: forward") if forward else _("Link history: back")))
                row.destination = forward, steps, position
                items.append(row)

        def activate(_items, row):
            forward, steps, position = row.destination
            stack = self.link_future if forward else self.link_past
            if self.book is book and steps <= len(stack) and stack[-steps] == position:
                if self.visit_history(forward, steps):
                    dialog.destroy()
            else:
                dialog.destroy()

        def clear(_control):
            dialog.destroy()
            if self.book is book:
                self.reset_link_history()
                self.save_progress()
                self.focus_reading_surface()

        items.connect("row-activated", activate)
        erase = button(_("Clear history"), clear)
        erase.set_halign(Gtk.Align.START)
        content.append(erase)
        dialog.present()
        return dialog
