"""Common appearance and initial sizes for application-owned GTK windows."""

from gi.repository import Gtk

# Logical pixels, not device pixels. Heights of short dialogs follow content.
DIALOG_SIZES = {
    "compact": (480, -1),
    "editor": (560, 520),
    "converter": (900, 640),
    "workspace": (720, 640),
    "preview": (920, 680),
}


def dialog_size(role, parent=None):
    """Fit the initial size to the parent's monitor without imposing a minimum."""
    width, height = DIALOG_SIZES[role]
    surface = parent.get_surface() if parent is not None else None
    if surface is not None:
        monitor = surface.get_display().get_monitor_at_surface(surface)
        if monitor is not None:
            area = monitor.get_geometry()
            width = min(width, max(240, area.width - 48))
            if height > 0:
                height = min(height, max(180, area.height - 96))
    return width, height


def style_dialog(window, role):
    """Apply one chrome and size policy; leave ownership and responses intact."""
    window.add_css_class("libro-dialog")
    window.add_css_class("libro-dialog-" + role)
    window.set_default_size(*dialog_size(role, window.get_transient_for()))
    # Native message prompts, About, Preferences, and Shortcuts retain their
    # specialized header structures. Ordinary titled dialogs share HeaderBar.
    if isinstance(window, Gtk.Dialog) and not isinstance(window, Gtk.MessageDialog):
        if window.get_titlebar() is None:
            window.set_titlebar(Gtk.HeaderBar())
    titlebar = window.get_titlebar()
    if isinstance(titlebar, Gtk.HeaderBar):
        titlebar.add_css_class("libro-bar")
    return window
