"""Local OPDS navigation, presentation and library matches."""
from hashlib import sha256
from weakref import WeakSet, ref

from gi.repository import Gtk, Pango

from .live_i18n import localized as _


def acquisition_key(item):
    return sha256((item.url + "\0" + item.mime_type).encode()).hexdigest()


def identity(title, author):
    return tuple(" ".join((s or "").casefold().split()) for s in (title, author))


class CatalogToolsMixin:
    def init_catalog_tools(self, controls):
        from .app import bind, accessible_label
        self.catalog_trail = ()
        self._catalog_targets = WeakSet()
        self._catalog_marks = WeakSet()
        self.sync_catalog_marks()
        group = Gtk.Box(spacing=4)
        controls.append(group)
        self.catalog_grid = Gtk.ToggleButton(active=self.library.settings.get("catalog_grid", False))
        self.catalog_grid.connect("toggled", self.toggle_catalog_layout)
        self.catalog_layout_icon()
        menu = Gtk.Popover(has_arrow=False)
        menu.connect("show", self.populate_recent)
        self.catalog_recent = Gtk.MenuButton(icon_name="document-open-recent-symbolic", popover=menu)
        bind(self.catalog_recent, tooltip_text=_("Recent sections"))
        accessible_label(self.catalog_recent, _("Recent sections"))
        self.catalog_recent.set_sensitive(bool(self.library.settings.get("catalog_recent")))
        for control in (self.catalog_grid, self.catalog_recent):
            control.add_css_class("flat")
            control.add_css_class("catalog-icon-button")
            group.append(control)

    def catalog_source_content(self, title, source):
        from .app import button
        box = Gtk.Box()
        title.set_hexpand(True)
        box.append(title)
        url = source["url"]
        pinned = url in self.library.settings["catalog_pins"]

        def toggle(_button):
            pins = list(self.library.settings["catalog_pins"])
            if url in pins:
                pins.remove(url)
            else:
                pins.append(url)
            selected = self.catalog_selector.get_selected()
            self.save_settings({"catalog_pins": pins})
            self.refresh_catalogs()
            self.catalog_selector.set_selected(selected)

        star = button(_("Unpin catalogue") if pinned else _("Pin catalogue"), toggle,
                      compact=True, icon="starred-symbolic" if pinned else "non-starred-symbolic")
        star.add_css_class("flat")
        star.add_css_class("catalog-star")
        star.add_css_class("accent" if pinned else "dim-label")
        box.append(star)
        return box

    def populate_recent(self, menu):
        from .app import button, label
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        content.append(label(_("Recent sections"), "heading"))
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for trail in self.library.settings["catalog_recent"]:
            caption = "  ›  ".join(name for _, name in trail)
            text = label(caption)
            text.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            text.set_max_width_chars(38)
            link = Gtk.Button(child=text, tooltip_text=caption, css_classes=["flat"])
            link.connect("clicked", lambda _, path=trail: self.revisit_catalog(path))
            listing.append(link)
        content.append(Gtk.ScrolledWindow(child=listing, propagate_natural_height=True,
                                         max_content_height=300, min_content_width=260,
                                         hscrollbar_policy=Gtk.PolicyType.NEVER))
        content.append(Gtk.Separator())

        def clear(_button):
            menu.popdown()
            self.save_settings({"catalog_recent": []})
            self.catalog_recent.set_sensitive(bool(self.library.settings["catalog_recent"]))

        content.append(button(_("Clear history"), clear))
        menu.set_child(content)

    def revisit_catalog(self, path):
        self.catalog_recent.popdown()
        if self.catalog_split.get_collapsed():
            self.catalog_split.set_show_sidebar(False)
        root, url = path[0][0], path[-1][0]
        cached = next((v.page for v in reversed(self.catalog_history)
                       if v.source == root and v.address == url), None)
        self.open_catalog(url, source_url=root, trail=path, prepared=cached)

    def visit_catalog_path(self, url, page, source, reset, trail, title):
        name = next((item["name"] for item in self.library.catalogs if item["url"] == source), None)
        if not name or trail == ():
            self.show_catalog_path(())
            return
        if trail is None:
            trail = self.catalog_trail
            if reset or not trail or trail[0][0] != source:
                trail = ((source, name),)
            for i, (address, _label) in enumerate(trail):
                if url == address:
                    trail = trail[:i + 1]
                    break
            else:
                trail = (trail[0], *trail[1:][-10:], (url, title or page.title or name))
        self.show_catalog_path(trail)
        if trail[-1][0] == url:
            recent = [p for p in self.library.settings["catalog_recent"]
                      if (p[0][0], p[-1][0]) != (source, url)]
            self.save_settings({"catalog_recent": [[list(pair) for pair in trail], *recent[:19]]})
            self.catalog_recent.set_sensitive(bool(self.library.settings["catalog_recent"]))

    def show_catalog_path(self, trail):
        from .app import label
        self.catalog_trail = tuple(map(tuple, trail))
        bar = self.catalog_crumbs
        while child := bar.get_first_child():
            bar.remove(child)
        bar.set_visible(len(trail) > 1)
        if not trail:
            return
        for index, item in enumerate(self.library.catalogs):
            if item["url"] == trail[0][0]:
                self.catalog_selector.set_selected(index)
                break
        for i, (_url, name) in enumerate(trail):
            if 0 < i < len(trail) - 2:
                continue
            if i:
                bar.append(label("… ›" if i > 1 and i == len(trail) - 2 else "›", "dim-label"))
            text = label(name)
            text.set_ellipsize(Pango.EllipsizeMode.END)
            text.set_max_width_chars(28)
            text.set_tooltip_text(name)
            if i == len(trail) - 1:
                text.add_css_class("heading")
                bar.append(text)
            else:
                link = Gtk.Button(child=text, css_classes=["flat"])
                link.connect("clicked", lambda _, path=trail[:i+1]: self.revisit_catalog(path))
                bar.append(link)

    def catalog_layout_icon(self):
        from .app import bind, accessible_label
        grid = self.catalog_grid.get_active()
        self.catalog_grid.set_icon_name("view-list-symbolic" if grid else "view-grid-symbolic")
        hint = _("List view") if grid else _("Cover grid")
        bind(self.catalog_grid, tooltip_text=hint)
        accessible_label(self.catalog_grid, hint)

    def toggle_catalog_layout(self, control):
        self.save_settings({"catalog_grid": control.get_active()})
        self.catalog_layout_icon()
        for target in list(self._catalog_targets):
            entries = []
            for row in target:
                if hasattr(row, "cards"):
                    entries.extend(child.get_child().catalog_data for child in row.cards)
                elif hasattr(row, "catalog_data"):
                    entries.append(row.catalog_data)
            if any(entry.downloads for entry, _, _ in entries):
                self.clear_list(target)
                for entry, source, chooser in entries:
                    self.append_catalog_entry(target, entry, source, chooser.get_selected() if chooser else 0)

    @staticmethod
    def append_catalog_card(target, card):
        row = target.get_last_child()
        if row is None or not hasattr(row, "cards"):
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                               min_children_per_line=1, max_children_per_line=6,
                               column_spacing=8, row_spacing=8)
            row = Gtk.ListBoxRow(child=flow, activatable=False, selectable=False)
            row.cards = flow
            target.append(row)
        card.add_css_class("card")
        card.set_size_request(164, -1)
        row.cards.append(card)

    def sync_catalog_marks(self):
        self._catalog_keys, self._catalog_titles = {}, {}
        for book in self.library.books:
            for key in book.get("catalog_keys", ()):
                self._catalog_keys[key] = book["id"]
            pair = identity(book["title"], book.get("author"))
            if all(pair):
                self._catalog_titles[pair] = None if pair in self._catalog_titles else book["id"]
        for mark in list(self._catalog_marks):
            mark.update_match()

    def attach_catalog_mark(self, actions, entry, chooser, add, read):
        from .app import button
        mark = button(_("In library"), lambda b: self.open_library_book(b.book_id) if b.book_id else None,
                      icon="object-select-symbolic")
        mark.add_css_class("accent")
        actions.append(mark)
        self._catalog_marks.add(mark)
        target = ref(mark)
        choices = ref(chooser) if chooser else None

        def update(*_args):
            mark = target()
            if mark is None or mark.get_parent() is None:
                return
            chooser = choices() if choices else None
            index = chooser.get_selected() if chooser else 0
            if index >= len(entry.downloads):
                return
            exact = self._catalog_keys.get(acquisition_key(entry.downloads[index]))
            similar = self._catalog_titles.get(identity(entry.title, entry.author))
            mark.book_id = exact or similar
            mark.set_sensitive(bool(mark.book_id))
            mark.get_parent().set_visible(bool(mark.book_id))
            for control in (add, read):
                control.get_parent().set_visible(not exact)

        mark.update_match = update
        if chooser:
            chooser.connect("notify::selected", update)
        update()

    def prune_catalog_paths(self, url):
        settings = self.library.settings
        self.save_settings({"catalog_pins": [x for x in settings["catalog_pins"] if x != url],
                            "catalog_recent": [p for p in settings["catalog_recent"] if p[0][0] != url]})
        self.catalog_recent.set_sensitive(bool(settings["catalog_recent"]))
