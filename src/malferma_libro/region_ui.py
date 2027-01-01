"""Drag a region on a rendered sheet, keeping drawing and source pixels separate."""
from collections import OrderedDict
from pathlib import Path
from math import floor, ceil
from weakref import ref
from gi.repository import Gdk, Gio, GLib, Graphene, Gtk

from .appearance import quote_swatches
from .page_text_view import display_scale
from .document_links import picture_bounds, rotate_point
from .i18n import _
from .regions import extract_region, languages, pixel_box, recognize, rotate_box, fixed_quote_bounds
from .shelf_ui import action, dialog
from .view_cache import raster_budget
from .scan_view import full_bounds, clamp_to_box


# GTK applies this only to the picture's render node. Keep the texture
# untouched for selection, clipboard, OCR and export. Reverse brightness
# while retaining chroma, so colored ink does not turn complementary.
# Graphene takes columns. Keep the original dark paper (~#191919),
# but use a unit neutral slope instead of .8: antialiased glyph edges
# must not lose 20% of their encoded contrast. The brightest ink clips
# at display white; chroma scaling and alpha remain unchanged.
_NIGHT_MATRIX = Graphene.Matrix().init_from_float([
     .26, -.54, -.54, 0,
    -.90, -.10, -.90, 0,
    -.36, -.36,  .44, 0,
       0,    0,    0, 1,
])
_NIGHT_OFFSET = Graphene.Vec4().init(1.10, 1.10, 1.10, 0)


class NightPages:
    """A window-local, byte-bounded cache of display-only color effects."""

    def __init__(self):
        self.items = OrderedDict()
        self.book = None

    def clear(self):
        self.items.clear()
        self.book = None

    def texture(self, picture, paintable, node):
        source = paintable.texture
        native = picture.get_native()
        renderer = native.get_renderer() if native else None
        scale = display_scale(picture)
        pw, ph = picture.get_width(), picture.get_height()
        if not renderer or not renderer.is_realized() or min(pw, ph) <= 0:
            return None
        book = picture.sheet[0]["id"]
        if self.book != book:
            self.clear()
            self.book = book
        # Cache only the visible page region (plus a small safety margin).
        # A zoomed sheet may be many times larger than the reader viewport.
        scroll = picture.get_root().reader_scroll
        ok, visible = picture.compute_bounds(scroll)
        if not ok:
            return None
        x = max(0, floor(-visible.get_x()) - 4)
        y = max(0, floor(-visible.get_y()) - 4)
        right = min(pw, ceil(scroll.get_width() - visible.get_x()) + 4)
        bottom = min(ph, ceil(scroll.get_height() - visible.get_y()) + 4)
        w, h = right - x, bottom - y
        if min(w, h) <= 0:
            return None
        budget = raster_budget()
        root = picture.get_root()
        scrolling = (getattr(root, "_auto_scroll_tick", None) is not None
                     or getattr(root, "_strip", None) is not None)
        # During scrolling the visible crop changes every few pixels. Cache a
        # complete sheet only when two sheets fit in the existing budget.
        # This avoids repeated CPU color matrices on newly exposed rows.
        if (scrolling and max(pw, ph) * scale <= 8192
                and round(pw * scale) * round(ph * scale) * 4 <= budget // 2):
            x, y, w, h = 0, 0, pw, ph
        # Match the rounded PDF raster at fractional scale. Rendering the
        # effect at the next integer scale would filter the text twice.
        width, height = round(w * scale), round(h * scale)
        cost = width * height * 4
        if max(width, height) > 8192:
            return None
        # Refuse large cache allocations and keep only a few recent regions.
        key = (ref(source), paintable.width, paintable.height, pw, ph,
               picture.night, paintable.source_box, paintable.contrast, paintable.brightness,
               x, y, w, h, scale, renderer)
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key][0], (x, y, w, h)
        if cost > budget:
            self.items.clear()
            return None
        for stale in list(self.items):
            if stale[0]() is None:
                del self.items[stale]
        while self.items and (sum(size for _, size in self.items.values()) + cost > budget
                              or len(self.items) >= 4):
            self.items.popitem(last=False)
        snap = Gtk.Snapshot.new()
        sx, sy = width / w, height / h
        snap.scale(sx, sy)
        snap.append_node(node)
        scaled_node = snap.to_node()
        if scaled_node is None:
            return None
        try:
            texture = renderer.render_texture(
                scaled_node, Graphene.Rect().init(x * sx, y * sy, width, height))
        except (GLib.Error, RuntimeError, ValueError):
            return None
        if texture is None:
            return None
        self.items[key] = texture, cost
        return texture, (x, y, w, h)


