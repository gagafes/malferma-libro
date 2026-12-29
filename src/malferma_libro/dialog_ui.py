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


def action_menu(owner, items, *, arrow=True):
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
    popover = Gtk.Popover(child=scroll, has_arrow=arrow)
    popover.add_css_class("libro-actions")

    def fit(*_args):
        scroll.set_max_content_height(min(440, max(120, owner.get_height() - 112)))

    fit()
    popover.connect("map", fit)
    return popover
