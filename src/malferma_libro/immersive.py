"""Fullscreen reading chrome policy and a lazily loaded GTK integration.

Coordinates and toolbar sizes are GTK logical units. Importing this module
does not initialize GTK, a display, fonts, or accessibility infrastructure.
"""

from dataclasses import dataclass, replace
import math
import time


@dataclass(frozen=True)
class HeaderContext:
    fullscreen: bool = False
    windowed: bool = False
    reading: bool = False
    has_book: bool = False
    enabled: bool = True
    toolbar_focus: bool = False
    popup: bool = False
    dialog: bool = False
    gesture: bool = False

    @property
    def active(self):
        return (self.fullscreen or self.windowed) and self.reading and self.has_book and self.enabled

    @property
    def protected(self):
        return self.toolbar_focus or self.popup or self.dialog or self.gesture


class HeaderVisibility:
    """Reveal bars at the edge or during an interaction, without an idle delay."""

    def __init__(self, top_edge=8.0):
        self.top_edge = top_edge
        self.revealed = True
        self.pointer_at_edge = False
        self.pointer_in_header = False

    def sync(self, context, now):
        self.revealed = (not context.active or context.protected or self.pointer_at_edge
                         or self.pointer_in_header)
        return self.revealed

    def motion(self, y, header_height, context, now):
        if not math.isfinite(y) or not math.isfinite(header_height):
            return self.sync(context, now)
        self.pointer_at_edge = 0 <= y <= self.top_edge
        self.pointer_in_header = self.revealed and 0 <= y <= max(0, header_height)
        return self.sync(context, now)

    def leave(self, context, now):
        self.pointer_at_edge = False
        self.pointer_in_header = False
        return self.sync(context, now)

    def keyboard(self, context, now):
        self.revealed = True
        return True


