# Reader performance and memory

The native performance check exercises the actual GTK reader under Xvfb,
with Cairo, a 1200×760 window, 100% scale and page-turn animations disabled.
It creates its own deterministic, synthetic books and runs each format in a
separate process with a disposable library and XDG profile. No personal books,
network catalogs or additional Python dependencies are required.

## Workloads

- EPUB: a substantial multilingual book with eight PNG illustrations in facing-page mode.
- FB2 and TXT: substantial multilingual text in one-page mode.
- PDF: 16 document pages with text and vector graphics.
- CBZ: 16 distinct 1000×1400 raster pages.
- DjVu: 16 different pages generated locally with DjVuLibre (c44 and djvm).

After the navigation sweeps, EPUB, FB2 and TXT exercise 12 scroll steps in
each direction. The test checks the visible text at the turning point and
on return. The JSON scroll metrics measure the time until a frame is painted
after each adjustment. These measurements do not measure display refresh rate.

Each scenario times native test-window initialization (including GTK initialization
and the harness's short initial settling period), import of the managed library
copy, and opening that copy until the requested reader view has painted and
settled. It then turns six pages/spreads forward and six back, three times
(36 measured turns per format). A wrong reading position or missing painted
view fails rather than producing a misleading fast result. If a static view
settles without scheduling another repaint, the harness requests one final GTK
frame; its latency is included. For fixed documents, the view must also
finish any debounced geometry refresh with the requested physical page
visible before a measurement completes or another turn begins. Import and opening
are measured separately; opening is not a cold disk-cache benchmark.

The report includes individual turn latencies, median, nearest-rank p95 and
maximum. In addition to idle RSS and kernel-reported peak RSS of the main
process, it samples the summed RSS of the reader and its descendant processes
every 100 ms. Shared pages may be counted more than once; this is a conservative
sampled working-set estimate, not PSS or whole-system memory. Retained-memory
growth is the last sweep-end RSS minus the first (warmed) sweep-end RSS.

## Run locally

Install the native dependencies listed in [the CI workflow](../.github/workflows/check.yml),
including Xvfb and dbus-x11. Run from the repository root:

```sh
xvfb-run -a --server-args='-screen 0 1920x1200x24' dbus-run-session -- make performance-test
```

For a separate native Wayland check, install Weston and run
`bash tests/check_wayland.sh`. This creates a temporary headless compositor
and runs the EPUB and DjVu scenarios with X11 disabled. The worker verifies
the GDK backend. CI retains the report and compositor log in
`performance-results/wayland/`.

For a smaller diagnostic run:

```sh
PYTHONPATH=src xvfb-run -a dbus-run-session -- /usr/bin/python3 -B tests/benchmark_reader.py --formats epub pdf
```

Reports are written to the ignored `performance-results/` directory.
See `performance.json` for raw values, limits and errors, and
`performance.md` for a summary. CI attaches both to the existing check/build
workflow and retains the artifact for 30 days. Missing GTK, timed-out workers,
missing measurements, invalid navigation or exceeded limits fail the check.

Initial smoke limits are deliberately generous on shared hosted runners:
startup 15 s, import/open 20 s each, turn p95 3 s and maximum 12 s,
sampled tree/main-process peak RSS 1024 MiB each, retained growth 160 MiB.
These are emergency regression ceilings, not performance or memory targets.
Collect a baseline from successful runs on the same runner before tightening
them; compare the raw medians, p95 and RSS across commits under equivalent
conditions. The comparison is not a substitute for profiling the actual
desktop on slower hardware, nor does it test HiDPI, all ebook formats,
OPDS network speed, or translation/packaging performance.
