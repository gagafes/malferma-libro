"""Piper voice selection, explicit model installation and isolated previews."""

import logging

from gi.repository import GLib, Gtk

from .i18n import SPEECH_LANGUAGE_CODES, SPEECH_LANGUAGE_CHOICES
from .live_i18n import localized as _, localized_join
from .speech import SpeechReader, detect_language
from .tasks import OperationToken
from .voices import VoiceManager


LOG = logging.getLogger(__name__)

SAMPLES = {
    "ru": "Откройте книгу и отправляйтесь в путешествие. История начинается здесь.",
    "uk": "Відкрийте книжку й вирушайте в подорож. Історія починається тут.",
    "en": "Open a book and begin a journey. The story starts here.",
    "de": "Öffnen Sie ein Buch und gehen Sie auf eine Reise. Hier beginnt die Geschichte.",
    "fr": "Ouvrez un livre et partez en voyage. L’histoire commence ici.",
    "es": "Abre un libro y comienza un viaje. La historia empieza aquí.",
    "it": "Apri un libro e inizia un viaggio. La storia comincia qui.",
    "pt": "Abra um livro e comece uma viagem. A história começa aqui.",
}


class NarrationMixin:
    def init_narration_ui(self):
        self.voice_manager = VoiceManager(self.library.root / "voices")
        self.voice_preview = None
        self._voice_ui_syncing = False
        self._voice_ui_closed = False
        self._voice_model_key = None
        self._voice_refresh_source = 0
        self._voice_open_refresh = None
        self._voice_refresh_revision = 0
        self._voice_settings_source = 0
        self._voice_downloads = set()
        self._voice_selection_serial = 0
        self._voice_import_dialog = None

    def build_voice_preferences(self, group, row, compact):
        from .app import button, label, searchable_dropdown

        self.speech_voice = searchable_dropdown()
        row(group, _("Voice"), self.speech_voice)
        voice_details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12)
        self.voice_model_status = label("", "dim-label", wrap=True)
        self.voice_model_status.set_max_width_chars(48)
        voice_details.append(self.voice_model_status)
        controls = Gtk.Box(spacing=8, homogeneous=True, halign=Gtk.Align.CENTER)
        self.voice_download_button = button(_("Download voice"), self.download_selected_voice)
        self.voice_import_button = button(_("Add voice…"), self.choose_voice_model)
        controls.append(self.voice_download_button)
        controls.append(self.voice_import_button)
        compact.add_setter(controls, "orientation", Gtk.Orientation.VERTICAL)
        voice_details.append(controls)
        playback = Gtk.Box(spacing=8, homogeneous=True, halign=Gtk.Align.CENTER)
        self.voice_preview_button = button(_("Listen to sample"), self.preview_voice)
        playback.append(self.voice_preview_button)
        playback.append(button(_("Piper installation"), self.show_manual))
        compact.add_setter(playback, "orientation", Gtk.Orientation.VERTICAL)
        voice_details.append(playback)
        voice_details.append(label(
            _("For a custom voice, choose the .onnx file with its matching .onnx.json file beside it. Usage terms are set by the model author."),
            "dim-label", wrap=True))
        group.add(voice_details)
        self.refresh_voice_choices()
        self.speech_voice.connect("notify::selected", self.voice_choice_changed)

    def _voice_preferences_selection(self):
        settings = self.library.settings
        language = settings["speech_language"]
        voice_id = settings.get("speech_voice", "auto")
        effective_language = language
        if language == "auto":
            effective_language = (detect_language(self.book.chapters[self.chapter_index].text[:4000])
                                  if self.book else None)
        return language, voice_id, effective_language

    def _read_voice_choices(self, selection):
        language, voice_id, effective_language = selection
        entries = self.voice_manager.voices_for(language)
        entry = self.voice_manager.voice_for(effective_language, voice_id=voice_id) if effective_language else None
        installed = entry is not None and self.voice_manager.get_model(entry.language, voice_id=entry.id) is not None
        return entries, entry, installed

    def refresh_voice_choices(self):
        if self._voice_ui_closed or not hasattr(self, "speech_voice"):
            return
        self._voice_refresh_revision += 1
        selection = self._voice_preferences_selection()
        self._apply_voice_choices(selection, self._read_voice_choices(selection))

    def _apply_voice_choices(self, selection, result):
        from .app import bind, translated_strings

        language, selected, _effective_language = selection
        entries, entry, installed = result
        self._voice_ui_syncing = True
        try:
            self._voice_choices = tuple(entries)
            identifiers = ["auto", *(entry.id for entry in entries)]
            languages = dict(SPEECH_LANGUAGE_CHOICES)
            names = [f"{entry.name} · {languages[entry.language]}" for entry in entries]
            missing = selected not in identifiers
            if missing:
                identifiers.append(selected)
                names.append(localized_join(" · ", (_("Voice model not installed"), selected)))
            self._voice_ids = tuple(identifiers)
            model_key = (self._voice_ids, tuple(names))
            if model_key != self._voice_model_key:
                self.speech_voice.set_model(translated_strings([_("Automatic"), *names]))
                self._voice_model_key = model_key
            selected_index = self._voice_ids.index(selected)
            if self.speech_voice.get_selected() != selected_index:
                self.speech_voice.set_selected(selected_index)
            downloading = entry is not None and entry.id in self._voice_downloads
            if missing:
                message = _("Voice model not installed")
            elif entry is None:
                message = (_("Select a language or voice.") if language == "auto"
                           else _("Add your own Piper model for this language."))
            else:
                message = _("Voice installed") if installed else _("Voice model not installed")
            bind(self.voice_model_status, label=message)
            self.voice_download_button.set_sensitive(entry is not None and not installed and not downloading)
            self.voice_preview_button.set_sensitive(installed)
        finally:
            self._voice_ui_syncing = False

    def selected_voice_entry(self):
        _language, voice_id, effective_language = self._voice_preferences_selection()
        if effective_language is None:
            return None
        return self.voice_manager.voice_for(effective_language, voice_id=voice_id)

    def voice_choice_changed(self, control, *_args):
        if self._voice_ui_closed or self._voice_ui_syncing or self._syncing_preferences:
            return
        index = control.get_selected()
        if not 0 <= index < len(self._voice_ids):
            return
        voice_id = self._voice_ids[index]
        changes = {"speech_voice": voice_id}
        if 0 < index <= len(self._voice_choices):
            changes["speech_language"] = self._voice_choices[index - 1].language
        if self.save_settings(changes):
            syncing = self._syncing_preferences
            self._syncing_preferences = True
            try:
                self.speech_language.set_selected(SPEECH_LANGUAGE_CODES.index(self.library.settings["speech_language"]))
            finally:
                self._syncing_preferences = syncing
            self.apply_narration_options()
        # Replacing a model while Gtk.DropDown is still processing a choice
        # can mutate the open list during its own selection signal.
        if not self._voice_refresh_source:
            self._voice_refresh_source = GLib.idle_add(self.refresh_voice_choices_idle)

    def refresh_voice_choices_idle(self):
        self._voice_refresh_source = 0
        self.refresh_voice_choices()
        return GLib.SOURCE_REMOVE

    def download_selected_voice(self, *_args, voice_id=None):
        entry = self.selected_voice_entry()
        if voice_id is not None:
            entry = next((item for item in self.voice_manager.voices_for("auto") if item.id == voice_id), None)
        if entry is None or entry.id in self._voice_downloads:
            return
        token = OperationToken()
        selection = (self._voice_selection_serial, self._book_serial, self._speech_intent)
        self._voice_downloads.add(entry.id)
        self.refresh_voice_choices()

        def refresh(*_args):
            self._voice_downloads.discard(entry.id)
            self.refresh_voice_choices()

        def ready(_model):
            refresh()
            if selection == (self._voice_selection_serial, self._book_serial, self._speech_intent):
                self.set_status(_("Voice ready: {voice}").format(voice=entry.name))

        self.run_task(lambda: self.voice_manager.install(entry.id, cancel=token), ready,
                      _("Downloading voice: {voice}").format(voice=entry.name),
                      token=token, on_cancel=self.refresh_voice_choices, on_stale=refresh, on_error=refresh,
                      retry=lambda: self.download_selected_voice(voice_id=entry.id))

    def choose_voice_model(self, *_args):
        if self._voice_import_dialog is not None:
            self._voice_import_dialog.show()
            return
        from .app import _translations, bind

        dialog = Gtk.FileChooserNative.new(_("Add Piper model"), self.preferences_window,
                                           Gtk.FileChooserAction.OPEN, _("Open…"), _("Cancel"))
        bind(dialog, title=_("Add Piper model"))
        file_filter = Gtk.FileFilter()
        _translations.bind_value(file_filter, "name", _("Piper model (*.onnx)"), lambda item, value: item.set_name(value))
        file_filter.add_pattern("*.onnx")
        dialog.add_filter(file_filter)
        self._voice_import_dialog = dialog

        def response(chooser, result):
            selected = chooser.get_file() if result == Gtk.ResponseType.ACCEPT else None
            self._voice_import_dialog = None
            chooser.destroy()
            if selected is not None and selected.get_path() and not self._voice_ui_closed:
                self.import_voice_model(selected.get_path())

        dialog.connect("response", response)
        dialog.show()

    def import_voice_model(self, path):
        token = OperationToken()
        selection = (self._voice_selection_serial, self._book_serial, self._speech_intent)

        def ready(entry):
            current = (self._voice_selection_serial, self._book_serial, self._speech_intent)
            if current == selection and self.save_settings({"speech_voice": entry.id, "speech_language": entry.language}):
                syncing = self._syncing_preferences
                self._syncing_preferences = True
                try:
                    self.speech_language.set_selected(SPEECH_LANGUAGE_CODES.index(entry.language))
                finally:
                    self._syncing_preferences = syncing
                self.apply_narration_options()
            self.refresh_voice_choices()
            if current == selection:
                self.set_status(_("Voice ready: {voice}").format(voice=entry.name))

        self.run_task(lambda: self.voice_manager.import_model(path, cancel=token), ready,
                      _("Adding voice…"), token=token,
                      on_stale=self.refresh_voice_choices,
                      retry=lambda: self.import_voice_model(path))

    def preview_voice(self, *_args):
        if self.voice_preview is not None and self.voice_preview.state in {"speaking", "paused"}:
            self.stop_voice_preview()
            return
        entry = self.selected_voice_entry()
        if entry is None or self.voice_manager.get_model(entry.language, voice_id=entry.id) is None:
            return
        self._speech_intent += 1
        self.speech.pause()
        if self.voice_preview is not None:
            self.voice_preview.close()
        self.voice_preview = SpeechReader(GLib.idle_add, self.voice_preview_state,
                                          lambda *_args: None, lambda: self.voice_preview_state("idle", ""),
                                          voices=self.voice_manager)
        self.voice_preview.start(SAMPLES[entry.language], language=entry.language,
                                 rate=self.library.settings["speech_rate"], voice_id=entry.id)

    def voice_preview_state(self, state, message):
        if self._voice_ui_closed or self._closing:
            return
        from .app import accessible_label, bind, button_content

        title = _("Stop") if state in {"speaking", "paused"} else _("Listen to sample")
        button_content(self.voice_preview_button, title)
        accessible_label(self.voice_preview_button, title)
        bind(self.voice_preview_button, tooltip_text=title)
        if message:
            self.set_status(message)

    def stop_voice_preview(self):
        if self.voice_preview is not None:
            self.voice_preview.stop()
            self.voice_preview_state("idle", "")

    def show_voice_settings(self, *_args):
        if self._voice_ui_closed or self._voice_settings_source:
            return
        self.accessibility_popover.popdown()
        self._voice_settings_source = GLib.idle_add(self.present_voice_settings)

    def present_voice_settings(self):
        self._voice_settings_source = 0
        if not self._voice_ui_closed:
            self.preferences_window.set_visible_page(self.narration_page)
            self.preferences_window.present()
            self.speech_voice.grab_focus()
        return GLib.SOURCE_REMOVE

    def narration_preferences_visible(self, window, *_args):
        if window.get_visible():
            if self._voice_ui_closed or self._voice_open_refresh is not None:
                return
            selection = self._voice_preferences_selection()
            revision = self._voice_refresh_revision
            future = self.executor.submit(self._read_voice_choices, selection)
            self._voice_open_refresh = future

            def refresh_when_ready(completed):
                self._voice_open_refresh = None
                if (self._voice_ui_closed or not window.get_visible()
                        or revision != self._voice_refresh_revision
                        or selection != self._voice_preferences_selection()):
                    return GLib.SOURCE_REMOVE
                try:
                    result = completed.result()
                except Exception:
                    LOG.warning("Could not refresh voice preferences", exc_info=True)
                else:
                    self._apply_voice_choices(selection, result)
                return GLib.SOURCE_REMOVE

            future.add_done_callback(lambda completed: GLib.idle_add(refresh_when_ready, completed))
        else:
            self.flush_speech_rate_change()
            self.stop_voice_preview()

    def close_narration_ui(self):
        self._voice_ui_closed = True
        if self._voice_open_refresh is not None:
            self._voice_open_refresh.cancel()
        for source in (self._voice_refresh_source, self._voice_settings_source):
            if source:
                GLib.source_remove(source)
        self._voice_refresh_source = self._voice_settings_source = 0
        if self.voice_preview is not None:
            self.voice_preview.close()
        if self._voice_import_dialog is not None:
            self._voice_import_dialog.destroy()
            self._voice_import_dialog = None
