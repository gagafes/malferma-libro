"""Reproducible, native Linux reader performance and memory smoke benchmark.

Run via make performance-test under Xvfb (see docs/PERFORMANCE.md).
Fixtures are generated locally; each format runs in a fresh GTK process
with an isolated library, home and XDG directories.

SPDX-License-Identifier: GPL-3.0-or-later
"""

import argparse
import html
import json
import math
import os
from pathlib import Path
import platform
import resource
import signal
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
import zlib


FORMATS = ("epub", "fb2", "txt", "pdf", "cbz", "djvu")
FIXED = {"pdf", "cbz", "djvu"}
PAGES = 16
SWEEPS = 3
TURNS = 6
SAMPLE_INTERVAL = .10
MIB = 1024  # /proc and resource report KiB on Linux
WORKER_TIMEOUT = 180
VISUAL_TIMEOUT = 20

# Initial, deliberately generous smoke-test ceilings, not speed targets.
# Shared GitHub runners vary; use the raw measurements to calibrate tighter
# budgets after collecting a baseline. No retry silently removes slow samples.
LIMITS = {
    "startup_ms": 15000,
    "import_ms": 20000,
    "open_ms": 20000,
    "turn_p95_ms": 3000,
    "turn_max_ms": 12000,
    "peak_tree_rss_mib": 1024,
    "peak_main_rss_mib": 1024,
    "growth_mib": 160,
}


def paragraphs():
    prose = ("The reader opens the archive, follows the notes and compares the next page. "
             "Eine kleine Bibliothek bewahrt viele Geschichten. "
             "Читатель открывает книгу и отмечает важный отрывок. "
             "Книжкова полиця зберігає історії для нового читача.")
    return [[f"Section {chapter + 1}, paragraph {number + 1}. {prose}"
             for number in range(450 if chapter == 0 else 120)]
            for chapter in range(8)]


def zip_entry(archive, name, data, compression=zipfile.ZIP_DEFLATED):
    info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    archive.writestr(info, data, compress_type=compression)


def write_epub(path, sections):
    namespace = "http://www.w3.org/1999/xhtml"
    manifest = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
                       for i in range(len(sections)))
    manifest += "".join(f'<item id="art{i}" href="art{i}.png" media-type="image/png"/>'
                        for i in range(len(sections)))
    spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(sections)))
    toc = "".join(f'<li><a href="c{i}.xhtml">Chapter {i + 1}</a></li>'
                  for i in range(len(sections)))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        zip_entry(archive, "mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        zip_entry(archive, "META-INF/container.xml",
                         '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
                         '<rootfiles><rootfile full-path="OPS/book.opf" '
                         'media-type="application/oebps-package+xml"/></rootfiles></container>')
        zip_entry(archive, "OPS/book.opf",
                         '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                         '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                         '<dc:identifier id="id">urn:example:malferma-benchmark</dc:identifier>'
                         '<dc:title>Performance fixture</dc:title><dc:language>en</dc:language>'
                         '<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>'
                         f'<manifest>{manifest}<item id="nav" href="nav.xhtml" '
                         f'media-type="application/xhtml+xml" properties="nav"/></manifest>'
                         f'<spine>{spine}</spine></package>')
        zip_entry(archive, "OPS/nav.xhtml", f'<html xmlns="{namespace}" xmlns:epub="http://www.idpf.org/2007/ops">'
                         f'<head><title>Contents</title></head><body><nav epub:type="toc">'
                         f'<ol>{toc}</ol></nav></body></html>')
        for i, section in enumerate(sections):
            text = "".join(f"<p>{html.escape(paragraph)}</p>" for paragraph in section)
            zip_entry(archive, f"OPS/art{i}.png", comic_png(i, 480, 640), zipfile.ZIP_STORED)
            text += f'<img src="art{i}.png" alt="Plate {i + 1}"/>'
            zip_entry(archive, f"OPS/c{i}.xhtml", f'<html xmlns="{namespace}">'
                             f"<head><title>Chapter {i + 1}</title></head><body>"
                             f"<h1>Chapter {i + 1}</h1>{text}</body></html>")


def write_fb2(path, sections):
    body = "".join(f"<section><title><p>Chapter {i + 1}</p></title>"
                   + "".join(f"<p>{html.escape(text)}</p>" for text in section) + "</section>"
                   for i, section in enumerate(sections))
    path.write_text('<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
                    "<description><title-info><book-title>Performance fixture</book-title>"
                    "<lang>en</lang></title-info></description>"
                    f"<body>{body}</body></FictionBook>", encoding="utf-8")


