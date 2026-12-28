"""Preserve boundaries when skipping already-normalized whitespace."""
import unittest
from malferma_libro.books import _clean_positions


class AnchorTests(unittest.TestCase):
    def test_every_boundary_in_mixed_whitespace(self):
        raw = "  A B\nC \tD\r\n  E\n\n\nF\u00a0G "
        positions = {i: i for i in reversed(range(len(raw) + 1))}
        text, offsets = _clean_positions(raw, positions)
        self.assertEqual(text, "A B\nC D\nE\n\nF G")
        for char in 'ABCDEFG':
            self.assertEqual(offsets[raw.index(char)], text.index(char))
        self.assertEqual(offsets[raw.index('\t')], text.index("D"))
        self.assertEqual(offsets[len(raw)], len(text))
        self.assertEqual(sorted(offsets.values()), [offsets[i] for i in range(len(raw) + 1)])

    def test_dense_unchanged_text_with_notes(self):
        text = "Слово и примечание 🍂\n" * 10000 + "Конец"
        markers = {i: i for i in range(0, len(text), 43)}
        markers["note"] = markers[43]
        self.assertEqual(_clean_positions(text, markers), (text, markers))
