"""Reading viewport navigation, independent of the text insertion cursor.

GTK is imported only by the focus guard, keeping the scheduling/geometry
behavior testable without a display. Plain arrows work across the reader.
"""

from .keyboard_navigation import navigation_for, scroll_target


def _gtk():
    from gi.repository import Gtk
    return Gtk


class KeyboardNavigationMixin:
    def reading_navigation_has_focus(self, *, page_arrow=False):
        if (self._closing or self.book is None
                or self.stack.get_visible_child_name() != "reader"):
            return False
        if (getattr(self, "_accessibility_popup_tick", None) is not None
                or getattr(self, "_native_chooser", None) is not None
                or getattr(getattr(self, "_portal_chooser", None), "active", False)
                or self._immersive_visible_dialog()):
            return False
        # A popover can retain the old focus while opening. Check known popup
        # roots without traversing thousands of library/outline row widgets.
        for name in ("page_jump_popover", "reading_context_popover", "search_popover", "reader_tools_popover", "operation_popover"):
            popup = getattr(self, name, None)
            if popup is not None and popup.get_visible():
                return False
        for name in ("bookmarks_button", "main_menu_button", "accessibility_button", "page_layout_button",
                     "auto_scroll_menu"):
            button = getattr(self, name, None)
            popup = button.get_popover() if button is not None else None
            if popup is not None and popup.get_visible():
                return False
        focus = self.get_focus()
        if focus is None:
            return True
        if focus.get_root() is not self:
            return False
        # The context menu is parented to reader_scroll: ancestry alone would
        # otherwise mistake its buttons for part of the reading viewport.
        Gtk = _gtk()
        ancestor = focus
        while ancestor is not None:
            if isinstance(ancestor, Gtk.Popover):
                return False
            if page_arrow and (isinstance(ancestor, Gtk.Editable)
                               or (isinstance(ancestor, Gtk.TextView) and ancestor.get_editable())):
                return False
            ancestor = ancestor.get_parent()
        # The window captures bare arrows before the focused toolbar, scale
        # or outline consumes them. Other navigation stays viewport-local.
        if page_arrow:
            return True
        surface = getattr(self, "text_columns", self.reader_scroll)
        return focus is surface or focus.is_ancestor(surface)

    def focus_reading_surface(self):
        if self._closing or self.book is None:
            return
        # Focusing a child inside GtkScrolledWindow makes GTK scroll that
        # child into view. The document canvas can be several pages tall:
        # focus its stationary outer viewport instead, preserving position.
        (self.text_columns if self.is_paged() else self.text_view).grab_focus()

    def reading_pointer_pressed(self, gesture, _count, x, y):
        self.stop_strip_scroll()
        from gi.repository import Gdk, Gtk

        device = gesture.get_current_event_device()
        touch = device is not None and device.get_source() == Gdk.InputSource.TOUCHSCREEN
        target = self.reader_scroll.pick(x, y, Gtk.PickFlags.DEFAULT)
        scrollbar = False
        while target is not None and target is not self.reader_scroll:
            if isinstance(target, Gtk.Scrollbar):
                scrollbar = True
                break
            target = target.get_parent()
        # A text/image click can start a selection, so stop there as before;
        # the scrollbar and touch swipe remain page navigation.
        self.manual_scroll(keep_auto_scroll=touch or scrollbar)
        if self.is_paged() and not scrollbar:
            self.focus_reading_surface()

    def _navigation_end_offset(self, index):
        return 100000 if self.is_paged() else len(self.book.chapters[index].text)

    def go_book_edge(self, end):
        if not self.book:
            return
        self.manual_scroll()
        index = len(self.book.chapters) - 1 if end else 0
        offset = self._navigation_end_offset(index) if end else 0
        self.remember_jump(index, offset)
        if self.is_paged() and self.scan_split_active() and (index != self.chapter_index or self._scan_half != int(end)):
            self.display_chapter(index, offset, scan_half=int(end))
        elif index != self.chapter_index:
            self.display_chapter(index, offset)
        else:
            self.restore_position(offset)
        self.queue_progress_save()

    def handle_reader_navigation(self, key_name, modifiers):
        action = navigation_for(key_name, modifiers)
        page_arrow = action in {"turn-previous", "turn-next", "line-up", "line-down"}
        if action is None or not self.reading_navigation_has_focus(page_arrow=page_arrow):
            return False
        # Initial raster layout has no meaningful scrollbar. Do not turn a
        # loading placeholder into a new saved/restored document position.
        if self.is_paged() and not self._document_ready and action not in {"book-start", "book-end"}:
            return True
        if self._restoring and action in {"line-up", "line-down", "page-up", "page-down",
                                           "turn-previous", "turn-next"}:
            # A chapter switch or distant text mark needs a few layout frames.
            # Repeated page keys must not use the preceding chapter's range.
            return True
        if self.is_paged() and action in {"line-up", "line-down"}:
            # Raster documents scroll in small logical-pixel steps; horizontal
            # arrows and Page Up/Down keep their explicit page-turn behavior.
            if self._document_render_pending or self._scroll_key == key_name:
                return True
            if self._auto_scroll_tick is not None:
                from gi.repository import GLib

                self._auto_manual_until = GLib.get_monotonic_time() + 250000
            self.manual_scroll(keep_auto_scroll=True)
            direction = -1 if action == "line-up" else 1
            if self._strip is None and self.document_scroll_at_edge(direction):
                self.turn_document_scroll_edge(direction)
                return True
            self.queue_document_scroll(32. * direction, cap=96.)
            if self._strip_scroll_tick is not None:
                self._scroll_key = key_name
            return True
        if action in {"line-up", "line-down"}:
            # Text documents use the same manual-scroll meaning as raster
            # documents: small steps, not explicit page/spread turns.
            direction = -1 if action == "line-up" else 1
            if self._auto_scroll_tick is not None:
                from gi.repository import GLib

                self._auto_manual_until = GLib.get_monotonic_time() + 250000
            self.manual_scroll(keep_auto_scroll=True)
            adjustment = self.reader_scroll.get_vadjustment()
            value = adjustment.get_value()
            lower = adjustment.get_lower()
            limit = max(lower, adjustment.get_upper() - adjustment.get_page_size())
            if (direction > 0 and value >= limit - .5) or (direction < 0 and value <= lower + .5):
                target = self.chapter_index + direction
                if 0 <= target < len(self.book.chapters):
                    offset = 0 if direction > 0 else self._navigation_end_offset(target)
                    self.display_chapter(target, offset, auto_scroll=True)
            else:
                # The text layout may validate more paragraphs after this
                # key press. Preserve pixel motion just as auto-scroll does.
                self.text_view.continuous_scroll = True
                self.text_view.queue_draw()
                adjustment.set_value(min(limit, max(lower, value + direction * 32.)))
            self.queue_progress_save()
            return True
        if action in {"turn-previous", "turn-next", "page-up", "page-down"}:
            self.move_reading_spread(-1 if action in {"turn-previous", "page-up"} else 1)
            return True
        if action in {"book-start", "book-end"}:
            self.go_book_edge(action == "book-end")
            return True
        self.manual_scroll()
        adjustment = self.reader_scroll.get_vadjustment()
        value, lower, upper, size = (adjustment.get_value(), adjustment.get_lower(),
                                     adjustment.get_upper(), adjustment.get_page_size())
        target = scroll_target(action, value, lower, upper, size, adjustment.get_step_increment())
        adjustment.set_value(target)
        if self.is_paged():
            # Record the new fraction after moving, so an in-flight scale/size
            # render cannot restore the snapshot from before this key press.
            self.document_position.user_input(self.document_geometry(), self.visible_offset())
        elif action in {"start", "end"}:
            # GtkTextView validates distant lines lazily. A text mark reaches
            # the true end even when its current scrollbar maximum is stale.
            self.restore_position(0 if action == "start" else self._navigation_end_offset(self.chapter_index))
        self.queue_progress_save()
        return True
