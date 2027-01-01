"""Behavioral navigation tests without importing GTK or opening a display.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from malferma_libro.book_pagination import PageSpan, reference_page_position, reference_page_range
from malferma_libro.books import Book, Chapter
from malferma_libro.pagination import PageNumberMixin, turn_progress
from malferma_libro.immersive import HeaderContext, HeaderVisibility
from malferma_libro.keyboard_navigation import navigation_for, scroll_target
from malferma_libro.keyboard_ui import KeyboardNavigationMixin
from malferma_libro.reading_state import ReadingProgressIndex


class KeyboardCalculationTests(unittest.TestCase):
    def test_arrow_directions_and_keypad_aliases(self):
        for key, action in (("Left", "turn-previous"), ("Right", "turn-next"), ("KP_Left", "turn-previous"), ("KP_Right", "turn-next"), ("Prior", "page-up"), ("Next", "page-down"), ("Up", "line-up"), ("Down", "line-down")):
            with self.subTest(key=key):
                self.assertEqual(navigation_for(key), action)

    def test_modified_native_input_is_preserved(self):
        for modifiers in ({"shift"}, {"alt"}, {"super"}, {"control"}, {"control", "shift"}):
            with self.subTest(modifiers=modifiers):
                self.assertIsNone(navigation_for("Right", modifiers))
        self.assertIsNone(navigation_for("KP_6"))
        self.assertEqual(navigation_for("Home", {"control"}), "book-start")
        self.assertEqual(navigation_for("End", {"control"}), "book-end")

    def test_page_movement_keeps_ten_percent_overlap(self):
        self.assertEqual(scroll_target("page-down", 100, 0, 2000, 500, 40), 550)
        self.assertEqual(scroll_target("page-up", 550, 0, 2000, 500, 40), 100)

    def test_scroll_clamps_to_viewport_bounds(self):
        self.assertEqual(scroll_target("page-down", 1400, 0, 2000, 500, 40), 1500)
        self.assertEqual(scroll_target("line-up", 10, 0, 2000, 500, 40), 0)
        self.assertEqual(scroll_target("end", 0, 10, 100, 200, 40), 10)

    def test_invalid_transient_geometry_does_not_produce_nan(self):
        self.assertEqual(scroll_target("page-down", float("nan"), 0, 1000, 0, -1), 40)
        self.assertEqual(scroll_target("end", 4, 0, float("inf"), 200, 40), 0)
        with self.assertRaises(ValueError):
            scroll_target("unknown", 0, 0, 1000, 100, 40)


class WholeBookPaginationTests(unittest.TestCase):
    def text_index(self, *lengths):
        return ReadingProgressIndex.from_book(Book("Book", "", [Chapter(str(i), "а" * size) for i, size in enumerate(lengths)], "TXT"))

    def test_each_chapter_has_a_reference_page(self):
        index = self.text_index(900, 900, 1800)
        self.assertEqual(reference_page_range(index, 0, 0, 900), PageSpan(1, 1, 3))
        self.assertEqual(reference_page_range(index, 1, 0, 900), PageSpan(2, 2, 3))
        self.assertEqual(reference_page_range(index, 2, 0, 1800), PageSpan(3, 3, 3))

    def test_visible_range_end_is_exclusive(self):
        index = self.text_index(4000)
        self.assertEqual(reference_page_range(index, 0, 1700, 1800), PageSpan(1, 1, 3))
        self.assertEqual(reference_page_range(index, 0, 1700, 1801), PageSpan(1, 2, 3))

    def test_reference_page_seek_includes_empty_chapters_and_clamps(self):
        index = self.text_index(0, 1800, 0, 2200, 0)
        self.assertEqual(reference_page_position(index, 1), (0, 0))
        self.assertEqual(reference_page_position(index, 2), (1, 0))
        self.assertEqual(reference_page_position(index, 3), (2, 0))
        self.assertEqual(reference_page_position(index, 5), (3, 1800))
        self.assertEqual(reference_page_position(index, 99), (4, 0))
        self.assertEqual(reference_page_position(self.text_index(), 1), (0, 0))

    def test_eof_empty_ranges_and_invalid_offsets_are_clamped(self):
        index = self.text_index(3600)
        self.assertEqual(reference_page_range(index, 0, 3600), PageSpan(2, 2, 2))
        self.assertEqual(reference_page_range(index, 99, 999999), PageSpan(2, 2, 2))
        self.assertEqual(reference_page_range(index, -1, -1), PageSpan(1, 1, 2))
        self.assertEqual(reference_page_range(index, 0, 1900, 1500), PageSpan(2, 2, 2))
        self.assertEqual(reference_page_range(self.text_index(), 0, 0), PageSpan(1, 1, 1))

    def test_progress_counts_unicode_characters_not_encoded_bytes(self):
        book = Book("Unicode", "", [Chapter("a", "🙂אа"), Chapter("b", "é")], "TXT")
        index = ReadingProgressIndex.from_book(book)
        self.assertEqual(index.total_chars, 4)
        self.assertEqual(index.percent(1, 0), 75)
        self.assertEqual(index.percent(1, 1), 100)

    def test_fixed_layout_keeps_physical_page_numbers(self):
        book = Book("Scans", "", [Chapter("1", ""), Chapter("2", ""), Chapter("3", "")], "PDF", pdf_document=object())
        index = ReadingProgressIndex.from_book(book)
        self.assertEqual(reference_page_range(index, 1, 99000), PageSpan(2, 2, 3))
        self.assertEqual(index.percent(1, 50000), 50)


class Adjustment:
    """Minimal Gtk.Adjustment protocol; navigation under test is production code."""
    def __init__(self, value=0, upper=2000, page_size=500):
        self.value, self.upper, self.page_size = value, upper, page_size

    def get_value(self):
        return self.value

    def get_lower(self):
        return 0

    def get_upper(self):
        return self.upper

    def get_page_size(self):
        return self.page_size

    def get_step_increment(self):
        return 40

    def set_value(self, value):
        self.value = value


class ReaderHarness(KeyboardNavigationMixin, PageNumberMixin):
    def __init__(self, *, paged=False, value=0, chapter=0):
        self.book = Book("Book", "", [Chapter("First", "а" * 4000), Chapter("Last", "б" * 7000)], "TXT")
        self.paged, self.chapter_index = paged, chapter
        self.library = SimpleNamespace(settings={"page_turn_animation": "smooth"})
        self._turn_scale = None
        self._closing = self._restoring = False
        self._document_ready = True
        self._document_render_pending = False
        self._auto_scroll_tick = None
        self._scroll_key = self._strip_scroll_tick = None
        self._strip = {}
        self.document_scroll_requests = []
        self.focus_allowed = True
        self.adjustment = Adjustment(value)
        self.reader_scroll = SimpleNamespace(get_vadjustment=lambda: self.adjustment)
        self.moves, self.restores, self.positions = [], [], []
        self.jump_targets = []

        self._spread_turns = []
        self.saves = self.manual_scrolls = 0
        self.scroll_intents, self.chapter_intents = [], []
        self.document_position = SimpleNamespace(user_input=lambda geometry, offset: self.positions.append((geometry, offset)))

    def is_paged(self):
        return self.paged

    def turn_scan_half(self, direction):
        return False

    def scan_split_active(self):
        return False

    _reader_layout_key = None
    _reading_spread_size = 1

    def remember_jump(self, chapter, offset):
        self.jump_targets.append((chapter, offset))

    def start_page_transition(self, direction):
        self.last_direction = direction
        self.transitions = getattr(self, "transitions", 0) + 1

    def visible_text_offsets(self):
        start = int(self.adjustment.value)
        return start, min(start + 500, len(self.book.chapters[self.chapter_index].text))

    def reading_navigation_has_focus(self, *, page_arrow=False):
        return self.focus_allowed

    def manual_scroll(self, *, keep_auto_scroll=False):
        self.manual_scrolls += 1
        self.scroll_intents.append(keep_auto_scroll)

    def queue_document_scroll(self, delta, *, cap):
        self.document_scroll_requests.append((delta, cap))

    def display_chapter(self, index, offset, *, auto_scroll=False, save=True):
        self.save_before_turn = save
        self.moves.append((index, offset))
        self.chapter_intents.append(auto_scroll)

    def queue_progress_save(self):
        self.saves += 1

    def restore_position(self, offset):
        self.restores.append(offset)

    def document_geometry(self):
        return "geometry"

    def visible_offset(self):
        return 12345


class ReadingNavigationTests(unittest.TestCase):
    def test_resize_preserves_original_character_across_repeated_wraps(self):
        reader = PageNumberMixin()
        reader.book = True
        reader._closing = reader._restoring = False
        reader.is_paged = lambda: False
        reader._text_geometry = None
        reader._reader_visible_anchor = reader._reader_last_top = 6017
        reader.reader_iter_at_offset = Mock(side_effect=lambda offset: offset)
        reader.text_view = view = Mock()
        reader.reader_scroll = Mock()
        adjustment = reader.reader_scroll.get_vadjustment.return_value
        adjustment.get_value.return_value = 110
        view.get_visible_rect.return_value.y = 100
        view.get_height.return_value = 640
        reader.visible_offset = Mock()
        reader.sync_text_spread = Mock()
        reader.update_progress_label = Mock()
        for width, columns in [(700, 2), (530, 1), (493, 1), (690, 2), (700, 2)]:
            view.get_width.return_value = width
            reader.extra_text_columns = [(Mock(), view)] * (columns - 1)
            chars = width // 10
            reader.visible_offset.return_value = 6017 // chars * chars
            view.get_iter_location.return_value.y = 6017 // chars * 24
            reader.align_resized_text(None)
            reader.remember_text_top()
            reader.reader_iter_at_offset.assert_called_with(6017)
            adjustment.set_value.assert_called_with(10 + 6017 // chars * 24)
            reader.update_progress_label.assert_called_with(6017)
            self.assertFalse(reader._restoring)
        reader.align_resized_text(None)
        self.assertEqual(reader.sync_text_spread.call_count, 5)
        reader.visible_offset.return_value = 9000
        reader.remember_text_top()
        self.assertEqual(reader._reader_visible_anchor, 9000)
        reader._restoring = True
        view.get_width.return_value = 510
        reader.align_resized_text(None)
        self.assertEqual(reader.sync_text_spread.call_count, 5)

    def test_scale_moves_monotonically_without_reconfiguring_bounds(self):
        from unittest.mock import MagicMock
        reader = ReaderHarness()
        reader._turn_tick = 1
        reader._page_scale_handler = 42
        scale = reader.page_scale = MagicMock()
        adjustment = scale.get_adjustment.return_value
        adjustment.get_upper.return_value = 30
        adjustment.get_value.return_value = 8
        reader.set_scale_position(10, 30)
        for t in (0, 0.5, 1):
            reader.advance_turn_scale(turn_progress(t))
        self.assertEqual([call.args[0] for call in adjustment.set_value.call_args_list], [8, 9, 10])
        adjustment.configure.assert_not_called()
        scale.add_tick_callback.assert_not_called()
        self.assertIsNone(reader._turn_scale)

    def test_turn_timing_is_symmetric_and_monotonic(self):
        for frames in (12, 23, 46, 60):
            steps = [turn_progress(i / frames) for i in range(frames + 1)]
            self.assertEqual((steps[0], steps[-1]), (0, 1))
            self.assertTrue(all(a < b for a, b in zip(steps, steps[1:])))
            for a, b in zip(steps, reversed(steps)):
                self.assertAlmostEqual(a + b, 1)
            self.assertLess(steps[1], 0.01)

    def test_disabled_animation_does_not_capture_or_schedule_a_frame(self):
        for mode, system_enabled in (("off", True), ("slow", False)):
            reader = ReaderHarness()
            reader.library.settings["page_turn_animation"] = mode
            reader._turn_tick = None
            reader._turn_picture = Mock()
            reader._page_paintable = Mock()
            reader.reader_surface = Mock()
            reader.reader_surface.get_settings.return_value.get_property.return_value = system_enabled
            PageNumberMixin.start_page_transition(reader, 1)
            reader._page_paintable.get_current_image.assert_not_called()
            reader.reader_surface.add_tick_callback.assert_not_called()

    def test_page_transition_holds_until_ready_and_releases_on_resize(self):
        reader = ReaderHarness()
        reader._turn_tick = None
        reader._turn_paper = "#eeeeee"
        reader._turn_picture = Mock()
        reader._page_paintable = Mock()
        image = reader._page_paintable.get_current_image.return_value
        image.get_intrinsic_width.return_value = 900
        image.get_intrinsic_height.return_value = 700
        surface = reader.reader_surface = Mock()
        surface.get_width.return_value = 900
        surface.get_height.return_value = 700
        clock = surface.get_frame_clock.return_value
        clock.get_frame_time.return_value = 0
        reader._restoring = True
        PageNumberMixin.start_page_transition(reader, 1)
        reader._turn_picture.begin.assert_called_once_with(image, 1, reader._turn_paper)
        tick = surface.add_tick_callback.call_args.args[0]
        self.assertTrue(tick(surface, clock))
        reader._restoring = False
        self.assertTrue(tick(surface, clock))
        clock.get_frame_time.return_value = 190000
        self.assertTrue(tick(surface, clock))
        reader._turn_picture.advance.assert_called_with(0.5)
        clock.get_frame_time.return_value = 380000
        self.assertFalse(tick(surface, clock))
        reader._turn_picture.clear.assert_called_with()
        PageNumberMixin.start_page_transition(reader, -1)
        reader._turn_picture.begin.assert_called_with(image, -1, reader._turn_paper)
        surface.get_height.return_value = 660
        tick = surface.add_tick_callback.call_args.args[0]
        self.assertFalse(tick(surface, clock))
        self.assertIsNone(reader._turn_tick)

    def test_arrows_and_swipes_turn_whole_pages(self):
        reader = ReaderHarness(value=100)
        for key in ("Right", "KP_Right"):
            self.assertTrue(reader.handle_reader_navigation(key, ()))
            self.assertEqual(reader.last_direction, 1)
            self.assertEqual(reader.restores[-1], 600)
            reader.adjustment.value = 600
            self.assertTrue(reader.handle_reader_navigation("Left", ()))
            self.assertEqual(reader.last_direction, -1)
            self.assertEqual(reader.restores[-1], 100)
            reader.adjustment.value = 100
        reader.turn_by_swipe(None, -400, 30)
        self.assertEqual(reader.restores[-1], 600)
        reader.adjustment.value = 600
        reader.turn_by_swipe(None, 400, 0)
        self.assertEqual(reader.restores[-1], 100)
        reader.turn_by_swipe(None, -400, 600)
        self.assertEqual(reader.restores[-1], 100)

    def test_manual_page_navigation_preserves_auto_scroll_intent(self):
        text = ReaderHarness(value=100)
        text.move_reading_spread(1)
        self.assertEqual(text.scroll_intents, [True])
        text = ReaderHarness(value=1500)
        text.move_reading_spread(1)
        self.assertEqual(text.chapter_intents, [True])
        fixed = ReaderHarness(paged=True)
        fixed.move_reading_spread(1)
        self.assertEqual(fixed.chapter_intents, [True])
        self.assertFalse(fixed.save_before_turn)
        self.assertEqual(fixed.saves, 1)

    def test_text_right_at_end_opens_next_chapter_at_top(self):
        reader = ReaderHarness(value=1500)
        reader.handle_reader_navigation("Right", ())
        self.assertEqual(reader.moves, [(1, 0)])
        self.assertEqual(reader.saves, 1)

    def test_text_left_at_start_opens_previous_chapter_at_end(self):
        reader = ReaderHarness(chapter=1)
        reader.handle_reader_navigation("Left", ())
        self.assertEqual(reader.moves, [(0, 4000)])

    def test_fixed_layout_left_and_right_turn_pages_at_any_zoom_position(self):
        for chapter, key, target in ((0, "Right", 1), (1, "Left", 0)):
            with self.subTest(key=key):
                reader = ReaderHarness(paged=True, chapter=chapter, value=800)
                reader.handle_reader_navigation(key, ())
                self.assertEqual(reader.moves, [(target, 0)])
                self.assertEqual(reader.adjustment.value, 800)

    def test_document_boundary_does_not_wrap_to_other_end(self):
        for chapter, key in ((0, "Left"), (1, "Right")):
            reader = ReaderHarness(paged=True, chapter=chapter)
            self.assertTrue(reader.handle_reader_navigation(key, ()))
            self.assertEqual(reader.moves, [])
            self.assertEqual(reader.saves, 0)

    def test_restoring_and_loading_cannot_be_overwritten_by_held_keys(self):
        reader = ReaderHarness()
        reader._restoring = True
        reader.handle_reader_navigation("Right", ())
        self.assertEqual((reader.moves, reader.saves, reader.adjustment.value), ([], 0, 0))
        reader = ReaderHarness(paged=True)
        reader._document_ready = False
        reader.handle_reader_navigation("Down", ())
        self.assertEqual((reader.moves, reader.saves, reader.adjustment.value), ([], 0, 0))

    def test_focus_and_modified_keys_keep_native_behavior(self):
        reader = ReaderHarness()
        reader.focus_allowed = False
        self.assertFalse(reader.handle_reader_navigation("Right", ()))
        reader.focus_allowed = True
        self.assertFalse(reader.handle_reader_navigation("Right", {"shift"}))
        self.assertEqual(reader.manual_scrolls, 0)

    def test_book_end_reaches_actual_last_text_offset(self):
        reader = ReaderHarness()
        reader.handle_reader_navigation("End", {"control"})
        self.assertEqual(reader.moves, [(1, 7000)])
        self.assertEqual(reader.jump_targets, [(1, 7000)])
        self.assertEqual(reader.saves, 1)

    def test_vertical_arrows_scroll_document_pages(self):
        for chapter, key, delta in ((0, "Down", 32.), (1, "Up", -32.)):
            reader = ReaderHarness(paged=True, chapter=chapter)
            reader.handle_reader_navigation(key, ())
            self.assertEqual(reader.moves, [])
            self.assertEqual(reader.document_scroll_requests, [(delta, 96.)])
            self.assertEqual(reader.scroll_intents, [True])


class FocusGuardTests(unittest.TestCase):
    def reader(self):
        return SimpleNamespace(_closing=False, book=object(), stack=SimpleNamespace(get_visible_child_name=lambda: "reader"), _immersive_visible_dialog=lambda: False, get_focus=lambda: None)

    def test_reading_without_explicit_focus_accepts_keys(self):
        self.assertTrue(KeyboardNavigationMixin.reading_navigation_has_focus(self.reader()))

    def test_chooser_or_open_popover_prevents_navigation(self):
        for attribute, value in (("_accessibility_popup_tick", 42), ("_native_chooser", object()), ("_portal_chooser", SimpleNamespace(active=True)), ("search_popover", SimpleNamespace(get_visible=lambda: True))):
            reader = self.reader()
            setattr(reader, attribute, value)
            with self.subTest(attribute=attribute):
                self.assertFalse(KeyboardNavigationMixin.reading_navigation_has_focus(reader))

    def test_reader_arrows_work_across_controls_but_respect_text_entry_and_popups(self):
        reader = KeyboardNavigationMixin()
        reader.__dict__.update(vars(self.reader()))
        reader.reader_scroll = object()
        reader.is_paged = lambda: False
        reader._restoring = False
        reader.move_reading_spread = Mock()
        gtk = SimpleNamespace(**{name: type(name, (), {}) for name in ("Popover", "Editable", "TextView")})
        focus = SimpleNamespace(get_root=lambda: reader, get_parent=lambda: None,
                                is_ancestor=lambda _widget: False)
        reader.get_focus = lambda: focus
        with patch("malferma_libro.keyboard_ui._gtk", return_value=gtk):
            for key, direction in (("Left", -1), ("Right", 1), ("KP_Left", -1)):
                self.assertTrue(reader.handle_reader_navigation(key, ()))
                reader.move_reading_spread.assert_called_with(direction)
            reader.move_reading_spread.reset_mock()
            for key in ("Home", "End", "Page_Up", "Page_Down"):
                self.assertFalse(reader.handle_reader_navigation(key, ()))
            for parent in (gtk.Editable(), gtk.Popover(), gtk.TextView()):
                parent.get_editable = lambda: True
                focus.get_parent = lambda parent=parent: parent
                self.assertFalse(reader.handle_reader_navigation("Right", ()))
            focus.get_parent = lambda: None
            reader.auto_scroll_menu = Mock()
            self.assertFalse(reader.handle_reader_navigation("Down", ()))
            reader.auto_scroll_menu = None
            for section in ("library", "catalogs"):
                reader.stack.get_visible_child_name = lambda section=section: section
                self.assertFalse(reader.handle_reader_navigation("Up", ()))
            reader.move_reading_spread.assert_not_called()

    def test_search_entry_and_toolbar_focus_preserve_their_own_keys(self):
        reader = self.reader()
        reader.reader_scroll = object()
        focus = SimpleNamespace(get_root=lambda: reader, get_parent=lambda: None, is_ancestor=lambda _widget: False)
        reader.get_focus = lambda: focus
        with patch("malferma_libro.keyboard_ui._gtk", return_value=SimpleNamespace(Popover=type("Popover", (), {}))):
            self.assertFalse(KeyboardNavigationMixin.reading_navigation_has_focus(reader))


class ImmersivePolicyTests(unittest.TestCase):
    def test_regular_window_and_pinned_header_stay_visible(self):
        policy = HeaderVisibility()
        active = HeaderContext(fullscreen=True, reading=True, has_book=True)
        for context in (HeaderContext(), replace(active, enabled=False)):
            with self.subTest(context=context):
                self.assertTrue(policy.sync(context, 0))
                self.assertTrue(policy.sync(context, 100))

    def test_immediate_hide_and_reveal_in_both_modes(self):
        for fullscreen in (False, True):
            policy = HeaderVisibility()
            active = HeaderContext(fullscreen=fullscreen, windowed=not fullscreen, reading=True, has_book=True)
            self.assertFalse(policy.sync(active, 0))
            self.assertTrue(policy.motion(1, 36, active, 0))
            self.assertTrue(policy.motion(30, 36, active, 0))
            self.assertFalse(policy.motion(40, 36, active, 0))
            self.assertTrue(policy.keyboard(active, 0))
            self.assertTrue(policy.sync(replace(active, popup=True), 0))
            self.assertFalse(policy.sync(active, 0))
            self.assertTrue(policy.sync(replace(active, reading=False), 0))


if __name__ == "__main__":
    unittest.main()
