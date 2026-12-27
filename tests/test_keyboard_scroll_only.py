"""The vertical reading keys have one purpose in every format."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from malferma_libro.keyboard_navigation import NAVIGATION_SHORTCUTS, navigation_for
from malferma_libro.keyboard_ui import KeyboardNavigationMixin


class Adjustment:
    def __init__(self, value=100):
        self.value = value

    def get_value(self):
        return self.value

    def get_lower(self):
        return 0.

    def get_upper(self):
        return 1000.

    def get_page_size(self):
        return 300.

    def set_value(self, value):
        self.value = value


class KeyboardScrollTests(unittest.TestCase):
    def make_reader(self, value=100):
        reader = KeyboardNavigationMixin()
        reader.book = SimpleNamespace(chapters=[SimpleNamespace(text="chapter one"),
                                                SimpleNamespace(text="chapter two")])
        reader.chapter_index = 0
        reader._restoring = False
        reader._auto_scroll_tick = None
        reader.reading_navigation_has_focus = lambda **_: True
        reader.is_paged = lambda: False
        reader.manual_scroll = Mock()
        reader.move_reading_spread = Mock()
        reader.display_chapter = Mock()
        reader.queue_progress_save = Mock()
        reader.text_view = SimpleNamespace(continuous_scroll=False, queue_draw=Mock())
        adjustment = Adjustment(value)
        reader.reader_scroll = SimpleNamespace(get_vadjustment=lambda: adjustment)
        return reader, adjustment

    def test_vertical_keys_scroll_not_turn_text_pages(self):
        reader, adjustment = self.make_reader()
        self.assertTrue(reader.handle_reader_navigation("Down", ()))
        self.assertEqual(adjustment.get_value(), 132.)
        self.assertTrue(reader.handle_reader_navigation("Up", ()))
        self.assertEqual(adjustment.get_value(), 100.)
        reader.move_reading_spread.assert_not_called()
        self.assertTrue(reader.text_view.continuous_scroll)

    def test_text_chapter_edges_keep_scroll_direction(self):
        reader, adjustment = self.make_reader(700)
        reader.handle_reader_navigation("Down", ())
        reader.display_chapter.assert_called_once_with(1, 0, auto_scroll=True)
        reader.chapter_index = 1
        adjustment.set_value(0.)
        reader.handle_reader_navigation("Up", ())
        reader.display_chapter.assert_called_with(0, len("chapter one"), auto_scroll=True)
        reader.move_reading_spread.assert_not_called()

    def test_horizontal_arrows_remain_explicit_page_turns(self):
        reader, _ = self.make_reader()
        reader.handle_reader_navigation("Right", ())
        reader.move_reading_spread.assert_called_once_with(1)
        reader.handle_reader_navigation("Left", ())
        reader.move_reading_spread.assert_called_with(-1)

    def test_arrow_descriptions_and_keypad_aliases(self):
        titles = {item.action: item.title for item in NAVIGATION_SHORTCUTS}
        self.assertEqual(titles["line-up"], "Scroll up")
        self.assertEqual(titles["line-down"], "Scroll down")
        self.assertEqual(navigation_for("KP_Up"), "line-up")
        self.assertEqual(navigation_for("KP_Down"), "line-down")


if __name__ == "__main__":
    unittest.main()
