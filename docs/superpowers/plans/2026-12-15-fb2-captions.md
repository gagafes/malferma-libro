# FB2 illustration captions implementation plan
> For agentic workers: use superpowers:executing-plans.

**Spec:** docs/superpowers/specs/2026-12-15-fb2-captions-design.md

1. Test explicit title, exact adjacent duplicate, inline icon, zipped FB2 and
   Unicode anchors. Attach the title or existing range without changing text.
2. Test the actual GTK anchored image/label and offsets before and after the
   figure. Use the existing caption style, keep the short figure together and
   make a long caption readable in the illustration viewer.
3. Check EPUB illustration regressions and package the testing candidate.