class DocumentCanvas(Gtk.Box):
    """Move the strip as one unit, keeping its raster and overlays together."""

    def scroll_changed(self, _adjustment):
        if self.get_mapped() and display_scale(self) % 1:
            # Only the outer translation changes. GTK can reuse the page nodes.
            self.queue_draw()

    def do_snapshot(self, snapshot):
        scale = display_scale(self)
        if scale % 1:
            ok, bounds = self.compute_bounds(self.get_parent())
            if ok:
                # GtkViewport moves in logical pixels. At 125% or 150% this
                # otherwise changes the sampling phase of fine strokes.
                x, y = bounds.get_x(), bounds.get_y()
                dx = floor(x * scale + .5) / scale - x
                dy = floor(y * scale + .5) / scale - y
                snapshot.save()
                snapshot.translate(Graphene.Point().init(dx, dy))
                Gtk.Box.do_snapshot(self, snapshot)
                snapshot.restore()
                return
        Gtk.Box.do_snapshot(self, snapshot)


class PagePicture(Gtk.Picture):
    night = False
    draft = None
    sheet = None
    text_selection = None

    def snapshot_sheet(self, snapshot):
        # GTK's aspect fit can round an already fitted width up by a pixel.
        # Keep the same pixel grid when the neighbour becomes the active sheet.
        page = self.get_paintable()
        if page and (self.get_width(), self.get_height()) == (page.width, page.height):
            page.snapshot(snapshot, page.width, page.height)
        else:
            Gtk.Picture.do_snapshot(self, snapshot)

    def do_snapshot(self, snapshot):
        paintable = self.get_paintable()
        corrected = paintable is not None and (paintable.contrast != 100 or paintable.brightness != 0)
        if not self.night and not corrected:
            self.snapshot_sheet(snapshot)
        else:
            display = Gtk.Snapshot.new()
            if self.night:
                display.push_color_matrix(_NIGHT_MATRIX, _NIGHT_OFFSET)
            self.snapshot_sheet(display)
            if self.night:
                display.pop()
            try:
                node = display.to_node()
            except (TypeError, AttributeError):
                # Older GI bindings cannot marshal every GskRenderNode subtype.
                # Paint the original display effect directly on those systems.
                if self.night:
                    snapshot.push_color_matrix(_NIGHT_MATRIX, _NIGHT_OFFSET)
                self.snapshot_sheet(snapshot)
                if self.night:
                    snapshot.pop()
                node = None
            if node is not None:
                root = self.get_root()
                cached = None
                if root is not None and hasattr(root, "reader_scroll") and self.sheet and paintable:
                    cache = getattr(root, "_night_pages", None)
                    if cache is None:
                        root._night_pages = cache = NightPages()
                    try:
                        cached = cache.texture(self, paintable, node)
                    except (TypeError, AttributeError, GLib.Error, RuntimeError, ValueError):
                        # A renderer without offscreen support can draw the node.
                        cached = None
                if cached is None:
                    snapshot.append_node(node)
                else:
                    texture, (x, y, w, h) = cached
                    pw, ph = self.get_width(), self.get_height()
                    snapshot.append_texture(texture, Graphene.Rect().init(x, y, w, h))
                    # Preserve the remaining sheet for scrolling, even if a
                    # scrolled window reuses this snapshot without rebuilding.
                    for rect in ((0, 0, pw, y), (0, y+h, pw, ph-y-h),
                                 (0, y, x, h), (x+w, y, pw-x-w, h)):
                        if min(rect[2:]) > 0:
                            snapshot.push_clip(Graphene.Rect().init(*rect))
                            snapshot.append_node(node)
                            snapshot.pop()
        if not paintable or not self.sheet:
            return
        book, page, rotation = self.sheet
        visible = picture_bounds(self.get_width(), self.get_height(), paintable.width, paintable.height)
        left, top, width, height = full_bounds(visible,paintable.source_box)
        if min(visible[2:]) <= 0:
            return
        snapshot.push_clip(Graphene.Rect().init(*visible))
        def draw(box, index, *, border=True):
            x, y, u, v = box
            x, y, w, h = left+x*width, top+y*height, (u-x)*width, (v-y)*height
            color = Gdk.RGBA()
            color.parse(quote_swatches(self.night)[index])
            color.alpha = 0.28
            snapshot.append_color(color, Graphene.Rect().init(x, y, w, h))
            if not border:
                return
            color.alpha = 0.88
            for edge in ((x, y, w, 1.5), (x, y+h-1.5, w, 1.5), (x, y, 1.5, h), (x+w-1.5, y, 1.5, h)):
                snapshot.append_color(color, Graphene.Rect().init(*edge))

        for q in book.get("quotes", []):
            if q["chapter"] != page:
                continue
            if "box" in q:
                draw(rotate_box(q["box"], rotation), q["color"])
            for box in q.get("text_boxes", ()):
                draw(rotate_box(box, rotation), q["color"], border=False)
        if self.draft:
            draw(self.draft, 2)
        selection = self.text_selection
        if selection and selection[0] is self.sheet:
            color = Gdk.RGBA()
            color.parse("#8eacbc" if self.night else "#557585")
            color.alpha = .42 if self.night else .32
            for box in selection[2]:
                x, y, u, v = rotate_box(box, rotation)
                snapshot.append_color(color, Graphene.Rect().init(
                    left+x*width, top+y*height, (u-x)*width, (v-y)*height))
        snapshot.pop()


