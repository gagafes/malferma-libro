"""Use the same complete display lines for rendering and page turns."""

import math

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk

from .view_cache import raster_budget


HEADING_KEEP_TAG = "reader-heading-with-body"
FIGURE_KEEP_TAG = "reader-figure-with-caption"


def display_scale(widget):
    """GTK 4.12+ exposes the actual surface density on fractional Wayland outputs."""
    native = widget.get_native()
    surface = native.get_surface() if native else None
    if surface is not None and hasattr(surface, "get_scale"):
        return surface.get_scale()
    return widget.get_scale_factor()


def _gradient(stops):
    result = []
    for position, colour in stops:
        stop = Gsk.ColorStop()
        stop.offset = position
        stop.color = colour
        result.append(stop)
    return result


class PageTurn(Gtk.Widget):
    """Clip the old page over the live destination and roll its edge away."""

    def __init__(self, inset):
        super().__init__(can_target=False, visible=False, hexpand=True, vexpand=True)
        self.inset = inset
        self.image = None
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def _freeze(self, image):
        # A WidgetPaintable can replay glyph runs with different antialiasing
        # as the clip shrinks. Rasterize just the outgoing viewport once at
        # display density. Large windows keep the original static paintable.
        scale = display_scale(self)
        if scale <= 1:
            return image
        width, height = image.get_intrinsic_width(), image.get_intrinsic_height()
        pw, ph = math.ceil(width * scale), math.ceil(height * scale)
        if max(pw, ph) > 8192 or pw * ph * 4 > raster_budget():
            return image
        native = self.get_native()
        renderer = native.get_renderer() if native else None
        if not renderer or not renderer.is_realized():
            return image
        try:
            frame = Gtk.Snapshot.new()
            frame.scale(scale, scale)
            image.snapshot(frame, width, height)
            node = frame.to_node()
            if node is None:
                return image
            texture = renderer.render_texture(node, Graphene.Rect().init(0, 0, pw, ph))
            if texture is None:
                return image
            # Keep the fractional last pixel instead of stretching the type.
            frozen = Gtk.Snapshot.new()
            frozen.append_texture(texture, Graphene.Rect().init(0, 0, pw / scale, ph / scale))
            return frozen.to_paintable(Graphene.Size().init(width, height)) or image
        except (TypeError, AttributeError, GLib.Error, RuntimeError, ValueError):
            # Older GI versions cannot marshal all GskRenderNode subtypes.
            return image

    def begin(self, image, direction, paper):
        self.image = self._freeze(image)
        self.direction = direction
        self.progress = 0.0
        self.fold, self.shadow = self.gradients(paper)
        self.set_visible(True)
        self.queue_draw()

    def advance(self, progress):
        self.progress = progress
        self.queue_draw()

    def clear(self):
        self.set_visible(False)
        self.image = None

    @staticmethod
    def gradients(paper):
        base = Gdk.RGBA()
        base.parse(paper)

        def tint(amount, alpha=1.0):
            colour = Gdk.RGBA()
            for channel in ("red", "green", "blue"):
                value = getattr(base, channel)
                setattr(colour, channel, value * (1 - abs(amount)) + max(0, amount))
            colour.alpha = alpha
            return colour

        fold = _gradient([(0, tint(-0.31)), (0.12, tint(-0.08)), (0.49, tint(0.06)),
                          (0.88, tint(0.21)), (0.98, tint(0.35)), (1, tint(-0.14))])
        shadow = _gradient([(0, tint(-1, 0.30)), (0.32, tint(-1, 0.12)), (1, tint(-1, 0))])
        return fold, shadow

    def do_snapshot(self, snapshot):
        if self.image is None:
            return
        width, height = self.get_width(), self.get_height()
        if self.progress <= 0:
            self.image.snapshot(snapshot, width, height)
            return
        # Keep the old page in its original coordinate system. Rotating a
        # clip and applying an inverse transform to the page can resample
        # glyphs and PDF textures differently on every fractional-scale frame.
        lift = math.sin(math.pi * self.progress)
        sign = self.direction
        edge = width * (1 - self.progress if sign > 0 else self.progress)
        depth = min(90, width * 0.10) * lift
        # Hide the straight clip inside the opaque fold, even in portrait
        # windows. Its diagonal may travel at most 40% of the fold per side.
        angle = sign * min(2.4 * lift, math.degrees(math.atan2(0.8 * depth, height)))
        remaining = max(0, width * (1 - self.progress) - depth / 2)
        if remaining > 0:
            left = 0 if sign > 0 else width - remaining
            snapshot.push_clip(Graphene.Rect().init(left, 0, remaining, height))
            self.image.snapshot(snapshot, width, height)
            snapshot.pop()

        # Leave the surrounding frame intact. The raised edge can extend
        # slightly past the paper, but never into the toolbars.
        inset = max(0, min(self.inset, height / 2) - 3 * lift)
        snapshot.push_clip(Graphene.Rect().init(0, inset, width, height - 2 * inset))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(edge, height / 2))
        snapshot.rotate(angle)
        # Mirror the lighting for a backwards turn, keeping text unmirrored.
        if sign < 0:
            snapshot.scale(-1, 1)
        for start, length, stops in ((-depth, depth, self.fold), (0, depth * 0.55, self.shadow)):
            if length > 0.01:
                snapshot.append_linear_gradient(
                    Graphene.Rect().init(start, -height, length, 2 * height),
                    Graphene.Point().init(start, 0), Graphene.Point().init(start + length, 0), stops)
        snapshot.restore()
        snapshot.pop()


