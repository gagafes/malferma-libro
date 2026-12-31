"""Library EPUB conversion: a compact, cancellable batch editor."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from .converter_cover import STYLES
from .converter_metadata import EMPTY
from .converter_batch import BatchToken, ConversionSource, convert_into_library, source_options
from .converter_preview import PREVIEW_SUFFIXES
from .converter_resume import clear_saved_queue, load_saved_queue
from .converter_selection import (
    ConversionQueue,
    LibraryPicker,
    scan_sources,
    source_description,
    source_from_record,
    source_key,
)
from .desktop import file_drop_target
from .epub_converter import (
    FIXED_SUFFIXES,
    NATIVE_SUFFIXES,
    ConversionOptions,
    external_engine,
    source_suffix,
)
from .live_i18n import localized as _
from .shelf_ui import dialog
from .tasks import OperationToken


class _LibraryDrag(GObject.Object):
    """In-process payload. Never export managed files to other applications."""

    def __init__(self, editor, identifiers):
        super().__init__()
        self.editor = editor
        self.identifiers = identifiers


class _SourceRow(GObject.Object):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.key = source_key(source.path)
        self.title = source.title or source.path.name
        self.detail = source.author or source.source_name or ""
        self.format = source_suffix(source.path).lstrip(".").upper()
        self.description = source_description(source)
        if not source.title:
            self.description += "\n" + str(source.path.parent)


class ConverterMixin:
    def _enable_book_drag(self, row, item):
        if source_suffix(item["path"]) not in NATIVE_SUFFIXES:
            return
        from .app import accessible_label

        check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
        hint = _("Choose books") + " · " + item["title"]
        check.set_tooltip_text(hint)
        accessible_label(check, hint)
        row.get_child().prepend(check)
        row.conversion_check = check

    def _prepare_book_drag(self, _source, x, y):
        editor = getattr(self, "_converter_window", None)
        if not editor or not getattr(editor, "book_drop_target", None):
            return None
        row = self.library_list.get_child_at_pos(int(x), int(y))
        check = getattr(row, "conversion_check", None)
        if check is None:
            return None
        payload = _LibraryDrag(editor, self._dragged_book_ids(row))
        return Gdk.ContentProvider.new_for_value(GObject.Value(_LibraryDrag, payload))

    def _dragged_book_ids(self, row):
        if row.conversion_check.get_active():
            return [card.book_id for card in self._library_rows()
                   if getattr(card, "conversion_check", None) is not None
                   and card.conversion_check.get_active()]
        return [row.book_id]

    def _set_book_drag_enabled(self, enabled):
        self._book_drag_enabled = enabled
        self.book_drag_source.set_actions(Gdk.DragAction.COPY if enabled else Gdk.DragAction(0))
        records = {book["id"]: book for book in self.library.books} if enabled else {}
        for row in self._library_rows():
            check = getattr(row, "conversion_check", None)
            if check is not None:
                row.get_child().remove(check)
                row.conversion_check = None
            if row.book_id in records:
                self._enable_book_drag(row, records[row.book_id])

    def show_epub_converter(self, *_args, book_id=None):
        from .app import button, label
        if self._closing:
            return
        existing = getattr(self, "_converter_window", None)
        if existing is not None and existing.get_visible():
            existing.unminimize()
            if book_id is not None and existing.busy:
                existing.running_hint.set_text(_("Conversion is already running."))
                existing.running_hint.set_visible(True)
            elif book_id is not None and hasattr(existing, "add_books"):
                existing.add_books([book_id])
            self.dialog_parent(existing).present()
            return
        try:
            saved = load_saved_queue(self.library)
        except (OSError, ValueError) as error:
            saved = None
            message = str(error)
        else:
            if saved is None:
                self._open_conversion_queue(book_id)
                return
            message = _("Books remaining: {count}. Review the queue before continuing.").format(
                count=len(saved.sources)
            )

        window, box = self._converter_shell()
        box.append(label(_("Interrupted conversion"), "heading", True))
        detail = label(message, wrap=True)
        detail.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        box.append(detail)

        def clear(_button):
            try:
                clear_saved_queue(self.library)
            except OSError as error:
                detail.set_text(str(error))
                return
            self._open_conversion_queue(book_id, shell=(window, box))

        box.append(button(_("Clear queue"), clear))
        if saved is not None:
            box.append(button(_("Restore"), lambda _: self._open_conversion_queue(
                None, saved, shell=(window, box))))
        box.append(button(_("Cancel"), lambda _: window.close()))
        window.present()

    def _converter_shell(self):
        window, box = dialog(self, _("Convert to EPUB"), "converter")
        self._converter_window = window
        window.set_modal(False)
        window.set_destroy_with_parent(False)
        window.set_transient_for(None)
        window.set_application(self.get_application())
        window.busy = False
        window.folder_scan = None
        window.reader_hidden = False

        def close_editor(*_args):
            if window.folder_scan is not None:
                window.folder_scan.cancel()
            if window.busy:
                window.minimize()
                return True
            if window.reader_hidden and not self.get_visible():
                GLib.idle_add(self.close)
            self._converter_window = None
            self._set_book_drag_enabled(False)
            return False

        window.connect("close-request", close_editor)
        window.add_css_class("epub-converter")
        return window, box

    def _open_conversion_queue(self, book_id, saved=None, shell=None, *, save_book=None):
        from .app import accessible_label, button, label, margins, translated, translated_dropdown
        from .converter_profiles import DEFAULT, Profiles
        from .converter_profiles_ui import profile_picker

        profiles = Profiles(self.library)
        window, box = shell or self._converter_shell()
        while box.get_first_child() is not None:
            box.remove(box.get_first_child())
        window.set_child(None)
        # On short desktops the editor itself can scroll past the two panes.
        editor_scroll = Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER)
        layout = Adw.BreakpointBin(child=editor_scroll, width_request=300, height_request=240)
        stacked = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 820px or max-width: 820sp"))
        layout.add_breakpoint(stacked)
        compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 520px or max-width: 520sp"))
        layout.add_breakpoint(compact)
        pages = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        pages.add_named(layout, "editor")
        window.set_child(pages)
        window.pages = pages
        issue = label("", "error", True)
        issue.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        issue.set_selectable(True)
        issue.set_visible(False)
        issue_scroll = Gtk.ScrolledWindow(child=issue, propagate_natural_height=True,
                                          max_content_height=64, hscrollbar_policy=Gtk.PolicyType.NEVER)
        issue.bind_property("visible", issue_scroll, "visible", GObject.BindingFlags.SYNC_CREATE)
        box.append(issue_scroll)

        def show_issue(error):
            if pages.get_visible_child_name() == "job":
                window.job_status.set_text(str(error))
                return
            issue.set_text(str(error))
            issue.set_visible(True)

        window.show_issue = show_issue

        def show_editor():
            nonlocal saved
            issue.set_visible(False)
            if not window.busy and pages.get_visible_child_name() != "editor":
                saved = None
                resume.set_visible(False)
                start.set_visible(True)
                pages.set_visible_child_name("editor")
                window.set_title(_("Convert to EPUB"))
                pages.remove(pages.get_child_by_name("job"))
                window.job_status = window.running_hint = None
                self._set_book_drag_enabled(True)

        window.show_editor = show_editor
        box.set_spacing(9)
        outer = Gtk.ScrolledWindow(
            min_content_height=90, vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=False,
        )
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, vexpand=True, margin_bottom=5, margin_start=3, margin_end=3)
        outer.set_child(content)

        queue = ConversionQueue()
        store = Gio.ListStore(item_type=_SourceRow)

        # The converter shows only jobs explicitly added by the user. Browsing
        # and searching the entire library is a separate, bounded dialog.
        controls = Gtk.Box(spacing=6)
        selected_label = label(_("Selected books:"), "dim-label")
        count = Gtk.Label(label="0", valign=Gtk.Align.CENTER, css_classes=["format-badge"])
        count.set_tooltip_text(_("Selected books:"))
        controls.append(selected_label)
        controls.append(count)
        for breakpoint in (stacked, compact):
            breakpoint.add_setter(selected_label, "visible", False)

        def add_button(text, icon, callback):
            control = button(text, callback, tooltip=text, icon=icon)
            caption = control.get_child().get_last_child()
            caption.set_max_width_chars(24)
            compact.add_setter(caption.get_prev_sibling(), "visible", False)
            caption.set_ellipsize(Pango.EllipsizeMode.END)
            control.set_hexpand(True)
            controls.append(control)

        add_button(_("Add from library…"), "libro-library-symbolic",
                   lambda _: self._choose_conversion_books(window, queue, add_sources))
        add_button(_("Add files…"), "document-open-symbolic",
                   lambda _: self._choose_conversion_files(window, add_sources))
        controls.append(button(_("Add folder…"), lambda _: self._choose_export_folder(
            window, _("Add folder…"), lambda path: scan([path]), accept=_("Add")),
            compact=True, icon="folder-open-symbolic"))
        clear = button(_("Clear queue"), lambda _: clear_queue(), compact=True, icon="edit-clear-all-symbolic")
        clear.add_css_class("flat")
        controls.append(clear)
        box.append(controls)

        combine = Gtk.Switch()
        factory = Gtk.SignalListItemFactory()

        def move_up(item):
            position = item.get_position()
            if queue.move_up(position):
                store.splice(position - 1, 2, [store.get_item(position), store.get_item(position - 1)])

        def setup(_factory, item):
            row = margins(Gtk.Box(spacing=5, css_classes=["epub-queue-row"]), 6)
            row.badge = Gtk.Label(valign=Gtk.Align.CENTER, css_classes=["format-badge"])
            row.append(row.badge)
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                              hexpand=True, valign=Gtk.Align.CENTER)
            row.title = label("", "heading")
            row.detail = label("", "dim-label")
            row.detail.add_css_class("caption")
            for line in (row.title, row.detail):
                line.set_ellipsize(Pango.EllipsizeMode.END)
                line.set_single_line_mode(True)
                details.append(line)
            row.append(details)
            move = button(_("Move up"), lambda _: move_up(item), compact=True, icon="go-up-symbolic")
            move.set_valign(Gtk.Align.CENTER)
            move.add_css_class("flat")
            combine.bind_property("active", move, "visible", GObject.BindingFlags.SYNC_CREATE)
            item.connect("notify::position", lambda *_args: move.set_sensitive(item.get_position() > 0))
            move.set_sensitive(item.get_position() > 0)
            row.append(move)
            row.settings = button(_("Settings"), lambda _: edit_book(item),
                                  compact=True, icon="preferences-system-symbolic")
            row.settings.set_valign(Gtk.Align.CENTER)
            row.settings.add_css_class("flat")
            row.append(row.settings)
            row.contents = button(_("Edit contents"), lambda _: edit_contents(item),
                                  compact=True, icon="view-list-symbolic")
            row.contents.set_valign(Gtk.Align.CENTER)
            row.contents.add_css_class("flat")
            row.append(row.contents)
            row.preview = button(_("EPUB preview"), lambda _: preview(item),
                                 compact=True, icon="view-reveal-symbolic")
            row.preview.set_valign(Gtk.Align.CENTER)
            row.preview.add_css_class("flat")
            row.append(row.preview)
            remove = button(_("Remove from queue"), lambda _: remove_source(item),
                            compact=True, icon="window-close-symbolic")
            remove.set_valign(Gtk.Align.CENTER)
            remove.add_css_class("flat")
            remove.add_css_class("circular")
            row.append(remove)
            item.set_child(row)

        def bind_item(_factory, item):
            row, source = item.get_child(), item.get_item()
            if source.source.overrides:
                row.settings.add_css_class("accent")
            else:
                row.settings.remove_css_class("accent")
            row.settings.set_visible(store.get_n_items() > 1)
            row.contents.set_visible(source.format != "EPUB")
            if source.source.toc:
                row.contents.add_css_class("accent")
            else:
                row.contents.remove_css_class("accent")
            row.preview.set_visible(source_suffix(source.source.path) in PREVIEW_SUFFIXES)
            row.badge.set_label(source.format)
            row.title.set_text(source.title)
            row.detail.set_text(source.detail)
            row.detail.set_visible(bool(source.detail))
            row.set_tooltip_text(source.description)

        factory.connect("setup", setup)
        factory.connect("bind", bind_item)
        list_box = Gtk.ListView(model=Gtk.NoSelection(model=store), factory=factory)
        list_box.add_css_class("boxed-list")
        listing = Gtk.ScrolledWindow(
            min_content_height=88,
            max_content_height=185,
            vexpand=True,
            propagate_natural_height=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=list_box,
        )
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True,
                        css_classes=["epub-drop-zone"])
        welcome = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                          valign=Gtk.Align.CENTER, vexpand=True, margin_start=14, margin_end=14)
        symbol = Gtk.Image(icon_name="view-paged-symbolic", pixel_size=40,
                           halign=Gtk.Align.CENTER, css_classes=["epub-symbol"])
        welcome.append(symbol)
        call = label(_("Drop books here"), "title-2", True)
        call.set_halign(Gtk.Align.CENTER)
        call.set_justify(Gtk.Justification.CENTER)
        welcome.append(call)
        formats = Gtk.Label(label="EPUB · PDF · DjVu · CBZ · FB2 · MOBI · DOCX\nODT · TXT · RTF · HTML · Markdown · AZW · AZW3",
                            justify=Gtk.Justification.CENTER, wrap=True,
                            css_classes=["dim-label", "caption"])
        welcome.append(formats)
        empty.append(welcome)
        accessible_label(empty, _("The queue is empty. Add books or files."))
        box.append(empty)
        workspace = Gtk.Box(spacing=10, homogeneous=True, vexpand=True)
        workspace.append(listing)
        workspace.append(outer)
        for breakpoint in (stacked, compact):
            breakpoint.add_setter(workspace, "orientation", Gtk.Orientation.VERTICAL)
            breakpoint.add_setter(workspace, "homogeneous", False)
        box.append(workspace)
        destination = Gtk.Box(spacing=8, css_classes=["card", "epub-destination"])
        choices = Gtk.Box(spacing=12)
        destination.append(choices)
        for breakpoint in (stacked, compact):
            breakpoint.add_setter(destination, "orientation", Gtk.Orientation.VERTICAL)
        compact.add_setter(choices, "spacing", 5)
        library_choice = translated(Gtk.CheckButton, label=_("Add to My Books"), active=True)
        library_choice.set_tooltip_text(_("Converted EPUBs are added to My books. Originals are kept."))
        export_choice = translated(Gtk.CheckButton, label=_("Export"), group=library_choice)
        for choice in (library_choice, export_choice):
            choice.set_hexpand(True)
            choices.append(choice)
        folder = saved.folder if saved else None
        folder_button = Gtk.Button(hexpand=True)
        folder_box = Gtk.Box(spacing=6)
        folder_box.append(Gtk.Image(icon_name="folder-open-symbolic"))
        folder_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE, xalign=0, hexpand=True)
        folder_box.append(folder_label)
        folder_button.set_child(folder_box)
        accessible_label(folder_button, _("Choose a local folder."))
        destination.append(folder_button)
        box.append(destination)
        folder_button.set_valign(Gtk.Align.CENTER)

        def set_folder(path):
            nonlocal folder
            folder = path
            caption = str(path) if path else _("Choose a local folder.")
            folder_label.set_text(caption)
            folder_button.set_tooltip_text(caption)

        def choose_folder(*_args):
            self._choose_export_folder(window, _("Export"), set_folder)

        set_folder(folder)
        export_choice.set_active(folder is not None)
        export_choice.bind_property("active", folder_button, "visible", GObject.BindingFlags.SYNC_CREATE)
        folder_button.connect("clicked", choose_folder)

        def selected_sources():
            return queue.sources()

        metadata_key = None
        was_batch = False
        shared_before_single = None

        def sync(*_):
            nonlocal metadata_key, was_batch, shared_before_single
            chosen = selected_sources()
            number = len(chosen)
            count.set_text(str(number))
            # Recycled list rows may remain bound as the queue grows or shrinks.
            if was_batch != (number > 1):
                was_batch = number > 1
                if number:
                    store.items_changed(0, 1, 1)
            start.set_sensitive(bool(number))
            clear.set_visible(bool(number))
            footer.set_visible(bool(number))
            separator.set_visible(bool(number) and save_book is None)
            destination.set_visible(bool(number) and save_book is None)
            empty.set_visible(not number)
            workspace.set_visible(bool(number))
            listing.set_visible(bool(number) and save_book is None)
            listing.set_min_content_height(62 if number == 1 else 88)
            listing.set_max_content_height(88 if number == 1 else 185)
            expander.set_visible(number == 1)
            collection_box.set_visible(number > 1 and saved is None and save_book is None)
            split_box.set_visible(number == 1 and saved is None and save_book is None)
            if number != 1:
                split.set_active(False)
            if number < 2:
                combine.set_active(False)
            key = source_key(chosen[0].path) if number == 1 else None
            if key != metadata_key:
                if shared_before_single is not None:
                    restore_fields(shared_before_single)
                    shared_before_single = None
                for field in (title, author, language):
                    field.set_text("")
                set_cover("")
                restore_publication({})
                metadata_key = key
            if number == 1 and chosen[0].overrides is not None:
                # The single-book editor becomes authoritative again.
                source = chosen[0]
                try:
                    shared_before_single = replace(profile_options(), first_page=first.get_value_as_int(),
                                                   last_page=last.get_value_as_int() or None)
                except ValueError as error:
                    show_issue(error)
                    shared_before_single = DEFAULT
                restore_fields(source.overrides)
                replace_row(store.get_item(0), replace(source, overrides=None))
            suffixes = {source_suffix(source.path) for source in chosen}
            fixed = bool(suffixes & FIXED_SUFFIXES)
            if not number or number > 1:
                expander.set_expanded(False)
            elif not fixed:
                expander.set_expanded(True)
            if fixed and not document_options.get_visible():
                document_options.set_expanded(True)
            document_options.set_visible(fixed)
            sync_css(suffixes)
            outer.set_visible(bool(number))
            listing.set_vexpand(not fixed and number > 1)
            outer.set_vexpand(True)
            has_pdf = ".pdf" in suffixes
            margins_row.set_visible(fixed)
            images_row.set_visible(has_pdf)

        def add_sources(sources):
            # Preserve single-book edits when a second book joins the queue.
            if metadata_key is not None and any(s.path not in queue for s in sources):
                if (shared_before_single is not None or cover_path or any(publication().values())
                        or any(entry.get_text() for entry in (title, author, language))):
                    row = store.get_item(0)
                    opts = read_options([row.source])
                    if opts is None:
                        return False
                    replace_row(row, replace(row.source, overrides=opts))
            items = [
                _SourceRow(source)
                for source in sources
                if queue.add(source)
            ]
            if items:
                store.splice(store.get_n_items(), 0, items)
                sync()
            return True

        def scan(paths):
            if self._closing or window.busy or window.folder_scan is not None:
                return False
            token = window.folder_scan = OperationToken()
            issue.set_visible(False)
            panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                            halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            panel.append(Gtk.Spinner(spinning=True))
            panel.append(label(_("Searching…")))
            panel.append(button(_("Cancel"), lambda _: cancel_scan()))
            pages.add_named(panel, "scan")
            pages.set_visible_child(panel)

            def restore():
                window.folder_scan = None
                pages.set_visible_child_name("editor")
                pages.remove(panel)

            def cancel_scan():
                token.cancel()
                restore()

            def finish(future):
                if self._closing or token.cancelled or self._converter_window is not window:
                    return GLib.SOURCE_REMOVE
                restore()
                try:
                    sources, errors = future.result()
                except Exception as error:
                    show_issue(error)
                    return GLib.SOURCE_REMOVE
                if sources and not add_sources(sources):
                    return GLib.SOURCE_REMOVE
                if errors:
                    show_issue(_("Check access to the file or folder and try again.") +
                               " " + ", ".join(p.name for p in errors[:3]))
                elif not sources:
                    show_issue(_("No matching books."))
                return GLib.SOURCE_REMOVE

            future = self.executor.submit(scan_sources, paths, token)
            future.add_done_callback(lambda done: GLib.idle_add(finish, done))
            return True

        def dropped(paths):
            if self._closing or window.busy or window.folder_scan is not None:
                return False
            if any(path.is_dir() for path in paths):
                return scan(paths)
            sources = [ConversionSource(p) for p in paths if source_suffix(p) in NATIVE_SUFFIXES]
            if len(sources) != len(paths):
                show_issue(_("Unsupported files: {files}").format(
                    files=", ".join(p.name for p in paths if source_suffix(p) not in NATIVE_SUFFIXES)))
            return bool(sources) and add_sources(sources)

        if save_book is None:
            window.file_drop_target = file_drop_target(box, dropped)

        def add_books(identifiers):
            if self._closing or self._converter_window is not window or window.busy or window.folder_scan is not None:
                return False
            show_editor()
            records = {book["id"]: book for book in self.library.books}
            sources = [source_from_record(records[key]) for key in identifiers
                       if key in records and source_suffix(records[key]["path"]) in NATIVE_SUFFIXES]
            if not sources:
                return False
            return add_sources(sources)

        def drop_books(_target, payload, _x, _y):
            if payload.editor is not window or not add_books(payload.identifiers):
                return False
            added = set(payload.identifiers)
            for row in self._library_rows():
                check = getattr(row, "conversion_check", None)
                if check is not None and row.book_id in added:
                    check.set_active(False)
            return True

        window.add_books = add_books
        window.book_drop_target = Gtk.DropTarget.new(_LibraryDrag, Gdk.DragAction.COPY)
        window.book_drop_target.connect("drop", drop_books)
        if save_book is None:
            box.add_controller(window.book_drop_target)

        def remove_source(item):
            source = item.get_item()
            if source is not None and queue.remove(source.key):
                store.remove(item.get_position())
                sync()

        def clear_queue():
            nonlocal saved
            if saved is not None:
                try:
                    clear_saved_queue(self.library)
                except OSError as error:
                    show_issue(error)
                    return
                saved = None
                resume.set_visible(False)
                start.set_visible(True)
            queue.clear()
            store.remove_all()
            sync()

        def section(title, icon):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["card", "epub-card"])
            panel = Gtk.Expander()
            header = Gtk.Box(spacing=9, margin_start=5)
            header.append(Gtk.Image(icon_name=icon, css_classes=["accent"], pixel_size=16))
            header.append(label(title, "heading", True))
            panel.set_label_widget(header)
            fields = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12)
            fields.append(Gtk.Separator())
            panel.set_child(fields)
            card.append(panel)
            panel.bind_property("visible", card, "visible", GObject.BindingFlags.SYNC_CREATE)
            content.append(card)
            return panel, fields

        def row(title, widget, parent):
            pair = Gtk.Box(spacing=12)
            caption = label(title, wrap=True)
            caption.set_hexpand(True)
            caption.set_mnemonic_widget(widget)
            widget.set_valign(Gtk.Align.CENTER)
            pair.append(caption)
            pair.append(widget)
            if not isinstance(widget, Gtk.Switch):
                compact.add_setter(pair, "orientation", Gtk.Orientation.VERTICAL)
                compact.add_setter(pair, "spacing", 4)
            parent.append(pair)
            return pair

        document_options, document_fields = section(_("PDF, DjVu and CBZ options"),
                                                    "preferences-system-symbolic")
        document_options.set_visible(False)
        mode = translated_dropdown(
            [_("Automatic"), _("Reflowable text"), _("Image pages")]
        )
        self._fit_preference_dropdown(mode)
        row(_("Page conversion mode"), mode, document_fields)
        mode.set_tooltip_text(
            _(
                "Automatic mode falls back to images on unreadable pages; text mode requires readable text on each page."
            )
        )
        presets = [(900, 75), (1200, 85), (1600, 90), (2000, 95)]
        configs = list(profiles.items.values())
        if saved:
            configs.extend([saved.options, *(s.overrides for s in saved.sources if s.overrides)])
        for config in configs:
            preset = (config.image_width, config.jpeg_quality)
            if preset not in presets:
                presets.append(preset)
        quality = translated_dropdown(
            [f"{width} px / {level}%" for width, level in presets]
        )
        quality.set_selected(1)
        row(_("Image quality"), quality, document_fields)
        target_size = Gtk.SpinButton.new_with_range(0, 32, 1)
        row(_("Image pages · target MiB (0 = automatic)"), target_size, document_fields)
        reflow = Gtk.Switch(active=True)
        row(_("Reflow document text"), reflow, document_fields)
        remove_margins = Gtk.Switch(active=True)
        margins_row = row(
            _("Remove repeated headers and footers"), remove_margins, document_fields
        )
        remove_margins.set_tooltip_text(
            _("Remove only recurring margin labels and page numbers.")
        )
        include_images = Gtk.Switch(active=True)
        images_row = row(
            _("Preserve PDF illustrations"), include_images, document_fields
        )
        include_images.set_tooltip_text(
            _(
                "Extract images and charts. Choose image pages for exact original layout."
            )
        )
        ocr_codes = ("", "auto", "rus", "eng", "deu", "ukr", "rus+eng", "ukr+eng")
        ocr_choice = translated_dropdown(
            [
                _("Disabled"),
                _("Automatic"),
                "Русский",
                "English",
                "Deutsch",
                "Українська",
                "Русский + English",
                "Українська + English",
                _("Other languages…"),
            ]
        )
        self._fit_preference_dropdown(ocr_choice)
        row(_("OCR language (optional)"), ocr_choice, document_fields)
        ocr = Gtk.Entry(placeholder_text="rus+eng")
        ocr.set_width_chars(16)
        custom_ocr = row(_("Tesseract language codes"), ocr, document_fields)
        custom_ocr.set_visible(False)

        def ocr_changed(*_):
            custom_ocr.set_visible(ocr_choice.get_selected() == len(ocr_codes) and mode.get_selected() != 2)
            hint.set_visible(ocr_choice.get_selected() != 0 and mode.get_selected() != 2)

        ocr_choice.connect("notify::selected", ocr_changed)
        hint = label(
            _("OCR requires the selected Tesseract language data.")
            if external_engine("tesseract")
            else _("Tesseract is not installed."),
            "dim-label",
            True,
        )
        hint.set_margin_start(10)
        hint.set_margin_end(10)
        hint.set_visible(False)
        document_fields.append(hint)
        page_range = Gtk.Box(spacing=6)
        first = Gtk.SpinButton.new_with_range(1, 4000, 1)
        last = Gtk.SpinButton.new_with_range(0, 4000, 1)
        page_range.append(first)
        page_range.append(Gtk.Label(label="–"))
        page_range.append(last)
        row(_("Page range (0 = last page)"), page_range, document_fields)
        covers, cover_fields = section(_("Cover design"), "image-x-generic-symbolic")
        cover_style = translated_dropdown([
            _("Automatic"), _("Original only"), _("Midnight"), _("Linen"), _("Garnet"),
        ])
        self._fit_preference_dropdown(cover_style)
        row(_("Style"), cover_style, cover_fields)
        cover_fields.append(label(
            _("Automatic keeps existing covers. Choose a design to replace them. A selected image takes priority."),
            "dim-label", True))
        expander, meta = section(_("Metadata (single book)"), "document-edit-symbolic")
        title = Gtk.Entry()
        author = Gtk.Entry()
        language = Gtk.Entry(placeholder_text="ru / en / de / uk")
        captions = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for text, entry in ((_("Title"), title), (_("Author"), author), (_("Language"), language)):
            entry.set_hexpand(True)
            entry.set_width_chars(8)
            line = row(text, entry, meta)
            field = line.get_first_child()
            field.set_hexpand(False)
            field.set_width_chars(9)
            captions.add_widget(field)

        cover_path = ""

        def set_cover(path):
            nonlocal cover_path
            cover_path = path
            cover_name.set_text(Path(path).name if path else _("Automatic"))
            cover_name.set_tooltip_text(path or None)
            reset_cover.set_sensitive(bool(path))
            cover_style.set_sensitive(not path)

        def choose_cover(_button):
            key = metadata_key

            def selected(paths):
                if key is not None and key == metadata_key:
                    set_cover(paths[0])

            images = Gtk.FileFilter()
            images.set_name("PNG / JPEG")
            for suffix in ("png", "jpg", "jpeg"):
                images.add_suffix(suffix)
            self._choose_local_files(
                window, _("Choose cover…"), _("Open"), images, selected, multiple=False
            )

        cover_row = Gtk.Box(spacing=6)
        cover_row.append(button(_("Choose cover…"), choose_cover))
        cover_name = label("", "dim-label")
        cover_name.set_hexpand(True)
        cover_name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        cover_row.append(cover_name)
        reset_cover = button(
            _("Reset"), lambda _: set_cover(""), compact=True, icon="edit-undo-symbolic"
        )
        cover_row.append(reset_cover)
        set_cover("")
        meta.append(cover_row)

        advanced = Gtk.Expander(label=_("Publication details"))
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8)
        advanced.set_child(details)
        meta.append(advanced)
        details.append(label(_("Leave fields blank to keep available source metadata."), "dim-label", True))
        extra = {}
        for key, caption in (
            ("series", _("Series")), ("volume", _("Volume number")),
            ("publisher", _("Publisher")), ("year", _("Publication year")),
            ("isbn", _("ISBN")), ("genre", _("Genre")),
        ):
            entry = Gtk.Entry(hexpand=True, max_length=512, width_chars=8)
            accessible_label(entry, caption)
            if key == "year":
                entry.set_max_length(4)
                entry.set_input_purpose(Gtk.InputPurpose.DIGITS)
            elif key == "isbn":
                entry.set_placeholder_text("ISBN-10 / ISBN-13")
            extra[key] = entry
            field = row(caption, entry, details).get_first_child()
            field.set_hexpand(False)
            field.set_width_chars(9)
            captions.add_widget(field)
        summary = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=8,
                               right_margin=8, top_margin=6, bottom_margin=6)
        accessible_label(summary, _("Book description"))
        details.append(label(_("Book description")))
        details.append(Gtk.ScrolledWindow(child=summary, min_content_height=100,
                                          hscrollbar_policy=Gtk.PolicyType.NEVER, has_frame=True))

        def publication():
            buffer = summary.get_buffer()
            return dict({key: entry.get_text() for key, entry in extra.items()},
                        description=buffer.get_text(*buffer.get_bounds(), False))

        def restore_publication(values):
            for key, entry in extra.items():
                entry.set_text(values.get(key, ""))
            summary.get_buffer().set_text(values.get("description", ""))
            advanced.set_expanded(any(values.get(key) for key in EMPTY))

        collection_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["card", "epub-card"])
        row(_("Combine into one EPUB"), combine, collection_box)
        collection_title = Gtk.Entry(placeholder_text=_("Collection"), max_length=200)
        accessible_label(collection_title, _("Book title"))
        title_row = row(_("Book title"), collection_title, collection_box)
        combine.bind_property("active", title_row, "visible", GObject.BindingFlags.SYNC_CREATE)
        content.append(collection_box)

        from .converter_volumes import MAX_VOLUMES

        split_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["card", "epub-card"])
        split = Gtk.Switch()
        row(_("Split into volumes"), split, split_box)
        volume_count = Gtk.SpinButton.new_with_range(2, MAX_VOLUMES, 1)
        volume_count.set_value(2)
        count_row = row(_("Number of volumes"), volume_count, split_box)
        split.bind_property("active", count_row, "visible", GObject.BindingFlags.SYNC_CREATE)
        content.append(split_box)

        from .converter_css_ui import TemplateEditor

        css_panel, css_fields = section(_("CSS templates"), "format-text-bold-symbolic")
        css = TemplateEditor(self, css_fields, row)

        def sync_css(suffixes=None):
            if suffixes is None:
                suffixes = {source_suffix(source.path) for source in selected_sources()}
            css_panel.set_visible(bool(suffixes - FIXED_SUFFIXES) or
                                  (mode.get_selected() != 2 and bool(suffixes - {".cbz"})))

        def mode_changed(*_):
            sync_css()
            text_mode = mode.get_selected() != 2
            ocr_changed()
            for field in (reflow, ocr, ocr_choice):
                field.set_sensitive(text_mode)
            target_size.set_sensitive(mode.get_selected() != 1)
            remove_margins.set_sensitive(text_mode and reflow.get_active())
            include_images.set_sensitive(text_mode and reflow.get_active())

        mode.connect("notify::selected", mode_changed)
        reflow.connect("notify::active", mode_changed)
        mode_changed()

        separator = Gtk.Separator()
        box.insert_child_after(separator, controls)
        footer = Gtk.Box(spacing=8)
        footer.set_halign(Gtk.Align.END)
        footer.append(button(_("Cancel"), lambda _: window.close()))
        start = button(_("Apply") if save_book else _("Convert"), lambda _: launch())
        start.add_css_class("suggested-action")
        footer.append(start)
        resume = button(_("Resume"), lambda _: launch())
        resume.add_css_class("suggested-action")
        footer.append(resume)
        resume.set_visible(saved is not None and save_book is None)
        start.set_visible(saved is None or save_book is not None)
        if save_book:
            controls.set_visible(False)
            selected_label.set_visible(False)
            count.set_visible(False)
            def reset_book(_button):
                save_book(None)
                window.close()
            footer.prepend(button(_("Reset"), reset_book))
        box.append(footer)

        def profile_options(*, use_ocr=True):
            width, level = presets[quality.get_selected()]
            return ConversionOptions(
                document_mode=("auto", "text", "images")[min(2, mode.get_selected())],
                image_width=width, jpeg_quality=level,
                target_mib=target_size.get_value_as_int(),
                ocr_language=(ocr_codes[ocr_choice.get_selected()]
                              if ocr_choice.get_selected() < len(ocr_codes)
                              else ocr.get_text().strip()) if use_ocr else "",
                reflow=reflow.get_active(),
                remove_margins=remove_margins.get_active(),
                include_images=include_images.get_active(),
                cover_style=STYLES[cover_style.get_selected()],
                css_template=css.read() if css_panel.get_visible() else "",
            )

        def read_options(chosen):
            from dataclasses import replace
            fixed = any(source_suffix(source.path) in FIXED_SUFFIXES for source in chosen)
            try:
                opts = profile_options(use_ocr=fixed and mode.get_selected() != 2)
                return replace(
                    opts,
                    document_mode=opts.document_mode if fixed else "auto",
                    target_mib=opts.target_mib if fixed and opts.document_mode != "text" else 0,
                    ocr_language=opts.ocr_language if fixed and opts.document_mode != "images" else "",
                    first_page=first.get_value_as_int() if fixed else 1,
                    last_page=(last.get_value_as_int() or None) if fixed else None,
                    title=title.get_text().strip() if len(chosen) == 1 else "",
                    author=author.get_text().strip() if len(chosen) == 1 else "",
                    language=language.get_text().strip() if len(chosen) == 1 else "",
                    cover_path=cover_path if len(chosen) == 1 else "",
                    **(publication() if len(chosen) == 1 else {}),
                )
            except ValueError as error:
                show_issue(error)
                return

        def replace_row(row, source):
            found, position = store.find(row)
            if found:
                queue.update(source)
                store.splice(position, 1, [_SourceRow(source)])

        def edit_book(item):
            from .converter_resume import SavedQueue

            row = item.get_item()
            if row is None or row.key not in queue:
                return
            opts = row.source.overrides or read_options(selected_sources())
            if opts is None:
                return
            source = replace(row.source, overrides=None)
            shell = dialog(window, row.title, "converter")
            shell[0].add_css_class("epub-converter")
            shell[0].busy = False

            def apply(value):
                replace_row(row, replace(source, overrides=value))

            self._open_conversion_queue(None, SavedQueue([source], opts), shell, save_book=apply)

        def edit_contents(item):
            from dataclasses import replace
            from .converter_toc_ui import show_contents_editor

            row = item.get_item()
            if row is None or row.key not in queue:
                return
            chosen = selected_sources()
            opts = read_options(chosen)
            if opts is None:
                return

            def apply(edits):
                replace_row(row, replace(row.source, toc=edits))

            local = source_options(row.source, opts, single=len(chosen) == 1)
            show_contents_editor(self, window, row.source, local, apply)

        def preview(item):
            from .converter_preview_ui import show_preview

            row = item.get_item()
            chosen = selected_sources()
            if row is None or row.key not in queue:
                return
            opts = read_options(chosen)
            if opts is not None:
                local = source_options(row.source, opts, single=len(chosen) == 1)
                show_preview(self, window, row.source, local)

        def launch():
            chosen = selected_sources()
            opts = read_options(chosen) if chosen else None
            if opts is not None:
                if save_book:
                    save_book(opts)
                    window.close()
                    return
                if export_choice.get_active() and folder is None:
                    def selected(path):
                        set_folder(path)
                        launch()
                    self._choose_export_folder(window, _("Export"), selected)
                    return
                if split.get_active() and split_box.get_visible():
                    self.start_epub_conversion(chosen, opts, volumes=volume_count.get_value_as_int(),
                                               folder=folder if export_choice.get_active() else None)
                    return
                if combine.get_active() and collection_box.get_visible():
                    opts = replace(opts, title=collection_title.get_text().strip() or _("Collection"))
                    self.start_epub_conversion(chosen, opts, collection=True,
                                               folder=folder if export_choice.get_active() else None)
                    return
                if export_choice.get_active():
                    self.start_epub_conversion(chosen, opts, folder=folder)
                    return
                if saved and saved.completed:
                    from .converter_batch import ConversionBatch
                    books = {r["id"]: r for r in self.library.books if r["format"] == "EPUB"}
                    imported = [books[key] for key in saved.completed if key in books]
                    self.start_epub_conversion(chosen, opts, previous=ConversionBatch(imported, []))
                else:
                    self.start_epub_conversion(chosen, opts)

        def apply_profile(opts):
            css.restore(opts.css_template)
            mode.set_selected(("auto", "text", "images").index(opts.document_mode))
            quality.set_selected(presets.index((opts.image_width, opts.jpeg_quality)))
            cover_style.set_selected(STYLES.index(opts.cover_style))
            target_size.set_value(opts.target_mib)
            reflow.set_active(opts.reflow)
            remove_margins.set_active(opts.remove_margins)
            include_images.set_active(opts.include_images)
            ocr.set_text("")
            if opts.ocr_language in ocr_codes:
                ocr_choice.set_selected(ocr_codes.index(opts.ocr_language))
            else:
                ocr.set_text(opts.ocr_language)
                ocr_choice.set_selected(len(ocr_codes))

        def restore_fields(opts):
            apply_profile(opts)
            first.set_value(opts.first_page)
            last.set_value(opts.last_page or 0)
            title.set_text(opts.title)
            author.set_text(opts.author)
            language.set_text(opts.language)
            set_cover(opts.cover_path)
            restore_publication(vars(opts))

        # Put book-specific details above visual refinements. Keep the same
        # widgets on resize so edits, focus and selections survive reflow.
        content.reorder_child_after(expander.get_parent(), document_options.get_parent())
        content.reorder_child_after(collection_box, expander.get_parent())
        content.reorder_child_after(split_box, collection_box)
        if not save_book:
            content.prepend(profile_picker(self, window, profiles, profile_options,
                                           apply_profile, saved.options if saved else None))
        apply_profile(saved.options if saved else profiles.items.get(profiles.selected, DEFAULT))
        if saved is not None:
            first.set_value(saved.options.first_page)
            last.set_value(saved.options.last_page or 0)
            add_sources(saved.sources)
            if len(saved.sources) == 1 and saved.sources[0].overrides is None:
                restore_fields(saved.options)
        elif book_id is not None:
            record = self.library.find(book_id)
            if record and source_suffix(record["path"]) in NATIVE_SUFFIXES:
                add_sources([source_from_record(record)])
        sync()
        window.present()
        if not window.get_modal():
            self._set_book_drag_enabled(True)

    def _choose_conversion_books(self, parent, queue, add_sources):
        """Search the library in pages without filling the conversion window."""
        from .app import button, label, margins, translated

        if self._closing:
            return
        # Do not parse paths or build the search index on the GTK thread.
        records = tuple(self.library.books)
        excluded = queue.keys_snapshot()
        token = OperationToken()
        picker = None
        window, box = dialog(parent, _("Choose books"), "workspace")
        search = translated(Gtk.SearchEntry, placeholder_text=_("Title or author"))
        box.append(search)

        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        scroller = Gtk.ScrolledWindow(
            vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=rows,
        )
        box.append(scroller)

        pager = Gtk.Box(spacing=8)
        previous = button(
            "‹",
            lambda _: move(-1),
            tooltip=_("Previous page"),
            compact=True,
            icon="go-previous-symbolic",
        )
        following = button(
            "›",
            lambda _: move(1),
            tooltip=_("Next page"),
            compact=True,
            icon="go-next-symbolic",
        )
        result_count = Gtk.Label(hexpand=True)
        pager.append(previous)
        pager.append(result_count)
        pager.append(following)
        box.append(pager)

        footer = Gtk.Box(spacing=8)
        footer.append(label(_("Selected books:"), "dim-label"))
        selected_count = Gtk.Label(label="0")
        footer.append(selected_count)
        footer.append(Gtk.Box(hexpand=True))
        footer.append(button(_("Cancel"), lambda _: window.close()))
        add = button(_("Add"), lambda _: accept())
        add.add_css_class("suggested-action")
        footer.append(add)
        box.append(footer)

        def sync_selection():
            number = len(picker.selected_sources())
            selected_count.set_text(str(number))
            add.set_sensitive(bool(number))

        def toggle(check, path):
            picker.toggle(path, check.get_active())
            sync_selection()

        def rebuild():
            while (child := rows.get_first_child()) is not None:
                rows.remove(child)
            for source in picker.page():
                check = Gtk.CheckButton(label=source_description(source))
                check.set_active(picker.is_selected(source.path))
                check.set_hexpand(True)
                description = check.get_child()
                if isinstance(description, Gtk.Label):
                    description.set_wrap(True)
                    description.set_max_width_chars(55)
                check.connect("toggled", toggle, source.path)
                rows.append(margins(check, 5))
            if not picker.total:
                rows.append(
                    margins(label(_("No matching books."), "dim-label", True), 16)
                )
            first = picker.offset + 1 if picker.total else 0
            last = min(picker.offset + picker.PAGE_SIZE, picker.total)
            result_count.set_text(f"{first}–{last} / {picker.total}")
            previous.set_sensitive(picker.offset > 0)
            following.set_sensitive(last < picker.total)
            scroller.get_vadjustment().set_value(0)
            sync_selection()

        def move(delta):
            picker.move(delta)
            rebuild()

        def query_changed(*_):
            picker.set_query(search.get_text())
            rebuild()

        def accept():
            chosen = picker.selected_sources()
            window.close()
            if chosen and parent.get_visible() and not self._closing:
                add_sources(chosen)

        def ready(index):
            nonlocal picker
            picker = index
            search.connect("search-changed", query_changed)
            query_changed()

        def failed(error):
            window.close()
            return False  # Let run_task display its normal error dialog.

        for control in (previous, following, add):
            control.set_sensitive(False)
        result_count.set_text(_("Searching…"))
        window.connect("unmap", lambda *_args: token.cancel())
        self.present_owned_dialog(window, source=parent)
        search.grab_focus()
        self.run_task(
            lambda: LibraryPicker(records, excluded, cancel=token), ready, _("Searching…"),
            relevant=window.get_visible, on_error=failed, on_stale=lambda: window.close() if window.get_visible() else None,
            token=token,
        )

    def _choose_conversion_files(self, parent, add_sources):
        file_filter = Gtk.FileFilter()
        file_filter.set_name(_("EPUB conversion"))
        for suffix in sorted(NATIVE_SUFFIXES):
            file_filter.add_pattern("*" + suffix)
            file_filter.add_pattern("*" + suffix.upper())
        self._choose_local_files(
            parent, _("Add files…"), _("Add"), file_filter,
            lambda paths: add_sources([ConversionSource(Path(path)) for path in paths]),
            multiple=True,
        )

    def _choose_local_files(self, parent, title, accept, file_filter, callback, *, multiple):
        from .app import translated

        if self._closing or self._native_chooser is not None:
            return
        chooser = translated(
            Gtk.FileChooserNative,
            title=title,
            transient_for=parent,
            modal=True,
            action=Gtk.FileChooserAction.OPEN,
            accept_label=accept,
            cancel_label=_("Cancel"),
        )
        self._native_chooser = chooser
        chooser.set_select_multiple(multiple)
        chooser.add_filter(file_filter)

        def selected(widget, response):
            chosen = []
            if (
                response == Gtk.ResponseType.ACCEPT
                and not self._closing
                and parent.get_visible()
            ):
                files = widget.get_files()
                for index in range(files.get_n_items()):
                    path = files.get_item(index).get_path()
                    if path:
                        chosen.append(path)
            self._native_chooser = None
            widget.destroy()
            if chosen:
                callback(chosen)

        chooser.connect("response", selected)
        chooser.show()

    def start_epub_conversion(self, sources, options, *, previous=None, folder=None, collection=False, volumes=None):
        from .app import button, label
        from .shelf_ui import column

        window = getattr(self, "_converter_window", None)
        if window is None:
            self._open_conversion_queue(None)
            window = self._converter_window
        if window.busy:
            window.present()
            return self._converter_job
        window.busy = True
        window.set_title(_("Convert to EPUB"))
        self._set_book_drag_enabled(False)
        pages = window.pages
        previous_page = pages.get_child_by_name("job")
        box = column()
        pages.add_named(box, "next")
        pages.set_visible_child(box)
        if previous_page is not None:
            pages.remove(previous_page)
        pages.get_page(box).set_name("job")
        current = label("", "heading", True)
        current.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        current.set_lines(2)
        current.set_ellipsize(Pango.EllipsizeMode.END)
        window.job_status = current
        box.append(current)
        progress = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.START,
                           css_classes=["card", "epub-card"])
        box.append(progress)

        progress.bar_first = True
        jacket = Gtk.Picture(can_shrink=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        jacket.set_size_request(80, 96)
        jacket.set_content_fit(Gtk.ContentFit.CONTAIN)
        placeholder = Gtk.Image(icon_name="accessories-dictionary-symbolic", pixel_size=64,
                                css_classes=["dim-label"])
        covers = Gtk.Stack(vexpand=True, vhomogeneous=False)
        covers.add_child(placeholder)
        covers.add_child(jacket)
        box.append(covers)
        active = -1

        def show_cover(index, width, height, pixels):
            if window.busy and pages.get_child_by_name("job") is box and index >= active:
                update_name(index, None)
                jacket.set_paintable(Gdk.MemoryTexture.new(
                    width, height, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(pixels), width * 4
                ))
                covers.set_visible_child(jacket)

        def update_name(done, total):
            nonlocal active
            index = min(int(done or 0), len(sources) - 1 + int(collection)) if len(sources) > 1 else 0
            if index <= active:
                return
            active = index
            jacket.set_paintable(None)
            covers.set_visible_child(placeholder)
            if collection and index == len(sources):
                current.set_text(options.title)
                current.set_tooltip_text(options.title)
                return
            source = sources[index]
            name = getattr(source, "title", "") or getattr(getattr(source, "path", None), "name", "")
            current.set_text(name)
            current.set_tooltip_text(name)

        progress.progress_changed = update_name
        update_name(0, None)
        hint = label(_("Closing this window during conversion minimizes it. Use Stop to cancel."), "dim-label", True)
        box.append(hint)
        window.running_hint = hint

        def finish_page(summary):
            window.busy = False
            token.on_cover = None
            covers.set_visible(False)
            jacket.set_paintable(None)
            progress.set_visible(False)
            hint.set_visible(False)
            current.set_text(summary)
            current.set_tooltip_text(None)

        def navigation():
            actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            actions.append(button(_("Back to settings"), lambda _: window.show_editor()))
            actions.append(button(_("Close"), lambda _: window.close()))
            box.append(actions)

        def failed(error):
            if folder is None:
                self.refresh_library()
            finish_page(_("Convert to EPUB"))
            detail = label(str(error), "error", True)
            detail.set_selectable(True)
            detail.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            box.append(Gtk.ScrolledWindow(child=detail, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
            navigation()
            return True

        def cancelled():
            if folder is None:
                self.refresh_library()
            finish_page(_("Action cancelled: {action}. Changes already made are preserved.").format(action=title))
            try:
                remaining = load_saved_queue(self.library)
            except (OSError, ValueError) as error:
                box.append(label(str(error), "error", True))
                remaining = None
            if remaining is not None:
                def restore(_button):
                    self._open_conversion_queue(None, remaining, shell=(window, column()))
                box.append(button(_("Restore"), restore))
                box.append(button(_("Close"), lambda _: window.close()))
            else:
                navigation()

        if getattr(self, "_converter_executor", None) is None:
            self._converter_executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="epub-converter"
            )
        token = BatchToken() if len(sources) > 1 else OperationToken()
        token.on_cover = lambda *args: GLib.idle_add(show_cover, *args)
        title = _("Convert to EPUB")

        def done(result):
            if previous is not None:
                result = result.with_previous(previous)
            if folder is None:
                self.refresh_library()
                summary = _("Converted books: {count}").format(
                    count=len(result.imported) - result.duplicates
                )
            else:
                summary = _("EPUB files saved: {count}").format(count=len(result.exported))
            if result.duplicates:
                summary += " · " + _("Already in library: {count}").format(
                    count=result.duplicates
                )
            window.set_title(_("Conversion results"))
            finish_page(summary)
            if result.imported or result.exported or result.failures or result.warnings:
                scroller = Gtk.ScrolledWindow(
                    vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER
                )
                rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                def open_result(_button, book_id):
                    self.present()
                    self.open_library_book(book_id)

                from .converter_report import report_text
                reports = {}
                for key, name, data in result.reports:
                    if detail := report_text(data):
                        reports.setdefault(key, []).append((name, detail))
                for path in result.exported:
                    description = label(str(path), wrap=True)
                    description.set_selectable(True)
                    description.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                    rows.append(description)
                    for _name, detail in reports.get(str(path), ()):
                        info = label(detail, wrap=True)
                        info.set_selectable(True)
                        rows.append(info)
                # Different inputs may resolve to the same library copy.
                for record in {book["id"]: book for book in result.imported}.values():
                    row = Gtk.Box(spacing=8)
                    description = label(source_description(source_from_record(record)), wrap=True)
                    description.set_hexpand(True)
                    row.append(description)
                    launch = Gtk.Button(label=_("Open"), valign=Gtk.Align.CENTER)
                    launch.connect("clicked", open_result, record["id"])
                    row.append(launch)
                    rows.append(row)
                    details = reports.get(record["id"], ())
                    for name, detail in details:
                        info = label((name + "\n" if len(details) > 1 else "") + detail, wrap=True)
                        info.set_selectable(True)
                        rows.append(info)

                for name, error in result.failures:
                    rows.append(label(name, "heading", True))
                    rows.append(label(error, "error", True))
                for name, warning in result.warnings:
                    rows.append(label(name, "heading", True))
                    rows.append(label(warning, "warning", True))
                scroller.set_child(rows)
                box.append(scroller)
                if result.failed_sources:
                    def retry(_button):
                        from dataclasses import replace
                        local = options
                        if len(sources) > 1 and options is not None:
                            local = replace(options, title="", author="", cover_path="", **EMPTY)
                        self.start_epub_conversion(result.failed_sources, local, previous=result, folder=folder)
                    box.append(button(_("Retry failed books"), retry))
                if result.imported:
                    box.append(button(_("Save to…"),
                                      lambda btn: self.choose_batch_export(window, result.imported, btn)))
            navigation()

        def convert():
            if volumes is not None:
                from .converter_volumes import convert_volumes

                return convert_volumes(self.library, sources[0], options, volumes, cancel=token, folder=folder)
            if collection:
                from .converter_collection import convert_collection

                return convert_collection(self.library, sources, options, cancel=token, folder=folder)
            return convert_into_library(
                self.library, sources, options, cancel=token, folder=folder,
                completed=[r["id"] for r in previous.imported] if previous else (),
            )

        future = self.run_task(
            convert,
            done,
            title,
            token=token,
            task_box=progress,
            on_stale=cancelled,
            on_error=failed,
            executor=self._converter_executor,
        )
        self._converter_job = future
        return future

    def choose_epub_export(self, book_id):
        """Export the existing managed EPUB without changing its record."""
        import re

        from .app import translated
        from .converter_batch import export_epub

        record = self.library.find(book_id)
        if not record or self._closing or self._native_chooser is not None:
            return
        title = _("Save EPUB copy…")
        self._dismiss_dialog_popovers(self)
        chooser = translated(
            Gtk.FileChooserNative,
            title=title,
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.SAVE,
            accept_label=_("Save"),
            cancel_label=_("Cancel"),
        )
        self._native_chooser = chooser
        safe = re.sub(r"[\x00-\x1f/\\]", "_", record["title"]).strip()[:100] or "book"
        chooser.set_current_name(safe + ".epub")

        def selected(widget, response):
            file = widget.get_file() if response == Gtk.ResponseType.ACCEPT else None
            self._native_chooser = None
            widget.destroy()
            if file is None or self._closing:
                return
            path = file.get_path()
            if not path:
                return
            destination = Path(path)
            if destination.suffix.casefold() != ".epub":
                destination = destination.with_name(destination.name + ".epub")
            token = OperationToken()
            self.run_task(
                lambda: export_epub(Path(record["path"]), destination, cancel=token),
                lambda _: self.set_status(_("EPUB copy saved.")),
                title,
                token=token,
            )

        chooser.connect("response", selected)
        chooser.show()

    def _choose_export_folder(self, parent, title, callback, *, accept=None):
        from .app import translated

        if self._closing or self._native_chooser is not None:
            return
        chooser = translated(Gtk.FileChooserNative, title=title, transient_for=parent,
                             modal=True, action=Gtk.FileChooserAction.SELECT_FOLDER,
                             accept_label=accept or _("Export"), cancel_label=_("Cancel"))
        self._native_chooser = chooser

        def selected(widget, response):
            file = widget.get_file() if response == Gtk.ResponseType.ACCEPT else None
            self._native_chooser = None
            widget.destroy()
            if file is None or self._closing or not parent.get_visible():
                return
            folder = file.get_path()
            if not folder:
                parent.show_issue(_("Choose a local folder."))
                return
            callback(Path(folder))

        chooser.connect("response", selected)
        chooser.show()

    def choose_batch_export(self, parent, records, control):
        from .converter_batch import export_batch
        from .app import label

        title = _("Save to…")
        page = control.get_parent()

        def export(folder):
            parent.busy = True
            results = []
            child = page.get_first_child()
            while child is not None:
                if child.get_visible():
                    child.set_sensitive(False)
                    results.append(child)
                child = child.get_next_sibling()
            host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            page.prepend(host)

            def finish(message):
                parent.busy = False
                parent.running_hint.set_visible(False)
                page.remove(host)
                for child in results:
                    child.set_sensitive(True)
                parent.job_status.set_text(str(message))
                return True

            def done(result):
                saved, failures = result
                finish(_("EPUB files saved: {count}").format(count=len(saved)))
                if failures:
                    for child in results:
                        if isinstance(child, Gtk.ScrolledWindow):
                            rows = child.get_child()
                            if isinstance(rows, Gtk.Viewport):
                                rows = rows.get_child()
                            for name, error in failures:
                                rows.append(label(f"{name} — {error}", "error", True))

            self._converter_job = self.run_task(
                lambda: export_batch(records, folder, cancel=token), done, title,
                token=token, task_box=host, on_error=finish,
                on_stale=lambda: finish(_("Action cancelled: {action}. Changes already made are preserved.").format(action=title)),
                executor=self._converter_executor,
            )

        token = OperationToken()
        self._choose_export_folder(parent, title, export)
