"""Initial sizes are role-based and bounded by monitor geometry."""
from types import SimpleNamespace
import unittest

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