class PageTextView(Gtk.TextView):
    whole_lines = False
    continuous_scroll = False

    def display_line_start(self, x, y, *, first=None, height=0):
        _found, iterator, _trailing = self.get_iter_at_position(x, y)
        # When replacing a PDF viewport GTK can report the buffer end for
        # every unallocated row. Even one pixel per paragraph cannot fit
        # that many lines. Avoid querying the tail until GTK lays it out.
        if first is not None and iterator.is_end() and iterator.get_line() - first.get_line() > height:
            return None
        if not self.starts_display_line(iterator):
            self.backward_display_line_start(iterator)
        return iterator

    def page_lines(self):
        """Return the visible text range and clip boundaries in buffer coordinates."""
        visible = self.get_visible_rect()
        top, bottom = visible.y, visible.y + visible.height
        first = self.display_line_start(visible.x, top)
        if visible.height <= 0:
            return first, first, top, bottom
        last = self.display_line_start(visible.x, bottom - 1, first=first, height=visible.height)
        if last is None:
            # Keep GTK's normal viewport clip for this transient frame.
            return first, first.copy(), top, bottom
        if self.whole_lines and not self.continuous_scroll:
            first_position = self.get_iter_location(first)
            last_position = self.get_iter_location(last)
            # A single oversized line (for example an inline illustration)
            # still needs a visible page and must allow a forward turn.
            if first_position.y < top and first.compare(last) < 0:
                top = min(bottom, first_position.y + first_position.height)
                self.forward_display_line(first)
            if last_position.y + last_position.height > bottom and first.compare(last) < 0:
                bottom = max(top, last_position.y)
            elif not self.forward_display_line(last):
                last = self.get_buffer().get_end_iter()
            group = self.keep_group_before_break(first, last, visible.height)
            if group is None:
                group = self.balance_paragraph(first, last)
                if group is not None:
                    # Moving the first body line can strand a preceding title.
                    kept = self.keep_group_before_break(first, group, visible.height)
                    if kept is not None:
                        group = kept
                    elif any(group.has_tag(tag) and not group.starts_tag(tag)
                             for tag in group.get_tags() if tag.props.name in (HEADING_KEEP_TAG, FIGURE_KEEP_TAG)):
                        group = None
            if group is not None:
                return first, group, top, max(top, self.get_iter_location(group).y)
        elif not self.forward_display_line(last):
            last = self.get_buffer().get_end_iter()
        return first, last, top, bottom

    def balance_paragraph(self, first, stop):
        """Keep two lines either side of a split where the viewport allows."""
        if stop.is_end() or stop.starts_line() or stop.compare(first) <= 0:
            return None
        previous = stop.copy()
        self.backward_display_line(previous)
        if previous.compare(first) <= 0 or previous.get_line() != stop.get_line():
            return None
        if previous.starts_line():
            return previous
        following = stop.copy()
        if self.forward_display_line(following) and following.get_line() == stop.get_line():
            return None
        # A three-line paragraph cannot split 2+2. Move all three if there
        # is preceding content, otherwise prefer progress over a blank page.
        earlier = previous.copy()
        self.backward_display_line(earlier)
        if earlier.starts_line() or earlier.compare(first) <= 0:
            return earlier if earlier.compare(first) > 0 else None
        return previous

    def optical_edges(self, first, stop):
        """Find punctuation touching the column, never spacing inside prose."""
        left = self.get_left_margin()
        right = self.get_width() - self.get_right_margin()
        line = first.copy()
        # A stale allocation must not trigger a scan to the end of a chapter.
        for _row in range(min(256, self.get_height())):
            if line.compare(stop) >= 0:
                break
            following = line.copy()
            self.forward_display_line(following)
            if following.compare(line) <= 0:
                break
            end = following.copy()
            for _ in range(4):
                if not end.backward_char() or not end.get_char().isspace():
                    break
            for it, side, marks in ((line, -1, "«“„‘‹(—"), (end, 1, ".,;:!?»”’›)…")):
                if it.get_char() not in marks or it.ends_line():
                    continue
                pos = self.get_iter_location(it)
                if pos.width < 3 or pos.height > 150:
                    continue
                x, y = self.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, pos.x, pos.y)
                gap = x - left if side < 0 else right - x - pos.width
                if gap < -1 or gap > 2:
                    continue
                if any(tag.props.name in ("markdown-code", "footnote") or tag.props.background_set
                       for tag in it.get_tags()):
                    continue
                shift = min(round(pos.width * (0.25 if it.get_char() == "—" else 0.45)),
                            x if side < 0 else self.get_width() - x - pos.width)
                if shift > 0:
                    yield x, y, pos.width, pos.height, shift * side
            line = following

    def snapshot_prose(self, snapshot, first, stop):
        # Reuse a single GTK render for all edge glyphs. This leaves Pango's
        # metrics, selection, hit testing and the canonical text unchanged.
        paper = getattr(self, "paper_colour", None)
        edges = (list(self.optical_edges(first, stop))
                 if paper and not self.get_buffer().get_has_selection() else [])
        if not edges:
            Gtk.TextView.do_snapshot(self, snapshot)
            return
        width, height = self.get_width(), self.get_height()
        frame = Gtk.Snapshot.new()
        Gtk.TextView.do_snapshot(self, frame)
        page = frame.to_paintable(Graphene.Size().init(width, height))
        if page is None:
            Gtk.TextView.do_snapshot(self, snapshot)
            return
        page.snapshot(snapshot, width, height)
        for x, y, w, h, dx in edges:
            snapshot.append_color(paper, Graphene.Rect().init(x, y, w, h))
            snapshot.push_clip(Graphene.Rect().init(x + dx, y, w, h))
            snapshot.save()
            snapshot.translate(Graphene.Point().init(dx, 0))
            page.snapshot(snapshot, width, height)
            snapshot.restore()
            snapshot.pop()

    def keep_group_before_break(self, first, stop, page_height):
        """Keep a fitting heading or figure together without emptying a page."""
        table = self.get_buffer().get_tag_table()
        candidate = None
        for name in (HEADING_KEEP_TAG, FIGURE_KEEP_TAG):
            tag = table.lookup(name)
            if tag is None or not stop.has_tag(tag) or stop.starts_tag(tag):
                continue
            start = stop.copy()
            start.backward_to_tag_toggle(tag)
            if not self.starts_display_line(start):
                self.backward_display_line_start(start)
            if start.compare(first) <= 0:
                continue
            end = stop.copy()
            end.forward_to_tag_toggle(tag)
            end.backward_char()
            line = self.get_iter_location(end)
            if line.y + line.height - self.get_iter_location(start).y > page_height:
                continue
            if candidate is None or start.compare(candidate) < 0:
                candidate = start
        return candidate

    def do_snapshot(self, snapshot):
        # Continuous motion must show the visible part of each line. A
        # whole-line clip makes a tall illustration vanish at either edge.
        if not self.whole_lines or self.continuous_scroll:
            Gtk.TextView.do_snapshot(self, snapshot)
            return
        first, stop, top, bottom = self.page_lines()
        _x, top = self.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, 0, top)
        _x, bottom = self.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, 0, bottom)
        clip = Graphene.Rect().init(0, top, self.get_width(), max(0, bottom - top))
        snapshot.push_clip(clip)
        self.snapshot_prose(snapshot, first, stop)
        snapshot.pop()
