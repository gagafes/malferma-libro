# Embedded document links implementation plan
> For agentic workers: use superpowers:executing-plans.

**Spec:** docs/superpowers/specs/2026-12-15-fixed-document-links-design.md

1. Test real PDF links (direct and named), crop/rotation and invalid actions.
   Use bounded, cancellable Poppler GLib extraction in a separate process.
2. Integrate DjVuLibre page annotation reader and test page names and shared
   annotation chunks with a real volume.
3. Attach link hit testing to each displayed image using its painted bounds.
   Use asynchronous publication and existing navigation controls. Verify
   zoom, both spread columns, rotation, history and non-links.
4. Verify package dependencies, smoke and regression tests on the testing DEB.
