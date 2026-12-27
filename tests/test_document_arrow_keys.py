"""Regression coverage for the format-specific navigation key routing."""
import unittest
from unittest.mock import Mock

from malferma_libro.keyboard_ui import KeyboardNavigationMixin


class DocumentArrowKeysTest(unittest.TestCase):
    def reader(self, paged=True):
        reader = Mock()
        reader.is_paged.return_value = paged
        reader.reading_navigation_has_focus.return_value = True
        reader._document_ready = True
        reader._document_render_pending = False
        reader._restoring = False
        reader._auto_scroll_tick = None
        return reader

    def press(self, reader, key, modifiers=()):
        return KeyboardNavigationMixin.handle_reader_navigation(reader, key, frozenset(modifiers))

    def test_vertical_document_arrows_scroll(self):
        for key, step in (("Down", 32.), ("Up", -32.), ("KP_Down", 32.), ("KP_Up", -32.)):
            with self.subTest(key=key):
                reader = self.reader()
                self.assertTrue(self.press(reader, key))
                reader.queue_document_scroll.assert_called_once_with(step, cap=96.)
                reader.manual_scroll.assert_called_once_with(keep_auto_scroll=True)
                reader.move_reading_spread.assert_not_called()

    def test_horizontal_and_page_keys_still_turn(self):
        for key, direction in (("Left", -1), ("Right", 1), ("Page_Up", -1), ("Page_Down", 1)):
            with self.subTest(key=key):
                reader = self.reader()
                self.assertTrue(self.press(reader, key))
                reader.move_reading_spread.assert_called_once_with(direction)
                reader.queue_document_scroll.assert_not_called()

    def test_modified_keys_and_open_popovers_are_not_intercepted(self):
        reader = self.reader()
        self.assertFalse(self.press(reader, "Down", {"shift"}))
        reader.reading_navigation_has_focus.return_value = False
        self.assertFalse(self.press(reader, "Up"))
        reader.queue_document_scroll.assert_not_called()
        reader.move_reading_spread.assert_not_called()

    def test_pending_render_does_not_scroll(self):
        reader = self.reader()
        reader._document_render_pending = True
        self.assertTrue(self.press(reader, "Down"))
        reader.queue_document_scroll.assert_not_called()
        reader.move_reading_spread.assert_not_called()


if __name__ == "__main__":
    unittest.main()
