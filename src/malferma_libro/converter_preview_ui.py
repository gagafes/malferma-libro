"""Read-only comparison of original pages and a reopened sample EPUB."""

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from .converter_preview import SAMPLE_PAGES, preview_markup, preview_sample
from .converter_preview_index import PreviewSession
from .converter_report import report_text
from .live_i18n import localized as _
from .shelf_ui import column, dialog
from .tasks import OperationToken


def show_preview(owner, parent, source, options):
    from .app import accessible_label, button, label

    title = _("EPUB preview")
    window, box = dialog(parent, title, "preview")
    language = owner.library.settings.get("interface_language", "en")
    current = options.first_page
    limit = options.last_page
    active = None
    session = None
    destinations = []
    issues = []

    name = label(source.title or source.path.name, "heading")
    name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    name.set_xalign(0.5)
    name.set_single_line_mode(True)
    name.set_tooltip_text(source.title or source.path.name)
    toolbar = Gtk.Box(spacing=6)
    name.set_hexpand(True)
    toolbar.append(name)
    check = button(_("Check whole book"), lambda _: check_book(), icon="emblem-ok-symbolic")
    toolbar.append(check)
    box.append(toolbar)

    def selector(caption, callback):
        widget = Gtk.DropDown(enable_search=True, hexpand=True, visible=False)
        accessible_label(widget, caption)
        owner._fit_preference_dropdown(widget)

        def selected(control, _param):
            index = control.get_selected()
            if index not in (0, Gtk.INVALID_LIST_POSITION) and active is None:
                control.set_selected(0)
                epub_tab.set_active(True)
                callback(index - 1)

        widget.connect("notify::selected", selected)
        toolbar.append(widget)
        return widget

    def go_to_chapter(index):
        _title, page, chapter, offset = destinations[index]
        load(page, target=(chapter, offset))

    chapters = selector(_("Chapters"), go_to_chapter)
    review = selector(_("Pages to review"), lambda i: load(issues[i]))

    bar = Gtk.Box(spacing=6)
    previous = button(
        "‹",
        lambda _: load(max(options.first_page, current - SAMPLE_PAGES)),
        tooltip=_("Previous page"),
        compact=True,
        icon="go-previous-symbolic",
    )
    following = button(
        "›",
        lambda _: load(current + SAMPLE_PAGES),
        tooltip=_("Next page"),
        compact=True,
        icon="go-next-symbolic",
    )
    number = Gtk.SpinButton.new_with_range(current, max(current, limit or 4000), 1)
    number.set_numeric(True)
    accessible_label(number, _("Go to page"))
    jump = button(
        _("Go to page"),
        lambda _: load(number.get_value_as_int()),
        compact=True,
        icon="go-jump-symbolic",
    )
    spinner = Gtk.Spinner()
    status = label("")
    status.set_ellipsize(Pango.EllipsizeMode.END)
    status.set_single_line_mode(True)
    status.set_hexpand(True)
    status.set_xalign(0.5)
    for widget in (previous, following, spinner, status, number, jump):
        bar.append(widget)
    box.append(bar)

    # Both samples stay alive across resizes. Switching panes never re-runs
    # the converter or rebuilds either text view.
    tabs = Gtk.Box(homogeneous=True, css_classes=["linked"], visible=False)
    source_tab = Gtk.ToggleButton(label=_("Original"))
    epub_tab = Gtk.ToggleButton(label="EPUB", active=True)
    source_tab.set_group(epub_tab)
    tabs.append(source_tab)
    tabs.append(epub_tab)
    # Keep the tabs inside the breakpoint so their size is measured
    # after the layout changes and before the pages are allocated.
    comparison = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    comparison.append(tabs)
    pages = Gtk.Box(spacing=12, homogeneous=True, vexpand=True)
    comparison.append(pages)
    layout = Adw.BreakpointBin(child=comparison, vexpand=True, width_request=270, height_request=110)
    compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640px or max-width: 640sp"))
    compact.add_setter(tabs, "visible", True)
    layout.add_breakpoint(compact)
    box.append(layout)

    def pane(heading):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        header = label(heading, "heading")
        header.set_xalign(0.5)
        card.append(header)
        scroll = Gtk.ScrolledWindow(
            vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, css_classes=["card"]
        )
        card.append(scroll)
        pages.append(card)
        compact.add_setter(header, "visible", False)
        return card, scroll

    source_card, original = pane(_("Original"))
    epub_card, converted = pane("EPUB")

    def fit_panes(*_):
        narrow = tabs.get_visible()
        source_card.set_visible(not narrow or not epub_tab.get_active())
        epub_card.set_visible(not narrow or epub_tab.get_active())
        if not epub_card.get_visible():
            note.set_visible(False)

    tabs.connect("notify::visible", fit_panes)
    epub_tab.connect("toggled", fit_panes)
    note = Gtk.Box(spacing=6, visible=False)
    note_text = label("", wrap=True)
    note_text.set_selectable(True)
    note.append(
        Gtk.ScrolledWindow(
            child=note_text,
            hexpand=True,
            max_content_height=120,
            propagate_natural_height=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
        )
    )
    note.append(
        button(
            _("Close"),
            lambda _: note.set_visible(False),
            compact=True,
            icon="window-close-symbolic",
        )
    )
    box.append(note)
    warning = label("", "warning", True)
    warning.set_visible(False)
    warnings = Gtk.ScrolledWindow(child=warning, visible=False, max_content_height=70,
                                  propagate_natural_height=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    box.append(warnings)
    footer = Gtk.Box(spacing=8)
    hint = label(
        _("The sample may differ from the full book. Nothing is added to the library."),
        "dim-label",
        True,
    )
    hint.set_hexpand(True)
    footer.append(hint)
    footer.append(button(_("Back"), lambda _: window.close()))
    box.append(footer)

    def open_note(_widget, target, notes):
        for i, (_start, _end, body) in enumerate(notes):
            if target == f"note-{i}":
                note_text.set_text(body)
                note.set_visible(True)
                break
        return True

    def check_book():
        nonlocal session
        session = PreviewSession()
        load(options.first_page, checking=True)

    def show(result):
        nonlocal limit
        limit = result["limit"]
        if session is not None and check.get_visible():
            destinations[:] = result["contents"]
            issues[:] = result["issues"]
            name.set_visible(False)
            check.set_visible(False)
            chapters.set_model(Gtk.StringList.new([
                _("Chapters"), *(f"{i} · {row[0]}" for i, row in enumerate(destinations, 1))
            ]))
            chapters.set_visible(bool(destinations))
            review.set_model(Gtk.StringList.new([
                _("Pages to review") + f" ({len(issues)})",
                *(_("Page {number}").format(number=n) for n in issues)
            ]))
            review.set_sensitive(bool(issues))
            review.set_visible(True)
            hint.set_text(_("Full preview · Temporary EPUB"))
            hint.set_tooltip_text(source.title or source.path.name)

        number.set_range(options.first_page, limit)
        status.set_text(
            _("Pages {first}–{last} of {pages}").format(
                first=current, last=result["last"], pages=limit
            )
        )

        def picture(key):
            w, h, data = result["rasters"][key]
            texture = Gdk.MemoryTexture.new(
                w, h, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(data), 4 * w
            )
            return Gtk.Picture(paintable=texture, can_shrink=True)

        left, right = column(), column()
        if result.get("cover") is not None:
            jacket = picture(result["cover"])
            jacket.set_halign(Gtk.Align.CENTER)
            right.append(jacket)
        for page in result["original"]:
            if "text" in page:
                cursor = 0
                for pos, key in page.get("images", ()):
                    if pos > cursor:
                        left.append(label(page["text"][cursor:pos], wrap=True))
                    left.append(picture(key))
                    cursor = pos
                if cursor < len(page["text"]):
                    left.append(label(page["text"][cursor:], wrap=True))
            else:
                page_label = label(_("Page {number}").format(number=page["number"]), "dim-label")
                if page["number"] in issues:
                    page_label.add_css_class("warning")
                    page_label.set_text("⚠ " + page_label.get_text())
                left.append(page_label)
                if page["image"] is not None:
                    left.append(picture(page["image"]))
        for index, chapter in enumerate(result["chapters"]):
            if index:
                right.append(Gtk.Separator())
            start = 0
            for end, key in [*chapter["images"], (len(chapter["text"]), None)]:
                markup = preview_markup(chapter, start, end)
                if markup:
                    paragraph = label("", wrap=True)
                    paragraph.set_selectable(True)
                    paragraph.connect("activate-link", open_note, chapter["notes"])
                    paragraph.set_markup(markup)
                    right.append(paragraph)
                if key is not None:
                    right.append(picture(key))
                start = end
        for scroller, content in ((original, left), (converted, right)):
            scroller.set_child(content)
            scroller.get_vadjustment().set_value(0)
        messages = list(result["warnings"])
        if session is not None:
            if current in issues:
                messages.insert(0, "⚠ " + _("Page {number}").format(number=current))
            messages.append(report_text(result["quality"]))
            warnings.get_vadjustment().set_value(0)
        if result["truncated"]:
            messages.append(_("Some content is omitted from this preview."))
        if result["warnings"] or result["truncated"] or current in issues:
            warning.add_css_class("warning")
        else:
            warning.remove_css_class("warning")
        warning.set_text("\n".join(messages))
        warning.set_visible(bool(messages))
        warnings.set_visible(bool(messages))
        ready()

    def ready():
        nonlocal active
        active = None
        status.set_tooltip_text(status.get_text())
        spinner.stop()
        spinner.set_visible(False)
        previous.set_sensitive(current > options.first_page)
        following.set_sensitive(limit is None or current + SAMPLE_PAGES <= limit)
        jump.set_sensitive(True)
        number.set_sensitive(True)
        toolbar.set_sensitive(True)

    def failed(error):
        nonlocal session
        if check.get_visible() and session is not None:
            session.close()
            session = None
        ready()
        status.set_text(_("EPUB preview"))
        warning.add_css_class("warning")
        warning.set_text(str(error))
        warning.set_visible(True)
        warnings.set_visible(True)
        return True

    def load(start, *, target=None, checking=False):
        nonlocal active, current
        current = start
        number.set_value(start)
        for widget in (toolbar, previous, following, jump, number):
            widget.set_sensitive(False)
        spinner.set_visible(True)
        spinner.start()
        status.set_text(_("Preparing contents…") if checking else _("Loading page {page}…").format(page=start))
        status.set_tooltip_text(status.get_text())
        warning.set_visible(False)
        warnings.set_visible(False)
        note.set_visible(False)
        original.set_child(None)
        converted.set_child(None)
        active = token = OperationToken()
        cache = session
        owner.run_task(
            lambda: preview_sample(source, options, start, token, language, session=cache, target=target),
            show,
            title,
            token=token, task_box=box,
            relevant=lambda: window.get_visible() and active is token,
            on_error=failed,
            on_stale=cache.close if cache else None,
            on_cancel=lambda: window.close() if window.get_visible() else None,
        )

    def cancel(*_args):
        nonlocal session
        if active is not None:
            active.cancel()
        elif session is not None:
            session.close()
        session = None

    window.connect("close-request", cancel)
    window.connect("hide", cancel)
    owner.present_owned_dialog(window, source=parent)
    load(current)
