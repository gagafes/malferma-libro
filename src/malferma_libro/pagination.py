"""Whole-book page labels and legacy toolkit-independent screen calculations.

Text books use stable reference pages across the entire text, independently
of chapter boundaries. Fixed-layout documents retain their original pages.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from .book_pagination import PageSpan, reference_page_position, reference_page_range
from .storage import PAGE_TURN_DURATIONS_US


def turn_progress(t):
    """Integrate a smooth velocity ramp with a steady middle half."""
    t = min(1.0, max(0.0, t))
    if t > 0.75:
        return 1.0 - turn_progress(1.0 - t)
    if t >= 0.25:
        return (t - 0.125) / 0.75
    x = 4 * t
    # Integral of smootherstep: zero acceleration and jerk at each join.
    return x ** 4 * (2.5 - 3 * x + x * x) / 3


@dataclass(frozen=True)
class PageNumber:
    page: int
    pages: int


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result


def scroll_page_number(lower, upper, page_size, value) -> PageNumber:
    """Return the current screen and total screens in one text chapter.

    The normal screen is floor((value-lower)/page_size)+1. At the bottom it
    becomes ceil((upper-lower)/page_size): otherwise, a partially filled last
    screen could never be selected because the maximum scroll value is
    upper-page_size. The last screen can therefore overlap the preceding one.
    Tiny floating-point errors do not create an extra page or hide the last.
    Empty, short or invalid geometry safely returns page 1 of 1.
    """
    lower, upper, viewport = map(_number, (lower, upper, page_size))
    if (lower is None or upper is None or viewport is None
            or not all(math.isfinite(item) for item in (lower, upper, viewport))
            or viewport <= 0):
        return PageNumber(1, 1)
    content = upper - lower
    if not math.isfinite(content) or content <= viewport:
        return PageNumber(1, 1)
    ratio = content / viewport
    if not math.isfinite(ratio):
        return PageNumber(1, 1)
    nearest = round(ratio)
    pages = max(1, nearest if math.isclose(ratio, nearest, rel_tol=1e-12, abs_tol=1e-9)
                else math.ceil(ratio))
    if pages == 1:
        return PageNumber(1, 1)
    maximum = upper - viewport
    position = _number(value)
    if position is None or math.isnan(position):
        position = lower
    position = max(lower, min(maximum, position))
    if math.isclose(position, maximum, rel_tol=1e-12, abs_tol=1e-6):
        return PageNumber(pages, pages)
    page = math.floor((position - lower) / viewport) + 1
    return PageNumber(max(1, min(pages, page)), pages)


def document_page_number(index, count) -> PageNumber:
    """Return the one-based document page, independently of image zoom/scroll."""
    if type(count) is not int or count < 1:
        count = 1
    if type(index) is not int:
        index = 0
    return PageNumber(max(1, min(count, index + 1)), count)


class PageNumberMixin:
    """Show the whole-book position and support direct page navigation."""

    def init_page_numbers(self, reader_overlay):
        from gi.repository import Gtk, Pango
        from .app import accessible_label, bind
        from .live_i18n import localized as _

        self._compact_footer = False
        self.page_number_label = Gtk.Label(
            halign=Gtk.Align.CENTER,
            can_focus=False,
            xalign=1.0,
            width_chars=22, max_width_chars=22, ellipsize=Pango.EllipsizeMode.END,
        )
        self.page_number_label.add_css_class("reader-page-number")
        self.reading_progress = Gtk.Label(width_chars=4, max_width_chars=4, ellipsize=Pango.EllipsizeMode.END)
        self.reading_progress.add_css_class("reader-progress-percent")
        separator = self.page_number_separator = Gtk.Label(label="·")
        separator.add_css_class("dim-label")
        separator.update_state([Gtk.AccessibleState.HIDDEN], [True])
        position = self.page_position = Gtk.Box(spacing=6)
        position.add_css_class("page-position")
        for item in (self.page_number_label, separator, self.reading_progress):
            position.append(item)
        self.page_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 2, 1)
        self.page_scale.add_css_class("reader-page-scale")
        self.page_scale.set_draw_value(False)
        self.page_scale.set_round_digits(0)
        self.page_scale.set_hexpand(True)
        self.page_scale.set_valign(Gtk.Align.CENTER)
        self.page_scale.get_adjustment().set_page_increment(10)
        bind(self.page_scale, tooltip_text=_("Pages"))
        accessible_label(self.page_scale, _("Pages"))
        self._page_seek_source = None
        self._spread_turns = []
        self._page_seek_target = None
        self._page_number_state = None
        self._current_page_span = None
        self._page_scale_handler = self.page_scale.connect("value-changed", self.queue_page_seek)
        self.reader_footer = Gtk.Box(spacing=10, visible=False)
        self.reader_footer.add_css_class("reader-footer")
        self.reader_footer.append(self.link_navigation)
        self.footer_main = Gtk.Box(spacing=10, hexpand=True)
        self.reader_footer.append(self.footer_main)
        self.footer_main.append(self.page_scale)
        self.footer_main.append(position)
        self.footer_space = Gtk.Box(hexpand=True, visible=False)
        self.footer_main.append(self.footer_space)
        self.bottom_bars = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.bottom_bars.append(self.reader_footer)
        reader_overlay.set_child(None)
        self.reader_surface = Gtk.Box(vexpand=True, hexpand=True)
        self.reader_surface.set_direction(Gtk.TextDirection.LTR)
        self.reader_surface.add_css_class("reader-surface")
        self.reader_scroll.set_vexpand(True)
        swipe = Gtk.GestureSwipe(touch_only=True)
        swipe.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        swipe.connect("swipe", self.turn_by_swipe)
        self.reader_surface.add_controller(swipe)
        self._touchpad_axis = None
        touchpad = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        touchpad.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        touchpad.connect("scroll-begin", self.begin_touchpad_turn)
        touchpad.connect("scroll", self.track_touchpad_turn)
        touchpad.connect("scroll-end", self.end_touchpad_turn)
        self.reader_surface.add_controller(touchpad)
        self.init_text_spread()
        self.reader_surface.append(self.text_columns)
        reader_overlay.set_child(self.reader_surface)
        self._turn_scale = None
        self._turn_tick = None
        self._page_paintable = Gtk.WidgetPaintable.new(self.reader_surface)
        from .page_text_view import PageTurn
        self._turn_picture = PageTurn(self.text_columns.get_margin_top())
        reader_overlay.add_overlay(self._turn_picture)
        self._page_number_adjustment = self.reader_scroll.get_vadjustment()
        # scroll_changed already handles motion, including strip transitions.
        self._page_number_handler = self._page_number_adjustment.connect("changed", self.scroll_page_number)
        self.update_page_number()

    def advance_turn_scale(self, progress):
        if self._turn_scale is None:
            return
        start, target = self._turn_scale
        with self.page_scale.handler_block(self._page_scale_handler):
            self.page_scale.get_adjustment().set_value(start + (target - start) * progress)
        if progress >= 1:
            self._turn_scale = None

    def set_scale_position(self, target, spreads):
        self._turn_scale = None
        scale = self.page_scale
        adjustment = scale.get_adjustment()
        start = adjustment.get_value()
        with scale.handler_block(self._page_scale_handler):
            if adjustment.get_upper() != spreads:
                adjustment.configure(target, 1, spreads, 1, 10, 0)
                return
            if start == target:
                return
            if self._turn_tick is None or not scale.get_mapped():
                adjustment.set_value(target)
                return
        # The thumb and the paper use the same frame and easing function.
        self._turn_scale = (start, target)

    def cancel_page_seek(self):
        if self._page_seek_target is not None:
            self._page_seek_target = None
            self._page_number_state = None
        if self._page_seek_source is not None:
            from gi.repository import GLib

            GLib.source_remove(self._page_seek_source)
            self._page_seek_source = None
            self._page_number_state = None

    def reading_spread_size(self):
        return self._reading_spread_size

    def begin_touchpad_turn(self, controller):
        self._touchpad_axis = "pending"
        self._touchpad_distance = 0.0

    def track_touchpad_turn(self, controller, dx, dy):
        if self._touchpad_axis is None or not self.book:
            return False
        if self._touchpad_axis == "pending":
            if not dx and not dy:
                return False
            if self.is_paged():
                horizontal = self.reader_scroll.get_hadjustment()
                if horizontal.get_upper() > horizontal.get_page_size() + 1 or abs(dy) >= abs(dx):
                    self._touchpad_axis = None
                    return False
            self._touchpad_axis = "x" if abs(dx) > abs(dy) else "y"
        self._touchpad_distance += dx if self._touchpad_axis == "x" else dy
        return True

    def end_touchpad_turn(self, controller):
        from gi.repository import Gdk

        axis, self._touchpad_axis = self._touchpad_axis, None
        if axis not in ("x", "y"):
            return
        pixels = hasattr(controller, "get_unit") and controller.get_unit() == Gdk.ScrollUnit.SURFACE
        if abs(self._touchpad_distance) >= (45 if pixels else 1):
            self.move_reading_spread(1 if self._touchpad_distance > 0 else -1)

    def turn_by_swipe(self, gesture, vx, vy):
        if not self.book or abs(vx) < 150 or abs(vx) < 1.5 * abs(vy):
            return
        if self.is_paged():
            horizontal = self.reader_scroll.get_hadjustment()
            if horizontal.get_upper() > horizontal.get_page_size() + 1:
                return
        self.move_reading_spread(1 if vx < 0 else -1)

    def finish_page_transition(self):
        if self._turn_tick is not None:
            self.reader_surface.remove_tick_callback(self._turn_tick)
            self._turn_tick = None
        self.advance_turn_scale(1.0)
        self._turn_picture.clear()

    def start_page_transition(self, direction):
        self.finish_page_transition()
        surface = self.reader_surface
        duration = PAGE_TURN_DURATIONS_US[self.library.settings["page_turn_animation"]]
        if not duration or not surface.get_mapped() or not surface.get_settings().get_property("gtk-enable-animations"):
            return
        size = surface.get_width(), surface.get_height()
        image = self._page_paintable.get_current_image()
        if image.get_intrinsic_width() <= 0 or image.get_intrinsic_height() <= 0:
            return
        picture = self._turn_picture
        picture.begin(image, direction, self._turn_paper)
        book = self.book
        started = surface.get_frame_clock().get_frame_time()
        ready = None

        def turn(widget, clock):
            nonlocal ready
            now = clock.get_frame_time()
            if self.book is book and size == (widget.get_width(), widget.get_height()):
                # Keep the last complete frame through the short layout pass.
                # Slow document renders must still show their loading indicator.
                if (self._restoring or (self.is_paged() and not self._document_ready)) and now - started < 150_000:
                    return True
                if ready is None:
                    ready = now
                progress = turn_progress((now - ready) / duration)
                if progress < 1:
                    picture.advance(progress)
                    self.advance_turn_scale(progress)
                    return True
            self._turn_tick = None
            self.finish_page_transition()
            return False

        self._turn_tick = surface.add_tick_callback(turn)

    def move_reading_spread(self, direction):
        if self._restoring or not self.book or (self.is_paged() and not self._document_ready):
            return
        size = self.reading_spread_size()
        if self.is_paged():
            if self.turn_scan_half(direction):
                self.queue_progress_save()
                return
            target = (self.chapter_index // size + direction) * size
            if direction < 0 and self.chapter_index % size:
                target = self.chapter_index // size * size
            if 0 <= target < len(self.book.chapters):
                self.start_page_transition(direction)
                self.display_chapter(target, 0, save=False, auto_scroll=True)
                self.queue_progress_save()
            return

        start, end = self.visible_text_offsets()
        chapter = self.book.chapters[self.chapter_index]
        layout = (id(self.book), self.chapter_index, size, self._reader_layout_key)
        adjustment = self.reader_scroll.get_vadjustment()
        bottom = adjustment.get_upper() - adjustment.get_page_size()
        if direction > 0 and start < end < len(chapter.text) and adjustment.get_value() < bottom - 0.01:
            self._spread_turns.append((layout, end, start))
            del self._spread_turns[:-128]
            self.start_page_transition(direction)
            self.manual_scroll(keep_auto_scroll=True)
            self.restore_position(end)
        elif direction < 0 and start > 0:
            if self._spread_turns and self._spread_turns[-1][:2] == (layout, start):
                _layout, _current, offset = self._spread_turns.pop()
            else:
                view = self.text_view
                rectangle = view.get_visible_rect()
                _found, iterator, _trailing = view.get_iter_at_position(
                    rectangle.x, max(0, rectangle.y - size * rectangle.height),
                )
                if not view.starts_display_line(iterator):
                    view.backward_display_line_start(iterator)
                offset = self.reader_text_offset(iterator)
            self.start_page_transition(direction)
            self.manual_scroll(keep_auto_scroll=True)
            self.restore_position(offset)
        else:
            target = self.chapter_index + direction
            if 0 <= target < len(self.book.chapters):
                offset = 0 if direction > 0 else len(self.book.chapters[target].text)
                self.start_page_transition(direction)
                self.display_chapter(target, offset, auto_scroll=True)
        self.queue_progress_save()

    def build_page_jump(self):
        from gi.repository import Gtk
        from .app import accessible_label, button, margins, translated
        from .live_i18n import localized as _

        title = _("Go to page")
        popup = self.page_jump_popover = Gtk.Popover(has_arrow=False)
        menu = translated(Gtk.MenuButton, icon_name="go-jump-symbolic", tooltip_text=title, popover=popup)
        accessible_label(menu, title)
        box = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 6)
        box.append(translated(Gtk.Label, label=title, xalign=0))
        row = Gtk.Box(spacing=8)
        entry = self.page_jump_entry = Gtk.Entry(input_purpose=Gtk.InputPurpose.DIGITS, width_chars=6,
                                                 max_width_chars=10, max_length=10)
        accessible_label(entry, title)
        total = Gtk.Label()
        submit = button(title, self.submit_page_jump, compact=True, icon="go-next-symbolic")
        submit.add_css_class("suggested-action")
        for control in (entry, total, submit):
            row.append(control)
        box.append(row)
        popup.set_child(box)

        def prepare(*_):
            if self.book:
                span = self.current_page_span()
                total.set_label(f"/ {span.pages}")
                entry.set_text(str(span.first))
                entry.grab_focus()
                entry.select_region(0, -1)

        popup.connect("map", prepare)
        entry.connect("changed", lambda *_: submit.set_sensitive(self.jump_page_number() is not None))
        entry.connect("activate", self.submit_page_jump)
        return menu

    def jump_page_number(self):
        value = self.page_jump_entry.get_text().strip()
        if self.book and value.isdecimal() and 1 <= int(value) <= self.current_page_span().pages:
            return int(value)
        return None

    def submit_page_jump(self, *_):
        page = self.jump_page_number()
        if page is not None:
            self.page_jump_popover.popdown()
            self.cancel_page_seek()
            self.seek_page(page)
            self.focus_reading_surface()

    def queue_page_seek(self, scale):
        from gi.repository import GLib

        self._turn_scale = None
        self.stop_strip_scroll()
        self.cancel_page_seek()
        if self._current_page_span is None or self._closing:
            return
        paged = self.is_paged()
        size = self.reading_spread_size() if paged else 1
        page = (round(scale.get_value()) - 1) * size + 1
        total = self._current_page_span.pages
        self.bind_page_number(PageSpan(page, min(page + size - 1, total), total), paged)
        # Live feedback while dragging, with one render for a burst of input.
        self._page_seek_source = GLib.timeout_add(120, self.seek_page, page)

    def seek_page(self, page):
        self.meter.pause()
        from gi.repository import GLib

        self._page_seek_source = None
        self._page_number_state = None
        if self.book is None or self._closing or self.stack.get_visible_child_name() != "reader":
            return GLib.SOURCE_REMOVE
        self.manual_scroll(keep_auto_scroll=True)
        if self.is_paged():
            chapter, offset = page - 1, 0
        else:
            chapter, offset = reference_page_position(self._reading_progress_index, page)
        destination = (chapter, offset)
        origin = (self.chapter_index, self.visible_offset())
        if destination != origin:
            self.remember_jump(chapter, offset)
            self.start_page_transition(1 if destination > origin else -1)
        if chapter != self.chapter_index:
            self.display_chapter(chapter, offset, auto_scroll=True)
        elif not self.is_paged() or self._document_ready:
            self.restore_position(offset)
        self._page_seek_target = page
        self._page_number_state = None
        self.update_page_number()
        self.queue_progress_save()
        return GLib.SOURCE_REMOVE

    @staticmethod
    def numbered_spread_page(view):
        from gi.repository import Gtk

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.add_css_class("spread-page")
        number = Gtk.Label(xalign=0.5, visible=False)
        number.add_css_class("spread-page-number")
        column.append(view)
        column.append(number)
        return column, number

    @staticmethod
    def document_sheet(picture):
        from gi.repository import Gtk

        sheet = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sheet.add_css_class("spread-page")
        sheet.append(picture)
        return sheet

    def watch_reader_layout(self, view):
        self.unwatch_reader_layout(view)
        self._layout_clock = view.get_frame_clock()
        self._text_geometry = None
        if self._layout_clock is not None:
            self._layout_handler = self._layout_clock.connect_after("layout", self.update_reader_layout)
            # A monitor change can affect raster density without resizing
            # the reader, including changes between two fractional scales.
            self._layout_surface = view.get_native().get_surface()
            prop = "scale" if hasattr(self._layout_surface, "get_scale") else "scale-factor"
            self._scale_handler = self._layout_surface.connect("notify::" + prop, self.request_reader_layout)
            self.request_reader_layout()

    def unwatch_reader_layout(self, _view):
        if self._layout_clock is not None:
            self._layout_surface.disconnect(self._scale_handler)
            self._layout_surface = None
            self._layout_clock.disconnect(self._layout_handler)
            self._layout_clock = None

    def request_reader_layout(self, *_args):
        if self._layout_clock is not None:
            from gi.repository import Gdk
            self._layout_clock.request_phase(Gdk.FrameClockPhase.LAYOUT)

    def text_geometry(self):
        return (self.text_view.get_width(), self.text_view.get_height(),
                tuple(view.get_width() for scroll, view in self.extra_text_columns if scroll.get_visible()))

    def remember_text_top(self):
        # A rewrapped first line can start before the original character.
        # Only actual navigation should replace that character.
        top = self.visible_offset()
        if self._reader_visible_anchor is None or top != self._reader_last_top:
            self._reader_visible_anchor = top
            self._reader_last_top = top
        return top

    def text_layout_range_changed(self, _adjustment, column=None):
        """Keep the text anchor through GTK's deferred paragraph validation."""
        from gi.repository import Gdk

        if (self._layout_clock is None or self._closing or not self.book or self.is_paged()
                or (column is not None and not column.get_visible())):
            return
        self._text_realign_pending = True
        self._layout_clock.request_phase(Gdk.FrameClockPhase.LAYOUT)

    def align_resized_text(self, _clock):
        """Align both columns after allocation, before GTK paints this frame."""
        if self._closing or not self.book or self.is_paged() or self._restoring:
            return
        geometry = self.text_geometry()
        if min(geometry[:2]) <= 0 or (geometry == self._text_geometry and not self._text_realign_pending):
            return
        if self.text_view.continuous_scroll and geometry == self._text_geometry:
            # GTK is validating more content at the existing viewport size,
            # not resizing the page. Do not snap pixel motion back to a
            # text line (an illustration can occupy hundreds of pixels).
            self._text_realign_pending = False
            return
        if self._reader_visible_anchor is None:
            self.remember_text_top()
        anchor = self._reader_visible_anchor
        self._text_realign_pending = False
        self._restoring = True
        self._pending_offset = anchor
        try:
            view = self.text_view
            adjustment = self.reader_scroll.get_vadjustment()
            target = view.get_iter_location(self.reader_iter_at_offset(anchor)).y
            delta = target - view.get_visible_rect().y
            if anchor == 0:
                adjustment.set_value(adjustment.get_lower())
            elif delta:
                adjustment.set_value(adjustment.get_value() + delta)
            self.sync_text_spread()
            self._reader_last_top = self.visible_offset()
            self._text_geometry = geometry
        finally:
            self._restoring = False
        self.update_progress_label(anchor)

    def text_view_start_offset(self, view):
        if view.whole_lines and not view.continuous_scroll:
            first, _end, _top, _bottom = view.page_lines()
            return self.reader_text_offset(first)
        rectangle = view.get_visible_rect()
        # A physical left edge can hit the logical end of an RTL line.
        _found, iterator, _trailing = view.get_iter_at_position(rectangle.x, rectangle.y)
        if not view.starts_display_line(iterator):
            view.backward_display_line_start(iterator)
        return self.reader_text_offset(iterator)

    def visible_text_offsets(self, view=None):
        """Return the visible text of one column or the full spread as character offsets."""
        # Reparenting can emit adjustment changes before replacing the old chapter index.
        chapter = max(0, min(self.chapter_index, len(self.book.chapters) - 1))
        length = len(self.book.chapters[chapter].text)
        if self._restoring or not self.text_view.get_mapped():
            offset = max(0, min(length, self._pending_offset))
            return offset, offset
        first_view = view or self.text_view
        if view is None:
            view = next((view for scroller, view in reversed(self.extra_text_columns)
                         if scroller.get_visible() and scroller.get_opacity() > 0), self.text_view)
        if view.whole_lines:
            first, end, _top, _bottom = view.page_lines()
            start = self.reader_text_offset(first) if view is first_view else self.text_view_start_offset(first_view)
            start = max(0, min(length, start))
            return start, max(start, min(length, self.reader_text_offset(end)))
        start = max(0, min(length, self.text_view_start_offset(first_view)))
        rectangle = view.get_visible_rect()
        if rectangle.height <= 0:
            return start, start
        _found, end, _trailing = view.get_iter_at_position(
            rectangle.x, rectangle.y + rectangle.height - 1,
        )
        if not view.starts_display_line(end):
            view.backward_display_line_start(end)
        if view.forward_display_line(end):
            if not view.starts_display_line(end):
                view.backward_display_line_start(end)
            stop = self.reader_text_offset(end)
        else:
            stop = length
        return start, max(start, min(length, stop))

    def update_spread_page_numbers(self, paged, single_span=None):
        from .app import bind
        from .live_i18n import localized as _, localized_join

        chapter = self.chapter_index
        columns = [(self.reader_scroll, self.text_view), *self.extra_text_columns]
        for (scroller, view), number in zip(columns, self.text_page_numbers):
            visible = not paged and scroller.get_visible()
            number.set_visible(visible)
            if visible:
                ready = not self._restoring and scroller.get_opacity() > 0 and view.get_mapped()
                number.set_opacity(1 if ready else 0)
                if ready:
                    span = single_span
                    if span is None:
                        start, end = self.visible_text_offsets(view)
                        span = reference_page_range(self._reading_progress_index, chapter, start, end)
                    number.set_label(str(span.first) if span.first == span.last else f"{span.first}–{span.last}")
                    bind(number, tooltip_text=localized_join(
                        " · ", (self.page_number_text(span), _("Reference pages for the whole book")),
                    ))

    def current_page_span(self):
        if self.is_paged():
            result = document_page_number(self.chapter_index, self.page_document.page_count)
            visible = sum(picture.get_paintable() is not None for picture in self.document_pictures)
            count = visible or self.reading_spread_size()
            return PageSpan(result.page, min(result.pages, result.page + count - 1), result.pages)
        start, end = self.visible_text_offsets()
        return reference_page_range(self._reading_progress_index, self.chapter_index, start, end)

    @staticmethod
    def page_number_text(span):
        from .live_i18n import localized as _

        if span.first == span.last:
            return _("Page {page} of {pages}").format(page=span.first, pages=span.pages)
        return _("Pages {first}–{last} of {pages}").format(
            first=span.first, last=span.last, pages=span.pages,
        )

    def scroll_page_number(self, *_args):
        # Pixel motion does not require recomputing page labels on every frame.
        # The scrolling tick refreshes them periodically; direct navigation
        # and layout changes still update immediately.
        if getattr(self, "_auto_scroll_tick", None) is None:
            self.update_page_number()

    def update_page_number(self, *_args):
        if not hasattr(self, "text_page_numbers"):
            return
        if (self.book is None or self._closing
                or self.stack.get_visible_child_name() != "reader"):
            self.cancel_page_seek()
            self._turn_scale = None
            self.reader_footer.set_visible(False)
            self._page_number_state = None
            self._current_page_span = None
            return
        if self._restoring or (not self.is_paged() and self._text_geometry != self.text_geometry()):
            return
        paged = self.is_paged()
        result = self._current_page_span = self.current_page_span()
        columns = self.reading_spread_size()
        self.update_spread_page_numbers(paged, result if columns == 1 else None)
        state = id(self.book), paged, result, columns, self._scan_half if self.scan_split_active() else None
        if self._page_seek_source is None and state != self._page_number_state:
            self._page_number_state = state
            self.bind_page_number(result, paged)
            page = self._page_seek_target
            if page is None or not result.first <= page <= result.last:
                page = result.first
            size = self.reading_spread_size() if paged else 1
            spreads = (result.pages + size - 1) // size
            self.set_scale_position((page - 1) // size + 1, spreads)
            self.page_scale.set_sensitive(spreads > 1)
            if hasattr(self, "reading_progress"):
                self.refresh_reading_progress()
        hidden = self.library.settings["hidden_reader_elements"]
        slider, counter, percent, speech = (key not in hidden for key in ("slider", "page_count", "percentage", "narration"))
        self.page_scale.set_visible(slider)
        self.footer_space.set_visible(not slider)
        self.page_number_label.set_visible(counter)
        self.page_number_separator.set_visible(counter and percent)
        self.reading_progress.set_visible(percent)
        self.page_position.set_visible(counter or percent)
        speech = speech and self.narration_possible()
        self.speech_frame.set_visible(speech)
        timer = "sleep_timer" not in hidden
        self.sleep_button.set_visible(timer)
        self.reader_footer.set_visible(slider or counter or percent or speech or timer
                                       or self.auto_scroll_controls.get_visible() or self.link_navigation.get_visible())

    def fit_reader_footer(self):
        # The outline can occupy up to 360 px even in a wide window.
        # Measure the actual page area and leave space for seeking.
        width = self.bottom_bars.get_width()
        if width <= 0:
            return
        from gi.repository import Gtk

        stacked = self.link_navigation.get_visible() and width < 650
        orientation = Gtk.Orientation.VERTICAL if stacked else Gtk.Orientation.HORIZONTAL
        if self.reader_footer.get_orientation() != orientation:
            self.reader_footer.set_orientation(orientation)
        self.set_footer_compact(self._compact_header or width < 720)

    def set_footer_compact(self, compact):
        if self._compact_footer == compact:
            return
        self._compact_footer = compact
        self.reader_footer.set_spacing(3 if compact else 10)
        self.footer_main.set_spacing(5 if compact else 10)
        self.page_position.set_spacing(3 if compact else 6)
        self.page_number_label.set_width_chars(9 if compact else 22)
        self.page_number_label.set_max_width_chars(18 if compact else 22)
        if self._current_page_span is not None and self._page_seek_source is None:
            self.bind_page_number(self._current_page_span, self.is_paged())

    def bind_page_number(self, span, paged):
        from .app import accessible_label, bind
        from .live_i18n import localized as _, localized_join

        text = self.page_number_text(span)
        suffix = f" · {self._scan_half+1}/2" if paged and self.scan_split_active() else ""
        if suffix:
            text = text + suffix
        hint = None if paged else _("Reference pages for the whole book")
        description = text if paged else localized_join(" · ", (text, hint))
        if self._compact_footer:
            current = str(span.first) if span.first == span.last else f"{span.first}–{span.last}"
            text = f"{current} / {span.pages}{suffix}"
        bind(self.page_number_label, label=text, tooltip_text=description)
        accessible_label(self.page_number_label, description)

    def close_page_numbers(self):
        self._turn_scale = None
        self.finish_page_transition()
        self._page_paintable.set_widget(None)
        self.cancel_page_seek()
        adjustment = getattr(self, "_page_number_adjustment", None)
        if adjustment is not None and self._page_number_handler is not None:
            adjustment.disconnect(self._page_number_handler)
            self._page_number_handler = None
        self.reader_footer.set_visible(False)
