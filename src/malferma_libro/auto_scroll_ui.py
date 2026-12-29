"""Frame-clock scrolling for the continuous text and fixed-layout readers."""

from gi.repository import GLib, Gtk

from .live_i18n import localized as _


class AutoScrollMixin:
    def build_auto_scroll(self):
        from .app import accessible_label, label, margins, translated

        self._speed_save_source = 0
        self._auto_scroll_tick = None
        self._auto_scroll_time = None
        self._auto_manual_until = 0
        self._auto_scroll_progress_time = 0
        self._auto_scroll_distance = 0.0
        speed_label = _("Speed, px/s")
        self.auto_scroll_menu = translated(Gtk.MenuButton, icon_name="pan-up-symbolic",
                                           direction=Gtk.ArrowType.UP, tooltip_text=speed_label)
        accessible_label(self.auto_scroll_menu, speed_label)
        panel = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), 4)
        panel.add_css_class("auto-scroll-panel")
        caption = label(speed_label, "heading", wrap=True)
        caption.set_justify(Gtk.Justification.CENTER)
        caption.set_halign(Gtk.Align.CENTER)
        caption.set_max_width_chars(12)
        panel.append(caption)
        speed = Gtk.Adjustment(value=self.library.settings["auto_scroll_speed"],
                               lower=8, upper=160, step_increment=1, page_increment=10)
        self.auto_scroll_scale = Gtk.Scale(
            orientation=Gtk.Orientation.VERTICAL, inverted=True, adjustment=speed,
            draw_value=False, round_digits=0, halign=Gtk.Align.CENTER,
        )
        self.auto_scroll_scale.set_size_request(-1, 112)
        for limit in (speed.get_lower(), speed.get_upper()):
            self.auto_scroll_scale.add_mark(limit, Gtk.PositionType.RIGHT, str(int(limit)))
        accessible_label(self.auto_scroll_scale, speed_label)
        panel.append(self.auto_scroll_scale)
        self.auto_scroll_speed = Gtk.SpinButton(adjustment=speed, digits=0, numeric=True)
        self.auto_scroll_speed.set_orientation(Gtk.Orientation.VERTICAL)
        self.auto_scroll_speed.set_alignment(0.5)
        self.auto_scroll_speed.set_width_chars(3)
        self.auto_scroll_speed.set_max_width_chars(3)
        self.auto_scroll_speed.set_halign(Gtk.Align.CENTER)
        accessible_label(self.auto_scroll_speed, speed_label)
        panel.append(self.auto_scroll_speed)
        speed.connect("value-changed", self.queue_scroll_speed_save)
        self.auto_scroll_toggle = Gtk.Button(focus_on_click=False)
        self.auto_scroll_toggle.connect("clicked", self.toggle_auto_scroll)
        self.set_auto_scroll_playback(False)
        self.auto_scroll_controls = Gtk.Box(valign=Gtk.Align.CENTER, visible=False,
                                            css_classes=["linked", "auto-scroll-controls"])
        for control in (self.auto_scroll_toggle, self.auto_scroll_menu):
            control.add_css_class("compact-toolbar-button")
            self.auto_scroll_controls.append(control)
        self.reader_footer.append(self.auto_scroll_controls)
        # A modal popover would consume the first click on the play button.
        self.auto_scroll_menu.set_popover(Gtk.Popover(
            child=panel, position=Gtk.PositionType.TOP, halign=Gtk.Align.END,
            autohide=False, css_classes=["auto-scroll-popover"],
        ))
        outside = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        outside.connect("pressed", self.dismiss_scroll_speed_outside)
        self.add_controller(outside)
        self.connect("notify::is-active", self.dismiss_scroll_speed_on_deactivate)

    def dismiss_scroll_speed_on_deactivate(self, *_args):
        if not self.is_active():
            self.auto_scroll_menu.popdown()

    def dismiss_scroll_speed_outside(self, gesture, _presses, x, y):
        if not self.auto_scroll_menu.get_popover().get_mapped():
            return
        event = gesture.get_current_event()
        if event is None or event.get_surface() != self.get_surface():
            return
        target = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        # Let both halves handle their own click, including committing a
        # typed speed before playback starts.
        if target is self.auto_scroll_controls or (target is not None
                and target.is_ancestor(self.auto_scroll_controls)):
            return
        self.auto_scroll_menu.popdown()

    def queue_scroll_speed_save(self, adjustment):
        if self._speed_save_source:
            GLib.source_remove(self._speed_save_source)
            self._speed_save_source = 0
        if round(adjustment.get_value()) != self.library.settings["auto_scroll_speed"]:
            self._speed_save_source = GLib.timeout_add(300, self.flush_scroll_speed)

    def flush_scroll_speed(self):
        if self._speed_save_source:
            GLib.source_remove(self._speed_save_source)
            self._speed_save_source = 0
            value = self.auto_scroll_speed.get_value_as_int()
            if not self.save_settings({"auto_scroll_speed": value}):
                self.auto_scroll_speed.set_value(self.library.settings["auto_scroll_speed"])
        return GLib.SOURCE_REMOVE

    def sync_auto_scroll(self):
        if not hasattr(self, "auto_scroll_controls"):
            return
        available = self.book is not None and self.reading_spread_size() == 1
        if self.is_paged():
            self.sync_continuous()
        if not available:
            self.pause_auto_scroll()
            if self.auto_scroll_menu.get_popover().get_visible():
                self.auto_scroll_menu.popdown()
        self.auto_scroll_controls.set_visible(available)
        self.auto_scroll_toggle.set_sensitive(available)
        self.auto_scroll_speed.set_sensitive(available)
        self.auto_scroll_scale.set_sensitive(available)
        if not self._speed_save_source:
            self.auto_scroll_speed.set_value(self.library.settings["auto_scroll_speed"])

    def toggle_auto_scroll(self, _button=None):
        if self._auto_scroll_tick is not None:
            self.pause_auto_scroll(keep_viewport=True)
            self.auto_scroll_menu.popdown()
            self.focus_reading_surface()
            return
        if not self.auto_scroll_toggle.get_sensitive() or self.stack.get_visible_child_name() != "reader":
            return
        if self.is_paged() and (not self._document_ready or self._restoring):
            self.set_status(_("Try loading the page again.") if self.document_retry.get_visible()
                            else _("Wait for the page to load."))
            return
        self.auto_scroll_speed.update()
        self.manual_scroll()
        self.auto_scroll_menu.popdown()
        self.focus_reading_surface()
        self.set_auto_scroll_playback(True)
        if not self.is_paged():
            self.text_view.continuous_scroll = True
            self.text_view.queue_draw()
        self._auto_scroll_tick = self.reader_scroll.add_tick_callback(self.advance_auto_scroll)
        if self.is_paged():
            for picture in self.sheet_widgets:
                if picture.night and picture.get_mapped():
                    picture.queue_draw()

    def pause_auto_scroll(self, *, keep_viewport=False):
        if not hasattr(self, "_auto_scroll_tick"):
            return
        if not keep_viewport and self.text_view.continuous_scroll:
            self.text_view.continuous_scroll = False
            self.text_view.queue_draw()
        if self._auto_scroll_tick is None:
            return
        self.reader_scroll.remove_tick_callback(self._auto_scroll_tick)
        self._auto_scroll_tick = self._auto_scroll_time = None
        self._auto_manual_until = 0
        self._auto_scroll_distance = 0.0
        self.set_auto_scroll_playback(False)
        if self.book and not self._closing:
            self.update_progress_label(self.current_offset())

    def set_auto_scroll_playback(self, active):
        from .app import accessible_label, bind

        icon = "media-playback-stop-symbolic" if active else "media-playback-start-symbolic"
        title = _("Stop auto-scroll") if active else _("Start auto-scroll")
        hint = self.shortcut_hint("auto-scroll", title)
        self.auto_scroll_toggle.set_icon_name(icon)
        if active:
            self.auto_scroll_toggle.add_css_class("suggested-action")
        else:
            self.auto_scroll_toggle.remove_css_class("suggested-action")
        bind(self.auto_scroll_toggle, tooltip_text=hint)
        accessible_label(self.auto_scroll_toggle, title)

    def reset_auto_scroll_motion(self):
        """Keep playback armed, but discard motion from the previous page."""
        self._auto_scroll_time = None
        self._auto_scroll_distance = 0.0

    def advance_auto_scroll(self, _widget, clock):
        # Wait for the new viewport and its page-turn animation. Never spend
        # time from a render/restore on the next page, including whole-page fit.
        if (GLib.get_monotonic_time() < self._auto_manual_until
                or self._strip_scroll_tick is not None
                or self._restoring or self._turn_tick is not None or self._mouse_active
                or self._page_seek_source is not None
                or (self.is_paged() and (self._document_render_pending or not self._document_ready))
                or (not self.is_paged() and (self._text_realign_pending
                                            or self._text_geometry != self.text_geometry()))):
            self.reset_auto_scroll_motion()
            return GLib.SOURCE_CONTINUE
        moment = clock.get_frame_time()
        elapsed = (moment - self._auto_scroll_time) / 1_000_000 if self._auto_scroll_time is not None else 0
        self._auto_scroll_time = moment
        if moment - self._auto_scroll_progress_time >= 125_000:
            self._auto_scroll_progress_time = moment
            if not self._restoring and (not self.is_paged() or not self._document_render_pending):
                self.update_progress_label(self.current_offset())
        adjustment = self.reader_scroll.get_vadjustment()
        limit = adjustment.get_upper() - adjustment.get_page_size()
        timer = self.sleep_timer
        if self._strip is not None and timer is not None and (
                timer.mode == 2 or (timer.mode == 3 and self.chapter_index + 1 >= timer.last_page)):
            # A neighbour can arrive between reaching the bottom and the
            # next tick. Stop with the current sheet's last line in view,
            # regardless of how many sheets GTK has already allocated.
            start = self.strip_height(-1)
            end = start + max(0, self.strip_height(0) - adjustment.get_page_size())
            limit = min(limit, end)
        if self.is_paged() and limit <= .5:
            # At whole-page fit there is no scroll range. Give the reader
            # one viewport of reading time instead of racing through pages.
            self._auto_scroll_distance += min(elapsed, .1) * self.auto_scroll_speed.get_value_as_int()
            if self._auto_scroll_distance < max(1, adjustment.get_page_size()):
                return GLib.SOURCE_CONTINUE
        if adjustment.get_value() < limit - 0.01 and (not self.is_paged() or limit > .5):
            # GtkTextView can round the adjustment back to a whole logical
            # pixel as it lays out a tall line, especially at 200% scale.
            # Accumulate fractions instead of resubmitting the lost movement.
            self._auto_scroll_distance += min(elapsed, 0.1) * self.auto_scroll_speed.get_value_as_int()
            step = int(self._auto_scroll_distance)
            if step:
                self._auto_scroll_distance -= step
                adjustment.set_value(min(limit, int(adjustment.get_value()) + step))
        elif self.scan_split_active() and self._scan_half == 0:
            self.turn_scan_half(1, animate=False)
        elif self.sleep_due(end=True, pages=self.reading_spread_size()):
            return GLib.SOURCE_REMOVE
        elif self.chapter_index + self.reading_spread_size() < len(self.book.chapters):
            self._auto_scroll_distance = 0.0
            if self.scan_split_active():
                self.turn_scan_half(1, animate=False)
            else:
                self.display_chapter(self.chapter_index + self.reading_spread_size(), auto_scroll=True)
        else:
            self.pause_auto_scroll(keep_viewport=True)
        return GLib.SOURCE_CONTINUE
