"""Initial sizes are role-based and bounded by monitor geometry."""
import unittest
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
from malferma_libro.dialog_ui import dialog_size


class DialogSizeTest(unittest.TestCase):
    def parent(self, width, height):
        monitor = SimpleNamespace(get_geometry=lambda: SimpleNamespace(width=width, height=height))
        surface = SimpleNamespace(get_display=lambda: SimpleNamespace(get_monitor_at_surface=lambda _: monitor))
        return SimpleNamespace(get_surface=lambda: surface)

    def test_role_defaults(self):
        for role, size in {"compact": (480, -1), "editor": (560, 520),
                           "converter": (900, 640), "workspace": (720, 640), "preview": (920, 680)}.items():
            self.assertEqual(dialog_size(role), size)

    def test_small_monitor_clamps_large_preview(self):
        self.assertEqual(dialog_size("converter", self.parent(680, 420)), (632, 324))
        self.assertEqual(dialog_size("preview", self.parent(680, 420)), (632, 324))

    def test_compact_height_follows_content(self):
        self.assertEqual(dialog_size("compact", self.parent(430, 340)), (382, -1))

    def test_unrealized_parent_preserves_default(self):
        parent = SimpleNamespace(get_surface=lambda: None)
        self.assertEqual(dialog_size("workspace", parent), (720, 640))

    def test_desktop_work_area_takes_precedence_over_monitor_size(self):
        parent = self.parent(1280, 800)
        monitor = parent.get_surface().get_display().get_monitor_at_surface(None)
        monitor.get_workarea = lambda: SimpleNamespace(x=36, y=40, width=740, height=490)
        self.assertEqual(dialog_size("converter", parent), (740, 490))
        self.assertEqual(dialog_size("compact", parent), (480, -1))

    def test_compositor_limit_is_in_logical_pixels(self):
        from malferma_libro.dialog_ui import fit_size

        self.assertEqual(fit_size((1080, 760), (820, 540)), (820, 540))
        self.assertEqual(fit_size((440, 350), (820, 540)), (440, 350))
        self.assertEqual(fit_size((900, 600), (0, 450)), (900, 450))

    def test_scale_and_monitor_changes_clamp_only_normal_windows(self):
        from unittest.mock import Mock, patch

        from malferma_libro.dialog_ui import fit_window

        events = {}
        window = Mock(_libro_fit=False)
        surface = window.get_surface.return_value
        window.connect.side_effect = surface.connect.side_effect = events.__setitem__
        window.get_default_size.return_value = (1080, 760)
        window.is_maximized.return_value = window.is_fullscreen.return_value = False
        monitor = surface.get_display.return_value.get_monitor_at_surface.return_value
        monitor.get_workarea.return_value = SimpleNamespace(width=1200, height=800)
        fit_window(window)
        events["realize"](window)
        window.set_default_size.assert_not_called()
        request = Mock()
        request.get_bounds.return_value = (840, 500)
        with patch("malferma_libro.dialog_ui.GLib.idle_add", side_effect=lambda callback: callback()):
            events["compute-size"](surface, request)
            window.set_default_size.assert_called_once_with(840, 500)
            monitor.get_workarea.return_value = SimpleNamespace(width=760, height=460)
            events["notify::scale-factor"](window, None)
            window.set_default_size.assert_called_with(760, 460)
            window.is_maximized.return_value = True
            window.set_default_size.reset_mock()
            events["enter-monitor"](surface, monitor)
            window.set_default_size.assert_not_called()
