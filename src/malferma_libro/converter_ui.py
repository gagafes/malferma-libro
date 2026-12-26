"""Library EPUB conversion: a compact, cancellable batch editor."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gi.repository import Gio, GObject, Gtk

from .converter_batch import ConversionSource, convert_into_library
from .converter_selection import (
    ConversionQueue,
    LibraryPicker,
    source_description,
    source_from_record,
    source_key,
)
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


class _SourceRow(GObject.Object):
    def __init__(self, key, description):
        super().__init__()
        self.key = key
        self.description = description


class ConverterMixin:
    def show_epub_converter(self, *_args, book_id=None):
        from .app import button, label, margins, translated, translated_dropdown

        if self._closing:
            return
        job = getattr(self, "_converter_job", None)
        if job is not None and not job.done():
            self.set_status(_("Conversion is already running."))
            return
        existing = getattr(self, "_converter_window", None)
        if existing is not None and existing.get_visible():
            existing.present()
            return
        window, box = dialog(self, _("Convert to EPUB"), "editor")
        self._converter_window = window
        window.connect(
            "close-request",
            lambda *_: setattr(self, "_converter_window", None) or False,
        )
        box.set_spacing(8)
        outer = Gtk.ScrolledWindow(
            vexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True,
        )
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        outer.set_child(content)

        intro = label(
            _("Converted EPUBs are added to My books. Originals are kept."),
            "dim-label",
            True,
        )
        box.append(intro)
        queue = ConversionQueue()
        store = Gio.ListStore(item_type=_SourceRow)

        # The converter shows only jobs explicitly added by the user. Browsing
        # and searching the entire library is a separate, bounded dialog.
        controls = Gtk.Box(spacing=8)
        controls.append(
            button(
                _("Add from library…"),
                lambda _: self._choose_conversion_books(window, queue, add_sources),
            )
        )
        controls.append(
            button(
                _("Add files…"),
                lambda _: self._choose_conversion_files(window, add_sources),
            )
        )
        clear = button(
            _("Clear queue"),
            lambda _: clear_queue(),
            compact=True,
            icon="edit-clear-all-symbolic",
        )
        controls.append(clear)
        box.append(controls)

        factory = Gtk.SignalListItemFactory()

        def setup(_factory, item):
            row = margins(Gtk.Box(spacing=8), 6)
            description = label("", wrap=True)
            description.set_hexpand(True)
            description.set_max_width_chars(55)
            row.append(description)
            remove = button(
                _("Remove from queue"),
                lambda _: remove_source(item),
                compact=True,
                icon="list-remove-symbolic",
            )
            row.append(remove)
            item.set_child(row)

        def bind_item(_factory, item):
            item.get_child().get_first_child().set_text(item.get_item().description)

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
        empty = margins(
            label(_("The queue is empty. Add books or files."), "dim-label", True), 16
        )
        empty.set_halign(Gtk.Align.CENTER)
        empty.set_valign(Gtk.Align.CENTER)
        empty.set_vexpand(True)
        box.append(empty)
        box.append(listing)
        box.append(outer)

        def selected_sources():
            return queue.sources()

        metadata_key = None

        def sync(*_):
            nonlocal metadata_key
            chosen = selected_sources()
            number = len(chosen)
            count.set_text(str(number))
            start.set_sensitive(bool(number))
            clear.set_sensitive(bool(number))
            empty.set_visible(not number)
            listing.set_visible(bool(number))
            listing.set_min_content_height(44 if number == 1 else 88)
            listing.set_max_content_height(88 if number == 1 else 185)
            expander.set_visible(number == 1)
            key = source_key(chosen[0].path) if number == 1 else None
            if key != metadata_key:
                # A title/author override belongs to exactly one chosen book.
                # Never carry unsaved overrides over to a different source.
                for field in (title, author, language):
                    field.set_text("")
                metadata_key = key
            if number != 1:
                expander.set_expanded(False)
            fixed = any(
                source_suffix(source.path) in FIXED_SUFFIXES for source in chosen
            )
            if fixed and not document_options.get_visible():
                document_options.set_expanded(True)
            document_options.set_visible(fixed)
            outer.set_visible(fixed or number == 1)
            listing.set_vexpand(not fixed and number > 0)
            outer.set_vexpand(fixed)
            has_pdf = any(source_suffix(source.path) == ".pdf" for source in chosen)
            margins_row.set_visible(has_pdf)
            images_row.set_visible(has_pdf)

        def add_sources(sources):
            items = [
                _SourceRow(source_key(source.path), source_description(source))
                for source in sources
                if queue.add(source)
            ]
            if items:
                store.splice(store.get_n_items(), 0, items)
                sync()

        def remove_source(item):
            source = item.get_item()
            if source is not None and queue.remove(source.key):
                store.remove(item.get_position())
                sync()

        def clear_queue():
            queue.clear()
            store.remove_all()
            sync()

        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        options.add_css_class("card")
        options.set_margin_bottom(4)
        content.append(options)

        def row(title, widget, parent=options):
            pair = margins(Gtk.Box(spacing=12), 6)
            pair.set_margin_top(1)
            pair.set_margin_bottom(1)
            caption = label(title, wrap=True)
            caption.set_hexpand(True)
            widget.set_valign(Gtk.Align.CENTER)
            pair.append(caption)
            pair.append(widget)
            parent.append(pair)
            return pair

        document_options = translated(
            Gtk.Expander, label=_("PDF, DjVu and CBZ options"), visible=False
        )
        options.append(document_options)
        document_fields = margins(
            Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), 3
        )
        document_options.set_child(document_fields)
        mode = translated_dropdown(
            [_("Automatic"), _("Reflowable text"), _("Image pages")]
        )
        row(_("Page conversion mode"), mode, document_fields)
        mode.set_tooltip_text(
            _(
                "Automatic mode falls back to images on unreadable pages; text mode requires readable text on each page."
            )
        )
        quality = translated_dropdown(
            ["900 px / 75%", "1200 px / 85%", "1600 px / 90%", "2000 px / 95%"]
        )
        quality.set_selected(1)
        row(_("Image quality"), quality, document_fields)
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
        ocr_codes = ("", "rus", "eng", "deu", "ukr", "rus+eng", "ukr+eng")
        ocr_choice = translated_dropdown(
            [
                _("Disabled"),
                "Русский",
                "English",
                "Deutsch",
                "Українська",
                "Русский + English",
                "Українська + English",
                _("Other languages…"),
            ]
        )
        row(_("OCR language (optional)"), ocr_choice, document_fields)
        ocr = Gtk.Entry(placeholder_text="rus+eng")
        ocr.set_width_chars(16)
        custom_ocr = row(_("Tesseract language codes"), ocr, document_fields)
        custom_ocr.set_visible(False)

        def ocr_changed(*_):
            custom_ocr.set_visible(ocr_choice.get_selected() == len(ocr_codes))
            hint.set_visible(ocr_choice.get_selected() != 0)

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
        expander = translated(Gtk.Expander, label=_("Metadata (single book)"))
        options.append(expander)
        meta = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), 8)
        expander.set_child(meta)
        title = translated(Gtk.Entry, placeholder_text=_("Title"))
        author = translated(Gtk.Entry, placeholder_text=_("Author"))
        language = Gtk.Entry(placeholder_text="ru / en / de / uk")
        for entry in (title, author, language):
            meta.append(entry)

        def mode_changed(*_):
            text_mode = mode.get_selected() != 2
            for field in (reflow, ocr, ocr_choice):
                field.set_sensitive(text_mode)
            remove_margins.set_sensitive(text_mode and reflow.get_active())
            include_images.set_sensitive(text_mode and reflow.get_active())

        mode.connect("notify::selected", mode_changed)
        reflow.connect("notify::active", mode_changed)
        mode_changed()

        footer = Gtk.Box(spacing=8)
        footer.append(label(_("Selected books:"), "dim-label"))
        count = Gtk.Label(label="0")
        footer.append(count)
        spacer = Gtk.Box(hexpand=True)
        footer.append(spacer)
        footer.append(button(_("Cancel"), lambda _: window.close()))
        start = button(_("Convert"), lambda _: launch())
        start.add_css_class("suggested-action")
        footer.append(start)
        box.append(footer)

        def launch():
            chosen = selected_sources()
            if not chosen:
                return
            widths = (900, 1200, 1600, 2000)
            qualities = (75, 85, 90, 95)
            index = min(3, quality.get_selected())
            try:
                opts = ConversionOptions(
                    document_mode=("auto", "text", "images")[
                        min(2, mode.get_selected())
                    ],
                    image_width=widths[index],
                    jpeg_quality=qualities[index],
                    ocr_language=(
                        ocr_codes[ocr_choice.get_selected()]
                        if ocr_choice.get_selected() < len(ocr_codes)
                        else ocr.get_text().strip()
                    )
                    if mode.get_selected() != 2
                    else "",
                    reflow=reflow.get_active(),
                    remove_margins=remove_margins.get_active(),
                    include_images=include_images.get_active(),
                    first_page=first.get_value_as_int(),
                    last_page=last.get_value_as_int() or None,
                    title=title.get_text().strip() if len(chosen) == 1 else "",
                    author=author.get_text().strip() if len(chosen) == 1 else "",
                    language=language.get_text().strip() if len(chosen) == 1 else "",
                )
            except ValueError as error:
                self.show_error(_("Convert to EPUB"), error)
                return
            window.close()
            self.start_epub_conversion(chosen, opts)

        if book_id is not None:
            record = self.library.find(book_id)
            if record and source_suffix(record["path"]) in NATIVE_SUFFIXES:
                add_sources([source_from_record(record)])
        sync()
        self.present_owned_dialog(window)

    def _choose_conversion_books(self, parent, queue, add_sources):
        """Search the library in pages without filling the conversion window."""
        from .app import button, label, margins, translated

        if self._closing:
            return
        picker = LibraryPicker(self.library.books, queue)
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

        search.connect("search-changed", query_changed)
        rebuild()
        self.present_owned_dialog(window, source=parent)
        search.grab_focus()

    def _choose_conversion_files(self, parent, add_sources):
        from .app import translated

        if self._closing or self._native_chooser is not None:
            return
        chooser = translated(
            Gtk.FileChooserNative,
            title=_("Add files…"),
            transient_for=parent,
            modal=True,
            action=Gtk.FileChooserAction.OPEN,
            accept_label=_("Add"),
            cancel_label=_("Cancel"),
        )
        self._native_chooser = chooser
        chooser.set_select_multiple(True)
        file_filter = Gtk.FileFilter()
        file_filter.set_name(_("EPUB conversion"))
        for suffix in sorted(NATIVE_SUFFIXES):
            file_filter.add_pattern("*" + suffix)
            file_filter.add_pattern("*" + suffix.upper())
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
                        chosen.append(ConversionSource(Path(path)))
            self._native_chooser = None
            widget.destroy()
            if chosen:
                add_sources(chosen)

        chooser.connect("response", selected)
        chooser.show()

    def start_epub_conversion(self, sources, options):
        existing = getattr(self, "_converter_job", None)
        if existing is not None and not existing.done():
            self.set_status(_("Conversion is already running."))
            return existing
        if getattr(self, "_converter_executor", None) is None:
            self._converter_executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="epub-converter"
            )
        token = OperationToken()
        title = _("Convert to EPUB")

        def done(result):
            self.refresh_library()
            summary = _("Converted books: {count}").format(
                count=len(result.imported) - result.duplicates
            )
            if result.duplicates:
                summary += " · " + _("Already in library: {count}").format(
                    count=result.duplicates
                )
            self.set_status(summary)
            if result.imported or result.failures or result.warnings:
                from .app import button, label

                window, box = dialog(self, _("Conversion results"), "editor")
                box.append(
                    label(
                        summary,
                        "heading",
                    )
                )
                scroller = Gtk.ScrolledWindow(
                    vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER
                )
                rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
                def open_result(_button, book_id):
                    window.close()
                    self.open_library_book(book_id)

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

                for name, error in result.failures:
                    rows.append(label(name, "heading", True))
                    rows.append(label(error, "error", True))
                for name, warning in result.warnings:
                    rows.append(label(name, "heading", True))
                    rows.append(label(warning, "warning", True))
                scroller.set_child(rows)
                box.append(scroller)
                close = button(_("Close"), lambda _: window.close())
                close.set_halign(Gtk.Align.END)
                box.append(close)
                self.present_owned_dialog(window)

        future = self.run_task(
            lambda: convert_into_library(self.library, sources, options, cancel=token),
            done,
            title,
            token=token,
            on_stale=self.refresh_library,
            on_cancel=self.refresh_library,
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
