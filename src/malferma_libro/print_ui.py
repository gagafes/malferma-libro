"""One preview for books, excerpts, illustrations and quote collections."""
from copy import copy
from dataclasses import replace
from gi.repository import GLib, Gdk, Gtk, Pango

from .books import Book, Chapter
from .i18n import _
from .pdf_export import choose_pdf
from .print_plan import Options, PAPERS
from .printing import Sheets
from .shelf_ui import action, column, dialog, responsive
from .tasks import OperationToken


def excerpt(owner, text):
    return Book(owner.book.title, owner.book.author, [Chapter("", text)], "TXT")


def print_selection(owner, text):
    owner.reading_context_popover.popdown()
    if owner.quote_pop:
        owner.quote_pop.popdown()
    if text.strip():
        show_preview(owner, content=excerpt(owner, text))


def print_image(owner, window, reference):
    chapter = Chapter("", "", images=[replace(reference, offset=0)])
    show_preview(owner, parent=window, content=Book(owner.book.title, owner.book.author, [chapter], "EPUB"))


def quote_book(rows, token):
    """Resolve saved crops off the UI thread, bounded like book illustrations."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from gi.repository import GdkPixbuf
    from .books import load_book
    from .illustrations import InlineImage, MAX_TOTAL_IMAGE_BYTES, validate_illustration
    from .regions import pixel_box
    from .tasks import check_cancel

    chapters = []
    remaining = MAX_TOTAL_IMAGE_BYTES
    source = document = None
    with TemporaryDirectory(prefix="libro-quotes-") as folder:
        for book, quote in rows:
            check_cancel(token)
            index = quote["chapter"]
            title = " · ".join(filter(None, (book["title"], book["author"], str(index+1))))
            text = "\n".join(filter(None, (quote["text"], quote.get("note", ""))))
            chapter = Chapter(title, text, display_title=title)
            if "box" in quote:
                if source != book["path"]:
                    source = book["path"]
                    document = load_book(Path(source), cancel=token).page_document
                if document is None or not getattr(document, "print_allowed", True):
                    raise ValueError(_("Printing is not allowed for this document."))
                path = document.render_page(index, Path(folder)/"page.png", fit_width=1400)
                # Every fixed-layout backend produced a bounded PNG here.
                # Explicit decoding avoids depending on desktop MIME detection
                # (not always configured in minimal installations).
                loader = GdkPixbuf.PixbufLoader.new_with_type("png")
                with path.open("rb") as stream:
                    while chunk := stream.read(256 * 1024):
                        check_cancel(token)
                        loader.write(chunk)
                loader.close()
                page = loader.get_pixbuf()
                if page is None:
                    raise ValueError(_("Illustration unavailable"))
                bounds = pixel_box(quote["box"], page.get_width(), page.get_height())
                crop = page.new_subpixbuf(*bounds)
                data = crop.save_to_bufferv("png", [], [])[1]
                remaining -= len(data)
                image = validate_illustration(data)
                if image is None or remaining < 0:
                    raise ValueError(_("Illustration unavailable"))
                chapter.images.append(InlineImage(0, image))
            chapters.append(chapter)
    return Book(_("My quotes"), "", chapters, "TXT")


def print_quotes(owner, window, rows):
    items = tuple(rows)
    if not items:
        return
    def present(book):
        show_preview(owner, parent=window, content=book)
    if any("box" in q for _, q in items):
        token = OperationToken()
        owner.run_task(lambda: quote_book(items, token), present, _("My quotes"),
                       relevant=window.get_visible, token=token)
    else:
        present(quote_book(items, None))


def show_preview(owner, *, parent=None, content=None, region=None):
    if content is None and (not owner.book or owner.stack.get_visible_child_name() != "reader"):
        owner.set_status(_("Open a book first."))
        return
    owner.pause_auto_scroll(keep_viewport=True)
    if content is None and owner.page_document and not getattr(owner.page_document, "print_allowed", True):
        owner.show_error(_("Print"), _("Printing is not allowed for this document."))
        return
    Preview(owner, parent or owner, content, region)


class Preview:
    def __init__(self, owner, parent, content, region):
        self.owner = owner
        self.content = content
        self.region = region
        self.book = content or owner.book
        self.document = None if content else owner.page_document
        self.position = (0, 0) if content else (owner.chapter_index, owner.current_offset())
        self.settings = dict(owner.library.settings)
        self.pending = self.delay = self.sheets = None
        self.ready = False
        self.cached = None
        self.win, root = dialog(parent, _("Print preview"), "preview")
        self.win.preview = self
        split = Gtk.Box(spacing=12)
        root.append(responsive(split, 690, split))
        canvas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, vexpand=True)
        split.append(canvas)
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        self.view = Gtk.ScrolledWindow(child=self.picture, vexpand=True, hexpand=True, has_frame=True)
        canvas.append(self.view)
        self.status = Gtk.Label(wrap=True, ellipsize=Pango.EllipsizeMode.END, lines=2)
        canvas.append(self.status)
        nav = Gtk.Box(spacing=5, halign=Gtk.Align.CENTER)
        canvas.append(nav)
        self.number = Gtk.SpinButton.new_with_range(1, 2, 1)
        self.number.set_numeric(True)
        self.back = action("‹", lambda: self.step(-1))
        self.forward = action("›", lambda: self.step(1))
        self.back.set_tooltip_text(_("Previous page"))
        self.forward.set_tooltip_text(_("Next page"))
        self.zoom = 1
        for widget in (self.back, self.number, self.forward, Gtk.Separator(),
                       self.icon("zoom-out-symbolic", _("Zoom out"), lambda: self.resize(-.25)),
                       self.icon("zoom-fit-best-symbolic", _("Fit whole page"), lambda: self.resize(0)),
                       self.icon("zoom-in-symbolic", _("Zoom in"), lambda: self.resize(.25))):
            nav.append(widget)
        self.number.connect("value-changed", self.display)
        self.nav = nav
        self.panel = column()
        side = Gtk.ScrolledWindow(child=self.panel, min_content_width=326, hexpand=False,
                                  hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        side.add_css_class("card")
        split.append(side)
        self.build_controls()
        root.append(Gtk.Separator())
        buttons = Gtk.Box(spacing=8)
        self.export = action(_("Save as PDF…"), self.save)
        buttons.append(self.export)
        buttons.append(Gtk.Box(hexpand=True))
        buttons.append(action(_("Cancel"), self.win.close))
        self.submit = action(_("Print"), self.print_job)
        self.submit.add_css_class("suggested-action")
        buttons.append(self.submit)
        root.append(buttons)
        self.win.connect("close-request", self.close)
        self.win.present()
        self.ready = True
        self.changed()

    @staticmethod
    def icon(name, hint, callback):
        b = Gtk.Button(icon_name=name, tooltip_text=hint, css_classes=["flat"])
        b.connect("clicked", lambda *_: callback())
        return b

    def section(self, text):
        self.panel.append(Gtk.Label(label=text, xalign=0, css_classes=["heading"], margin_top=5))

    def field(self, title, widget):
        row = Gtk.Box(spacing=6)
        label = Gtk.Label(label=title, xalign=0, wrap=True, hexpand=True, mnemonic_widget=widget)
        row.append(label)
        row.append(widget)
        self.panel.append(row)
        from .app import accessible_label
        accessible_label(widget, title)
        return widget

    def check(self, title, active=False):
        tick = Gtk.CheckButton(label=title, active=active)
        tick.get_last_child().set_wrap(True)
        tick.connect("toggled", self.changed)
        self.panel.append(tick)
        return tick

    def choice(self, values, active=0, title=None):
        drop = Gtk.DropDown.new_from_strings(values)
        drop.set_selected(active)
        drop.connect("notify::selected", self.changed)
        if title:
            self.field(title, drop)
        else:
            self.panel.append(drop)
        return drop

    def spin(self, title, low, high, step, value):
        widget = Gtk.SpinButton.new_with_range(low, high, step)
        widget.set_value(value)
        widget.set_numeric(True)
        widget.connect("value-changed", self.changed)
        return self.field(title, widget)

    def build_controls(self):
        self.section(_("Pages"))
        labels = [_("Book"), _("Current page"), _("Page range")]
        if not self.document and not self.content:
            labels += [_("Current chapter"), _("Chapters")]
        self.scope = self.choice(labels)
        self.scope.set_visible(not self.region)
        if self.content:
            self.scope.get_model().splice(0, 1, [self.content.title])
            self.scope.set_selected(0)
            self.owner._fit_preference_dropdown(self.scope)
        self.range = Gtk.Entry(placeholder_text="1–3, 5, 8–12", max_length=512)
        self.range.connect("changed", self.changed)
        self.panel.append(self.range)
        self.chapters = []
        self.listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.chapter_scroll = Gtk.ScrolledWindow(child=self.listing, height_request=172,
                                                hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.panel.append(self.chapter_scroll)
        self.panel.append(Gtk.Separator())
        self.paper = self.choice(list(PAPERS), title=_("Paper"))
        self.landscape = self.check(_("Landscape"))
        self.booklet = self.check(_("Booklet"))
        self.duplex = self.check(_("Double-sided"))
        self.margin = self.spin(_("Margins, mm"), 0, 35, 1, 12 if self.document else 15)
        self.binding = self.spin(_("Binding, mm"), 0, 20, 1, 0)
        self.mirror = self.check(_("Mirror margins"))
        self.panel.append(Gtk.Separator())
        self.section(_("Settings"))
        self.numbers = self.check(_("Page numbers"), not self.document and not self.content)
        self.header = self.check(_("Header"))
        if self.document:
            self.resolutions = [150, 300, 600]
            names = [f"{i} dpi" for i in self.resolutions]
            if self.book.pdf_document and not self.region:
                self.resolutions.insert(0, 0)
                names.insert(0, _("Vector"))
            self.quality = self.choice(names, 0 if self.resolutions[0] == 0 else 1)
        else:
            self.economy = self.check(_("Economy mode"))
            self.breaks = self.check(_("New page per chapter"), not self.content)
            self.notes = self.check(_("Footnotes"))
            self.notes.set_visible(any(c.footnotes for c in self.book.chapters))
            self.section(_("Book font"))
            self.keys = list(self.owner.font_keys)
            current = self.settings["font_family"]
            self.font = self.choice(self.owner.font_labels(), self.keys.index(current) if current in self.keys else 0)
            self.font.set_enable_search(True)
            self.owner._fit_preference_dropdown(self.font)
            self.fontsize = self.spin(_("Font size") + " · pt", 7, 28, .5, 11)
            self.spacing = self.spin(_("Line spacing"), 1, 2, .1, 1.2)
            self.justify = self.check(_("Justify text"), self.settings["justify_text"])

    def choices(self):
        mode = self.scope.get_selected()
        self.range.set_visible(mode == 2)
        self.chapter_scroll.set_visible(mode == 4)
        if mode == 4 and not self.chapters:
            for i, chapter in enumerate(self.book.chapters):
                tick = Gtk.CheckButton(active=i == self.position[0])
                title = chapter.title or _("Chapter {number}").format(number=i+1)
                tick.set_child(Gtk.Label(label=title, tooltip_text=title, xalign=0,
                                         ellipsize=Pango.EllipsizeMode.END, max_width_chars=26))
                tick.connect("toggled", self.changed)
                self.listing.append(tick)
                self.chapters.append(tick)
        booklet = self.booklet.get_active()
        self.landscape.set_sensitive(not booklet)
        self.mirror.set_sensitive(not booklet)
        if not self.document:
            economy = self.economy.get_active()
            for item in (self.fontsize, self.spacing, self.breaks):
                item.set_sensitive(not economy)

    def snapshot(self):
        mode = self.scope.get_selected()
        chapters = None
        if mode == 3:
            chapters = (self.position[0],)
        elif mode == 4:
            chapters = tuple(i for i, tick in enumerate(self.chapters) if tick.get_active())
            if not chapters:
                raise ValueError(_("Chapters") + " · 0")
        settings = dict(self.settings)
        opt = Options(paper=list(PAPERS)[self.paper.get_selected()], landscape=self.landscape.get_active(),
                      margin=self.margin.get_value(), binding=self.binding.get_value(),
                      mirror=self.mirror.get_active(), booklet=self.booklet.get_active(),
                      duplex=self.duplex.get_active(), numbers=self.numbers.get_active(),
                      header=self.header.get_active(), chapters=chapters, region=self.region)
        if self.document:
            opt = replace(opt, dpi=self.resolutions[self.quality.get_selected()])
        else:
            economy = self.economy.get_active()
            settings.update(font_family=self.keys[self.font.get_selected()], bold_text=False,
                            font_size=(10 if economy else self.fontsize.get_value()) / .75,
                            line_spacing=1 if economy else self.spacing.get_value(),
                            justify_text=self.justify.get_active())
            opt = replace(opt, economy=economy, notes=self.notes.get_active(),
                          chapter_break=self.breaks.get_active() and not economy)
        return settings, opt, mode, self.range.get_text()

    def cancel(self):
        if self.pending:
            self.pending.cancel()
            self.pending = None
        if self.delay:
            GLib.source_remove(self.delay)
            self.delay = None

    def close(self, *_):
        self.ready = False
        self.cached = self.sheets = None
        self.cancel()
        self.win.preview = None
        return False

    def enable(self, allowed):
        self.submit.set_sensitive(allowed)
        self.export.set_sensitive(allowed)

    def changed(self, widget=None, *_args):
        if not self.ready:
            return
        if widget is self.booklet:
            controls = self.landscape, self.mirror, self.duplex
            if widget.get_active():
                self.single_settings = [item.get_active() for item in controls]
            self.ready = False
            for item, active in zip(controls, [True]*3 if widget.get_active() else self.single_settings):
                item.set_active(active)
            self.ready = True
        self.choices()
        self.cancel()
        self.enable(False)
        self.nav.set_sensitive(False)
        self.status.set_label(_("Loading page…"))
        self.picture.set_opacity(.45)
        self.picture.set_paintable(None)
        self.delay = GLib.timeout_add(260, self.build)

    def failed(self, exc):
        self.status.set_label(str(exc))
        self.status.set_tooltip_text(str(exc))
        self.picture.set_paintable(None)
        self.enable(False)
        return True

    def run(self, work, done):
        self.cancel()
        self.pending = token = OperationToken()
        self.owner.run_task(lambda: work(token), done, _("Print preview"), token=token,
                            relevant=lambda: self.win.get_visible() and token is self.pending,
                            on_error=self.failed)

    def build(self):
        self.delay = None
        try:
            settings, opt, mode, spec = self.snapshot()
        except ValueError as exc:
            self.failed(exc)
            return False
        # Range changes, duplex and mirroring do not reflow the text.
        key = (settings, replace(opt, mirror=False, duplex=False))
        cached = self.cached

        def prepare(token):
            if cached and cached[0] == key:
                sheets = copy(cached[1])
                sheets.options = opt
            else:
                sheets = Sheets(self.book, self.document, settings, token, options=opt, position=self.position)
            sheets.select(spec if mode == 2 else None, mode == 1)
            return sheets

        def loaded(sheets):
            self.cached = (key, sheets)
            self.sheets = sheets
            self.ready = False
            self.number.set_range(1, sheets.count)
            initial = sheets.current if mode == 0 and self.document and not opt.booklet else 0
            self.number.set_value(initial+1)
            self.ready = True
            self.nav.set_sensitive(True)
            self.resize(0)
            self.display()

        self.run(prepare, loaded)
        return False

    def resize(self, amount):
        self.zoom = max(1, min(3, self.zoom+amount)) if amount else 1
        if self.zoom == 1:
            self.picture.set_size_request(-1, -1)
        else:
            scale = min(self.view.get_width()/self.sheets.width, self.view.get_height()/self.sheets.height)
            self.picture.set_size_request(round(self.sheets.width*scale*self.zoom),
                                          round(self.sheets.height*scale*self.zoom))

    def step(self, delta):
        self.number.set_value(self.number.get_value()+delta)

    def display(self, *_args):
        if not self.ready or not self.sheets or self.delay:
            return
        sheets = self.sheets
        index = self.number.get_value_as_int()-1
        self.back.set_sensitive(index > 0)
        self.forward.set_sensitive(index+1 < sheets.count)
        self.enable(False)
        self.picture.set_paintable(None)
        text = _("Page {page} of {pages}").format(page=index+1, pages=sheets.count)
        if sheets.options.booklet or sheets.count != sheets.total:
            text += "   ·   " + "   |   ".join("—" if p is None else str(p+1) for p in sheets.sides[index])
        self.status.set_label(text)
        self.status.set_tooltip_text(text)

        def loaded(data):
            self.picture.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))
            self.picture.set_opacity(1)
            self.enable(True)

        self.run(lambda token: sheets.preview(index), loaded)

    def save(self):
        choose_pdf(self.owner, parent=self.win, prepared=self.sheets, content=self.content)

    def print_job(self):
        self.number.update()
        if not self.submit.get_sensitive():
            return
        try:
            result = self.sheets.print_dialog(self.win, self.number.get_value_as_int()-1)
            if result == Gtk.PrintOperationResult.APPLY:
                self.win.close()
        except Exception as error:
            self.status.set_label(str(error))
