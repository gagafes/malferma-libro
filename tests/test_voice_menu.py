import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from malferma_libro import narration_ui


class VoiceMenuTests(unittest.TestCase):
    def test_piper_settings_hides_existing_popover_before_presenting(self):
        mixin = narration_ui.NarrationMixin
        window = SimpleNamespace(accessibility_popover=Mock(), preferences_window=Mock(),
                                 narration_page=object(), speech_voice=Mock(),
                                 _voice_ui_closed=False, _voice_settings_source=0)
        window.present_voice_settings = lambda: mixin.present_voice_settings(window)
        with patch.object(narration_ui.GLib, "idle_add", return_value=15) as idle:
            mixin.show_voice_settings(window)
            mixin.show_voice_settings(window)
            idle.assert_called_once()
            window.accessibility_popover.popdown.assert_called_once_with()
            window.preferences_window.present.assert_not_called()
            self.assertFalse(idle.call_args.args[0]())
        window.preferences_window.set_visible_page.assert_called_once_with(window.narration_page)
        window.preferences_window.present.assert_called_once_with()
        window.speech_voice.grab_focus.assert_called_once_with()
        self.assertEqual(window._voice_settings_source, 0)

    def test_selecting_voice_defers_refresh_and_only_queues_once(self):
        mixin = narration_ui.NarrationMixin
        option = SimpleNamespace(language="uk")
        window = SimpleNamespace(_voice_ui_closed=False, _voice_ui_syncing=False, _syncing_preferences=False,
                                 _voice_ids=("auto", "uk-one"), _voice_choices=(option,),
                                 _voice_refresh_source=0, save_settings=Mock(return_value=True),
                                 library=SimpleNamespace(settings={"speech_language": "uk"}),
                                 speech_language=Mock(), apply_narration_options=Mock(),
                                 refresh_voice_choices=Mock())
        window.refresh_voice_choices_idle = lambda: mixin.refresh_voice_choices_idle(window)
        control = Mock()
        control.get_selected.return_value = 1
        with patch.object(narration_ui.GLib, "idle_add", return_value=16) as idle:
            mixin.voice_choice_changed(window, control)
            mixin.voice_choice_changed(window, control)
            idle.assert_called_once()
            window.refresh_voice_choices.assert_not_called()
            self.assertFalse(idle.call_args.args[0]())
        window.refresh_voice_choices.assert_called_once_with()
