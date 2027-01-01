"""Saved reader layout and controls that can be hidden independently."""

from gi.repository import Adw, Gdk, Gtk, Pango

from .appearance import PAGE_TEXTURES, PAGE_THEMES, PARAGRAPH_GAPS, reading_palette
from .live_i18n import localized as _
from .page_text_view import PageTextView
from .reader_styles_ui import ReadingStylesMixin
from .reading_styles import typography
from .storage import DEFAULT_SETTINGS, PAGE_TURN_DURATIONS_US, PANEL_SIZE_LIMITS, READER_MARGIN_MAX


AUTOMATIC_PAGE_OPTION = 2
PAGE_TURN_MODES = tuple(PAGE_TURN_DURATIONS_US)
PAGE_SIDE_MARGIN = 14
PAGE_GUTTER = 10
PAGE_PADDING = 12
TEXT_MEASURE_CHARACTERS = 68
CJK_MEASURE_CHARACTERS = 36
CJK_MEASURE_SAMPLES = {"ja": "読みやすい文章", "ko": "편안한독서", "zh": "舒適的閱讀體驗"}


class ReaderPreferencesMixin(ReadingStylesMixin):
    @staticmethod
    def page_layout_names():
        return (_("One page"), _("Two pages"), _("Automatic page layout"))

    def page_layout_selection(self):
        settings = self.library.settings
        return AUTOMATIC_PAGE_OPTION if settings["auto_page_layout"] else settings["pages_per_view"] - 1

    def build_page_layout_menu(self):
        from .app import accessible_label, label, margins, translated

        caption = _("Page layout")
        menu = translated(Gtk.MenuButton, icon_name="view-dual-symbolic", tooltip_text=caption)
        accessible_label(menu, caption)
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.page_layout_options = []
        self._syncing_page_layout_menu = True
        for index, name in enumerate(self.page_layout_names()):
            option = translated(Gtk.CheckButton, label=name)
            if self.page_layout_options:
                option.set_group(self.page_layout_options[0])
            self.page_layout_options.append(option)
            option.set_active(index == self.page_layout_selection())
            option.connect("toggled", self.choose_toolbar_page_layout, index, menu)
            options.append(option)
        self._syncing_page_layout_menu = False
        # Continuous scrolling is a page layout choice, not appearance.
        continuous_row = Gtk.Box(spacing=8, visible=False)
        title = label(_("Continuous scrolling"), wrap=True)
        title.set_hexpand(True)
        title.set_max_width_chars(24)
        continuous_row.append(title)
        continuous_row.append(self.continuous_switch)
        options.append(continuous_row)
        menu.set_popover(Gtk.Popover(has_arrow=False, child=margins(options, 8)))
        return menu

    def choose_toolbar_page_layout(self, option, index, menu):
        if option.get_active() and not self._syncing_page_layout_menu:
            self.page_layout_selector.set_selected(index)
            menu.popdown()
            self.focus_reading_surface()

    def sync_page_layout_menu(self):
        self._syncing_page_layout_menu = True
        try:
            self.page_layout_options[self.page_layout_selection()].set_active(True)
        finally:
            self._syncing_page_layout_menu = False

    def add_reader_layout_preferences(self, page, reading, fonts, navigation, row):
        from .app import translated, translated_dropdown

        settings = self.library.settings
        self.page_layout_selector = translated_dropdown(self.page_layout_names())
        self.page_layout_selector.set_selected(self.page_layout_selection())
        self.auto_text_layout_switch = Gtk.Switch(active=settings["auto_text_layout"])
        self.reader_margin = Gtk.SpinButton.new_with_range(0, READER_MARGIN_MAX, 1)
        self.reader_margin.set_value(settings["reader_margin"])
        self.reader_margin.set_sensitive(not settings["auto_text_layout"])
        self.text_hyphenation_switch = Gtk.Switch(active=settings["text_hyphenation"])
        row(reading, _("Pages side by side"), self.page_layout_selector,
            _("Automatic mode adjusts the page count to the reading area."), full_value=True)
        self.turn_animation_selector = translated_dropdown(
            [_("Disabled"), _("Fast"), _("Smooth"), _("Slow")])
        self.turn_animation_selector.set_selected(PAGE_TURN_MODES.index(settings["page_turn_animation"]))
        row(navigation, _("Page turn animation"), self.turn_animation_selector)
        self.turn_animation_selector.connect("notify::selected", self.turn_animation_changed)
        row(reading, _("Automatic page margins"), self.auto_text_layout_switch)
        row(reading, _("Page margins, px"), self.reader_margin)
        self.indent_size = Gtk.SpinButton.new_with_range(0, 120, 1)
        self.indent_size.set_value(settings["paragraph_indent"])
        self.justify_switch = Gtk.Switch(active=settings["justify_text"])
        row(fonts, _("First-line indent, px"), self.indent_size)
        self.paragraph_gap = translated_dropdown([_("Automatic"), *(f"{n / 10:.1f}" for n in PARAGRAPH_GAPS[1:])])
        self.paragraph_gap.set_selected(PARAGRAPH_GAPS.index(settings["paragraph_gap"]))
        self._fit_preference_dropdown(self.paragraph_gap)
        row(fonts, _("Paragraph spacing, em"), self.paragraph_gap)
        self.paragraph_gap.connect("notify::selected", self.change_paragraph_gap)
        row(fonts, _("Justify text"), self.justify_switch)
        self.indent_size.connect("value-changed", self.reader_layout_preferences_changed)
        self.justify_switch.connect("notify::active", self.reader_layout_preferences_changed)
        row(fonts, _("Hyphenate long words"), self.text_hyphenation_switch)
        self.page_layout_selector.connect("notify::selected", self.reader_layout_preferences_changed)
        self.auto_text_layout_switch.connect("notify::active", self.reader_layout_preferences_changed)
        self.reader_margin.connect("value-changed", self.reader_layout_preferences_changed)
        self.text_hyphenation_switch.connect("notify::active", self.reader_layout_preferences_changed)

        self.reader_element_switches = {}
        self.reader_panel_sizes = {}
        for title, size_key, size_label, elements in (
            (_("Reading toolbar"), "reader_header_height", _("Top bar height, px"), (
                ("open", _("Open file button")),
                ("converter", _("EPUB converter")),
                ("accessibility", _("Accessibility")),
                ("contents", _("Contents button")),
                ("navigation", _("Reading navigation")),
                ("title", _("Book title")),
                ("search", _("Search button")),
                ("bookmarks", _("Bookmarks")),
                ("page_layout", _("Pages side by side")),
                ("rotation", _("Page rotation button")),
                ("appearance", _("Theme")),
                ("fullscreen", _("Fullscreen button")),
            )),
            (_("Contents sidebar"), "reader_sidebar_width", _("Sidebar width, px"), (
                ("sidebar_title", _("Contents heading")),
                ("sidebar_groups", _("Section headings")),
                ("sidebar_notes", _("Notes")),
            )),
            (_("Reading bottom bar"), "reader_footer_height", _("Bottom bar height, px"), (
                ("link_back", _("Link history: back")),
                ("history", _("Navigation history")),
                ("note_previous", _("Previous footnote")),
                ("notes", _("Notes")),
                ("note_next", _("Next footnote")),
                ("link_forward", _("Link history: forward")),
                ("auto_scroll", _("Auto-scroll")),
                ("slider", _("Page slider")),
                ("page_count", _("Page counter")),
                ("percentage", _("Reading percentage")),
                ("narration", _("Narration")),
                ("sleep_timer", _("Sleep timer")),
            )),
        ):
            group = translated(Adw.PreferencesGroup, title=title)
            page.add(group)
            if size_key == "reader_header_height":
                row(group, _("Auto-hide bars in windowed mode"), self.windowed_hide_switch)
                row(group, _("Keep top bar visible in fullscreen"), self.pin_header_switch)
            elif size_key == "reader_footer_height":
                row(group, _("Keep bottom bar visible in fullscreen"), self.pin_footer_switch)
            minimum, maximum = PANEL_SIZE_LIMITS[size_key]
            size = Gtk.SpinButton.new_with_range(minimum, maximum, 1)
            size.set_value(settings[size_key])
            row(group, size_label, size)
            self.reader_panel_sizes[size_key] = size
            size.connect("value-changed", self.reader_panel_size_changed, size_key)
            for key, name in elements:
                switch = Gtk.Switch(active=key not in settings["hidden_reader_elements"])
                self.reader_element_switches[key] = switch
                row(group, name, switch)
                switch.connect("notify::active", self.reader_panel_preferences_changed)

    def turn_animation_changed(self, selector, *_args):
        index = selector.get_selected()
        if self._syncing_preferences or not 0 <= index < len(PAGE_TURN_MODES):
            return
        mode = PAGE_TURN_MODES[index]
        if mode != self.library.settings["page_turn_animation"] and self.save_settings({"page_turn_animation": mode}):
            self.finish_page_transition()

    def sync_reader_preference_controls(self):
        settings = self.library.settings
        self.page_layout_selector.set_selected(self.page_layout_selection())
        self.turn_animation_selector.set_selected(PAGE_TURN_MODES.index(settings["page_turn_animation"]))
        self.auto_text_layout_switch.set_active(settings["auto_text_layout"])
        self.reader_margin.set_value(settings["reader_margin"])
        self.indent_size.set_value(settings["paragraph_indent"])
        self.justify_switch.set_active(settings["justify_text"])
        self.paragraph_gap.set_selected(PARAGRAPH_GAPS.index(settings["paragraph_gap"]))
        self.text_hyphenation_switch.set_active(settings["text_hyphenation"])
        self.sync_page_layout_menu()
        for key, switch in self.reader_element_switches.items():
            switch.set_active(key not in settings["hidden_reader_elements"])
        for key, size in self.reader_panel_sizes.items():
            size.set_value(settings[key])

    def change_paragraph_gap(self, picker, _param):
        index = picker.get_selected()
        if self._syncing_preferences or not 0 <= index < len(PARAGRAPH_GAPS):
            return
        offset = self.current_offset() if self.book else None
        previous = self.library.settings["paragraph_gap"]
        gap = PARAGRAPH_GAPS[index]
        if self.save_settings({"paragraph_gap": gap}):
            if (self.book and not self.is_paged() and not self.book.compact_paragraphs
                    and (previous < 0) != (gap < 0)):
                self.sync_prose_separators(self.book.chapters[self.chapter_index])
            self.refresh_reader_style()
            if offset is not None:
                self.restore_position(offset)

    def change_texture(self, picker, _param):
        index = picker.get_selected()
        if not self._syncing_preferences and 0 <= index < len(PAGE_TEXTURES):
            texture = PAGE_TEXTURES[index]
            if texture != self.library.settings["reader_texture"]:
                self.set_background("reader_texture", texture)

    def add_background_preferences(self, group, row):
        from .app import accessible_label, button, translated_dropdown

        self.texture_picker = translated_dropdown([
            _("Disabled"), _("Paper"), _("Linen"), _("Parchment"), _("Canvas"),
        ])
        self.texture_picker.set_selected(PAGE_TEXTURES.index(self.library.settings["reader_texture"]))
        self._fit_preference_dropdown(self.texture_picker)
        row(group, _("Page texture"), self.texture_picker)
        self.texture_picker.connect("notify::selected", self.change_texture)

        self.background_controls = {}
        for key, title in (("reader_page_color", _("Custom page color")),
                           ("reader_surround_color", _("Background around the page")),
                           ("reader_heading_color", _("Heading color"))):
            control = Gtk.ColorButton(use_alpha=False)
            accessible_label(control, title)
            reset = button(_("Reset") if key == "reader_heading_color" else _("Use theme background"),
                           lambda _button, name=key: self.set_background(name, ""),
                           compact=True, icon="edit-undo-symbolic")
            fields = Gtk.Box(spacing=4)
            fields.append(control)
            fields.append(reset)
            row(group, title, fields)
            control.connect("color-set", self.background_changed, key)
            self.background_controls[key] = (control, reset)

        title = _("Restore default colors")
        self.reset_background_button = button(title, self.reset_background_colors,
                                              compact=True, icon="edit-undo-symbolic")
        row(group, title, self.reset_background_button)

    def background_changed(self, control, key):
        rgba = control.get_rgba()
        colour = "#" + "".join(f"{round(channel * 255):02x}" for channel in (rgba.red, rgba.green, rgba.blue))
        self.set_background(key, colour)

    def set_background(self, key, colour):
        self.save_settings({key: colour, "quick_theme": "user"})
        self.apply_style()

    def reset_background_colors(self, _button):
        defaults = {key: DEFAULT_SETTINGS[key] for key in ("theme", "reader_texture", *self.background_controls)}
        defaults["quick_theme"] = "user"
        if self.save_settings(defaults):
            self._syncing_preferences = True
            try:
                self.theme_selector.set_selected(PAGE_THEMES.index(defaults["theme"]))
            finally:
                self._syncing_preferences = False
        self.apply_style()

    def sync_background_controls(self, theme):
        settings = self.library.settings
        page, text, surround = reading_palette(theme, 1.0, False, settings["reader_page_color"],
                                                settings["reader_surround_color"])
        self.texture_picker.set_selected(PAGE_TEXTURES.index(settings["reader_texture"]))
        for key, colour in (("reader_page_color", page), ("reader_surround_color", surround),
                            ("reader_heading_color", settings["reader_heading_color"] or text)):
            control, reset = self.background_controls[key]
            rgba = Gdk.RGBA()
            rgba.parse(colour)
            control.set_rgba(rgba)
            reset.set_sensitive(bool(settings[key]))
        self.reset_background_button.set_sensitive(
            settings["theme"] != DEFAULT_SETTINGS["theme"]
            or settings["reader_texture"] != "none"
            or any(settings[key] for key in self.background_controls)
        )

    def reader_panel_size_changed(self, control, key):
        if not self._syncing_preferences and self.save_settings({key: control.get_value_as_int()}):
            if key == "reader_header_height":
                self.compact_breakpoint.set_condition(self.compact_header_condition())
            self.apply_reader_panel_sizes()
            self.refresh_reader_style()

    def compact_header_condition(self):
        # With Plasma's icon and three window controls, the full reader
        # header measures 750 px at 28 px per button and 1025 px at 40 px.
        # Allow for decoration insets and respect large system fonts.
        size = min(40, self.library.settings["reader_header_height"] - 4)
        width = 780 + 24 * max(0, size - 28)
        return Adw.BreakpointCondition.parse(f"max-width: {width}px or max-width: 680sp")

    def panel_button_sizes(self):
        settings = self.library.settings
        # In a narrow window reserve space for all buttons, including
        # window controls. The selected height still sets the bar height.
        limit = 30 if self._compact_header else 40
        bottom_limit = 34 if self._compact_header else 46
        return min(limit, settings["reader_header_height"] - 4), min(bottom_limit, settings["reader_footer_height"] - 10)

    def apply_reader_panel_sizes(self):
        settings = self.library.settings
        self.header.set_size_request(-1, settings["reader_header_height"])
        self.reader_footer.set_size_request(-1, settings["reader_footer_height"])
        top, bottom = self.panel_button_sizes()
        spacing = 2 if self._compact_header else 6
        self.header_start.set_spacing(spacing)
        self.header_end.set_spacing(spacing)
        for control in self.header_buttons:
            control.set_size_request(top, top)
        for control in (*self.link_controls, self.speech_play, self.speech_stop, self.speech_menu_button, self.sleep_button):
            control.set_size_request(bottom, bottom)
        self.page_scale.set_size_request(-1, bottom)
        self.auto_scroll_toggle.set_size_request(max(24, bottom), bottom)
        self.auto_scroll_menu.set_size_request(max(20, bottom // 2), bottom)
        width = settings["reader_sidebar_width"]
        if width >= self.reader_split.get_min_sidebar_width():
            self.reader_split.set_max_sidebar_width(width)
            self.reader_split.set_min_sidebar_width(width)
        else:
            self.reader_split.set_min_sidebar_width(width)
            self.reader_split.set_max_sidebar_width(width)

    def reader_layout_preferences_changed(self, *_args):
        selected = self.page_layout_selector.get_selected()
        if self._syncing_preferences or selected > AUTOMATIC_PAGE_OPTION:
            return
        offset = self.current_offset() if self.book else 0
        changes = {
            "auto_page_layout": selected == AUTOMATIC_PAGE_OPTION,
            "auto_text_layout": self.auto_text_layout_switch.get_active(),
            "reader_margin": self.reader_margin.get_value_as_int(),
            "paragraph_indent": self.indent_size.get_value_as_int(),
            "justify_text": self.justify_switch.get_active(),
            "text_hyphenation": self.text_hyphenation_switch.get_active(),
        }
        if selected < AUTOMATIC_PAGE_OPTION:
            changes["pages_per_view"] = selected + 1
        reflow = changes["text_hyphenation"] != self.library.settings["text_hyphenation"]
        if not self.save_settings(changes):
            return
        self.sync_page_layout_menu()
        if reflow and self.book and not self.is_paged():
            self.apply_reader_layout()
            self.display_chapter(self.chapter_index, offset, save=False)
            return
        self.refresh_reader_layout(offset)

    def preferred_spread_size(self):
        settings = self.library.settings
        if not settings["auto_page_layout"]:
            return settings["pages_per_view"]
        width = self.reader_surface.get_width() - 2 * PAGE_SIDE_MARGIN - PAGE_GUTTER
        minimum = 360 if self.is_paged() else max(320, settings["font_size"] * 21)
        return 2 if width >= 2 * minimum else 1

    def update_page_insets(self):
        self.text_columns.set_margin_start(PAGE_SIDE_MARGIN)
        self.text_columns.set_margin_end(PAGE_SIDE_MARGIN)
        self.text_columns.set_margin_top(PAGE_GUTTER)
        self.text_columns.set_margin_bottom(PAGE_GUTTER)
        self.reader_footer.set_margin_start(PAGE_SIDE_MARGIN)
        self.reader_footer.set_margin_end(PAGE_SIDE_MARGIN)

    def refresh_reader_layout(self, offset):
        previous = self.reading_spread_size()
        self.apply_reader_layout()
        if not self.book:
            return
        if not self.is_paged():
            self.restore_position(offset)
        elif previous != self.reading_spread_size():
            size = self.reading_spread_size()
            anchor = self._layout_page_anchor
            first = anchor // size * size
            if first != self.chapter_index:
                self.display_chapter(first, offset, save=False, layout_anchor=anchor, scan_half=self._scan_half)
            else:
                self.render_document_page(offset, image_only=self._document_ready)
        self.update_page_number()

    def reader_panel_preferences_changed(self, *_args):
        if self._syncing_preferences:
            return
        hidden = sorted(key for key, switch in self.reader_element_switches.items() if not switch.get_active())
        if self.save_settings({"hidden_reader_elements": hidden}):
            if "auto_scroll" in hidden and self._auto_scroll_tick is not None:
                self.pause_auto_scroll(keep_viewport=True)
            self.update_header()
            self.toc.invalidate_headers()
            self.toc.invalidate_filter()

    def apply_reader_panels(self, reading):
        hidden = self.library.settings["hidden_reader_elements"]
        for key, widget in (
            ("open", self.open_button), ("contents", self.toc_button),
            ("navigation", self.book_start), ("navigation", self.page_jump), ("navigation", self.book_end),
            ("title", self.reader_title), ("search", self.search_button),
            ("bookmarks", self.bookmarks_button),
            ("fullscreen", self.fullscreen_button),
        ):
            widget.set_visible(not reading or key not in hidden)
        for key, widget in (("converter", self.converter_button), ("accessibility", self.accessibility_button),
                            ("appearance", self.day_night_button)):
            widget.set_visible(key not in hidden)
        self.update_link_buttons()
        self.auto_scroll_controls.set_visible(bool(self.book) and "auto_scroll" not in hidden)
        self.contents_heading.set_visible("sidebar_title" not in hidden)
        self.place_compact_title(self.stack.get_visible_child_name())

    def init_text_spread(self):
        from .app import accessible_label

        self.extra_text_columns = []
        self.text_page_numbers = []
        self._spread_column_positions = ()
        self._reader_measure_cache = None
        self.text_columns = Gtk.Box(homogeneous=True, spacing=PAGE_GUTTER, vexpand=True, hexpand=True,
                                    focusable=True)
        accessible_label(self.text_columns, _("Book page"))
        self.text_columns.set_direction(Gtk.TextDirection.LTR)
        column, number = self.numbered_spread_page(self.reader_scroll)
        self.text_columns.append(column)
        self.text_page_numbers.append(number)
        view = PageTextView(buffer=self.buffer, editable=False, cursor_visible=False,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.set_direction(Gtk.TextDirection.LTR)
        view.add_css_class("reader-text")
        accessible_label(view, _("Book page"))
        self.install_link_handlers(view)
        scroll = Gtk.ScrolledWindow(child=view, vexpand=True, hexpand=True, visible=False,
                                    kinetic_scrolling=False)
        scroll.add_css_class("text-page-scroll")
        scroll.get_vadjustment().connect("changed", self.text_layout_range_changed, scroll)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        wheel.connect("scroll", self.scroll_from_text_column)
        scroll.add_controller(wheel)
        column, number = self.numbered_spread_page(scroll)
        column.add_css_class("text-paper")
        column.set_visible(False)
        self.text_columns.append(column)
        self.text_page_numbers.append(number)
        self.extra_text_columns.append((scroll, view))
        self.reader_hyphens_tag = self.buffer.create_tag("reader-hyphens")
        self.apply_reader_layout()

    def apply_paragraph_style(self, settings, paged):
        # GTK mirrors LEFT (start) automatically for RTL paragraphs.
        for tag in self._reader_direction_tags.values():
            alignment = Gtk.Justification.LEFT
            tag.set_property("justification", Gtk.Justification.FILL if settings["justify_text"] and not paged else alignment)
            tag.set_property("indent", 0 if paged else settings["paragraph_indent"])

    def apply_reader_layout(self):
        settings = typography(self.library.settings, self.record, fixed=self.is_paged())
        count = self.preferred_spread_size()
        if count != getattr(self, "_reading_spread_size", count):
            self.pause_auto_scroll()
        self._reading_spread_size = count
        paged = self.is_paged()
        self.sync_auto_scroll()
        self.text_view.whole_lines = not paged
        self.text_view.queue_draw()
        self.reader_scroll.set_kinetic_scrolling(paged)
        self.reader_scroll.set_policy(
            # NEVER propagates the previous image width to the window
            # before the new column size is known on a resize.
            Gtk.PolicyType.AUTOMATIC if paged else Gtk.PolicyType.EXTERNAL,
            Gtk.PolicyType.EXTERNAL,
        )
        paper = self.reader_scroll.get_parent()
        if paged:
            self.reader_scroll.remove_css_class("text-page-scroll")
            paper.remove_css_class("text-paper")
        else:
            self.reader_scroll.add_css_class("text-page-scroll")
            paper.add_css_class("text-paper")
        for index, (scroll, view) in enumerate(self.extra_text_columns, 1):
            view.whole_lines = True
            scroll.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
            scroll.set_visible(not paged and index < count)
            scroll.get_parent().set_visible(scroll.get_visible())
            scroll.get_parent().set_opacity(1)
            scroll.set_opacity(1)
            scroll.set_can_target(True)
        self.text_columns.add_css_class("reader-spread")
        self.update_page_insets()
        if hasattr(self, "reader_margin"):
            self.reader_margin.set_sensitive(not settings["auto_text_layout"])
        self.apply_paragraph_style(settings, paged)
        self.reader_hyphens_tag.set_property("insert-hyphens", settings["text_hyphenation"])
        self._reader_layout_key = None
        self.request_reader_layout()
        if hasattr(self, "_illustration_items"):
            self.sync_illustration_columns()
            self.schedule_illustration_scan()

    def scroll_from_text_column(self, _controller, _dx, dy):
        if dy:
            self.move_reading_spread(1 if dy > 0 else -1)
        return True

    def sync_text_spread(self):
        first = self.text_view
        viewport = first.get_visible_rect()
        if viewport.height <= 0:
            return
        active = [(scroller, view) for scroller, view in self.extra_text_columns if scroller.get_visible()]
        if not active:
            if self._spread_column_positions:
                self._spread_column_positions = ()
                self.update_page_number()
            return
        previous = first
        positions = []
        has_more = True
        for scroller, view in active:
            if view.continuous_scroll != first.continuous_scroll:
                view.continuous_scroll = first.continuous_scroll
                view.queue_draw()
            if has_more:
                _first, iterator, _top, _bottom = previous.page_lines()
                has_more = not iterator.is_end()
            opacity = 1 if has_more else 0
            scroller.get_parent().set_opacity(opacity)
            scroller.set_opacity(opacity)
            scroller.set_can_target(has_more)
            if has_more:
                target = view.get_iter_location(iterator).y
                if first.continuous_scroll:
                    # Follow the same pixel inside a partially visible line
                    # instead of jumping a full line on every wrap.
                    target += _bottom - previous.get_iter_location(iterator).y
                adjustment = scroller.get_vadjustment()
                top = view.get_visible_rect().y
                adjustment.set_value(adjustment.get_value() + target - top)
                positions.append(view.get_visible_rect().y)
                previous = view
        positions = tuple(positions)
        if positions != self._spread_column_positions:
            self._spread_column_positions = positions
            self.update_page_number()

    def automatic_text_measure(self):
        """Cache the normal prose measure in logical pixels, not device pixels."""
        context = self.text_view.get_pango_context()
        font_map = context.get_font_map()
        language = self.reader_hyphens_tag.props.language if self.reader_hyphens_tag.props.language_set else "en"
        size = self.library.settings["font_size"]
        key = (context.get_serial(), font_map.get_serial() if font_map else 0, language, size)
        cached = self._reader_measure_cache
        if cached is not None and cached[0] == key:
            return cached[1]

        pango_language = Pango.Language.from_string(language)
        sample = CJK_MEASURE_SAMPLES.get(language.split("-", 1)[0].lower())
        if sample:
            # Use full-width script glyphs rather than a Latin sample or a
            # sample containing word spaces. Include the same fallback fonts.
            layout = Pango.Layout.new(context)
            attributes = Pango.AttrList()
            attributes.insert(Pango.attr_language_new(pango_language))
            layout.set_attributes(attributes)
            layout.set_text(sample, -1)
            measure = CJK_MEASURE_CHARACTERS * layout.get_size()[0] / (len(sample) * Pango.SCALE)
            minimum = 30 * size
        else:
            width = context.get_metrics(None, pango_language).get_approximate_char_width()
            measure = TEXT_MEASURE_CHARACTERS * width / Pango.SCALE if width > 0 else size * 36
            minimum = 24 * size
        # Avoid extreme columns with missing glyphs or unusually wide/narrow fonts.
        measure = max(minimum, min(52 * size, round(measure)))
        self._reader_measure_cache = (key, measure)
        return measure

    def reader_text_padding(self, width):
        settings = self.library.settings
        minimum = (min(36, max(8, round(width * 0.045)))
                   if settings["auto_text_layout"] else settings["reader_margin"])
        minimum = max(0, minimum - PAGE_PADDING)
        minimum = min(minimum, max(0, (width - 100) // 2))
        line_width = settings["reader_width"]
        if settings["auto_text_layout"]:
            line_width = min(line_width, self.automatic_text_measure())
        return max(minimum, (width - line_width) // 2)
