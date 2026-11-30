Malferma Libro **0.1.3-2** addresses reported window-resize and text-zoom crashes and makes narration controls visible.

- Use GTK's Cairo software renderer by default. The reporter confirmed that Cairo avoids the crashes on Xfce 4.20, including resizing an empty reader window. An explicit `GSK_RENDERER` value remains supported.
- Put play/pause/resume and stop in the reading toolbar. Stop is enabled only during playback or a pause; language, speed and voice settings remain in the accessibility menu.
- Keep missing-Piper and voice-error guidance visible with an action leading to setup.
- Exercise repeated window resizing, rendered font-size changes, toolbar playback states and setup guidance in native GTK regression tests.
- Update all four offline user manuals. The application version remains **0.1.3**; this is Debian revision **2**.

Install with `sudo apt install ./malferma-libro_0.1.3-2_all.deb`.
