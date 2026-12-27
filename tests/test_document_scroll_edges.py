"""Regression coverage for vertical arrow transitions at document page edges."""
import unittest
from unittest.mock import Mock

from malferma_libro.keyboard_ui import KeyboardNavigationMixin


class DocumentScrollEdgeKeysTest(unittest.TestCase):
    def reader(self, *, at_edge=False, strip=False):
        reader = Mock()
        reader.is_paged.return_value = True
        reader.reading_navigation_has_focus.return_value = True
        reader._document_ready = True
        reader._document_render_pending = False
        reader._restoring = False
        reader._auto_scroll_tick = None
        reader._strip = {} if strip else None
        reader.document_scroll_at_edge.return_value = at_edge
        return reader

    def press(self, reader, key):
        return KeyboardNavigationMixin.handle_reader_navigation(reader, key, frozenset())

    def test_down_at_bottom_turns_forward(self):
        reader = self.reader(at_edge=True)
        self.assertTrue(self.press(reader, "Down"))
        reader.turn_document_scroll_edge.assert_called_once_with(1)
        reader.queue_document_scroll.assert_not_called()

    def test_up_at_top_turns_backward(self):
        reader = self.reader(at_edge=True)
        self.assertTrue(self.press(reader, "Up"))
        reader.turn_document_scroll_edge.assert_called_once_with(-1)
        reader.queue_document_scroll.assert_not_called()

    def test_in_page_motion_and_strip_remain_smooth(self):
        for reader in (self.reader(), self.reader(at_edge=True, strip=True)):
            self.assertTrue(self.press(reader, "Down"))
            reader.queue_document_scroll.assert_called_once_with(32., cap=96.)
            reader.turn_document_scroll_edge.assert_not_called()

    def test_pending_render_does_not_skip(self):
        reader = self.reader(at_edge=True)
        reader._document_render_pending = True
        self.assertTrue(self.press(reader, "Down"))
        reader.turn_document_scroll_edge.assert_not_called()

if __name__ == "__main__":
    unittest.main()
