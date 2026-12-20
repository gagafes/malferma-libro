"""Drag a region on a rendered sheet, keeping drawing and source pixels separate."""
from pathlib import Path
from gi.repository import Gdk, Gio, Graphene, Gtk

from .appearance import quote_swatches
from .document_links import picture_bounds
from .i18n import _
from .regions import extract_region, languages, pixel_box, recognize, rotate_box
from .shelf_ui import action, dialog


class PagePicture(Gtk.Picture):
    draft = None
    sheet = None

    def do_snapshot(self, snapshot):
        Gtk.Picture.do_snapshot(self, snapshot)
        paintable = self.get_paintable()
        if not paintable or not self.sheet:
            return
        book, page, rotation = self.sheet
        left, top, width, height = picture_bounds(self.get_width(), self.get_height(),
                                                  paintable.width, paintable.height)
        def draw(box, index):
            x, y, u, v = box
            x, y, w, h = left+x*width, top+y*height, (u-x)*width, (v-y)*height
            color = Gdk.RGBA()
            color.parse(quote_swatches(False)[index])
            color.alpha = 0.28
            snapshot.append_color(color, Graphene.Rect().init(x, y, w, h))
            color.alpha = 0.88
            for edge in ((x, y, w, 1.5), (x, y+h-1.5, w, 1.5), (x, y, 1.5, h), (x+w-1.5, y, 1.5, h)):
                snapshot.append_color(color, Graphene.Rect().init(*edge))

        for q in book.get("quotes", []):
            if q["chapter"] == page and "box" in q:
                draw(rotate_box(q["box"], rotation), q["color"])
        if self.draft:
            draw(self.draft, 2)


