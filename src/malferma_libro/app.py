"""Adaptive GTK/libadwaita reader that respects desktop preferences."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
import logging
import math
import os
import re

from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango, Graphene

from . import APP_ID, APP_NAME, __version__
from .i18n import (
    configure_language, is_rtl_language, LANGUAGE_CHOICES, SPEECH_LANGUAGE_CHOICES,
    INTERFACE_LANGUAGE_CODES, SPEECH_LANGUAGE_CODES,
)
from .catalog_tools import CatalogToolsMixin, acquisition_key
from .live_i18n import LocalizedText, TranslationBindings, localized as _, localized_join
from .opds import CatalogPage, CatalogSession, download_book
from .storage import (
    Library, FONT_SIZE_MIN, FONT_SIZE_MAX, READER_WIDTH_MIN, READER_WIDTH_MAX,
    LINE_SPACING_MIN, LINE_SPACING_MAX, BUILTIN_CATALOGS, GUTENBERG_CATALOG_NAME, GUTENBERG_CATALOG_URL,
    DOCUMENT_FIT_MODES, DOCUMENT_ROTATIONS,
)
from .gestures import GestureNavigation
from .document_layout import page_layout
from .scan_view import DEFAULT_BOX, normalize_scan, scan_box, crop_layout
from .scan_ui import ScanViewMixin
from .document_position import DocumentPosition
from .document_links_ui import DocumentLinksMixin
from .library_backup_ui import LibraryBackupMixin
from .library_ui import LibraryMixin
from .region_ui import DocumentCanvas, PagePicture
from .auto_scroll_ui import AutoScrollMixin
from .continuous_ui import ContinuousMixin
from .sleep_timer import SleepTimerMixin
from .pdf_export import choose_pdf
from .stats_ui import StatisticsMixin
from .search_ui import SearchMixin
from .immersive import ImmersiveMixin
from .task_ui import TaskMixin
from .bookmarks_ui import BookmarkMixin
from .history_ui import HistoryMixin
from .accessibility_ui import AccessibilityMixin
from .pagination import PageNumberMixin
from .page_text_view import HEADING_KEEP_TAG, PageTextView, display_scale
from .reader_styles_ui import style_tags
from .reading_styles import active_style, style_rules, typography
from .reader_preferences import PAGE_GUTTER, PAGE_PADDING, ReaderPreferencesMixin
from .outline_ui import OutlineMixin
from .cover_ui import CoverUIMixin
from .illustration_ui import IllustrationUIMixin
from .illustrations import TextImageOffsets
from .keybindings_ui import KeybindingsMixin
from .narration_ui import NarrationMixin
from .keyboard_ui import KeyboardNavigationMixin
from .reading_state import ReadingProgressIndex
from .tasks import OperationToken, TaskCancelled
from .native_process import native_process_cancellation
from .tray import ReaderTray
from .importing import import_books
from .view_cache import Frames, raster_budget
from .helptext import MANUAL_LANGUAGES, manual_language, manual_text
from .shortcuts import effective_binding, shortcut_for
from .font_preferences import FontPreferencesMixin
from .appearance import (
    PAGE_THEMES, PROFILE_PALETTES, QUICK_THEMES, reading_profile, theme_settings, contrasting_text, font_css, heading_ink, paragraph_pixels, reader_theme, reading_palette, texture_css,
)
from .desktop import BOOK_EXTENSIONS, BOOK_FILTER_NAME, PortalFileChooser
from .desktop_settings import DesktopAppearance
from .dialog_ui import action_menu, dialog_size, fit_window, style_dialog
from .speech import SpeechReader
from .textlayout import (compact_separators, discretionary_breaks, document_is_rtl,
                         heading_keep_ranges, paragraph_runs, with_discretionary_breaks)
from .pdf import PdfDocument, PdfError
from .djvu import DjvuDocument, DjvuError
from .cbz import CbzDocument, CbzError


LOG = logging.getLogger(__name__)
BRANDING_DIR = Path(__file__).resolve().parent / "assets" / "branding"

BUTTON_ICONS = {
    "Open…": "document-open-symbolic",
    "‹": "pan-start-symbolic", "›": "pan-end-symbolic",
    "Search": "edit-find-symbolic", "＋ Bookmark": "bookmark-new-symbolic",
    "＋": "list-add-symbolic", "−": "list-remove-symbolic", "×": "window-close-symbolic",
    "Read aloud": "audio-volume-high-symbolic", "Resume": "audio-volume-high-symbolic",
    "Pause": "media-playback-pause-symbolic", "Stop": "media-playback-stop-symbolic",
    "Back": "go-previous-symbolic", "Next": "go-next-symbolic",
    "Connect": "network-server-symbolic", "Open section": "folder-open-symbolic",
}


_translations = TranslationBindings()


def bind(widget, **properties):
    """Set UI text and retain its source when it is explicitly localized."""
    return _translations.bind(widget, **properties)


def translated(factory, *args, **properties):
    widget = factory(*args, **properties)
    bind(widget, **{key: value for key, value in properties.items()
                    if isinstance(value, LocalizedText)})
    if isinstance(widget, Gtk.Label) and "xalign" in properties:
        _translations.leading_label(widget)
    return widget


def accessible_label(widget, text):
    return _translations.bind_value(
        widget, "accessible-label", text,
        lambda item, value: item.update_property([Gtk.AccessibleProperty.LABEL], [value]),
    )


def translated_strings(values):
    model = Gtk.StringList.new([])

    def replace(item, strings):
        current = tuple(item.get_string(index) for index in range(item.get_n_items()))
        if current != tuple(strings):
            item.splice(0, item.get_n_items(), list(strings))

    return _translations.bind_sequence(model, "strings", values, replace)


def searchable_dropdown():
    # GtkDropDown needs a string expression for filtering, even with a custom factory.
    selector = Gtk.Builder.new_from_string("""
        <interface>
          <object class="GtkDropDown" id="selector">
            <property name="expression"><lookup name="string" type="GtkStringObject"/></property>
            <property name="enable-search">true</property>
          </object>
        </interface>""", -1).get_object("selector")
    if hasattr(selector, "set_search_match_mode"):
        selector.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
    return selector


def translated_dropdown(values):
    return Gtk.DropDown(model=translated_strings(values))


def translated_page(stack, child, name, title):
    return bind(stack.add_titled(child, name, title), title=title)


def translated_dialog_button(dialog, text, response):
    return bind(dialog.add_button(text, response), label=text)


def translated_menu(items):
    menu = Gio.Menu()
    actions = tuple(action for _title, action in items)

    def replace(item, titles):
        for index, (title, action) in enumerate(zip(titles, actions)):
            if index < item.get_n_items():
                current = item.get_item_attribute_value(index, "label", None)
                if current is not None and current.unpack() == title:
                    continue
                # Keep an open menu populated while replacing its labels.
                item.insert(index, title, action)
                item.remove(index + 1)
            else:
                item.append(title, action)

    return _translations.bind_sequence(menu, "items", (title for title, _action in items), replace)


def translated_sections(sections):
    menu = Gio.Menu()
    models = tuple(translated_menu(items) for _title, items in sections)

    def replace(target, titles):
        for index, (title, model) in enumerate(zip(titles, models)):
            if index < target.get_n_items():
                current = target.get_item_attribute_value(index, "label", None)
                if (current is None and title is None) or (current is not None and current.unpack() == title):
                    continue
                target.insert_section(index, title, model)
                target.remove(index + 1)
            else:
                target.append_section(title, model)

    return _translations.bind_sequence(menu, "sections", (title for title, _items in sections), replace)


def button_content(widget, text, compact=False, icon=None):
    # Icon lookup keeps stable source labels while UI text follows the locale.
    icon = icon or BUTTON_ICONS.get(text) or next(
        (name for source, name in BUTTON_ICONS.items() if _(source) == text), None
    )
    if not icon:
        bind(widget, label=text)
        return
    image = Gtk.Image.new_from_gicon(Gio.ThemedIcon.new_from_names([icon, icon.removesuffix("-symbolic")]))
    if compact or text in {"‹", "›", "＋", "−", "×"}:
        widget.set_child(image)
        bind(widget, tooltip_text=text)
        accessible_label(widget, text)
    else:
        box = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        box.append(image)
        box.append(translated(Gtk.Label, label=text))
        widget.set_child(box)


def margins(widget, size=12):
    for side in ("top", "bottom", "start", "end"):
        getattr(widget, f"set_margin_{side}")(size)
    return widget


def label(text, css=None, wrap=False):
    widget = translated(Gtk.Label, label=text, xalign=1 if Gtk.Widget.get_default_direction() == Gtk.TextDirection.RTL else 0)
    widget.set_wrap(wrap)
    if wrap:
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if css:
        widget.add_css_class(css)
    return widget


def button(text, callback, tooltip=None, compact=False, icon=None):
    widget = Gtk.Button()
    button_content(widget, text, compact, icon)
    widget.connect("clicked", callback)
    if tooltip:
        bind(widget, tooltip_text=tooltip)
        accessible_label(widget, tooltip)
    return widget


class DocumentPaintable(GObject.Object, Gdk.Paintable):
    """Keep the page's logical size independent of its HiDPI raster density."""

    def __init__(self, texture, width, height, layout=None):
        super().__init__()
        self.texture = texture
        self.width, self.height = width, height
        self.source_box = getattr(layout, "source_box", DEFAULT_BOX)
        self.contrast = getattr(layout, "contrast", 100)
        self.brightness = getattr(layout, "brightness", 0)

    def do_get_intrinsic_width(self):
        return self.width

    def do_get_intrinsic_height(self):
        return self.height

    def do_get_intrinsic_aspect_ratio(self):
        return self.width / self.height

    def do_get_flags(self):
        # Static size (bit 0) and contents (bit 1); GI versions expose these
        # as either STATIC_SIZE/STATIC_CONTENTS or SIZE/CONTENTS.
        return Gdk.PaintableFlags(3)

    def do_snapshot(self, snapshot, width, height):
        if self.source_box == DEFAULT_BOX and self.contrast == 100 and not self.brightness:
            self.texture.snapshot(snapshot, width, height)
            return
        a,b,c,d = self.source_box
        w,h = width/(c-a), height/(d-b)
        snapshot.push_clip(Graphene.Rect().init(0,0,width,height))
        correction = self.contrast != 100 or bool(self.brightness)
        if correction:
            slope = self.contrast/100
            bias = (1-slope)/2+self.brightness/100
            matrix = Graphene.Matrix().init_from_float([slope,0,0,0,0,slope,0,0,0,0,slope,0,0,0,0,1])
            snapshot.push_color_matrix(matrix,Graphene.Vec4().init(bias,bias,bias,0))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(-a*w,-b*h))
        self.texture.snapshot(snapshot,w,h)
        snapshot.restore()
        if correction:
            snapshot.pop()
        snapshot.pop()


