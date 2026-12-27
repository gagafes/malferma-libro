"""RUN_GUI_TESTS=1 PYTHONPATH=src python3 tests/benchmark_fixed.py file.pdf file.djvu file.cbz

Use a private display and documents with at least four pages. Times include
GTK painting, exclude import and allow 800 ms reading time between turns.
"""
from pathlib import Path
import resource
import sys
import time

from malferma_libro.books import load_book
from test_gui_ui import ReaderInterfaceTests


def benchmark(case, paths):
    window = case.window
    window.page_layout_selector.set_selected(0)
    window.set_default_size(1080, 760)
    context = case.GLib.MainContext.default()

    def pump(seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if until and until():
                return
            if not context.iteration(False):
                time.sleep(.001)
        if until:
            raise TimeoutError("Reader did not settle")

    books = [case.library.import_book(path, load_book(path)) for path in paths]
    window.refresh_library()
    clock = window.get_frame_clock()
    for path, record in zip(paths, books):
        window.stack.set_visible_child_name("library")
        pump(.6)
        for page in [0, 1, 2, 3, 2, 1, 0]:
            times = []

            def painted(*_):
                if (window.record and window.record["id"] == record["id"] and window._document_ready and window.chapter_index == page
                        and window.document_picture.get_mapped() and window.document_picture.get_paintable()):
                    times.append(time.monotonic() - start)

            handler = clock.connect("after-paint", painted)
            start = time.monotonic()
            opening = window.stack.get_visible_child_name() == "library"
            if opening:
                window.open_library_book(record["id"])
            else:
                window.move_reading_spread(page - window.chapter_index)
            pump(12, lambda: times and not window._restoring)
            clock.disconnect(handler)
            print(path.suffix, "open" if opening else "turn", page, round(times[0]*1000), flush=True)
            pump(.8)
        window.continuous_switch.set_active(True)
        pump(12, lambda: window._strip and 1 in window._strip and not window._restoring)
        adjustment = window.reader_scroll.get_vadjustment()
        frames = []

        def tick(*_):
            adjustment.set_value(adjustment.get_value() + 5)
            return True

        handler = clock.connect("after-paint", lambda *_: frames.append(time.monotonic()))
        callback = window.add_tick_callback(tick)
        pump(2)
        window.remove_tick_callback(callback)
        clock.disconnect(handler)
        print(path.suffix, "scroll fps", round(len(frames)/2, 1), "peak reader KiB",
              resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


if __name__ == "__main__":
    ReaderInterfaceTests.setUpClass()
    test = ReaderInterfaceTests()
    try:
        test.setUp()
        benchmark(test, list(map(Path, sys.argv[1:])))
    finally:
        test.doCleanups()
        ReaderInterfaceTests.tearDownClass()
