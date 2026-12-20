import unittest

from malferma_libro.print_plan import Options, impose, page_range


class PrintPlanTests(unittest.TestCase):
    def test_booklet_folds_and_pads_without_loss(self):
        self.assertEqual(impose(range(8), True), [(7, 0), (1, 6), (5, 2), (3, 4)])
        self.assertEqual(impose(range(5), True), [(None, 0), (1, None), (None, 2), (3, 4)])
        for n in range(1, 100):
            sides = impose(range(n), True)
            self.assertEqual(len(sides) % 2, 0)
            folded = [s[i % 2 == 0] for i, s in enumerate(sides)]
            folded.extend(s[i % 2] for i, s in reversed(list(enumerate(sides))))
            self.assertEqual(folded, list(range(n)) + [None] * (-n % 4))

    def test_range_validation(self):
        self.assertEqual(page_range("1-2, 2,5 – 6", 6), [0, 1, 4, 5])
        for bad in ("", "2–1", "3,0", "-1", "7", "a", "1,", "1-9000000"):
            with self.assertRaises(ValueError):
                page_range(bad, 6)

    def test_sheet_sizes(self):
        for name in ("A3", "A4", "A5", "Letter"):
            width, height = Options(paper=name).size
            self.assertGreater(height, width)
            self.assertEqual(Options(paper=name, landscape=True).size, (height, width))
            self.assertEqual(Options(paper=name, booklet=True).size, (height, width))