class ReaderApplication(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self.window = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        # Native GTK hinting with fractional positions can drop thin strokes,
        # including in imported or fallback fonts. Keep grayscale antialiasing
        # and fractional advances, but render the unhinted outlines. Apply the
        # same policy before any widgets exist; these settings are process-local.
        settings = Gtk.Settings.get_default()
        if settings is not None:
            if settings.find_property("gtk-font-rendering") is not None:
                # GTK 4.16+ ignores the low-level settings in automatic mode.
                settings.set_property("gtk-font-rendering", Gtk.FontRendering.MANUAL)
            settings.set_property("gtk-xft-antialias", 1)
            settings.set_property("gtk-xft-rgba", "none")
            settings.set_property("gtk-xft-hinting", 0)
            settings.set_property("gtk-xft-hintstyle", "hintnone")
            settings.set_property("gtk-hint-font-metrics", False)
        GLib.set_application_name(APP_NAME)
        Gtk.Window.set_default_icon_name(APP_ID)
        display = Gdk.Display.get_default()
        if display is not None:
            # Private hicolor icons fill gaps in the active theme (e.g. Breeze).
            Gtk.IconTheme.get_for_display(display).add_search_path(str(BRANDING_DIR))

    def do_activate(self):
        self.activate_window()

    def activate_window(self, restore=True):
        if self.window is None:
            try:
                self.window = ReaderWindow(self)
            except (OSError, ValueError) as error:
                dialog = translated(Gtk.MessageDialog,
                    application=self,
                    modal=True,
                    message_type=Gtk.MessageType.ERROR,
                    buttons=Gtk.ButtonsType.CLOSE,
                    text=_("Could not open the library"),
                    secondary_text=str(error),
                )
                style_dialog(dialog, "compact")
                dialog.connect("response", lambda item, _response: item.destroy())
                dialog.present()
                return
        self.window.present()
        if restore:
            self.window.maybe_reopen_last_book()

    def do_open(self, files, _count, _hint):
        self.activate_window(restore=False)
        paths = [item.get_path() for item in files if item.get_path()]
        if paths and self.window is not None:
            self.window.import_paths(paths)


@dataclass(frozen=True)
class _CatalogueView:
    address: str | None
    page: CatalogPage | None
    source: str | None
    results: Gtk.ListBox | None
    search_sources: frozenset[str]
    query: str
    scope: str | None
    scroll: float
    trail: tuple = ()


class ReaderWindow(CatalogToolsMixin, StatisticsMixin, SleepTimerMixin, AutoScrollMixin, ContinuousMixin, LibraryBackupMixin, LibraryMixin, SearchMixin, ImmersiveMixin, TaskMixin, BookmarkMixin, HistoryMixin,
                   AccessibilityMixin, PageNumberMixin, OutlineMixin, CoverUIMixin, KeybindingsMixin, NarrationMixin,
                   KeyboardNavigationMixin, IllustrationUIMixin, ReaderPreferencesMixin, DocumentLinksMixin,
                   FontPreferencesMixin, ScanViewMixin, Adw.ApplicationWindow):
    def __init__(self, application):
        library = Library()
        startup_language = library.settings.get("interface_language", "system")
        resolved_language = configure_language(startup_language)
        direction = Gtk.TextDirection.RTL if is_rtl_language(resolved_language) else Gtk.TextDirection.LTR
        Gtk.Widget.set_default_direction(direction)
        super().__init__(application=application, title=APP_NAME)
        self.set_direction(direction)
        self.add_css_class("reader-window")
        self.connect("map", self.sync_window_clip)
        self.connect("notify::scale-factor", self.sync_window_clip)
        self.set_icon_name(APP_ID)
        self.set_default_size(1080, 760)
        self.set_size_request(480, 340)
        fit_window(self)
        self.library = library
        self.init_narration_ui()
        self._startup_interface_language = startup_language
        self._resolved_interface_language = resolved_language
        self.executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="reader")
        self.init_cover_ui()
        self.book = None
        self._reading_progress_index = ReadingProgressIndex.from_book(None)
        self.record = None
        self.chapter_index = 0
        self._chapter_switch = False
        self._restoring = False
        self._restore_serial = 0
        self._text_open_tick = None
        self._pending_offset = 0
        self._book_serial = 0
        self._navigation_serial = 0
        self._internal_navigation = False
        self._last_page = "library"
        self._speech_offset = None
        self._speech_intent = 0
        self._speech_completion_intent = 0
        self._restore_mark = None
        self._save_source = None
        self._progress_future = None
        self._save_deadline = 0
        self._closing = False
        self._tray = None
        self._exiting_tray = False
        self._speech_rate_source = 0
        self._accessibility_popup_tick = None
        self.manual_window = None
        self.manual_text_view = None
        self.manual_language_selector = None
        self._manual_language_override = None
        self._manual_text_language = None
        self.shortcuts_window = None
        self._syncing_preferences = False
        self._busy_count = 0
        self._catalog_serial = 0
        self._catalog_search_tokens = []
        self._catalog_session = CatalogSession()
        self._search_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="opds-search")
        self._catalog_search_sources = set()
        self._catalog_search_query = ""
        self._catalog_search_scope_url = None
        self._catalog_scope_urls = (None,)
        self.page_document = None
        self._frames = Frames()
        self._page_prefetch = None
        self._wheel_turn_after = 0
        self._surface_last_scroll = 0
        self._surface_direction = 0
        self._surface_edge_distance = 0.
        self._surface_turn_consumed = False
        self._legacy_continuous_record = None
        self._document_serial = 0
        self._document_ready = False
        self._document_render_pending = False
        self._document_view_width = 0
        self._document_view_height = 0
        self._document_view_scale = 1
        self.document_position = DocumentPosition()
        self._document_resize_source = None
        self._document_future = None
        self._portal_chooser = None
        self._native_chooser = None
        self._reader_layout_key = None
        self._text_geometry = None
        self._text_realign_pending = False
        self._layout_clock = None
        self._scroll_progress_pending = False
        self._reader_last_top = None
        self._reader_visible_anchor = None
        self._layout_page_anchor = 0
        self.mouse_navigation = GestureNavigation()
        self._mouse_active = False
        self._mouse_origin = (0, 0)
        self._mouse_distance = 0
        self._mouse_context = None
        self.desktop_appearance = None
        self.catalog_page = None
        self.catalog_history = []
        self.catalog_url = None
        self._catalog_source_url = None
        self._catalog_pending_source_url = None
        self.style_manager = Adw.StyleManager.get_default()
        self._style_handler = None
        self._style_support_handler = None
        self._style_contrast_handler = None
        self._reader_style_key = None
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.stack = Adw.ViewStack(vexpand=True, hhomogeneous=False)
        self.header_titles = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        self.header_titles.add_css_class("reader-header-titles")
        self.search_stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        self.toast_overlay = Adw.ToastOverlay(child=self.stack)
        self._status_toast = None
        self._speech_setup_toast = None
        self.toolbar_view = toolbar_view = Adw.ToolbarView()
        toolbar_view.set_content(self.toast_overlay)
        self.set_content(toolbar_view)
        self.header = header = Adw.HeaderBar()
        header.add_css_class("compact-reader-header")
        header.set_title_widget(self.header_titles)
        self.header_start = Gtk.Box(spacing=6)
        self.header_end = Gtk.Box(spacing=6)
        self.file_controls = Gtk.Box(spacing=2)
        self.section_controls = Gtk.Box(spacing=2)
        self.document_controls = Gtk.Box(spacing=2)
        self.view_controls = Gtk.Box(spacing=2)
        self.utility_controls = Gtk.Box(spacing=2)
        self.header_start.append(self.file_controls)
        self.header_start.append(self.section_controls)
        self.header_end.append(self.document_controls)
        self.header_end.append(self.view_controls)
        self.header_end.append(self.utility_controls)
        header.pack_start(self.header_start)
        header.pack_end(self.header_end)
        self.open_button = button(_("Open…"), self.choose_files, compact=True)
        self.open_button.set_margin_end(4)
        self.file_controls.append(self.open_button)
        self.converter_button = Gtk.Button(action_name="win.convert-epub")
        button_content(self.converter_button, _("EPUB converter"), compact=True, icon="libro-convert-symbolic")
        self.file_controls.append(self.converter_button)
        self.my_books_button = Gtk.Button(action_name="win.library")
        button_content(self.my_books_button, _("My books"), compact=True, icon="libro-library-symbolic")
        self.online_libraries_button = Gtk.Button(action_name="win.catalogs")
        button_content(self.online_libraries_button, _("Online libraries"),
                       compact=True, icon="network-server-symbolic")
        self.file_controls.append(self.online_libraries_button)
        self.file_controls.append(self.my_books_button)
        self.reading_button = Gtk.Button(action_name="win.reader")
        button_content(self.reading_button, _("Reading"), compact=True, icon="view-paged-symbolic")
        self.file_controls.append(self.reading_button)
        self.spinner = Gtk.Spinner()
        self.top_bars = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.top_bars.append(header)
        toolbar_view.add_top_bar(self.top_bars)
        self.narrow_document_row = Gtk.Box(halign=Gtk.Align.CENTER, spacing=6, visible=False)
        self.narrow_document_row.add_css_class("toolbar")
        self.narrow_document_row.add_css_class("compact-reader-header")
        self.top_bars.append(self.narrow_document_row)

        translated_page(self.stack, self.build_library(), "library", _("My books"))
        translated_page(self.stack, self.build_reader(), "reader", _("Reading"))
        translated_page(self.stack, self.build_catalogs(), "catalogs", _("Online libraries"))
        self.section_controls.append(self.shelf_switch)
        self.section_controls.append(self.library_controls)
        self.section_controls.append(self.reader_navigation)
        self.section_controls.append(self.catalog_navigation)
        self.search_popover = Gtk.Popover(has_arrow=False, child=margins(self.search_stack, 12))
        self.search_popover.set_size_request(300, -1)
        self.search_popover.connect("map", self.focus_catalog_search)
        self.search_button = translated(Gtk.MenuButton, icon_name="edit-find-symbolic", tooltip_text=_("Search"))
        accessible_label(self.search_button, _("Search"))
        self.search_button.set_popover(self.search_popover)
        self.document_controls.append(self.search_button)
        outside_search = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        outside_search.connect("pressed", self.dismiss_catalog_search_outside)
        self.add_controller(outside_search)
        self.document_controls.append(self.reader_actions)
        self.page_rotation_button = button(_("Rotate page"), self.rotate_from_toolbar,
                                           compact=True, icon="object-rotate-right-symbolic")
        self.page_layout_button = self.build_page_layout_menu()
        self.view_controls.append(self.page_layout_button)
        self.view_controls.append(self.page_rotation_button)
        self.day_night_button = self.build_theme_menu()
        self.view_controls.append(self.day_night_button)
        self.fullscreen_button = button(_("Fullscreen mode"), self.toggle_fullscreen,
                                        compact=True, icon="view-fullscreen-symbolic")
        self.view_controls.append(self.fullscreen_button)
        self.connect("notify::fullscreened", self.sync_fullscreen)
        # Keep the last message available to diagnostics without a permanent footer.
        self.status = label(_("Add a book or connect to an OPDS catalog."))

        self.preferences_window = self.build_preferences()
        self.sync_tray()
        self.preferences_window.connect("notify::visible", self.narration_preferences_visible)
        self.init_reading_magnifier(self.reader_overlay)
        self.accessibility_button = self.build_accessibility_menu()
        self.utility_controls.append(self.accessibility_button)
        self.init_tasks()
        self.init_book_search()
        self.init_immersive()
        preferences_action = Gio.SimpleAction.new("preferences", None)
        preferences_action.connect("activate", self.show_preferences)
        self.add_action(preferences_action)
        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self.show_about)
        self.add_action(about_action)
        for name, callback in (("save-pdf", lambda *_: choose_pdf(self)),
                               ("print", self.show_print_preview), ("statistics", self.show_statistics), ("sleep-timer", self.show_sleep_timer), ("manual", self.show_manual), ("shortcuts", self.show_shortcuts),
                               ("convert-epub", self.show_epub_converter),
                               ("backup-library", self.choose_backup_destination),
                               ("restore-library", self.choose_backup_source)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        for page in ("library", "reader", "catalogs"):
            action = Gio.SimpleAction.new(page, None)
            action.connect("activate", lambda _action, _parameter, page=page:
                           self.navigate_section(page))
            self.add_action(action)
        menu = translated_sections((
            (_("Book"), (
                (_("Print"), "win.print"),
                (_("Save as PDF…"), "win.save-pdf"),
                (_("Sleep timer"), "win.sleep-timer"),
            )),
            (_("Library"), (
                (_("My statistics"), "win.statistics"),
                (_("Convert to EPUB"), "win.convert-epub"),
                (_("Back up library"), "win.backup-library"),
                (_("Restore library from backup"), "win.restore-library"),
            )),
            (None, (
                (_("Settings"), "win.preferences"),
                (_("Keyboard shortcuts"), "win.shortcuts"),
            )),
            (_("Help"), (
                (_("User guide"), "win.manual"),
                (_("About"), "win.about"),
            )),
        ))
        self.main_menu_button = menu_button = translated(Gtk.MenuButton, icon_name="open-menu-symbolic", menu_model=menu, tooltip_text=_("Main menu"))
        menu_button.get_popover().set_has_arrow(False)
        accessible_label(menu_button, _("Main menu"))
        self.utility_controls.append(menu_button)
        self.header_buttons = (
            self.open_button, self.converter_button, self.my_books_button, self.online_libraries_button, self.reading_button,
            self.shelf_switch, self.library_controls, self.toc_button, self.book_start, self.page_jump,
            self.book_end, self.document_retry, self.page_rotation_button, self.catalog_back,
            self.catalog_next, self.search_button, self.reader_tools_button, self.bookmarks_button,
            self.day_night_button, self.fullscreen_button, self.accessibility_button, self.page_layout_button,
            self.operation_button, self.main_menu_button, self.header_smaller, self.header_reset, self.header_larger,
        )
        for control in self.header_buttons:
            control.add_css_class("compact-toolbar-button")
            control.set_valign(Gtk.Align.CENTER)
        self.apply_reader_panel_sizes()
        self.speech = SpeechReader(GLib.idle_add, self.speech_state, self.speech_range, self.speech_finished,
                                   voices=self.voice_manager)
        self.speech_state(self.speech.state, "")
        self.init_statistics()
        self.stack.connect("notify::visible-child-name", self.page_changed)
        self._style_handler = self.style_manager.connect("notify::dark", self.refresh_reader_style)
        self._style_contrast_handler = self.style_manager.connect(
            "notify::high-contrast", self.refresh_reader_style)
        self._style_support_handler = self.style_manager.connect(
            "notify::system-supports-color-schemes", lambda *_args: self.desktop_style_changed(None))
        self.desktop_appearance = DesktopAppearance(
            Gtk.Settings.get_default(), self.desktop_style_changed,
            initial_dark=self.style_manager.get_dark(),
        )

        self.apply_style()
        self.shortcut_bindings_changed()
        self.refresh_library()
        self.refresh_catalogs()
        self.update_header()
        self.connect("close-request", self.on_close)
        self.key_controller = Gtk.EventControllerKey()
        # Observe navigation before TextView consumes its keyboard bindings.
        self.key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._auto_scroll_space_held = False
        self.key_controller.connect("key-pressed", self.on_key)
        self.key_controller.connect("key-released", self.on_key_released)
        self.connect("notify::is-active", self.clear_held_auto_scroll_key)
        self.add_controller(self.key_controller)
        if self.library.warning:
            self.set_status(self.library.warning)

    def toggle_fullscreen(self, *_args):
        self.cancel_mouse_gesture()
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def sync_fullscreen(self, *_args):
        active = self.is_fullscreen()
        button_content(self.fullscreen_button,
                       _("Exit fullscreen mode") if active else _("Fullscreen mode"),
                       compact=True, icon="view-restore-symbolic" if active else "view-fullscreen-symbolic")
        self.refresh_shortcut_hints()
        self.sync_immersive()

    def _resolved_reader_theme(self):
        desktop_dark = self.desktop_appearance.dark if self.desktop_appearance else self.style_manager.get_dark()
        return reader_theme(theme_settings(self.library.settings)["theme"], desktop_dark)

    def build_theme_menu(self):
        menu = Gtk.MenuButton(icon_name="preferences-desktop-appearance-symbolic")
        choices = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), 4)
        popover = Gtk.Popover(has_arrow=False, child=choices)
        menu.set_popover(popover)
        self.theme_choices = {}
        for mode, title, icon in (
            ("light", _("Day"), "weather-clear-symbolic"),
            ("evening", _("Evening"), "weather-few-clouds-night-symbolic"),
            ("dark", _("Night"), "weather-clear-night-symbolic"),
            ("user", _("User settings"), "preferences-desktop-appearance-symbolic"),
            ("default", _("Default"), "edit-undo-symbolic"),
        ):
            item = button(title, lambda _button, key=mode: self.select_theme(key), icon=icon)
            item.add_css_class("flat")
            check = Gtk.Image(icon_name="object-select-symbolic", hexpand=True, halign=Gtk.Align.END)
            item.get_child().append(check)
            row = Gtk.Box(spacing=4)
            item.set_hexpand(True)
            row.append(item)
            if mode in PROFILE_PALETTES:
                edit = button(_("Settings"), lambda _b, key=mode: self.edit_reading_profile(key),
                              compact=True, icon="document-edit-symbolic")
                edit.add_css_class("flat")
                bind(edit, tooltip_text=localized_join(" · ", (title, _("Settings"))))
                accessible_label(edit, localized_join(" · ", (title, _("Settings"))))
                row.append(edit)
            choices.append(row)
            self.theme_choices[mode] = (title, icon, check, item)
        return menu

    def edit_reading_profile(self, mode):
        self.day_night_button.popdown()
        title = self.theme_choices[mode][0]
        dialog = translated(Gtk.Dialog, title=localized_join(" · ", (title, _("Settings"))),
                            transient_for=self, modal=True, use_header_bar=False)
        style_dialog(dialog, "compact")
        translated_dialog_button(dialog, _("Cancel"), Gtk.ResponseType.CANCEL)
        translated_dialog_button(dialog, _("Apply"), Gtk.ResponseType.APPLY)
        box = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12), 14)
        dialog.get_content_area().append(box)
        themes = ("light", "sepia", "dark")
        paper = translated_dropdown([_("Day"), _("Sepia"), _("Night")])
        brightness = Gtk.SpinButton.new_with_range(30, 100, 1)
        contrast = Gtk.SpinButton.new_with_range(60, 150, 1)
        spacing = Gtk.SpinButton.new_with_range(1, 2, 0.1)
        spacing.set_digits(1)
        for caption, widget in ((_('Page background'), paper), (_('Page brightness, %'), brightness),
                                (_('Text contrast, %'), contrast), (_('Line spacing'), spacing)):
            row = Gtk.Box(spacing=12)
            name = label(caption, wrap=True)
            name.set_hexpand(True)
            row.append(name)
            accessible_label(widget, caption)
            row.append(widget)
            box.append(row)

        inherited_spacing = self.library.settings["line_spacing"]

        def fill(profile):
            paper.set_selected(themes.index(profile["theme"]))
            brightness.set_value(round(profile["brightness"] * 100))
            contrast.set_value(profile["page_contrast"])
            spacing.set_value(profile.get("line_spacing", inherited_spacing))

        fill(reading_profile(mode, self.library.settings["reading_profiles"].get(mode)))
        reset = button(_("Reset"), lambda _b: fill(reading_profile(mode)))
        reset.set_halign(Gtk.Align.START)
        box.append(reset)

        def response(window, result):
            if result == Gtk.ResponseType.APPLY:
                profile = {"theme": themes[paper.get_selected()], "brightness": brightness.get_value() / 100,
                           "page_contrast": contrast.get_value_as_int(), "line_spacing": round(spacing.get_value(), 1)}
                if profile["line_spacing"] == inherited_spacing:
                    profile.pop("line_spacing")
                profiles = self.library.settings["reading_profiles"] | {mode: profile}
                offset = self.current_offset() if self.book else None
                if not self.save_settings({"reading_profiles": profiles, "quick_theme": mode}):
                    return
                self.apply_style()
                if offset is not None:
                    self.restore_position(offset)
            window.destroy()

        dialog.connect("response", response)
        dialog.present()
        return dialog

    def sync_day_night(self):
        if not hasattr(self, "day_night_button"):
            return
        mode = self.library.settings["quick_theme"]
        title, icon, _check, _item = self.theme_choices[mode]
        if self.day_night_button.get_icon_name() != icon:
            self.day_night_button.set_icon_name(icon)
        for key, (_title, _icon, check, item) in self.theme_choices.items():
            check.set_opacity(1 if key == mode else 0)
            item.update_state([Gtk.AccessibleState.SELECTED], [key == mode])
        if mode == "light":
            self.day_night_button.add_css_class("day-mode-icon")
        else:
            self.day_night_button.remove_css_class("day-mode-icon")
        hint = self.shortcut_hint("day-night", localized_join(" · ", (_("Theme"), title)))
        bind(self.day_night_button, tooltip_text=hint)
        accessible_label(self.day_night_button, hint)

    def toggle_day_night(self, *_args):
        index = QUICK_THEMES.index(self.library.settings["quick_theme"])
        self.select_theme(QUICK_THEMES[(index + 1) % len(QUICK_THEMES)])

    def select_theme(self, mode):
        self.day_night_button.popdown()
        if mode == self.library.settings["quick_theme"]:
            return
        offset = self.current_offset() if self.book else None
        if self.save_settings({"quick_theme": mode}):
            self.apply_style()
            if offset is not None:
                self.restore_position(offset)
        else:
            self.sync_day_night()

    def shortcut_hint(self, action, title):
        binding = effective_binding(action, self.library.settings)
        if binding is None:
            return title
        modifiers = Gdk.ModifierType(0)
        for name, mask in (("control", Gdk.ModifierType.CONTROL_MASK),
                           ("shift", Gdk.ModifierType.SHIFT_MASK),
                           ("alt", Gdk.ModifierType.ALT_MASK)):
            if name in binding["modifiers"]:
                modifiers |= mask
        key = Gdk.keyval_from_name(binding["key"])
        if key in (0, Gdk.KEY_VoidSymbol):
            return title
        accelerator = Gtk.accelerator_get_label(key, modifiers)
        return localized_join(" · ", (title, accelerator))

    def refresh_shortcut_hints(self):
        fullscreen = (_("Exit fullscreen mode") if self.is_fullscreen()
                      else _("Fullscreen mode"))
        targets = (
            ("open_button", "open", _("Open books")),
            ("search_button", "search", _("Search")),
            ("toc_button", "contents", _("Contents")),
            ("header_smaller", "smaller", _("Zoom out")),
            ("header_reset", "reset-size", _("Standard size")),
            ("header_larger", "larger", _("Zoom in")),
            ("fullscreen_button", "fullscreen", fullscreen),
            ("accessibility_button", "accessibility", _("Accessibility")),
            ("text_size_decrease", "smaller", _("Decrease text size")),
            ("text_size_reset", "reset-size", _("Default text size")),
            ("text_size_increase", "larger", _("Increase text size")),
        )
        for name, action, title in targets:
            widget = getattr(self, name, None)
            if widget is not None:
                hint = self.shortcut_hint(action, title)
                bind(widget, tooltip_text=hint)
                accessible_label(widget, hint)
        self.set_auto_scroll_playback(self._auto_scroll_tick is not None)
        self.sync_day_night()

    def shortcut_bindings_changed(self):
        self.refresh_shortcut_ui()
        self.refresh_shortcut_hints()
        if self.shortcuts_window is not None:
            self.shortcuts_window.refresh(self.library.settings)

    @staticmethod
    def _dialog_ancestry(window):
        seen = set()
        while isinstance(window, Gtk.Window) and id(window) not in seen:
            seen.add(id(window))
            yield window
            window = window.get_transient_for()

    def dialog_parent(self, source=None, *, exclude=None):
        """Use the foreground member of this reader's transient window tree."""
        root = source.get_root() if isinstance(source, Gtk.Widget) else None
        if not isinstance(root, Gtk.Window) or not any(
            item is self or item is getattr(self, "_converter_window", None)
            for item in self._dialog_ancestry(root)
        ):
            root = self
        if root is exclude or (root is not self and not root.get_visible()):
            root = self
        candidates = []
        windows = Gtk.Window.get_toplevels()
        for index in range(windows.get_n_items()):
            window = windows.get_item(index)
            if window is self or not window.get_visible():
                continue
            chain = tuple(self._dialog_ancestry(window))
            if root in chain and exclude not in chain:
                candidates.append((len(chain), bool(window.is_active()), index, window))
        if not candidates:
            return root
        # Respect a modal child first. A standalone modeless guide must
        # not become the parent of reader actions when the reader has focus.
        modal = [item for item in candidates if item[3].get_modal()]
        if modal:
            return max(modal, key=lambda item: item[:3])[3]
        active = [item for item in candidates if item[1]]
        if active:
            return max(active, key=lambda item: item[:3])[3]
        if root.is_active():
            return root
        return max(candidates, key=lambda item: item[:3])[3]

    @staticmethod
    def _dismiss_dialog_popovers(window):
        """Release GTK/X11 input grabs before mapping a different toplevel."""
        pending = [window]
        popovers = []
        while pending:
            widget = pending.pop()
            if not widget.get_mapped():
                continue
            if isinstance(widget, Gtk.Popover):
                popovers.append(widget)
            child = widget.get_first_child()
            while child is not None:
                pending.append(child)
                child = child.get_next_sibling()
        for popover in reversed(popovers):
            popover.popdown()
            if popover.get_mapped():
                popover.set_visible(False)

    def _restore_dialog_parent_on_close(self, window):
        parent = window.get_transient_for()

        def restore():
            if (not self._closing and parent is not None and parent.get_visible()
                    and not window.get_visible()):
                self.dialog_parent(parent).present()
                self.sync_immersive()
            return GLib.SOURCE_REMOVE

        # The close-request signal precedes default hiding/destruction.
        GLib.idle_add(restore)
        return False

    def present_owned_dialog(self, window, source=None, *, modeless_from_reader=False):
        if self._closing:
            return
        if window.get_visible():
            self.dialog_parent(window).present()
            return
        parent = self.dialog_parent(source, exclude=window)
        for ancestor in self._dialog_ancestry(parent):
            self._dismiss_dialog_popovers(ancestor)
        window.set_transient_for(parent)
        window.set_modal(not modeless_from_reader or parent is not self)
        if not getattr(window, "_libro_restore_parent", False):
            window.connect("close-request", self._restore_dialog_parent_on_close)
            window._libro_restore_parent = True
        window.present()

    def show_about(self, *_args):
        dialog = translated(Adw.AboutWindow,
            transient_for=self,
            modal=True,
            destroy_with_parent=True,
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=__version__,
            comments=_("An EPUB, DRM-free MOBI, FB2, TXT, PDF, DjVu, HTML, Markdown, and CBZ reader with a local library and OPDS catalogs."),
            license_type=Gtk.License.GPL_3_0,
        )
        style_dialog(dialog, "compact")
        dialog.add_link("GitHub", "https://github.com/gagafes/malferma-libro")
        dialog.add_link("gagafes@gmail.com", "mailto:gagafes@gmail.com")
        self.present_owned_dialog(dialog, _args[0] if _args else None)

    def show_manual(self, *_args):
        if self.manual_window is None:
            self.manual_window = translated(
                Adw.Window, transient_for=self, modal=True, destroy_with_parent=True,
                hide_on_close=True, title=_("User guide"),
            )
            style_dialog(self.manual_window, "workspace")
            toolbar = Adw.ToolbarView()
            header = Adw.HeaderBar()
            self.manual_language_selector = translated_dropdown([
                _("Interface language"), "Русский", "English", "Deutsch", "Українська",
            ])
            accessible_label(self.manual_language_selector, _("Language"))
            bind(self.manual_language_selector, tooltip_text=_("Language"))
            self.manual_language_selector.connect("notify::selected", self.manual_language_changed)
            header.pack_end(self.manual_language_selector)
            toolbar.add_top_bar(header)
            self.manual_text_view = Gtk.TextView(
                editable=False, cursor_visible=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                left_margin=24, right_margin=24, top_margin=20, bottom_margin=24,
                vexpand=True,
            )
            self.manual_text_view.add_css_class("reader-text")
            # All four guides use left-to-right text, independently of the UI.
            self.manual_text_view.set_direction(Gtk.TextDirection.LTR)
            accessible_label(self.manual_text_view, _("User guide"))
            toolbar.set_content(Gtk.ScrolledWindow(child=self.manual_text_view, vexpand=True))
            self.manual_window.set_content(toolbar)
        self.refresh_manual_content()
        self.present_owned_dialog(self.manual_window, _args[0] if _args else None, modeless_from_reader=True)

    def manual_language_changed(self, *_args):
        if self._syncing_preferences:
            return
        selected = self.manual_language_selector.get_selected()
        self._manual_language_override = MANUAL_LANGUAGES[selected - 1] if 1 <= selected <= len(MANUAL_LANGUAGES) else None
        self.refresh_manual_content()

    def refresh_manual_content(self):
        if self.manual_text_view is None:
            return
        language = manual_language(self._manual_language_override or self._resolved_interface_language)
        if language == self._manual_text_language:
            return
        try:
            text = manual_text(language)
        except (OSError, UnicodeError) as error:
            self.show_error(_("Could not complete the action"), error)
            return
        self.manual_text_view.get_buffer().set_text(text)
        self._manual_text_language = language

    def show_shortcuts(self, *_args):
        if self.shortcuts_window is None:
            from .shortcut_help import ShortcutHelp

            self.shortcuts_window = ShortcutHelp(self)
        self.shortcut_bindings_changed()
        self.present_owned_dialog(self.shortcuts_window, _args[0] if _args else None)

    def set_status(self, message, announce=True):
        if not self._closing:
            changed = str(message) != self.status.get_text()
            bind(self.status, label=message)
            bind(self.status, tooltip_text=message)
            bind(self.spinner, tooltip_text=message)
            if announce and message and (changed or self._status_toast is None):
                if self._status_toast is not None:
                    self._status_toast.dismiss()
                toast = bind(Adw.Toast.new(str(message)), title=message)
                toast.set_timeout(4)
                def dismissed(item):
                    if self._status_toast is item:
                        self._status_toast = None
                toast.connect("dismissed", dismissed)
                self._status_toast = toast
                overlay = (self.reader_toast_overlay if self.stack.get_visible_child_name() == "reader"
                           else self.toast_overlay)
                overlay.add_toast(toast)

    def show_error(self, title, error):
        if self._closing:
            return
        self.set_status(title)
        dialog = translated(Gtk.MessageDialog,
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE,
            text=title,
            secondary_text=str(error),
        )
        style_dialog(dialog, "compact")
        dialog.connect("response", lambda item, _response: item.destroy())
        self.present_owned_dialog(dialog)


    def sync_window_clip(self, *_args):
        """Avoid a full-window rounded Cairo clip on high-density surfaces."""
        from gi.repository import Gsk

        if not self.get_mapped():
            return
        if isinstance(self.get_renderer(), Gsk.CairoRenderer) and display_scale(self) > 1:
            self.add_css_class("cairo-hidpi")
        else:
            self.remove_css_class("cairo-hidpi")

    def page_changed(self, _stack, _property):
        self.cancel_mouse_gesture()
        self.reading_context_popover.popdown()
        page = self.stack.get_visible_child_name()
        if not self._internal_navigation:
            self._navigation_serial += 1
        if self._last_page == "reader" and page != "reader":
            self.auto_scroll_menu.popdown()
            self.stop_strip_scroll()
            self.meter.pause()
            self.flush_statistics()
            self.finish_page_transition()
            self.cancel_page_prefetch()
            self._frames = Frames()
            self.pause_auto_scroll()
            self._speech_intent += 1
            self.save_progress()
            self.speech.pause()
        if page != "library":
            self.clear_decoders()
        if page == "library":
            self.refresh_library()
        elif page == "catalogs":
            self.restore_catalog()
        self._last_page = page
        self.search_popover.popdown()
        self.update_header()

    def update_header(self):
        page = self.stack.get_visible_child_name() or "library"
        for section, control in (("library", self.my_books_button), ("reader", self.reading_button),
                                 ("catalogs", self.online_libraries_button)):
            if section == page:
                control.add_css_class("suggested-action")
            else:
                control.remove_css_class("suggested-action")
        for name in ("print", "save-pdf", "sleep-timer"):
            action = self.lookup_action(name)
            if action is not None:
                action.set_enabled(self.book is not None and (page == "reader" or name == "sleep-timer"))
        self._place_document_controls(page)
        self.page_layout_button.set_visible(page == "reader"
                                            and "page_layout" not in self.library.settings["hidden_reader_elements"])
        self.page_layout_button.set_sensitive(self.book is not None)
        self.search_stack.set_visible_child_name(page)
        # GtkDropDown opens its own grabbing popup. Do not stack an X11 input
        # grab under it: the search popup can stay mapped after dismissal.
        self.search_popover.set_autohide(page != "catalogs")
        self.reader_navigation.set_visible(page == "reader")
        self.reader_actions.set_visible(page == "reader")
        self.apply_reader_panels(page == "reader")
        # A stack skips hidden children. Restore visibility before selecting
        # the title again, and never show a different section's heading.
        if page != "reader" or self.reader_title.get_visible():
            self.header_titles.set_visible_child_name(page)
        self.reader_tools_button.set_visible(self.is_paged())
        self.document_area_selection.set_visible(isinstance(self.page_document, PdfDocument))
        self.sync_continuous()
        self.page_rotation_button.set_visible(page == "reader" and self.is_paged()
                                              and "rotation" not in self.library.settings["hidden_reader_elements"])
        self.sync_document_rotation()
        self.catalog_navigation.set_visible(page == "catalogs")
        self.search_button.set_sensitive(
            page == "library" or (page == "reader" and self.book is not None)
            or (page == "catalogs" and bool(self.library.catalogs)))
        self.reader_navigation.set_sensitive(self.book is not None)
        self.reader_actions.set_sensitive(self.book is not None)
        self.update_text_size_controls()
        self.update_page_number()
        self.update_accessibility_state()
        self.shelf_switch.set_visible(page == "library")
        self.library_controls.set_visible(page == "library")
        self.sync_immersive()

    def focus_catalog_search(self, _popover):
        if self.stack.get_visible_child_name() == "catalogs":
            self.catalog_search.grab_focus()

    def dismiss_catalog_search_outside(self, gesture, _presses, x, y):
        if (self.stack.get_visible_child_name() != "catalogs"
                or not self.search_popover.get_mapped()):
            return
        event = gesture.get_current_event()
        if event is None or event.get_surface() != self.get_surface():
            return  # Keep interactions on either popup surface intact.
        target = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        if target is self.search_button or (target is not None and target.is_ancestor(self.search_button)):
            return  # The menu button toggles its own popup.
        self.search_button.popdown()

    def open_search(self):
        if not self.search_button.get_sensitive() or not self.search_button.get_visible():
            return
        self.search_button.popup()
        entry = {"library": self.library_search, "reader": self.reader_search,
                 "catalogs": self.catalog_search}[self.stack.get_visible_child_name()]
        entry.grab_focus()

    def open_accessibility_menu(self):
        self.top_bars.set_visible(True)
        if self._accessibility_popup_tick is not None:
            return

        def popup(button, _clock):
            # A hidden fullscreen header needs a layout frame before the
            # popover can be positioned against its button.
            if self._closing:
                self._accessibility_popup_tick = None
                return GLib.SOURCE_REMOVE
            if not button.get_mapped() or button.get_width() <= 0:
                return GLib.SOURCE_CONTINUE
            self._accessibility_popup_tick = None
            button.popup()
            self.sync_immersive()
            return GLib.SOURCE_REMOVE

        self._accessibility_popup_tick = self.accessibility_button.add_tick_callback(popup)

    def complete_book(self, record, book, navigation, quote=None):
        # Returning to the library already refreshes rows. Rebuilding the shelf
        # on the way out competes with the first page and restarts idle workers.
        if self.library.find(record["id"]) is not record:
            self.refresh_library()
            return
        if navigation == self._navigation_serial:
            if quote is not None:
                self.show_book(record, book, quote=quote)
            else:
                self.show_book(record, book)
        else:
            self.refresh_library()
            self.set_status(_("The book is ready to read in your library."))


    @staticmethod
    def clear_list(widget):
        while widget.get_first_child():
            widget.remove(widget.get_first_child())


    def choose_files(self, _button=None):
        if (self._closing or self._native_chooser is not None
                or (self._portal_chooser is not None and self._portal_chooser.active)):
            return
        self._portal_chooser = PortalFileChooser(self, self.import_paths, self.choose_native_files)
        self._portal_chooser.open()

    def choose_native_files(self):
        if self._closing or self._native_chooser is not None:
            return
        chooser = translated(Gtk.FileChooserNative,
            title=_("Open books"),
            transient_for=self,
            modal=True,
            action=Gtk.FileChooserAction.OPEN,
            accept_label=_("Add"),
            cancel_label=_("Cancel"),
        )
        self._native_chooser = chooser
        chooser.set_select_multiple(True)
        book_filter = Gtk.FileFilter()
        bind(book_filter, name=_(BOOK_FILTER_NAME))
        for extension in BOOK_EXTENSIONS:
            book_filter.add_pattern(f"*.{extension}")
            book_filter.add_pattern(f"*.{extension.upper()}")
        chooser.add_filter(book_filter)

        def selected(dialog, response):
            if response == Gtk.ResponseType.ACCEPT and not self._closing:
                items = dialog.get_files()
                paths = [items.get_item(i).get_path() for i in range(items.get_n_items())]
                self.import_paths([path for path in paths if path])
            dialog.destroy()
            if self._native_chooser is dialog:
                self._native_chooser = None

        chooser.connect("response", selected)
        chooser.show()

    def import_paths(self, paths):
        paths = list(paths)
        if not paths:
            return
        token, serial, navigation = self.begin_book_operation()
        def imported(result):
            books, errors = result
            if not books or serial != self._book_serial or books[-1][2]:
                self.refresh_library()
            if books and serial == self._book_serial:
                item, book, duplicate = books[-1]
                if duplicate:
                    self.confirm_duplicate(item, book, navigation)
                else:
                    self.complete_book(item, book, navigation)
            if errors:
                failed_paths = [path for path, _error in errors]
                error = errors[0][1] if len(errors) == 1 else ValueError("\n".join(
                    f"{Path(path).name}: {failure}" for path, failure in errors))
                self._show_task_error(_("Some books could not be opened"), error,
                                      retry=lambda: self.import_paths(failed_paths))

        self.run_task(lambda: import_books(self.library, paths, token), imported,
                      _("Adding books: {count}…").format(count=len(paths)),
                      relevant=lambda: serial == self._book_serial, on_stale=self.refresh_library,
                      on_cancel=self.refresh_library, token=token, retry=lambda: self.import_paths(paths))


    def build_reader(self):
        self.reader_navigation = Gtk.Box(spacing=2)
        self.toc_button = translated(Gtk.ToggleButton, icon_name="view-list-symbolic", tooltip_text=_("Contents"))
        accessible_label(self.toc_button, _("Contents"))
        self.reader_navigation.append(self.toc_button)
        self.book_start = button(_("Start of book"), lambda _: self.go_book_edge(False),
                                 compact=True, icon="go-first-symbolic")
        self.page_jump = self.build_page_jump()
        self.book_end = button(_("End of book"), lambda _: self.go_book_edge(True),
                               compact=True, icon="go-last-symbolic")
        for control in (self.book_start, self.page_jump, self.book_end):
            control.set_focus_on_click(False)
            self.reader_navigation.append(control)
        self.link_navigation = Gtk.Box(spacing=1, valign=Gtk.Align.CENTER, halign=Gtk.Align.START,
                                       css_classes=["link-navigation"])
        self.link_navigation.set_direction(Gtk.TextDirection.LTR)
        self.link_back = button(_("Link history: back"), lambda _: self.visit_history(False), compact=True,
                                icon="media-seek-backward-symbolic")
        self.link_forward = button(_("Link history: forward"), lambda _: self.visit_history(True), compact=True,
                                   icon="media-seek-forward-symbolic")
        self.history_button = button(_("Navigation history"), self.show_navigation_history,
                                     compact=True, icon="document-open-recent-symbolic")
        self.note_previous = button(_("Previous footnote"), lambda _: self.browse_notes(previous=True),
                                    compact=True, icon="go-previous-symbolic")
        self.notes_button = button(_("Notes"), self.browse_notes, compact=True,
                                   icon="accessories-dictionary-symbolic")
        self.note_next = button(_("Next footnote"), lambda _: self.browse_notes(following=True),
                                compact=True, icon="go-next-symbolic")
        self.note_controls = (self.note_previous, self.notes_button, self.note_next)
        self.link_controls = (self.link_back, self.history_button, self.link_forward, *self.note_controls)
        self.has_notes = False
        for control in self.link_controls:
            control.set_focus_on_click(False)
            control.add_css_class("compact-toolbar-button")
            control.add_css_class("flat")
            self.link_navigation.append(control)
        self.reset_link_history()
        self.font_size = Gtk.SpinButton.new_with_range(FONT_SIZE_MIN, FONT_SIZE_MAX, 1)
        self.font_size.set_value(self.library.settings.get("font_size", 20))
        bind(self.font_size, tooltip_text=_("Font size"))
        self.font_size.connect("value-changed", self.style_changed)
        self.font_size.connect("value-changed", lambda *_args: self.update_text_size_controls())
        tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.document_toolbar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        def tool_row(title, control):
            row = Gtk.Box(spacing=8)
            caption = label(title, wrap=True)
            caption.set_hexpand(True)
            caption.set_max_width_chars(17)
            row.append(caption)
            row.append(control)
            self.document_toolbar.append(row)

        # A GtkDropDown inside this autohiding popover leaves a stale input
        # grab on X11. Both choices must stay in the same popup surface.
        fit = Gtk.Box(homogeneous=True, css_classes=["linked"])
        accessible_label(fit, _("Page fit"))
        self.document_fit_buttons = []
        for mode, title, hint in (
            ("width", _("Fit width"), _("Fit to width")),
            ("page", _("Whole page"), _("Fit whole page")),
        ):
            option = translated(Gtk.ToggleButton, tooltip_text=hint, hexpand=True)
            caption = label(title, wrap=True)
            caption.set_max_width_chars(14)
            caption.set_halign(Gtk.Align.CENTER)
            caption.set_justify(Gtk.Justification.CENTER)
            option.set_child(caption)
            accessible_label(option, hint)
            if self.document_fit_buttons:
                option.set_group(self.document_fit_buttons[0])
            option.connect("clicked", self.document_fit_changed, mode)
            self.document_fit_buttons.append(option)
            fit.append(option)
        self.document_toolbar.append(fit)
        self.document_zoom = Gtk.SpinButton.new_with_range(25, 300, 25)
        self.document_zoom.set_width_chars(3)
        self.document_zoom.set_value(100)
        bind(self.document_zoom, tooltip_text=_("100% uses the selected page fit"))
        accessible_label(self.document_zoom, _("Page zoom, %"))
        self.document_zoom_handler = self.document_zoom.connect("value-changed", self.document_zoom_changed)
        self.document_zoom.connect("value-changed", lambda *_args: self.update_text_size_controls())
        tool_row(_("Zoom, %"), self.document_zoom)
        rotation_buttons = Gtk.Box(homogeneous=True, css_classes=["linked"])
        for delta, caption, icon in (
            (-90, _("Rotate left"), "object-rotate-left-symbolic"),
            (90, _("Rotate right"), "object-rotate-right-symbolic"),
        ):
            rotation_buttons.append(button(caption, lambda _button, step=delta: self.rotate_document(step),
                                           compact=True, icon=icon))
        tool_row(_("Rotation"), rotation_buttons)
        self.document_toolbar.append(self.build_scan_controls())
        self.document_toolbar.append(Gtk.Separator())
        self.document_night = translated(
            Gtk.Switch, valign=Gtk.Align.CENTER,
            tooltip_text=_("Screen only. Printing and export keep the original colors."))
        accessible_label(self.document_night, _("Night mode for this book"))
        self.document_night_handler = self.document_night.connect("notify::active", self.document_night_changed)
        # GtkPopover does not forward the window's Space activation to GtkSwitch.
        night_keys = Gtk.ShortcutController()
        night_keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.KeyvalTrigger.new(Gdk.KEY_space, Gdk.ModifierType(0)), Gtk.SignalAction.new("activate")))
        self.document_night.add_controller(night_keys)
        tool_row(_("Night mode"), self.document_night)
        self.continuous_switch = translated(Gtk.Switch, valign=Gtk.Align.CENTER,
                                            tooltip_text=_("Use one page and Fit width."))
        accessible_label(self.continuous_switch, _("Continuous scrolling"))
        self._continuous_handler = self.continuous_switch.connect("notify::active", self.continuous_changed)
        self.document_area_selection = translated(
            Gtk.ToggleButton,
            tooltip_text=_("Drag to select a page region for a quote or OCR."))
        button_content(self.document_area_selection, _("Select area"), icon="selection-mode-symbolic")
        accessible_label(self.document_area_selection, _("Drag to select a page region for a quote or OCR."))
        self.document_area_selection.connect("toggled", self.clear_fixed_text_selection)
        self.document_area_selection.set_visible(False)
        self.document_retry = button(_("Retry"), lambda _b: self.render_document_page(self.current_offset()),
                                     compact=True, icon="view-refresh-symbolic")
        self.document_retry.set_visible(False)
        self.reader_navigation.append(self.document_retry)
        self.document_toolbar.set_visible(False)
        tools.append(self.document_toolbar)

        searchbar = Gtk.Box(spacing=8)
        self.reader_search = translated(Gtk.SearchEntry, placeholder_text=_("Search the whole book"), hexpand=True)
        searchbar.append(self.reader_search)
        searchbar.append(button(_("Search"), lambda _b: self.find_text(), compact=True))
        searchbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        searchbox.append(searchbar)
        self.build_book_search_controls(searchbox)
        self.search_stack.add_named(searchbox, "reader")
        self.bookmarks_button = translated(Gtk.MenuButton, icon_name="user-bookmarks-symbolic", tooltip_text=_("Bookmarks"))
        accessible_label(self.bookmarks_button, _("Bookmarks"))
        self.reader_title = label(_("Open a book from the library."), "heading")
        self.reader_title.add_css_class("scalable-header-title")
        self.reader_title.set_max_width_chars(48)
        self.reader_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.reader_title.set_single_line_mode(True)
        self.header_titles.add_named(self.reader_title, "reader")
        # Use the gap between navigation and reading actions in compact mode.
        # This label shares the real title, including live metadata changes.
        self.compact_book_title = Gtk.Label(
            hexpand=True, single_line_mode=True, ellipsize=Pango.EllipsizeMode.END,
            visible=False, css_classes=["heading"],
        )
        for prop in ("label", "attributes", "tooltip-text"):
            self.reader_title.bind_property(prop, self.compact_book_title, prop, GObject.BindingFlags.SYNC_CREATE)
        self.narrow_document_row.append(self.compact_book_title)
        self.reader_split = Adw.OverlaySplitView(vexpand=True, sidebar_width_unit=Adw.LengthUnit.PX)
        self.reader_split.set_sidebar(self.build_sidebar())
        self.reader_split.set_show_sidebar(True)
        self.reader_split.bind_property(
            "show-sidebar", self.toc_button, "active",
            GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE,
        )
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 900sp"))
        breakpoint.add_setter(self.reader_split, "collapsed", True)
        breakpoint.add_setter(self.reader_split, "show-sidebar", False)
        self.add_breakpoint(breakpoint)
        self.text_view = PageTextView(
            editable=False,
            cursor_visible=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            left_margin=36,
            right_margin=36,
            top_margin=24,
            bottom_margin=48,
            pixels_below_lines=8,
        )
        # The page's paragraphs follow their own Unicode direction, independent
        # of the language selected for toolbars and preferences.
        self.text_view.set_direction(Gtk.TextDirection.LTR)
        accessible_label(self.text_view, _("Book page"))
        self.text_view.add_css_class("reader-text")
        self.buffer = self.text_view.get_buffer()
        self.footnote_tag = self.buffer.create_tag("footnote", underline=Pango.Underline.SINGLE,
                                                   weight=Pango.Weight.BOLD)
        self.note_popup = None
        self.install_link_handlers(self.text_view)
        self._soft_breaks = ()
        self._reader_prefix_length = 0
        self._converted_text_tag = self.buffer.create_tag("converted-text")
        self._reader_direction_tags = {
            "ltr": self.buffer.create_tag("reader-ltr", direction=Gtk.TextDirection.LTR,
                                          justification=Gtk.Justification.LEFT),
            "rtl": self.buffer.create_tag("reader-rtl", direction=Gtk.TextDirection.RTL,
                                          justification=Gtk.Justification.LEFT),
        }
        self.literary_tags = {
            kind: self.buffer.create_tag(f"literary-{kind}", indent=0,
                                         left_margin=20, right_margin=20,
                                         justification=Gtk.Justification.LEFT,
                                         pixels_above_lines=0, pixels_below_lines=0)
            for kind in ("quote", "epigraph", "verse", "stanza", "sidebar")
        }
        self.literary_tags["epigraph"].set_property("style", Pango.Style.ITALIC)
        for kind in ("verse", "stanza"):
            self.literary_tags[kind].set_property("insert-hyphens", False)
        self._prose_separator_tag = self.buffer.create_tag("prose-separator", invisible=True)
        self._verse_separator_tag = self.buffer.create_tag("literary-verse-separator", invisible=True)
        self.heading_keep_tag = self.buffer.create_tag(HEADING_KEEP_TAG)
        self.code_tag = self.buffer.create_tag("markdown-code", family="monospace", insert_hyphens=False)
        self.heading_tags = tuple(
            # Override paragraph fill, retaining the paragraph's writing direction.
            self.buffer.create_tag(f"heading-{level}", weight=Pango.Weight.BOLD,
                                   justification=Gtk.Justification.LEFT, indent=0,
                                   pixels_above_lines=8, pixels_below_lines=6)
            for level in range(1, 7)
        )
        self.init_quotes()
        self.search_tag = self.buffer.create_tag("search", background="#f3d775", foreground="#222222")
        self.speech_tag = self.buffer.create_tag("speech", background="#d4e4b8", foreground="#202820")
        self.reader_scroll = Gtk.ScrolledWindow(has_frame=False)
        self.reader_scroll.set_child(self.text_view)
        self.init_illustration_ui()
        self.document_picture = PagePicture(can_shrink=False, halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        bind(self.document_picture, alternative_text=_("Document page"))
        self.document_canvas = DocumentCanvas(orientation=Gtk.Orientation.VERTICAL)
        for axis in (self.reader_scroll.get_hadjustment(), self.reader_scroll.get_vadjustment()):
            axis.connect("value-changed", self.document_canvas.scroll_changed)
        self.document_canvas.set_focusable(True)
        accessible_label(self.document_canvas, _("Document page"))
        self.document_canvas.add_css_class("document-canvas")
        self.document_notice = margins(label(_("Loading page…"), wrap=True), 24)
        self.document_notice.add_css_class("document-notice")
        self.document_canvas.append(self.document_notice)
        self.document_pages = Gtk.Box(spacing=PAGE_GUTTER, halign=Gtk.Align.CENTER)
        self.document_pages.set_direction(Gtk.TextDirection.LTR)
        self.document_pictures = [self.document_picture]
        self.document_pictures.append(PagePicture(can_shrink=False, valign=Gtk.Align.START, visible=False))
        for picture in self.document_pictures:
            column = self.document_sheet(picture)
            column.set_visible(picture.get_visible())
            self.document_pages.append(column)
        self.document_canvas.append(self.document_pages)
        self.init_continuous()
        self.init_fixed_links()
        for picture in self.sheet_widgets:
            self.watch_region(picture)
        self.reader_scroll.connect("map", self.watch_reader_layout)
        self.reader_scroll.connect("unmap", self.unwatch_reader_layout)
        adjustment = self.reader_scroll.get_vadjustment()
        adjustment.connect("changed", self.text_layout_range_changed)
        adjustment.connect("value-changed", self.scroll_changed)
        scroll_input = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll_input.connect("scroll", self.scroll_reader_surface)
        scroll_input.connect("scroll-begin", self.begin_surface_scroll)
        scroll_input.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.reader_scroll.add_controller(scroll_input)
        click = Gtk.GestureClick()
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self.reading_pointer_pressed)
        self.reader_scroll.add_controller(click)
        self.install_mouse_gestures()
        self.reader_overlay = Gtk.Overlay(child=self.reader_scroll)
        self.init_page_numbers(self.reader_overlay)
        # Allocate the footer in the same pane as the paper, not across the
        # fixed outline. Reader toasts stay above it, off the navigation controls.
        self.reader_toast_overlay = Adw.ToastOverlay(child=self.reader_overlay, vexpand=True)
        reader_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        reader_pane.append(self.reader_toast_overlay)
        reader_pane.append(self.bottom_bars)
        self.reader_split.set_content(reader_pane)
        self.document_text_view = Gtk.TextView(buffer=self.buffer, editable=False, cursor_visible=True,
                                         wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=16, right_margin=16,
                                         top_margin=8, bottom_margin=8)
        self.document_text_view.set_direction(Gtk.TextDirection.LTR)
        accessible_label(self.document_text_view, _("Page text · search and read aloud"))
        self.document_text_view.add_css_class("reader-text")
        self.watch_quotes(self.document_text_view)
        text_scroll = Gtk.ScrolledWindow(min_content_height=120, max_content_height=180,
                                         propagate_natural_height=True)
        text_scroll.set_child(self.document_text_view)
        self.document_text_expander = translated(Gtk.Expander, label=_("Page text"),
                                                 tooltip_text=_("Page text · search and read aloud"))
        self.document_text_expander.set_child(text_scroll)
        self.document_text_expander.set_visible(False)
        searchbox.append(self.document_text_expander)
        self.document_text_expander.connect("notify::expanded", lambda expander, _prop:
            self.book_search_scroll.set_max_content_height(160 if expander.get_expanded() else 300))
        self.reader_tools_popover = Gtk.Popover(has_arrow=False, child=margins(tools, 6))
        self.reader_tools_popover.set_size_request(300, -1)
        self.reader_tools_button = translated(Gtk.MenuButton, icon_name="document-page-setup-symbolic", tooltip_text=_("Book page"))
        accessible_label(self.reader_tools_button, _("Book page"))
        self.reader_tools_button.set_popover(self.reader_tools_popover)
        self.speech_play = button(_("Read aloud"), self.toggle_speech, compact=True)
        self.speech_stop = button(_("Stop"), self.stop_speech, compact=True)
        self.speech_menu_button = button(_("Narration"), self.show_voice_settings,
                                         compact=True, icon="preferences-system-symbolic")
        self.speech_controls = margins(Gtk.Box(homogeneous=True), 1)
        self.speech_controls.add_css_class("linked")
        for control in (self.speech_play, self.speech_stop, self.speech_menu_button):
            control.add_css_class("compact-toolbar-button")
            self.speech_controls.append(control)
        self.speech_frame = Gtk.Frame(child=self.speech_controls, valign=Gtk.Align.CENTER)
        self.footer_main.append(self.speech_frame)
        self.build_auto_scroll()
        self.build_sleep_timer()
        self.reader_actions = Gtk.Box(spacing=2)
        self.text_size_actions = Gtk.Box()
        self.text_size_actions.add_css_class("linked")
        self.text_size_decrease = button(_("Decrease text size"), lambda _b: self.adjust_text_size(-1),
                                         compact=True, icon="zoom-out-symbolic")
        self.text_size_reset = button(_("Default text size"), lambda _b: self.adjust_text_size(0),
                                      compact=True, icon="zoom-original-symbolic")
        self.text_size_increase = button(_("Increase text size"), lambda _b: self.adjust_text_size(1),
                                         compact=True, icon="zoom-in-symbolic")
        for control in (self.text_size_decrease, self.text_size_reset, self.text_size_increase):
            self.text_size_actions.append(control)
        self.header_smaller = button(_("Decrease text size"), lambda _: self.adjust_text_size(-1),
                                     compact=True, icon="zoom-out-symbolic")
        self.header_reset = button(_("Standard size"), lambda _: self.adjust_text_size(0),
                                   compact=True, icon="zoom-original-symbolic")
        self.header_larger = button(_("Increase text size"), lambda _: self.adjust_text_size(1),
                                    compact=True, icon="zoom-in-symbolic")
        self.reader_zoom_group = Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["linked"])
        for control in (self.header_smaller, self.header_reset, self.header_larger):
            control.set_focus_on_click(False)
            self.reader_zoom_group.append(control)
        self.reader_actions.append(self.reader_zoom_group)
        self.reader_actions.append(self.reader_tools_button)
        self.reader_actions.append(self.bookmarks_button)
        compact = Adw.Breakpoint.new(self.compact_header_condition())
        compact.add_setter(self.reader_split, "collapsed", True)
        compact.add_setter(self.reader_split, "show-sidebar", False)
        self._compact_header = False
        compact.connect("apply", self.arrange_document_controls, True)
        compact.connect("unapply", self.arrange_document_controls, False)
        self.compact_breakpoint = compact
        self.add_breakpoint(compact)
        self.refresh_bookmarks()
        return self.reader_split

    def arrange_document_controls(self, _breakpoint, narrow):
        self._compact_header = narrow
        if narrow:
            # Reduce the footer minimum before GTK measures the resized window.
            # The next allocation still decides whether history needs a second row.
            self.set_footer_compact(True)
        # Leave room for both the window icon and the three window buttons
        # on Plasma. Keep the page jump and its neighbours together.
        navigation = self.reader_navigation
        target = self.narrow_document_row if narrow else self.section_controls
        if navigation.get_parent() is not target:
            navigation.get_parent().remove(navigation)
            target.prepend(navigation)
        page = self.stack.get_visible_child_name()
        self._place_document_controls(page)
        self.apply_reader_panel_sizes()
        self.refresh_reader_style()

    def _place_document_controls(self, page):
        # The catalogue has only the search button here. Keep it in the main
        # header instead of giving a single icon a whole row at compact widths.
        lower = self._compact_header and page != "catalogs"
        target = self.narrow_document_row if lower else self.header_end
        parent = self.document_controls.get_parent()
        if parent is not target:
            parent.remove(self.document_controls)
            if lower:
                target.append(self.document_controls)
            else:
                target.prepend(self.document_controls)
        self.narrow_document_row.set_visible(lower)
        self.place_compact_title(page)

    def place_compact_title(self, page):
        wants_title = "title" not in self.library.settings["hidden_reader_elements"]
        self.header_titles.set_visible(page == "library" or (
            not self._compact_header and (page != "reader" or wants_title)))
        show = self._compact_header and page == "reader" and wants_title
        self.compact_book_title.set_visible(show)
        self.narrow_document_row.set_halign(Gtk.Align.FILL if show else Gtk.Align.CENTER)

    def adjust_text_size(self, direction):
        if self.book is None:
            return
        paged = self.is_paged()
        control = self.document_zoom if paged else self.font_size
        default, step = (100, 25) if paged else (20, 2)
        control.set_value(default if direction == 0 else control.get_value() + direction * step)
        self.update_text_size_controls()

    def update_text_size_controls(self):
        if not hasattr(self, "text_size_increase"):
            return
        control = self.document_zoom if self.is_paged() else self.font_size
        value = control.get_value()
        adjustment = control.get_adjustment()
        opened = self.book is not None
        self.text_size_decrease.set_sensitive(opened and value > adjustment.get_lower())
        self.text_size_increase.set_sensitive(opened and value < adjustment.get_upper())
        self.header_smaller.set_sensitive(self.text_size_decrease.get_sensitive())
        self.header_larger.set_sensitive(self.text_size_increase.get_sensitive())
        self.text_size_reset.set_sensitive(opened and value != (100 if self.is_paged() else 20))
        self.header_reset.set_sensitive(self.text_size_reset.get_sensitive())

    def install_mouse_gestures(self):
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.copy_context_button = button(_("Copy"), self.copy_reader_text, icon="edit-copy-symbolic")
        self.select_context_button = button(_("Select all"), self.select_reader_text, icon="edit-select-all-symbolic")
        self.print_context_button = button(_("Print"), self.print_selected_text, icon="document-print-symbolic")
        self.quote_context_button = button(_("Save quote"), self.save_selected_fixed_quote, icon="libro-quotes-symbolic")
        self.quote_context_button.set_visible(False)
        self._context_fixed_link = None
        self.preview_link_button = button(_("Preview link"), self.preview_context_link, icon="view-reveal-symbolic")
        self.open_link_button = button(_("Open"), self.open_context_link, icon="go-jump-symbolic")
        self.copy_link_button = button(_("Copy link"), self.copy_context_link, icon="edit-copy-symbolic")
        for item in (self.preview_link_button, self.open_link_button, self.copy_link_button):
            item.add_css_class("flat")
            item.set_visible(False)
            menu.append(item)
        for item in (self.copy_context_button, self.quote_context_button, self.select_context_button, self.print_context_button):
            item.add_css_class("flat")
            menu.append(item)
        self.document_area_selection.add_css_class("flat")
        menu.append(self.document_area_selection)
        self.reading_context_popover = action_menu(self, margins(menu, 4))
        self.document_area_selection.connect("clicked", lambda *_args: self.reading_context_popover.popdown())
        self.reading_context_popover.set_parent(self.reader_scroll)
        # Delay the right-click menu until release: TextView's native popup on
        # press would grab the pointer before a right-drag can be recognized.
        self.gesture_click = Gtk.GestureClick(button=3)
        self.gesture_drag = Gtk.GestureDrag(button=3)
        for gesture in (self.gesture_drag, self.gesture_click):
            gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            self.reader_scroll.add_controller(gesture)
            gesture.connect("cancel", lambda *_args: self.cancel_mouse_gesture())
        self.gesture_click.group(self.gesture_drag)
        self.gesture_click.connect("pressed", lambda gesture, _count, x, y: self.gesture_begin(gesture, x, y))
        self.gesture_click.connect("released", self.gesture_click_released)
        self.gesture_drag.connect("drag-begin", self.gesture_begin)
        self.gesture_drag.connect("drag-update", self.gesture_update)
        self.gesture_drag.connect("drag-end", self.gesture_end)

    def gesture_begin(self, gesture, x, y):
        if (not math.isfinite(x) or not math.isfinite(y)
                or self._closing or self.book is None or self.record is None
                or self.stack.get_visible_child_name() != "reader"
                or not self.library.settings["mouse_gestures"]):
            return False
        if not self._mouse_active:
            self._mouse_origin = (x, y)
            self._mouse_distance = 0
            self._mouse_context = (self.record["id"], self.chapter_index, self._navigation_serial)
            self.mouse_navigation.begin(x, y)
            self._mouse_active = True
            self.reading_context_popover.popdown()
        if gesture is not None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        return True

    def gesture_update(self, _gesture, dx, dy):
        if not math.isfinite(dx) or not math.isfinite(dy):
            self.cancel_mouse_gesture()
            return
        if self._mouse_active:
            self._mouse_distance = max(self._mouse_distance, math.hypot(dx, dy))
            self.mouse_navigation.update(self._mouse_origin[0] + dx, self._mouse_origin[1] + dy)

    def gesture_click_released(self, gesture, _count, x, y):
        if not self.library.settings["mouse_gestures"] and self.is_paged():
            self.show_reader_context_menu(x, y)
            return
        self.gesture_end(gesture, x - self._mouse_origin[0], y - self._mouse_origin[1])

    def gesture_end(self, _gesture, dx, dy):
        if not self._mouse_active:
            return 0
        self.gesture_update(_gesture, dx, dy)
        if not self._mouse_active:
            return 0
        x, y = self._mouse_origin[0] + dx, self._mouse_origin[1] + dy
        context = (self.record["id"], self.chapter_index, self._navigation_serial) if self.record else None
        valid = (not self._closing and self.book is not None and context == self._mouse_context
                 and self.stack.get_visible_child_name() == "reader"
                 and self.library.settings["mouse_gestures"])
        delta = self.mouse_navigation.finish(x, y) if valid else 0
        distance = self._mouse_distance
        self.cancel_mouse_gesture()
        if valid:
            if delta:
                self.change_chapter(delta)
            elif distance < 12:
                self.show_reader_context_menu(x, y)
        return delta

    def cancel_mouse_gesture(self):
        self.mouse_navigation.cancel()
        self._mouse_active = False
        self._mouse_context = None

    def show_reader_context_menu(self, x, y):
        self._context_fixed_link = context = self.fixed_context_link(x, y)
        link = context[2] if context else None
        self.preview_link_button.set_visible(bool(link and link.page is not None))
        self.open_link_button.set_visible(link is not None)
        self.copy_link_button.set_visible(bool(link and link.url))
        fixed_selected = bool(self.selected_fixed_text())
        selected = fixed_selected or bool(self.buffer.get_selection_bounds())
        has_text = self.buffer.get_char_count() > 0
        self.copy_context_button.set_visible(link is None and selected)
        self.copy_context_button.set_sensitive(selected)
        self.quote_context_button.set_visible(link is None and fixed_selected)
        self.print_context_button.set_visible(link is None and selected and not self.is_paged())
        self.print_context_button.set_sensitive(selected and not self.is_paged())
        self.select_context_button.set_visible(link is None and has_text)
        self.select_context_button.set_sensitive(has_text)
        self.document_area_selection.set_visible(link is None and isinstance(self.page_document, PdfDocument))
        if not any(control.get_visible() for control in (self.preview_link_button, self.open_link_button,
                   self.copy_link_button, self.copy_context_button, self.quote_context_button,
                   self.print_context_button, self.select_context_button, self.document_area_selection)):
            return
        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y, rectangle.width, rectangle.height = round(x), round(y), 1, 1
        self.reading_context_popover.set_pointing_to(rectangle)
        self.reading_context_popover.popup()

    def preview_context_link(self, *_args):
        context = self._context_fixed_link
        self.reading_context_popover.popdown()
        if context:
            GLib.idle_add(self.show_fixed_link_preview, context)

    def open_context_link(self, *_args):
        context = self._context_fixed_link
        self.reading_context_popover.popdown()
        if context and context[0].sheet is context[1] and context[1][0] is self.record:
            self.follow_fixed_link(context[2], context[1][1])

    def copy_context_link(self, *_args):
        context = self._context_fixed_link
        self.reading_context_popover.popdown()
        if context and context[0].sheet is context[1] and context[1][0] is self.record and context[2].url:
            self.get_clipboard().set(context[2].url)

    def copy_reader_text(self, _button=None):
        selected = self.selected_fixed_text()
        if selected:
            self.get_clipboard().set(selected)
        elif self._soft_breaks and (bounds := self.buffer.get_selection_bounds()):
            self.get_clipboard().set(self.clean_selection(bounds))
        else:
            self.buffer.copy_clipboard(self.get_clipboard())
        self.reading_context_popover.popdown()

    def select_reader_text(self, _button=None):
        self.manual_scroll()
        if not self.select_all_fixed_text():
            self.buffer.select_range(self.buffer.get_start_iter(), self.buffer.get_end_iter())
        self.reading_context_popover.popdown()

    def print_selected_text(self, *_args):
        from .print_ui import print_selection
        bounds = self.buffer.get_selection_bounds()
        if bounds:
            print_selection(self, self.clean_selection(bounds))

    def show_print_preview(self, *_args):
        try:
            from .print_ui import show_preview
            show_preview(self)
        except (ImportError, ValueError, OSError) as exc:
            self.show_error(_("Print"), exc)

    def show_preferences(self, *_args):
        self.present_preferences(self.preferences_window.get_visible_page() or self.general_preferences_page)

    def present_preferences(self, page, focus=None):
        window = self.preferences_window
        if window.get_visible():
            foreground = self.dialog_parent(window)
            if foreground is not window:
                foreground.present()
                return
        # A standalone guide may be read beside the book. When opening
        # Settings from the reader, hide that guide rather than attaching
        # Settings beneath it and forming a reversed dialog hierarchy.
        if (self.manual_window is not None and self.manual_window.get_visible()
                and self.manual_window.get_transient_for() is self
                and not self.manual_window.get_modal()):
            self.manual_window.hide()
        window.set_visible_page(page)
        self.present_owned_dialog(window, self)
        if focus is not None and window.get_visible():
            focus.grab_focus()

    def build_preferences(self):
        window = translated(Adw.PreferencesWindow, transient_for=self, modal=True, title=_("Settings"), hide_on_close=True)
        window.add_css_class("reader-preferences")
        window.set_direction(self.get_direction())
        style_dialog(window, "workspace")
        window.set_size_request(360, 280)
        compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 540px or max-width: 540sp"))
        page = translated(Adw.PreferencesPage, title=_("Interface"), icon_name="preferences-desktop-appearance-symbolic")
        self.general_preferences_page = page
        window.add(page)
        interface = translated(Adw.PreferencesGroup, title=_("Interface"),
            description=_("Your desktop environment controls system fonts, scaling, and window buttons. Widgets use libadwaita."))
        page.add(interface)
        self.interface_language_selector = translated_dropdown(
            [_("System"), *(name for _code, name in LANGUAGE_CHOICES)])
        self.interface_language_selector.set_selected(
            INTERFACE_LANGUAGE_CODES.index(self._startup_interface_language))
        self.reopen_last_book_switch = Gtk.Switch(active=self.library.settings["reopen_last_book"])
        self.windowed_hide_switch = Gtk.Switch(active=self.library.settings["auto_hide_windowed"])
        self.pin_header_switch = Gtk.Switch(active=not self.library.settings["auto_hide_header"])
        self.pin_footer_switch = Gtk.Switch(active=not self.library.settings["auto_hide_footer"])
        self.close_to_tray_switch = Gtk.Switch(active=self.library.settings["close_to_tray"])
        self.close_to_tray_switch.connect("notify::active", self.tray_preference_changed)

        def row(group, title, widget, subtitle=None, *, full_value=False, adaptive=False):
            # Leave wheel and touchpad scrolling to the preferences viewport.
            # Drag, click, keyboard and accessibility actions remain native.
            if isinstance(widget, (Gtk.Scale, Gtk.SpinButton, Gtk.DropDown)):
                for controller in widget.observe_controllers():
                    if isinstance(controller, Gtk.EventControllerScroll):
                        controller.set_propagation_phase(Gtk.PropagationPhase.NONE)
            widget.set_valign(Gtk.Align.CENTER)
            accessible_label(widget, title)
            if adaptive or isinstance(widget, (Gtk.DropDown, Gtk.Scale)):
                item = translated(Adw.PreferencesRow, title=title, activatable=False, selectable=False)
                titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True,
                                 valign=Gtk.Align.CENTER)
                caption = label(title, wrap=True)
                # Preserve space for a readable title even with long imported names.
                caption.set_width_chars(7)
                caption.set_mnemonic_widget(widget)
                titles.append(caption)
                if subtitle:
                    detail = label(subtitle, "dim-label", wrap=True)
                    detail.add_css_class("caption")
                    titles.append(detail)
                fields = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6)
                fields.append(titles)
                fields.append(widget)
                item.set_child(fields)
                compact.add_setter(fields, "orientation", Gtk.Orientation.VERTICAL)
                compact.add_setter(fields, "spacing", 4)
                if isinstance(widget, Gtk.DropDown):
                    self._fit_preference_dropdown(widget, full_label=full_value)
                group.add(item)
                return
            item = translated(Adw.ActionRow, title=title)
            item.add_css_class("setting-row")
            if subtitle:
                bind(item, subtitle=subtitle)
            item.add_suffix(widget)
            item.set_activatable_widget(widget)
            group.add(item)

        row(interface, _("Interface language"), self.interface_language_selector)
        row(interface, _("Open the last book at startup"), self.reopen_last_book_switch)
        row(interface, _("Minimize to tray when closing the window"), self.close_to_tray_switch)

        reading_page = translated(Adw.PreferencesPage, title=_("Reading"), icon_name="view-paged-symbolic")
        self.reading_preferences_page = reading_page
        window.add(reading_page)
        appearance = translated(Adw.PreferencesGroup, title=_("Book page"),
            description=_("Page colors and fonts are configured separately from the interface."))
        fonts = translated(Adw.PreferencesGroup, title=_("Typography"))
        reading = translated(Adw.PreferencesGroup, title=_("Page layout"))
        navigation = translated(Adw.PreferencesGroup, title=_("Reading navigation"))
        self.add_reading_styles(reading_page, row)
        for group in (appearance, fonts, reading, navigation):
            reading_page.add(group)
        self.theme_selector = translated_dropdown([
            _("Follow system"), _("Day"), _("Sepia"), _("Night"), _("Default"),
        ])
        self.theme_selector.set_selected(PAGE_THEMES.index(self.library.settings["theme"]))
        self.font_keys = self.font_choices()
        self.font_selector = searchable_dropdown()
        self.font_selector.set_model(translated_strings(self.font_labels()))
        self.font_selector.set_selected(self.font_keys.index(self.library.settings.get("font_family", "notoserif")))
        self.brightness = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 30, 100, 1)
        self.brightness.set_size_request(128, -1)
        self.brightness.set_hexpand(True)
        self.brightness.set_digits(0)
        self.brightness.set_draw_value(True)
        self.brightness.set_value(self.library.settings.get("brightness", 1.0) * 100)
        bind(self.brightness, tooltip_text=_("Dims the page colors; does not change monitor brightness."))
        self.reader_width = Gtk.SpinButton.new_with_range(READER_WIDTH_MIN, READER_WIDTH_MAX, 40)
        self.reader_width.set_value(self.library.settings["reader_width"])
        row(appearance, _("Page background"), self.theme_selector)
        self.add_background_preferences(appearance, row)
        row(fonts, _("Book font"), self.font_selector)
        font_actions = Gtk.Box(spacing=8)
        compact.add_setter(font_actions, "orientation", Gtk.Orientation.VERTICAL)
        font_actions.append(button(_("Add font…"), self.choose_reader_font))
        self.remove_font_button = button(_("Remove added font"), self.remove_reader_font)
        font_actions.append(self.remove_font_button)
        # Allow translated labels to shrink while the compact layout takes effect.
        for action in (font_actions.get_first_child(), self.remove_font_button):
            content = action.get_child()
            caption = content.get_last_child() if isinstance(content, Gtk.Box) else content
            caption.set_wrap(True)
            caption.set_justify(Gtk.Justification.CENTER)
        row(fonts, _("Custom fonts"), font_actions,
            _("TTF and OTF fonts are saved for this reader only."), adaptive=True)
        self.font_preview = label(_("The quick brown fox jumps over the lazy dog."), wrap=True)
        self.font_preview.set_max_width_chars(36)
        row(fonts, _("Font preview"), self.font_preview, adaptive=True)
        self.update_font_preview()
        self.font_selector.connect("notify::selected", self.update_font_preview)
        row(fonts, _("Text size"), self.font_size,
            _("PDF, DjVu and CBZ retain their original fonts and colors; use zoom to change their size."))
        self.line_spacing = Gtk.SpinButton.new_with_range(LINE_SPACING_MIN, LINE_SPACING_MAX, 0.1)
        self.line_spacing.set_digits(1)
        self.line_spacing.set_value(self.library.settings["line_spacing"])
        # Keep a single setting; the accessibility popover mirrors this one.
        self.page_line_spacing = self.line_spacing
        row(fonts, _("Line spacing"), self.line_spacing)
        row(reading, _("Maximum text width"), self.reader_width,
            _("In pixels; text is centered in wide windows."))
        row(appearance, _("Page brightness, %"), self.brightness,
            _("Dims the page colors; does not change monitor brightness."))
        self.page_contrast = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 60, 150, 1)
        self.page_contrast.set_size_request(128, -1)
        self.page_contrast.set_hexpand(True)
        self.page_contrast.set_digits(0)
        self.page_contrast.set_draw_value(True)
        self.page_contrast.set_value(self.library.settings["page_contrast"])
        row(appearance, _("Text contrast, %"), self.page_contrast)
        self.add_reader_layout_preferences(page, reading, fonts, navigation, row)
        self.sync_reading_styles()
        rotation = translated(Adw.PreferencesGroup, title=_("Page rotation"))
        reading_page.add(rotation)
        self.rotation_direction = translated_dropdown([_("Clockwise"), _("Counterclockwise")])
        self.rotation_direction.set_selected(self.library.settings["rotation_direction"] == "counterclockwise")
        row(rotation, _("Toolbar rotation direction"), self.rotation_direction)
        self.rotation_direction.connect("notify::selected", self.rotation_direction_changed)
        self.document_rotation = translated_dropdown([f"{angle}°" for angle in DOCUMENT_ROTATIONS])
        self.document_rotation.set_selected(0)
        self.document_rotation.set_sensitive(False)
        row(rotation, _("Current document angle"), self.document_rotation,
            _("Applies to PDF, DjVu, and CBZ. The angle is saved for each document."))
        self.document_rotation_handler = self.document_rotation.connect("notify::selected", self.document_rotation_changed)
        accessibility_page = translated(Adw.PreferencesPage, title=_("Accessibility"),
                                       icon_name="preferences-desktop-accessibility-symbolic")
        self.accessibility_preferences_page = accessibility_page
        window.add(accessibility_page)
        accessibility = translated(Adw.PreferencesGroup, title=_("Accessibility"))
        accessibility_page.add(accessibility)
        self.high_contrast_switch = Gtk.Switch(active=self.library.settings["high_contrast"])
        self.bold_text_switch = Gtk.Switch(active=self.library.settings["bold_text"])
        self.mouse_gestures_switch = Gtk.Switch(active=self.library.settings["mouse_gestures"])
        bind(self.mouse_gestures_switch, tooltip_text=_("Hold the right mouse button and move the mouse left or right to switch between chapters or pages."))
        row(accessibility, _("High contrast"), self.high_contrast_switch)
        row(accessibility, _("Bold text"), self.bold_text_switch)
        row(accessibility, _("Low vision mode"), button(_("Apply"), self.low_vision_preset))
        row(navigation, _("Mouse gestures"), self.mouse_gestures_switch)
        speech = translated(Adw.PreferencesGroup, title=_("Narration"))
        self.narration_page = translated(Adw.PreferencesPage, title=_("Narration"),
                                         icon_name="audio-volume-high-symbolic")
        self.narration_page.add(speech)
        window.add(self.narration_page)
        self.speech_language = translated_dropdown(
            [_("Detect from chapter text"), *(name for _code, name in SPEECH_LANGUAGE_CHOICES)])
        self.speech_language.set_selected(SPEECH_LANGUAGE_CODES.index(self.library.settings.get("speech_language", "auto")))
        self.speech_rate = Gtk.SpinButton.new_with_range(44, 250, 10)
        self.speech_rate.set_value(self.library.settings.get("speech_rate", 180) / 1.8)
        row(speech, _("Language"), self.speech_language)
        row(speech, _("Speed, %"), self.speech_rate)
        self.build_voice_preferences(speech, row, compact)
        self.interface_language_selector.connect("notify::selected", self.interface_language_changed)
        self.theme_selector.connect("notify::selected", self.style_changed)
        self.font_selector.connect("notify::selected", self.style_changed)
        self.brightness.connect("value-changed", self.style_changed)
        self.page_contrast.connect("value-changed", self.style_changed)
        self.reader_width.connect("value-changed", self.style_changed)
        self.speech_language.connect("notify::selected", self.speech_options_changed)
        self.speech_rate.connect("value-changed", self.queue_speech_rate_change)
        self.high_contrast_switch.connect("notify::active", self.accessibility_changed)
        self.bold_text_switch.connect("notify::active", self.accessibility_changed)
        self.mouse_gestures_switch.connect("notify::active", self.accessibility_changed)
        self.line_spacing.connect("value-changed", self.accessibility_changed)
        self.reopen_last_book_switch.connect("notify::active", self.reading_preferences_changed)
        self.windowed_hide_switch.connect("notify::active", self.reading_preferences_changed)
        self.pin_header_switch.connect("notify::active", self.reading_preferences_changed)
        self.pin_footer_switch.connect("notify::active", self.reading_preferences_changed)
        self.build_shortcut_preferences(window)
        self._wrap_preference_tabs(window)
        self._move_preference_tabs_to_top(window)
        window.add_breakpoint(compact)
        return window

    @staticmethod
    def _wrap_preference_tabs(window):
        # Adwaita owns both switchers (header and compact bottom bar). Keep
        # their native navigation, but let localized titles occupy two lines
        # rather than telling the reader only the first half of a tab's name.
        def visit(widget, in_switcher=False):
            if isinstance(widget, Adw.ViewSwitcher):
                # Icons above titles leave more horizontal space for the text,
                # including on systems with window controls on both sides.
                widget.set_policy(Adw.ViewSwitcherPolicy.NARROW)
                in_switcher = True
            if in_switcher and isinstance(widget, Gtk.Label):
                widget.set_ellipsize(Pango.EllipsizeMode.NONE)
                widget.set_wrap(True)
                widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                widget.set_justify(Gtk.Justification.CENTER)
            child = widget.get_first_child()
            while child is not None:
                visit(child, in_switcher)
                child = child.get_next_sibling()

        visit(window)

    @staticmethod
    def _move_preference_tabs_to_top(window):
        # Adwaita switches between its header and compact switcher according
        # to available width. Relocate the compact bar, retaining its native
        # stack binding, breakpoint behavior and search/focus handling.
        def visit(widget):
            if isinstance(widget, Adw.ViewSwitcherBar):
                parent = widget.get_parent()
                ancestor = parent
                while ancestor is not None and not isinstance(ancestor, Adw.ToolbarView):
                    ancestor = ancestor.get_parent()
                if ancestor is not None:
                    ancestor.remove(widget)
                    ancestor.add_top_bar(widget)
                elif isinstance(parent, Gtk.Box):
                    parent.reorder_child_after(widget, None)
                return True
            child = widget.get_first_child()
            while child is not None:
                if visit(child):
                    return True
                child = child.get_next_sibling()
            return False

        visit(window)

    @staticmethod
    def _fit_preference_dropdown(widget, *, full_label=False):
        # A long imported voice name must not determine the width of its row.
        widget.set_list_factory(widget.get_factory())
        factory = Gtk.SignalListItemFactory()

        def setup(_factory, item):
            child = (Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, width_chars=21)
                     if full_label else Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=24))
            item.set_child(child)

        factory.connect("setup", setup)

        def bind_item(_factory, item):
            child, value = item.get_child(), item.get_item().get_string()
            child.set_label(value)
            child.set_tooltip_text(value)
            child.set_xalign(1 if child.get_direction() == Gtk.TextDirection.RTL else 0)

        factory.connect("bind", bind_item)
        widget.set_factory(factory)

    def reading_preferences_changed(self, *_args):
        if not self._syncing_preferences:
            self.save_settings({"reopen_last_book": self.reopen_last_book_switch.get_active(),
                                "auto_hide_windowed": self.windowed_hide_switch.get_active(),
                                "auto_hide_header": not self.pin_header_switch.get_active(),
                                "auto_hide_footer": not self.pin_footer_switch.get_active()})
            self.sync_immersive()

    def accessibility_changed(self, *_args):
        if self._syncing_preferences:
            return
        offset = self.current_offset() if self.book else None
        if not self.save_settings({
            "high_contrast": self.high_contrast_switch.get_active(),
            "bold_text": self.bold_text_switch.get_active(),
            "line_spacing": self.line_spacing.get_value(),
            "mouse_gestures": self.mouse_gestures_switch.get_active(),
        }):
            return
        self.sync_reading_styles()
        if not self.library.settings["mouse_gestures"]:
            self.cancel_mouse_gesture()
        self.refresh_reader_style()
        self.sync_immersive()
        if offset is not None:
            self.restore_position(offset)

    def low_vision_preset(self, _button=None):
        offset = self.current_offset() if self.book else None
        if not self.save_settings({"font_size": 32, "font_family": "notosans", "reader_width": 1000,
                                   "high_contrast": True, "bold_text": True, "line_spacing": 1.5}):
            return
        self._syncing_preferences = True
        try:
            self.font_size.set_value(32)
            self.font_selector.set_selected(self.font_keys.index("notosans"))
            self.reader_width.set_value(1000)
            self.high_contrast_switch.set_active(True)
            self.bold_text_switch.set_active(True)
            self.line_spacing.set_value(1.5)
        finally:
            self._syncing_preferences = False
        self.sync_reading_styles()
        self.refresh_reader_style()
        self.sync_immersive()
        if self.is_paged():
            self.document_zoom.set_value(max(150, self.document_zoom.get_value()))
        if offset is not None:
            self.restore_position(offset)

    def interface_language_changed(self, *_args):
        if self._syncing_preferences:
            return
        selected = INTERFACE_LANGUAGE_CODES[self.interface_language_selector.get_selected()]
        if self.save_settings({"interface_language": selected}):
            self.apply_interface_language(selected)

    def apply_interface_language(self, choice):
        """Translate the current UI without rebuilding the reader or its state."""
        offset = self.current_offset() if self.book else None
        selectors = (
            self.interface_language_selector, self.page_layout_selector,
            self.all_styles, self.book_styles,
            self.turn_animation_selector, self.texture_picker, self.paragraph_gap, self.theme_selector,
            self.font_selector, self.rotation_direction, self.document_rotation,
            self.speech_language, self.catalog_selector, self.catalog_search_scope,
            self.library_filter, self.library_sort,
            self.shortcut_mode_selector,
            self.speech_voice,
        )
        if self.manual_language_selector is not None:
            selectors += (self.manual_language_selector,)
        selected = [(widget, widget.get_selected()) for widget in selectors]
        syncing, switching, restoring = self._syncing_preferences, self._chapter_switch, self._restoring
        self._syncing_preferences = self._chapter_switch = self._restoring = True
        try:
            self._resolved_interface_language = configure_language(choice)
            rtl = is_rtl_language(self._resolved_interface_language)
            direction = Gtk.TextDirection.RTL if rtl else Gtk.TextDirection.LTR
            Gtk.Widget.set_default_direction(direction)
            self.set_direction(direction)
            self.preferences_window.set_direction(direction)
            # Already-open application dialogs follow the new direction too.
            windows = Gtk.Window.get_toplevels()
            for index in range(windows.get_n_items()):
                window = windows.get_item(index)
                parent = window
                while parent is not None and parent is not self:
                    parent = parent.get_transient_for()
                if parent is self:
                    window.set_direction(direction)
            _translations.refresh(rtl=rtl)
            self.sync_reading_styles()
            if self.book:
                self.set_book_direction(document_is_rtl(self.book))
                self.rebuild_outline()
            self.refresh_task_translations()
            for widget, index in selected:
                widget.set_selected(index)
        finally:
            self._syncing_preferences, self._chapter_switch, self._restoring = syncing, switching, restoring
        # The UI's new labels can change its allocation. Restore the same book
        # character/page fraction without touching text, search marks or audio.
        self.refresh_library()
        self.refresh_bookmarks()
        self.refresh_manual_content()
        self.shortcut_bindings_changed()
        self.refresh_voice_choices()
        if offset is not None and (not self.is_paged() or self._document_ready):
            self.restore_position(offset)

    def apply_style(self):
        self.apply_interface_scheme()
        self.refresh_reader_style()

    def apply_interface_scheme(self):
        scheme = {
            "system": Adw.ColorScheme.DEFAULT,
            "light": Adw.ColorScheme.FORCE_LIGHT,
            "dark": Adw.ColorScheme.FORCE_DARK,
        }.get(theme_settings(self.library.settings)["interface_theme"], Adw.ColorScheme.DEFAULT)
        if (scheme == Adw.ColorScheme.DEFAULT and self.desktop_appearance is not None
                and self.desktop_appearance.dark and not self.style_manager.get_system_supports_color_schemes()):
            scheme = Adw.ColorScheme.PREFER_DARK
        self.style_manager.set_color_scheme(scheme)

    def desktop_style_changed(self, _dark):
        if self._closing:
            return
        self.apply_interface_scheme()
        self.refresh_reader_style()

    def refresh_reader_style(self, *_args):
        if self._closing:
            return
        theme = self._resolved_reader_theme()
        high_contrast = self.library.settings["high_contrast"]
        self.page_contrast.set_sensitive(not high_contrast)
        settings = theme_settings(typography(self.library.settings, self.record, fixed=self.is_paged()))
        background, foreground, surrounding = reading_palette(
            theme, settings["brightness"], high_contrast, settings["reader_page_color"], settings["reader_surround_color"],
            contrast=settings["page_contrast"],
        )
        self.style_quotes(background, foreground)
        self._turn_paper = background
        paper = Gdk.RGBA()
        paper.parse(background)
        for column in (self.text_view, *(view for _scroll, view in self.extra_text_columns)):
            column.paper_colour = paper
        user_theme = self.library.settings["theme"]
        self.sync_background_controls(reader_theme(user_theme, self.desktop_appearance.dark
                                                   if self.desktop_appearance else self.style_manager.get_dark()))
        notice_text = contrasting_text(surrounding)
        size = max(FONT_SIZE_MIN, min(FONT_SIZE_MAX, int(self.library.settings.get("font_size", 20))))
        family = font_css(settings["font_family"])
        weight = 700 if self.library.settings["bold_text"] else 400
        # A scheme change can notify synchronously from apply_style(). Avoid
        # reparsing CSS and relaying out every paragraph twice for one action.
        native_contrast = self.style_manager.get_high_contrast()
        interface_dark = self.style_manager.get_dark()
        contrast_mode = high_contrast or native_contrast
        self.texture_picker.set_sensitive(not contrast_mode)
        self.background_controls["reader_heading_color"][0].set_sensitive(not contrast_mode)
        accent_css = ""
        if not (native_contrast or high_contrast):
            # The GTK4 Ceratopsian Dark theme uses this colour for progress and selection.
            accent = "#557585"
            accent_text = "#8eacbc" if interface_dark else accent
            accent_css = (
                f"@define-color accent_bg_color {accent};\n"
                f"@define-color accent_fg_color {contrasting_text(accent)};\n"
                f"@define-color accent_color {accent_text};\n"
                f"scale.reader-page-scale > trough > highlight:not(:disabled) {{ background-color: {accent}; }}\n"
                f"menubutton.day-mode-icon image {{ color: {accent_text}; "
                "-gtk-icon-palette: success currentColor, warning currentColor, error currentColor; }\n"
            )
        header_height = self.library.settings["reader_header_height"]
        footer_height = self.library.settings["reader_footer_height"]
        top_button, bottom_button = self.panel_button_sizes()
        # Prefer even sizes and keep symbolic icons within the button allocation.
        top_icon, bottom_icon = (max(8, min(value - 2, 2 * round(value * 0.30)))
                                 for value in (top_button, bottom_button))
        # Keep the reading buttons scalable. In compact mode save horizontal
        # space in the side padding and the desktop window controls instead.
        window_button = min(22 if self._compact_header else 24, top_button)
        header_padding = 1 if self._compact_header else 5
        footer_padding = max(1, min(9, (footer_height - 18) // 2))
        slider_thumb = max(10, min(24, round(footer_height * 0.45)))
        slider_track = max(2, min(6, round(footer_height / 9)))
        slider_margin = (slider_track - slider_thumb) // 2
        footer_font_size = max(9, min(18, round(footer_height * 0.35)))
        header_title_size = max(9, round(header_height * 0.46))
        # Breeze's 6px thumb plus two 5px borders and -9px margins
        # otherwise gives GTK a negative minimum across the scrollbar.
        theme = os.environ.get("GTK_THEME")
        if not theme and (gtk_settings := Gtk.Settings.get_default()) is not None:
            theme = gtk_settings.get_property("gtk-theme-name")
        breeze = (theme or "").lower().startswith("breeze")
        scrollbar_css = (
            "scrollbar.vertical slider { min-width: 8px; }\n"
            "scrollbar.horizontal slider { min-height: 8px; }\n"
        ) if breeze else ""
        style_key = (breeze, background, foreground, surrounding, notice_text, size, family, weight,
                     settings["paragraph_gap"], settings["reader_heading_color"], settings["reader_texture"],
                     settings["line_spacing"], high_contrast,
                     active_style(settings, self.record)["name"], self.is_paged(),
                     settings["brightness"], native_contrast, interface_dark,
                     header_height, footer_height, top_button, bottom_button, header_padding)
        if style_key == self._reader_style_key:
            self.sync_day_night()
            return
        frame_css = (
            "window.reader-window { border: 1px solid currentColor; box-shadow: none; }\n"
            if native_contrast or high_contrast else
            "window.reader-window { border: 1px solid alpha(currentColor, 0.18); "
            "box-shadow: 0 2px 6px alpha(black, 0.12); }\n"
        )
        stylesheet = (
            frame_css + accent_css + scrollbar_css +
            ".epub-converter .epub-drop-zone { border: 1px dashed alpha(@accent_color, 0.6); "
            "border-radius: 14px; background-color: alpha(@accent_bg_color, 0.045); }\n" +
            ".epub-converter .epub-symbol { color: @accent_color; background-color: alpha(@accent_bg_color, 0.12); "
            "border-radius: 20px; padding: 16px; margin-bottom: 5px; }\n" +
            ".epub-converter .format-badge { background-color: alpha(@accent_bg_color, 0.13); color: @accent_color; "
            "font-size: 0.83em; font-weight: bold; border-radius: 7px; padding: 5px 8px; }\n" +
            ".epub-converter .epub-destination { padding: 7px 12px; }\n"
            ".epub-converter .epub-queue-row button { min-width: 24px; min-height: 24px; padding: 1px; }\n"
            ".epub-converter .epub-card { padding: 10px 12px; }\n" +
            ".epub-converter .epub-card switch { margin: 3px 0; }\n" +
            ".book-drop-area:drop(active) { outline: 2px solid @accent_color; outline-offset: -3px; "
            "background-color: alpha(@accent_bg_color, 0.09); }\n" +
            "window.reader-window.cairo-hidpi { border-radius: 0; }\n" +
            "window.reader-window.maximized, window.reader-window.fullscreen { border-width: 0; box-shadow: none; }\n" +
            # This provider belongs only to this process, including its dialogs.
            # rem follows the system font without compounding in nested menus;
            # the explicit reader-text rule below keeps book size independent.
            "window { font-size: 1.15rem; }\n"
            "popover { font-size: 1rem; }\n" +
            "button.stats-day { padding: 2px; min-width: 24px; min-height: 28px; border-radius: 9px; }\n"
            "button.stats-day.read { background-color: alpha(@accent_bg_color, 0.20); }\n"
            "button.stats-day.read:hover { background-color: alpha(@accent_bg_color, 0.35); }\n"
            "button.stats-day.today { box-shadow: inset 0 0 0 2px @accent_color; }\n"
            "button.stats-day.chosen { background-color: @accent_bg_color; color: @accent_fg_color; }\n"
            ".compact-reader-header, .reader-footer { background-color: @window_bg_color; opacity: 1; }\n"
            ".compact-reader-header { min-height: 0; padding: 0; }\n"
            f".compact-reader-header > windowhandle > box {{ padding: 0 {header_padding}px; }}\n"
            f".compact-reader-header windowcontrols > button {{ min-width: {window_button}px; "
            f"min-height: {window_button}px; padding: 0; margin: 0; }}\n"
            "button.compact-toolbar-button, menubutton.compact-toolbar-button > button { "
            "min-width: 0; min-height: 0; padding: 0; margin: 0; }\n"
            "window label, window button, window entry, popover label, popover button, "
            "tooltip, tooltip label, dialog label, messagedialog label, toast label, "
            "window label.title, window label.heading, window headerbar label, "
            "window preferencesgroup label, window viewswitcher label { font-weight: 400; }\n"
            "window.shortcuts label:not(.keycap) { min-width: 4px; margin-left: 0; margin-right: 0; }\n"
            "popover > contents, tooltip.background { margin: 6px; background-color: @popover_bg_color; "
            "color: @popover_fg_color; border-radius: 8px; }\n"
            "popover.libro-actions > contents { padding: 2px; border-radius: 12px; }\n"
            "popover.libro-actions button { padding: 4px 10px; min-height: 24px; border-radius: 7px; }\n"
            "popover.libro-actions separator { margin: 3px 4px; }\n"
            "tooltip { padding: 4px 8px; border-radius: 8px; }\n"
            "popover.auto-scroll-popover > contents { padding: 3px; border-radius: 9px; }\n"
            "spinbutton.auto-scroll-number { background: transparent; box-shadow: none; }\n"
            "spinbutton.auto-scroll-number > button { padding: 1px 5px; min-height: 22px; "
            "min-width: 22px; border: none; border-radius: 5px; -gtk-icon-size: 14px; }\n"
            "spinbutton.auto-scroll-number > text { padding: 2px 4px; min-height: 22px; }\n"
            "tooltip label { font-size: 0.94rem; }\n"
            ".reader-preferences preferencesgroup row.setting-row { min-height: 38px; }\n"
            ".reader-preferences preferencesgroup button { "
            "min-width: 18px; min-height: 22px; padding: 1px 7px; }\n"
            ".reader-preferences preferencesgroup spinbutton { "
            "min-height: 26px; padding: 0; }\n"
            ".reader-preferences preferencesgroup spinbutton > text { padding: 2px 6px; }\n"
            ".reader-preferences preferencesgroup spinbutton > button { "
            "min-width: 22px; min-height: 22px; padding: 0; }\n"
            ".reader-preferences headerbar { min-height: 31px; }\n"
            ".reader-preferences headerbar > windowhandle > box { padding: 1px 5px; }\n"
            ".reader-preferences headerbar button { min-height: 23px; padding: 0 5px; }\n"
            ".reader-preferences headerbar windowcontrols > button { min-width: 25px; padding: 0; }\n"
            ".reader-preferences headerbar entry.search { min-height: 25px; padding: 0 6px; }\n"
            ".reader-preferences viewswitcherbar viewswitcher button.toggle { padding-left: 2px; padding-right: 2px; }\n"
            ".reader-preferences headerbar viewswitcher { min-height: 25px; }\n"
            ".reader-preferences headerbar viewswitcher button.toggle > stack > box.wide { padding: 0 6px; }\n"
            ".reader-preferences headerbar viewswitcher button.toggle > stack > box.narrow { padding-top: 0; }\n"
            ".reader-preferences headerbar viewswitcher button.toggle > stack > box.narrow > label { "
            "font-size: 0.85rem; min-height: 0; padding-bottom: 0; }\n"
            ".reader-preferences headerbar viewswitcher box.narrow image { -gtk-icon-size: 12px; }\n"
            ".compact-reader-header button.compact-toolbar-button, "
            ".compact-reader-header menubutton.compact-toolbar-button > button, "
            f".compact-reader-header windowcontrols > button {{ -gtk-icon-size: {top_icon}px; }}\n"
            ".reader-footer .link-navigation { border-radius: 8px; padding: 1px 3px; "
            "background-color: alpha(@window_fg_color, 0.075); }\n"
            ".reader-footer .link-navigation button { border-radius: 6px; }\n"
            ".reader-footer button.compact-toolbar-button, "
            f".reader-footer menubutton.compact-toolbar-button > button {{ -gtk-icon-size: {bottom_icon}px; }}\n"
            ".auto-scroll-controls menubutton label { font-size: 0.84em; }\n"
            ".header-operation-count { font-size: 0.65rem; }\n"
            ".header-operation-activity > image, .header-operation-activity > spinner "
            f"{{ -gtk-icon-size: {max(8, top_icon - 4)}px; }}\n"
            f".reader-header-titles label.scalable-header-title {{ font-size: {header_title_size}px; }}\n"
            "window.libro-dialog headerbar, .libro-bar { min-height: 30px; "
            "background-color: @headerbar_bg_color; color: @headerbar_fg_color; "
            "box-shadow: inset 0 -1px alpha(currentColor, 0.1); }\n"
            "window.libro-dialog headerbar > windowhandle > box, .libro-bar > windowhandle > box { padding: 1px 5px; }\n"
            "window.libro-dialog headerbar windowcontrols > button, .libro-bar windowcontrols > button { margin: 0; padding: 0; min-height: 22px; min-width: 22px; }\n"
            "window.libro-dialog headerbar label.title, window.libro-dialog label.heading, "
            ".reader-window label.shelf-title, .reader-window .library-book label.heading { font-weight: 600; }\n"
            ".reader-window label.shelf-title { margin: 10px 6px 3px; }\n"
            ".shelf-nav button { min-height: 32px; padding: 1px 8px; border-radius: 8px; }\n"
            ".shelf-nav label.shelf-count { min-width: 16px; }\n"
            ".reader-window .library-book label.book-formats { font-weight: 600; padding: 1px 5px; "
            "border-radius: 6px; background-color: alpha(@accent_bg_color, 0.16); color: @accent_color; }\n"
            ".reader-window button.book-star { min-width: 26px; min-height: 26px; padding: 0; }\n"
            ".libro-dialog .stats-panel { padding: 12px; }\n"
            ".libro-dialog button, .libro-dialog spinbutton, .libro-dialog entry { border-radius: 8px; }\n"
            ".libro-dialog headerbar button { min-height: 22px; padding: 0 5px; }\n"
            ".libro-dialog windowcontrols > button > image "
            "{ min-width: 14px; min-height: 14px; padding: 3px; margin: 0; -gtk-icon-size: 13px; }\n"
            ".compact-reader-header windowcontrols > button > image { min-width: 14px; min-height: 14px; "
            f"padding: {min(3, (window_button - 14) // 2)}px; margin: 0; -gtk-icon-size: 13px; }}\n"
            ".libro-dialog headerbar windowcontrols > button { padding: 0; }\n"
            ".libro-dialog .dialog-action-area > button { min-width: 0; min-height: 24px; padding: 3px 8px; }\n"
            ".libro-dialog .card, .reader-window .library-book { border-radius: 12px; }\n"
            ".catalog-page .navigation-sidebar { padding: 6px; }\n"
            ".catalog-page .navigation-sidebar row { min-height: 34px; padding: 0 8px; margin: 1px 0; border-radius: 8px; }\n"
            ".catalog-page .navigation-sidebar row:selected { background-color: @accent_bg_color; color: @accent_fg_color; }\n"
            ".catalog-page label.catalog-group-title { font-weight: 700; font-size: 1.08em; }\n"
            ".shelf-nav label.shelf-count, .catalog-page label.catalog-count { background-color: alpha(currentColor, 0.09); "
            "border-radius: 12px; padding: 2px 8px; font-size: 0.86em; }\n"
            ".catalog-page button.catalog-section { border-radius: 0; padding: 11px 16px; }\n"
            ".catalog-page .catalog-section-icon { min-height: 38px; min-width: 38px; "
            "background-color: alpha(@accent_bg_color, 0.14); color: @accent_color; border-radius: 10px; }\n"
            ".catalog-page button.catalog-icon-button { min-width: 34px; min-height: 34px; padding: 0; }\n"
            ".catalog-page button.catalog-icon-button image { -gtk-icon-size: 16px; }\n"
            ".catalog-page button.catalog-star { min-width: 24px; min-height: 24px; padding: 0; }\n"
            ".catalog-page .card { padding: 10px; }\n"
            ".catalog-page .catalog-entry { padding: 0; }\n"
            ".catalog-page .catalog-actions flowboxchild { padding: 0; }\n"
            ".catalog-page .catalog-actions button { min-height: 24px; padding: 1px 8px; }\n"
            ".catalog-page .catalog-actions image { -gtk-icon-size: 16px; }\n"
            ".catalog-page .catalog-summary { font-size: 0.92em; opacity: 0.76; }\n"
            f"textview.reader-text {{ font-family: {family}; font-size: {size}px; font-weight: {weight}; color: {foreground}; background-color: {background}; }}\n"
            f"label.illustration-metadata-caption {{ font-family: {family}; font-size: {size}px; "
            f"font-style: italic; font-weight: {weight}; }}\n"
            f"textview.reader-text label.illustration-metadata-caption {{ color: {foreground}; }}\n"
            f"textview.reader-text text {{ color: {foreground}; background-color: {background}; }}\n"
            f".reader-surface {{ background-color: {surrounding}; }}\n"
            f".reader-spread > .text-paper {{ background-color: {background}; "
            f"border: 1px solid mix({background}, {foreground}, 0.58); }}\n"
            f".reader-spread .text-page-scroll {{ background-color: {background}; padding: {PAGE_PADDING}px; }}\n"
            + texture_css(settings["reader_texture"], foreground, contrast_mode) +
            ".reader-surface scrolledwindow > undershoot, .reader-surface scrolledwindow > overshoot "
            "{ background: none; box-shadow: none; border: none; opacity: 0; }\n"
            f".spread-page-number {{ padding: 2px 6px; font-size: 0.8rem; color: {foreground}; "
            f"background-color: {background}; }}\n"
            f"scale.reader-page-scale {{ padding: {footer_padding}px 8px; }}\n"
            "scale.reader-page-scale > trough, "
            f"scale.reader-page-scale > trough > highlight {{ min-height: {slider_track}px; }}\n"
            f"scale.reader-page-scale > trough > slider {{ min-width: {slider_thumb}px; "
            f"min-height: {slider_thumb}px; margin: {slider_margin}px; }}\n"
            f".reader-footer .page-position label {{ font-size: {footer_font_size}px; "
            'font-feature-settings: "tnum"; }\n'
            ".reader-footer .reader-progress-percent { font-weight: 600; }\n"
            ".document-canvas { background-color: #000000; }\n"
            f".reader-spread .document-canvas {{ background-color: {surrounding}; }}\n"
            f".reader-spread .document-canvas .document-notice {{ color: {notice_text}; }}\n"
            ".reader-spread .document-canvas picture { border: 1px solid #858585; }\n"
            ".reader-surface.document-night, .document-night .document-canvas { background-color: #111214; }\n"
            ".document-night .document-canvas .document-notice { color: #dedede; }\n"
            ".document-night .document-canvas picture { border-color: #414246; }\n"
            ".document-notice { color: #ffffff; }"
        )
        if hasattr(self.css, "load_from_string"):
            self.css.load_from_string(stylesheet)
        else:
            self.css.load_from_data(stylesheet.encode())
        self._reader_style_key = style_key
        heading_weight = Pango.Weight.HEAVY if self.library.settings["bold_text"] else Pango.Weight.BOLD
        ink = heading_ink(settings["reader_heading_color"], background, settings["brightness"], contrast_mode)
        for tag in self.heading_tags:
            if ink:
                tag.set_property("foreground", ink)
            else:
                tag.set_property("foreground-set", False)
            if tag.props.weight != heading_weight:
                tag.props.weight = heading_weight
        for picture in self.sheet_widgets:
            picture.set_opacity(1.0 if high_contrast else settings["brightness"])
        self.apply_paragraph_style(settings, self.is_paged())
        self.apply_reading_tags()
        leading = round(size * (settings["line_spacing"] - 1))
        gap, converted_gap = paragraph_pixels(settings["paragraph_gap"], size, leading)
        self._converted_text_tag.set_property("pixels-below-lines", converted_gap)
        for view in (self.text_view, self.document_text_view, *(view for _scroll, view in self.extra_text_columns)):
            view.set_pixels_inside_wrap(leading)
            view.set_pixels_below_lines(gap)
        def tint(amount):
            return "#" + "".join(
                f"{round(int(background[index:index + 2], 16) * (1 - amount) + int(foreground[index:index + 2], 16) * amount):02x}"
                for index in (1, 3, 5)
            )
        for tag, amount in ((self.search_tag, 0.3), (self.speech_tag, 0.2)):
            tag.set_property("background", tint(amount))
            tag.set_property("foreground", foreground)
        self.sync_day_night()

    def style_changed(self, *_args):
        if self._syncing_preferences:
            return
        offset = self.current_offset() if self.book else 0
        editing_palette = _args and _args[0] in (self.theme_selector, self.brightness, self.page_contrast)
        if not self.save_settings({
            "quick_theme": "user" if editing_palette else self.library.settings["quick_theme"],
            "font_size": self.font_size.get_value_as_int(),
            "theme": PAGE_THEMES[self.theme_selector.get_selected()],
            "font_family": self.font_keys[self.font_selector.get_selected()],
            "brightness": self.brightness.get_value() / 100,
            "page_contrast": round(self.page_contrast.get_value()),
            "reader_width": self.reader_width.get_value_as_int(),
        }):
            return
        if editing_palette:
            self.apply_style()
        else:
            self.refresh_reader_style()
        if self.book:
            self.restore_position(offset)

    def queue_speech_rate_change(self, *_args):
        if self._syncing_preferences:
            return
        if self._speech_rate_source:
            GLib.source_remove(self._speech_rate_source)
        self._speech_rate_source = GLib.timeout_add(250, self.flush_speech_rate_change)

    def flush_speech_rate_change(self):
        if not self._speech_rate_source:
            return GLib.SOURCE_REMOVE
        GLib.source_remove(self._speech_rate_source)
        self._speech_rate_source = 0
        rate = round(self.speech_rate.get_value() * 1.8)
        if rate != self.library.settings["speech_rate"] and self.save_settings({"speech_rate": rate}):
            self.apply_narration_options()
        return GLib.SOURCE_REMOVE

    def speech_options_changed(self, *_args):
        if self._syncing_preferences:
            return
        language = SPEECH_LANGUAGE_CODES[self.speech_language.get_selected()]
        voice_id = self.library.settings.get("speech_voice", "auto")
        if language != self.library.settings["speech_language"]:
            voice_id = "auto"
        if not self.save_settings({
            "speech_language": language,
            "speech_rate": round(self.speech_rate.get_value() * 1.8),
            "speech_voice": voice_id,
        }):
            return
        self.refresh_voice_choices()
        self.apply_narration_options()

    def apply_narration_options(self):
        self._voice_selection_serial += 1
        self.stop_voice_preview()
        if self.speech.state in {"speaking", "paused"}:
            offset = self._speech_offset if self.is_paged() else self.current_offset()
            running = self.speech.state == "speaking"
            self.speech.stop()
            self._speech_offset = offset
            if running:
                self.start_speech(offset)

    def begin_surface_scroll(self, _controller):
        self._surface_last_scroll = 0
        self._surface_edge_distance = 0.
        self._surface_turn_consumed = False

    def scroll_reader_surface(self, controller, dx, dy):
        if not self.book or not (dx or dy):
            return False
        if not self.is_paged():
            if dy:
                self.move_reading_spread(1 if dy > 0 else -1)
                return True
            return False
        now = GLib.get_monotonic_time()
        surface = controller is not None and controller.get_unit() == Gdk.ScrollUnit.SURFACE
        direction = 1 if dy > 0 else -1 if dy < 0 else 0
        if surface and direction:
            # Consecutive smooth events, including kinetic events arriving
            # while the next page renders, belong to the same gesture.
            if (now - self._surface_last_scroll > 300000
                    or direction != self._surface_direction):
                self._surface_edge_distance = 0.
                self._surface_turn_consumed = False
            self._surface_last_scroll = now
            self._surface_direction = direction
        if self._auto_scroll_tick is not None:
            self._auto_manual_until = now + 250000
        if self._restoring or self._document_render_pending:
            return bool(dy)
        if surface and self._surface_turn_consumed:
            return True
        if controller is not None and controller.get_current_event_state() & Gtk.accelerator_get_default_mod_mask():
            return False
        self.manual_scroll(keep_auto_scroll=True)
        if not dy or not self._document_ready or controller is None:
            return False
        # Interpolate wheel input in the continuous strip; touchpad motion
        # uses the actual pixel deltas. Both preserve the viewport on rebase.
        if self._strip is not None:
            self._surface_edge_distance = 0.
            return self.scroll_strip(controller, dy)
        # Classic pages use the same smooth wheel animation as the strip.
        # Touchpad motion retains native pixel deltas and edge-gesture guards.
        if not self.document_scroll_at_edge(direction):
            self._surface_edge_distance = 0.
            if controller.get_unit() == Gdk.ScrollUnit.WHEEL:
                return self.scroll_strip(controller, dy)
            self.stop_strip_scroll()
            return False
        self.stop_strip_scroll()
        if surface:
            self._surface_edge_distance += min(120., abs(dy))
            if self._surface_edge_distance < 96.:
                return True
        elif controller.get_unit() != Gdk.ScrollUnit.WHEEL:
            return False
        if now >= self._wheel_turn_after and self.turn_document_scroll_edge(direction):
            self._wheel_turn_after = now + 350000
            self._surface_turn_consumed = surface
            self._surface_edge_distance = 0.
        return True

    def manual_scroll(self, *_args, keep_auto_scroll=False):
        if not keep_auto_scroll:
            self.stop_strip_scroll()
        self._strip_resume = None
        if keep_auto_scroll and self._auto_scroll_tick is not None:
            self.reset_auto_scroll_motion()
        else:
            self.pause_auto_scroll()
        self.cancel_page_seek()
        self._speech_intent += 1
        if hasattr(self, "speech"):
            self.speech.pause()
        self._speech_offset = None
        # There is no text position to change until the first chapter has landed.
        if self._text_open_tick is not None or (self.is_paged() and not self._document_ready):
            return False
        if self.is_paged():
            self._fixed_pending_view = None
            self.document_position.user_input(self.document_geometry(), self.visible_offset())
        self.cancel_restore()
        return False

    def start_speech(self, offset=None):
        self.pause_auto_scroll()
        if not self.book or not self.record:
            self.set_status(_("Open a book first."))
            return
        self.stop_voice_preview()
        if not self.speech.available:
            # The user may have installed the optional engine since opening the app.
            self.speech.close()
            self.speech = SpeechReader(GLib.idle_add, self.speech_state, self.speech_range, self.speech_finished,
                                       voices=self.voice_manager)
        text = self.book.chapters[self.chapter_index].text
        if self.is_paged() and not self._document_ready:
            self.set_status(_("Try loading the page again.") if self.document_retry.get_visible() else _("Wait for the page to load."))
            return
        if self.is_paged() and not text.strip():
            self.set_status(_("Drag to select a page region for a quote or OCR."))
            return
        position = (0 if self.is_paged() else self.current_offset()) if offset is None else offset
        if position >= len(text):
            position = 0
        self._speech_offset = position
        self._speech_book = (self.record["id"], self.chapter_index)
        self._speech_completion_intent = self._speech_intent
        self.speech.start(text, position, self.library.settings["speech_language"], self.library.settings["speech_rate"],
                          voice_id=self.library.settings.get("speech_voice", "auto"))

    def toggle_speech(self, _button=None):
        self.stop_voice_preview()
        if self.speech.state == "speaking":
            self._speech_intent += 1
            self.speech.pause()
        elif self.speech.state == "paused" and self._speech_offset is not None:
            self._speech_completion_intent = self._speech_intent
            self.speech.resume()
        else:
            self.start_speech(self._speech_offset)

    def stop_speech(self, _button=None):
        self._speech_intent += 1
        self.save_progress()
        self.speech.stop()
        self._speech_offset = None
        self.buffer.remove_tag(self.speech_tag, self.buffer.get_start_iter(), self.buffer.get_end_iter())

    def speech_state(self, state, message):
        if self._closing:
            return
        speech_label = (_("Pause") if state == "speaking" else _("Resume")
                        if state == "paused" and self._speech_offset is not None else _("Read aloud"))
        button_content(self.speech_play, speech_label, compact=True)
        bind(self.speech_play, tooltip_text=speech_label)
        accessible_label(self.speech_play, speech_label)
        self.update_accessibility_state()
        if self._speech_setup_toast is not None and (
                state in {"idle", "speaking"} or (message and state in {"error", "unavailable"})):
            old_toast = self._speech_setup_toast
            self._speech_setup_toast = None
            if self._status_toast is old_toast:
                self._status_toast = None
            old_toast.dismiss()
        if message and state in {"error", "unavailable"}:
            # Keep setup guidance actionable until dismissed; repeated attempts
            # must not attach several callbacks to the same status toast.
            self.set_status(message)
            toast = self._status_toast
            if toast is not None:
                self._speech_setup_toast = toast
                bind(toast, button_label=_("Piper installation") if state == "unavailable" else _("Piper voices"))
                toast.set_timeout(0)
                toast.connect("button-clicked", self.show_manual if state == "unavailable" else self.show_voice_settings)

                def dismissed(item):
                    if self._speech_setup_toast is item:
                        self._speech_setup_toast = None

                toast.connect("dismissed", dismissed)

    def speech_range(self, start, end):
        if self._closing or not self.record or getattr(self, "_speech_book", None) != (self.record["id"], self.chapter_index):
            return
        if not self.is_paged():
            self.cancel_restore()
        self._speech_offset = start
        if self.sleep_due():
            return
        if self.stack.get_visible_child_name() != "reader":
            self.save_progress()
            return
        begin = self.reader_iter_at_offset(start, after_images=True)
        finish = self.reader_iter_at_offset(end)
        self.buffer.remove_tag(self.speech_tag, self.buffer.get_start_iter(), self.buffer.get_end_iter())
        self.buffer.apply_tag(self.speech_tag, begin, finish)
        self.buffer.place_cursor(begin)
        text_view = self.document_text_view if self.is_paged() else self.text_view
        if not self.is_paged() or text_view.get_mapped():
            text_view.scroll_to_mark(self.buffer.get_insert(), 0.1, True, 0, 0.2)
        self.update_progress_label(self.current_offset())
        self.save_progress()

    def speech_finished(self):
        if self._closing or not self.book or not self.record or getattr(self, "_speech_book", None) != (self.record["id"], self.chapter_index):
            return
        if self._speech_completion_intent != self._speech_intent:
            # A completed worker may already have queued this callback when
            # the reader manually scrolls or pauses. Do not overwrite that
            # position or start another chapter after the user's action.
            return
        self._speech_offset = len(self.book.chapters[self.chapter_index].text)
        self.save_progress()
        self.update_progress_label(self.current_offset())
        if self.stack.get_visible_child_name() != "reader":
            return
        if self.sleep_due(end=True):
            return
        if self.chapter_index + 1 < len(self.book.chapters):
            self.display_chapter(self.chapter_index + 1, autoplay=True)
        else:
            self.set_status(_("Finished reading the book aloud."))

    def safe_save(self):
        try:
            self.library.save()
        except (OSError, ValueError) as error:
            self.show_error(_("Could not save the library"), error)

    def save_settings(self, changes):
        try:
            self.library.update_settings(changes)
        except (OSError, ValueError) as error:
            # A pre-publication error rolls settings back; a directory-sync
            # failure after publication keeps the committed values. Reflect
            # the actual library state without recursively saving widgets.
            self._syncing_preferences = True
            try:
                settings = self.library.settings
                self.interface_language_selector.set_selected(INTERFACE_LANGUAGE_CODES.index(settings["interface_language"]))
                self.font_size.set_value(settings["font_size"])
                self.theme_selector.set_selected(PAGE_THEMES.index(settings["theme"]))
                self.rotation_direction.set_selected(settings["rotation_direction"] == "counterclockwise")
                self.font_selector.set_selected(self.font_keys.index(settings["font_family"]))
                self.brightness.set_value(settings["brightness"] * 100)
                self.page_contrast.set_value(settings["page_contrast"])
                self.reader_width.set_value(settings["reader_width"])
                self.speech_language.set_selected(SPEECH_LANGUAGE_CODES.index(settings["speech_language"]))
                self.speech_rate.set_value(settings["speech_rate"] / 1.8)
                self.refresh_voice_choices()
                self.high_contrast_switch.set_active(settings["high_contrast"])
                self.bold_text_switch.set_active(settings["bold_text"])
                self.line_spacing.set_value(settings["line_spacing"])
                self.mouse_gestures_switch.set_active(settings["mouse_gestures"])
                self.reopen_last_book_switch.set_active(settings["reopen_last_book"])
                self.windowed_hide_switch.set_active(settings["auto_hide_windowed"])
                self.pin_header_switch.set_active(not settings["auto_hide_header"])
                self.pin_footer_switch.set_active(not settings["auto_hide_footer"])
                self.close_to_tray_switch.set_active(self.library.settings["close_to_tray"])
                self.sync_reader_preference_controls()
            finally:
                self._syncing_preferences = False
            self.show_error(_("Could not save the library"), error)
            return all(self.library.settings.get(key) == value for key, value in changes.items())
        return True

    def clear_open_book(self):
        self.meter.pause()
        self.flush_statistics()
        self.cancel_sleep_timer()
        self.cancel_pending_text_open()
        self.clear_strip()
        self._fixed_link_document = None
        self.record = self.book = self.page_document = None
        self.has_notes = False
        self._legacy_continuous_record = None
        self.set_book_direction(False)
        self.reset_link_history()
        self.chapter_index = 0
        self._reader_visible_anchor = None
        self._reading_progress_index = ReadingProgressIndex()
        self.cancel_page_seek()
        self.cancel_restore()
        self.stop_speech()
        self.cancel_page_prefetch()
        self._frames = Frames()
        self._document_serial += 1
        self._document_ready = self._document_render_pending = False
        if self._document_future is not None:
            self.cancel_task(self._document_future)
            self._document_future = None
        if self.reader_scroll.get_child() is not self.text_view:
            self.reader_scroll.set_child(self.text_view)
        self.clear_document_spread()
        self.sync_reading_styles()
        self.refresh_reader_style()
        self.apply_reader_layout()
        self.document_retry.set_visible(False)
        self.document_toolbar.set_visible(False)
        self.sync_document_night()
        self.document_text_expander.set_visible(False)
        self.set_reader_text("")
        self.reset_book_search()
        self.rebuild_outline()
        self.close_bookmark_dialogs()
        self.refresh_bookmarks()
        self.reader_title.set_attributes(None)
        bind(self.reader_title, label=_("Open a book from the library."), tooltip_text=None)
        bind(self.reading_progress, label="", tooltip_text=None)
        accessible_label(self.reading_progress, "")
        self.set_title(APP_NAME)
        self.update_header()

    def show_book(self, record, book, quote=None):
        self.document_area_selection.set_active(False)
        self.sleep_position = None
        self.meter.pause()
        self.cancel_sleep_timer()
        self.pause_auto_scroll()
        self.cancel_page_seek()
        self.cancel_mouse_gesture()
        self.reading_context_popover.popdown()
        document = book.page_document.with_path(record["path"]) if book.page_document is not None else None
        self.save_progress()
        waiting_for_text_frame = self._text_open_tick is not None
        self.cancel_pending_text_open()
        self.speech.stop()
        self._speech_offset = None
        self.cancel_restore()
        self.cancel_page_prefetch()
        self._frames = Frames()
        self._document_serial += 1
        if self._document_future is not None:
            self.cancel_task(self._document_future)
        self._document_ready = False
        was_paged = self.is_paged()
        self._scroll_progress_pending = False
        self.record, self.book = record, book
        self.has_notes = document is None and any(c.footnotes for c in book.chapters)
        self.speech_frame.set_visible(False)
        # Older books without an explicit strip preference used a viewport
        # scroll-range fraction. Convert their saved position exactly once
        # when accepting the new default, rather than jumping into the page.
        self._legacy_continuous_record = (record if document is not None and not quote
            and book.linked_position is None
            and record.get("offset", 0) > 0 and "document_continuous" not in record
            and record.get("format", "").casefold() in {"pdf", "djvu", "cbz"} else None)
        self._legacy_continuous_offset = int(record.get("offset", 0))
        self.set_book_direction(document_is_rtl(book))
        self.reset_link_history(book, record)
        self._reading_progress_index = ReadingProgressIndex.from_book(book)
        try:
            self.library.mark_opened(record["id"], self._reading_progress_index.reference_pages[-1])
        except (OSError, ValueError) as error:
            self.show_error(_("Could not save the library"), error)
        self.clear_strip()
        self._fixed_link_document = None
        self.page_document = document
        self.load_scan_view(record)
        self.sync_document_night()
        self._reader_visible_anchor = None
        self.sync_document_fit()
        self.reset_book_search()
        self.document_toolbar.set_visible(self.is_paged())
        self.document_text_expander.set_visible(self.is_paged())
        self.document_text_expander.set_expanded(False)
        self.font_size.set_sensitive(not self.is_paged())
        self.update_accessibility_state()
        bind(self.reader_search, placeholder_text=_("Search the whole book"))
        # Reparent only after freezing progress notifications from the old viewport.
        self._restoring = True
        if was_paged != self.is_paged():
            self.reader_scroll.set_child(self.document_canvas if self.is_paged() else self.text_view)
        self.sync_reading_styles()
        self.refresh_reader_style()
        self.apply_reader_layout()
        # Managed filenames are hashes; keep the metadata from the original import.
        title = record["title"]
        author = record["author"]
        if len(book.chapters) == 1 and book.chapters[0].title == Path(record["path"]).stem:
            book.chapters[0].title = title
        caption = f"{title} · {author}" if author else title
        attributes = Pango.AttrList()
        if author:
            title_bytes = len(title.encode("utf-8"))
            for attribute in (Pango.attr_weight_new(Pango.Weight.NORMAL),
                              Pango.attr_foreground_alpha_new(0xC000)):
                attribute.start_index = title_bytes
                attributes.insert(attribute)
        self.reader_title.set_attributes(attributes)
        bind(self.reader_title, label=caption, tooltip_text=caption)
        self.set_title(f"{title} — {APP_NAME}")
        self._chapter_switch = True
        self.rebuild_outline()
        self._chapter_switch = False
        self._internal_navigation = True
        self.stack.set_visible_child_name("reader")
        self._internal_navigation = False
        chapter, offset = int(record.get("chapter", 0)), int(record.get("offset", 0))
        if book.linked_position is not None:
            chapter, offset = book.linked_position
            book.linked_position = None
        if quote:
            chapter, offset = quote["chapter"], quote["start"]
        anchor = min(max(0, chapter), len(book.chapters) - 1)
        if self.is_paged():
            chapter = anchor // self.reading_spread_size() * self.reading_spread_size()
            if quote:
                return self.jump_quote(quote, save=False)
        def show_contents():
            self.display_chapter(chapter, offset, save=False, layout_anchor=anchor,
                                 scan_half=record.get("document_scan_half") if self.is_paged() else None)
            self.refresh_bookmarks()
            self.update_header()
            self.focus_reading_surface()
            if not self.is_paged():
                self.set_status(_("Book opened. Your reading position is saved automatically."))

        if (was_paged or waiting_for_text_frame) and not self.is_paged():
            # GtkScrolledWindow has just replaced its raster viewport with
            # GtkTextView. Let the empty text viewport receive an allocation
            # before inserting the chapter; an unresolved bottom during its
            # first snapshot makes GTK walk to the end of a long buffer.
            self.chapter_index = self._layout_page_anchor = anchor
            self._pending_offset = max(0, min(offset, len(book.chapters[anchor].text)))
            self.set_reader_text("")
            allocated = False

            def show_after_allocation(view, _clock):
                nonlocal allocated
                if self._closing or self.book is not book:
                    self._text_open_tick = None
                    return GLib.SOURCE_REMOVE
                if not view.get_mapped() or min(view.get_width(), view.get_height()) <= 0:
                    return GLib.SOURCE_CONTINUE
                if not allocated:
                    allocated = True
                    return GLib.SOURCE_CONTINUE
                self._text_open_tick = None
                show_contents()
                return GLib.SOURCE_REMOVE

            # Content installation is independent of scroll restoration.
            self._text_open_tick = self.text_view.add_tick_callback(show_after_allocation)
        else:
            show_contents()

    def cancel_pending_text_open(self):
        if self._text_open_tick is not None:
            self.text_view.remove_tick_callback(self._text_open_tick)
            self._text_open_tick = None

    def reader_iter_at_offset(self, offset, *, after_images=False):
        """Translate stable book positions to the buffer's image-anchor positions."""
        if offset == 0 and not after_images:
            return self.buffer.get_start_iter()
        position = self._reader_prefix_length + self._reader_image_offsets.to_buffer(offset, after_images=after_images)
        iterator = self.buffer.get_iter_at_offset(position)
        # A page starting after a discretionary hyphen must not return to
        # the previous line when its canonical offset is restored.
        if self._soft_breaks and not after_images and iterator.get_char() == "\u00ad":
            if self.reader_text_offset(self.buffer.get_iter_at_offset(position + 1)) == offset:
                iterator.forward_char()
        return iterator

    def reader_text_offset(self, iterator):
        """Keep image anchors out of bookmarks, search, speech and page numbers."""
        return self._reader_image_offsets.to_text(iterator.get_offset() - self._reader_prefix_length)

    def sync_prose_separators(self, chapter):
        # Keep offsets stable for notes, selection and speech. Do not remove
        # the separate stanza tags when automatic spacing is restored.
        tag = self._prose_separator_tag
        self.buffer.remove_tag(tag, *self.buffer.get_bounds())
        settings = typography(self.library.settings, getattr(self, "record", None))
        if self.book.compact_paragraphs or settings["paragraph_gap"] >= 0:
            for pos in compact_separators(chapter):
                self.buffer.apply_tag(tag, self.reader_iter_at_offset(pos, after_images=True),
                                      self.reader_iter_at_offset(pos + 1))

    def apply_reading_tags(self):
        settings = self.library.settings
        rules = {} if self.is_paged() else style_rules(active_style(settings, self.record))
        style_tags(self.heading_tags, self.literary_tags["quote"], rules,
                   bool(self.book and self.book.compact_paragraphs), settings["font_size"])

    def set_reader_text(self, text, chapter=None):
        """Map presentation-only line breaks back to immutable book coordinates."""
        self.clear_chapter_illustrations()
        language = self.book.language[:64].strip().replace("_", "-") if self.book else ""
        self._soft_breaks = (discretionary_breaks(chapter, language)
                             if chapter and self.library.settings["text_hyphenation"] else ())
        self._reader_image_offsets = TextImageOffsets(len(text), (), ((x, 1) for x in self._soft_breaks))
        prefix = chapter.display_title + "\n" if chapter and chapter.display_title else ""
        self._reader_prefix_length = len(prefix)
        self.apply_reading_tags()
        text = prefix + with_discretionary_breaks(text, self._soft_breaks)
        self.buffer.set_text(text)
        if re.fullmatch(r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*", language):
            self.reader_hyphens_tag.set_property("language", language)
        else:
            self.reader_hyphens_tag.set_property("language-set", False)
        self.buffer.apply_tag(self.reader_hyphens_tag, self.buffer.get_start_iter(), self.buffer.get_end_iter())
        for start, end, direction in paragraph_runs(text):
            self.buffer.apply_tag(
                self._reader_direction_tags[direction],
                self.buffer.get_iter_at_offset(start),
                self.buffer.get_iter_at_offset(end),
            )

        headings = []
        if prefix:
            headings.append((0, len(prefix) - 1))
            self.buffer.apply_tag(self.heading_tags[min(5, max(0, chapter.level))],
                                  self.buffer.get_start_iter(), self.buffer.get_iter_at_offset(len(prefix) - 1))
        if chapter:
            if self.book and self.book.compact_paragraphs:
                # Leave paragraph boundaries in the buffer for navigation,
                # selection, speech and bookmarks. Hide only the extra line.
                self.buffer.apply_tag(self._converted_text_tag, self.buffer.get_start_iter(),
                                      self.buffer.get_end_iter())
            if self.book:
                self.sync_prose_separators(chapter)
            for start, end, kind in chapter.literary_blocks:
                self.buffer.apply_tag(self.literary_tags[kind],
                                      self.reader_iter_at_offset(start, after_images=True),
                                      self.reader_iter_at_offset(end))
                if kind == "stanza":
                    # FB2's canonical plain text has paragraph separators between
                    # verse lines. Hide the extra separator only inside a stanza,
                    # so bookmarks, links, search and saved offsets still agree.
                    for gap in re.finditer(r"\n\n", chapter.text[start:end]):
                        offset = start + gap.start() + 1
                        self.buffer.apply_tag(self._verse_separator_tag,
                                              self.reader_iter_at_offset(offset, after_images=True),
                                              self.reader_iter_at_offset(offset + 1))
            for start, end, level in chapter.headings:
                headings.append((len(prefix) + self._reader_image_offsets.to_buffer(start),
                                 len(prefix) + self._reader_image_offsets.to_buffer(end)))
                self.buffer.apply_tag(self.heading_tags[level - 1],
                                      self.reader_iter_at_offset(start, after_images=True),
                                      self.reader_iter_at_offset(end))
        for start, end in heading_keep_ranges(text, headings):
            self.buffer.apply_tag(self.heading_keep_tag,
                                  self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end))

    def display_chapter(self, index, offset=0, save=True, autoplay=False, *, layout_anchor=None, auto_scroll=False, document_link_view=None, scan_half=None):
        if self.note_popup is not None:
            self.note_popup.popdown()
        self.close_fixed_link_preview()
        if auto_scroll and self._auto_scroll_tick is not None:
            self.reset_auto_scroll_motion()
        else:
            self.pause_auto_scroll()
        if self.book is None:
            return
        self.cancel_page_seek()
        self.cancel_mouse_gesture()
        pending_match = self._book_search_pending
        if pending_match is not None and pending_match[1].chapter != index:
            self._book_search_pending = None
        if save:
            self.save_progress()
        self.cancel_pending_text_open()
        if not autoplay:
            self._speech_intent += 1
        self.speech.stop()
        self._speech_offset = None
        self.chapter_index = max(0, min(index, len(self.book.chapters) - 1))
        self._layout_page_anchor = self.chapter_index if layout_anchor is None else layout_anchor
        self.set_scan_destination(self._layout_page_anchor, scan_half, document_link_view)
        self._fixed_pending_view = document_link_view
        self._reader_visible_anchor = None
        self._chapter_switch = True
        self.select_outline_position(self.chapter_index, offset)
        self._chapter_switch = False
        chapter = self.book.chapters[self.chapter_index]
        if self.is_paged():
            self.render_document_page(offset, autoplay=autoplay)
            self.refresh_bookmarks()
            self.update_page_number()
            return
        self._restoring = True
        self.set_reader_text(chapter.text, chapter)
        self.set_chapter_illustrations(chapter.images, chapter.text, chapter.display_inserts)
        for start, end in chapter.code_ranges:
            self.buffer.apply_tag(self.code_tag, self.reader_iter_at_offset(start, after_images=True),
                                  self.reader_iter_at_offset(end))
        for note in (*chapter.footnotes, *chapter.links):
            self.buffer.apply_tag(self.footnote_tag, self.reader_iter_at_offset(note.start, after_images=True),
                                  self.reader_iter_at_offset(note.end))
        offset = max(0, min(offset, len(chapter.text)))
        self.paint_quotes()
        self.restore_position(offset)
        self.update_page_number()
        self.refresh_bookmarks()
        if autoplay:
            self.start_speech(0)

    def update_link_buttons(self):
        hidden = self.library.settings["hidden_reader_elements"]
        self.history_button.set_visible(bool(self.link_past or self.link_future) and "history" not in hidden)
        for key, control, history in (("link_back", self.link_back, self.link_past),
                                      ("link_forward", self.link_forward, self.link_future)):
            control.set_visible(bool(self.link_past or self.link_future) and key not in hidden)
            control.set_sensitive(bool(history))
        for key, control in zip(("note_previous", "notes", "note_next"), self.note_controls):
            control.set_visible(self.has_notes and key not in hidden)
        self.link_navigation.set_visible(any(c.get_visible() for c in self.link_controls))

    def jump_to_link(self, chapter, offset, horizontal=0, scan_half=None, view_state=None, *, forward=None, source_page=None, point=None):
        self.meter.pause()
        origin = self.history_position()
        if forward is None:
            self.remember_jump(chapter, offset, force=point is not None)
        self.start_page_transition(1 if (chapter, offset) > origin[:2] else -1)
        if self.is_paged():
            if view_state is not None:
                zoom, original = view_state
                if self.save_scan_zoom(zoom):
                    with self.document_zoom.handler_block(self.document_zoom_handler):
                        self.document_zoom.set_value(zoom)
                self._scan_original = original
                with self.scan_original_button.handler_block(self._scan_original_handler):
                    self.scan_original_button.set_active(original)
            size = self.reading_spread_size()
            self.display_chapter(chapter // size * size, offset, layout_anchor=chapter,
                                 document_link_view=(horizontal, point), scan_half=scan_half)
        elif chapter == self.chapter_index:
            self.manual_scroll()
            self.restore_position(offset)
        else:
            self.display_chapter(chapter, offset)
        self.focus_reading_surface()
        self.queue_progress_save()

    def link_at(self, offset):
        return next((link for link in self.book.chapters[self.chapter_index].links
                     if link.start <= offset < link.end), None)

    def clean_selection(self, bounds):
        value = self.buffer.get_text(*bounds, False)
        if not self._soft_breaks:
            return value
        # Preserve author-supplied soft hyphens in the original passage.
        start, end = (max(0, self.reader_text_offset(it)) for it in bounds)
        original = self.book.chapters[self.chapter_index].text[start:end]
        return original if "\u00ad" in original else value.replace("\u00ad", "")

    def copy_clean_selection(self, view):
        if self._soft_breaks and self.buffer.get_has_selection():
            view.stop_emission_by_name("copy-clipboard")
            self.copy_reader_text()

    def install_link_handlers(self, view):
        self.watch_quotes(view)
        view.connect("copy-clipboard", self.copy_clean_selection)
        click = Gtk.GestureClick(button=1)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self.link_pressed)
        click.connect("released", self.footnote_clicked)
        view.add_controller(click)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.footnote_key_pressed)
        view.add_controller(keys)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self.link_hover)
        motion.connect("leave", lambda controller: self.link_hover(controller, None, None))
        view.add_controller(motion)

    def link_hover(self, controller, x, y):
        view = controller.get_widget()
        iterator = self.link_iterator(view, x, y) if x is not None else None
        tip = None
        if iterator is not None:
            link = self.link_at(self.reader_text_offset(iterator))
            if link and link.show_contents:
                tip = str(_("Contents"))
            else:
                tip = (link.url or self.book.chapters[link.chapter].title) if link else str(_("Footnote"))
        if tip != view.get_tooltip_text():
            view.set_cursor_from_name("pointer" if tip else "text")
            view.set_tooltip_text(tip)

    def show_footnote_at(self, iterator, view=None):
        if self.book is None or self.is_paged() or not iterator.has_tag(self.footnote_tag):
            return False
        offset = self.reader_text_offset(iterator)
        note = next((note for note in self.book.chapters[self.chapter_index].footnotes
                     if note.start <= offset < note.end), None)
        if note is None:
            link = self.link_at(offset)
            if link is None or self._restoring:
                return False
            if link.show_contents:
                self.reader_split.set_show_sidebar(True)
            elif link.url:
                Gtk.show_uri(self, link.url, Gdk.CURRENT_TIME)
            else:
                self.jump_to_link(link.chapter, link.offset)
            return True
        self.popup_footnote(view or self.text_view, iterator, note.text)
        return True

    def popup_footnote(self, view, iterator, value):
        if self.note_popup is not None:
            self.note_popup.popdown()
        rect = view.get_iter_location(iterator)
        rect.x, rect.y = view.buffer_to_window_coords(Gtk.TextWindowType.WIDGET, rect.x, rect.y)
        pop = self.note_popup = Gtk.Popover(autohide=True, position=Gtk.PositionType.BOTTOM)
        pop.set_parent(view)
        pop.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        header = Gtk.Box(spacing=8)
        title = translated(Gtk.Label, label=_("Footnote"), xalign=0, hexpand=True,
                           ellipsize=Pango.EllipsizeMode.END)
        title.add_css_class("heading")
        header.append(title)
        close = button(_("Close"), lambda _: pop.popdown(), compact=True, icon="window-close-symbolic")
        close.add_css_class("flat")
        header.append(close)
        box.append(header)
        text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            top_margin=6, bottom_margin=6, left_margin=6, right_margin=6)
        accessible_label(text, _("Footnote"))
        text.get_buffer().set_text(value)
        width = max(120, min(420, self.get_width() - 88))
        limit = max(64, min(340, self.get_height() // 2 - 60))
        layout = text.create_pango_layout(value[:4096])
        layout.set_width((width - 32) * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        height = limit if len(value) > 4096 else min(limit, layout.get_pixel_size()[1] + 24)
        scroll = Gtk.ScrolledWindow(child=text, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    min_content_width=width, min_content_height=height)
        scroll.set_size_request(width, -1)
        box.append(scroll)
        pop.set_child(box)

        def closed(widget):
            if self.note_popup is widget:
                self.note_popup = None
            GLib.idle_add(widget.unparent)

        pop.connect("closed", closed)
        pop.popup()

    def browse_notes(self, _button=None, *, previous=False, following=False):
        if not self.book or self.is_paged() or self._restoring:
            return
        notes = sorted(((i, n) for i, ch in enumerate(self.book.chapters) for n in ch.footnotes),
                       key=lambda pair: (pair[0], pair[1].start))
        if not notes:
            return
        here = self.chapter_index, self.visible_offset()
        if self._note_cursor is not None and self._note_cursor[0] == here:
            index = max(0, min(len(notes) - 1, self._note_cursor[1] + int(following) - int(previous)))
        elif previous:
            index = next((k for k in reversed(range(len(notes))) if
                          (notes[k][0], notes[k][1].start) < here), 0)
        elif following:
            index = next((k for k, (i, n) in enumerate(notes) if (i, n.start) > here), len(notes) - 1)
        else:
            index = next((k for k, (i, n) in enumerate(notes) if (i, n.end) > here), len(notes) - 1)
        self._note_cursor = (here, index)
        self.show_footnote(notes[index][1].text, notes, index)

    def show_footnote(self, value, notes=(), index=0):
        dialog = translated(Gtk.Dialog, title=_("Footnote"), transient_for=self, modal=True, use_header_bar=False)
        style_dialog(dialog, "compact")
        translated_dialog_button(dialog, _("Close"), Gtk.ResponseType.CLOSE)
        dialog.set_default_response(Gtk.ResponseType.CLOSE)
        text = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            left_margin=12, right_margin=12, top_margin=12, bottom_margin=12)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=text)
        dialog.get_content_area().append(scroll)

        # Measure a bounded sample. A large note stays in a scrolling TextView
        # rather than making the window (or the sizing work) grow indefinitely.
        sample_limit = 4096
        layout = text.create_pango_layout(value[:sample_limit])
        width, _height = dialog_size("compact", self)
        layout.set_width((width - 40) * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        _width, wrapped_height = layout.get_pixel_size()
        height_limit = max(96, min(440, int(self.get_height() * 0.62)))
        height = height_limit if len(value) > sample_limit else min(height_limit, wrapped_height + 28)
        scroll.set_min_content_height(height)
        dialog.set_default_size(width, -1)

        text.get_buffer().set_text(value)
        if notes:
            row = margins(Gtk.Box(spacing=6), 6)
            dialog.get_content_area().append(row)
            counter = Gtk.Label(hexpand=True)

            def move(delta):
                nonlocal index
                index = max(0, min(len(notes) - 1, index + delta))
                self._note_cursor = ((self.chapter_index, self.visible_offset()), index)
                chapter, note = notes[index]
                source = self.book.chapters[chapter]
                marker = source.text[note.start:note.end][:24]
                counter.set_label(f"{index + 1} / {len(notes)}")
                previous.set_sensitive(index > 0)
                following.set_sensitive(index + 1 < len(notes))
                text.get_buffer().set_text(f"{source.title}  {marker}\n\n{note.text}")
                scroll.get_vadjustment().set_value(0)

            def jump(_button):
                chapter, note = notes[index]
                dialog.destroy()
                self.jump_to_link(chapter, note.start)

            previous = button(_("Back"), lambda _: move(-1), compact=True, icon="go-previous-symbolic")
            following = button(_("Next"), lambda _: move(1), compact=True, icon="go-next-symbolic")
            for control in (previous, counter, following, button(_("Go to page"), jump)):
                row.append(control)
            scroll.set_min_content_height(min(height_limit, 250))
            move(0)
        dialog.connect("response", lambda window, _response: window.destroy())
        dialog.present()

    def link_iterator(self, view, x, y):
        if not self.book or self.is_paged() or self._restoring:
            return None
        x, y = view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        found, iterator, _trailing = view.get_iter_at_position(x, y)
        if not found or not iterator.has_tag(self.footnote_tag):
            return None
        if view.whole_lines:
            _first, _end, top, bottom = view.page_lines()
            if not top <= y < bottom:
                return None
        return iterator

    def link_pressed(self, gesture, count, x, y):
        # Claim links before TextView starts its own selection gesture.
        if count == 1 and not self.buffer.get_has_selection():
            if self.link_iterator(gesture.get_widget(), x, y) is not None:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def footnote_clicked(self, gesture, count, x, y):
        if count != 1 or self.buffer.get_has_selection():
            return
        iterator = self.link_iterator(gesture.get_widget(), x, y)
        if iterator is not None and self.show_footnote_at(iterator, gesture.get_widget()):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def footnote_key_pressed(self, _controller, keyval, _keycode, modifiers):
        if keyval not in {Gdk.KEY_Return, Gdk.KEY_KP_Enter} or modifiers & Gtk.accelerator_get_default_mod_mask():
            return False
        return self.show_footnote_at(self.buffer.get_iter_at_mark(self.buffer.get_insert()),
                                     _controller.get_widget() if _controller else self.text_view)

    def is_paged(self):
        return self.page_document is not None

    def clear_document_spread(self):
        self.close_fixed_link_preview()
        self.clear_fixed_text_selection()
        self.cancel_fixed_links()
        for index, picture in enumerate(self.document_pictures):
            picture.sheet = picture.draft = None
            picture.set_paintable(None)
            picture.set_size_request(-1, -1)
            picture.set_visible(index == 0)
            picture.get_parent().set_visible(index == 0)

    def cancel_page_prefetch(self):
        if self._page_prefetch is not None:
            self._page_prefetch.cancel()
            self._page_prefetch = None

    def prepare_spread(self, document, start, count, layout_for, page_texture, density):
        if not 0 <= start < document.page_count or start in self._frames.items or self._closing:
            return
        token = self._page_prefetch = OperationToken()

        def publish(result, budget):
            if not token.cancelled and self._page_prefetch is token and not self._closing:
                self._frames.remember(start, result, budget)
            return GLib.SOURCE_REMOVE

        def prepare():
            try:
                budget = raster_budget() // 2
                if budget <= 4 * 1024 * 1024:
                    return
                with native_process_cancellation(token):
                    pages = []
                    remaining = budget
                    for page in range(start, min(start + count, document.page_count)):
                        token.check()
                        layout = layout_for(page)
                        a,b,c,d = getattr(layout, "source_box", DEFAULT_BOX)
                        remaining -= layout.logical_width * layout.logical_height / ((c-a)*(d-b)) * density**2 * 4
                        if remaining < 0:
                            return
                        token.check()
                        texture = page_texture(page, layout)
                        intrinsic = document.page_rotation(page) if hasattr(document, "page_rotation") else 0
                        pages.append((texture, layout, intrinsic))
                    token.check()
                    text = document.page_text(start)
                    token.check()
                    GLib.idle_add(publish, (pages, text, ""), budget)
            except (TaskCancelled, ValueError, OSError, GLib.Error):
                # Foreground rendering will report errors if the page is visited.
                return

        def submit():
            if not token.cancelled and not self._closing:
                self.executor.submit(prepare)
            return GLib.SOURCE_REMOVE

        # Start decoding the next sheet at the first idle opportunity.
        # Keep the debounce for image archives, which share the ZIP reader.
        if isinstance(document, (PdfDocument, DjvuDocument)):
            GLib.idle_add(submit)
        else:
            GLib.timeout_add(100, submit)

    def render_document_page(self, offset=0, autoplay=False, image_only=False, *, wait_for_size=True):
        """Rasterize the visible pages off the GTK thread and discard stale work."""
        if self._document_resize_source is not None:
            GLib.source_remove(self._document_resize_source)
            self._document_resize_source = None
        image_only = bool(image_only and self._document_ready)
        if image_only:
            # Hold before changing the paintable: either GTK allocation or the
            # replacement's temporary scroll range can otherwise erase it.
            self.document_position.hold(self.document_geometry(), self.current_offset())
        if not image_only:
            if not autoplay:
                self._speech_intent += 1
            self.speech.stop()
            self._speech_offset = None
            self.cancel_restore()
            self._pending_offset = max(0, min(100000, int(offset)))
            self.document_position.reset(self._pending_offset)
            self._restoring = True
            self._document_ready = False
            self.update_accessibility_state()
        speech_intent = self._speech_intent
        self.cancel_page_prefetch()
        self._document_serial += 1
        serial = self._document_serial
        self._document_render_pending = True
        self.sync_continuous()
        if self._document_future is not None:
            self.cancel_task(self._document_future)
        document = self.page_document
        index = self.chapter_index
        chapter = self.book.chapters[index]
        if not image_only:
            self.set_reader_text("")
            # Keep only the selected page's text layer in memory.
            for item in self.book.chapters:
                item.text = ""
            self.clear_strip()
            self.clear_document_spread()
            bind(self.document_picture, alternative_text=_("Loading page {page}").format(page=index + 1))
            bind(self.document_notice, label=_("Loading page {page}…").format(page=index + 1))
            self.document_notice.set_visible(True)
            self.speech_play.set_sensitive(False)
        self.document_retry.set_visible(False)
        self._document_view_width, self._document_view_height, self._document_view_scale = self.document_geometry()
        if wait_for_size and not (self._document_view_width and self._document_view_height):
            # On the library -> reader transition GTK allocates the viewport
            # during the next layout pass. Avoid rasterizing at a guessed size.
            def after_layout():
                if not self._closing and serial == self._document_serial and self.page_document is document:
                    self.render_document_page(offset, autoplay, image_only, wait_for_size=False)
                return GLib.SOURCE_REMOVE

            GLib.idle_add(after_layout)
            return
        monitor_scale = self._document_view_scale
        count = self.reading_spread_size()
        usable_width = (self._document_view_width or 700) - 2 * count
        if count > 1:
            usable_width -= (count - 1) * self.document_pages.get_spacing()
        width = max(80, usable_width // count)
        scale = self.document_zoom.get_value() / 100
        rotation = self.record.get("document_rotation", 0)
        height = None
        if self.record.get("document_fit") == "page":
            # Only the one-pixel image border on each edge remains.
            height = max(1, (self._document_view_height or 700) - 2)

        render_token = OperationToken()
        direct_pdf = isinstance(document, PdfDocument)

        scan = normalize_scan(self._scan_settings)
        original, split, half = self._scan_original, self.scan_split_active(), self._scan_half
        analysis = self._scan_analysis
        geometry = (document, width, height, monitor_scale, scale, rotation, count, scan, original, split, half)
        continuous = self.continuous_switch.get_active()
        if continuous:
            self._frames = Frames()
        cached = None if continuous else self._frames.select(geometry, index)

        def layout_for(page):
            dimensions = document.page_size(page)
            if original or (scan["mode"] == "original" and not split
                            and scan["contrast"] == 100 and not scan["brightness"]):
                return page_layout(*dimensions, fit_width=width, fit_height=height, rotation=rotation,
                                   zoom=scale, device_scale=monitor_scale)
            automatic = analysis.box(document,page) if scan["mode"] == "auto" else DEFAULT_BOX
            box = scan_box(scan,page,half,automatic,split=split)
            return crop_layout(*dimensions,box,fit_width=width,fit_height=height,rotation=rotation,
                               zoom=scale,device_scale=monitor_scale,contrast=scan["contrast"],brightness=scan["brightness"])

        def page_texture(page, layout):
            raster = dict(fit_width=layout.raster_fit_width, scale=layout.raster_scale)
            if isinstance(document, CbzDocument):
                image = document.screen_pixbuf(page, **raster)
            else:
                if direct_pdf and getattr(layout, "source_box", DEFAULT_BOX) == DEFAULT_BOX:
                    size = (max(1, round(layout.logical_width * monitor_scale)),
                            max(1, round(layout.logical_height * monitor_scale)))
                    raster["display_size"] = size[::-1] if rotation in (90, 270) else size
                px, py, rgb = document.screen_rgb(page, **raster)
                data = GLib.Bytes.new(rgb)
                if not rotation:
                    return Gdk.MemoryTexture.new(px, py, Gdk.MemoryFormat.R8G8B8, data, px * 3)
                image = GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB, False, 8, px, py, px * 3)
            if rotation:
                image = image.rotate_simple(GdkPixbuf.PixbufRotation(360 - rotation))
                if image is None:
                    raise ValueError(_("Could not rotate the page"))
            return Gdk.Texture.new_for_pixbuf(image)

        def render():
            nonlocal frame_budget
            frame_budget = raster_budget() // 2
            pages = []
            warning = ""
            for page in range(index, min(document.page_count, index + count)):
                render_token.check()
                try:
                    layout = layout_for(page)
                    texture = page_texture(page, layout)
                except (PdfError, DjvuError, CbzError, GLib.Error, ValueError) as error:
                    if not pages:
                        raise
                    warning = str(error)
                    break
                intrinsic = document.page_rotation(page) if hasattr(document, "page_rotation") else 0
                pages.append((texture, layout, intrinsic))
            render_token.check()
            if image_only:
                return pages, None, warning
            try:
                text = text_job.result() if text_job is not None else document.page_text(index)
            except (PdfError, DjvuError, CbzError) as error:
                # A missing/forbidden text layer must not prevent page viewing.
                text, warning = "", warning or str(error)
            render_token.check()
            return pages, text, warning

        def load_neighbour(page):
            layout = layout_for(page)
            texture = page_texture(page, layout)
            try:
                layer = document.page_text(page)
            except ValueError:
                layer = ""
            intrinsic = document.page_rotation(page) if direct_pdf else 0
            return texture, layout, intrinsic, layer

        def ready(result):
            pages, text, warning = result
            restored_offset = self.current_offset() if image_only else self._pending_offset
            if image_only:
                # A user may have superseded the first hold while rendering.
                # Protect their newer choice during paintable publication too.
                self.document_position.hold(self.document_geometry(), restored_offset)
            self._document_render_pending = False
            self.clear_strip()
            if self.continuous_switch.get_active():
                self.begin_strip(pages[0], chapter.text if image_only else text, load_neighbour)
            elif not warning and self._last_page == "reader":
                if cached is None:
                    self._frames.remember(index, result, frame_budget)
                start = index + count * self._frames.direction
                if not 0 <= start < document.page_count:
                    start = index - count * self._frames.direction
                if not split:
                    self.prepare_spread(document, start, count, layout_for, page_texture, monitor_scale)
            for picture in self.document_pictures[len(pages):]:
                picture.set_paintable(None)
                picture.set_size_request(-1, -1)
                picture.set_visible(False)
                picture.get_parent().set_visible(False)
            for position, (picture, (texture, layout, _intrinsic)) in enumerate(zip(self.document_pictures, pages), index + 1):
                picture.sheet = self.record, position-1, rotation
                picture.draft = None
                picture.set_paintable(DocumentPaintable(texture, layout.logical_width, layout.logical_height, layout))
                picture.set_size_request(layout.logical_width, layout.logical_height)
                picture.set_visible(True)
                picture.get_parent().set_visible(True)
                bind(picture, alternative_text=_("Page {page} of {pages}").format(page=position, pages=document.page_count))
            if self._legacy_continuous_record is self.record and not image_only:
                if self._strip is not None:
                    # Classic page mode stored the fraction of scrollable
                    # height, whereas the strip stores the top in the whole
                    # source sheet. Both use the same normalized source box.
                    previous_range = max(0, self.document_picture.get_parent().measure(
                        Gtk.Orientation.VERTICAL, -1)[1] - self.reader_scroll.get_height())
                    strip_range = self.strip_range()[1]
                    if strip_range > 0:
                        old_offset = self.scan_view_offset(self._pending_offset)
                        self._pending_offset = self.scan_source_offset(round(old_offset * previous_range / strip_range))
                        self.document_position.reset(self._pending_offset)
                self._legacy_continuous_record = None
            self.load_fixed_links(document, index, len(pages), rotation, tuple(p[2] for p in pages))
            self.update_page_number()
            self.document_notice.set_visible(False)
            if image_only:
                self.restore_position(restored_offset)
                self.set_status(warning or (_("Search and read aloud are available for the page's text.") if chapter.text.strip()
                                           else _("Drag to select a page region for a quote or OCR.")),
                                announce=False)
                return
            chapter.text = text
            self.set_reader_text(text)
            self.paint_quotes()
            self._document_ready = True
            if (isinstance(self._fixed_pending_view, dict) and "box" not in self._fixed_pending_view
                    and "text_boxes" not in self._fixed_pending_view):
                self.reveal_text_quote(self._fixed_pending_view)
            self.update_accessibility_state()
            self.restore_position(self._pending_offset)
            self.after_book_search_page_ready()
            # Routine page navigation must not cover the page with help toasts.
            # Keep the text/scan hint in status; only announce an actual warning.
            self.set_status(warning or (_("Search and read aloud are available for the page's text.") if text.strip()
                                       else _("Drag to select a page region for a quote or OCR.")),
                            announce=bool(warning))
            if autoplay and speech_intent == self._speech_intent and self.stack.get_visible_child_name() == "reader":
                self.start_speech(0)

        def failed(_error):
            render_token.cancel()
            self.pause_auto_scroll()
            self._document_render_pending = False
            if not image_only:
                bind(self.document_picture, alternative_text=_("Could not load page {page}").format(page=index + 1))
                bind(self.document_notice, label=_("Could not load the page. Select “Retry” or choose another page."))
            self.document_retry.set_visible(True)
            self.update_accessibility_state()

        # Submit text first so even a single-worker executor cannot wait
        # on a job queued behind itself. Both helpers share cancellation.
        def read_layer():
            with native_process_cancellation(render_token):
                return document.page_text(index)

        if cached is not None:
            self._document_future = None
            def deliver():
                if not self._closing and serial == self._document_serial and self.page_document is document:
                    ready(cached)
                return GLib.SOURCE_REMOVE
            GLib.idle_add(deliver, priority=GLib.PRIORITY_DEFAULT)
            return

        frame_budget = 0
        text_job = self.executor.submit(read_layer) if direct_pdf and not image_only else None
        self._document_future = self.run_task(
            render, ready, _("Loading page {page}…").format(page=index + 1),
            relevant=lambda: serial == self._document_serial and self.page_document is document,
            on_error=failed,
            on_cancel=lambda: failed(None) if serial == self._document_serial and self.page_document is document else None,
            token=render_token,
            # Publish completed document frames even when continuous scrolling or
            # a busy software renderer leaves no idle time between frames.
            completion_priority=GLib.PRIORITY_DEFAULT,
            retry=lambda: self.render_document_page(self.current_offset()),
        )

    def document_zoom_changed(self, *_args):
        if self.is_paged() and self.book:
            if not self.save_scan_zoom(self.document_zoom.get_value()):
                return
            self.render_document_page(self.current_offset(), image_only=self._document_ready)

    def sync_document_fit(self):
        fit = self.record.get("document_fit", "width") if self.is_paged() else "width"
        self.document_fit_buttons[DOCUMENT_FIT_MODES.index(fit)].set_active(True)

    def document_fit_changed(self, control, mode):
        if self.is_paged() and control.get_active():
            self.save_document_view(mode, self.record.get("document_rotation", 0))

    def rotate_document(self, delta):
        if self.is_paged():
            rotation = (self.record.get("document_rotation", 0) + delta) % 360
            self.save_document_view(self.record.get("document_fit", "width"), rotation)

    def rotate_from_toolbar(self, _button):
        direction = self.library.settings["rotation_direction"]
        self.rotate_document(-90 if direction == "counterclockwise" else 90)

    def rotation_direction_changed(self, control, _property):
        selected = control.get_selected()
        if not self._syncing_preferences and selected < 2:
            direction = ("clockwise", "counterclockwise")[selected]
            self.save_settings({"rotation_direction": direction})
            self.sync_document_rotation()

    def document_rotation_changed(self, control, _property):
        selected = control.get_selected()
        if self.is_paged() and not self._syncing_preferences and selected < len(DOCUMENT_ROTATIONS):
            self.save_document_view(self.record.get("document_fit", "width"), DOCUMENT_ROTATIONS[selected])

    def document_night_changed(self, control, _property):
        if self.is_paged() and self.record:
            try:
                self.library.save_feature(self.record["id"], "document_night", control.get_active())
            except (OSError, KeyError, ValueError) as error:
                self.show_error(_("Could not save the library"), error)
        self.sync_document_night()

    def sync_document_night(self):
        active = bool(self.is_paged() and self.record and self.record.get("document_night") is True)
        cache = getattr(self, "_night_pages", None)
        if cache is not None and (not active or cache.book != self.record["id"]):
            cache.clear()
        with self.document_night.handler_block(self.document_night_handler):
            self.document_night.set_active(active)
        if active:
            self.reader_surface.add_css_class("document-night")
        else:
            self.reader_surface.remove_css_class("document-night")
        for picture in self.sheet_widgets:
            if picture.night != active:
                picture.night = active
                picture.queue_draw()

    def sync_document_rotation(self):
        can_rotate = self.is_paged()
        angle = self.record.get("document_rotation", 0) if can_rotate else 0
        self.document_rotation.set_sensitive(can_rotate)
        self.page_rotation_button.set_sensitive(can_rotate)
        with self.document_rotation.handler_block(self.document_rotation_handler):
            self.document_rotation.set_selected(DOCUMENT_ROTATIONS.index(angle))
        left = self.library.settings["rotation_direction"] == "counterclockwise"
        caption = _("Rotate left") if left else _("Rotate right")
        icon = "object-rotate-left-symbolic" if left else "object-rotate-right-symbolic"
        if not can_rotate:
            caption = _("Applies to PDF, DjVu, and CBZ. The angle is saved for each document.")
        self.page_rotation_button.get_child().set_from_gicon(Gio.ThemedIcon.new_from_names([
            icon, icon.removesuffix("-symbolic"), "view-refresh-symbolic",
        ]))
        bind(self.page_rotation_button, tooltip_text=caption)
        accessible_label(self.page_rotation_button, caption)

    def save_document_view(self, fit, rotation):
        fit_changed = fit != self.record.get("document_fit", "width")
        if not fit_changed and rotation == self.record.get("document_rotation", 0):
            return
        try:
            self.library.update_document_view(self.record["id"], fit, rotation)
        except (OSError, ValueError) as error:
            self.show_error(_("Could not save the library"), error)
            saved = self.record.get("document_fit", "width")
            self.sync_document_fit()
            self.sync_document_rotation()
            if (saved, self.record.get("document_rotation", 0)) != (fit, rotation):
                return
        if fit_changed:
            with self.document_zoom.handler_block(self.document_zoom_handler):
                self.document_zoom.set_value(100)
            self.save_scan_zoom(100)
        self.sync_document_rotation()
        self.render_document_page(self.current_offset(), image_only=self._document_ready)

    def check_document_geometry(self):
        if not self._document_ready:
            return
        width, height, density = self.document_geometry()
        if width <= 0 or height <= 0 or (width, height, density) == (
                self._document_view_width, self._document_view_height, self._document_view_scale):
            return
        # Scroll changes and completed restores record the last stable offset.
        # Preserve it even if the new allocation already clamped the scrollbar.
        if not self._restoring:
            self.current_offset()
        self._document_view_width = width
        self._document_view_height = height
        self._document_view_scale = density
        if self._document_resize_source is not None:
            GLib.source_remove(self._document_resize_source)
        self._document_resize_source = GLib.timeout_add(250, self.document_resize)

    def document_geometry(self):
        return (self.reader_scroll.get_width(), self.reader_scroll.get_height(),
                display_scale(self.reader_scroll))

    def document_resize(self):
        self._document_resize_source = None
        if not self._closing and self.is_paged():
            self.render_document_page(self.current_offset(), image_only=self._document_ready)
        return GLib.SOURCE_REMOVE

    def cancel_restore(self):
        self._restore_serial += 1
        self._restoring = False
        if self._restore_mark is not None and not self._restore_mark.get_deleted():
            self.buffer.delete_mark(self._restore_mark)
        self._restore_mark = None

    def restore_position(self, offset):
        self.cancel_restore()
        if self.is_paged():
            self._pending_offset = max(0, min(100000, int(offset)))
            self._restoring = True
            serial = self._restore_serial
            frames = 0

            previous_range = None
            stable_frames = 0

            def restore_document(widget, _clock):
                nonlocal frames, previous_range, stable_frames
                if self._closing or serial != self._restore_serial:
                    return GLib.SOURCE_REMOVE
                if not widget.get_mapped() or not self._document_ready:
                    return GLib.SOURCE_CONTINUE
                adjustment = self.reader_scroll.get_vadjustment()
                start, distance = self.strip_range()
                target = start + distance * self.scan_view_offset(self._pending_offset) / 100000
                if (self._strip is not None and self.chapter_index + 1 < self.page_document.page_count
                        and self.chapter_index + 1 not in self._strip
                        and (self._fixed_pending_view is None or (isinstance(self._fixed_pending_view, tuple)
                             and self._fixed_pending_view[1] is None))
                        and target > adjustment.get_upper() - adjustment.get_page_size()):
                    # The bottom of this sheet becomes reachable only when
                    # the following sheet has been appended to the viewport.
                    self._strip_resume = self._pending_offset
                adjustment.set_value(target)
                self.apply_fixed_view()
                frames += 1
                if self._fixed_pending_view is not None:
                    # A different spread can acquire its final scrollbar
                    # ranges after the raster and page labels are allocated.
                    horizontal = widget.get_hadjustment()
                    ranges = (adjustment.get_upper(), adjustment.get_page_size(),
                              horizontal.get_upper(), horizontal.get_page_size())
                    stable_frames = stable_frames + 1 if ranges == previous_range else 0
                    previous_range = ranges
                    if frames < 5 or (stable_frames < 2 and frames < 12):
                        return GLib.SOURCE_CONTINUE
                elif frames < 3:
                    return GLib.SOURCE_CONTINUE
                self._restoring = False
                if not self._document_render_pending:
                    # A style/language change may restore the old image while
                    # its replacement is still rendering. Keep that hold until
                    # the replacement's own restoration has completed.
                    self._fixed_pending_view = None
                    self.document_position.restored(self.document_geometry(), self.visible_offset())
                self.update_progress_label(self.visible_offset())
                return GLib.SOURCE_REMOVE

            self.reader_scroll.add_tick_callback(restore_document)
            return
        self._pending_offset = max(0, min(offset, self._reader_image_offsets.text_length))
        self._restoring = True
        serial = self._restore_serial
        mark = self.buffer.create_mark(None, self.reader_iter_at_offset(self._pending_offset), True)
        self._restore_mark = mark
        frames = 0

        def restore(widget, _clock):
            nonlocal frames
            if self._closing or serial != self._restore_serial:
                return GLib.SOURCE_REMOVE
            if not widget.get_mapped() or min(widget.get_width(), widget.get_height()) <= 0:
                return GLib.SOURCE_CONTINUE
            # Align directly. GTK's animated scroll_to_mark competes with the
            # spread transition and can keep scrolling after the page settles.
            frames += 1
            target = widget.get_iter_location(self.buffer.get_iter_at_mark(mark))
            viewport = widget.get_visible_rect()
            adjustment = self.reader_scroll.get_vadjustment()
            if not self._pending_offset:
                adjustment.set_value(adjustment.get_lower())
            else:
                adjustment.set_value(adjustment.get_value() + target.y - viewport.y)
            # The first allocation can clamp the scroll request to the old
            # range even though GTK expands that range during text validation.
            # Do not let resize handling adopt that temporary reading position.
            aligned = (not self._pending_offset or abs(
                widget.get_iter_location(self.buffer.get_iter_at_mark(mark)).y
                - widget.get_visible_rect().y) <= 1)
            if frames < 2 or (not aligned and frames < 8):
                return GLib.SOURCE_CONTINUE
            self.sync_text_spread()
            self._restoring = False
            if not mark.get_deleted():
                self.buffer.delete_mark(mark)
            self._restore_mark = None
            # GTK can still revise paragraph heights after this first seek.
            # Do not replace the authored/saved target with a transient line.
            self._reader_last_top = self.visible_offset()
            requested = self.reader_iter_at_offset(self._pending_offset)
            first = self.reader_iter_at_offset(self._reader_last_top)
            if (self._reader_last_top <= self._pending_offset
                    and widget.get_iter_location(first).y == widget.get_iter_location(requested).y):
                self._reader_visible_anchor = self._reader_last_top
            else:
                self._reader_visible_anchor = self._pending_offset
            self._text_geometry = None
            _clock.request_phase(Gdk.FrameClockPhase.LAYOUT)
            self.update_progress_label(self._pending_offset)
            return GLib.SOURCE_REMOVE

        self.text_view.add_tick_callback(restore)

    def current_offset(self):
        if not self.is_paged() and self._speech_offset is not None:
            return self._speech_offset
        if self._restoring:
            return self._pending_offset
        if self.is_paged():
            if self._strip_resume is not None:
                return self._strip_resume
            return self.document_position.current(self.document_geometry(), self.visible_offset())
        if self._text_realign_pending and self._reader_visible_anchor is not None:
            return self._reader_visible_anchor
        return self.visible_offset()

    def change_chapter(self, delta):
        if self.book:
            self.move_reading_spread(delta)

    def visible_offset(self):
        if not self.book:
            return 0
        if self.is_paged():
            adjustment = self.reader_scroll.get_vadjustment()
            start, distance = self.strip_range()
            local = max(0, min(100000, round(100000 * (adjustment.get_value() - start) / distance))) if distance else 0
            return self.scan_source_offset(local)
        return self.text_view_start_offset(self.text_view)

    def update_reader_layout(self, clock):
        """Respond to GTK allocations without keeping the frame clock running."""
        if self._closing or not self.book:
            return
        self.fit_reader_footer()
        if self.preferred_spread_size() != self.reading_spread_size():
            if self.is_paged():
                self.refresh_reader_layout(self.current_offset())
            else:
                # The new columns receive their real widths during allocation.
                self.apply_reader_layout()
                self._text_geometry = None
            return
        if self.is_paged():
            self.check_document_geometry()
            return
        active_views = (self.text_view, *(view for scroll, view in self.extra_text_columns if scroll.get_visible()))
        widths = tuple(view.get_width() for view in active_views)
        width = min((value for value in widths if value > 0), default=0)
        if width <= 0:
            return
        padding = self.reader_text_padding(width)
        height = self.text_view.get_height()
        settings = self.library.settings
        margin = height // 28 if settings["auto_text_layout"] else settings["reader_margin"]
        vertical = max(0, min(margin - PAGE_PADDING, (height - 72) // 3))
        key = (widths, height, padding, vertical)
        if key != self._reader_layout_key:
            self._reader_layout_key = key
            self._text_geometry = None
            # TextTag paragraph margins override TextView's margins. Keep
            # styled blocks inside the same column, including on wide windows.
            inset = max(0, min(30, (width - 2 * padding - 96) // 2, width // 24))
            for tag in self.literary_tags.values():
                if tag.props.left_margin != padding + inset:
                    tag.set_property("left-margin", padding + inset)
                    tag.set_property("right-margin", padding + inset)
            for view, actual_width in zip(active_views, widths):
                view.set_left_margin(padding)
                view.set_right_margin(padding + max(0, actual_width - width))
                view.set_top_margin(vertical)
                view.set_bottom_margin(height)
        self.update_illustration_layout()
        if self._text_realign_pending or self._text_geometry != self.text_geometry():
            self.align_resized_text(clock)
        elif not self._restoring:
            self.sync_text_spread()
            top = self.remember_text_top()
            if self._scroll_progress_pending:
                self._scroll_progress_pending = False
                self.update_progress_label(top if self._speech_offset is None else self._speech_offset)

    def scroll_changed(self, _adjustment):
        if self.book is None or self._restoring or self._closing:
            return
        if not self.is_paged() and (self._text_realign_pending or self._text_geometry != self.text_geometry()):
            return
        if self.is_paged():
            if self._rebasing:
                return
            if self._auto_scroll_tick is not None and GLib.get_monotonic_time() < self._auto_manual_until:
                self._auto_manual_until = GLib.get_monotonic_time() + 250000
            self.follow_strip()
            # Physical page numbers and outline selection stay fixed while
            # scrolling a raster. Only the integer percentage may change.
            offset = self.current_offset()
            percent = int(self._reading_progress_index.percent(self.chapter_index, offset))
            if self.reading_progress.get_label() != f"{percent}%":
                self.refresh_reading_progress(offset)
        else:
            self.request_reader_layout()
            if self._auto_scroll_tick is None:
                # A deferred image allocation may change the adjustment range
                # before the next layout. Anchor the user's new position now.
                top = self.remember_text_top()
                # Keep the anchor immediate, but update GTK footer widgets and
                # outline selection only once per layout frame during a burst.
                if self._layout_clock is None:
                    self.update_progress_label(top if self._speech_offset is None else self._speech_offset)
                else:
                    self._scroll_progress_pending = True
        self.queue_progress_save()

    def queue_progress_save(self):
        if self._closing:
            return
        # Debounce bursts, but keep a checkpoint during continuous scrolling.
        now = GLib.get_monotonic_time()
        if self._save_source:
            if now + 700_000 >= self._save_deadline:
                return
            GLib.source_remove(self._save_source)
        else:
            self._save_deadline = now + 10_000_000
        self._save_source = GLib.timeout_add(700, self._auto_save_progress)

    def _auto_save_progress(self):
        self._save_source = None
        if self._closing:
            return GLib.SOURCE_REMOVE
        return self.save_progress(background=True)

    def _finish_progress_save(self, future):
        # A forced save may already have consumed this completion before idle.
        if self._progress_future is future:
            self._progress_future = None
            try:
                future.result()
            except (OSError, ValueError, KeyError) as error:
                self.show_error(_("Could not save the reading position"), error)
        return GLib.SOURCE_REMOVE

    def save_progress(self, *, background=False):
        if self._save_source:
            GLib.source_remove(self._save_source)
            self._save_source = None
        # Hidden text views may lose their allocation and report a false zero.
        has_position = (self.record and self.book
                        and (self._last_page == "reader" or self._speech_offset is not None)
                        and not (self._legacy_continuous_record is self.record and self._restoring))
        pending = self._progress_future
        if pending is not None:
            if background and not pending.done():
                # Keep at most one write in flight. Sample the latest position on retry.
                self.queue_progress_save()
                return GLib.SOURCE_REMOVE
            if not background and has_position and pending.cancel():
                self._progress_future = None
            else:
                # A book switch or close must not be overtaken by an older write.
                self._finish_progress_save(pending)
        if has_position:
            try:
                offset = self.current_offset()
                chapter = self._layout_page_anchor if self.is_paged() else self.chapter_index
                # Snapshot all GTK state here. Only the locked library operation
                # runs on the worker, using immutable arguments.
                args = (self.record["id"], chapter, offset,
                        self._reading_progress_index.percent(chapter, offset))
                options = dict(
                    scan_half=self._scan_half if self.is_paged() else None,
                    continuous=True if (self._document_ready and self._strip is not None
                                        and "document_continuous" not in self.record
                                        and self._legacy_continuous_record is not self.record) else None,
                )
                options["history"] = {"past": tuple(self.link_past), "future": tuple(self.link_future)}
                write = self.library.update_reading_progress
                if background:
                    self._progress_future = self.executor.submit(write, *args, **options)
                    self._progress_future.add_done_callback(
                        lambda future: GLib.idle_add(self._finish_progress_save, future))
                else:
                    write(*args, **options)
            except (OSError, ValueError, KeyError) as error:
                self.show_error(_("Could not save the reading position"), error)
        return GLib.SOURCE_REMOVE

    def update_progress_label(self, offset):
        self.update_page_number()
        self.select_outline_position(self.chapter_index, offset)
        self.refresh_reading_progress(offset)

    def refresh_reading_progress(self, offset=None):
        """Keep the footer's reading progress in sync after scrolling or reflow."""
        if self._restoring or self.book is None or self._current_page_span is None:
            return
        if offset is None:
            offset = self.current_offset()
        percent = int(self._reading_progress_index.percent(self.chapter_index, offset))
        if self.is_paged():
            progress = _("Page {page} of {pages}  ·  {percent}% of the book").format(
                page=self._current_page_span.first, pages=self._current_page_span.pages, percent=percent,
            )
        else:
            progress = _("{percent}% read").format(percent=percent)
        if (self.reading_progress.get_label() == f"{percent}%"
                and self.reading_progress.get_tooltip_text() == progress):
            return
        self.reading_progress.set_label(f"{percent}%")
        bind(self.reading_progress, tooltip_text=progress)
        accessible_label(self.reading_progress, progress)





    def build_catalogs(self):
        self.catalog_selector = translated_dropdown([_("Add a catalog")])
        self.catalog_navigation = Gtk.Box(spacing=2)
        self.catalog_back = button(_("Back"), self.catalog_go_back, compact=True)
        self.catalog_back.set_sensitive(False)
        self.catalog_navigation.append(self.catalog_back)
        self.catalog_heading = label(_("Online libraries"), "catalog-header-title")
        self.catalog_heading.add_css_class("scalable-header-title")
        self.catalog_heading.set_single_line_mode(True)
        self.catalog_heading.set_max_width_chars(30)
        self.catalog_heading.set_ellipsize(Pango.EllipsizeMode.END)
        self.header_titles.add_named(self.catalog_heading, "catalogs")
        self.catalog_next = button(_("Next"), self.catalog_next_page, compact=True)
        self.catalog_next.set_sensitive(False)
        self.catalog_navigation.append(self.catalog_next)
        search = Gtk.Box(spacing=8)
        self.catalog_search = translated(Gtk.SearchEntry, placeholder_text=_("Search books"), hexpand=True)
        self.catalog_search.set_sensitive(False)
        self.catalog_search.connect("activate", self.search_catalog)
        search.append(self.catalog_search)
        self.catalog_search_button = button(_("Search"), self.search_catalog, compact=True)
        self.catalog_search_button.add_css_class("catalog-icon-button")
        self.catalog_search_button.set_sensitive(False)
        search.append(self.catalog_search_button)
        search_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.catalog_search_scope = translated_dropdown([_("All catalogues")])
        self._fit_preference_dropdown(self.catalog_search_scope)
        accessible_label(self.catalog_search_scope, _("Catalogue to search"))
        self.catalog_search_scope.connect("notify::selected", self.update_catalog_search_hint)
        self.update_catalog_search_hint()
        search_box.append(search)
        search_box.append(self.catalog_search_scope)
        search_box.add_css_class("catalog-page")
        self.search_stack.add_named(search_box, "catalogs")
        self.catalog_list = self.new_catalog_list()
        self.catalog_results_scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.catalog_results_scroll.set_child(self.catalog_list)
        self.catalog_content = Gtk.Stack(vexpand=True, hexpand=True)
        entries = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.catalog_section_bar = Gtk.Box(spacing=8, visible=False)
        self.catalog_section_bar.append(label(_("Sections"), "catalog-group-title"))
        self.catalog_section_count = label("", "catalog-count")
        self.catalog_section_bar.append(self.catalog_section_count)
        compact_title = Gtk.Label(visible=False, hexpand=True, xalign=1, ellipsize=Pango.EllipsizeMode.END,
                                  css_classes=["dim-label"])
        self.catalog_heading.bind_property("label", compact_title, "label", GObject.BindingFlags.SYNC_CREATE)
        self.compact_breakpoint.add_setter(compact_title, "visible", True)
        self.catalog_section_bar.append(compact_title)
        self.catalog_crumbs = Gtk.Box(spacing=5, visible=False)
        entries.append(self.catalog_crumbs)
        entries.append(self.catalog_section_bar)
        entries.append(self.catalog_results_scroll)
        self.catalog_content.add_named(margins(entries, 16), "entries")
        self.catalog_content.add_named(translated(Adw.StatusPage,
            icon_name="network-server-symbolic", title=_("Online OPDS libraries"),
            description=_("Choose a catalogue or add your own network library.")), "empty")
        self.catalog_content.set_visible_child_name("empty")
        controls = Gtk.Box(spacing=6)
        self.catalog_sidebar_button = translated(
            Gtk.ToggleButton, icon_name="sidebar-show-symbolic", tooltip_text=_("My OPDS catalogues"))
        accessible_label(self.catalog_sidebar_button, _("My OPDS catalogues"))
        controls.append(self.catalog_sidebar_button)
        self.catalog_sidebar_button.add_css_class("catalog-icon-button")
        self.catalog_sidebar_button.add_css_class("flat")
        shelf_heading = label(_("My OPDS catalogues"), "catalog-group-title")
        shelf_heading.set_ellipsize(Pango.EllipsizeMode.END)
        controls.append(shelf_heading)
        self.catalog_source_count = label("", "catalog-count")
        self.catalog_source_count.set_valign(Gtk.Align.CENTER)
        controls.append(self.catalog_source_count)
        controls.append(Gtk.Box(hexpand=True))
        self.init_catalog_tools(controls)
        controls.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4))
        self.catalog_add_button = button(_("Add catalog"), self.add_catalog_dialog,
                                         compact=True, icon="list-add-symbolic")
        self.catalog_remove_button = button(_("Remove catalogue…"), self.remove_catalog,
                                            compact=True, icon="list-remove-symbolic")
        self.gutenberg_button = button(_("Add Project Gutenberg"), self.add_gutenberg,
                                       compact=True, icon="folder-remote-symbolic")
        for control in (self.catalog_add_button, self.catalog_remove_button, self.gutenberg_button):
            control.add_css_class("catalog-icon-button")
            controls.append(control)

        self.catalog_sources = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=True)
        self.catalog_sources.add_css_class("navigation-sidebar")
        self.catalog_sources.connect("row-activated", lambda _list, row: self.catalog_select_source(row.source_index))
        self.catalog_selector.connect("notify::selected", self.sync_catalog_sidebar_selection)
        sources_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sources_scroll.set_child(self.catalog_sources)
        self.catalog_split = Adw.OverlaySplitView(
            vexpand=True, show_sidebar=True, min_sidebar_width=165, max_sidebar_width=230,
            sidebar_width_fraction=0.25, sidebar_width_unit=Adw.LengthUnit.PX,
            sidebar=sources_scroll, content=self.catalog_content,
        )
        self.catalog_split.bind_property("show-sidebar", self.catalog_sidebar_button, "active",
                                         GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        self.compact_breakpoint.add_setter(self.catalog_split, "collapsed", True)
        self.compact_breakpoint.add_setter(self.catalog_split, "show-sidebar", False)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.add_css_class("catalog-page")
        page.append(margins(controls, 8))
        page.append(Gtk.Separator())
        page.append(self.catalog_split)
        return page

    @staticmethod
    def new_catalog_list():
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        listing.add_css_class("boxed-list")
        return listing

    def snapshot_catalog_view(self):
        results = self.catalog_list if self._catalog_search_sources else None
        if self.catalog_page is None and results is None:
            return None
        return _CatalogueView(
            self.catalog_url, self.catalog_page, self._catalog_source_url, results,
            frozenset(self._catalog_search_sources), self._catalog_search_query,
            self._catalog_search_scope_url, self.catalog_results_scroll.get_vadjustment().get_value(),
            self.catalog_trail,
        )

    def restore_catalog_scroll(self, value):
        if not value:
            return
        serial = self._catalog_serial
        frames = 0

        def restore(scroll, _clock):
            nonlocal frames
            if self._closing or serial != self._catalog_serial:
                return GLib.SOURCE_REMOVE
            scroll.get_vadjustment().set_value(value)
            # Gtk recomputes the scroll range after replacing or laying out a list.
            frames += 1
            return frames < 3

        self.catalog_results_scroll.add_tick_callback(restore)

    def sync_catalog_sidebar_selection(self, *_args):
        index = self.catalog_selector.get_selected()
        row = self.catalog_source_rows.get(index)
        self.catalog_sources.select_row(row)

    def add_gutenberg(self, _button):
        try:
            self.library.add_catalog(GUTENBERG_CATALOG_NAME, GUTENBERG_CATALOG_URL)
        except (ValueError, OSError) as error:
            self.show_error(_("Could not add the catalog"), error)
            return
        self.refresh_catalogs()
        self.catalog_select_source(len(self.library.catalogs) - 1)

    def catalog_select_source(self, index):
        self.catalog_selector.set_selected(index)
        if self.catalog_split.get_collapsed():
            self.catalog_split.set_show_sidebar(False)
        self.open_catalog(self.library.catalogs[index]["url"], remember=False, reset_history=True)

    def restore_catalog(self):
        catalogs = self.library.catalogs
        if self._catalog_serial or not catalogs:
            return
        saved = self.library.settings.get("last_catalog_url")
        index = next((i for i, item in enumerate(catalogs) if item["url"] == saved), 0)
        self.catalog_selector.set_selected(index)
        if not saved and any(catalogs[index]["url"].rstrip("/") == url.rstrip("/")
                             for _marker, _name, url in BUILTIN_CATALOGS):
            return
        self.open_catalog(catalogs[index]["url"], remember=False, reset_history=True)

    def refresh_catalogs(self):
        available = bool(self.library.catalogs)
        for control in (self.catalog_search, self.catalog_search_button,
                        self.catalog_search_scope, self.catalog_remove_button):
            control.set_sensitive(available)
        self.catalog_source_count.set_label(str(len(self.library.catalogs)))
        self.clear_list(self.catalog_sources)
        self.catalog_source_rows = {}
        pins = self.library.settings.get("catalog_pins", [])
        for index, source in sorted(enumerate(self.library.catalogs), key=lambda pair: pair[1]["url"] not in pins):
            row = Gtk.ListBoxRow(tooltip_text=source["name"] + "\n" + source["url"])
            title = margins(label(source["name"]), 4)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            row.source_index = index
            self.catalog_source_rows[index] = row
            row.set_child(self.catalog_source_content(title, source))
            self.catalog_sources.append(row)
        self.gutenberg_button.set_visible(not self.library.catalogs)
        self.update_header()
        names = [item["name"] for item in self.library.catalogs]
        self.catalog_selector.set_model(translated_strings(names or [_("Add a catalog")]))
        selected_url = self._catalog_source_url or self.library.settings["last_catalog_url"]
        self.catalog_selector.set_selected(next(
            (index for index, item in enumerate(self.library.catalogs) if item["url"] == selected_url), 0,
        ))
        self.sync_catalog_sidebar_selection()
        old_scope = self.catalog_search_scope.get_selected()
        old_url = self._catalog_scope_urls[old_scope] if old_scope < len(self._catalog_scope_urls) else None
        self._catalog_scope_urls = (None, *(item["url"] for item in self.library.catalogs))
        self.catalog_search_scope.set_model(translated_strings([_("All catalogues"), *names]))
        self.catalog_search_scope.set_selected(
            self._catalog_scope_urls.index(old_url) if old_url in self._catalog_scope_urls else 0
        )

    def update_catalog_search_hint(self, *_args):
        index = self.catalog_search_scope.get_selected()
        single_catalog = 0 < index < self.catalog_search_scope.get_model().get_n_items()
        hint = _("Search one catalogue") if single_catalog else _("Search all catalogues")
        bind(self.catalog_search_button, tooltip_text=hint)
        accessible_label(self.catalog_search_button, hint)

    def add_catalog_dialog(self, _button):
        dialog = translated(Gtk.Dialog, title=_("Add an OPDS catalog"), transient_for=self, modal=True, use_header_bar=False)
        style_dialog(dialog, "compact")
        translated_dialog_button(dialog, _("Cancel"), Gtk.ResponseType.CANCEL)
        translated_dialog_button(dialog, _("Add"), Gtk.ResponseType.ACCEPT)
        box = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8))
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        box.append(label(_("Name")))
        name = translated(Gtk.Entry, placeholder_text=_("My library"))
        box.append(name)
        box.append(label(_("OPDS catalog address")))
        address = translated(Gtk.Entry, placeholder_text="https://example.org/opds")
        address.set_direction(Gtk.TextDirection.LTR)
        address.set_activates_default(True)
        name.connect("activate", lambda *_args: address.grab_focus())
        box.append(address)
        box.append(label(_("For a local Calibre server: http://hostname:8080/opds"), "dim-label", wrap=True))
        dialog.get_content_area().append(box)

        def response(widget, result):
            if result == Gtk.ResponseType.ACCEPT:
                try:
                    self.library.add_catalog(name.get_text().strip() or "OPDS", address.get_text().strip())
                    self.refresh_catalogs()
                    self.catalog_select_source(len(self.library.catalogs) - 1)
                except (ValueError, OSError) as error:
                    self.show_error(_("Could not add the catalog"), error)
                    return
            widget.destroy()

        dialog.connect("response", response)
        dialog.present()

    def remove_catalog(self, _button):
        catalogs = tuple(self.library.catalogs)
        if not catalogs:
            return
        dialog = translated(Gtk.Dialog, title=_("Remove catalogue…"), transient_for=self, modal=True, use_header_bar=False)
        style_dialog(dialog, "compact")
        translated_dialog_button(dialog, _("Cancel"), Gtk.ResponseType.CANCEL)
        remove = translated_dialog_button(dialog, _("Remove catalogue"), Gtk.ResponseType.ACCEPT)
        remove.add_css_class("destructive-action")
        choice = translated_dropdown([item["name"] for item in catalogs])
        self._fit_preference_dropdown(choice)
        accessible_label(choice, _("Catalogue to remove"))
        choice.set_selected(min(self.catalog_selector.get_selected(), len(catalogs) - 1))
        dialog.get_content_area().append(margins(choice))

        def respond(widget, result):
            if result == Gtk.ResponseType.ACCEPT:
                selected = choice.get_selected()
                if selected < len(catalogs):
                    self.delete_catalog_url(catalogs[selected]["url"])
            widget.destroy()

        dialog.connect("response", respond)
        dialog.present()

    def delete_catalog_url(self, url):
        index = next((i for i, item in enumerate(self.library.catalogs) if item["url"] == url), None)
        if index is None:
            return
        try:
            self.library.remove_catalog(index)
        except OSError as error:
            self.show_error(_("Could not save the catalog list"), error)
            if any(item["url"] == url for item in self.library.catalogs):
                return
        self._catalog_session.forget(url)
        if url in (self._catalog_source_url, self._catalog_pending_source_url) or url in self._catalog_search_sources:
            self.cancel_catalog_search()
            self._catalog_search_sources.clear()
            if getattr(self, "_catalog_token", None) is not None:
                self._catalog_token.cancel()
            self._catalog_serial += 1
            self.catalog_page = self.catalog_url = self._catalog_source_url = None
            self._catalog_pending_source_url = None
            self.catalog_history.clear()
            self.show_catalog_path(())
            self.clear_list(self.catalog_list)
            bind(self.catalog_heading, label=_("Online libraries"), tooltip_text=None)
            self.catalog_content.set_visible_child_name("empty")
            self.catalog_back.set_sensitive(False)
            self.catalog_next.set_sensitive(False)
        else:
            self.catalog_history[:] = [
                view for view in self.catalog_history if view.source != url and url not in view.search_sources
            ]
            self.catalog_back.set_sensitive(bool(self.catalog_history))
        self.prune_catalog_paths(url)
        self.refresh_catalogs()
        self.set_status(_("Catalog removed from the list."))

    def open_catalog(self, url, remember=True, reset_history=False, source_url=None, *, prepared=None, trail=None, section_title=None):
        self.cancel_catalog_search()
        if getattr(self, "_catalog_token", None) is not None:
            self._catalog_token.cancel()
        self._catalog_token = token = OperationToken()
        requested_source = source_url or (url if reset_history else self._catalog_source_url)
        self._catalog_pending_source_url = requested_source
        self._catalog_serial += 1
        serial = self._catalog_serial

        def loaded(page):
            if serial != self._catalog_serial:
                return
            if reset_history:
                self.catalog_history.clear()
                if any(catalog["url"] == url for catalog in self.library.catalogs):
                    self.save_settings({"last_catalog_url": url})
            if remember and not reset_history and (previous := self.snapshot_catalog_view()):
                self.catalog_history.append(previous)
                del self.catalog_history[:-8]
                if previous.results is not None:
                    self.catalog_list = self.new_catalog_list()
                    self.catalog_results_scroll.set_child(self.catalog_list)
            self.catalog_url = url
            self.catalog_page = page
            self._catalog_source_url = requested_source
            self._catalog_pending_source_url = None
            self._catalog_search_sources.clear()
            self.visit_catalog_path(url, page, requested_source, reset_history, trail, section_title)
            self.render_catalog(page)

        if prepared is not None:
            loaded(prepared)
            return

        self.run_task(lambda: self._catalog_session.load(requested_source or url, url, cancel=token),
                      loaded, _("Loading catalog…"),
                      relevant=lambda: serial == self._catalog_serial, token=token,
                      retry=lambda: self.open_catalog(url, remember, reset_history, source_url,
                                                      trail=trail, section_title=section_title))

    def render_catalog(self, page, *, scroll=0):
        sections = bool(page.entries) and all(entry.catalog_url and not entry.downloads for entry in page.entries)
        self.catalog_section_bar.set_visible(sections)
        self.catalog_section_count.set_label(str(len(page.entries)))
        bind(self.catalog_heading, label=page.title or _("OPDS catalog"))
        bind(self.catalog_heading, tooltip_text=page.title or _("OPDS catalog"))
        self.catalog_content.set_visible_child_name("entries")
        self.catalog_back.set_sensitive(bool(self.catalog_history))
        self.catalog_next.set_sensitive(bool(page.next_url))
        self.update_header()
        self.clear_list(self.catalog_list)
        self.catalog_results_scroll.get_vadjustment().set_value(0)
        self.append_catalog_entries(self.catalog_list, page.entries,
                                    on_done=lambda: self.restore_catalog_scroll(scroll))
        if not page.entries:
            self.catalog_list.append(margins(label(_("There are no books in this section.")), 24))
        self.set_status(_("Catalog loaded. Entries: {count}.").format(count=len(page.entries)))

    def append_catalog_entries(self, target, entries, source_url=None, *, on_done=None):
        serial = self._catalog_serial
        pending = iter(entries)
        owner = self.catalog_list if source_url is not None else None

        def populate():
            if self._closing:
                return GLib.SOURCE_REMOVE
            if serial != self._catalog_serial and not (
                owner is not None and target.is_ancestor(owner)
                and (owner is self.catalog_list or any(view.results is owner for view in self.catalog_history))
            ):
                return GLib.SOURCE_REMOVE
            deadline = GLib.get_monotonic_time() + 4000
            for entry in pending:
                self.append_catalog_entry(target, entry, source_url)
                if GLib.get_monotonic_time() >= deadline:
                    return GLib.SOURCE_CONTINUE
            if on_done is not None:
                on_done()
            return GLib.SOURCE_REMOVE

        if populate():
            GLib.idle_add(populate)

    @staticmethod
    def catalog_section_icon(title):
        # OPDS navigation titles are supplied by the source, independently of the UI locale.
        words = set(re.findall(r"\w+", title.casefold()))
        for icon, names in (
            ("document-open-recent", {"новинки", "новые", "нові", "new", "recent", "latest", "nouvelles"}),
            ("avatar-default", {"авторы", "авторам", "автори", "авторами", "author", "authors", "autoren", "auteurs"}),
            ("view-list", {"серии", "сериям", "серії", "series", "séries", "reihen"}),
            ("view-grid", {"жанры", "жанрам", "жанри", "genres", "subjects", "categories", "topics"}),
            ("user-bookmarks", {"полка", "полиця", "bookshelf", "favorites", "bookmarks", "shelf"}),
        ):
            if words & names:
                return icon + "-symbolic"
        return "folder-symbolic"

    def append_catalog_entry(self, target, entry, source_url, selected=0):
        # Keep the Python wrapper alive for nested search lists owned by GTK.
        if not hasattr(target, "catalog_target"):
            target.catalog_target = True
            self._catalog_targets.add(target)
        grid = bool(entry.downloads and self.catalog_grid.get_active())
        row = Gtk.ListBoxRow(activatable=False)
        row.add_css_class("catalog-entry")
        horizontal = Gtk.Box(spacing=9, margin_top=6, margin_bottom=6, margin_start=10, margin_end=10)
        row.catalog_data = (entry, source_url, None)
        if grid:
            horizontal.set_orientation(Gtk.Orientation.VERTICAL)
        section = entry.catalog_url and not entry.downloads
        if entry.downloads or getattr(entry, "cover_url", None):
            horizontal.append(self.catalog_cover_widget(entry, grid=True) if grid else self.catalog_cover_widget(entry))
        elif section:
            horizontal.append(Gtk.Image(icon_name=self.catalog_section_icon(entry.title), pixel_size=20,
                                        valign=Gtk.Align.CENTER, css_classes=["catalog-section-icon"]))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True,
                      valign=Gtk.Align.CENTER)
        title = label(entry.title, "heading", True)
        title.set_lines(2)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_tooltip_text(entry.title)
        box.append(title)
        if entry.author:
            author = label(entry.author, "dim-label")
            author.set_ellipsize(Pango.EllipsizeMode.END)
            author.set_tooltip_text(entry.author)
            box.append(author)
        if grid:
            title.set_max_width_chars(17)
            title.set_xalign(.5)
            title.set_justify(Gtk.Justification.CENTER)
            if entry.author:
                author.set_max_width_chars(17)
                author.set_xalign(.5)
            box.set_valign(Gtk.Align.FILL)
            box.set_vexpand(True)
        if entry.summary and not grid:
            summary = label(" ".join(entry.summary[:500].split()), "catalog-summary", True)
            summary.add_css_class("dim-label")
            summary.set_lines(2)
            summary.set_ellipsize(Pango.EllipsizeMode.END)
            summary.set_tooltip_text(entry.summary[:500])
            box.append(summary)
        if section:
            horizontal.set_spacing(12)
            margins(horizontal, 0)
            horizontal.append(box)
            horizontal.append(Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"]))
            link = Gtk.Button(child=horizontal, css_classes=["flat", "catalog-section"])
            accessible_label(link, entry.title)
            bind(link, tooltip_text=_("Open section") + " · " + entry.title)
            link.connect("clicked", lambda _button: self.open_catalog(entry.catalog_url, source_url=source_url, section_title=entry.title))
            row.set_focusable(False)
            row.set_child(link)
            target.append(row)
            return
        actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
                              min_children_per_line=1, max_children_per_line=4,
                              column_spacing=5, row_spacing=4, halign=Gtk.Align.START)
        actions.add_css_class("catalog-actions")
        if entry.catalog_url:
            actions.append(button(_("Open section"), lambda _b, url=entry.catalog_url: self.open_catalog(url, source_url=source_url)))
        if entry.downloads:
            chooser = self.append_catalog_download_actions(actions, entry, grid)
            if chooser:
                chooser.set_selected(selected)
            row.catalog_data = (entry, source_url, chooser)
        if not entry.catalog_url and not entry.downloads:
            actions.append(label(_("No supported direct download"), "dim-label", True))
        if grid:
            actions.set_halign(Gtk.Align.CENTER)
            actions.set_valign(Gtk.Align.END)
            actions.set_vexpand(True)
        box.append(actions)
        horizontal.append(box)
        if grid:
            horizontal.catalog_data = row.catalog_data
            self.append_catalog_card(target, horizontal)
            return
        row.set_child(horizontal)
        target.append(row)

    def append_catalog_download_actions(self, actions, entry, grid=False):
        acquisitions = entry.downloads
        formats = [item.label for item in acquisitions]
        chooser = None
        if len(formats) > 1:
            chooser = Gtk.DropDown.new_from_strings(formats)
            accessible_label(chooser, _("File format"))
            actions.append(chooser)
        else:
            actions.append(label(formats[0], "dim-label"))

        def select(read):
            index = chooser.get_selected() if chooser is not None else 0
            if index < len(acquisitions):
                existing = self._catalog_keys.get(acquisition_key(acquisitions[index]))
                if existing:
                    if read:
                        self.open_library_book(existing)
                    return
                self.acquire_book(acquisitions[index], getattr(entry, "cover_url", None), read=read,
                                  alternatives=acquisitions)

        add = button(_("Add to My Books"), lambda _button: select(False), compact=grid, icon="folder-download-symbolic")
        read = button(_("Download and read"), lambda _button: select(True), compact=grid, icon="view-paged-symbolic")
        if chooser is None:
            bind(add, tooltip_text=_("Download {format}").format(format=formats[0]))
        actions.append(add)
        actions.append(read)
        self.attach_catalog_mark(actions, entry, chooser, add, read)
        return chooser

    def catalog_go_back(self, _button):
        if not self.catalog_history:
            return
        view = self.catalog_history.pop()
        self.cancel_catalog_search()
        if self._catalog_token is not None:
            self._catalog_token.cancel()
        self._catalog_serial += 1
        self.catalog_url, self.catalog_page, self._catalog_source_url = view.address, view.page, view.source
        self._catalog_pending_source_url = None
        self.show_catalog_path(view.trail)
        self._catalog_search_sources = set(view.search_sources)
        self._catalog_search_query = view.query
        self._catalog_search_scope_url = view.scope
        if view.results is None:
            self.render_catalog(view.page, scroll=view.scroll)
            return
        self.catalog_list = view.results
        self.catalog_results_scroll.set_child(self.catalog_list)
        self.catalog_search.set_text(view.query)
        self.catalog_search_scope.set_selected(next(
            (index for index, source in enumerate(self.library.catalogs, 1)
             if source["url"] == view.scope), 0,
        ))
        self.catalog_section_bar.set_visible(False)
        bind(self.catalog_heading, label=view.query, tooltip_text=view.query)
        self.catalog_content.set_visible_child_name("entries")
        self.catalog_next.set_sensitive(False)
        self.catalog_back.set_sensitive(bool(self.catalog_history))
        self.update_header()
        self.restore_catalog_scroll(view.scroll)

    def catalog_next_page(self, _button):
        if self.catalog_page and self.catalog_page.next_url:
            self.open_catalog(self.catalog_page.next_url, trail=self.catalog_trail)

    def cancel_catalog_search(self):
        for token in self._catalog_search_tokens:
            token.cancel()
        self._catalog_search_tokens.clear()

    def search_catalog(self, _entry):
        query = self.catalog_search.get_text().strip()
        if not query or not self.library.catalogs:
            return
        scope = self.catalog_search_scope.get_selected()
        sources = self.library.catalogs if scope == 0 else self.library.catalogs[scope - 1:scope]
        if not sources:
            return
        self.cancel_catalog_search()
        if getattr(self, "_catalog_token", None) is not None:
            self._catalog_token.cancel()
        self._catalog_serial += 1
        serial = self._catalog_serial
        self.catalog_page = self.catalog_url = None
        self._catalog_source_url = self._catalog_pending_source_url = None
        self._catalog_search_sources = {source["url"] for source in sources}
        self._catalog_search_query = query
        self._catalog_search_scope_url = sources[0]["url"] if scope else None
        self.catalog_history.clear()
        self.catalog_next.set_sensitive(False)
        self.catalog_back.set_sensitive(False)
        self.search_popover.popdown()
        self.clear_list(self.catalog_list)
        self.catalog_content.set_visible_child_name("entries")
        self.show_catalog_path(())
        self.catalog_section_bar.set_visible(False)
        bind(self.catalog_heading, label=query, tooltip_text=query)
        self.catalog_results_scroll.get_vadjustment().set_value(0)
        self._catalog_result_count = 0
        if self.catalog_split.get_collapsed():
            self.catalog_split.set_show_sidebar(False)
        for source in sources:
            self.search_one_catalog(source["name"], source["url"], query, serial)

    def search_one_catalog(self, name, url, query, serial):
        group = margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), 6)
        group.append(label(name, "heading", True))
        status = label(_("Searching…"), "dim-label", True)
        group.append(status)
        row = Gtk.ListBoxRow(child=group, activatable=False, selectable=False)
        self.catalog_list.append(row)
        token = OperationToken()
        self._catalog_search_tokens.append(token)

        def search():
            try:
                page, address = self._catalog_session.search(url, query, cancel=token)
                return page, address, None
            except Exception as error:
                token.check()
                return None, None, str(error)

        def ready(result):
            page, address, error = result
            if error is not None or not page.entries:
                bind(status, label=error or _("No results found."))
            else:
                # Keep completed matches in arrival order, ahead of pending sources.
                if row.get_index() != self._catalog_result_count:
                    self.catalog_list.remove(row)
                    self.catalog_list.insert(row, self._catalog_result_count)
                self._catalog_result_count += 1
                status.set_visible(False)
                entries = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
                group.append(entries)
                self.append_catalog_entries(entries, page.entries[:30], source_url=url)
            if page is None:
                return
            if page.next_url:
                group.append(button(_("All catalogue results"), lambda _b: self.open_catalog(
                    address, source_url=url, prepared=page, trail=())))
            elif len(page.entries) > 30:
                def expand(control):
                    control.set_visible(False)
                    self.append_catalog_entries(entries, page.entries[30:], source_url=url)

                group.append(button(_("All catalogue results"), expand))

        self.run_task(search, ready, _("Book search") + " · " + name,
                      relevant=lambda: serial == self._catalog_serial, token=token,
                      executor=self._search_executor,
                      on_cancel=lambda: bind(status, label=_("Search cancelled.")))

    def acquire_book(self, acquisition, cover_url=None, *, read=True, alternatives=()):
        from .books import BookError
        from .opds import OPDSError, _book_extension, _book_format

        if read:
            token, serial, navigation = self.begin_book_operation()
        else:
            # Adding several books is independent of navigation and should
            # never cancel a preceding download or a pending local open.
            token, serial, navigation = OperationToken(), None, self._navigation_serial
        catalog_serial = self._catalog_serial
        alternatives = tuple(alternatives)
        description = _("Downloading book…")

        def relevant():
            return not read or serial == self._book_serial

        def in_context():
            return (relevant() and navigation == self._navigation_serial
                    and catalog_serial == self._catalog_serial
                    and self.stack.get_visible_child_name() == "catalogs")

        def retry(selected=acquisition):
            if in_context():
                self.acquire_book(selected, cover_url, read=read, alternatives=alternatives)

        def failed(error):
            if not in_context():
                return True
            if not isinstance(error, (OPDSError, BookError)):
                return False
            chosen = _book_extension(acquisition.mime_type, acquisition.url)
            formats = {_book_format(chosen)} if chosen else set()
            choices = []
            for item in alternatives:
                extension = _book_extension(item.mime_type, item.url)
                if not extension:
                    continue
                family = _book_format(extension)
                if family in formats:
                    continue
                formats.add(family)
                choices.append((extension.lstrip(".").upper(), lambda item=item: retry(item)))
            if not choices:
                return False
            self._show_task_error(description, error, retry, alternatives=choices)
            return True

        known_ids = {item["id"] for item in self.library.books} if read else set()

        def download_and_import():
            path = download_book(acquisition, self.library.downloads_dir, cancel=token)
            try:
                item, book = self.library.import_book_with_content(path, cancel=token)
                self.library.record_acquisition(item["id"], acquisition_key(acquisition))
            finally:
                path.unlink(missing_ok=True)
            return item, book, item["id"] in known_ids

        def ready(result):
            item, book, duplicate = result
            if cover_url and book.cover is None:
                self.remember_catalog_cover(item, cover_url)
            self.refresh_library()
            if not read or not in_context():
                self.set_status(_("The book is ready to read in your library."))
            elif duplicate:
                self.confirm_duplicate(item, book, navigation)
            else:
                self.complete_book(item, book, navigation)

        self.run_task(download_and_import, ready, description,
                      relevant=relevant, on_stale=self.refresh_library,
                      on_error=failed, on_cancel=self.refresh_library, token=token, retry=retry)

    def clear_held_auto_scroll_key(self, *_args):
        self._auto_scroll_space_held = False
        if getattr(self, "_scroll_key", None) and not self.is_active():
            self.stop_strip_scroll()

    def on_key_released(self, _controller, key, _code, _state):
        if key == Gdk.KEY_space:
            self.clear_held_auto_scroll_key()
        elif self._scroll_key and Gdk.keyval_name(key) == self._scroll_key:
            self._scroll_key = None

    def on_key(self, _controller, key, _code, state):
        if self.note_popup is not None:
            if key == Gdk.KEY_Escape:
                self.note_popup.popdown()
                return True
            return False
        modifiers = frozenset(
            name for name, flag in (
                ("control", Gdk.ModifierType.CONTROL_MASK),
                ("shift", Gdk.ModifierType.SHIFT_MASK),
                ("alt", Gdk.ModifierType.ALT_MASK),
                ("super", Gdk.ModifierType.SUPER_MASK),
                ("hyper", Gdk.ModifierType.HYPER_MASK),
                ("meta", Gdk.ModifierType.META_MASK),
            ) if state & flag
        )
        if (key in (Gdk.KEY_c, Gdk.KEY_C) and modifiers == {"control"}
                and self.reading_navigation_has_focus() and self.selected_fixed_text()):
            self.copy_reader_text()
            return True
        if key == Gdk.KEY_Escape and not modifiers:
            if self._accessibility_popup_tick is not None:
                self.accessibility_button.remove_tick_callback(self._accessibility_popup_tick)
                self._accessibility_popup_tick = None
                return True
            if self._mouse_active:
                self.cancel_mouse_gesture()
                return True
            focus_ancestor = self.get_focus()
            while focus_ancestor is not None:
                if isinstance(focus_ancestor, Gtk.Popover) and focus_ancestor.get_visible():
                    focus_ancestor.popdown()
                    return True
                focus_ancestor = focus_ancestor.get_parent()
            for popover in (getattr(self, "_book_actions", None), self.reading_context_popover,
                            self.search_popover, self.reader_tools_popover,
                            self.operation_popover,
                            self.library_controls.get_popover(),
                            self.bookmarks_button.get_popover(),
                            self.page_layout_button.get_popover(), self.auto_scroll_menu.get_popover(),
                            self.main_menu_button.get_popover(), self.accessibility_button.get_popover()):
                if popover is not None and popover.get_visible():
                    popover.popdown()
                    return True
            if (self.stack.get_visible_child_name() == "reader"
                    and self.reader_split.get_collapsed() and self.reader_split.get_show_sidebar()):
                self.reader_split.set_show_sidebar(False)
                return True
            if self.clear_fixed_text_selection():
                return True
            if self.is_fullscreen():
                self.unfullscreen()
                return True
        reading = self.stack.get_visible_child_name() == "reader"
        focus = self.get_focus()
        reading_focus = focus in (self.text_view, self.document_text_view, self.reader_scroll,
                                  self.document_picture, self.document_canvas, self.text_columns,
                                  *(view for _scroll, view in self.extra_text_columns))
        action = shortcut_for(Gdk.keyval_name(key), modifiers, reading=reading,
                              has_book=self.book is not None, reading_focus=reading_focus,
                              settings=self.library.settings)
        if action == "auto-scroll" and key == Gdk.KEY_space:
            if not self.auto_scroll_toggle.get_sensitive() or not self.reading_navigation_has_focus():
                return False
            if self._auto_scroll_space_held:
                return True
            self._auto_scroll_space_held = True
        if (action is None and key == Gdk.KEY_BackSpace and self.reading_navigation_has_focus()
                and modifiers <= {"shift"}):
            return self.visit_history(bool(modifiers))
        if action is None and self.handle_reader_navigation(Gdk.keyval_name(key), modifiers):
            return True
        # Ctrl+Up/Down still move the native text cursor by paragraphs. Observe
        # that manual movement without taking over its selection semantics.
        if (action is None and modifiers == {"control"}
                and key in (Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_KP_Up, Gdk.KEY_KP_Down)
                and self.reading_navigation_has_focus()):
            self.manual_scroll()
        callbacks = {
            "open": self.choose_files,
            "search": self.open_search,
            "preferences": self.show_preferences,
            "accessibility": self.open_accessibility_menu,
            "library": lambda: self.navigate_section("library"),
            "reader": lambda: self.navigate_section("reader"),
            "catalogs": lambda: self.navigate_section("catalogs"),
            "fullscreen": self.toggle_fullscreen,
            "day-night": self.toggle_day_night,
            "toolbar": self.reveal_header_for_keyboard,
            "manual": self.show_manual,
            "shortcuts": self.show_shortcuts,
            "quit": self.close,
            "print": self.show_print_preview,
            "larger": lambda: self.adjust_text_size(1),
            "smaller": lambda: self.adjust_text_size(-1),
            "reset-size": lambda: self.adjust_text_size(0),
            "previous": lambda: self.change_chapter(-1),
            "next": lambda: self.change_chapter(1),
            "contents": lambda: self.reader_split.set_show_sidebar(not self.reader_split.get_show_sidebar()),
            "bookmark": self.add_bookmark,
            "speech": self.toggle_speech,
            "auto-scroll": self.toggle_auto_scroll,
            "stop-speech": self.stop_speech,
        }
        if action is None:
            return False
        callbacks[action]()
        return True

    def sync_tray(self):
        if self.library.settings["close_to_tray"]:
            if self._tray is None:
                self._tray = ReaderTray(self, APP_NAME, APP_ID, _("Open…"), _("Quit application"))
        elif self._tray is not None:
            self._tray.close()
            self._tray = None

    def tray_preference_changed(self, switch, *_args):
        if not self._syncing_preferences and self.save_settings({"close_to_tray": switch.get_active()}):
            self.sync_tray()

    def exit_from_tray(self):
        self._exiting_tray = True
        self.close()

    def on_close(self, _window):
        if self.note_popup is not None:
            self.note_popup.popdown()
        self.flush_statistics()
        self.meter.pause()
        self.pause_auto_scroll()
        self.flush_scroll_speed()
        self.flush_speech_rate_change()
        converter = getattr(self, "_converter_window", None)
        if not self._exiting_tray and converter is not None and getattr(converter, "busy", False):
            self.save_progress()
            self.set_visible(False)
            converter.present()
            converter.reader_hidden = True
            return True
        if not self._exiting_tray and self._tray is not None and self._tray.ready:
            self.save_progress()
            self.set_visible(False)
            return True
        if self._tray is not None:
            self._tray.close()
            self._tray = None
        self.cancel_mouse_gesture()
        self.reading_context_popover.popdown()
        if self.reading_context_popover.get_parent() is not None:
            self.reading_context_popover.unparent()
        self.save_progress()
        self.safe_save()
        if self._status_toast is not None:
            self._status_toast.dismiss()
        GLib.source_remove(self.stats_source)
        self.cancel_sleep_timer()
        self._closing = True
        self.clear_strip()
        self.cancel_page_prefetch()
        self._frames = Frames()
        self.cancel_pending_text_open()
        self.unwatch_reader_layout(self.reader_scroll)
        self.close_narration_ui()
        self.close_shortcut_ui()
        self.close_outline_ui()
        self.close_library_ui()
        self.close_cover_ui()
        self.close_illustration_ui()
        self.close_fixed_links()
        if self._accessibility_popup_tick is not None:
            self.accessibility_button.remove_tick_callback(self._accessibility_popup_tick)
            self._accessibility_popup_tick = None
        self.close_accessibility_ui()
        self.close_page_numbers()
        self.close_immersive()
        self.reset_book_search()
        self.close_tasks()
        converter = getattr(self, "_converter_window", None)
        if converter is not None:
            converter.destroy()
            self._converter_window = None
        self.catalog_history.clear()
        if self._portal_chooser is not None:
            self._portal_chooser.cancel()
        if self._native_chooser is not None:
            self._native_chooser.destroy()
            self._native_chooser = None
        if self.desktop_appearance is not None:
            self.desktop_appearance.close()
        self.close_bookmark_dialogs()
        for window in (self.manual_window, self.shortcuts_window):
            if window is not None:
                window.destroy()
        self.preferences_window.destroy()
        if self._document_resize_source is not None:
            GLib.source_remove(self._document_resize_source)
            self._document_resize_source = None
        self.cancel_restore()
        self.speech.close()
        if self._style_handler is not None:
            self.style_manager.disconnect(self._style_handler)
        if self._style_support_handler is not None:
            self.style_manager.disconnect(self._style_support_handler)
        if self._style_contrast_handler is not None:
            self.style_manager.disconnect(self._style_contrast_handler)
        Gtk.StyleContext.remove_provider_for_display(self.get_display(), self.css)
        self._search_executor.shutdown(wait=False, cancel_futures=True)
        if getattr(self, "_converter_executor", None) is not None:
            self._converter_executor.shutdown(wait=False, cancel_futures=True)
        self.executor.shutdown(wait=False, cancel_futures=True)
        return False
