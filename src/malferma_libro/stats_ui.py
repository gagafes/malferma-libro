"""Reading statistics and daily goal for the current local library."""
from calendar import monthrange
from datetime import datetime
import time
from gi.repository import GLib, Gtk

from .i18n import _
from .reading_stats import ReadingMeter, DEFAULT_GOAL, summary
from .shelf_ui import action, column, dialog, responsive
from .storage import _CommittedSaveError


def duration(seconds):
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


class StatisticsMixin:
    def init_statistics(self):
        self.meter = ReadingMeter()
        self.sleep_position = None
        self.stats_window = None
        self.stats_saved = time.monotonic()
        self.stats_source = GLib.timeout_add_seconds(1, self.sample_reading)

    def sample_reading(self):
        if self._closing:
            return GLib.SOURCE_REMOVE
        now = time.monotonic()
        speaking = self.speech.state == "speaking"
        visible = self.is_active() and self.get_mapped() and not self.search_popover.get_visible()
        if (not self.book or not self.record or self._last_page != "reader"
                or not (visible or speaking) or self.stats_window is not None):
            self.meter.pause()
        elif not self._restoring:
            automatic = speaking or self._auto_scroll_tick is not None
            position = self.current_offset()
            if not automatic and self.sleep_position == (self.chapter_index, position):
                return GLib.SOURCE_CONTINUE
            self.sleep_position = None
            text = None if automatic or self.is_paged() else self.book.chapters[self.chapter_index].text
            self.meter.sample(now, datetime.now(), (self.record["id"], self.chapter_index, automatic),
                              position, text, automatic)
        if now-self.stats_saved >= 60:
            self.flush_statistics()
        return GLib.SOURCE_CONTINUE

    def flush_statistics(self, goal=None):
        self.stats_saved = time.monotonic()
        if not self.meter.pending and goal is None:
            return True
        data = self.meter.merged(self.library.reading_stats)
        if goal is not None:
            data["goal"] = goal
        try:
            self.library.save_feature(None, "reading_stats", data)
        except _CommittedSaveError as exc:
            # The primary already includes these seconds. Never replay them.
            self.meter.pending.clear()
            self.show_error(_("Could not save the library"), exc)
            return False
        except (ValueError, OSError) as exc:
            self.show_error(_("Could not save the library"), exc)
            return False
        self.meter.pending.clear()
        return True

    def show_statistics(self, *_args):
        if self.stats_window:
            self.stats_window.present()
            return
        self.sample_reading()
        self.flush_statistics()
        self.meter.pause()
        data = self.meter.merged(self.library.reading_stats)
        today = datetime.now().date()
        totals, streak, speed = summary(data, today)
        finished = sum(b.get("reading_status") == "finished" for b in self.library.books)
        win, root = dialog(self, _("My statistics"), "workspace")
        self.stats_window = win

        def closed(*args):
            self.stats_window = None
            return False

        win.connect("close-request", closed)
        body = column()
        scroll = Gtk.ScrolledWindow(child=body, vexpand=True)
        top = Gtk.Box(spacing=12, homogeneous=True)
        body.append(top)
        for index, (name, value) in enumerate(zip((_("Today"), _("This week"), _("This month"), _("This year")), totals)):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            card.add_css_class("card")
            card.append(Gtk.Label(label=name, margin_top=10, wrap=True, css_classes=["dim-label"]))
            card.append(Gtk.Label(label=duration(value), margin_bottom=10, css_classes=["title-3", "numeric"]))
            if index % 2 == 0:
                pair = Gtk.Box(spacing=12, homogeneous=True)
                top.append(pair)
            pair.append(card)
        grid = Gtk.Box(spacing=18)
        body.append(grid)
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER)
        details.set_hexpand(True)
        details.add_css_class("card")
        details.add_css_class("stats-panel")
        grid.append(details)
        metrics = []
        for text, value in ((_("Books finished"), finished), (_("Average speed, words/min"), speed),
                            (_("Reading streak, days"), streak)):
            metric = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            metrics.append(metric)
            details.append(metric)
            metric.append(Gtk.Label(label=text, xalign=0, hexpand=True, wrap=True, css_classes=["dim-label"]))
            metric.append(Gtk.Label(label=str(value) if value is not None else "—", xalign=0, css_classes=["title-1"]))
        dates = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        dates.add_css_class("card")
        dates.add_css_class("stats-panel")
        grid.append(dates)
        months = _("January February March April May June July August September October November December").split()
        weekdays = _("Mo Tu We Th Fr Sa Su").split()
        visible = today.replace(day=1)
        header = Gtk.Box()
        title = Gtk.Label(hexpand=True, css_classes=["heading"])
        previous = action("‹", lambda: move(-1))
        following = action("›", lambda: move(1))
        header.append(previous)
        header.append(title)
        header.append(following)
        dates.append(header)
        calendar = Gtk.Grid(column_homogeneous=True, column_spacing=3, row_spacing=3)
        dates.append(calendar)
        selected = Gtk.Label(css_classes=["heading"])
        dates.append(selected)

        chosen = None

        def select(button, caption):
            nonlocal chosen
            if chosen is not None:
                chosen.remove_css_class("chosen")
            chosen = button
            button.add_css_class("chosen")
            selected.set_label(caption)

        def move(delta):
            nonlocal visible
            year, month = divmod(visible.year * 12 + visible.month - 1 + delta, 12)
            visible = visible.replace(year=year, month=month + 1)
            previous.set_sensitive((year, month) != (1, 0))
            following.set_sensitive((year, month) != (9999, 11))
            for arrow, offset in ((previous, -1), (following, 1)):
                y, m = divmod(year * 12 + month + offset, 12)
                arrow.set_tooltip_text(f"{months[m]} {y}")
            title.set_label(f"{months[month]} {year}")
            while calendar.get_first_child():
                calendar.remove(calendar.get_first_child())
            for i, name in enumerate(weekdays):
                calendar.attach(Gtk.Label(label=name, css_classes=["dim-label"]), i, 0, 1, 1)
            first, count = monthrange(year, month + 1)
            for day in range(1, count + 1):
                current = visible.replace(day=day)
                seconds = data.get("days", {}).get(current.isoformat(), [0])[0]
                caption = current.strftime("%d.%m.%Y") + "   ·   " + duration(seconds)
                button = Gtk.Button(label=str(day), css_classes=["flat", "stats-day"])
                button.connect("clicked", lambda btn, value=caption: select(btn, value))
                button.set_tooltip_text(caption)
                if seconds:
                    button.add_css_class("read")
                if current == today:
                    button.add_css_class("today")
                if current == today or day == 1:
                    select(button, caption)
                row_index, col = divmod(first + day - 1, 7)
                calendar.attach(button, col, row_index + 1, 1, 1)

        move(0)
        body.append(Gtk.Separator())
        row = Gtk.Box(spacing=10, halign=Gtk.Align.END)
        goal_row = Gtk.Box(spacing=8)
        goal_row.append(Gtk.Label(label=_("Daily goal"), xalign=0, hexpand=True, wrap=True, css_classes=["heading"]))
        goal_row.append(row)
        amount = Gtk.SpinButton.new_with_range(1, 1440, 1)
        amount.set_value(data.get("goal", DEFAULT_GOAL))
        row.append(amount)
        row.append(Gtk.Label(label=_("Minutes"), wrap=True, xalign=0, hexpand=True))
        progress = Gtk.ProgressBar(show_text=True)
        body.append(goal_row)
        body.append(progress)

        def preview(*args):
            target = amount.get_value_as_int()
            fraction = totals[0]/(target*60)
            progress.set_fraction(min(1, fraction))
            progress.set_text(f"{totals[0]//60} / {target}  ·  {int(fraction*100)}%")

        def save():
            amount.update()
            if self.flush_statistics(amount.get_value_as_int()):
                win.close()

        submit = action(_("Save"), save)
        submit.add_css_class("suggested-action")
        # Keep the input and unit together when the goal controls stack.
        submit.set_halign(Gtk.Align.END)
        submit.set_valign(Gtk.Align.CENTER)
        goal_row.append(submit)
        root.append(responsive(scroll, 560, top, grid, goal_row, columns=metrics))
        amount.connect("value-changed", preview)
        preview()
        win.present()