class RegionMixin:
    def clear_fixed_text_selection(self, *_args):
        cleared = False
        pop = getattr(self, "quote_pop", None)
        if pop is not None and getattr(pop, "_pdf_quote_popup", False):
            pop.popdown()
        for picture in self.sheet_widgets:
            if picture.text_selection:
                picture.text_selection = None
                picture.queue_draw()
                cleared = True
        return cleared

    def selected_fixed_text(self):
        if not self.is_paged() or self._document_render_pending:
            return ""
        for picture in self.sheet_widgets:
            selection = picture.text_selection
            if (selection and selection[0] is picture.sheet and picture.sheet
                    and picture.sheet[0] is self.record and picture.get_mapped()):
                return selection[1]
        return ""

    def select_all_fixed_text(self):
        picture = self.document_picture
        layout = self.fixed_text_layout(picture)
        if layout is None:
            return False
        self.clear_fixed_text_selection()
        text, boxes = layout.select(0, len(layout.text))
        picture.text_selection = picture.sheet, text, boxes, 0
        picture.queue_draw()
        return True

    def watch_region(self, picture):
        drag = Gtk.GestureDrag(button=1)
        drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        origin = None
        text_origin = None

        def begin(gesture, x, y):
            nonlocal origin, text_origin
            origin = text_origin = None
            self.clear_fixed_text_selection()
            left, top, width, height = self.fixed_picture_bounds(picture)
            vx,vy,vw,vh = self.fixed_visible_bounds(picture)
            if (self._document_ready and not self._document_render_pending and picture.sheet
                    and vx <= x < vx+vw and vy <= y < vy+vh):
                sheet = picture.sheet
                area_mode = (self.document_area_selection.get_active()
                             or bool(gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK))
                if hasattr(self.page_document, "page_text_layout") and not area_mode:
                    layout = self.fixed_text_layout(picture)
                    if layout is not None:
                        a, b = rotate_point((x-left)/width, (y-top)/height, (-sheet[2]) % 360)
                        physical = (height, width) if sheet[2] % 180 else (width, height)
                        text_origin = sheet, layout, layout.caret(a, b, *physical), x, y, left, top, width, height
                        return
                    if (self.page_document is not self._fixed_link_document
                            or sheet[1] not in self._fixed_text_cache):
                        # A layer is being loaded. Do not mistake a text drag
                        # for an image crop while the asynchronous map is pending.
                        return
                origin = sheet, x, y, left, top, width, height

        def update(gesture, dx, dy):
            if text_origin is not None:
                sheet, layout, anchor, x, y, left, top, width, height = text_origin
                if sheet is not picture.sheet or max(abs(dx), abs(dy)) < 3:
                    return
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                a,b = clamp_to_box((x+dx-left)/width,(y+dy-top)/height,picture.get_paintable().source_box)
                a, b = rotate_point(a,b,(-sheet[2]) % 360)
                physical = (height, width) if sheet[2] % 180 else (width, height)
                stop = layout.caret(a, b, *physical)
                text, boxes = layout.select(anchor, stop)
                picture.text_selection = (sheet, text, boxes, min(anchor, stop)) if text else None
                picture.queue_draw()
                return
            if not origin or origin[0] is not picture.sheet:
                return
            sheet, x, y, left, top, width, height = origin
            if max(abs(dx), abs(dy)) > 5:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            a, b = (x-left)/width, (y-top)/height
            c,d = clamp_to_box(a+dx/width,b+dy/height,picture.get_paintable().source_box)
            picture.draft = [min(a,c), min(b,d), max(a,c), max(b,d)]
            picture.queue_draw()

        def end(gesture, dx, dy):
            nonlocal origin, text_origin
            if text_origin is not None:
                update(gesture, dx, dy)
                sheet, _layout, _anchor, x, y, left, top, width, height = text_origin
                text_origin = None
                if max(abs(dx), abs(dy)) < 3 and sheet is picture.sheet and not self.fixed_link_at(picture, x, y):
                    self.open_region_quote(picture, (x-left)/width, (y-top)/height)
                elif picture.text_selection and sheet is picture.sheet:
                    selection = picture.text_selection
                    GLib.idle_add(self.show_fixed_text_quote, picture, x+dx, y+dy, selection)
                return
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
                self.open_region_quote(picture, box[0], box[1])

        def cancel(*args):
            nonlocal origin, text_origin
            origin = text_origin = picture.draft = None
            picture.text_selection = None
            picture.queue_draw()

        drag.connect("drag-begin", begin)
        drag.connect("drag-update", update)
        drag.connect("drag-end", end)
        drag.connect("cancel", cancel)
        picture.add_controller(drag)

    def open_region_quote(self, picture, x, y):
        book, page, rotation = picture.sheet
        for q in reversed(book.get("quotes", [])):
            if q["chapter"] != page:
                continue
            for box in q.get("text_boxes", ()):
                a,b,c,d = rotate_box(box,rotation)
                if a <= x <= c and b <= y <= d:
                    left,top,w,h = self.fixed_picture_bounds(picture)
                    self.fixed_quote_editor(picture,q,left+x*w,top+y*h,existing=True)
                    return
            if "box" in q:
                a, b, c, d = rotate_box(q["box"], rotation)
                if a <= x <= c and b <= y <= d:
                    self.region_editor(picture, q["box"], q)
                    break

    def region_editor(self, picture, rect, existing=None):
        book, page, rotation = picture.sheet
        document = self.page_document
        texture = picture.get_paintable().texture
        crop = pixel_box(rotate_box(rect, rotation), texture.get_width(), texture.get_height())
        pixbuf = Gdk.pixbuf_get_from_texture(texture).new_subpixbuf(*crop).copy()
        image = Gdk.Texture.new_for_pixbuf(pixbuf)
        win, box = dialog(self, _("Page {page}").format(page=page+1), "editor")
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
                for sheet in self.sheet_widgets:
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
        footer = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        box.append(footer)
        if existing:
            footer.append(action(_("Remove"), lambda: commit(True)))
        save = action(_("Save"), commit)
        save.add_css_class("suggested-action")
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
        if save:
            self.remember_jump(page, q.get("start", 0), force=self.is_paged())
        if not self.is_paged():
            self.display_chapter(page, q["start"], save=save)
        else:
            size = self.reading_spread_size()
            first = (page // size) * size if fixed_quote_bounds(q) is not None else page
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
        box = q.get("box") or (q["text_boxes"][0] if q.get("text_boxes") else None)
        if box is None:
            return
        x, y, u, v = rotate_box(box, sheet.sheet[2])
        left, top, width, height = self.fixed_picture_bounds(sheet)
        for adjustment, center in (
                (self.reader_scroll.get_hadjustment(), origin[0]+left+width*(x+u)/2),
                (self.reader_scroll.get_vadjustment(), origin[1]+top+height*(y+v)/2)):
            adjustment.set_value(center-adjustment.get_page_size()/2)

    def reveal_text_quote(self, q):
        self.document_text_expander.set_expanded(True)
        self.reader_tools_button.popdown()
        self.search_button.popup()
        it = self.reader_iter_at_offset(q["start"])
        self.document_text_view.scroll_to_iter(it, 0.1, True, 0, 0.25)
