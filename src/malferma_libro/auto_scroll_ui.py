"""Frame-clock scrolling for the continuous text reader."""

from gi.repository import GLib, Gtk

from .live_i18n import localized as _


class AutoScrollMixin:
    def build_auto_scroll(self):
        from .app import accessible_label, button, label, margins, translated

        self._auto_scroll_tick = None
        self._auto_scroll_time = None
        self.auto_scroll_menu = translated(Gtk.MenuButton, icon_name="go-down-symbolic",
                                           tooltip_text=_("Auto-scroll"), valign=Gtk.Align.CENTER)
        accessible_label(self.auto_scroll_menu, _("Auto-scroll"))
        self.auto_scroll_menu.add_css_class("compact-toolbar-button")
        panel = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8))
        speed_row = Gtk.Box(spacing=8)
        speed_label = _("Speed, px/s")
        speed_row.append(label(speed_label))
        self.auto_scroll_speed = Gtk.SpinButton.new_with_range(8, 160, 1)
        self.auto_scroll_speed.set_value(self.library.settings["auto_scroll_speed"])
        accessible_label(self.auto_scroll_speed, speed_label)
        self.auto_scroll_speed.connect("value-changed", self.auto_scroll_speed_changed)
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

    def auto_scroll_speed_changed(self, control):
        if not self._syncing_preferences:
            self.save_settings({"auto_scroll_speed": control.get_value_as_int()})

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
        self.auto_scroll_speed.set_sensitive(available)
        self.auto_scroll_hint.set_visible(not available)

    def toggle_auto_scroll(self, _button=None):
        from .app import bind

        if self._auto_scroll_tick is not None:
            self.pause_auto_scroll()
            return
        if not self.auto_scroll_toggle.get_sensitive() or self.stack.get_visible_child_name() != "reader":
            return
        self.manual_scroll()
        self.auto_scroll_menu.popdown()
        self.focus_reading_surface()
        bind(self.auto_scroll_toggle, label=_("Pause auto-scroll"))
        self.auto_scroll_menu.set_icon_name("media-playback-pause-symbolic")
        self.text_view.continuous_scroll = True
        self.text_view.queue_draw()
        self._auto_scroll_tick = self.reader_scroll.add_tick_callback(self.advance_auto_scroll)

    def pause_auto_scroll(self):
        from .app import bind

        if getattr(self, "_auto_scroll_tick", None) is None:
            return
        self.reader_scroll.remove_tick_callback(self._auto_scroll_tick)
        self._auto_scroll_tick = self._auto_scroll_time = None
        self.text_view.continuous_scroll = False
        self.text_view.queue_draw()
        bind(self.auto_scroll_toggle, label=_("Start auto-scroll"))
        self.auto_scroll_menu.set_icon_name("go-down-symbolic")

    def advance_auto_scroll(self, _widget, clock):
        moment = clock.get_frame_time()
        elapsed = (moment - self._auto_scroll_time) / 1_000_000 if self._auto_scroll_time is not None else 0
        self._auto_scroll_time = moment
        if self._restoring:
            return GLib.SOURCE_CONTINUE
        adjustment = self.reader_scroll.get_vadjustment()
        limit = adjustment.get_upper() - adjustment.get_page_size()
        if adjustment.get_value() < limit - 0.01 and self.visible_text_offsets()[1] < len(self.book.chapters[self.chapter_index].text):
            step = min(elapsed, 0.1) * self.library.settings["auto_scroll_speed"]
            adjustment.set_value(min(limit, adjustment.get_value() + step))
        elif self.chapter_index + 1 < len(self.book.chapters):
            self.display_chapter(self.chapter_index + 1, auto_scroll=True)
        else:
            self.pause_auto_scroll()
        return GLib.SOURCE_CONTINUE
