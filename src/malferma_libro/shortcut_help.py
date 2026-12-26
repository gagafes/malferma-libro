"""Readable searchable shortcut guide with ordinary height-for-width rows."""

from gi.repository import Gtk

from .dialog_ui import style_dialog
from .keyboard_navigation import (BOOK_SEARCH_KEYS, FIXED_SHORTCUT_GROUPS, READING_NAVIGATION,
                                  available_navigation_shortcuts)
from .live_i18n import localized as _
from .shortcuts import GENERAL, READING, SHORTCUTS, BindingError, effective_bindings, effective_binding


class ShortcutHelp(Gtk.Window):
    def __init__(self, owner):
        from .app import label, margins, translated

        super().__init__(transient_for=owner, modal=True, hide_on_close=True, destroy_with_parent=True)
        self.owner = owner
        from .app import bind

        bind(self, title=_("Keyboard shortcuts"))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog(self, "workspace")
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.set_child(content)
        self.search = translated(Gtk.SearchEntry, placeholder_text=_("Search"))
        self.search.set_margin_top(12)
        self.search.set_margin_start(16)
        self.search.set_margin_end(16)
        content.append(self.search)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        content.append(scroll)
        listing = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18), 16)
        scroll.set_child(listing)
        self.groups = {}
        self.rows = []
        self.key_width = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        fixed = dict(FIXED_SHORTCUT_GROUPS)
        groups = dict.fromkeys([READING_NAVIGATION, READING, BOOK_SEARCH_KEYS, GENERAL,
                               *(item.group for item in SHORTCUTS), *fixed])
        for group in groups:
            section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            heading = label(_(group), "heading", wrap=True)
            section.append(heading)
            table = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            table.add_css_class("card")
            section.append(table)
            listing.append(section)
            self.groups[group] = section
            descriptions = [(item, True) for item in SHORTCUTS if item.group == group]
            descriptions += [(item, False) for item in fixed.get(group, ())]
            for item, custom in descriptions:
                row = Gtk.Box(spacing=16)
                margins(row, 10)
                row.set_margin_top(5)
                row.set_margin_bottom(5)
                key = Gtk.ShortcutLabel(accelerator=item.accelerator)
                key.set_direction(Gtk.TextDirection.LTR)
                key.set_halign(Gtk.Align.CENTER)
                key.set_valign(Gtk.Align.CENTER)
                key_box = Gtk.Box()
                key_box.set_hexpand(False)
                key_box.append(key)
                key.set_hexpand(True)
                self.key_width.add_widget(key_box)
                row.append(key_box)
                title = label(_(item.title), wrap=True)
                title.set_hexpand(True)
                title.set_halign(Gtk.Align.FILL)
                row.append(title)
                table.append(row)
                self.rows.append((group, item, custom, row, key, title))
        self.search.connect("search-changed", lambda *_: self.refresh(self.owner.library.settings))
        controller = Gtk.EventControllerKey()
        controller.connect("key-pressed", self._key_pressed)
        self.add_controller(controller)

    def _key_pressed(self, _controller, key, _code, _state):
        from gi.repository import Gdk
        if key == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def refresh(self, settings):
        bindings = {item.action: item for item in effective_bindings(settings)}
        available = available_navigation_shortcuts(settings)
        query = self.search.get_text().strip().casefold()
        visible_groups = set()
        for group, item, custom, row, key, title in self.rows:
            if custom:
                active = bool(bindings[item.action].combinations)
                try:
                    accelerator = self.owner._binding_accelerator(effective_binding(item.action, settings))
                except BindingError:
                    accelerator = ""
                key.set_accelerator(accelerator)
            else:
                active = group != READING_NAVIGATION or item.action in available
            visible = active and (not query or query in title.get_text().casefold()
                                  or query in key.get_accelerator().casefold())
            row.set_visible(visible)
            if visible:
                visible_groups.add(group)
        for group, section in self.groups.items():
            section.set_visible(group in visible_groups)
