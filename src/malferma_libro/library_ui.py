"""Compact library controls and an explicit route back to the last book."""

from time import monotonic

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from .i18n import N_
from .live_i18n import localized as _, localized_join
from .tasks import OperationToken
from .books import load_book
from .shelf_ui import ShelfMixin, action
from .quote_ui import QuoteMixin


STATUS_LABELS = (("unread", N_("Not started")), ("reading", N_("In progress")),
                 ("finished", N_("Finished")))
LIBRARY_SORT_OPTIONS = (
    ("recent", N_("Recently opened")),
    ("author", N_("By author")),
    ("title", N_("By title")),
    ("added", N_("Recently added")),
)


class LibraryMixin(ShelfMixin, QuoteMixin):
    def build_library(self):
        from .app import APP_ID, APP_NAME, margins, label, translated, translated_dropdown, accessible_label

        self._book_operation = None
        self._opening_navigation = None
        self._startup_handled = False
        self._library_refreshing = False
        self._library_render_serial = 0
        self._library_render_source = None
        self._library_render = None
        page = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 8)
        heading = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        title = label(_("Your library"), "heading")
        self.library_count = label("", "dim-label")
        separator = Gtk.Label(label="·")
        separator.add_css_class("dim-label")
        separator.update_state([Gtk.AccessibleState.HIDDEN], [True])
        for item in (title, separator, self.library_count):
            item.add_css_class("scalable-header-title")
            item.set_single_line_mode(True)
            heading.append(item)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        self.library_count.set_ellipsize(Pango.EllipsizeMode.END)
        self.header_titles.add_named(heading, "library")
        self.library_search = translated(Gtk.SearchEntry, placeholder_text=_("Title or author"))
        self.library_search.connect("search-changed", lambda _entry: self.refresh_library())
        self.search_stack.add_named(self.library_search, "library")

        controls = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 12)
        self.library_filter = translated_dropdown([_("All books"), *(_(text) for _code, text in STATUS_LABELS)])
        self.library_sort = translated_dropdown([_(text) for _code, text in LIBRARY_SORT_OPTIONS])
        accessible_label(self.library_filter, _("Library filter"))
        accessible_label(self.library_sort, _("Library sort order"))
        for title, widget in ((_("Library filter"), self.library_filter),
                              (_("Library sort order"), self.library_sort)):
            controls.append(label(title))
            controls.append(widget)
            widget.connect("notify::selected", lambda *_args: self.refresh_library())
        filter_icon = Gio.ThemedIcon.new_from_names(["view-filter-symbolic", "view-sort-ascending-symbolic"])
        self.library_controls = translated(Gtk.MenuButton, child=Gtk.Image.new_from_gicon(filter_icon),
                                           tooltip_text=_("Library filter"))
        self.library_controls.set_popover(Gtk.Popover(child=controls))
        accessible_label(self.library_controls, _("Library filter"))

        self.continue_button = Gtk.Button()
        self.continue_button.set_vexpand(False)
        self.continue_button.add_css_class("card")
        self.continue_button.connect("clicked", lambda _button: self.continue_reading())
        continue_row = margins(Gtk.Box(spacing=12), 12)
        self.continue_cover = self.cover_thumbnail()
        continue_row.append(self.continue_cover)
        continue_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                               hexpand=True, valign=Gtk.Align.CENTER)
        continue_box.append(label(_("Continue reading"), "heading"))
        self.continue_title = label("", wrap=True)
        self.continue_title.set_lines(2)
        self.continue_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.continue_progress = label("", "dim-label")
        continue_box.append(self.continue_title)
        continue_box.append(self.continue_progress)
        continue_row.append(continue_box)
        self.continue_button.set_child(continue_row)
        self.continue_button.set_visible(False)
        page.append(self.continue_button)

        self.library_list = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                        min_children_per_line=2, max_children_per_line=2,
                                        row_spacing=6, column_spacing=8, valign=Gtk.Align.START)
        self.library_list.connect("child-activated", self.activate_book)
        empty = translated(Adw.StatusPage, icon_name=APP_ID, title=APP_NAME,
            description=_("Open a book or connect to an OPDS catalog in the “Online libraries” tab.") + "\n\n"
                        + _("EPUB · MOBI · FB2 · FB2.ZIP · TXT · PDF · DjVu · HTML · Markdown · CBZ. Books are copied to the local library."))
        shelf = Adw.Clamp(child=self.library_list, maximum_size=1000, tightening_threshold=820)
        self.library_scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=shelf)
        self.library_content = Gtk.Stack(vexpand=True)
        self.library_content.add_named(self.library_scroll, "books")
        self.library_content.add_named(empty, "empty")
        self.library_content.add_named(translated(Gtk.Label, label=_("No results found."), wrap=True,
                                                  justify=Gtk.Justification.CENTER), "no-results")
        page.append(self.library_content)
        return self.shelf_layout(page, controls)

    def refresh_library(self):
        from .app import bind, accessible_label

        if self._library_refreshing or self._syncing_preferences or getattr(self, "_closing", False):
            return
        if hasattr(self, "_catalog_marks"):
            self.sync_catalog_marks()
        self._library_refreshing = True
        try:
            self._cancel_library_render()
            query = self.library_search.get_text().strip()
            statuses = ("all", "unread", "reading", "finished")
            sort_index = self.library_sort.get_selected()
            if sort_index >= len(LIBRARY_SORT_OPTIONS):
                sort_index = 0
            filter_index = min(3, self.library_filter.get_selected())
            books = self.library.filtered_books(
                query, status=statuses[filter_index],
                sort=LIBRARY_SORT_OPTIONS[sort_index][0],
            )
            books = self.shelf_filter(books)
            self._library_render = iter(books)
            self._library_clearing = True
            self._library_small_result = len(books) <= 8
            count = len(self.library.books)
            bind(self.library_count, label=_("Books: {count}").format(count=count)
                 + (_(" · Found: {count}").format(count=len(books)) if query or filter_index or self.active_shelf else ""))
            self.library_content.set_visible_child_name("empty" if not count else "books" if books else "no-results")
            recent = self.library.last_opened_book()
            show_continue = bool(recent and books and not query and not self.active_shelf and not filter_index and books[0]["id"] != recent["id"])
            self.continue_button.set_visible(show_continue)
            if show_continue:
                self.set_cover_record(self.continue_cover, recent)
                title = recent["title"] + (f" — {recent['author']}" if recent["author"] else "")
                bind(self.continue_title, label=title)
                bind(self.continue_progress, label=_("{percent}% read").format(
                    percent=int(recent.get("progress_percent", 0))))
                accessible_label(self.continue_button, localized_join(" · ", (_("Continue reading"), title)))
            self._populate_library_rows(self._library_render_serial)
        finally:
            self._library_refreshing = False

    def _cancel_library_render(self):
        self._library_render_serial += 1
        if self._library_render_source is not None:
            GLib.source_remove(self._library_render_source)
            self._library_render_source = None
        self._library_render = None

    def close_library_ui(self):
        self._cancel_library_render()

    def _populate_library_rows(self, serial):
        """Yield between bounded widget batches, including removing old rows.

        GTK widgets must be built on the main thread. A large ListBox refresh
        therefore has a small time and row budget instead of monopolizing one
        event callback. Superseded searches cancel their remaining work.
        """
        if serial != self._library_render_serial or getattr(self, "_closing", False):
            return False
        self._library_render_source = None
        started = monotonic()
        processed = 0
        while processed < 16:
            if processed and not self._library_small_result and monotonic() - started >= 0.004:
                break
            if self._library_clearing:
                child = self.library_list.get_first_child()
                if child is not None:
                    self.library_list.remove(child)
                    processed += 1
                    continue
                self._library_clearing = False
            try:
                item = next(self._library_render)
            except StopIteration:
                self._library_render = None
                self.schedule_cover_scan()
                return False
            self.library_list.append(self._library_book_row(item))
            processed += 1
        self.schedule_cover_scan()
        self._library_render_source = GLib.idle_add(
            self._populate_library_rows, serial, priority=GLib.PRIORITY_DEFAULT_IDLE)
        return False

    def _library_book_row(self, item):
        from .app import margins, label, button, accessible_label, translated

        row = Gtk.FlowBoxChild()
        row.add_css_class("card")
        row.add_css_class("library-book")
        row.book_id = item["id"]
        horizontal = Gtk.Box(spacing=9, margin_top=5, margin_bottom=5, margin_start=8, margin_end=6)
        row.cover_thumbnail = self.cover_thumbnail(item, compact=True)
        horizontal.append(row.cover_thumbnail)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True,
                       valign=Gtk.Align.CENTER)
        for value, style in ((item["title"], "heading"), (item["author"] or _("Unknown author"), "dim-label")):
            line = label(value, style)
            line.set_single_line_mode(True)
            line.set_ellipsize(Pango.EllipsizeMode.END)
            line.set_tooltip_text(value)
            text.append(line)
        state = dict(STATUS_LABELS)[item.get("reading_status", "unread")]
        detail = localized_join(" · ", (item["format"].upper(), _(state),
            _("{percent}% read").format(percent=int(item.get("progress_percent", 0)))))
        metadata = label(detail, "caption")
        metadata.set_ellipsize(Pango.EllipsizeMode.END)
        metadata.set_tooltip_text(detail)
        text.append(metadata)
        text.append(Gtk.ProgressBar(fraction=item.get("progress_percent", 0)/100))
        horizontal.append(text)
        star = button(_("Favorites"), lambda _: self.feature_save(item["id"], "favorite", not item.get("favorite")),
                      icon="starred-symbolic" if item.get("favorite") else "non-starred-symbolic", compact=True)
        star.add_css_class("accent" if item.get("favorite") else "dim-label")
        star.add_css_class("book-star")
        star.add_css_class("flat")
        star.set_valign(Gtk.Align.CENTER)
        horizontal.append(star)
        menu_button = translated(Gtk.MenuButton, icon_name="view-more-symbolic",
                                 tooltip_text=_("Book actions"), valign=Gtk.Align.START)
        menu_button.add_css_class("flat")
        accessible_label(menu_button, _("Book actions"))
        choices = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), 6)
        choices.append(label(_("Change reading status"), "dim-label", True))
        for status, source in STATUS_LABELS:
            def set_status(_button, book_id=item["id"], value=status):
                self.set_book_status(book_id, value)
            choices.append(button(_(source), set_status))
        choices.append(action(_("Collections"), lambda: self.edit_collections(item)))
        choices.append(Gtk.Separator())

        def delete_book(control, book_id=item["id"]):
            control.get_ancestor(Gtk.Popover).popdown()
            self.confirm_remove_book(book_id)

        remove = button(_("Delete book"), delete_book, icon="user-trash-symbolic")
        remove.add_css_class("destructive-action")
        choices.append(remove)
        menu_button.set_popover(Gtk.Popover(child=choices))
        horizontal.append(menu_button)
        row.set_child(horizontal)
        return row

    def set_book_status(self, book_id, status):
        try:
            self.library.set_reading_status(book_id, status)
        except (OSError, ValueError, KeyError) as error:
            self.show_error(_("Could not save the library"), error)
        self.refresh_library()

    def confirm_remove_book(self, book_id):
        from .app import translated, translated_dialog_button

        item = self.library.find(book_id)
        if item is None:
            return
        dialog = translated(Gtk.MessageDialog, transient_for=self, modal=True, destroy_with_parent=True,
                            message_type=Gtk.MessageType.QUESTION, text=_("Delete book"),
                            secondary_text=_("Delete the library copy of “{title}”, its bookmarks and reading position?").format(
                                title=item["title"]))
        translated_dialog_button(dialog, _("Cancel"), Gtk.ResponseType.CANCEL)
        remove = translated_dialog_button(dialog, _("Delete book"), Gtk.ResponseType.ACCEPT)
        remove.add_css_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.CANCEL)

        def respond(widget, response):
            widget.destroy()
            if (response != Gtk.ResponseType.ACCEPT or self._closing
                    or self.library.find(book_id) is not item):
                return
            try:
                self.library.remove_book(book_id)
            except (OSError, ValueError, KeyError) as error:
                self.show_error(_("Could not delete the book"), error)
            finally:
                if self.record is item and self.library.find(book_id) is not item:
                    self.clear_open_book()
                self.refresh_library()

        dialog.connect("response", respond)
        dialog.present()

    def navigate_section(self, page):
        if page == "reader":
            self.continue_reading()
            return
        if self.stack.get_visible_child_name() == page:
            # Explicitly staying in the library should also cancel an
            # automatic switch when the pending load completes.
            self._navigation_serial += 1
        else:
            self.stack.set_visible_child_name(page)

    def continue_reading(self, *_args):
        if self.book is not None and self.record is not None:
            self.stack.set_visible_child_name("reader")
            self.focus_reading_surface()
            return
        # Do not cancel an explicit import or download with a startup retry.
        if (self._book_operation is not None and not self._book_operation.cancelled
                and any(task.token is self._book_operation for task in self._tasks.values())):
            if self._opening_navigation is not None:
                self._opening_navigation = self._navigation_serial
            return
        item = self.library.last_opened_book()
        if item is not None:
            self.open_library_book(item["id"])
        else:
            self.stack.set_visible_child_name("library")
            self.set_status(_("Open a book from the library."))

    def maybe_reopen_last_book(self):
        if self._startup_handled:
            return
        self._startup_handled = True
        if self.library.settings["reopen_last_book"] and self.record is None:
            self.continue_reading()

    def activate_book(self, _list, row):
        book_id = getattr(row, "book_id", None)
        if book_id:
            self.open_library_book(book_id)

    def begin_book_operation(self):
        if self._book_operation is not None:
            self._book_operation.cancel()
        self._startup_handled = True
        self._book_serial += 1
        self._opening_navigation = None
        self._book_operation = OperationToken()
        return self._book_operation, self._book_serial, self._navigation_serial

    def open_library_book(self, book_id, quote=None):
        item = self.library.find(book_id)
        if item is None:
            return
        token, serial, navigation = self.begin_book_operation()
        self._opening_navigation = navigation

        def load():
            token.check()
            options = {"source_name": item["source_name"]} if item.get("source_name") else {}
            book = load_book(item["path"], cancel=token, **options)
            token.check()
            return book

        self.run_task(load, lambda book: self.complete_book(item, book, self._opening_navigation, quote),
                      _("Opening book…"),
                      relevant=lambda: serial == self._book_serial and self.library.find(book_id) is item,
                      token=token, retry=lambda: self.open_library_book(book_id, quote))

    def confirm_duplicate(self, record, book, navigation):
        from .app import translated, translated_dialog_button

        dialog = translated(Gtk.MessageDialog, transient_for=self, modal=True, destroy_with_parent=True,
                            message_type=Gtk.MessageType.QUESTION,
                            text=_("The book is already in the library"),
                            secondary_text=_("The book “{title}” has already been added. Your saved bookmarks and reading position will be used.").format(title=record["title"]))
        translated_dialog_button(dialog, _("Cancel"), Gtk.ResponseType.CANCEL)
        translated_dialog_button(dialog, _("Open"), Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        serial = self._book_serial

        def respond(widget, response):
            widget.destroy()
            if response == Gtk.ResponseType.ACCEPT and not self._closing and serial == self._book_serial:
                self.complete_book(record, book, navigation)

        dialog.connect("response", respond)
        dialog.present()