class ImmersiveMixin:
    """Automatically hide each unpinned reading bar in fullscreen.

    The host provides ``toolbar_view``, ``header``, ``stack``, ``book``,
    ``library.settings``, and its ordinary GTK Window methods. Call
    :meth:`sync_immersive` after fullscreen, section, or preference changes.
    """

    def init_immersive(self):
        from gi.repository import Gdk, GLib, Gtk

        self._immersive_gtk = (Gdk, GLib, Gtk)
        self._immersive_policy = HeaderVisibility()
        self._immersive_footer_policy = HeaderVisibility()
        self._immersive_source = None
        self._immersive_focus_source = None
        self._immersive_focus_attempts = 0
        self._immersive_closed = False
        self._immersive_motion = Gtk.EventControllerMotion()
        self._immersive_motion.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._immersive_motion.connect("enter", self._immersive_pointer_motion)
        self._immersive_motion.connect("motion", self._immersive_pointer_motion)
        self._immersive_motion.connect("leave", self._immersive_pointer_leave)
        self.add_controller(self._immersive_motion)
        self._immersive_keys = Gtk.EventControllerKey()
        self._immersive_keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._immersive_keys.connect("key-pressed", self._immersive_key_pressed)
        self.add_controller(self._immersive_keys)
        self._immersive_focus_handler = self.connect("notify::focus-widget", self.sync_immersive)
        self._immersive_focus_visible_handler = self.connect("notify::focus-visible", self.sync_immersive)
        self._immersive_active_handler = self.connect("notify::is-active", self.sync_immersive)
        self.sync_immersive()

    @staticmethod
    def _immersive_descendant(widget, ancestor):
        return widget is not None and (widget is ancestor or widget.is_ancestor(ancestor))

    def _immersive_visible_popup(self):
        _gdk, _glib, Gtk = self._immersive_gtk
        # In a narrow window the search and document controls are reparented
        # from the header into the second toolbar row. The popup must still
        # protect its anchor when the pointer leaves the main window for it.
        pending = [self.top_bars, self.reader_footer, self.reading_context_popover]
        while pending:
            widget = pending.pop()
            if not widget.get_visible():
                continue
            if isinstance(widget, Gtk.Popover):
                return True
            child = widget.get_first_child()
            while child is not None:
                pending.append(child)
                child = child.get_next_sibling()
        return False

    def _immersive_visible_dialog(self):
        _gdk, _glib, Gtk = self._immersive_gtk
        windows = Gtk.Window.get_toplevels()
        for index in range(windows.get_n_items()):
            window = windows.get_item(index)
            if window is self or not window.get_visible():
                continue
            parent = window.get_transient_for()
            seen = set()
            while parent is not None and id(parent) not in seen:
                if parent is self:
                    return True
                seen.add(id(parent))
                parent = parent.get_transient_for()
        return False

    def _immersive_contexts(self):
        settings = self.library.settings
        focus = self.get_focus()
        fullscreen = self.is_fullscreen()
        windowed = settings.get("auto_hide_windowed", False)
        context = HeaderContext(
            fullscreen=fullscreen,
            windowed=windowed,
            reading=self.stack.get_visible_child_name() == "reader",
            has_book=self.book is not None,
            enabled=settings.get("auto_hide_header", True) if fullscreen else windowed,
            # Clicking the fullscreen button leaves ordinary input focus on
            # it after the pointer moves into the book. Only visible keyboard
            # focus should pin the header open for navigation.
            toolbar_focus=((self._immersive_descendant(focus, self.top_bars)
                            and focus.has_visible_focus())
                           or self._immersive_focus_source is not None),
            gesture=bool(getattr(self, "_mouse_active", False)),
        )
        _gdk, _glib, Gtk = self._immersive_gtk
        footer = replace(
            context,
            enabled=(settings.get("auto_hide_footer", True) if fullscreen else windowed)
                    and self.reader_footer.get_visible(),
            toolbar_focus=((self._immersive_descendant(focus, self.reader_footer) and focus.has_visible_focus())
                           or bool(self.page_scale.get_state_flags() & Gtk.StateFlags.ACTIVE)),
        )
        if not (context.active or footer.active):
            return context, footer
        interaction = {
            "popup": self._immersive_visible_popup(),
            "dialog": (self._immersive_visible_dialog()
                       or getattr(self, "_native_chooser", None) is not None
                       or bool(getattr(getattr(self, "_portal_chooser", None), "active", False))),
        }
        return replace(context, **interaction), replace(footer, **interaction)

    def _immersive_render(self):
        # Collapse each bar in one allocation. No overlay or intermediate
        # heights while GTK is reflowing text or fitting a document page.
        self.top_bars.set_visible(self._immersive_policy.revealed)
        self.bottom_bars.set_visible(self._immersive_footer_policy.revealed)

    def sync_immersive(self, *_args):
        if not hasattr(self, "_immersive_policy") or self._immersive_closed:
            return
        contexts = self._immersive_contexts()
        now = time.monotonic()
        self._immersive_policy.sync(contexts[0], now)
        self._immersive_footer_policy.sync(contexts[1], now)
        self._immersive_render()
        self._immersive_schedule(contexts)

    def _immersive_schedule(self, contexts):
        _gdk, GLib, _gtk = self._immersive_gtk
        if self._immersive_source is not None:
            GLib.source_remove(self._immersive_source)
            self._immersive_source = None
        if any(context.active and policy.revealed for context, policy in
               zip(contexts, (self._immersive_policy, self._immersive_footer_policy))):
            # A short check while visible also notices a dialog/popover closing
            # without a focus-widget change. Hidden and normal windows do not
            # poll, and no callback accesses a closed window.
            self._immersive_source = GLib.timeout_add(250, self._immersive_tick)

    def _immersive_tick(self):
        _gdk, GLib, _gtk = self._immersive_gtk
        self._immersive_source = None
        self.sync_immersive()
        return GLib.SOURCE_REMOVE

    def _immersive_pointer_motion(self, _controller, _x, y):
        if self._immersive_closed:
            return
        if not (self.is_fullscreen() or self.library.settings.get("auto_hide_windowed")):
            return
        if (not self._immersive_policy.revealed and not self._immersive_footer_policy.revealed
                and self._immersive_policy.top_edge < y < self.get_height() - self._immersive_footer_policy.top_edge):
            return
        contexts = self._immersive_contexts()
        now = time.monotonic()
        # Before the first allocation after reveal, use the configured size.
        top = self.top_bars.get_height() or self.library.settings["reader_header_height"]
        bottom = self.bottom_bars.get_height() or self.library.settings["reader_footer_height"]
        self._immersive_policy.motion(y, top, contexts[0], now)
        self._immersive_footer_policy.motion(self.get_height() - y, bottom, contexts[1], now)
        self._immersive_render()
        self._immersive_schedule(contexts)

    def _immersive_pointer_leave(self, _controller):
        if self._immersive_closed:
            return
        contexts = self._immersive_contexts()
        now = time.monotonic()
        self._immersive_policy.leave(contexts[0], now)
        self._immersive_footer_policy.leave(contexts[1], now)
        self._immersive_render()
        self._immersive_schedule(contexts)

    def _immersive_key_pressed(self, _controller, key, _code, state):
        Gdk, _glib, _gtk = self._immersive_gtk
        if key in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            contexts = self._immersive_contexts()
            now = time.monotonic()
            self._immersive_policy.keyboard(contexts[0], now)
            self._immersive_footer_policy.keyboard(contexts[1], now)
            self._immersive_render()
            self._immersive_schedule(contexts)
        return False

    def reveal_header_for_keyboard(self):
        if not hasattr(self, "_immersive_policy") or self._immersive_closed:
            return False
        _gdk, GLib, Gtk = self._immersive_gtk
        # F10 is handled before GTK's own keyboard bindings. Mark this explicit
        # keyboard navigation so it receives the usual visible focus rectangle.
        self.set_focus_visible(True)
        contexts = self._immersive_contexts()
        self._immersive_policy.keyboard(contexts[0], time.monotonic())
        self._immersive_render()
        # child_focus follows GTK's normal direction and skips hidden or
        # insensitive controls; F10 does not depend on a particular layout.
        if not self.header.child_focus(Gtk.DirectionType.TAB_FORWARD):
            # A native revealer may not map its controls until the next frame.
            # Keep the bar protected while keyboard focus waits for that frame.
            if self._immersive_focus_source is None:
                self._immersive_focus_attempts = 0
                self._immersive_focus_source = GLib.timeout_add(40, self._immersive_focus_header)
        self._immersive_schedule(self._immersive_contexts())
        return True

    def _immersive_focus_header(self):
        _gdk, GLib, Gtk = self._immersive_gtk
        if self._immersive_closed:
            self._immersive_focus_source = None
            return GLib.SOURCE_REMOVE
        self._immersive_focus_attempts += 1
        if self.header.child_focus(Gtk.DirectionType.TAB_FORWARD) or self._immersive_focus_attempts >= 10:
            self._immersive_focus_source = None
            self.sync_immersive()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def close_immersive(self):
        if not hasattr(self, "_immersive_policy") or self._immersive_closed:
            return
        self._immersive_closed = True
        _gdk, GLib, _gtk = self._immersive_gtk
        if self._immersive_source is not None:
            GLib.source_remove(self._immersive_source)
            self._immersive_source = None
        if self._immersive_focus_source is not None:
            GLib.source_remove(self._immersive_focus_source)
            self._immersive_focus_source = None
        self.disconnect(self._immersive_focus_handler)
        self.disconnect(self._immersive_focus_visible_handler)
        self.disconnect(self._immersive_active_handler)
        self.remove_controller(self._immersive_motion)
        self.remove_controller(self._immersive_keys)
