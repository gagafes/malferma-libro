"""One active sheet and two bounded neighbours in a native GTK viewport."""
from math import exp

from gi.repository import Gdk, GLib, Gtk

from .live_i18n import localized as _
from .native_process import native_process_cancellation
from .tasks import OperationToken


class ContinuousMixin:
    def init_continuous(self):
        from .region_ui import PagePicture

        self.neighbours = {}
        self._strip_resume = None
        self._strip = None
        self._strip_load = None
        self._strip_token = None
        self._rebasing = False
        self._strip_scroll_tick = None
        self._strip_scroll_pending = 0.
        self._strip_scroll_time = None
        self._scroll_key = None
        self._scroll_speed = 0.
        self._strip_scroll_activity = 0
        for direction in (-1, 1):
            picture = PagePicture(can_shrink=False, valign=Gtk.Align.START)
            column = self.document_sheet(picture)
            column.set_halign(Gtk.Align.CENTER)
            column.set_visible(False)
            self.document_canvas.insert_child_after(
                column, self.document_notice if direction < 0 else self.document_pages)
            self.neighbours[direction] = picture
        self.sheet_widgets = [*self.document_pictures, *self.neighbours.values()]

    def continuous_available(self):
        return (self.is_paged() and self.reading_spread_size() == 1
                and self.record.get("document_fit", "width") == "width"
                and not self.scan_split_active())

    def sync_continuous(self):
        available = self.continuous_available()
        with self.continuous_switch.handler_block(self._continuous_handler):
            # For normal single-page fixed-layout reading, manual scrolling
            # should be a continuous strip unless explicitly disabled.
            default = self.is_paged() and self.record.get("format", "").casefold() in {"pdf", "djvu", "cbz"}
            enabled = self.record.get("document_continuous", default) if self.is_paged() else False
            self.continuous_switch.set_active(available and bool(enabled))
        self.continuous_switch.get_parent().set_visible(self.is_paged() and self.reading_spread_size() == 1
                                                       and not self.scan_split_active())
        self.continuous_switch.set_sensitive(available)

    def continuous_changed(self, control, _prop):
        if not self.continuous_available():
            return
        offset = self.current_offset()
        if self.feature_save(self.record["id"], "document_continuous", control.get_active()):
            self.pause_auto_scroll()
            self.render_document_page(offset, image_only=self._document_ready)
        self.sync_continuous()

    def stop_strip_scroll(self):
        if self._strip_scroll_tick is not None:
            self.reader_scroll.remove_tick_callback(self._strip_scroll_tick)
            self._strip_scroll_tick = None
        self._strip_scroll_pending = 0.
        self._strip_scroll_time = None
        self._scroll_key = None

    def move_strip_pixels(self, delta):
        # Compute consumed distance before applying it: follow_strip() can
        # synchronously rebase the local GTK adjustment to the next sheet.
        adjustment = self.reader_scroll.get_vadjustment()
        value = adjustment.get_value()
        target = max(adjustment.get_lower(), min(adjustment.get_upper()-adjustment.get_page_size(),
                                                 value + delta))
        adjustment.set_value(target)
        return target-value

    def document_scroll_at_edge(self, direction):
        adjustment = self.reader_scroll.get_vadjustment()
        edge = (adjustment.get_upper() - adjustment.get_page_size()
                if direction > 0 else adjustment.get_lower())
        value = adjustment.get_value()
        return value >= edge - .5 if direction > 0 else value <= edge + .5

    def turn_document_scroll_edge(self, direction):
        """Continue classic document scrolling at the adjacent page's near edge."""
        self.stop_strip_scroll()
        if self.turn_scan_half(direction, backwards_bottom=True, animate=False):
            return True
        count = self.reading_spread_size()
        target = ((self.chapter_index // count + 1) * count if direction > 0
                  else (self.chapter_index - 1) // count * count)
        if not 0 <= target < len(self.book.chapters):
            return False
        self.display_chapter(target, 0 if direction > 0 else 100000, auto_scroll=True)
        return True

    def scroll_strip(self, controller, dy):
        """Touchpad movement is direct; wheel notches are interpolated.

        Drive the adjustment with *relative* increments so the animation is
        continuous even when a neighbour is inserted or a sheet is rebased.
        """
        self._scroll_key = None
        unit = controller.get_unit()
        if unit == Gdk.ScrollUnit.SURFACE:
            self.stop_strip_scroll()
            self.move_strip_pixels(dy)
            return True
        if unit != Gdk.ScrollUnit.WHEEL:
            return False
        adjustment = self.reader_scroll.get_vadjustment()
        distance = dy * max(32., min(128., adjustment.get_page_size()*.115))
        return self.queue_document_scroll(distance)

    def queue_document_scroll(self, distance, *, cap=None):
        """Share bounded, relative scroll animation between wheel and keys."""
        adjustment = self.reader_scroll.get_vadjustment()
        if self._strip is None and adjustment.get_upper() - adjustment.get_page_size() <= adjustment.get_lower() + .5:
            return True
        if self._strip_scroll_tick is None or self._strip_scroll_pending * distance < 0:
            self._scroll_speed = 0.
            self._strip_scroll_pending = 0.
        if cap is None:
            cap = max(128., min(512., adjustment.get_page_size()))
        self._strip_scroll_pending = max(-cap, min(cap, self._strip_scroll_pending + distance))
        self._strip_scroll_activity = GLib.get_monotonic_time()
        if self._strip_scroll_tick is None:
            self._strip_scroll_time = None
            self._strip_scroll_tick = self.reader_scroll.add_tick_callback(self.advance_strip_scroll)
        return True

    def advance_strip_scroll(self, _widget, clock):
        def finish():
            self._scroll_key = None
            self._strip_scroll_tick = None
            self._strip_scroll_pending = 0.
            self._strip_scroll_time = None
            return GLib.SOURCE_REMOVE

        if (self._closing or not self.is_paged() or not self._document_ready
                or self._restoring or self._document_render_pending):
            return finish()
        moment = clock.get_frame_time()
        elapsed = (moment - self._strip_scroll_time)/1_000_000 if self._strip_scroll_time is not None else 1/60
        self._strip_scroll_time = moment
        elapsed = max(0., min(1/30, elapsed))
        pending = self._strip_scroll_pending
        if self._scroll_key:
            # Frame time drives held keys, independent of OS repeat delay/rate.
            # Keep a short braking distance across sheet changes.
            step = min(16., 480 * elapsed)
            self._scroll_speed = 480.
            self._strip_scroll_pending = 24. if pending > 0 else -24.
        elif abs(pending) <= .25:
            self.move_strip_pixels(pending)
            return finish()
        else:
            # Critically damped motion. A new notch extends the target but
            # preserves velocity instead of restarting a fast first frame.
            rate = 19.
            remaining = abs(pending)
            decay = exp(-rate * elapsed)
            slope = rate * remaining - self._scroll_speed
            travel = remaining - (remaining + slope * elapsed) * decay
            self._scroll_speed = min(1200., (self._scroll_speed + rate * slope * elapsed) * decay)
            step = min(remaining, 1200 * elapsed, max(0., travel))
        moved = self.move_strip_pixels(step if pending > 0 else -step)
        self._strip_scroll_pending -= moved
        if abs(moved) > .01:
            self._strip_scroll_activity = GLib.get_monotonic_time()
        elif (self._strip is None or (pending > 0 and self.chapter_index + 1 == self.page_document.page_count)
              or (pending < 0 and self.chapter_index == 0)
              or GLib.get_monotonic_time()-self._strip_scroll_activity > 1_000_000):
            # At the book's end or an unavailable neighbour, do not spin.
            return finish()
        return GLib.SOURCE_CONTINUE

    def clear_strip(self):
        self.stop_strip_scroll()
        if self._strip_token is not None:
            self._strip_token.cancel()
            self._strip_token = None
        self._strip_resume = None
        self._strip = None
        self._strip_load = None
        self.document_pages.set_size_request(-1, -1)
        self.document_pages.set_margin_bottom(0)
        for picture in self.neighbours.values():
            picture.get_parent().set_visible(False)
            picture.get_parent().set_margin_bottom(0)
            picture.sheet = picture.draft = picture.text_selection = None
            picture.set_paintable(None)

    def begin_strip(self, entry, text, load):
        self._strip = {self.chapter_index: (*entry, text)}
        self._strip_load = load
        self.document_pages.set_size_request(-1, self._document_view_height)
        self.document_pages.set_margin_bottom(12 if self.chapter_index+1 < self.page_document.page_count else 0)
        self.queue_neighbours()

    def queue_neighbours(self, direction=1, *, moving=False):
        if self._strip_token:
            self._strip_token.cancel()
        token = self._strip_token = OperationToken()
        load = self._strip_load
        index = self.chapter_index
        count = self.page_document.page_count
        missing = [i for i in (index + direction, index - direction) if 0 <= i < count and i not in self._strip]
        if not missing:
            return

        def work():
            with native_process_cancellation(token):
                for i in missing:
                    token.check()
                    try:
                        result = load(i)
                    except (ValueError, OSError, GLib.Error):
                        continue
                    token.check()
                    GLib.idle_add(self.accept_neighbour, token, i, result, priority=GLib.PRIORITY_DEFAULT)

        def prepare():
            if not token.cancelled and not self._closing:
                self.executor.submit(work)
            return GLib.SOURCE_REMOVE

        # A boundary crossing has already consumed one of the prepared sheets.
        # Refill it promptly, but debounce a new layout while zooming/resizing.
        GLib.timeout_add(16 if moving else 32, prepare)

    def strip_height(self, direction):
        if direction == 0:
            row = self.document_pages
        else:
            row = self.neighbours[direction].get_parent()
        return row.measure(Gtk.Orientation.VERTICAL, -1)[1] if row.get_visible() else 0

    def strip_range(self):
        adjustment = self.reader_scroll.get_vadjustment()
        if self._strip is None:
            return 0, max(0, adjustment.get_upper() - adjustment.get_page_size())
        start = self.strip_height(-1)
        distance = self.strip_height(0)
        if self.chapter_index + 1 == self.page_document.page_count:
            distance = max(0, distance - adjustment.get_page_size())
        return start, distance

    def strip_place(self, value):
        # GTK normally updates the upper bound during the following allocation.
        # Move it and the origin together when a row is inserted above the view.
        adjustment = self.reader_scroll.get_vadjustment()
        height = sum(self.strip_height(d) for d in (-1, 0, 1))
        adjustment.configure(value, 0, max(height, adjustment.get_page_size()),
                             adjustment.get_step_increment(), adjustment.get_page_increment(),
                             adjustment.get_page_size())

    def set_strip_sheet(self, direction, page):
        from .app import bind, DocumentPaintable
        picture = self.neighbours[direction] if direction else self.document_picture
        if page not in self._strip:
            picture.sheet = picture.draft = picture.text_selection = None
            picture.set_paintable(None)
            picture.get_parent().set_visible(False)
            return
        texture, layout, _intrinsic, _text = self._strip[page]
        picture.sheet = self.record, page, self.record.get("document_rotation", 0)
        picture.draft = picture.text_selection = None
        picture.set_paintable(DocumentPaintable(texture, layout.logical_width, layout.logical_height, layout))
        picture.set_size_request(layout.logical_width, layout.logical_height)
        row = picture.get_parent() if direction else self.document_pages
        if direction:
            row.set_size_request(-1, self._document_view_height)
        row.set_margin_bottom(12 if page+1 < self.page_document.page_count else 0)
        picture.get_parent().set_visible(True)
        bind(picture, alternative_text=_("Page {page} of {pages}").format(
            page=page + 1, pages=self.page_document.page_count))

    def strip_links(self):
        start = min(self._strip)
        rotations = tuple(self._strip[i][2] for i in sorted(self._strip))
        self.load_fixed_links(self.page_document, start, len(self._strip),
                              self.record.get("document_rotation", 0), rotations)
        self._fixed_page_rotations = (self._strip[self.chapter_index][2],)

    def accept_neighbour(self, token, index, result):
        if self._closing or token.cancelled or self._strip_token is not token:
            return GLib.SOURCE_REMOVE
        self._rebasing = True
        try:
            # Capture before making the neighbour visible: GTK may already
            # adjust the viewport during the visibility/size notification.
            # Applying its shift twice would jump an entire page.
            y = self.reader_scroll.get_vadjustment().get_value()
            self._strip[index] = result
            direction = index - self.chapter_index
            self.set_strip_sheet(direction, index)
            if direction < 0:
                y += self.strip_height(-1)
            elif self._strip_resume is not None:
                start, distance = self.strip_range()
                y = start + distance * self.scan_view_offset(self._strip_resume) / 100000
                self._strip_resume = None
            self.strip_place(y)
            self.strip_links()
            if not self._restoring:
                self.document_position.restored(self.document_geometry(), self.visible_offset())
        finally:
            self._rebasing = False
        return GLib.SOURCE_REMOVE

    def follow_strip(self):
        if self._strip is None or self._restoring or self._rebasing or self._document_render_pending:
            return
        adjustment = self.reader_scroll.get_vadjustment()
        y = adjustment.get_value()
        start = self.strip_height(-1)
        end = start + self.strip_height(0)
        if y >= end - .5:
            direction, offset = 1, max(0, y - end)
        elif y < start - .5:
            direction, offset = -1, y
        else:
            return
        page = self.chapter_index + direction
        if page not in self._strip:
            return
        if self._auto_scroll_tick is not None and self.sleep_due(end=True):
            adjustment.set_value(max(start, end - adjustment.get_page_size()))
            return
        self._rebasing = True
        try:
            self._strip = {i: data for i, data in self._strip.items() if abs(i - page) <= 1}
            self.book.chapters[self.chapter_index].text = ""
            self.chapter_index = self._layout_page_anchor = page
            for d in (-1, 0, 1):
                self.set_strip_sheet(d, page + d)
            self.strip_place(self.strip_height(-1) + offset)
            self.document_position.restored(self.document_geometry(), self.visible_offset())
            text = self._strip[page][3]
            self.book.chapters[page].text = text
            self.set_reader_text(text)
            self.update_accessibility_state()
            self.paint_quotes()
            self.strip_links()
            self._chapter_switch = True
            try:
                self.select_outline_position(page, 0)
            finally:
                self._chapter_switch = False
            self.update_page_number()
            self.refresh_bookmarks()
            self.queue_progress_save()
            self.queue_neighbours(direction, moving=True)
        finally:
            self._rebasing = False
