"""Lazy inline book illustrations and a native, keyboard-accessible viewer.

Only nearby images are decoded. The worker pool, resident pixel budget and
generation checks keep large books and rapid chapter changes inexpensive.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from bisect import bisect_left, bisect_right
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import groupby
import weakref

from .illustrations import TextImageOffsets, decode_illustration
from .live_i18n import localized as _
from .textlayout import first_strong_direction


_picture_type = None


def _sized_picture(**properties):
    """Keep device pixels from becoming a GTK widget's logical natural size."""
    from gi.repository import Gtk

    global _picture_type
    if _picture_type is None:
        class IllustrationPicture(Gtk.Picture):
            __gtype_name__ = "MalfermaIllustrationPicture"

            def do_measure(self, orientation, _for_size):
                width, height = getattr(self, "display_size", (1, 1))
                size = width if orientation == Gtk.Orientation.HORIZONTAL else height
                return size, size, -1, -1

            def set_display_size(self, width, height):
                self.display_size = width, height
                self.queue_resize()

        _picture_type = IllustrationPicture
    return _picture_type(**properties)


@dataclass
class _InlineWidget:
    reference: object
    anchor: object
    button: object
    picture: object
    placeholder: object
    target: tuple = (0, 0)
    rendered_target: tuple = (0, 0)
    failed: bool = False
    copies: list = field(default_factory=list)