class RegionMixin:
    def watch_region(self, picture):
        drag = Gtk.GestureDrag(button=1)
        drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        origin = None

        def begin(gesture, x, y):
            nonlocal origin
            origin = None
            left, top, width, height = self.fixed_picture_bounds(picture)
            if (self._document_ready and not self._document_render_pending and picture.sheet
                    and left <= x < left+width and top <= y < top+height):
                origin = picture.sheet, x, y, left, top, width, height

        def update(gesture, dx, dy):
            if not origin or origin[0] is not picture.sheet:
                return
            sheet, x, y, left, top, width, height = origin
            if max(abs(dx), abs(dy)) > 5:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            a, b = (x-left)/width, (y-top)/height
            c, d = min(1, max(0, a+dx/width)), min(1, max(0, b+dy/height))
            picture.draft = [min(a,c), min(b,d), max(a,c), max(b,d)]
            picture.queue_draw()

        def end(gesture, dx, dy):
            nonlocal origin
            if not origin or origin[0] is not picture.sheet:
                return
            update(gesture, dx, dy)
            sheet, x, y, left, top, width, height = origin
            origin = None
            box = picture.draft
            picture.draft = None
            picture.queue_draw()
            book, page, rotation = sheet
            if (box[2]-box[0])*width >= 4 and (box[3]-box[1])*height >= 4:
                self.region_editor(picture, rotate_box(box, -rotation))
            elif max(abs(dx), abs(dy)) < 5 and not self.fixed_link_at(picture, x, y):
                for q in reversed(book.get("quotes", [])):
                    if q["chapter"] == page and "box" in q:
                        a, b, c, d = rotate_box(q["box"], rotation)
                        if a <= box[0] <= c and b <= box[1] <= d:
                            self.region_editor(picture, q["box"], q)
                            break

        def cancel(*args):
            nonlocal origin
            origin = picture.draft = None
            picture.queue_draw()

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        drag.connect("cancel", cancel)
        picture.add_controller(drag)

    def region_editor(self, picture, rect, existing=None):
        book, page, rotation = picture.sheet
        document = self.page_document
        texture = picture.get_paintable().texture
        crop = pixel_box(rotate_box(rect, rotation), texture.get_width(), texture.get_height())
        pixbuf = Gdk.pixbuf_get_from_texture(texture).new_subpixbuf(*crop).copy()
        image = Gdk.Texture.new_for_pixbuf(pixbuf)
        win, box = dialog(self, _("Page {page}").format(page=page+1), 485, 510)
        preview = Gtk.Picture.new_for_paintable(image)
        preview.set_size_request(-1, 90)
        preview.set_vexpand(True)
        box.append(preview)
        q = existing or dict(chapter=page, start=0, box=rect, color=0, text="")
        palette = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        buttons = []
        for i, color in enumerate(quote_swatches(self.style_manager.get_dark())):
            btn = Gtk.ToggleButton(tooltip_text=self.color_names()[i])
            if buttons:
                btn.set_group(buttons[0])
            btn.set_child(Gtk.Label(use_markup=True, label=f'<span foreground="{color}" size="xx-large">●</span>'))
            btn.set_active(i == q["color"])
            buttons.append(btn)
            palette.append(btn)
        box.append(palette)
        text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=8, top_margin=6)
        buf = text.get_buffer()
        buf.set_text(q["text"])
        box.append(Gtk.ScrolledWindow(child=text, min_content_height=80))
        note = Gtk.Entry(placeholder_text=_("Note"), text=q.get("note", ""), max_length=2000)
        box.append(note)
        tools = Gtk.Box(spacing=6, homogeneous=False)
        box.append(tools)
        status = Gtk.Label(wrap=True, max_width_chars=50, xalign=0, css_classes=["dim-label"])
        box.append(status)
        language = Gtk.DropDown.new_from_strings([])
        language.set_visible(False)
        langs = []
        recognizing = False

        def relevant():
            return win.get_visible() and self.record is book and self.page_document is document

        def content():
            return buf.get_text(*buf.get_bounds(), True).strip()

        def commit(remove=False):
            if not relevant():
                return
            quotes = book.get("quotes", [])
            if existing and not any(m is existing for m in quotes):
                return
            updated = [m for m in quotes if m is not existing]
            if not remove:
                if len(content()) > 16000:
                    status.set_label(_("Select up to 16,000 characters"))
                    return
                index = next((i for i, b in enumerate(buttons) if b.get_active()), q["color"])
                updated.append(dict(q, color=index, text=content(), note=note.get_text()))
            if self.feature_save(book["id"], "quotes", updated):
                for sheet in self.document_pictures:
                    sheet.queue_draw()
                win.destroy()

        def error(exc):
            status.set_label(str(exc))
            return True

        def save_png():
            chooser = Gtk.FileChooserNative(title=_("Save illustration…"), transient_for=win,
                                            action=Gtk.FileChooserAction.SAVE, modal=True)
            win.chooser = chooser
            chooser.set_current_name(f"Malferma-Libro-{page+1}.png")

            def selected(dialog, response):
                file = dialog.get_file() if response == Gtk.ResponseType.ACCEPT else None
                dialog.destroy()
                win.chooser = None
                if not file or not relevant():
                    return
                path = file.get_path()
                if not path or Path(path).suffix.lower() != ".png" or Path(path).resolve() == Path(book["path"]).resolve():
                    status.set_label(_("Could not save the illustration.") + " (.png)")
                    return

                def save():
                    data = pixbuf.save_to_bufferv("png", [], [])[1]
                    file.replace_contents(data, None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None)

                self.run_task(save, lambda result: status.set_label(_("Illustration saved.")),
                              _("Save illustration…"), relevant=relevant, on_error=error)

            chooser.connect("response", selected)
            chooser.show()

        def ocr():
            nonlocal recognizing
            if not langs:
                status.set_label(_("Install Tesseract and language packs for OCR."))
                return
            recognizing = True
            code = langs[language.get_selected()]
            old = content()
            status.set_label("OCR…")
            ocr_button.set_sensitive(False)
            save.set_sensitive(False)

            def done(value):
                ocr_button.set_sensitive(True)
                save.set_sensitive(True)
                if old == content() and value:
                    buf.set_text(value)
                status.set_label("OCR ✓" if value else _("No text found"))

            def failed(exc):
                ocr_button.set_sensitive(True)
                save.set_sensitive(True)
                status.set_label("OCR · Tesseract · " + code + " ✕")
                return True

            self.run_task(lambda: recognize(pixbuf.save_to_bufferv("png", [], [])[1], code),
                          done, "OCR", relevant=relevant, on_error=failed,
                          on_cancel=lambda: (ocr_button.set_sensitive(True), save.set_sensitive(True)))

        tools.append(action(_("Copy image"), lambda: self.get_clipboard().set(image)))
        tools.append(action("PNG…", save_png))
        if getattr(document, "print_allowed", True):
            from .print_ui import show_preview
            print_button = Gtk.Button(icon_name="document-print-symbolic", tooltip_text=_("Print"))
            print_button.connect("clicked", lambda _: show_preview(self, parent=win, region=(page, tuple(rect), rotation)))
            tools.append(print_button)
        ocr_button = action("OCR", ocr)
        ocr_button.set_sensitive(False)
        tools.append(ocr_button)
        language.set_hexpand(True)
        tools.append(language)
        footer = Gtk.Box(spacing=8)
        box.append(footer)
        if existing:
            footer.append(action(_("Remove"), lambda: commit(True)))
        save = action(_("Save"), commit)
        save.add_css_class("suggested-action")
        save.set_hexpand(True)
        footer.append(save)
        win.present()

        def read_layer():
            try:
                return extract_region(document, page, rect)
            except (ValueError, OSError):
                return ""

        def setup(codes):
            ocr_button.set_sensitive(True)
            langs.extend(codes)
            if codes:
                language.set_model(Gtk.StringList.new(codes))
                language.set_visible(True)
                preferred = {"ru": "rus", "uk": "ukr", "de": "deu", "en": "eng",
                             "es": "spa", "fr": "fra"}.get(self._resolved_interface_language, "")
                language.set_selected(codes.index(preferred) if preferred in codes else 0)

        def fill(value):
            if value and not recognizing and not content():
                buf.set_text(value)

        if not existing and getattr(self.book, "cbz_document", None) is None:
            self.run_task(read_layer, fill, _("Quotes"), relevant=relevant, on_error=error)
        self.run_task(languages, setup, "OCR", relevant=relevant, on_error=error,
                      on_cancel=lambda: ocr_button.set_sensitive(True))

    def jump_quote(self, q, save=True):
        self.meter.pause()
        page = q["chapter"]
        if not self.is_paged():
            self.display_chapter(page, q["start"], save=save)
        else:
            size = self.reading_spread_size()
            first = (page // size) * size if "box" in q else page
            self.display_chapter(first, 0, save=save, layout_anchor=page, document_link_view=q)
            self.update_header()
            self.focus_reading_surface()

    def center_region(self, q):
        slot = q["chapter"] - self.chapter_index
        if not 0 <= slot < len(self.document_pictures):
            return
        sheet = self.document_pictures[slot]
        origin = sheet.translate_coordinates(self.document_canvas, 0, 0)
        if not origin or not sheet.sheet:
            return
        x, y, u, v = rotate_box(q["box"], sheet.sheet[2])
        left, top, width, height = self.fixed_picture_bounds(sheet)
        for adjustment, center in (
                (self.reader_scroll.get_hadjustment(), origin[0]+left+width*(x+u)/2),
                (self.reader_scroll.get_vadjustment(), origin[1]+top+height*(y+v)/2)):
            adjustment.set_value(center-adjustment.get_page_size()/2)

    def reveal_text_quote(self, q):
        self.document_text_expander.set_expanded(True)
        self.reader_tools_button.popup()
        it = self.reader_iter_at_offset(q["start"])
        self.document_text_view.scroll_to_iter(it, 0.1, True, 0, 0.25)
