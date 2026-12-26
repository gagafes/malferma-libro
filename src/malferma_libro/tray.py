"""StatusNotifierItem integration for desktop panels such as XFCE."""
from gi.repository import Gio, GLib

WATCHER = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
MENU = "com.canonical.dbusmenu"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/TrayMenu"
INTERFACES = Gio.DBusNodeInfo.new_for_xml(f"""<node>
  <interface name="{ITEM}">
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
  </interface>
  <interface name="{MENU}">
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{{sv}}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/>
      <arg type="a(ia{{sv}})" direction="out"/>
    </method>
    <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="in"/><arg type="u" direction="in"/>
    </method>
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
  </interface>
</node>""")


class ReaderTray:
    def __init__(self, window, title, icon, open_label, quit_label):
        self.window = window
        self.labels = {1: open_label, 2: quit_label}
        self.properties = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", icon),
            "IconName": GLib.Variant("s", icon),
            "Title": GLib.Variant("s", title),
            "Status": GLib.Variant("s", "Active"),
            "Menu": GLib.Variant("o", MENU_PATH),
            "ItemIsMenu": GLib.Variant("b", False),
        }
        self.connection = window.get_application().get_dbus_connection()
        self.actions_window = None
        self.registrations = []
        self.ready = False
        self.owner = None
        self.watch = 0
        if self.connection is not None:
            self.registrations = [
                self.connection.register_object(ITEM_PATH, INTERFACES.interfaces[0], self.method, self.get_property),
                self.connection.register_object(MENU_PATH, INTERFACES.interfaces[1], self.method, self.get_property),
            ]
            self.watch = Gio.bus_watch_name_on_connection(
                self.connection, WATCHER, Gio.BusNameWatcherFlags.NONE, self.appeared, self.vanished)

    def appeared(self, connection, _name, owner):
        self.owner = owner
        connection.call(
            owner, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (ITEM_PATH,)), None, Gio.DBusCallFlags.NONE, 1500, None,
            self.registered, owner)

    def registered(self, connection, result, owner):
        try:
            connection.call_finish(result)
        except GLib.Error:
            return
        if self.owner == owner:
            self.ready = True

    def vanished(self, *_args):
        self.ready = False
        self.owner = None
        if not self.window.get_visible():
            self.window.present()

    def get_property(self, _connection, _sender, _path, interface, name):
        if interface == ITEM:
            return self.properties.get(name)
        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal")}.get(name)

    def menu_properties(self, identifier, keys):
        props = {"enabled": GLib.Variant("b", True), "visible": GLib.Variant("b", True)}
        if identifier:
            props["label"] = GLib.Variant("s", self.labels[identifier])
        else:
            props["children-display"] = GLib.Variant("s", "submenu")
        return {key: value for key, value in props.items() if not keys or key in keys}

    def activate_action(self, item):
        if self.actions_window is not None:
            self.actions_window.hide()
        if item == 1:
            self.window.present()
        elif item == 2:
            self.window.exit_from_tray()

    def show_context_menu(self):
        # Some hosts delegate presentation through ContextMenu instead of
        # rendering the exported D-Bus menu themselves.
        from gi.repository import Gtk
        from .dialog_ui import style_dialog
        if self.actions_window is None:
            self.actions_window = Gtk.Window(application=self.window.get_application(),
                                            title=self.properties["Title"].get_string(),
                                            resizable=False, hide_on_close=True)
            self.actions_window.set_titlebar(Gtk.HeaderBar())
            style_dialog(self.actions_window, "compact")
            actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                              margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            for identifier, label in self.labels.items():
                button = Gtk.Button(label=str(label))
                button.connect("clicked", lambda _button, item=identifier: self.activate_action(item))
                actions.append(button)
            self.actions_window.set_child(actions)
        self.actions_window.present()

    def method(self, _connection, _sender, _path, interface, name, parameters, invocation):
        values = parameters.unpack()
        if interface == ITEM:
            if name in {"Activate", "SecondaryActivate"}:
                self.window.present()
            elif name == "ContextMenu":
                self.show_context_menu()
            invocation.return_value(None)
        elif name == "GetLayout":
            item, depth, keys = values
            if item not in (0, *self.labels):
                invocation.return_dbus_error("com.canonical.dbusmenu.Error.InvalidMenuItem", "Unknown tray action")
                return

            children = [GLib.Variant("(ia{sv}av)", (key, self.menu_properties(key, keys), []))
                        for key in self.labels] if item == 0 and depth != 0 else []
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (1, (item, self.menu_properties(item, keys), children))))
        elif name == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif name == "GetGroupProperties":
            identifiers, keys = values
            rows = [(item, self.menu_properties(item, keys)) for item in (identifiers or [0, *self.labels])
                    if item == 0 or item in self.labels]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (rows,)))
        elif name == "AboutToShowGroup":
            unknown = [item for item in values[0] if item != 0 and item not in self.labels]
            invocation.return_value(GLib.Variant("(aiai)", ([], unknown)))
        elif name in {"Event", "EventGroup"}:
            events = values[0] if name == "EventGroup" else [values]
            unknown = [event[0] for event in events if event[0] not in (0, *self.labels)]
            invocation.return_value(GLib.Variant("(ai)", (unknown,)) if name == "EventGroup" else None)
            for item, event, *_ in events:
                if event == "clicked" and item in self.labels:
                    self.activate_action(item)
                    if item == 2:
                        break

    def close(self):
        if self.actions_window is not None:
            self.actions_window.destroy()
            self.actions_window = None
        self.ready = False
        self.owner = None
        if self.watch:
            Gio.bus_unwatch_name(self.watch)
            self.watch = 0
        for registration in self.registrations:
            self.connection.unregister_object(registration)
        self.registrations.clear()
