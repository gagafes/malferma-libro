"""Frame-clock scrolling for the continuous text reader."""

from gi.repository import GLib, Gtk

from .live_i18n import localized as _


START_SPEED = 14


class AutoScrollMixin:
    def build_auto_scroll(self):
        from .app import accessible_label, button, label, margins, translated

        self._auto_scroll_tick = None
        self._auto_scroll_time = None
        self._auto_scroll_distance = 0.0
        self.auto_scroll_menu = translated(Gtk.MenuButton, icon_name="go-down-symbolic",
                                           tooltip_text=_("Auto-scroll"), valign=Gtk.Align.CENTER)
        accessible_label(self.auto_scroll_menu, _("Auto-scroll"))
        self.auto_scroll_menu.add_css_class("compact-toolbar-button")
        panel = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8))
        speed_row = Gtk.Box(spacing=8)
        speed_label = _("Speed, px/s")
        speed_row.append(label(speed_label))
        self.auto_scroll_speed = Gtk.SpinButton.new_with_range(8, 160, 1)
        self.auto_scroll_speed.set_value(START_SPEED)
        self.auto_scroll_speed.set_sensitive(False)
        accessible_label(self.auto_scroll_speed, speed_label)
        speed_row.append(self.auto_scroll_speed)
        panel.append(speed_row)
        self.auto_scroll_hint = label(_("Auto-scroll is available in continuous text mode."), wrap=True)
        self.auto_scroll_hint.set_max_width_chars(32)
        panel.append(self.auto_scroll_hint)
        self.auto_scroll_toggle = button(_("Start auto-scroll"), self.toggle_auto_scroll)
        panel.append(self.auto_scroll_toggle)
        self.auto_scroll_menu.set_popover(Gtk.Popover(child=panel))
        self.auto_scroll_menu.set_visible(False)
        self.reader_footer.append(self.auto_scroll_menu)

    def sync_auto_scroll(self):
        if not hasattr(self, "auto_scroll_menu"):
            return
        available = self.book is not None and not self.is_paged() and self.reading_spread_size() == 1
        if not available:
            self.pause_auto_scroll()
            if self.auto_scroll_menu.get_popover().get_visible():
                self.auto_scroll_menu.popdown()
        self.auto_scroll_menu.set_visible(available)
        self.auto_scroll_toggle.set_sensitive(available)
        self.auto_scroll_speed.set_sensitive(available and self._auto_scroll_tick is not None)
        self.auto_scroll_hint.set_visible(not available)

    def toggle_auto_scroll(self, _button=None):
        from .app import bind

        if self._auto_scroll_tick is not None:
            self.pause_auto_scroll(keep_viewport=True)
            return
        if not self.auto_scroll_toggle.get_sensitive() or self.stack.get_visible_child_name() != "reader":
            return
        self.manual_scroll()
        self.auto_scroll_menu.popdown()
        self.focus_reading_surface()
        self.auto_scroll_speed.set_value(START_SPEED)
        self.auto_scroll_speed.set_sensitive(True)
        bind(self.auto_scroll_toggle, label=_("Pause auto-scroll"))
        self.auto_scroll_menu.set_icon_name("media-playback-pause-symbolic")
        self.text_view.continuous_scroll = True
        self.text_view.queue_draw()
        self._auto_scroll_tick = self.reader_scroll.add_tick_callback(self.advance_auto_scroll)

    def pause_auto_scroll(self, *, keep_viewport=False):
        from .app import bind

        if not hasattr(self, "_auto_scroll_tick"):
            return
        if not keep_viewport and self.text_view.continuous_scroll:
            self.text_view.continuous_scroll = False
            self.text_view.queue_draw()
        if self._auto_scroll_tick is None:
            return
        self.reader_scroll.remove_tick_callback(self._auto_scroll_tick)
        self._auto_scroll_tick = self._auto_scroll_time = None
        self._auto_scroll_distance = 0.0
        self.auto_scroll_speed.set_sensitive(False)
        self.auto_scroll_speed.set_value(START_SPEED)
        bind(self.auto_scroll_toggle, label=_("Start auto-scroll"))
        self.auto_scroll_menu.set_icon_name("go-down-symbolic")

    def advance_auto_scroll(self, _widget, clock):
        moment = clock.get_frame_time()
        elapsed = (moment - self._auto_scroll_time) / 1_000_000 if self._auto_scroll_time is not None else 0
        self._auto_scroll_time = moment
        if self._restoring:
            self._auto_scroll_distance = 0.0
            return GLib.SOURCE_CONTINUE
        adjustment = self.reader_scroll.get_vadjustment()
        limit = adjustment.get_upper() - adjustment.get_page_size()
        if adjustment.get_value() < limit - 0.01:
            # GtkTextView can round the adjustment back to a whole logical
            # pixel as it lays out a tall line, especially at 200% scale.
            # Accumulate fractions instead of resubmitting the lost movement.
            self._auto_scroll_distance += min(elapsed, 0.1) * self.auto_scroll_speed.get_value_as_int()
            step = int(self._auto_scroll_distance)
            if step:
                self._auto_scroll_distance -= step
                adjustment.set_value(min(limit, int(adjustment.get_value()) + step))
        elif self.sleep_due(end=True):
            return GLib.SOURCE_REMOVE
        elif self.chapter_index + 1 < len(self.book.chapters):
            self.display_chapter(self.chapter_index + 1, auto_scroll=True)
        else:
            self.pause_auto_scroll(keep_viewport=True)
        return GLib.SOURCE_CONTINUE
