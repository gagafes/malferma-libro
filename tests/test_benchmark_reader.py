"""Offline checks for the native benchmark's fixtures, measurements and gates."""

import json
import shutil
from pathlib import Path
import tempfile
import unittest
import zipfile

from benchmark_reader import (FORMATS, LIMITS, PAGES, SWEEPS, TURNS, distribution,
                              painted, process_tree_rss_kib, violations, write_fixture, write_report)


class PerformanceHarnessTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_fixture_formats_are_deterministic_and_contain_large_text(self):
        for kind in FORMATS:
            with self.subTest(kind=kind):
                if kind == "djvu" and not all(shutil.which(x) for x in ("c44", "djvm", "ddjvu", "djvused")):
                    self.skipTest("DjVuLibre tools required")
                path = self.root / f"fixture.{kind}"
                write_fixture(path)
                self.assertGreater(path.stat().st_size, 0)
                first = path.read_bytes()
                write_fixture(path)
                self.assertEqual(path.read_bytes(), first)
                if kind == "epub":
                    with zipfile.ZipFile(path) as archive:
                        self.assertEqual(archive.namelist()[0], "mimetype")
                        self.assertEqual(archive.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
                        names = [name for name in archive.namelist() if name.startswith("OPS/c")]
                        self.assertEqual(len(names), 8)
                        self.assertGreater(sum(len(archive.read(name)) for name in names), 100000)
                elif kind == "cbz":
                    with zipfile.ZipFile(path) as archive:
                        self.assertEqual(len(archive.namelist()), PAGES)
                        self.assertTrue(all(archive.read(name).startswith(b"\x89PNG\r\n\x1a\n")
                                            for name in archive.namelist()))
                elif kind == "djvu":
                    from malferma_libro.books import load_book
                    doc = load_book(path).djvu_document
                    self.assertEqual(doc.page_count, PAGES)
                    images = [doc.render_page(i, self.root / "page.png", fit_width=200).read_bytes()
                              for i in (0, PAGES - 1, 0)]
                    self.assertEqual(images[0], images[2])
                    self.assertNotEqual(images[0], images[1])
                elif kind == "pdf":
                    self.assertIn(f"/Count {PAGES}".encode(), path.read_bytes())
                    self.assertTrue(path.read_bytes().endswith(b"%%EOF\n"))
                else:
                    self.assertGreater(len(path.read_text(encoding="utf-8")), 100000)

    def test_latency_distribution_uses_nearest_rank_p95(self):
        summary = distribution(list(reversed(range(1, 21))))
        self.assertEqual(summary, {"count": 20, "median_ms": 10.5, "p95_ms": 19, "max_ms": 20})
        for invalid in ([], [float("nan")], [-1], [float("inf")]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                distribution(invalid)

    def test_painted_ignores_frames_until_requested_view_is_ready(self):
        class Clock:
            def connect_after(self, name, handler):
                self.name = name
                self.handler = handler
                return 42

            def disconnect(self, handler):
                self.disconnected = handler

        clock = Clock()
        states = []
        class Window:
            def get_frame_clock(self):
                return clock

        class Context:
            def iteration(self, _blocking):
                states.append(len(states) + 1)
                clock.handler()
                return True

        duration = painted(Window(), Context(), lambda: None, lambda: len(states) >= 2)
        self.assertEqual(states, [1, 2])
        self.assertEqual(clock.name, "after-paint")
        self.assertEqual(clock.disconnected, 42)
        self.assertGreaterEqual(duration, 0)

    def test_painted_requests_frame_when_static_page_settles_without_repaint(self):
        class Clock:
            def connect_after(self, name, handler):
                self.handler = handler
                return 42

            def disconnect(self, handler):
                self.disconnected = handler

        clock = Clock()
        states = []

        class Surface:
            def queue_draw(self):
                states.append("redraw")

        class Window:
            reader_surface = Surface()

            def get_frame_clock(self):
                return clock

        class Context:
            def iteration(self, _blocking):
                if not states:
                    # An earlier paint happens while restoration is pending.
                    clock.handler()
                    states.append("settled")
                elif states[-1] == "redraw":
                    clock.handler()
                    states.append("painted")
                return True

        duration = painted(Window(), Context(), lambda: None, lambda: "settled" in states)
        self.assertEqual(states, ["settled", "redraw", "painted"])
        self.assertEqual(clock.disconnected, 42)
        self.assertGreaterEqual(duration, 0)

    def test_limits_fail_on_bad_or_missing_measurements(self):
        good = {key: limit - 1 for key, limit in LIMITS.items()}
        good["growth_mib"] = -4
        good["turn_count"] = SWEEPS * 2 * TURNS
        self.assertFalse(violations(good))
        for key, limit in LIMITS.items():
            for value in (float("nan"), float("inf"), limit + 1):
                with self.subTest(key=key, value=value):
                    self.assertTrue(violations(dict(good, **{key: value})))
            missing = dict(good)
            del missing[key]
            self.assertTrue(violations(missing))
        self.assertTrue(violations(dict(good, startup_ms=-1)))

    def test_rss_counts_children_of_worker_threads_once(self):
        def process(pid, rss, children):
            root = self.root / str(pid)
            root.mkdir()
            (root / "status").write_text(f"Name:\tfixture\nVmRSS:\t{rss} kB\n", encoding="ascii")
            for thread, ids in children.items():
                folder = root / "task" / str(thread)
                folder.mkdir(parents=True)
                (folder / "children").write_text(ids, encoding="ascii")

        process(10, 100, {10: "20 30", 11: "40 20"})
        process(20, 200, {20: "50"})
        process(30, 300, {})
        process(40, 400, {})
        # Child 50 ended before sampling; do not overcount or fail.
        self.assertEqual(process_tree_rss_kib(10, self.root), 1000)
        with self.assertRaises(FileNotFoundError):
            process_tree_rss_kib(99, self.root)

    def test_report_contains_results_and_retains_failures(self):
        measurements = {key: limit - 1 for key, limit in LIMITS.items()}
        measurements["turn_median_ms"] = 100
        results = [{"format": "epub", "measurements": measurements, "errors": []},
                   {"format": "pdf", "errors": ["timeout"]}]
        write_report(self.root, results)
        report = json.loads((self.root / "performance.json").read_text())
        self.assertEqual(report["results"], results)
        self.assertEqual(report["sweeps"], SWEEPS)
        self.assertEqual(report["turns_per_direction"], TURNS)
        self.assertIn("| EPUB ", (self.root / "performance.md").read_text())
        self.assertIn("| FAIL |", (self.root / "performance.md").read_text())


if __name__ == "__main__":
    unittest.main()
