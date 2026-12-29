"""Interactive link and text maps for the existing fixed-layout pictures."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from .i18n import _

from .document_links import document_web_link, link_at_point, picture_bounds, rotate_point
from .native_process import native_process_cancellation
from .tasks import OperationToken
from .scan_view import DEFAULT_BOX, full_bounds


class DocumentLinksMixin:
    def init_fixed_links(self):
        self._fixed_link_document = None
        self._fixed_link_cache = OrderedDict()
        self._fixed_text_cache = OrderedDict()
        self._fixed_link_request = None
        self._fixed_link_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="document-links")
        self._fixed_link_rotation = 0
        self._fixed_page_rotations = ()
        self._fixed_pending_view = None
        self._fixed_link_press = None
        self._fixed_preview = None
        self._fixed_preview_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="link-preview")
        for picture in self.sheet_widgets:
            click = Gtk.GestureClick(button=1)
            click.connect("pressed", self._fixed_link_pressed)
            click.connect("released", self._fixed_link_clicked)
            click.connect("stopped", lambda *_args: self._clear_fixed_link_press())
            click.connect("cancel", lambda *_args: self._clear_fixed_link_press())
            picture.add_controller(click)
            motion = Gtk.EventControllerMotion()
            motion.connect("motion", self._fixed_link_motion)
            motion.connect("leave", lambda controller: self._fixed_link_motion(controller, -1, -1))
            picture.add_controller(motion)

    def cancel_fixed_links(self):
        if self._fixed_link_request is not None:
            self._fixed_link_request[2].cancel()
            self._fixed_link_request = None
        for picture in self.sheet_widgets:
            picture.set_cursor(None)
            picture.set_tooltip_text(None)

    def close_fixed_links(self):
        self.close_fixed_link_preview()
        self.cancel_fixed_links()
        self._fixed_preview_executor.shutdown(wait=False, cancel_futures=True)
        self._fixed_link_executor.shutdown(wait=False, cancel_futures=True)
        self._fixed_text_cache.clear()

    def load_fixed_links(self, document, start, count, rotation, page_rotations):
        """Start extracting annotations after the raster is already on screen."""
        self._fixed_link_rotation = rotation
        self._fixed_page_rotations = page_rotations
        if document is not self._fixed_link_document:
            self.cancel_fixed_links()
            self._fixed_link_document = document
            self._fixed_link_cache.clear()
            self._fixed_text_cache.clear()
            self.clear_fixed_text_selection()
        if not hasattr(document, "page_links"):
            return
        wanted = tuple(range(start, start + count))
        if self._fixed_link_request and self._fixed_link_request[:2] == (document, wanted):
            return
        missing = []
        text_capable = hasattr(document, "page_text_layout")
        for page in wanted:
            if page in self._fixed_link_cache:
                self._fixed_link_cache.move_to_end(page)
            if page in self._fixed_text_cache:
                self._fixed_text_cache.move_to_end(page)
            if page not in self._fixed_link_cache or (text_capable and page not in self._fixed_text_cache):
                missing.append(page)
        if not missing:
            return
        self.cancel_fixed_links()
        token = OperationToken()
        self._fixed_link_request = request = document, wanted, token

        def publish(page, value, text=False):
            if (self._closing or self._fixed_link_request is not request
                    or self.page_document is not document):
                return GLib.SOURCE_REMOVE
            cache, limit = (self._fixed_text_cache, 6) if text else (self._fixed_link_cache, 16)
            cache[page] = value
            cache.move_to_end(page)
            while len(cache) > limit:
                cache.popitem(last=False)
            return GLib.SOURCE_REMOVE

        # Extract links for every visible sheet first, then text. Each map
        # becomes usable immediately; a dense text layer cannot delay links.
        link_pages = tuple(page for page in missing if page not in self._fixed_link_cache)
        text_pages = tuple(page for page in missing if text_capable and page not in self._fixed_text_cache)

        def load():
            with native_process_cancellation(token):
                for pages, method, fallback, text in (
                    (link_pages, document.page_links, (), False),
                    (text_pages, getattr(document, "page_text_layout", None), None, True),
                ):
                    for page in pages:
                        token.check()
                        try:
                            value = method(page)
                        except (OSError, ValueError):
                            value = fallback
                        token.check()
                        GLib.idle_add(publish, page, value, text)

        def deliver(future):
            if self._fixed_link_request is request:
                self._fixed_link_request = None
            return GLib.SOURCE_REMOVE

        self._fixed_link_executor.submit(load).add_done_callback(lambda future: GLib.idle_add(deliver, future))

    @staticmethod
    def fixed_visible_bounds(picture):
        paintable = picture.get_paintable()
        if paintable is None:
            return 0,0,0,0
        return picture_bounds(picture.get_width(), picture.get_height(),
                              paintable.get_intrinsic_width(), paintable.get_intrinsic_height())

    def fixed_picture_bounds(self, picture):
        paintable = picture.get_paintable()
        return full_bounds(self.fixed_visible_bounds(picture),getattr(paintable,"source_box",DEFAULT_BOX))

    def fixed_link_at(self, picture, x, y):
        if (not self.is_paged() or not self._document_ready or self._restoring
                or self._document_render_pending or self.page_document is not self._fixed_link_document or not picture.sheet or not picture.get_visible()):
            return None
        left,top,w,h = self.fixed_visible_bounds(picture)
        if not (left <= x <= left+w and top <= y <= top+h):
            return None
        page = picture.sheet[1]
        links = self._fixed_link_cache.get(page, ())
        return link_at_point(links, x, y, self.fixed_picture_bounds(picture), self._fixed_link_rotation)

    def fixed_text_layout(self, picture):
        if (self.is_paged() and self.page_document is self._fixed_link_document
                and picture.sheet and self.record is picture.sheet[0]):
            return self._fixed_text_cache.get(picture.sheet[1])
        return None

    def _fixed_link_motion(self, controller, x, y):
        picture = controller.get_widget()
        link = self.fixed_link_at(picture, x, y)
        tip = None if link is None else (link.url or str(self.book.chapters[link.page].title))
        if tip != picture.get_tooltip_text():
            picture.set_tooltip_text(tip)
        left, top, width, height = self.fixed_visible_bounds(picture)
        text_mode = (self.fixed_text_layout(picture) is not None
                     and not self.document_area_selection.get_active()
                     and left <= x < left + width and top <= y < top + height)
        name = "pointer" if tip else "text" if text_mode else None
        cursor = picture.get_cursor()
        if (cursor.get_name() if cursor else None) != name:
            picture.set_cursor_from_name(name) if name else picture.set_cursor(None)

    def _clear_fixed_link_press(self):
        self._fixed_link_press = None

    def _fixed_link_pressed(self, gesture, count, x, y):
        self._clear_fixed_link_press()
        if (count != 1 or self.document_area_selection.get_active()
                or gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK):
            return
        picture = gesture.get_widget()
        link = self.fixed_link_at(picture, x, y)
        if link is not None:
            self._fixed_link_press = picture, picture.sheet, link, x, y

    def _fixed_link_clicked(self, gesture, count, x, y):
        pressed = self._fixed_link_press
        self._clear_fixed_link_press()
        picture = gesture.get_widget()
        if (count != 1 or pressed is None or pressed[0] is not picture
                or pressed[1] is not picture.sheet or self.selected_fixed_text()
                or self.document_area_selection.get_active()
                or gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK
                or max(abs(x - pressed[3]), abs(y - pressed[4])) >= 3):
            return
        link = self.fixed_link_at(picture, x, y)
        if link is None or link != pressed[2]:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.follow_fixed_link(link, picture.sheet[1])

    def follow_fixed_link(self, link, source_page):
        self.close_fixed_link_preview()
        if link.url:
            if document_web_link(link.url):
                Gtk.show_uri(self, link.url, Gdk.CURRENT_TIME)
        elif link.page is not None and 0 <= link.page < len(self.book.chapters):
            point = (link.left, link.top) if link.left is not None or link.top is not None else None
            self.jump_to_link(link.page, 0, source_page=source_page, point=point)

    def fixed_context_link(self, x, y):
        if not self.is_paged() or self.selected_fixed_text() or self.document_area_selection.get_active():
            return None
        for picture in self.sheet_widgets:
            if picture.get_mapped():
                ok, box = picture.compute_bounds(self.reader_scroll)
                if ok:
                    link = self.fixed_link_at(picture, x-box.get_x(), y-box.get_y())
                    if link is not None:
                        return picture, picture.sheet, link, x, y
        return None

    def close_fixed_link_preview(self):
        current = self._fixed_preview
        if current is not None:
            self._fixed_preview = None
            pop, token = current
            token.cancel()
            pop.popdown()
            if pop.get_parent() is not None:
                pop.unparent()

    def show_fixed_link_preview(self, context):
        picture, sheet, link, x, y = context
        if (picture.sheet is not sheet or not self.is_paged()
                or sheet[0] is not self.record or link.page is None):
            return GLib.SOURCE_REMOVE
        self.close_fixed_link_preview()
        document = self.page_document
        token = OperationToken()
        title = _("Page {page} of {pages}").format(page=link.page+1, pages=document.page_count)
        pop = Gtk.Popover(has_arrow=False)
        pop.set_parent(self.reader_scroll)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = round(x), round(y), 1, 1
        pop.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10,
                      margin_bottom=10, margin_start=10, margin_end=10)
        label = Gtk.Label(label=title)
        label.add_css_class("heading")
        box.append(label)
        notice = Gtk.Label(label=_("Loading page {page}…").format(page=link.page+1), wrap=True)
        box.append(notice)
        image = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        image.set_size_request(320, 220)
        image.set_visible(False)
        box.append(image)
        actions = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        close = Gtk.Button(label=_("Close"))
        follow = Gtk.Button(label=_("Open"))
        follow.add_css_class("suggested-action")
        close.connect("clicked", lambda *_: self.close_fixed_link_preview())
        follow.connect("clicked", lambda *_: self.follow_fixed_link(link, sheet[1])
                       if self.page_document is document else self.close_fixed_link_preview())
        actions.append(close)
        actions.append(follow)
        box.append(actions)
        pop.set_child(box)
        current = pop, token
        self._fixed_preview = current

        def closed(*_args):
            if self._fixed_preview is current:
                self._fixed_preview = None
            token.cancel()
            def detach():
                if pop.get_parent() is not None:
                    pop.unparent()
                return GLib.SOURCE_REMOVE
            GLib.idle_add(detach)

        pop.connect("closed", closed)
        pop.popup()

        def render():
            with native_process_cancellation(token):
                from .document_layout import page_layout
                layout = page_layout(*document.page_size(link.page), fit_width=850, fit_height=850)
                token.check()
                px, py, rgb = document.screen_rgb(link.page, fit_width=layout.raster_fit_width, scale=1)
                token.check()
                # Show a readable crop around a precise target; page-only
                # destinations use the whole sheet. Never alter source data.
                pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(rgb),
                    GdkPixbuf.Colorspace.RGB, False, 8, px, py, 3*px)
                intrinsic = document.page_rotation(link.page) if hasattr(document, "page_rotation") else 0
                if link.left is not None or link.top is not None:
                    a,b = rotate_point(link.left if link.left is not None else .5,
                                       link.top if link.top is not None else .5, intrinsic)
                    w,h = min(px, 680), min(py, 430)
                    u = max(0, min(px-w, round(a*px-w*.2)))
                    v = max(0, min(py-h, round(b*py-h*.2)))
                    pixbuf = pixbuf.new_subpixbuf(u,v,w,h)
                return pixbuf

        def ready(future):
            if self._fixed_preview is not current or token.cancelled or self.page_document is not document:
                return GLib.SOURCE_REMOVE
            try:
                pixbuf = future.result()
                image.set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))
            except Exception:
                notice.set_label(_("Could not load page {page}").format(page=link.page+1))
            else:
                notice.set_visible(False)
                image.set_visible(True)
            return GLib.SOURCE_REMOVE

        self._fixed_preview_executor.submit(render).add_done_callback(lambda future: GLib.idle_add(ready, future))
        return GLib.SOURCE_REMOVE

    def fixed_horizontal_fraction(self):
        adjustment = self.reader_scroll.get_hadjustment()
        distance = max(0, adjustment.get_upper() - adjustment.get_page_size())
        return adjustment.get_value() / distance if distance else 0

    def apply_fixed_view(self):
        pending = self._fixed_pending_view
        if pending is None:
            return
        if isinstance(pending, dict):
            if "box" in pending or "text_boxes" in pending:
                self.center_region(pending)
            return
        horizontal, point = pending
        hadjustment = self.reader_scroll.get_hadjustment()
        if point is None:
            end = max(0, hadjustment.get_upper() - hadjustment.get_page_size())
            hadjustment.set_value(end * horizontal)
            return
        slot = self._layout_page_anchor - self.chapter_index
        if not 0 <= slot < len(self._fixed_page_rotations):
            return
        picture = self.document_pictures[slot]
        found, bounds = picture.compute_bounds(self.document_canvas)
        if not found or bounds.get_width() <= 0 or bounds.get_height() <= 0:
            return
        x, y = point
        rotation = (self._fixed_page_rotations[slot] + self._fixed_link_rotation) % 360
        rotated_x, rotated_y = rotate_point(x or 0, y or 0, rotation)
        left, top, width, height = self.fixed_picture_bounds(picture)
        vertical = self.reader_scroll.get_vadjustment()
        horizontal_supplied, vertical_supplied = (y, x) if rotation in (90, 270) else (x, y)
        hadjustment.set_value(bounds.get_x() + left + rotated_x * width
                              if horizontal_supplied is not None else 0)
        if vertical_supplied is not None:
            vertical.set_value(bounds.get_y() + top + rotated_y * height)
