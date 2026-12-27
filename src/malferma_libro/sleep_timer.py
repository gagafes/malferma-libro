"""One reading-session timer. Never change desktop sleep or mixer settings."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil
import time

from gi.repository import GLib, Gtk

from .book_pagination import reference_page_range
from .i18n import _
from .shelf_ui import action, dialog


def elapsed_clock():
    # Include laptop suspend, but ignore corrections to the wall clock.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def next_alarm(now, hour, minute):
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return target if target > now else target + timedelta(days=1)


@dataclass(frozen=True)
class SleepTimer:
    mode: int
    value: int
    bookmark: bool
    chapter: int
    last_page: int
    deadline: float

    def remaining(self):
        now = time.time() if self.mode == 1 else elapsed_clock()
        return max(0, ceil(self.deadline - now))


class SleepTimerMixin:
    def build_sleep_timer(self):
        from .app import button
        from .live_i18n import localized
        self.sleep_timer = self.sleep_source = self.sleep_window = None
        self.sleep_button = button(localized("Sleep timer"), self.show_sleep_timer, compact=True,
                                   icon="alarm-symbolic")
        self.sleep_button.add_css_class("compact-toolbar-button")
        self.sleep_button.set_valign(Gtk.Align.CENTER)
        self.reader_footer.append(self.sleep_button)

    def timer_page(self):
        span = reference_page_range(self._reading_progress_index, self.chapter_index, self.current_offset())
        return span.first

    def cancel_sleep_timer(self):
        if self.sleep_source is not None:
            GLib.source_remove(self.sleep_source)
        self.sleep_timer = self.sleep_source = None
        if self.sleep_window is not None:
            self.sleep_window.destroy()
            self.sleep_window = None
        self.sleep_button.remove_css_class("suggested-action")
        self.sleep_button.set_tooltip_text(_("Sleep timer"))

    def arm_sleep_timer(self, mode, value, bookmark):
        self.cancel_sleep_timer()
        if not self.record or not self.book:
            return
        if mode == 1:
            deadline = next_alarm(datetime.now(), *divmod(value, 60)).timestamp()
        else:
            deadline = elapsed_clock() + value * 60
        last = min(self._reading_progress_index.reference_pages[-1], self.timer_page()+value-1)
        self.sleep_timer = SleepTimer(mode, value, bookmark, self.chapter_index, last, deadline)
        self.sleep_button.add_css_class("suggested-action")
        self.sleep_source = GLib.timeout_add(250, self.sleep_tick)
        self.update_sleep_label()
        self.set_status(self.sleep_button.get_tooltip_text())

    def update_sleep_label(self):
        timer = self.sleep_timer
        if not timer:
            return
        if timer.mode < 2:
            minutes, seconds = divmod(timer.remaining(), 60)
            detail = f"{minutes:02d}:{seconds:02d}"
            if timer.mode == 1:
                detail += datetime.fromtimestamp(timer.deadline).strftime(" · %H:%M")
        elif timer.mode == 2:
            detail = _("End of chapter or page")
        else:
            detail = _("Page {page}").format(page=timer.last_page)
        title = _("Sleep timer") + " · " + detail
        if self.sleep_button.get_tooltip_text() != title:
            self.sleep_button.set_tooltip_text(title)
        if self.sleep_window is not None:
            self.sleep_window.remaining.set_label(detail)

    def sleep_tick(self):
        if self.sleep_due():
            return GLib.SOURCE_REMOVE
        self.update_sleep_label()
        return GLib.SOURCE_CONTINUE

    def sleep_due(self, *, end=False, pages=1):
        timer = self.sleep_timer
        if not timer or not self.book or self._closing:
            return False
        if timer.mode < 2:
            due = timer.remaining() == 0
        elif timer.mode == 2:
            due = end or timer.chapter != self.chapter_index
        elif end:
            end_index = min(self.chapter_index + pages, len(self.book.chapters))
            due = self._reading_progress_index.reference_pages[end_index] >= timer.last_page
        else:
            due = not self._restoring and self._last_page == "reader" and self.timer_page() > timer.last_page
        if not due:
            return False
        self.cancel_sleep_timer()
        self.pause_auto_scroll(keep_viewport=True)
        # Keep the voiced passage as the resume anchor, even when it is
        # lower than the top line of the visible viewport.
        offset = self._speech_offset
        self.stop_speech()
        self._speech_offset = offset
        if timer.bookmark and self._last_page == "reader":
            position = self.current_offset()
            if not any(m["chapter"] == self.chapter_index and m["offset"] == position
                       for m in self.record["bookmarks"]):
                self.add_bookmark()
        self.meter.pause()
        self.flush_statistics()
        self.sleep_position = (self.chapter_index, self.current_offset())
        self.set_status(_("Sleep timer finished"))
        return True

    def show_sleep_timer(self, *_args):
        if not self.book or not self.record or self.stack.get_visible_child_name() != "reader":
            self.set_status(_("Open a book first."))
            return
        if self.sleep_window is not None:
            self.sleep_window.present()
            return
        timer = self.sleep_timer
        win, box = dialog(self, _("Sleep timer"), "compact")
        self.sleep_window = win

        def closing(*args):
            self.sleep_window = None
            return False

        win.connect("close-request", closing)
        win.remaining = Gtk.Label(css_classes=["title-2"], visible=bool(timer), wrap=True)
        box.append(win.remaining)
        self.update_sleep_label()
        modes = Gtk.DropDown.new_from_strings([_("Minutes"), _("At time"), _("End of chapter or page"), _("Pages")])
        box.append(modes)
        settings = Gtk.Stack(vhomogeneous=False)
        box.append(settings)
        duration = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        presets = Gtk.Box(homogeneous=True, spacing=3)
        minutes = Gtk.SpinButton.new_with_range(1, 1440, 1)
        minutes.set_value(timer.value if timer and timer.mode == 0 else 30)
        choices = {}

        def update_presets(*args):
            for value, button in choices.items():
                if value == minutes.get_value_as_int():
                    button.add_css_class("suggested-action")
                else:
                    button.remove_css_class("suggested-action")

        for n in (5, 10, 15, 30, 45, 60):
            choices[n] = action(str(n), lambda value=n: minutes.set_value(value))
            presets.append(choices[n])
        minutes.connect("value-changed", update_presets)
        update_presets()
        duration.append(presets)
        duration.append(minutes)
        settings.add_named(duration, "0")
        clock = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        when = (datetime.fromtimestamp(timer.deadline) if timer and timer.mode == 1
                else datetime.now() + timedelta(minutes=30))
        hour = Gtk.SpinButton.new_with_range(0, 23, 1)
        minute = Gtk.SpinButton.new_with_range(0, 59, 1)
        hour.set_value(when.hour)
        minute.set_value(when.minute)
        for widget in (hour, minute):
            widget.set_wrap(True)
        clock.append(hour)
        clock.append(Gtk.Label(label=":"))
        clock.append(minute)
        settings.add_named(clock, "1")
        settings.add_named(Gtk.Box(), "2")
        pages = Gtk.SpinButton.new_with_range(1, 9999, 1)
        pages.set_value(timer.value if timer and timer.mode == 3 else 5)
        settings.add_named(pages, "3")
        modes.connect("notify::selected", lambda control, prop:
                      settings.set_visible_child_name(str(control.get_selected())))
        modes.set_selected(timer.mode if timer else 0)
        bookmark = Gtk.CheckButton(label=_("Add bookmark"), active=timer.bookmark if timer else True)
        box.append(bookmark)
        hint = Gtk.Label(label=_("Stops narration and auto-scroll."), wrap=True, xalign=0, css_classes=["dim-label"])
        box.append(hint)

        def apply():
            for control in (minutes, hour, minute, pages):
                control.update()
            mode = modes.get_selected()
            value = (minutes.get_value_as_int(), hour.get_value_as_int()*60+minute.get_value_as_int(),
                     1, pages.get_value_as_int())[mode]
            self.arm_sleep_timer(mode, value, bookmark.get_active())

        row = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        if timer:
            row.append(action(_("Cancel timer"), self.cancel_sleep_timer))
        submit = action(_("Apply"), apply)
        submit.add_css_class("suggested-action")
        row.append(submit)
        box.append(row)
        win.present()
