"""Frame retention, direction changes and low-memory policy."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from malferma_libro import view_cache


class CacheTests(unittest.TestCase):
    def test_budget_and_geometry(self):
        cache = view_cache.Frames()
        texture = SimpleNamespace(get_width=lambda: 10, get_height=lambda: 10)
        result = ([(texture, None, 0)], "", "")
        self.assertIsNone(cache.select(("A", 800, 0), 0))
        for page in range(5):
            cache.remember(page, result, 1600)
        self.assertEqual(list(cache.items), [2, 3, 4])
        self.assertIs(cache.select(("A", 800, 0), 4), result)
        self.assertIs(cache.select(("A", 800, 0), 3), result)
        self.assertEqual(cache.direction, -1)
        cache.remember(2, result, 800)
        self.assertEqual(list(cache.items), [3, 2])
        for change in (("A", 800, 90), ("A", 720, 90), ("B", 720, 90)):
            self.assertIsNone(cache.select(change, 2))
            cache.remember(2, result, 800)
        cache.remember(0, result, 100)
        self.assertFalse(cache.items)

    def test_pressure_and_unavailable_metrics(self):
        for mib, expected in [(256, 8), (900, 16), (4096, 32), (None, 16)]:
            with patch.object(view_cache, "_sample", 0), patch.object(view_cache, "_budget", 0), \
                    patch.object(view_cache.Path, "read_text") as read:
                if mib:
                    read.return_value = f"MemAvailable: {mib*1024} kB"
                else:
                    read.side_effect = OSError()
                for _ in range(2):
                    self.assertEqual(view_cache.raster_budget(), expected * view_cache.MIB)
                read.assert_called_once()

    def test_simultaneous_standby_jobs_use_the_same_sample(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        reading, release = Event(), Event()

        def sample(*args, **kwargs):
            reading.set()
            release.wait(2)
            return "MemAvailable: 4194304 kB"

        with patch.object(view_cache, "_sample", 0), patch.object(view_cache, "_budget", 0), \
                patch.object(view_cache.Path, "read_text", side_effect=sample) as read, \
                ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(view_cache.raster_budget)
            self.assertTrue(reading.wait(2))
            second = pool.submit(view_cache.raster_budget)
            release.set()
            self.assertEqual(first.result(), second.result())
            read.assert_called_once()
