"""Compact library controls and an explicit route back to the last book."""

from pathlib import Path
from time import monotonic

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from .i18n import N_
from .live_i18n import localized as _, localized_join
from .tasks import OperationToken
from .paired_formats import cards, copy_key, counterpart, format_badge, groups, transfer
from .books import load_book
from .importing import import_books, preparing_view
from .desktop import file_drop_target
from .decoder_session import Session
from .native_process import native_process_cancellation
from .view_cache import raster_budget, MIB
from .shelf_ui import ShelfMixin, action
from .dialog_ui import action_menu, overflow_hint
from .shelves import matches
from .quote_ui import QuoteMixin
from .converter_ui import ConverterMixin


STATUS_LABELS = (("unread", N_("Not started")), ("reading", N_("In progress")),
                 ("finished", N_("Finished")))
LIBRARY_SORT_OPTIONS = (
    ("recent", N_("Recently opened")),
    ("author", N_("By author")),
    ("title", N_("By title")),
    ("added", N_("Recently added")),
)


class LibraryMixin(ShelfMixin, QuoteMixin, ConverterMixin):
    def build_library(self):
        from .app import APP_ID, APP_NAME, margins, label, translated, translated_dropdown, accessible_label

        self._book_operation = None
        self._opening_navigation = None
        self._standby = {}
        self._standby_timeout = None
        self._startup_handled = False
        self._library_refreshing = False
        self._library_render_serial = 0
        self._library_render_source = None
        self._library_render = None
        self._library_view_key = None
        self._library_anchor = None
        self._library_scroll_tick = None
        self._library_scroll_idle = None
        self._pending_quote_books = set()
        page = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 8)
        heading = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.library_heading = title = label(_("Your library"), "heading")
        self.library_count = label("", "dim-label")
        separator = Gtk.Label(label="·")
        separator.add_css_class("dim-label")
        separator.update_state([Gtk.AccessibleState.HIDDEN], [True])
        for item in (title, separator, self.library_count):
            item.add_css_class("scalable-header-title")
            item.set_single_line_mode(True)
            heading.append(item)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(24)
        self.library_count.set_ellipsize(Pango.EllipsizeMode.END)
        self.header_titles.add_named(heading, "library")
        self.library_search = translated(Gtk.SearchEntry, placeholder_text=_("Title or author"))
        self.library_search.connect("search-changed", lambda _entry: self.refresh_library(search_only=True))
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
        self.library_controls.set_popover(Gtk.Popover(has_arrow=False, child=controls))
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
        self._book_drag_enabled = False
        self.book_drag_source = Gtk.DragSource(actions=Gdk.DragAction(0))
        self.book_drag_source.connect("prepare", self._prepare_book_drag)
        self.library_list.add_controller(self.book_drag_source)
        empty = translated(Adw.StatusPage, icon_name=APP_ID, title=APP_NAME,
            description=_("Drop books here or drop a single library backup to restore it.") + "\n"
                        + _("Open a book or connect to an OPDS catalog in the “Online libraries” tab.") + "\n\n"
                        + _("EPUB · MOBI · FB2 · FB2.ZIP · TXT · PDF · DjVu · HTML · Markdown · CBZ. Books are copied to the local library."))
        shelf = Adw.Clamp(child=self.library_list, maximum_size=1000, tightening_threshold=820)
        self.library_scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=shelf)
        # Explicit scrolling supersedes a pending automatic viewport restore.
        scroll_controller = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        scroll_controller.connect("scroll", self._library_user_scrolled)
        self.library_scroll.add_controller(scroll_controller)
        drag = Gtk.GestureClick.new()
        drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        drag.connect("pressed", self._library_user_scrolled)
        self.library_scroll.get_vscrollbar().add_controller(drag)
        keys = Gtk.EventControllerKey.new()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        def scroll_key(_controller, key, _code, _mods):
            if key in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Page_Up, Gdk.KEY_Page_Down,
                       Gdk.KEY_Home, Gdk.KEY_End):
                self._library_user_scrolled()
            return False
        keys.connect("key-pressed", scroll_key)
        self.library_scroll.add_controller(keys)
        self.library_content = Gtk.Stack(vexpand=True)
        self.library_content.add_named(self.library_scroll, "books")
        self.library_content.add_named(empty, "empty")
        self.library_content.add_named(translated(Gtk.Label, label=_("No results found."), wrap=True,
                                                  justify=Gtk.Justification.CENTER), "no-results")
        page.append(self.library_content)
        layout = self.shelf_layout(page, controls)
        self.library_drop_target = file_drop_target(layout, self.drop_library_files)
        return layout

    def reveal_library_books(self):
        self.active_shelf = 0
        self.library_search.set_text("")
        self.library_filter.set_selected(0)
        self.refresh_library()

    def drop_library_files(self, paths):
        if self._closing:
            return False
        backups = [p for p in paths if p.suffix.lower() in {".zip", ".tar"}
                   and not p.name.lower().endswith(".fb2.zip")]
        if backups:
            if len(paths) != 1:
                self.show_error(_("Restore library from backup"),
                                _("Drop one backup at a time, separately from books."))
                return False
            self.confirm_library_restore(backups[0])
            return True
        self.add_dropped_books(paths)
        return True

    def add_dropped_books(self, paths):
        token = OperationToken()

        def done(result):
            books, errors = result
            if books:
                self.reveal_library_books()
                added = sum(not duplicate for _, _, duplicate in books)
                message = _("Books added: {count}").format(count=added)
                if added < len(books):
                    message = localized_join(" · ", (message,
                        _("Already in library: {count}").format(count=len(books) - added)))
                self.set_status(message)
            if errors:
                failed = [path for path, _error in errors]
                detail = "\n".join(f"{path.name}: {error}" for path, error in errors)
                self._show_task_error(_("Some books could not be opened"), ValueError(detail),
                                      retry=lambda: self.add_dropped_books(failed))

        return self.run_task(lambda: import_books(self.library, paths, token, open_after=False),
                             done, _("Adding books: {count}…").format(count=len(paths)),
                             token=token, on_cancel=self.refresh_library)

    def _library_selection(self):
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
        return books, query, filter_index

    def refresh_quote_library(self, book_id):
        """Keep existing library cards, covers and scroll on a quote save."""
        if self._closing:
            return
        self._pending_quote_books.add(book_id)
        if self._library_render is not None or self._library_refreshing:
            # The in-flight render uses a snapshot of shelf membership. Apply
            # only the outstanding changes after that snapshot is populated.
            return
        self._apply_quote_library_updates()

    def _apply_quote_library_updates(self):
        from .app import bind

        dirty = self._pending_quote_books
        self._pending_quote_books = set()
        if not dirty or not hasattr(self, "_shelf_count_rows"):
            return
        if getattr(self, "_format_groups", None):
            self.refresh_library()
            return
        quote_rules = {"quotes", "notes", "color"}
        for shelf, count in self._shelf_count_rows:
            if quote_rules.intersection(shelf["rules"]):
                new_count = str(sum(matches(book, shelf) for book in self.library.books))
                if count.get_label() != new_count:
                    count.set_label(new_count)
        if not 0 < self.active_shelf < len(self._shelf_count_rows):
            return
        shelf = self._shelf_count_rows[self.active_shelf][0]
        if not quote_rules.intersection(shelf["rules"]):
            return
        books, query, filter_index = self._library_selection()
        books = [book for book in books if matches(book, shelf)]
        wanted = {book["id"] for book in books}
        self._library_anchor = self._library_view_anchor(wanted)
        rows = {}
        child = self.library_list.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            rows[child.book_id] = child
            if child.book_id in dirty and child.book_id not in wanted:
                self.library_list.remove(child)
                self._library_existing.pop(child.book_id, None)
            child = following
        for index, book in enumerate(books):
            if book["id"] in dirty and book["id"] not in rows:
                row = self._library_book_row(book)
                self.library_list.insert(row, index)
                self._library_existing[book["id"]] = row
                self.schedule_cover_scan()
        count = len(self.library.books)
        bind(self.library_count, label=_("Books: {count}").format(count=count)
             + (_(" · Found: {count}").format(count=len(books)) if query or filter_index or self.active_shelf else ""))
        self.library_content.set_visible_child_name("empty" if not count else "books" if books else "no-results")
        self._queue_library_scroll_restore(self._library_render_serial)

    def _library_user_scrolled(self, *_args):
        self._library_anchor = None
        return False

    def _library_rows(self):
        child = self.library_list.get_first_child()
        while child is not None:
            yield child
            child = child.get_next_sibling()

    def _library_row_key(self, item, language):
        # The record itself can be edited in place. Snapshot only metadata
        # used by this card; use record identity for callback safety on restore.
        return (id(item), language, item["title"], item["author"], item["format"],
                item["path"], item.get("reading_status"), item.get("progress_percent"),
                item.get("favorite"), tuple((r["id"], r["title"], r["format"]) for r in
                                            getattr(self, "_format_groups", {}).get(item["id"], ())))

    def _library_view_anchor(self, wanted):
        """Keep the first surviving visible book at its current screen offset."""
        # Rapid successive mutations may precede the next frame.
        if self._library_anchor is not None and self._library_anchor[0] in wanted:
            return self._library_anchor
        adj = self.library_scroll.get_vadjustment()
        if adj.get_value() <= adj.get_lower():
            return None
        best = None
        for row in self._library_rows():
            if row.book_id not in wanted or row.get_height() <= 0:
                continue
            ok, bounds = row.compute_bounds(self.library_scroll)
            if not ok:
                continue
            top = bounds.get_y()
            if top + bounds.get_height() <= 0:
                # A fallback for deleting all visible books at the end.
                best = (row.book_id, top)
            else:
                return (row.book_id, top)
        return best

    def _queue_library_scroll_restore(self, serial):
        if self._library_anchor is None:
            return

        settled_frames = 0

        def restore(*_args):
            nonlocal settled_frames
            self._library_scroll_idle = None
            if (serial != self._library_render_serial or self._library_anchor is None
                    or getattr(self, "_closing", False)):
                return False
            book_id, target_y = self._library_anchor
            row = self._library_existing.get(book_id)
            if row is not None:
                ok, bounds = row.compute_bounds(self.library_scroll)
                if ok:
                    adj = self.library_scroll.get_vadjustment()
                    adj.set_value(adj.get_value() + bounds.get_y() - target_y)
            # Some GTK allocation changes (especially two mutations before
            # one frame) propagate the new geometry to the viewport a frame
            # later. Give the completed render two more frames to settle.
            # The wheel, scrollbar or keyboard cancels this bounded restore.
            if self._library_render is None:
                settled_frames += 1
                if settled_frames >= 3:
                    self._library_anchor = None
                else:
                    self._library_scroll_tick = self.library_scroll.add_tick_callback(after_frame)
            return False

        def after_frame(*_args):
            # Gtk tick callbacks run before allocation. A low-priority idle
            # sees the new geometry, including the updated scroll adjustment.
            self._library_scroll_tick = None
            self._library_scroll_idle = GLib.idle_add(restore, priority=GLib.PRIORITY_LOW)
            return False

        if self._library_scroll_tick is None and self._library_scroll_idle is None:
            self._library_scroll_tick = self.library_scroll.add_tick_callback(after_frame)

    def refresh_library(self, *, search_only=False):
        from .app import bind, accessible_label

        if self._library_refreshing or self._syncing_preferences or getattr(self, "_closing", False):
            return
        if hasattr(self, "_catalog_marks"):
            self.sync_catalog_marks()
        self._library_refreshing = True
        try:
            books, query, filter_index = self._library_selection()
            self._format_groups = groups(self.library.books)
            # Typing changes the result list, never the global shelf totals.
            # GTK can briefly clear the entry when replacing a query.
            rows = getattr(self, "_shelf_count_rows", ())
            # A pending quote update would otherwise be discarded when the
            # old rendering pass is cancelled below.
            if (search_only and not self._pending_quote_books
                    and 0 <= self.active_shelf < len(rows)):
                if self.active_shelf:
                    active = rows[self.active_shelf][0]
                    books = [book for book in books if matches(book, active)]
            else:
                books = self.shelf_filter(books)
            books = cards(books, self._format_groups)
            language = self.library.settings.get("interface_language")
            shelf = self._shelf_count_rows[self.active_shelf][0]
            bind(self.library_heading, label=shelf["name"] if self.active_shelf else _("Your library"))
            self.library_heading.set_tooltip_text(shelf["name"] if self.active_shelf else None)
            key = (query, filter_index, self.library_sort.get_selected(),
                   tuple(sorted(shelf["rules"].items())), shelf.get("any"), language)
            wanted = {book["id"] for book in books}
            same_view = key == self._library_view_key
            anchor = self._library_view_anchor(wanted) if same_view else None
            self._cancel_library_render()
            self._library_view_key = key
            self._library_anchor = anchor
            if not same_view:
                self.library_scroll.get_vadjustment().set_value(0)
            self._library_existing = {row.book_id: row for row in self._library_rows()}
            self._library_removals = iter(
                row for book_id, row in self._library_existing.copy().items()
                if book_id not in wanted)
            self._library_render = iter(enumerate(books))
            self._library_language = language
            if self.stack.get_visible_child_name() == "library":
                self.prepare_decoders(books[:12])
            self._library_small_result = len(books) <= 8
            count = len(cards(self.library.books, self._format_groups))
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
        if self._library_scroll_tick is not None:
            self.library_scroll.remove_tick_callback(self._library_scroll_tick)
            self._library_scroll_tick = None
        if self._library_scroll_idle is not None:
            GLib.source_remove(self._library_scroll_idle)
            self._library_scroll_idle = None
        self._library_anchor = None
        self._library_removals = None
        self._pending_quote_books.clear()

    def clear_decoders(self):
        if self._standby_timeout is not None:
            GLib.source_remove(self._standby_timeout)
            self._standby_timeout = None
        for future in self._standby.values():
            if not future.cancel():
                self.executor.submit(self.release_decoder, future)
        self._standby.clear()

    @staticmethod
    def release_decoder(future):
        session = future.result()
        if session is not None:
            session.close()

    def prepare_decoders(self, books):
        """One short-lived, document-free worker per visible decoder type."""
        def launch(pdf):
            if raster_budget() < 32 * MIB:
                return None
            session = Session(pdf=pdf)
            try:
                session.launch()
                return session
            except OSError:
                session.close()
                return None

        def expire():
            self._standby_timeout = None
            self.clear_decoders()
            return GLib.SOURCE_REMOVE

        for book in books:
            suffix = Path(book["path"]).suffix.lower()
            if suffix not in (".pdf", ".djvu", ".djv"):
                continue
            pdf = suffix == ".pdf"
            if pdf not in self._standby:
                self._standby[pdf] = self.executor.submit(launch, pdf)
        if self._standby and self._standby_timeout is None:
            self._standby_timeout = GLib.timeout_add_seconds(12, expire)

    def close_library_ui(self):
        self.clear_decoders()
        self._cancel_library_render()

    def _populate_library_rows(self, serial):
        """Reconcile by book ID, yielding between bounded batches.

        Retaining unchanged cards prevents the scroll adjustment collapsing to
        zero during imports/deletions and avoids reloading their covers.
        """
        if serial != self._library_render_serial or getattr(self, "_closing", False):
            return False
        self._library_render_source = None
        started = monotonic()
        processed = 0
        inspected = 0
        while processed < 16 and inspected < 128:
            if inspected and (not self._library_small_result or self._library_removals is not None) and monotonic() - started >= 0.004:
                break
            if self._library_removals is not None:
                row = next(self._library_removals, None)
                if row is not None:
                    self.library_list.remove(row)
                    self._library_existing.pop(row.book_id, None)
                    processed += 1
                    inspected += 1
                    continue
                self._library_removals = None
            try:
                index, item = next(self._library_render)
            except StopIteration:
                self._library_render = None
                self.schedule_cover_scan()
                self._apply_quote_library_updates()
                self._queue_library_scroll_restore(serial)
                return False
            inspected += 1
            row = self._library_existing.get(item["id"])
            key = self._library_row_key(item, self._library_language)
            if row is not None and row.library_key == key:
                if row.get_index() == index:
                    continue
                self.library_list.remove(row)
            else:
                if row is not None:
                    self.library_list.remove(row)
                row = self._library_book_row(item)
                self._library_existing[item["id"]] = row
            self.library_list.insert(row, index)
            processed += 1
        self.schedule_cover_scan()
        self._queue_library_scroll_restore(serial)
        self._library_render_source = GLib.idle_add(
            self._populate_library_rows, serial, priority=GLib.PRIORITY_DEFAULT_IDLE)
        return False

    def _library_book_row(self, item):
        from .app import label, button, accessible_label, translated

        row = Gtk.FlowBoxChild()
        row.add_css_class("card")
        row.add_css_class("library-book")
        row.book_id = item["id"]
        row.library_key = self._library_row_key(item, self.library.settings.get("interface_language"))
        horizontal = Gtk.Box(spacing=9, margin_top=5, margin_bottom=5, margin_start=8, margin_end=6)
        row.cover_thumbnail = self.cover_thumbnail(item, compact=True)
        horizontal.append(row.cover_thumbnail)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True,
                       valign=Gtk.Align.CENTER)
        for value, style in ((item["title"], "heading"), (item["author"] or _("Unknown author"), "dim-label")):
            line = label(value, style)
            line.set_single_line_mode(True)
            line.set_ellipsize(Pango.EllipsizeMode.END)
            overflow_hint(line)
            text.append(line)
        state = dict(STATUS_LABELS)[item.get("reading_status", "unread")]
        family = getattr(self, "_format_groups", {}).get(item["id"], ())
        badge_text = format_badge(family) if family else ""
        details = (_(state), _("{percent}% read").format(percent=int(item.get("progress_percent", 0))))
        if not badge_text:
            details = (item["format"].upper(), *details)
        metadata = label(localized_join(" · ", details), "caption")
        metadata.set_ellipsize(Pango.EllipsizeMode.END)
        overflow_hint(metadata)
        if badge_text:
            strip = Gtk.Box(spacing=6)
            badge = label(badge_text, "caption")
            badge.add_css_class("book-formats")
            badge.set_valign(Gtk.Align.CENTER)
            strip.append(badge)
            metadata.set_hexpand(True)
            strip.append(metadata)
            text.append(strip)
        else:
            text.append(metadata)
        text.append(Gtk.ProgressBar(fraction=item.get("progress_percent", 0)/100))
        horizontal.append(text)
        star = button(_("Favorites"), lambda _: self.feature_save(item["id"], "favorite", not item.get("favorite")),
                      icon="starred-symbolic" if item.get("favorite") else "non-starred-symbolic", compact=True)
        star.add_css_class("accent" if item.get("favorite") else "dim-label")
        star.add_css_class("book-star")
        star.add_css_class("flat")
        star.set_valign(Gtk.Align.CENTER)
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.START)
        menu_button = translated(Gtk.MenuButton, icon_name="view-more-symbolic",
                                 tooltip_text=_("Book actions"), valign=Gtk.Align.START)
        menu_button.add_css_class("flat")
        accessible_label(menu_button, _("Book actions"))
        # A large library needs a menu only for the card being used.
        menu_button.set_create_popup_func(lambda control, *_: self._build_book_menu(control, item))
        actions.append(menu_button)
        actions.append(star)
        horizontal.append(actions)
        row.set_child(horizontal)
        if self._book_drag_enabled:
            self._enable_book_drag(row, item)
        return row

    def _build_book_menu(self, menu_button, item):
        from .app import margins, label, button

        family = self._format_groups.get(item["id"], ())
        choices = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), 4)
        heading = label(item["title"], "heading")
        heading.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        heading.set_max_width_chars(28)
        heading.set_single_line_mode(True)
        choices.append(overflow_hint(heading))
        choices.append(Gtk.Separator())
        if family:
            def choose(control, key):
                control.get_ancestor(Gtk.Popover).popdown()
                self.open_library_book(key)

            for index, variant in enumerate(family):
                name = variant["format"]
                if index and len(family) > 2:
                    name += f" {index}"
                if variant is item:
                    name += " ✓"
                entry = button(_("Open") + " " + name,
                               lambda control, key=variant["id"]: choose(control, key))
                entry.set_tooltip_text(variant["title"])
                choices.append(entry)
            choices.append(Gtk.Separator())
        choices.append(label(_("Change reading status"), "dim-label", True))
        for status, source in STATUS_LABELS:
            def set_status(_button, book_id=item["id"], value=status):
                self.set_book_status(book_id, value)
            choices.append(button(_(source), set_status))
        choices.append(action(_("Collections"), lambda: self.edit_collections(item)))
        is_epub = item["format"].casefold() == "epub"
        choices.append(button(_("Reprocess EPUB") if is_epub else _("Convert to EPUB"),
                              lambda _: self.show_epub_converter(book_id=item["id"]),
                              icon="document-edit-symbolic" if is_epub else "document-save-as-symbolic"))
        if is_epub:
            choices.append(button(_("Save EPUB copy…"),lambda _:self.choose_epub_export(item["id"]),
                                  icon="document-save-as-symbolic"))

        choices.append(Gtk.Separator())

        def delete_book(control, book_id=item["id"]):
            control.get_ancestor(Gtk.Popover).popdown()
            self.confirm_remove_book(book_id)

        title = _("Delete book") + " · " + item["format"] if family else _("Delete book")
        remove = button(title, delete_book, icon="user-trash-symbolic")
        remove.add_css_class("destructive-action")
        choices.append(remove)
        popover = action_menu(self, choices)

        def forget(menu):
            if getattr(self, "_book_actions", None) is menu:
                self._book_actions = None

        popover.connect("map", lambda menu: setattr(self, "_book_actions", menu))
        popover.connect("unmap", forget)
        menu_button.set_popover(popover)

    def set_book_status(self, book_id, status):
        try:
            self.library.set_reading_status(book_id, status)
        except (OSError, ValueError, KeyError) as error:
            self.show_error(_("Could not save the library"), error)
        self.refresh_library()

    def confirm_remove_book(self, book_id):
        from .app import translated, translated_dialog_button
        from .dialog_ui import style_dialog

        item = self.library.find(book_id)
        if item is None:
            return
        dialog = translated(Gtk.MessageDialog, transient_for=self, modal=True, destroy_with_parent=True,
                            message_type=Gtk.MessageType.QUESTION, text=_("Delete book"),
                            secondary_text=_("Delete the library copy of “{title}”, its bookmarks and reading position?").format(
                                title=item["title"] + " · " + item["format"]))
        style_dialog(dialog, "compact")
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
        suffix = Path(item["path"]).suffix.lower()
        pdf = suffix == ".pdf"
        other = counterpart(self.library.books, item) if suffix in (".pdf", ".epub") and not quote else None
        pending = None
        if other:
            seen = set(item.get("format_copies", ()))

            def fresh(marks):
                return [dict(m) for m in marks if not m.get("paired_from") and "box" not in m
                        and "scan_half" not in m and copy_key(other, m) not in seen]

            source = dict(other, bookmarks=fresh(other["bookmarks"]), quotes=fresh(other.get("quotes", [])))
            move = (source.get("last_opened_at", "") > item.get("last_opened_at", "")
                    or (not item.get("last_opened_at") and bool(source["chapter"] or source["offset"])))
        standby = self._standby.pop(pdf, None) if suffix in (".pdf", ".djvu", ".djv") else None

        def load():
            token.check()
            options = {"source_name": item["source_name"]} if item.get("source_name") else {}
            session = standby.result() if standby is not None else None
            if session is not None and session.process.poll() is not None:
                session.close()
                session = None
            if session is not None and not pdf:
                options["djvu_session"] = session
            with preparing_view(item["path"], pdf_session=session if pdf else None) as attach:
                book = load_book(item["path"], cancel=token, **options)
                token.check()
                nonlocal pending
                if other and (move or source["bookmarks"] or source["quotes"]):
                    try:
                        companion = load_book(source["path"], cancel=token)
                        epub, fixed = (companion, book) if pdf else (book, companion)
                        pending = transfer(source, epub, fixed.pdf_document, token, move=move)
                    except (ValueError, OSError):
                        # A missing or unreadable companion must not block opening.
                        pending = None
                token.check()
                position = pending.position if pending else None
                attach(book, position[0] if position else (quote or item).get("chapter", 0))
                if pdf and book.pdf_document is not None:
                    worker = book.pdf_document._pending_session
                    if worker is not None:
                        # Only the validated, managed copy may be bound here.
                        # The normal renderer shares its lock and retries errors.
                        def prime():
                            with native_process_cancellation(token):
                                try:
                                    worker.request(book.pdf_document, b"C", 0, 0)
                                except ValueError:
                                    pass
                        self.executor.submit(prime)
                return book

        def opened(book):
            if (pending and self._opening_navigation == self._navigation_serial
                    and self.library.find(other["id"]) is other):
                try:
                    self.library.merge_format_marks(item, pending)
                except (OSError, ValueError) as error:
                    self.show_error(_("Could not save the library"), error)
                book.linked_position = pending.position
            self.complete_book(item, book, self._opening_navigation, quote)

        self.run_task(load, opened,
                      _("Opening book…"),
                      completion_priority=GLib.PRIORITY_DEFAULT if suffix in (".pdf", ".djvu", ".djv", ".cbz")
                      else GLib.PRIORITY_DEFAULT_IDLE,
                      relevant=lambda: serial == self._book_serial and self.library.find(book_id) is item,
                      token=token, retry=lambda: self.open_library_book(book_id, quote))

    def confirm_duplicate(self, record, book, navigation):
        from .app import translated, translated_dialog_button
        from .dialog_ui import style_dialog

        dialog = translated(Gtk.MessageDialog, transient_for=self, modal=True, destroy_with_parent=True,
                            message_type=Gtk.MessageType.QUESTION,
                            text=_("The book is already in the library"),
                            secondary_text=_("The book “{title}” has already been added. Your saved bookmarks and reading position will be used.").format(title=record["title"]))
        style_dialog(dialog, "compact")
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