class IllustrationUIMixin:
    _ILLUSTRATION_WORKERS = 2
    _ILLUSTRATION_MEMORY_PIXELS = 12_000_000
    _ILLUSTRATION_RESIDENT_LIMIT = 64
    _ILLUSTRATION_PREFETCH_LIMIT = 8

    def init_illustration_ui(self):
        from gi.repository import Gtk, Pango
        from .page_text_view import FIGURE_KEEP_TAG

        self._caption_text = self.buffer.create_tag(
            "illustration-caption", style=Pango.Style.ITALIC, indent=0,
            pixels_above_lines=2, pixels_below_lines=8, justification=Gtk.Justification.LEFT)
        self._caption_image = self.buffer.create_tag("illustration-captioned-image", indent=0,
                                                     pixels_below_lines=0,
                                                     justification=Gtk.Justification.CENTER)
        self._caption_keep = self.buffer.create_tag(FIGURE_KEEP_TAG)
        self._caption_gap = self.buffer.create_tag("illustration-caption-gap", invisible=True)
        self._illustrations_closed = False
        self._illustration_generation = 0
        self._illustration_viewer_generation = 0
        self._illustration_items = []
        self._illustration_anchor_offsets = []
        self._illustration_resident = OrderedDict()
        self._illustration_running = {}
        self._illustration_scan_source = None
        self._illustration_layout_key = None
        self._has_metadata_captions = False
        self._illustration_viewer = None
        self._illustration_viewer_state = None
        self._reader_image_offsets = TextImageOffsets(0, ())
        self._illustration_executor = ThreadPoolExecutor(
            max_workers=self._ILLUSTRATION_WORKERS, thread_name_prefix="illustration")
        adjustment = self.reader_scroll.get_vadjustment()
        self.text_view.connect("map", self.schedule_illustration_scan)
        self._illustration_adjustment_handlers = [adjustment.connect(
            signal, self.schedule_illustration_scan) for signal in ("changed", "value-changed")]

    def clear_chapter_illustrations(self):
        """Release widgets before the caller replaces the chapter's buffer."""
        self._illustration_generation += 1
        self._close_illustration_viewer()
        for item in self._illustration_items:
            for control in (item.button, *(control for control, _picture, _placeholder in item.copies)):
                if (view := control.get_parent()) is not None:
                    view.remove(control)
        self._illustration_items.clear()
        self._illustration_anchor_offsets.clear()
        self._illustration_resident.clear()
        self._illustration_layout_key = None
        self._has_metadata_captions = False
        # Do not forget running futures: rapid navigation must not enqueue an
        # unbounded number of stale image decodes behind the two workers.
        self._reader_image_offsets = TextImageOffsets(0, ())

    @staticmethod
    def _illustration_caption_label(text):
        from gi.repository import Gtk, Pango

        label = Gtk.Label(label=text, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                          max_width_chars=72, xalign=0,
                          justify=Gtk.Justification.LEFT)
        label.set_direction(Gtk.TextDirection.RTL if first_strong_direction(text) == "rtl"
                            else Gtk.TextDirection.LTR)
        label.add_css_class("illustration-metadata-caption")
        return label

    def illustration_widgets(self, reference):
        from gi.repository import Gtk, Pango
        from .app import accessible_label, bind

        picture = _sized_picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
        picture.set_can_target(False)
        placeholder = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
        placeholder.set_pixel_size(32)
        placeholder.add_css_class("dim-label")
        stack = Gtk.Stack()
        stack.add_named(placeholder, "placeholder")
        stack.add_named(picture, "picture")
        stack.set_visible_child_name("placeholder")
        content = stack
        if reference.caption_text:
            stack.set_halign(Gtk.Align.CENTER)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            content.append(stack)
            caption = self._illustration_caption_label(reference.caption_text)
            caption.set_lines(4)
            caption.set_ellipsize(Pango.EllipsizeMode.END)
            content.append(caption)
        control = Gtk.Button(child=content, has_frame=False)
        control.add_css_class("flat")
        caption = reference.alt or reference.caption_text or _("Illustration")
        accessible_label(control, caption)
        bind(control, tooltip_text=caption)
        bind(picture, alternative_text=caption)
        control.connect("clicked", lambda _button: self.open_illustration(reference))
        return control, picture, placeholder

    def sync_illustration_columns(self):
        views = [view for scroll, view in self.extra_text_columns if scroll.get_child() is view and scroll.get_visible()]
        for item in self._illustration_items:
            while len(item.copies) > len(views):
                control, _picture, _placeholder = item.copies.pop()
                control.get_parent().remove(control)
            for view in views[len(item.copies):]:
                control, picture, placeholder = self.illustration_widgets(item.reference)
                view.add_child_at_anchor(control, item.anchor)
                item.copies.append((control, picture, placeholder))
                width, height = getattr(item.picture, "display_size", (1, 1))
                picture.set_display_size(width, height)
                picture.get_parent().set_size_request(width, height)
                if item.reference.caption_text and self._illustration_layout_key:
                    control.get_child().get_last_child().set_size_request(self._illustration_layout_key[0], -1)
                self.paint_inline_picture(item, control, picture, placeholder, item.picture.get_paintable())

    @staticmethod
    def paint_inline_picture(item, control, picture, placeholder, texture):
        from .app import accessible_label, bind

        if item.failed:
            placeholder.set_from_icon_name("image-missing-symbolic")
            accessible_label(control, _("Illustration unavailable"))
            bind(control, tooltip_text=_("Illustration unavailable"))
        picture.set_paintable(texture)
        picture.get_parent().set_visible_child_name("placeholder" if texture is None else "picture")

    def paint_inline_illustration(self, item, texture):
        for control, picture, placeholder in ((item.button, item.picture, item.placeholder), *item.copies):
            self.paint_inline_picture(item, control, picture, placeholder, texture)

    def set_chapter_illustrations(self, images, text, display_inserts=()):
        text_length = self._reader_image_offsets.text_length
        references = sorted((image for image in images
                             if 0 <= image.offset <= text_length), key=lambda image: image.offset)[:2048]
        # Cosmetic paragraph breaks are positions in the display buffer only;
        # the source markers, bookmarks and search still count book characters.
        inserts = []
        self._has_metadata_captions = any(reference.caption_text for reference in references)
        for offset, entries in groupby(references, key=lambda reference: reference.offset):
            group = tuple(entries)
            if (any(r.caption and offset == r.caption[1] for r in group)
                    or (group[0].caption_text and offset and text[offset - 1] != "\n")):
                inserts.append((offset, None))
            for index, reference in enumerate(group):
                if index and (reference.caption_text or group[index - 1].caption_text):
                    inserts.append((offset, None))
                inserts.append((offset, reference))
            if (any(r.caption and offset == r.caption[0] for r in group)
                    or (group[-1].caption_text and offset < text_length and text[offset] != "\n")):
                inserts.append((offset, None))
        extra_runs = [(offset, len(content)) for offset, content in display_inserts]
        extra_runs.extend((x, 1) for x in self._soft_breaks)
        self._reader_image_offsets = TextImageOffsets(text_length, [offset for offset, _reference in inserts],
                                                      extra_runs)
        inserts.extend(display_inserts)
        inserts.sort(key=lambda pair: pair[0])
        added = 0
        for offset, reference in inserts:
            offset += self._reader_prefix_length + added + bisect_left(self._soft_breaks, offset)
            position = self.buffer.get_iter_at_offset(offset)
            if reference is None or isinstance(reference, str):
                content = "\n" if reference is None else reference
                self.buffer.insert(position, content)
                added += len(content)
                continue
            anchor = self.buffer.create_child_anchor(position)
            added += 1
            control, picture, placeholder = self.illustration_widgets(reference)
            item = _InlineWidget(reference, anchor, control, picture, placeholder)
            self.text_view.add_child_at_anchor(control, anchor)
            self._illustration_items.append(item)
            self._illustration_anchor_offsets.append(offset)
        self._style_illustration_captions(text)
        self.sync_illustration_columns()
        self.update_illustration_layout()
        self.schedule_illustration_scan()

    def _style_illustration_captions(self, text):
        for item in self._illustration_items:
            if not (item.reference.caption or item.reference.caption_text):
                continue
            anchor = self.buffer.get_iter_at_child_anchor(item.anchor)
            after_anchor = anchor.copy()
            after_anchor.forward_char()
            if anchor.starts_line() and after_anchor.ends_line():
                self.buffer.apply_tag(self._caption_image, anchor, after_anchor)
            if not item.reference.caption:
                continue
            start, end = item.reference.caption
            # Do not let a before-image display newline become part of the
            # caption range. It lives on the presentation side of the mapping.
            begin = self.reader_iter_at_offset(start, after_images=True)
            finish = self.reader_iter_at_offset(end)
            self.buffer.apply_tag(self._caption_text, begin, finish)
            offset = item.reference.offset
            if 0 <= start - offset <= 2 and not text[offset:start].strip():
                if text[offset:start] == "\n\n":
                    self.buffer.apply_tag(self._caption_gap,
                                          self.reader_iter_at_offset(start - 1),
                                          self.reader_iter_at_offset(start))
                self.buffer.apply_tag(self._caption_keep, anchor, finish)
            elif 0 <= offset - end <= 2 and not text[end:offset].strip():
                self.buffer.apply_tag(self._caption_keep, begin, after_anchor)

    def update_illustration_layout(self):
        from gi.repository import Gtk
        from .page_text_view import display_scale

        if self._illustrations_closed or not self._illustration_items:
            return
        width = max(24, self.text_view.get_width() - self.text_view.get_left_margin()
                    - self.text_view.get_right_margin() - 24)
        scale = max(1, display_scale(self.text_view))
        height = self.text_view.get_height() if self._has_metadata_captions else 0
        key = width, scale, height, self.library.settings["font_size"] if height else 0
        if key == self._illustration_layout_key:
            return
        self._illustration_layout_key = key
        for item in self._illustration_items:
            image = item.reference.image
            widgets = ((item.button, item.picture, item.placeholder), *item.copies)
            if item.reference.caption_text:
                for control, _picture, _placeholder in widgets:
                    control.get_child().get_last_child().set_size_request(width, -1)
            max_height = 900
            if height > 0 and item.reference.caption_text:
                label = item.button.get_child().get_last_child()
                caption_height = label.measure(Gtk.Orientation.VERTICAL, width)[1]
                max_height = min(max_height, max(24, height - caption_height - 24))
            factor = min(1.0, width / max(1, image.width), max_height / max(1, image.height))
            logical_width = max(1, round(image.width * factor))
            logical_height = max(1, round(image.height * factor))
            for _control, picture, _placeholder in widgets:
                picture.set_display_size(logical_width, logical_height)
                picture.get_parent().set_size_request(logical_width, logical_height)
            # Each thumbnail is at most 4 MP; the cache also has a total budget.
            pixel_factor = min(scale, 2048 / logical_width, 2048 / logical_height)
            # Keep the last successful raster visible and charged to the cache
            # until a replacement at this size is ready on the GTK thread.
            item.target = (min(image.width, max(1, round(logical_width * pixel_factor))),
                           min(image.height, max(1, round(logical_height * pixel_factor))))
        self.schedule_illustration_scan()

    def schedule_illustration_scan(self, *_args):
        from gi.repository import GLib

        if self._illustrations_closed or self._illustration_scan_source is not None:
            return
        if not self._illustration_items and self._illustration_viewer_state is None:
            return
        self._illustration_scan_source = GLib.timeout_add(50, self._scan_illustrations)

    def _nearby_illustrations(self):
        if not self._illustration_items or not self.text_view.get_mapped():
            return []
        rectangle = self.text_view.get_visible_rect()
        columns = 1 + sum(scroll.get_visible() for scroll, _view in self.extra_text_columns)
        positions = []
        for y in (max(0, rectangle.y - rectangle.height),
                  rectangle.y + rectangle.height * (columns + 1)):
            _found, iterator, _trailing = self.text_view.get_iter_at_position(rectangle.x, y)
            positions.append(iterator.get_offset())
        first = max(0, bisect_left(self._illustration_anchor_offsets, positions[0]) - 1)
        last = min(len(self._illustration_items),
                   bisect_right(self._illustration_anchor_offsets, positions[1]) + 1)
        # Reserve space for visible illustrations before prefetching offscreen
        # ones. Many small images may fit on a single display line.
        top = self.text_view.display_line_start(rectangle.x, rectangle.y)
        bottom = self.text_view.display_line_start(
            rectangle.x, rectangle.y + max(0, rectangle.height * columns - 1))
        if not self.text_view.forward_display_line(bottom):
            bottom = self.buffer.get_end_iter()
        lo = bisect_left(self._illustration_anchor_offsets, top.get_offset())
        hi = bisect_left(self._illustration_anchor_offsets, bottom.get_offset())
        _found, middle, _trailing = self.text_view.get_iter_at_position(
            rectangle.x, rectangle.y + rectangle.height * columns // 2)
        candidates = sorted(range(min(first, lo), max(last, hi)), key=lambda index:
                            (not lo <= index < hi,
                             abs(self._illustration_anchor_offsets[index] - middle.get_offset())))
        result, pixels = [], 0
        for index in candidates:
            if not lo <= index < hi and len(result) >= self._ILLUSTRATION_PREFETCH_LIMIT:
                break
            width, height = self._illustration_items[index].target
            cost = width * height
            if pixels + cost <= self._ILLUSTRATION_MEMORY_PIXELS:
                result.append(index)
                pixels += cost
                if len(result) == self._ILLUSTRATION_RESIDENT_LIMIT:
                    break
        return result

    def _scan_illustrations(self):
        self._illustration_scan_source = None
        if self._illustrations_closed:
            return False
        nearby = self._nearby_illustrations()
        keep = set(nearby)
        # During reparenting the view can briefly have no viewport. The map
        # signal resumes work, and changing chapters clears the cache itself.
        if nearby:
            for index in tuple(self._illustration_resident):
                if index not in keep:
                    self._evict_illustration(index)
        state = self._illustration_viewer_state
        if state is not None and not state["requested"]:
            if len(self._illustration_running) < self._ILLUSTRATION_WORKERS:
                state["requested"] = True
                self._decode_illustration(("viewer", self._illustration_viewer_generation),
                                          state["image"], 4096, 4096)
        for index in nearby:
            if len(self._illustration_running) >= self._ILLUSTRATION_WORKERS:
                break
            item = self._illustration_items[index]
            request = ("inline", self._illustration_generation, index, item.target)
            if (item.failed or (index in self._illustration_resident and item.rendered_target == item.target)
                    or request in self._illustration_running.values()):
                continue
            self._decode_illustration(request, item.reference.image, *item.target)
        return False

    def _decode_illustration(self, request, image, width, height):
        from gi.repository import GLib

        future = self._illustration_executor.submit(decode_illustration, image, width, height)
        self._illustration_running[future] = request
        host = weakref.ref(self)

        def completed(result):
            owner = host()
            if owner is not None and not owner._illustrations_closed:
                GLib.idle_add(owner._finish_illustration, result)

        future.add_done_callback(completed)

    def _finish_illustration(self, future):
        from gi.repository import Gdk
        from .app import bind

        request = self._illustration_running.pop(future, None)
        if request is None or self._illustrations_closed:
            return False
        try:
            pixbuf = future.result()
        except Exception:
            pixbuf = None
        if request[0] == "viewer":
            if request[1] == self._illustration_viewer_generation:
                state = self._illustration_viewer_state
                if state is not None:
                    if pixbuf is not None:
                        state["picture"].set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))
                        state["save_button"].set_sensitive(True)
                    else:
                        bind(self._illustration_viewer, title=_("Illustration unavailable"))
        elif request[1] == self._illustration_generation:
            index, target = request[2:]
            item = self._illustration_items[index]
            if item.target == target:
                if pixbuf is None and index in self._illustration_resident:
                    # Preserve a usable fallback if a resize decode failed.
                    item.rendered_target = target
                elif pixbuf is None:
                    item.failed = True
                    self.paint_inline_illustration(item, None)
                elif index in self._nearby_illustrations():
                    pixels = pixbuf.get_width() * pixbuf.get_height()
                    self._illustration_resident.pop(index, None)
                    while self._illustration_resident and (
                            sum(self._illustration_resident.values()) + pixels
                            > self._ILLUSTRATION_MEMORY_PIXELS):
                        self._evict_illustration(next(iter(self._illustration_resident)))
                    self.paint_inline_illustration(item, Gdk.Texture.new_for_pixbuf(pixbuf))
                    item.rendered_target = target
                    self._illustration_resident[index] = pixels
        self.schedule_illustration_scan()
        return False

    def _evict_illustration(self, index):
        self._illustration_resident.pop(index, None)
        item = self._illustration_items[index]
        self.paint_inline_illustration(item, None)

    def open_illustration(self, reference):
        from gi.repository import Adw, Gdk, Gtk
        from .app import accessible_label, bind, button

        if self._illustrations_closed:
            return
        self._close_illustration_viewer()
        from .dialog_ui import style_dialog
        window = Adw.Window(transient_for=self, modal=True)
        style_dialog(window, "preview")
        bind(window, title=_("Illustration"))
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)
        picture = _sized_picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN,
                                 halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        bind(picture, alternative_text=reference.alt or reference.caption_text or _("Illustration"))
        scroller = Gtk.ScrolledWindow(has_frame=False)
        scroller.set_child(picture)
        overlay = Adw.ToastOverlay(child=scroller)
        toolbar.set_content(overlay)
        caption = None
        if reference.caption_text:
            caption = self._illustration_caption_label(reference.caption_text)
            caption.set_selectable(True)
            caption.set_margin_start(12)
            caption.set_margin_end(12)
            caption.set_margin_top(6)
            caption.set_margin_bottom(6)
            caption_scroll = Gtk.ScrolledWindow(child=caption, max_content_height=144,
                                                propagate_natural_height=True,
                                                hscrollbar_policy=Gtk.PolicyType.NEVER)
            toolbar.add_bottom_bar(caption_scroll)
        window.set_content(toolbar)
        percentage = Gtk.Label(label="100 %")
        header.pack_end(percentage)
        save_button = button(_("Save"), self._choose_illustration_destination,
                             tooltip=_("Save illustration…"), icon="document-save-symbolic")
        save_button.set_sensitive(False)
        header.pack_end(save_button)
        from .print_ui import print_image
        header.pack_end(button(_("Print"), lambda _: print_image(self, window, reference),
                               compact=True, icon="document-print-symbolic"))
        number = next((index for index, item in enumerate(self._illustration_items, 1)
                       if item.reference is reference), 1)
        state = {"image": reference.image, "picture": picture, "scroller": scroller, "caption": caption,
                 "zoom": 1.0, "fit": True, "size": None, "requested": False,
                 "percentage": percentage, "tick": None, "overlay": overlay,
                 "save_button": save_button, "save_chooser": None, "save_cancel": None,
                 "save_stem": f"illustration-{self.chapter_index + 1}-{number}"}
        self._illustration_viewer = window
        self._illustration_viewer_state = state
        for icon, caption, callback in (
                ("zoom-out-symbolic", _("Zoom out"), lambda *_: self._zoom_illustration(1 / 1.25)),
                ("zoom-in-symbolic", _("Zoom in"), lambda *_: self._zoom_illustration(1.25)),
                ("zoom-fit-best-symbolic", _("Fit to window"), self._fit_illustration)):
            control = Gtk.Button(icon_name=icon)
            bind(control, tooltip_text=caption)
            accessible_label(control, caption)
            control.connect("clicked", callback)
            header.pack_start(control)

        def key_pressed(_controller, keyval, _keycode, modifiers):
            if keyval == Gdk.KEY_Escape:
                window.close()
                return True
            if modifiers & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
                return False
            if (Gdk.keyval_to_lower(keyval) == Gdk.KEY_s
                    and modifiers & Gdk.ModifierType.CONTROL_MASK
                    and not modifiers & Gdk.ModifierType.SHIFT_MASK):
                self._choose_illustration_destination()
                return True
            if keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self._zoom_illustration(1.25)
            elif keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self._zoom_illustration(1 / 1.25)
            elif keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
                self._fit_illustration()
            else:
                return False
            return True

        controller = Gtk.EventControllerKey()
        controller.connect("key-pressed", key_pressed)
        window.add_controller(controller)
        window.connect("close-request", self._illustration_viewer_closed)
        state["tick"] = scroller.add_tick_callback(self._illustration_viewer_tick)
        window.present()
        self.schedule_illustration_scan()

    def _choose_illustration_destination(self, *_args):
        from gi.repository import Adw, Gio, GLib, Gtk, Pango
        from .app import bind, translated
        from .dialog_ui import style_dialog

        state = self._illustration_viewer_state
        if state is None or not state["save_button"].get_sensitive():
            return
        image = state["image"]
        suffix = {"png": "png", "jpeg": "jpg", "webp": "webp"}[image.kind]
        window = self._illustration_viewer
        chooser = translated(Gtk.FileChooserNative, title=_("Save illustration…"), transient_for=window,
                             modal=True, action=Gtk.FileChooserAction.SAVE,
                             accept_label=_("Save"), cancel_label=_("Cancel"))
        chooser.set_current_name(f'{state["save_stem"]}.{suffix}')
        state["save_chooser"] = chooser
        state["save_button"].set_sensitive(False)

        def completed(file, result, _user_data):
            try:
                file.replace_contents_finish(result)
            except GLib.Error as error:
                if state is self._illustration_viewer_state:
                    dialog = translated(Gtk.MessageDialog, transient_for=window, modal=True,
                                        destroy_with_parent=True, message_type=Gtk.MessageType.ERROR,
                                        text=_("Could not save the illustration."))
                    style_dialog(dialog, "compact")
                    details = Gtk.Label(label=error.message, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                        max_width_chars=42, selectable=True, xalign=0)
                    dialog.get_message_area().append(details)
                    bind(dialog.add_button(str(_("Close")), Gtk.ResponseType.CLOSE), label=_("Close"))
                    dialog.set_default_response(Gtk.ResponseType.CLOSE)
                    dialog.connect("response", lambda alert, _response: alert.destroy())
                    dialog.present()
            else:
                if state is self._illustration_viewer_state:
                    caption = _("Illustration saved.")
                    state["overlay"].add_toast(bind(Adw.Toast.new(str(caption)), title=caption))
            finally:
                state["save_cancel"] = None
                if state is self._illustration_viewer_state:
                    state["save_button"].set_sensitive(True)

        def selected(dialog, response):
            file = dialog.get_file() if response == Gtk.ResponseType.ACCEPT else None
            state["save_chooser"] = None
            dialog.destroy()
            if state is not self._illustration_viewer_state:
                return
            if file is None:
                state["save_button"].set_sensitive(True)
                return
            # The save chooser confirms existing targets. Write the validated
            # book image, not the scaled viewer texture or a re-encoded copy.
            # Replace a selected symlink itself instead of following its target.
            state["save_cancel"] = Gio.Cancellable()
            file.replace_contents_bytes_async(
                GLib.Bytes.new(image.data), None, False, Gio.FileCreateFlags.REPLACE_DESTINATION,
                state["save_cancel"], completed, None,
            )

        chooser.connect("response", selected)
        chooser.show()

    def _zoom_illustration(self, factor):
        state = self._illustration_viewer_state
        if state is not None and state["size"] is not None:
            state["fit"] = False
            state["zoom"] = min(8.0, max(0.02, state["zoom"] * factor))
            self._size_illustration_viewer()

    def _fit_illustration(self, *_args):
        if self._illustration_viewer_state is not None:
            self._illustration_viewer_state["fit"] = True
            self._size_illustration_viewer()

    def _illustration_viewer_tick(self, widget, _clock):
        state = self._illustration_viewer_state
        if state is None:
            return False
        size = widget.get_width(), widget.get_height()
        if size != state["size"]:
            self._size_illustration_viewer()
        return True

    def _size_illustration_viewer(self):
        state = self._illustration_viewer_state
        if state is None:
            return
        image, scroller = state["image"], state["scroller"]
        width, height = scroller.get_width(), scroller.get_height()
        # A frame tick can precede GTK's first allocation. Keep waiting rather
        # than fitting the image into a fictitious one-pixel viewport.
        if width <= 24 or height <= 24:
            return
        state["size"] = width, height
        if state["fit"]:
            state["zoom"] = min(1.0, (width - 24) / max(1, image.width),
                                (height - 24) / max(1, image.height))
        zoom = state["zoom"]
        state["picture"].set_display_size(min(32768, max(1, round(image.width * zoom))),
                                          min(32768, max(1, round(image.height * zoom))))
        state["percentage"].set_label(f"{round(zoom * 100)} %")

    def _illustration_viewer_closed(self, window):
        state = self._illustration_viewer_state
        if window is self._illustration_viewer:
            if state is not None and state["tick"] is not None:
                state["scroller"].remove_tick_callback(state["tick"])
            self._illustration_viewer_generation += 1
            self._illustration_viewer = None
            self._illustration_viewer_state = None
            if state is not None:
                if state["save_chooser"] is not None:
                    state["save_chooser"].destroy()
                    state["save_chooser"] = None
                if state["save_cancel"] is not None:
                    state["save_cancel"].cancel()
        return False

    def _close_illustration_viewer(self):
        window = self._illustration_viewer
        if window is not None:
            self._illustration_viewer_closed(window)
            window.destroy()

    def close_illustration_ui(self):
        from gi.repository import GLib

        self._illustrations_closed = True
        if self._illustration_scan_source is not None:
            GLib.source_remove(self._illustration_scan_source)
            self._illustration_scan_source = None
        adjustment = self.reader_scroll.get_vadjustment()
        for handler in self._illustration_adjustment_handlers:
            adjustment.disconnect(handler)
        self.clear_chapter_illustrations()
        for future in self._illustration_running:
            future.cancel()
        self._illustration_running.clear()
        self._illustration_executor.shutdown(wait=False, cancel_futures=True)
