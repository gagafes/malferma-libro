"""Interactive link maps for the existing fixed-layout pictures."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Gdk, GLib, Gtk

from .document_links import document_web_link, link_at_point, picture_bounds, rotate_point
from .native_process import native_process_cancellation
from .tasks import OperationToken


class DocumentLinksMixin:
    def init_fixed_links(self):
        self._fixed_link_document = None
        self._fixed_link_cache = OrderedDict()
        self._fixed_link_request = None
        self._fixed_link_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="document-links")
        self._fixed_link_rotation = 0
        self._fixed_page_rotations = ()
        self._fixed_pending_view = None
        for picture in self.document_pictures:
            click = Gtk.GestureClick(button=1)
            click.connect("released", self._fixed_link_clicked)
            picture.add_controller(click)
            motion = Gtk.EventControllerMotion()
            motion.connect("motion", self._fixed_link_motion)
            motion.connect("leave", lambda controller: self._fixed_link_motion(controller, -1, -1))
            picture.add_controller(motion)

    def cancel_fixed_links(self):
        if self._fixed_link_request is not None:
            self._fixed_link_request[2].cancel()
            self._fixed_link_request = None
        for picture in self.document_pictures:
            picture.set_cursor(None)
            picture.set_tooltip_text(None)

    def close_fixed_links(self):
        self.cancel_fixed_links()
        self._fixed_link_executor.shutdown(wait=False, cancel_futures=True)

    def load_fixed_links(self, document, start, count, rotation, page_rotations):
        """Start extracting annotations after the raster is already on screen."""
        self._fixed_link_rotation = rotation
        self._fixed_page_rotations = page_rotations
        if document is not self._fixed_link_document:
            self.cancel_fixed_links()
            self._fixed_link_document = document
            self._fixed_link_cache.clear()
        if not hasattr(document, "page_links"):
            return
        wanted = tuple(range(start, start + count))
        if self._fixed_link_request and self._fixed_link_request[:2] == (document, wanted):
            return
        missing = []
        for page in wanted:
            if page in self._fixed_link_cache:
                self._fixed_link_cache.move_to_end(page)
            else:
                missing.append(page)
        if not missing:
            return
        self.cancel_fixed_links()
        token = OperationToken()
        self._fixed_link_request = request = document, wanted, token

        def load():
            maps = []
            with native_process_cancellation(token):
                for page in missing:
                    token.check()
                    try:
                        maps.append((page, document.page_links(page)))
                    except (OSError, ValueError):
                        maps.append((page, ()))
            return maps

        def deliver(future):
            if self._closing or self._fixed_link_request is not request or self.page_document is not document:
                return GLib.SOURCE_REMOVE
            self._fixed_link_request = None
            try:
                maps = future.result()
            except Exception:
                return GLib.SOURCE_REMOVE
            self._fixed_link_cache.update(maps)
            while len(self._fixed_link_cache) > 16:
                self._fixed_link_cache.popitem(last=False)
            return GLib.SOURCE_REMOVE

        self._fixed_link_executor.submit(load).add_done_callback(lambda future: GLib.idle_add(deliver, future))

    @staticmethod
    def fixed_picture_bounds(picture):
        paintable = picture.get_paintable()
        if paintable is None:
            return 0, 0, 0, 0
        return picture_bounds(picture.get_width(), picture.get_height(),
                              paintable.get_intrinsic_width(), paintable.get_intrinsic_height())

    def fixed_link_at(self, picture, x, y):
        if (not self.is_paged() or not self._document_ready or self._restoring
                or self.page_document is not self._fixed_link_document or not picture.get_visible()):
            return None
        page = self.chapter_index + self.document_pictures.index(picture)
        links = self._fixed_link_cache.get(page, ())
        return link_at_point(links, x, y, self.fixed_picture_bounds(picture), self._fixed_link_rotation)

    def _fixed_link_motion(self, controller, x, y):
        picture = controller.get_widget()
        link = self.fixed_link_at(picture, x, y)
        tip = None if link is None else (link.url or str(self.book.chapters[link.page].title))
        if tip != picture.get_tooltip_text():
            if tip:
                picture.set_cursor_from_name("pointer")
            else:
                picture.set_cursor(None)
            picture.set_tooltip_text(tip)

    def _fixed_link_clicked(self, gesture, count, x, y):
        if count != 1:
            return
        picture = gesture.get_widget()
        link = self.fixed_link_at(picture, x, y)
        if link is None:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        if link.url:
            if document_web_link(link.url):
                Gtk.show_uri(self, link.url, Gdk.CURRENT_TIME)
        elif link.page is not None and 0 <= link.page < len(self.book.chapters):
            point = (link.left, link.top) if link.left is not None or link.top is not None else None
            page = self.chapter_index + self.document_pictures.index(picture)
            self.jump_to_link(link.page, 0, source_page=page, point=point)

    def fixed_horizontal_fraction(self):
        adjustment = self.reader_scroll.get_hadjustment()
        distance = max(0, adjustment.get_upper() - adjustment.get_page_size())
        return adjustment.get_value() / distance if distance else 0

    def apply_fixed_view(self):
        pending = self._fixed_pending_view
        if pending is None:
            return
        if isinstance(pending, dict):
            if "box" in pending:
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
