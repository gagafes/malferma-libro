import unittest
from unittest.mock import Mock
from gi.repository import GLib
from malferma_libro.tray import ReaderTray, MENU, ITEM

class TrayTests(unittest.TestCase):
    def setUp(self):
        self.window = Mock()
        self.window.get_application.return_value.get_dbus_connection.return_value = None
        self.tray = ReaderTray(self.window, "Reader", "icon", "Открыть", "Закрыть приложение")
        self.reply = Mock()

    def call(self, interface, name, args):
        self.tray.method(None, None, None, interface, name, args, self.reply)

    def test_right_click_shows_actions(self):
        self.tray.show_context_menu = Mock()
        self.call(ITEM, "ContextMenu", GLib.Variant("(ii)", (12, 24)))
        self.tray.show_context_menu.assert_called_once_with()

    def test_panel_reads_and_activates_quit(self):
        self.call(MENU, "GetGroupProperties", GLib.Variant("(aias)", ([1, 2], ["label", "enabled"])))
        rows, = self.reply.return_value.call_args.args[0].unpack()
        self.assertEqual(rows[1], (2, {"label": "Закрыть приложение", "enabled": True}))
        self.call(MENU, "EventGroup", GLib.Variant("(a(isvu))", ([(2, "clicked", GLib.Variant("s", ""), 0)],)))
        self.window.exit_from_tray.assert_called_once_with()
