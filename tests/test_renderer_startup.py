"""Graphical startup chooses the renderer before GTK is initialized."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from malferma_libro import APP_ID
from malferma_libro.__main__ import main


class RendererStartupTests(unittest.TestCase):
    def launch(self, environment):
        observed = []
        runtime = SimpleNamespace(require_version=lambda *_args:
                                  observed.append(os.environ.get("GSK_RENDERER")))
        glib = Mock()
        application = SimpleNamespace(run=Mock(return_value=0))
        module = SimpleNamespace(ReaderApplication=lambda: application)
        with patch.dict(os.environ, environment, clear=True), \
                patch.dict("sys.modules", {"gi": runtime, "gi.repository": SimpleNamespace(GLib=glib),
                                           "malferma_libro.app": module}), \
                patch("malferma_libro.appearance.register_fonts"):
            self.assertEqual(main([]), 0)
        application.run.assert_called_once()
        glib.set_prgname.assert_called_once_with(APP_ID)
        return observed

    def test_graphical_launch_defaults_to_cairo_before_loading_gtk(self):
        self.assertEqual(self.launch({}), ["cairo", "cairo"])

    def test_explicit_renderer_choice_is_preserved(self):
        for renderer in ("gl", "vulkan", "cairo"):
            with self.subTest(renderer=renderer):
                self.assertEqual(self.launch({"GSK_RENDERER": renderer}),
                                 [renderer, renderer])


if __name__ == "__main__":
    unittest.main()
