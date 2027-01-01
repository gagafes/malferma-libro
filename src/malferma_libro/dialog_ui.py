"""Common appearance and initial sizes for application-owned GTK windows."""

from gi.repository import GLib, Gtk

# Logical pixels, not device pixels. Heights of short dialogs follow content.
DIALOG_SIZES = {
    "compact": (480, -1),
    "editor": (560, 520),
    "converter": (900, 640),
    "workspace": (720, 640),
    "preview": (920, 680),
}


def monitor_bounds(monitor):
    # GdkX11Monitor exposes the desktop work area excluding panels. Wayland
    # supplies the compositor's usable bounds through GdkToplevel::compute-size.
    workarea = getattr(monitor, "get_workarea", None)
    if workarea:
        area = workarea()
        if area.width > 0 and area.height > 0:
            return area.width, area.height
    area = monitor.get_geometry()
    return max(1, area.width - 48), max(1, area.height - 96)


def fit_size(size, bounds):
    return tuple(min(value, limit) if limit > 0 else value
                 for value, limit in zip(size, bounds, strict=True))


def dialog_size(role, parent=None):
    """Fit the initial size to the parent's monitor without imposing a minimum."""
    size = DIALOG_SIZES[role]
    surface = parent.get_surface() if parent is not None else None
    if surface is not None:
        monitor = surface.get_display().get_monitor_at_surface(surface)
        if monitor is not None:
            size = fit_size(size, monitor_bounds(monitor))
    return size


def fit_window(window):
    """Clamp only oversized windows. Leave placement and tiling to the desktop."""
    if getattr(window, "_libro_fit", False):
        return
    window._libro_fit = True
    # GI needs the optional backend namespace for X11Monitor.get_workarea.
    if "X11" in window.get_display().__class__.__name__:
        import importlib

        import gi

        try:
            gi.require_version("GdkX11", "4.0")
            importlib.import_module("gi.repository.GdkX11")
        except (ImportError, ValueError):
            pass
    pending = 0
    bounds = (0, 0)

    def resize():
        nonlocal pending
        pending = 0
        surface = window.get_surface()
        if surface is None or window.is_maximized() or window.is_fullscreen():
            return GLib.SOURCE_REMOVE
        monitor = surface.get_display().get_monitor_at_surface(surface)
        if monitor is None:
            return GLib.SOURCE_REMOVE
        size = tuple(window.get_default_size())
        limits = fit_size(monitor_bounds(monitor), bounds)
        fitted = fit_size(size, limits)
        if fitted != size:
            window.set_default_size(*fitted)
        return GLib.SOURCE_REMOVE

    def schedule(*_args):
        nonlocal pending
        if not pending:
            pending = GLib.idle_add(resize)

    def compute(_surface, request):
        nonlocal bounds
        available = tuple(request.get_bounds())
        if available != bounds:
            bounds = available
            schedule()

    def realize(widget):
        surface = widget.get_surface()
        surface.connect("enter-monitor", schedule)
        surface.connect("compute-size", compute)
        resize()

    window.connect("realize", realize)
    window.connect("notify::scale-factor", schedule)


def style_dialog(window, role):
    """Apply one chrome and size policy; leave ownership and responses intact."""
    fit_window(window)
    window.add_css_class("libro-dialog")
    window.add_css_class("libro-dialog-" + role)
    window.set_default_size(*dialog_size(role, window.get_transient_for()))
    # Native message prompts, About, Preferences, and Shortcuts retain their
    # specialized header structures. Ordinary titled dialogs share HeaderBar.
    if (isinstance(window, Gtk.Dialog) and not isinstance(window, Gtk.MessageDialog)
            and window.get_titlebar() is None):
        window.set_titlebar(Gtk.HeaderBar())
    titlebar = window.get_titlebar()
    if isinstance(titlebar, Gtk.HeaderBar):
        titlebar.add_css_class("libro-bar")
    return window


def overflow_hint(label):
    """Show plain text only when the current allocation hides some of it."""
    label.set_has_tooltip(True)
    label.connect("query-tooltip", _show_overflow_hint)
    return label


def _show_overflow_hint(label, _x, _y, _keyboard, tooltip):
    if not label.get_layout().is_ellipsized():
        return False
    tooltip.set_text(label.get_text())
    return True


def action_menu(owner, items):
    """Align application actions and keep the last action reachable on short screens."""
    child = items.get_first_child()
    while child:
        if isinstance(child, Gtk.Button):
            if not child.has_css_class("destructive-action"):
                child.add_css_class("flat")
            content = child.get_child()
            if isinstance(content, Gtk.Box):
                content.set_halign(Gtk.Align.START)
                content = content.get_last_child()
            if isinstance(content, Gtk.Label):
                content.set_xalign(0)
                content.set_wrap(True)
                content.set_max_width_chars(32)
        child = child.get_next_sibling()
    scroll = Gtk.ScrolledWindow(child=items, propagate_natural_height=True,
                                propagate_natural_width=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    popover = Gtk.Popover(has_arrow=False, child=scroll)
    popover.add_css_class("libro-actions")

    def fit(*_args):
        scroll.set_max_content_height(min(440, max(120, owner.get_height() - 112)))

    fit()
    popover.connect("map", fit)
    return popover
