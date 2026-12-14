# EPUB illustration captions implementation plan
> For agentic workers: use superpowers:executing-plans.

**Goal:** Give explicitly marked EPUB illustration captions their own typography.

**Architecture:** Map the authored caption through existing normalized text
positions, carry it with the local raster asset, and use GTK tags plus
display-only paragraph separators and the existing keep-together page logic.

**Spec:** docs/superpowers/specs/2026-12-14-epub-illustration-captions-design.md

- [x] Add failing EPUB fixture tests for caption ranges, plain paragraphs, nested
  figures and missing artwork. Implement association in books.py.
- [x] Add failing native checks for 90% scale, alignment, actual line separation,
  and round-trip canonical boundaries. Apply tags in illustration_ui.py.
- [x] Verify a native spread keeps a fitting group together but can turn past an
  oversized group. Reuse PageTextView's geometry-based break policy.
- [x] Run make check, native tests, build and inspect the testing DEB.