def write_pdf(path):
    """Printable multi-page vector PDF, no external renderer needed to make it."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(PAGES))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {PAGES} /Kids [{kids}] >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i in range(PAGES):
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                        f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>").encode())
        lines = [f"BT /F1 14 Tf 40 790 Td (Benchmark page {i + 1}) Tj"]
        lines.extend("0 -22 Td (Reading performance and memory benchmark.) Tj" for _ in range(28))
        lines.append("ET 0.2 0.4 0.6 rg 40 50 515 30 re f")
        stream = "\n".join(lines).encode()
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    data.extend("".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode())
    data.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)


def comic_png(index, width=1000, height=1400):
    """Distinct, full-size synthetic raster pages, with a tiny on-disk fixture."""
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))

    colour = bytes((40 + index * 6, 90 + index * 5, 180 - index * 5))
    rows = (b"\x00" + colour * width, b"\x00" + b"\xf1\xf1\xe5" * width)
    pixels = b"".join(rows[(y // 80) % 2] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def write_djvu(path):
    with tempfile.TemporaryDirectory() as work:
        pages = []
        for i in range(PAGES):
            name = f"sheet-{i:02}.djvu"
            rgb = bytes((40 + 10 * i, 75, 135)) * 600
            rows = [rgb if y % 80 < 32 else b"\xee" * 1800 for y in range(800)]
            (Path(work) / "sheet.ppm").write_bytes(b"P6\n600 800\n255\n" + b"".join(rows))
            subprocess.run(["c44", "sheet.ppm", name], cwd=work, check=True, timeout=15)
            pages.append(name)
        subprocess.run(["djvm", "-c", "book.djvu", *pages], cwd=work, check=True, timeout=15)
        path.write_bytes((Path(work) / "book.djvu").read_bytes())


def write_fixture(path):
    kind = path.suffix[1:]
    if kind == "pdf":
        write_pdf(path)
    elif kind == "djvu":
        write_djvu(path)
    elif kind == "cbz":
        with zipfile.ZipFile(path, "w") as archive:
            for index in range(PAGES):
                zip_entry(archive, f"page-{index + 1:02d}.png", comic_png(index), zipfile.ZIP_STORED)
    else:
        sections = paragraphs()
        if kind == "epub":
            write_epub(path, sections)
        elif kind == "fb2":
            write_fb2(path, sections)
        elif kind == "txt":
            path.write_text("\n\n".join(text for section in sections for text in section), encoding="utf-8")
        else:
            raise ValueError(f"Unknown fixture: {kind}")


def process_tree_rss_kib(pid, proc=Path("/proc")):
    """Sum RSS once per process; conservatively includes shared pages.

    Children may be spawned by any thread, and may exit while being sampled.
    This includes Poppler/decoder helpers, not the X server or the CI worker.
    """
    seen = set()
    todo = [pid]
    total = 0
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        root = proc / str(current)
        try:
            status = (root / "status").read_text(encoding="ascii")
        except OSError:
            if current == pid:
                raise
            continue
        rss = next((int(line.split()[1]) for line in status.splitlines()
                    if line.startswith("VmRSS:")), 0)
        if current == pid and rss <= 0:
            raise RuntimeError("Reader RSS unavailable in /proc")
        total += rss
        for path in (root / "task").glob("*/children"):
            try:
                todo.extend(int(child) for child in path.read_text(encoding="ascii").split())
            except (FileNotFoundError, ProcessLookupError):
                pass  # Thread exited while the snapshot was being read.
    return total


class MemorySampler:
    def __init__(self):
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._peak = 0
        self.error = None
        self.thread = threading.Thread(target=self._sample_loop, daemon=True)

    def sample(self):
        value = process_tree_rss_kib(os.getpid())
        with self._lock:
            self._peak = max(value, self._peak)
        return value

    def _sample_loop(self):
        try:
            while not self._stop.is_set():
                self.sample()
                self._stop.wait(SAMPLE_INTERVAL)
        except (OSError, ValueError, RuntimeError) as error:
            self.error = error

    def __enter__(self):
        self.sample()
        self.thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self.thread.join()
        if self.error is not None:
            raise RuntimeError("RSS sampling failed") from self.error

    @property
    def peak_mib(self):
        with self._lock:
            return round(self._peak / MIB, 2)


def distribution(samples):
    if not samples or any(not math.isfinite(value) or value < 0 for value in samples):
        raise ValueError("Missing or invalid latency measurements")
    ordered = sorted(samples)
    return {
        "count": len(ordered),
        "median_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[math.ceil(.95 * len(ordered)) - 1], 2),
        "max_ms": round(ordered[-1], 2),
    }


def violations(measurements):
    """Reject missing/nonfinite data as well as exceeded ceilings."""
    errors = []
    if measurements.get("turn_count") != SWEEPS * 2 * TURNS:
        errors.append("Unexpected number of measured page turns")
    for name, limit in LIMITS.items():
        value = measurements.get(name)
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            errors.append(f"{name}: missing or invalid measurement")
        elif value < 0 and name != "growth_mib":
            errors.append(f"{name}: negative measurement")
        elif value > limit:
            errors.append(f"{name}: {value:.2f} exceeds {limit}")
    return errors


def pump(context, seconds, until=None):
    deadline = time.monotonic() + seconds
    while True:
        if until is not None and until():
            return
        if time.monotonic() >= deadline:
            if until is not None:
                raise TimeoutError("Reader did not paint the requested view")
            return
        if not context.iteration(False):
            time.sleep(.002)


def painted(window, context, action, ready):
    clock = window.get_frame_clock()
    if clock is None:
        raise RuntimeError("GTK window has no frame clock")
    completed = []
    errors = []
    start = time.monotonic()

    def after_paint(*_):
        try:
            if not completed and ready():
                completed.append((time.monotonic() - start) * 1000)
        except Exception as error:
            errors.append(error)

    # Fixed-page restoration can finish in a tick after the raster has
    # already painted. GTK may then have no reason to repaint a static
    # page. Request one real final frame if the settled view is ready but
    # has not yet been observed by after-paint.
    redraw_requested = False

    def finished():
        nonlocal redraw_requested
        if completed or errors:
            return True
        if not redraw_requested and ready():
            redraw_requested = True
            window.reader_surface.queue_draw()
        return False

    handler = clock.connect_after("after-paint", after_paint)
    try:
        action()
        pump(context, VISUAL_TIMEOUT, finished)
        if errors:
            raise errors[0]
        return completed[0]
    finally:
        clock.disconnect(handler)


def run_reader(kind, fixture, metrics):
    # Import the real GUI test harness only inside the isolated worker.
    from test_gui_ui import ReaderInterfaceTests

    case = ReaderInterfaceTests()
    class_ready = False
    with MemorySampler() as sampler:
        try:
            start = time.monotonic()
            ReaderInterfaceTests.setUpClass()
            class_ready = True
            case.setUp()
            metrics["startup_ms"] = round((time.monotonic() - start) * 1000, 2)
            metrics["gtk_version"] = ".".join(str(getattr(case.Gtk, f"get_{part}_version")())
                                              for part in ("major", "minor", "micro"))
            window = case.window
            context = case.GLib.MainContext.default()
            backend = window.get_display().__gtype__.name
            metrics["display"] = backend
            if os.environ.get("GDK_BACKEND") == "wayland" and "wayland" not in backend.lower():
                raise RuntimeError(f"Expected Wayland, got {backend}")
            window.set_default_size(1200, 760)
            window.page_layout_selector.set_selected(1 if kind == "epub" else 0)
            window.turn_animation_selector.set_selected(0)
            pump(context, .35)
            metrics["rss_idle_mib"] = round(sampler.sample() / MIB, 2)

            start = time.monotonic()
            record, book = case.library.import_book_with_content(fixture)
            metrics["import_ms"] = round((time.monotonic() - start) * 1000, 2)
            if book.format.casefold() != kind:
                raise RuntimeError(f"Unexpected parsed format: {book.format}")
            if kind in FIXED:
                if book.page_document is None or book.page_document.page_count != PAGES:
                    raise RuntimeError("Fixed-layout fixture did not load all pages")
                case.library.save_feature(record["id"], "document_continuous", False)
            elif sum(len(ch.text) for ch in book.chapters) < 100000:
                raise RuntimeError("Text fixture was truncated")
            if kind == "epub" and sum(len(c.images) for c in book.chapters) != 8:
                raise RuntimeError("Missing EPUB illustrations")
            del book
            window.refresh_library()
            pump(context, .2)

            def ready():
                if (window.record is None or window.record["id"] != record["id"]
                        or window.stack.get_visible_child_name() != "reader" or window._restoring):
                    return False
                if kind in FIXED:
                    return (window._document_ready and not window._document_render_pending
                            and window._document_resize_source is None
                            and window.document_geometry() == (
                                window._document_view_width, window._document_view_height,
                                window._document_view_scale)
                            and window.document_picture.get_mapped()
                            and window.document_picture.get_paintable() is not None
                            and window.document_picture.sheet is not None
                            and window.document_picture.sheet[1] == window.chapter_index
                            and not window.document_retry.get_visible())
                return (window._text_open_tick is None and window.text_view.get_mapped()
                        and window.buffer.get_char_count() > 0)

            metrics["open_ms"] = round(painted(window, context,
                                               lambda: window.open_library_book(record["id"]), ready), 2)

            def position():
                return (window.chapter_index, 0 if kind in FIXED
                        else window.visible_text_offsets()[0])

            pump(context, .25)
            pump(context, VISUAL_TIMEOUT, ready)
            if window.reading_spread_size() != (2 if kind == "epub" else 1):
                raise RuntimeError("Reader did not adopt the benchmark page layout")

            if kind in FIXED and window.continuous_switch.get_active():
                raise RuntimeError("Fixed-layout reader did not adopt page-turn mode")
            first_position = position()
            times = []
            rss_at_sweep_end = []
            metrics["sweep_end_positions"] = []
            metrics["sweep_end_rss_mib"] = rss_at_sweep_end
            metrics["turn_samples_ms"] = []
            for _ in range(SWEEPS):
                for direction in (1, -1):
                    for _ in range(TURNS):
                        # A resize debounce can start after the previous
                        # frame. Do not send a new turn while the real reader
                        # is still restoring or rendering the current page.
                        pump(context, VISUAL_TIMEOUT, ready)
                        previous = position()

                        def moved():
                            if not ready():
                                return False
                            current = position()
                            if kind in FIXED:
                                return current == (previous[0] + direction, 0)
                            return current > previous if direction > 0 else current < previous

                        try:
                            times.append(painted(window, context,
                                                 lambda: window.move_reading_spread(direction), moved))
                        except TimeoutError as error:
                            details = (f"turn={len(times) + 1}, direction={direction}, "
                                       f"previous={previous}, current={position()}, "
                                       f"restoring={window._restoring}, ready={ready()}")
                            if kind in FIXED:
                                details += (f", document_ready={window._document_ready}, "
                                            f"render_pending={window._document_render_pending}, "
                                            f"resize_pending={window._document_resize_source is not None}, "
                                            f"sheet={window.document_picture.sheet is not None}, "
                                            f"retry={window.document_retry.get_visible()}")
                            raise TimeoutError(details) from error
                        metrics["turn_samples_ms"].append(round(times[-1], 2))
                        pump(context, .08)
                # Compare the same repeatedly visited working set, after the
                # initial cache warm-up, not a cold import with a warm reader.
                pump(context, .4)
                pump(context, VISUAL_TIMEOUT, ready)
                final_position = position()
                metrics["sweep_end_positions"].append(final_position)
                if final_position != first_position:
                    raise RuntimeError(f"Page-turn sweep did not return to {first_position}: {final_position}")
                rss_at_sweep_end.append(round(sampler.sample() / MIB, 2))

            if kind not in FIXED:
                adjustment = window.reader_scroll.get_vadjustment()
                origin = adjustment.get_value()
                # In whole-line mode GTK can realign a fractional line after
                # validating the adjacent column. Target actual display lines
                # and verify the character at the start of every painted frame.
                view = window.text_view
                # FB2 display titles and the first body character share
                # reading offset zero. Use buffer offsets for visual motion.
                def display_position():
                    return window.chapter_index, view.page_lines()[0].get_offset()

                line = view.page_lines()[0]
                targets = [(origin, display_position())]
                for _ in range(12):
                    if not view.forward_display_line(line):
                        raise RuntimeError("Fixture has insufficient scroll range")
                    y = origin + view.get_iter_location(line).y - view.get_visible_rect().y
                    targets.append((y, (window.chapter_index, line.get_offset())))
                if any(a[1] >= b[1] for a, b in zip(targets, targets[1:])):
                    raise RuntimeError("Scroll targets did not advance")
                samples = []
                for target, expected in targets[1:] + targets[-2::-1]:
                    try:
                        samples.append(painted(window, context, lambda y=target: adjustment.set_value(y),
                                               lambda goal=expected: ready() and display_position() == goal))
                    except TimeoutError as exc:
                        raise RuntimeError(f"Scroll expected {expected} at {target}, got "
                                           f"{display_position()} at {adjustment.get_value()}") from exc
                metrics["scroll"] = distribution(samples)
                if position() != first_position:
                    raise RuntimeError("Scroll did not return to the original passage")
            summary = distribution(times)
            metrics.update(turn_count=summary["count"], turn_median_ms=summary["median_ms"],
                           turn_p95_ms=summary["p95_ms"], turn_max_ms=summary["max_ms"],
                           growth_mib=round(rss_at_sweep_end[-1] - rss_at_sweep_end[0], 2))
        finally:
            case.doCleanups()
            if class_ready:
                ReaderInterfaceTests.tearDownClass()
    metrics["peak_tree_rss_mib"] = sampler.peak_mib
    metrics["peak_main_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / MIB, 2)
    return metrics


def worker(kind, fixture, result_file):
    result = {"format": kind, "fixture_bytes": fixture.stat().st_size,
              "layout": "two pages" if kind == "epub" else "one page"}
    try:
        result["measurements"] = {}
        run_reader(kind, fixture, result["measurements"])
        result["errors"] = violations(result["measurements"])
    except Exception as error:
        # A missing GTK/display is a failure, never an omitted measurement.
        traceback.print_exc()
        result["errors"] = [f"{type(error).__name__}: {error}"]
    result_file.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return int(bool(result["errors"]))


def run_format(kind, directory):
    fixture = directory / f"fixture.{kind}"
    write_fixture(fixture)
    result_file = directory / "result.json"
    home = directory / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), RUN_GUI_TESTS="1", GDK_BACKEND=os.environ.get("GDK_BACKEND", "x11"),
               GSK_RENDERER="cairo", GDK_SCALE="1", GDK_DPI_SCALE="1", GTK_A11Y="none")
    for option in ("DATA", "CONFIG", "CACHE", "STATE"):
        location = home / option.lower()
        location.mkdir()
        env[f"XDG_{option}_HOME"] = str(location)
    args = [sys.executable, "-B", str(Path(__file__).resolve()), "--worker",
            kind, str(fixture), str(result_file)]
    print(f"Native performance check: {kind}", flush=True)
    # The process group contains only the isolated benchmark and its helpers.
    with subprocess.Popen(args, env=env, start_new_session=True) as process:
        try:
            code = process.wait(timeout=WORKER_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            return {"format": kind, "errors": [f"Worker timed out after {WORKER_TIMEOUT}s"]}
    if not result_file.exists():
        return {"format": kind, "errors": [f"Worker exited {code} without a report"]}
    result = json.loads(result_file.read_text(encoding="utf-8"))
    if code and not result["errors"]:
        result["errors"].append(f"Worker exited {code}")
    return result


def write_report(output, results):
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema": 1, "commit": os.environ.get("GITHUB_SHA", ""),
              "python": platform.python_version(), "system": platform.platform(),
              "sweeps": SWEEPS, "turns_per_direction": TURNS, "limits": LIMITS,
              "results": results}
    (output / "performance.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    rows = ["# Native reader performance", "",
            "| Format | Startup ms | Import ms | Open ms | Turn median / p95 / max ms | Peak tree RSS MiB | Warm growth MiB | Status |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for result in results:
        m = result.get("measurements", {})
        def value(key):
            return m.get(key, "—")
        status = "FAIL" if result["errors"] else "PASS"
        rows.append(f"| {result['format'].upper()} | {value('startup_ms')} | {value('import_ms')} | "
                    f"{value('open_ms')} | {value('turn_median_ms')} / {value('turn_p95_ms')} / "
                    f"{value('turn_max_ms')} | {value('peak_tree_rss_mib')} | {value('growth_mib')} | {status} |")
    # Keep exception text in JSON/CI logs, never as arbitrary Markdown.
    rows += ["", "Peak tree RSS is sampled every 100 ms and conservatively counts shared pages.",
             "Warm growth compares the last and first completed sweep. Ceilings are smoke-test limits, not speed targets."]
    (output / "performance.md").write_text("\n".join(rows) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("performance-results"))
    parser.add_argument("--formats", nargs="+", choices=FORMATS, default=FORMATS)
    parser.add_argument("--worker", nargs=3, metavar=("FORMAT", "FIXTURE", "RESULT"), help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.worker:
        kind, fixture, result = options.worker
        if kind not in FORMATS:
            parser.error("Unexpected worker format")
        return worker(kind, Path(fixture), Path(result))
    if sys.platform != "linux":
        parser.error("Linux is required to sample /proc RSS")
    results = []
    with tempfile.TemporaryDirectory(prefix="malferma-performance-") as temp:
        for index, kind in enumerate(options.formats):
            directory = Path(temp) / str(index)
            directory.mkdir()
            try:
                result = run_format(kind, directory)
            except Exception as error:
                traceback.print_exc()
                result = {"format": kind, "errors": [f"{type(error).__name__}: {error}"]}
            results.append(result)
            write_report(options.output, results)
    print((options.output / "performance.md").read_text(encoding="utf-8"), flush=True)
    return int(any(result["errors"] for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
