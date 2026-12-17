"""Controller navigation in the real app window: the selection, the scroll position and the page memory.

The app runs in this process on a fixture prefix (no 7thdroid.sh, no game); a test presses pad
buttons through the same pad_action the controller uses and reads where the selection went. Needs
GTK 3 for Python and a display; skipped without them:

    xvfb-run -a python3 -m unittest tests.test_ui_nav
"""

import base64
import ctypes
import gc
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, HERE)

try:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    GTK = Gtk.init_check()[0]
except (ImportError, ValueError):
    GTK = False

if GTK:
    import app  # noqa: E402
    import ui_gamepad  # noqa: E402
    import ui_gtk  # noqa: E402
    import ui_keyboard  # noqa: E402
    from manager import dlqueue, prefs, workshop  # noqa: E402
    from manager import catalog_store, paths, preview_cache  # noqa: E402
    from test_manager import CATALOG, SETTINGS, write_test_mod  # noqa: E402

# Twelve mods; every third is inactive, so the active list has gaps in the profile's order.
MODS = [("m%02d" % n, "Mod %02d" % n, n % 3 != 0) for n in range(1, 13)]

LIBRARY_ITEM = """
    <InstalledItem>
      <ModID>{id}</ModID>
      <CachedDetails><ID>{id}</ID><Name>{name}</Name><Author>A</Author>
        <LatestVersion><Version>1.0</Version></LatestVersion></CachedDetails>
      <CachePreview></CachePreview><UpdateType>Notify</UpdateType>
      <Versions><InstalledVersion><VersionDetails><Version>1.0</Version></VersionDetails>
        <InstalledLocation>{id}</InstalledLocation></InstalledVersion></Versions>
    </InstalledItem>"""

PROFILE_ITEM = """
    <ProfileItem><ModID>{id}</ModID><Settings /><Name>{name}</Name>
      <Category>Gameplay</Category><IsModActive>{active}</IsModActive></ProfileItem>"""


def build_prefix(root):
    """A prefix with settings, a library of MODS and a profile listing them; returns compatdata."""
    compatdata = os.path.join(root, "compatdata", "123")
    workshop_dir = os.path.join(compatdata, "pfx", "drive_c", "7thDroid", "7thWorkshop")
    mods = os.path.join(compatdata, "pfx", "drive_c", "mods")
    os.makedirs(os.path.join(workshop_dir, "profiles"))
    with open(os.path.join(workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
        f.write(SETTINGS.replace(r"C:\7thDroid\mods", r"C:\mods"))
    for mod_id, name, _active in MODS:
        write_test_mod(os.path.join(mods, mod_id), mod_id, name, "Gameplay")
    with open(os.path.join(workshop_dir, "library.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<Library><Items>%s\n</Items></Library>\n' % "".join(
            LIBRARY_ITEM.format(id=mod_id, name=name) for mod_id, name, _active in MODS))
    with open(os.path.join(workshop_dir, "profiles", "Default.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<Profile><Items>%s\n</Items></Profile>\n' % "".join(
            PROFILE_ITEM.format(id=mod_id, name=name, active="true" if active else "false")
            for mod_id, name, active in MODS))
    return compatdata


if GTK:
    class FixtureApp(app.App):
        """The app with a fixed status instead of `7thdroid.sh --status`."""

        def __init__(self, status):
            self.fixture_status = status
            super().__init__()

        def refresh(self):
            self.status = dict(self.fixture_status)


@unittest.skipUnless(GTK, "needs GTK 3 for Python and a display (xvfb-run)")
class NavigationTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        env = {"SEVENTHDROID_UI_WINDOWED": "1"}
        for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
            env[name] = os.path.join(self.dir, name.lower())
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        prefs.Prefs().set("setup_later", True)  # straight to the menu
        # A queued download must not reach the network: the runner never starts in these tests.
        kick = mock.patch.object(dlqueue.Runner, "kick")
        kick.start()
        self.addCleanup(kick.stop)
        # Nor may a catalog refresh: none starts with the app, and one a test starts gets no answer
        # unless the test gives it one (see hold_catalog_fetch).
        self.catalogs_at_start = app.App.catalogs_at_start  # for the tests of the startup refresh
        for patcher in (mock.patch.object(app.App, "catalogs_at_start"),
                        mock.patch.object(catalog_store, "fetch_url",
                                          side_effect=OSError("no network in tests")),
                        mock.patch.object(preview_cache, "fetch",
                                          side_effect=OSError("no network in tests"))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.compatdata = build_prefix(self.dir)
        ui_gtk.Window.TRANSITION_MS = 0
        self.app = FixtureApp({"installed": True, "compatdata": self.compatdata,
                               "ffnx_state": "current"})
        self.settle()

    def tearDown(self):
        self.app.touch = None  # the gesture goes before its window, so GTK can unhook it cleanly
        gc.collect()
        self.app.win.destroy()
        shutil.rmtree(self.app.fifo_dir, ignore_errors=True)
        self.settle()
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- helpers ------------------------------------------------------------------------------

    def settle(self):
        """Run the main loop until the page is laid out and nothing is left to do."""
        quiet = 0
        deadline = time.monotonic() + 5
        while quiet < 2 and time.monotonic() < deadline:
            busy = False
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
                busy = True
            self.app.win.check_resize()  # a layout waiting for the next frame happens now
            if busy or self.app.settling is not None:
                quiet = 0
                time.sleep(0.004)  # a new page waits for the next frame's layout
            else:
                quiet += 1
                time.sleep(0.001)

    def press(self, *actions):
        for action in actions:
            self.app.pad_action(action)
            self.settle()

    def attach_pad(self):
        """A pad whose events the test writes, read by the window like a real one."""
        reader, self.pad_writer = os.pipe()
        os.set_blocking(reader, False)
        self.addCleanup(os.close, self.pad_writer)
        self.pad = ui_gamepad.Pad("test-pad", reader, "test pad", {})
        self.pad.opened -= 1.0
        self.app.pads.pattern = os.path.join(self.dir, "no-real-pads")
        for found in list(self.app.pads.pads.values()):
            self.app.pads.drop(found)
        self.app.pads.pads[self.pad.path] = self.pad
        self.addCleanup(self.app.pads.drop, self.pad)

    def queue_event(self, event_type, code, value):
        os.write(self.pad_writer, ui_gamepad.EVENT.pack(0, 0, event_type, code, value))

    def event(self, event_type, code, value):
        self.queue_event(event_type, code, value)
        self.app.on_pad(self.pad.fd, None, self.pad)
        self.settle()

    def button_event(self, code, value):
        self.event(ui_gamepad.EV_KEY, code, value)

    def game(self, running):
        with mock.patch.object(self.app.channel, "send") as send:
            self.app.handle({"op": "game", "running": running})
        send.assert_called_once_with("ok")
        self.settle()

    def focus(self):
        return ui_gtk.nav_key(self.app.win.get_focus())

    def scroll(self):
        return self.app.shown["scroller"].get_vadjustment().get_value()

    def bottom(self):
        adjustment = self.app.shown["scroller"].get_vadjustment()
        return adjustment.get_upper() - adjustment.get_page_size()

    def walk(self, action, limit=120):
        """Press ACTION until neither the selection nor the page moves; the keys passed on the way.
        (A press can scroll instead of moving: text between two controls is shown first.)"""
        seen = [self.focus()]
        for _ in range(limit):
            place = self.scroll()
            self.press(action)
            if self.focus() == seen[-1] and self.scroll() == place:
                return seen
            if self.focus() != seen[-1]:
                seen.append(self.focus())
        self.fail("the selection never stopped moving")

    def go_to(self, key, action="down"):
        for _ in range(120):
            if self.focus() == key:
                return
            before = self.focus(), self.scroll()
            self.press(action)
            if (self.focus(), self.scroll()) == before:
                break
        self.fail("%s not reached (at %s)" % (key, self.focus()))

    def tab(self, name):
        names = self.app.tab_names()
        self.app.open_tab(names.index(name))  # as from the header
        self.settle()

    def cache_catalog(self, count=1):
        """The example catalog in the catalog cache (its preview left out: no network), with COUNT
        mods: the example mod and copies named "Example Mod 002" and so on, which sort after it."""
        cache = os.path.join(paths.cache_dir(), "catalogs")
        os.makedirs(cache)
        text = CATALOG.replace("<PreviewImage>https://example.com/preview.png</PreviewImage>", "")
        if count > 1:
            first = text.index("    <Mod>")
            last = text.index("  </Mods>")
            mod = text[first:last]
            copies = [mod.replace("8db9ba1a-99ec-4d07-9341-8f87e4ab07e7", self.mod_id(number))
                         .replace("<Name>Example Mod</Name>", "<Name>Example Mod %03d</Name>" % number)
                      for number in range(2, count + 1)]
            text = text[:last] + "".join(copies) + text[last:]
        with open(os.path.join(cache, "a.xml"), "w", encoding="utf-8") as f:
            f.write(text)
        with open(os.path.join(cache, "index.json"), "w", encoding="utf-8") as f:
            json.dump({"version": catalog_store.INDEX_VERSION,
                       "sources": [{"file": "a.xml", "name": "Example"}]}, f)
        self.app.catalog_cache().load()

    @staticmethod
    def mod_id(number):
        return "8db9ba1a-99ec-4d07-9341-%012d" % number

    def catalog_rows(self):
        """How many mod rows the Catalogs page has built."""
        return len([widget for widget in self.app._controls(self.app.nav_root())
                    if ui_gtk.nav_key(widget).startswith("catalog/")])

    def active_order(self):
        profile = workshop.Workshop(self.compatdata).load().load_profile()
        return [item.mod_id for item in profile.items if item.active]

    # ---- tests --------------------------------------------------------------------------------

    def test_first_visit_selects_the_first_control(self):
        self.assertEqual(self.app.page_key, "menu/Play")
        self.assertEqual(self.focus(), "Play with mods")
        self.press("next_tab")
        self.assertEqual(self.app.page_key, "menu/Downloads")
        self.assertEqual(self.focus(), "Browse catalogs")
        self.press("next_tab")
        self.assertEqual(self.app.page_key, "menu/Manage")
        self.assertEqual(self.focus(), "Update or repair")
        self.press("next_tab")
        self.assertEqual(self.app.page_key, "menu/Settings")
        self.assertEqual(self.focus(), "AutoActiveNewMods")
        self.assertEqual(self.scroll(), 0)

    def test_the_selection_stops_at_both_ends_and_passes_every_control(self):
        self.tab("Settings")
        self.press("up")
        self.assertEqual(self.focus(), "AutoActiveNewMods")
        down = self.walk("down")
        self.assertEqual(down[-1], "ffnx_debug_logging")
        self.assertAlmostEqual(self.scroll(), self.bottom(), delta=1)
        self.press("down")
        self.assertEqual(self.focus(), "ffnx_debug_logging")
        controls = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertEqual(down, controls)  # one line at a time, nothing skipped
        up = self.walk("up")
        self.assertEqual(up, list(reversed(down)))
        self.assertEqual(self.scroll(), 0)  # the first line shows the top of the page

    def test_a_choice_popup_returns_to_its_row_at_the_same_scroll(self):
        self.tab("Settings")
        self.go_to("renderer_backend")
        place = self.scroll()
        self.assertGreater(place, 0)
        self.press("activate")
        self.assertIsNotNone(self.app.popup)
        self.press("down", "activate")  # pick another graphics API
        self.assertIsNone(self.app.popup)
        self.assertEqual(self.focus(), "renderer_backend")
        self.assertEqual(self.scroll(), place)
        self.press("activate", "cancel")  # B closes it the same way
        self.assertEqual(self.focus(), "renderer_backend")
        self.assertEqual(self.scroll(), place)

    def live_sources(self, first, last):
        """The ids from FIRST to LAST that are still sources in the main context."""
        glib = ctypes.CDLL("libglib-2.0.so.0")
        glib.g_main_context_find_source_by_id.restype = ctypes.c_void_p
        glib.g_main_context_find_source_by_id.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        return [n for n in range(first, last + 1) if glib.g_main_context_find_source_by_id(None, n)]

    def next_source_id(self):
        """A source id above every one made so far (a source that is added and removed right away)."""
        source = GLib.timeout_add(1, lambda: False)
        GLib.source_remove(source)
        return source + 1

    def pump_for(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            time.sleep(0.005)

    def test_closing_a_popup_while_its_scrollbar_fades_leaves_no_timer_behind(self):
        """GTK 3 starts a 500 ms timer when an overlay scrollbar shows and removes it when the fade ends;
        destroying the scrolled window mid-fade orphans it, and it fires on freed memory later."""
        self.tab("Settings")
        before = self.next_source_id()
        self.app.choose_value("Many", [(n, "Option %02d" % n) for n in range(60)], 0, lambda value: None,
                              "A list that scrolls")
        self.settle()
        popup = self.app.popup["widget"]
        scrollers = []

        def find(widget):
            if isinstance(widget, Gtk.ScrolledWindow):
                scrollers.append(widget)
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    find(child)
        find(popup)
        self.assertTrue(scrollers)
        scroller = scrollers[0]
        adjustment = scroller.get_vadjustment()
        self.assertGreater(adjustment.get_upper(), adjustment.get_page_size())
        adjustment.set_value(adjustment.get_upper() / 2)  # the scrollbar fades in
        self.pump_for(0.15)  # shown, not yet gone: the fade-out is two seconds off
        self.app.cancel()  # B closes the popup
        self.pump_for(1.2)  # long enough for every timer of the app's own to run out
        gc.collect()
        left = self.live_sources(before, self.next_source_id())
        self.assertEqual(left, [], "timers left running after the popup closed")

    def test_a_tapped_row_is_where_its_popup_returns(self):
        self.tab("Settings")  # the selection is on the first switch, at the top
        target = next(w for w in self.app._controls(self.app.nav_root())
                      if ui_gtk.nav_key(w) == "renderer_backend")
        self.app._reveal(target)  # scrolled there by a finger, not by the pad
        self.settle()
        place = self.scroll()
        self.assertGreater(place, 0)
        self.app._touched()
        target.clicked()  # the tap
        self.settle()
        self.assertIsNotNone(self.app.popup)
        self.app.cancel()  # a tap outside the box
        self.settle()
        self.assertEqual(self.focus(), "renderer_backend")
        self.assertEqual(self.scroll(), place)

    def test_after_a_stick_scroll_the_dpad_starts_from_what_is_on_screen(self):
        self.tab("Settings")
        for _ in range(60):
            self.app.scroll(1.0)  # the right stick
        self.settle()
        place = self.scroll()
        self.assertGreater(place, 300)
        self.press("down")
        focused = self.app.win.get_focus()
        scroller = self.app.shown["scroller"]
        self.assertTrue(self.app._in_view(focused, full=True),
                        (self.focus(), place, self.scroll(), self.app._span(focused, scroller)))
        self.assertNotEqual(self.focus(), "AutoActiveNewMods")
        self.assertEqual(self.scroll(), place)  # no jump back to the old selection
        first = self.focus()
        for _ in range(30):
            self.app.scroll(1.0)
        self.settle()
        self.press("up")
        self.assertTrue(self.app._in_view(self.app.win.get_focus(), full=True))
        self.assertNotEqual(self.focus(), first)

    def test_a_selection_half_off_screen_moves_without_moving_the_page(self):
        self.tab("Settings")
        self.go_to("renderer_backend")
        scroller = self.app.shown["scroller"]
        following = next(w for w in self.app._controls(self.app.nav_root())
                         if ui_gtk.nav_key(w) == "display_index")
        # The stick stopped with the selection's last few pixels showing: the next row is whole,
        # but inside the margin a normal move keeps.
        scroller.get_vadjustment().set_value(self.app._span(following, scroller)[0] - 4)
        self.settle()
        self.assertTrue(self.app._in_view(self.app.win.get_focus()))
        place = self.scroll()
        self.press("down")
        self.assertEqual(self.focus(), "display_index")
        self.assertTrue(self.app._in_view(self.app.win.get_focus(), full=True))
        self.assertEqual(self.scroll(), place)

    def test_coming_back_restores_the_selection_and_the_scroll(self):
        self.go_to("Installed mods")
        self.press("activate")
        self.assertEqual(self.app.page_key, "installed")
        self.assertEqual(self.focus(), "mod/m01")  # the first control on a first visit
        self.press("down", "down", "down", "down", "down", "down")
        here, place = self.focus(), self.scroll()
        self.assertTrue(here.startswith("mod/"))
        self.press("activate")
        self.assertEqual(self.app.page_key, "%s" % here)  # the mod's page: mod/<id>
        self.assertEqual(self.focus(), "toggle")
        self.press("cancel")
        self.assertEqual(self.app.page_key, "installed")
        self.assertEqual((self.focus(), self.scroll()), (here, place))
        self.press("cancel")
        self.assertEqual((self.app.page_key, self.focus()), ("menu/Play", "Installed mods"))
        # Each tab keeps its own place.
        self.tab("Settings")
        self.press("down", "down", "down")
        settings = self.focus()
        self.press("next_tab", "prev_tab")
        self.assertEqual(self.focus(), settings)

    def test_left_and_right_stay_in_a_line_and_up_returns_to_the_same_column(self):
        self.assertEqual(self.focus(), "Play with mods")
        self.press("left")
        self.assertEqual(self.focus(), "Play with mods")
        self.press("right")
        self.assertEqual(self.focus(), "Play without mods")
        self.press("right")
        self.assertEqual(self.focus(), "Play without mods")
        self.press("down")
        below = self.focus()
        self.assertNotIn(below, ("Play with mods", "Play without mods"))
        self.press("left", "right")
        self.assertEqual(self.focus(), below)  # a line of one control
        self.press("up")
        self.assertEqual(self.focus(), "Play without mods")

    def test_the_back_bar_is_below_the_list_and_up_returns_to_the_list_on_screen(self):
        self.app.show_installed()
        self.settle()
        last = self.walk("down")[-1]
        self.assertEqual(last, "back")
        self.assertAlmostEqual(self.scroll(), self.bottom(), delta=1)
        self.press("up")
        self.assertTrue(self.app._in_view(self.app.win.get_focus(), full=True))
        self.assertNotEqual(self.focus(), "back")

    def test_arrows_move_an_active_mod_past_inactive_ones_and_keep_the_selection(self):
        self.app.show_installed()
        self.settle()
        order = self.active_order()
        self.assertEqual(order, ["m01", "m02", "m04", "m05", "m07", "m08", "m10", "m11"])
        self.go_to("mod/m04")
        self.press("right")
        self.assertEqual(self.focus(), "mod/m04/up")
        self.press("activate")  # past m02; the inactive m03 between them doesn't count
        self.assertEqual(self.active_order()[:3], ["m01", "m04", "m02"])
        self.assertEqual(self.focus(), "mod/m04/up")
        self.press("activate")  # to the top: ▲ is off, so the selection moves to ▼
        self.assertEqual(self.active_order()[:3], ["m04", "m01", "m02"])
        self.assertEqual(self.focus(), "mod/m04/down")
        self.press("activate")
        self.assertEqual(self.active_order()[:3], ["m01", "m04", "m02"])
        self.assertEqual(self.focus(), "mod/m04/down")
        # The first row's ▲ is off: Right from the row goes straight to ▼.
        self.press("up", "left", "left")
        self.assertEqual(self.focus(), "mod/m01")
        self.press("right")
        self.assertEqual(self.focus(), "mod/m01/down")
        self.press("down")
        self.assertEqual(self.focus(), "mod/m04/down")  # the same column on the next row

    def test_a_tap_hides_the_ring_and_the_next_press_only_shows_it(self):
        self.tab("Settings")
        self.press("down")
        here = self.focus()
        self.app._touched()
        self.assertFalse(self.app.win.get_style_context().has_class("keynav"))
        self.press("down")
        self.assertEqual(self.focus(), here)
        self.assertTrue(self.app.win.get_style_context().has_class("keynav"))
        self.press("down")
        self.assertNotEqual(self.focus(), here)

    def test_mod_pages_start_on_their_main_action(self):
        # The installed page: the mod's own picture beside its actions, Enable selected.
        folder = os.path.join(self.compatdata, "pfx", "drive_c", "mods", "m01")
        with open(os.path.join(folder, "mod.xml"), encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
            f.write(text.replace("</ModInfo>", "<PreviewFile>preview.gif</PreviewFile></ModInfo>"))
        with open(os.path.join(folder, "preview.gif"), "wb") as f:
            f.write(TINY_GIF)
        self.app.show_mod("m01")
        self.settle()
        self.assertEqual((self.app.page_key, self.focus()), ("mod/m01", "toggle"))
        box, = self.app.media_boxes
        self.assertEqual(box.get_orientation(), Gtk.Orientation.HORIZONTAL)
        self.app.landscape = False
        self.app.relayout(orientation_changed=True)
        self.assertEqual(box.get_orientation(), Gtk.Orientation.VERTICAL)
        # The catalog page: Install first, ahead of the description and the details.
        self.cache_catalog()
        self.app.show_catalog_mod("8db9ba1a-99ec-4d07-9341-8f87e4ab07e7")
        self.settle()
        self.assertEqual(self.focus(), "install")
        self.assertEqual(self.scroll(), 0)

    def test_catalogs_search_first_then_subscriptions_then_the_list(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        self.assertEqual(self.focus(), "search")
        self.press("right")
        self.assertEqual(self.focus(), "filter")
        self.press("right")
        self.assertEqual(self.focus(), "sort")
        self.press("right")
        self.assertEqual(self.focus(), "sort")  # the end of the line
        self.press("down")
        self.assertEqual(self.focus(), "Subscriptions")
        keys = self.walk("down")
        self.assertEqual(keys[-3:], ["Subscriptions",
                                     "catalog/8db9ba1a-99ec-4d07-9341-8f87e4ab07e7", "back"])
        # A new search starts the page afresh.
        self.app.show_catalogs(search="example")
        self.settle()
        self.assertEqual(self.focus(), "search")

    def test_catalogs_load_more_rows_as_the_list_is_read(self):
        self.cache_catalog(150)
        self.app.show_catalogs()
        self.settle()
        self.assertEqual(self.catalog_rows(), 60)
        adjustment = self.app.shown["scroller"].get_vadjustment()
        place = self.bottom()  # the end of what is built: the next rows arrive without moving the page
        adjustment.set_value(place)
        self.settle()
        self.assertEqual(self.catalog_rows(), 120)
        self.assertEqual(self.scroll(), place)
        adjustment.set_value(self.bottom())
        self.settle()
        self.assertEqual(self.catalog_rows(), 150)
        self.assertEqual(self.app.catalog_limit, 150)

    def test_down_reaches_every_catalog_row_and_then_back(self):
        self.cache_catalog(150)
        self.app.show_catalogs()
        self.settle()
        keys = [key for key in self.walk("down", limit=400) if key.startswith("catalog/")]
        self.assertEqual(keys, ["catalog/" + self.mod_id(number) if number > 1
                                else "catalog/8db9ba1a-99ec-4d07-9341-8f87e4ab07e7"
                                for number in range(1, 151)])
        self.assertEqual(self.focus(), "back")

    def test_a_new_search_starts_the_catalog_at_its_first_rows(self):
        self.cache_catalog(150)
        self.app.show_catalogs()
        self.settle()
        self.app.shown["scroller"].get_vadjustment().set_value(self.bottom())
        self.settle()
        self.assertGreater(self.catalog_rows(), 60)
        self.app.show_catalogs(search="example")
        self.settle()
        self.assertEqual(self.catalog_rows(), 60)

    def test_coming_back_to_the_catalog_keeps_the_row_and_the_scroll(self):
        self.cache_catalog(150)
        self.app.show_catalogs()
        self.settle()
        key = "catalog/" + self.mod_id(100)
        self.go_to(key)
        self.settle()
        place = self.scroll()
        self.assertGreater(self.catalog_rows(), 100)
        self.press("activate")
        self.assertEqual(self.app.page_key, "catalog-mod/" + self.mod_id(100))
        self.press("cancel")
        self.assertEqual(self.app.page_key, "catalogs")
        self.assertEqual(self.focus(), key)
        self.assertEqual(self.scroll(), place)

    def entry(self, key="search"):
        return next(widget for widget in self.app._controls(self.app.nav_root())
                    if ui_gtk.nav_key(widget) == key)

    def assert_keyboard_docked_bottom(self):
        """The keyboard ends at the window's bottom edge, with the page directly above it."""
        win = self.app.win
        x, top = self.app.keyboard.translate_coordinates(win, 0, 0)
        bottom = top + self.app.keyboard.get_allocated_height()
        x, page_top = self.app.stack.translate_coordinates(win, 0, 0)
        page_bottom = page_top + self.app.stack.get_allocated_height()
        self.assertEqual(page_bottom, top)
        self.assertEqual(bottom, win.get_allocated_height())

    def test_a_opens_the_keyboard_on_the_catalogs_search(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        self.assertEqual(self.focus(), "search")
        self.press("activate")
        self.assertTrue(self.app.keyboard.is_open())
        self.assert_keyboard_docked_bottom()
        self.assertEqual(self.app.keyboard.focus_name(), "g")
        self.press("left", "down")
        self.assertEqual(self.app.keyboard.focus_name(), "v")
        self.assertFalse(self.app.popup)

    def test_the_hide_key_closes_the_keyboard_on_a_tap(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.app.open_keyboard(entry)
        self.settle()
        row, index = ui_keyboard.by_name("hide")
        self.app.keyboard.buttons[row][index].emit("clicked")
        self.settle()
        self.assertFalse(self.app.keyboard.is_open())
        self.assertIsNone(self.app.keyboard.get_parent())
        self.assertIs(self.app.win.get_focus(), entry)

    def test_a_tap_outside_the_keyboard_closes_it(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.app.open_keyboard(entry)
        self.settle()
        win = self.app.win
        # A tap on the keyboard itself (padding included) leaves it open.
        x, y = self.app.keyboard.translate_coordinates(win, 0, 0)
        self.app._window_pressed(None, 1, x + 10, y + 10)
        self.settle()
        self.assertTrue(self.app.keyboard.is_open())
        # So does a tap on the entry being edited.
        x, y = entry.translate_coordinates(win, 0, 0)
        self.app._window_pressed(None, 1, x + 10, y + 10)
        self.settle()
        self.assertTrue(self.app.keyboard.is_open())
        # Anywhere else closes it and puts the selection back on the entry.
        self.app._window_pressed(None, 1, 10, 100)
        self.settle()
        self.assertFalse(self.app.keyboard.is_open())
        self.assertIsNone(self.app.keyboard.get_parent())
        self.assertIs(self.app.win.get_focus(), entry)

    def test_the_keyboard_types_with_a_and_enter_searches(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.press("activate")
        for name in "abc":
            self.app.keyboard.set_focus_by_name(name)
            self.press("activate")
        self.assertEqual(entry.get_text(), "abc")
        self.press(("hold", "rt", True))
        self.assertFalse(self.app.keyboard.is_open())
        self.assertEqual(self.app.catalog_search, "abc")
        self.assertEqual(self.focus(), "search")

    def test_the_first_key_replaces_the_text_the_keyboard_selected(self):
        self.cache_catalog()
        self.app.show_catalogs(search="example")
        self.settle()
        entry = self.entry()
        self.assertEqual(entry.get_text(), "example")
        self.press("activate")
        self.app.keyboard.set_focus_by_name("q")
        self.press("activate")
        self.assertEqual(entry.get_text(), "q")

    def keyboard_with_ring_hidden(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        self.press("activate")
        self.assertTrue(self.has_keynav())
        self.app._touched()
        self.assertFalse(self.has_keynav())

    def has_keynav(self):
        return self.app.win.get_style_context().has_class("keynav")

    def test_a_tap_on_a_key_leaves_no_key_highlighted(self):
        self.keyboard_with_ring_hidden()
        keyboard = self.app.keyboard
        row, index = ui_keyboard.by_name("k")
        keyboard._clicked(keyboard.buttons[row][index], ui_keyboard.key("k"))
        self.assertEqual(keyboard.focus_name(), "k")
        self.assertFalse(self.has_keynav())  # the CSS draws the cursor only under .keynav

    def test_the_first_pad_press_after_a_tap_only_shows_the_highlight(self):
        self.keyboard_with_ring_hidden()
        keyboard = self.app.keyboard
        self.press("left")
        self.assertEqual(keyboard.focus_name(), "g")
        self.assertTrue(self.has_keynav())
        self.press("left")
        self.assertEqual(keyboard.focus_name(), "f")

    def test_a_after_a_tap_does_not_type_an_unseen_key(self):
        self.keyboard_with_ring_hidden()
        self.press("activate")
        self.assertEqual(self.entry().get_text(), "")
        self.press("activate")
        self.assertEqual(self.entry().get_text(), "g")

    def test_a_held_repeat_key_is_marked_down_until_released(self):
        self.keyboard_with_ring_hidden()
        keyboard = self.app.keyboard
        row, index = ui_keyboard.by_name("backspace")
        button = keyboard.buttons[row][index]
        down = lambda: button.get_style_context().has_class("osk-down")
        keyboard._pressed(button, None, ui_keyboard.key("backspace"))
        self.assertTrue(down())
        keyboard._released(button, None, ui_keyboard.key("backspace"))
        self.assertFalse(down())

    def test_b_closes_the_keyboard_and_restores_selection_and_scroll(self):
        self.cache_catalog(30)
        self.app.show_catalogs()
        self.settle()
        for _ in range(40):
            self.app.scroll(1.0)
        self.settle()
        place = self.scroll()
        self.assertGreater(place, 0)
        entry = self.entry()
        self.app.open_keyboard(entry)
        self.settle()
        self.assertTrue(self.app.keyboard.is_open())
        self.press("cancel")
        self.assertFalse(self.app.keyboard.is_open())
        self.assertEqual(self.focus(), "search")
        self.assertEqual(self.scroll(), place)

    def test_the_keyboard_fits_in_portrait_and_keeps_the_entry_in_view(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.app.win.resize(720, 1080)  # a portrait window, as on the handheld
        self.settle()
        self.app.open_keyboard(entry)
        self.settle()
        self.assertTrue(self.app.keyboard.get_reveal_child())
        self.assert_keyboard_docked_bottom()
        self.assertGreater(self.app.keyboard.get_preferred_height().natural_height,
                           int(self.app.win.get_allocated_height() * 0.3))
        self.assertLessEqual(self.app.keyboard.get_preferred_width().natural_width,
                             self.app.win.get_allocated_width())
        self.assertTrue(self.app._in_view(entry, full=True))
        self.press("cancel")
        self.settle()
        self.assertFalse(self.app.keyboard.is_open())
        self.assertIsNone(self.app.keyboard.get_parent())

    def test_the_other_entries_open_the_keyboard_too(self):
        self.app.show_new_profile()
        self.settle()
        self.assertEqual(self.focus(), "Entry")
        self.press("activate")
        self.assertTrue(self.app.keyboard.is_open())
        self.press("cancel")
        self.app.show_add_subscription()
        self.settle()
        self.assertEqual(self.focus(), "Entry")
        self.press("activate")
        self.assertTrue(self.app.keyboard.is_open())
        self.press("cancel")

    def test_dpad_past_the_entry_does_not_open_the_keyboard(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        self.press("right")
        self.assertEqual(self.focus(), "filter")
        self.assertFalse(self.app.keyboard.is_open())

    def pause(self):
        """Let the search's typing pause run out."""
        deadline = time.monotonic() + 3 * app.SEARCH_PAUSE_MS / 1000
        while time.monotonic() < deadline:
            self.settle()
            time.sleep(0.05)

    def test_the_catalog_list_follows_the_search_as_it_is_typed(self):
        self.cache_catalog(5)
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.press("activate")
        self.assertTrue(self.app.keyboard.is_open())
        self.assertEqual(self.catalog_rows(), 5)
        entry.set_text("Mod 003")
        self.assertEqual(self.catalog_rows(), 5)  # it waits for a pause in the typing
        self.pause()
        self.assertEqual(self.catalog_rows(), 1)
        self.assertTrue(self.app.keyboard.is_open())
        self.assertIs(self.app.win.get_focus(), entry)
        self.assertEqual(self.app.catalog_search, "Mod 003")
        entry.set_text("")
        self.settle()
        self.assertEqual(self.catalog_rows(), 5)  # emptied: all of them at once, no wait
        self.assertTrue(self.app.keyboard.is_open())

    def test_the_clear_icon_brings_the_whole_list_back(self):
        self.cache_catalog(5)
        self.app.show_catalogs(search="Mod 003")
        self.settle()
        self.assertEqual(self.catalog_rows(), 1)
        entry = self.entry()
        entry.clear_button.clicked()
        self.settle()
        self.assertEqual(self.catalog_rows(), 5)
        self.assertEqual(self.app.catalog_search, "")

    def test_a_search_over_a_long_list_starts_at_its_first_rows(self):
        self.cache_catalog(150)
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        entry.set_text("Mod")
        self.pause()
        self.assertEqual(self.catalog_rows(), 60)
        entry.set_text("")
        self.settle()
        self.assertEqual(self.catalog_rows(), 60)

    def test_the_filter_icon_is_tinted_while_a_filter_is_on(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        button = self.entry("filter")
        self.assertFalse(button.get_style_context().has_class("on"))
        self.app.catalog_category = "Textures"
        self.app.show_catalogs()
        self.settle()
        self.assertTrue(self.entry("filter").get_style_context().has_class("on"))

    def test_the_clear_icon_is_big_enough_to_tap(self):
        self.cache_catalog()
        self.app.show_catalogs(search="a")
        self.settle()
        button = self.entry().clear_button
        self.assertGreaterEqual(min(button.get_allocated_width(), button.get_allocated_height()),
                                self.app.px(70))
        self.assertLess(abs(button.get_allocated_width() - button.get_allocated_height()),
                        self.app.px(6))  # square
        self.assertNotIn(button, self.app._controls(self.app.nav_root()))

    def test_the_clear_icon_shows_only_with_text_and_clears_it(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.assertFalse(entry.clear_visible)
        entry.set_text("abc")
        self.settle()
        self.assertTrue(entry.clear_visible)
        button = entry.clear_button
        self.assertTrue(button.get_visible())
        self.assertTrue(button.get_allocated_width() > 0)
        button.clicked()
        self.settle()
        self.assertEqual(entry.get_text(), "")
        self.assertFalse(entry.clear_visible)
        self.assertFalse(entry.clear_button.get_visible())
        self.assertFalse(self.app.keyboard.is_open())

    def test_shift_caps_backspace_space_and_the_cursor_keys(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        entry = self.entry()
        self.press("activate")
        self.app.keyboard.set_focus_by_name("a")
        self.press(("hold", "lt", True), "activate", ("hold", "lt", False))
        self.assertEqual(entry.get_text(), "A")
        self.press("x")
        self.assertEqual(entry.get_text(), "")
        self.app.keyboard.set_focus_by_name("1")
        self.press(("hold", "lt", True), "activate", ("hold", "lt", False))
        self.assertEqual(entry.get_text(), "!")
        self.press("y")
        self.assertEqual(entry.get_text(), "! ")
        self.press("l3")
        self.app.keyboard.set_focus_by_name("b")
        self.press("activate", "l3")
        self.assertEqual(entry.get_text(), "! B")
        self.press(("hold", "lb", True), ("hold", "rb", True))
        self.assertEqual(entry.get_text(), "! B")
        self.press("cancel")

    # ---- downloads ----------------------------------------------------------------------------

    def queue(self):
        return self.app.queue()

    def add_download(self, mod_id, state="queued"):
        item, _added = self.queue().add(mod_id, mod_id.upper(), "2.0", "full", "%s.iro" % mod_id)
        if state == "downloading":
            self.queue().claim_next()
        elif state == "installing":
            self.queue().claim_next()
            self.queue().begin_install(item.id)
        elif state == "paused":
            self.queue().pause(item.id)
        elif state == "failed":
            self.queue().fail(item.id, "no network")
        elif state == "cancelled":
            self.queue().cancel(item.id)
        return item

    def reset_queue(self):
        """A new, empty queue (the saved file goes too)."""
        folder = self.queue().folder
        self.app.dlq = None
        if os.path.exists(os.path.join(folder, "temp", "queue.json")):
            os.remove(os.path.join(folder, "temp", "queue.json"))

    def control_keys(self):
        return [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]

    def texts(self):
        found = []

        def walk(widget):
            if isinstance(widget, Gtk.Label):
                found.append(widget.get_text())
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    walk(child)

        walk(self.app.nav_root())
        return found

    def test_the_downloads_tab_sits_between_play_and_manage(self):
        self.assertEqual(self.app.tab_names(), ["Play", "Downloads", "Manage", "Settings", "Logs"])

    def test_the_downloads_tab_is_empty_at_first(self):
        self.tab("Downloads")
        self.assertEqual(self.app.page_key, "menu/Downloads")
        self.assertIn("No downloads", self.texts())
        self.assertEqual(self.control_keys(), ["Browse catalogs"])

    def test_each_state_has_its_buttons(self):
        expected = {
            "queued": ["pause", "cancel"],
            "downloading": ["pause", "cancel"],
            "paused": ["resume", "cancel"],
            "failed": ["retry", "clear"],
            "cancelled": ["retry", "clear"],
            "done": [],
        }
        for state, buttons in expected.items():
            with self.subTest(state=state):
                self.reset_queue()
                item = self.add_download("a", "queued" if state == "done" else state)
                if state == "done":
                    self.queue().claim_next()
                    self.queue().finish(item.id)
                self.tab("Downloads")
                keys = [key for key in self.control_keys() if key.startswith("download/%s/" % item.id)]
                self.assertEqual(keys, ["download/%s/%s" % (item.id, name) for name in buttons])

    def test_an_installing_download_cannot_be_stopped(self):
        item = self.add_download("a", "installing")
        self.tab("Downloads")
        self.assertEqual([k for k in self.control_keys() if k.startswith("download/")], [])
        self.assertTrue(self.queue().installing())
        self.assertFalse(self.queue().pause(item.id))

    def test_a_running_download_updates_its_bar_without_rebuilding_the_page(self):
        item = self.add_download("a", "downloading")
        self.queue().progress(item.id, 512, 2048)
        self.tab("Downloads")
        page = self.app.shown["page"]
        self.queue().progress(item.id, 1024, 2048)
        self.app.queue_progress(item.id)
        self.settle()
        self.assertIs(self.app.shown["page"], page)
        self.assertEqual(self.app.dl_widgets[item.id]["bar"].get_fraction(), 0.5)

    def test_pause_then_resume_from_the_controller_keeps_the_selection_on_the_row(self):
        item = self.add_download("a")
        self.tab("Downloads")
        self.go_to("download/%s/pause" % item.id)
        self.press("activate")
        self.assertEqual(self.queue().get(item.id).state, "paused")
        self.assertEqual(self.focus(), "download/%s/resume" % item.id)
        self.press("activate")
        self.assertEqual(self.queue().get(item.id).state, "queued")
        self.assertEqual(self.focus(), "download/%s/pause" % item.id)

    def test_arrows_reorder_downloads_and_the_selection_follows_the_row(self):
        first, second, third = (self.add_download(name) for name in ("a", "b", "c"))
        self.tab("Downloads")
        self.go_to("download/%s/down" % first.id)
        self.press("activate")
        self.assertEqual([i.mod_id for i in self.queue().items()], ["b", "a", "c"])
        self.assertEqual(self.focus(), "download/%s/down" % first.id)
        self.press("activate")  # to the bottom: the selection moves to its other arrow
        self.assertEqual([i.mod_id for i in self.queue().items()], ["b", "c", "a"])
        self.assertEqual(self.focus(), "download/%s/up" % first.id)

    def test_clear_finished_and_clear_one(self):
        done = self.add_download("a", "cancelled")
        failed = self.add_download("b", "failed")
        self.tab("Downloads")
        self.go_to("download/clear")
        self.press("activate")
        self.assertEqual([i.id for i in self.queue().items()], [failed.id])
        self.press("up", "right")
        self.assertEqual(self.focus(), "download/%s/clear" % failed.id)
        self.press("activate")
        self.assertEqual(self.queue().items(), [])
        self.assertNotIn(done.id, [i.id for i in self.queue().items()])

    def test_the_downloads_tab_badge_counts_active_downloads(self):
        self.assertEqual(self.app.tab_badges(), {})
        self.add_download("a")
        self.add_download("b", "failed")
        self.settle()
        self.assertEqual(self.app.tab_badges(), {"Downloads": "1 !"})
        labels = [w.get_text() for w in self.app.tab_buttons[1].get_child().get_children()]
        self.assertEqual(labels, ["Downloads", "1 !"])

    def example_mod(self):
        return "8db9ba1a-99ec-4d07-9341-8f87e4ab07e7"

    def test_installing_from_the_catalog_queues_the_mod_and_the_page_shows_it(self):
        self.cache_catalog()
        self.app.show_catalog_mod(self.example_mod())
        self.settle()
        self.press("activate")  # the main action: Install
        item = self.queue().for_mod(self.example_mod())
        self.assertEqual(item.state, "queued")
        self.assertEqual(self.app.page_key, "catalog-mod/%s" % self.example_mod())
        self.assertEqual(self.app.catalog_button[1].get_label(), "Queued · View downloads")
        self.press("activate")
        self.assertEqual(self.app.page_key, "menu/Downloads")

    def test_install_with_required_mods_queues_the_requirement_first(self):
        self.cache_catalog(count=2)
        path = os.path.join(paths.cache_dir(), "catalogs", "a.xml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("bdd7d71d-8ffd-4aa5-93c1-bf5ae182ad66", self.mod_id(2)))
        self.app.catalog_cache_store = None
        self.app.catalog_cache().load()
        self.app.show_catalog_mod(self.example_mod())
        self.settle()
        self.assertIn("install-with-requirements", self.control_keys())
        self.go_to("install-with-requirements")
        self.press("activate")
        self.assertEqual([i.mod_id for i in self.queue().items()], [self.mod_id(2), self.example_mod()])
        self.assertNotIn("install-with-requirements", self.control_keys())  # all queued now

    def test_the_gates_refuse_while_downloads_are_active_and_allow_paused_ones(self):
        item = self.add_download("a")
        self.assertTrue(self.app.queue_busy())
        self.assertIn("Mods are being downloaded", " ".join(self.texts()))
        self.app.start_task(["--install-ffnx"])
        self.assertIsNone(self.app.task)
        self.queue().pause(item.id)
        self.assertFalse(self.app.queue_busy())

    def test_the_pad_does_nothing_while_the_game_runs(self):
        self.attach_pad()
        before = self.focus(), self.app.tab_index
        self.game(True)
        with mock.patch.object(self.app, "pad_action") as action:
            for code in (ui_gamepad.BTN_SOUTH, ui_gamepad.BTN_EAST, ui_gamepad.BTN_TR):
                self.button_event(code, 1)
                self.button_event(code, 0)
            self.event(ui_gamepad.EV_ABS, ui_gamepad.ABS_HAT0Y, 1)
            self.event(ui_gamepad.EV_ABS, ui_gamepad.ABS_RY, 32767)
            self.app.pad_tick()
        action.assert_not_called()
        self.assertEqual((self.focus(), self.app.tab_index), before)

    def test_a_key_capture_gets_nothing_while_the_game_runs(self):
        self.attach_pad()
        seen = []
        self.app.pad_capture = lambda *event: seen.append(event)
        self.game(True)
        self.button_event(ui_gamepad.BTN_SOUTH, 1)
        self.assertEqual(seen, [])

    def test_the_pad_works_at_once_after_the_game_when_nothing_is_held(self):
        self.attach_pad()
        self.game(True)
        self.game(False)
        with mock.patch.object(self.app, "pad_action") as action:
            self.button_event(ui_gamepad.BTN_SOUTH, 1)
        action.assert_called_once_with("activate")

    def test_a_button_held_across_the_exit_does_nothing_until_pressed_again(self):
        self.attach_pad()
        self.game(True)
        self.button_event(ui_gamepad.BTN_SOUTH, 1)
        self.game(False)
        with mock.patch.object(self.app, "pad_action") as action:
            self.button_event(ui_gamepad.BTN_EAST, 1)
            self.button_event(ui_gamepad.BTN_EAST, 0)
            self.button_event(ui_gamepad.BTN_SOUTH, 0)
            action.assert_not_called()
            self.button_event(ui_gamepad.BTN_SOUTH, 1)
        action.assert_called_once_with("activate")

    def test_a_press_still_unread_at_the_exit_does_nothing(self):
        self.attach_pad()
        self.game(True)
        self.queue_event(ui_gamepad.EV_KEY, ui_gamepad.BTN_SOUTH, 1)
        with mock.patch.object(self.app, "pad_action") as action:
            self.game(False)
            self.app.on_pad(self.pad.fd, None, self.pad)
            self.button_event(ui_gamepad.BTN_SOUTH, 0)
        action.assert_not_called()

    def test_a_direction_held_across_the_exit_does_not_repeat(self):
        self.attach_pad()
        self.game(True)
        self.event(ui_gamepad.EV_ABS, ui_gamepad.ABS_HAT0Y, 1)
        self.game(False)
        self.pad.mapper.next_repeat = 0
        with mock.patch.object(self.app, "pad_action") as action:
            self.app.pad_tick()
            self.event(ui_gamepad.EV_ABS, ui_gamepad.ABS_HAT0Y, 0)
            action.assert_not_called()
            self.event(ui_gamepad.EV_ABS, ui_gamepad.ABS_HAT0Y, 1)
        action.assert_called_once_with("down")

    def test_a_pad_that_goes_away_while_held_does_not_keep_input_off(self):
        self.attach_pad()
        self.game(True)
        self.button_event(ui_gamepad.BTN_SOUTH, 1)
        self.game(False)
        with mock.patch.object(self.pad, "read", side_effect=OSError("gone")):
            self.app.on_pad(self.pad.fd, None, self.pad)
        self.assertIsNone(self.app.pad_gate)

    def test_the_game_op_leaves_the_progress_page_shown(self):
        with mock.patch.object(self.app.channel, "send"):
            self.app.handle({"op": "progress_begin", "title": "FINAL FANTASY VII"})
        self.game(True)
        self.assertTrue(self.app.progress["shown"])
        self.game(False)
        self.assertTrue(self.app.progress["shown"])
        self.app.stop_progress()

    def test_a_task_that_dies_without_reporting_the_exit_gives_the_pad_back(self):
        self.attach_pad()
        self.game(True)
        self.app.task, self.app.task_args = 12345, ["--play"]
        self.app.on_task_done(12345, 9)
        self.settle()
        self.assertIsNone(self.app.pad_gate)

    def test_play_is_not_gated_by_the_queue_in_start_task(self):
        self.add_download("a")
        with mock.patch.object(app.subprocess, "Popen", side_effect=OSError("no bash")) as popen:
            self.app.start_task(["--play"])
        popen.assert_called_once()

    def test_play_without_downloads_or_problems_starts_at_once(self):
        with mock.patch.object(self.app, "start_play") as start:
            self.app.play()
        start.assert_called_once_with(False)

    def test_play_asks_while_downloads_are_still_to_come(self):
        item = self.add_download("a", "downloading")
        with mock.patch.object(self.app, "start_play") as start:
            self.app.play()
            self.settle()
            start.assert_not_called()
            self.assertEqual(self.control_keys(), ["Play anyway", "Pause downloads and play", "Cancel"])
            self.press("right", "activate")  # Pause downloads and play
        start.assert_called_once_with(False)
        self.assertEqual(self.queue().requested(item.id), "pause")

    def test_play_anyway_and_cancel_on_the_confirm_page(self):
        self.add_download("a")
        with mock.patch.object(self.app, "start_play") as start:
            self.app.play()
            self.settle()
            self.press("cancel")
            start.assert_not_called()
            self.assertEqual(self.app.page_key, "menu/Play")
            self.app.play()
            self.settle()
            self.press("activate")
        start.assert_called_once_with(False)

    def test_play_is_blocked_while_a_mod_is_installing(self):
        self.add_download("a", "installing")
        with mock.patch.object(self.app, "start_play") as start:
            self.app.play()
            self.settle()
        start.assert_not_called()
        self.assertIn("Try again in a moment.", self.texts())

    def test_play_without_mods_is_never_gated(self):
        self.add_download("a", "installing")
        with mock.patch.object(self.app, "start_play") as start:
            self.app.play(vanilla=True)
        start.assert_called_once_with(True)

    def test_play_lists_the_problems_of_active_mods(self):
        problem = {"kind": "missing", "mod_id": "m01", "other_id": "x", "name": "Mod 01",
                   "needed": "Mod X", "text": "Mod 01 needs Mod X, which is not installed."}
        with mock.patch.object(workshop.Workshop, "launch_problem_entries", return_value=[problem]), \
                mock.patch.object(self.app, "start_play") as start:
            self.app.play()
            self.settle()
            start.assert_not_called()
            self.assertIn("Mod 01 needs Mod X, which is not installed.", self.texts())
            self.assertEqual(self.control_keys(), ["Play anyway", "Cancel"])  # no downloads: no pause
            self.queue().add("x", "Mod X", "1", "full", "x.iro")
            self.app.play()
            self.settle()
            self.assertIn("Mod 01 needs Mod X, which is queued for download.", self.texts())

    # ---- the tab strip ------------------------------------------------------------------------

    def test_the_tabs_collapse_to_a_pill_only_when_they_do_not_fit(self):
        window = self.app
        window.fit_tabs(window.win.get_allocated_width() * 4, 20)
        self.assertTrue(window.tab_scroller.get_visible())
        self.assertFalse(window.pill_slot.get_visible())
        window.fit_tabs(300, 20)
        self.assertFalse(window.tab_scroller.get_visible())
        self.assertTrue(window.pill_slot.get_visible())
        self.assertTrue(window.title_holder.get_visible())

    def collapse(self):
        """Make the tab strip too wide for any window, so every layout shows the pill."""
        patcher = mock.patch.object(ui_gtk.Window, "TAB_SPACING", 600)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app.relayout()
        self.settle()
        self.assertTrue(self.app.pill_slot.get_visible())

    def test_the_pill_names_the_current_tab_and_lists_them_all(self):
        self.collapse()
        self.press("next_tab")  # Downloads
        names = [w.get_text() for w in self.app.tab_pill.get_child().get_children()]
        self.assertEqual(names, ["Downloads", "▾"])
        self.app.tab_pill.clicked()
        self.settle()
        self.assertIsNotNone(self.app.popup)
        self.assertEqual(self.control_keys(), ["tab/%s" % n for n in self.app.tab_names()])
        self.assertEqual(self.focus(), "tab/Downloads")
        self.assertIn("✓", self.texts())
        self.press("down", "activate")  # Manage
        self.assertIsNone(self.app.popup)
        self.assertEqual(self.app.page_key, "menu/Manage")

    def test_up_from_the_top_of_a_page_reaches_the_pill_and_down_leaves_it(self):
        self.collapse()
        self.assertEqual(self.focus(), "Play with mods")
        self.press("up")
        self.assertIs(self.app.win.get_focus(), self.app.tab_pill)
        self.press("activate")
        self.assertIsNotNone(self.app.popup)
        self.press("cancel")
        self.assertIsNone(self.app.popup)
        self.assertIs(self.app.win.get_focus(), self.app.tab_pill)
        self.press("down")
        self.assertEqual(self.focus(), "Play with mods")

    def test_side_by_side_tabs_are_not_a_pill_for_up(self):
        self.app.fit_tabs(self.app.win.get_allocated_width() * 4, 20)
        self.press("up")
        self.assertEqual(self.focus(), "Play with mods")

    def test_the_pill_shows_a_badge_when_another_tab_has_one(self):
        self.add_download("a")
        self.collapse()
        texts = [w.get_text() for w in self.app.tab_pill.get_child().get_children()]
        self.assertEqual(texts, ["Play", "1", "▾"])


    # ---- 7thdroid.log ---------------------------------------------------------------------------

    def test_reset_log_empties_an_old_log_and_creates_a_missing_one(self):
        path = os.path.join(paths.state_dir(), "7thdroid.log")
        shutil.rmtree(paths.state_dir(), ignore_errors=True)
        app.reset_log()
        self.assertEqual(os.path.getsize(path), 0)
        with open(path, "w", encoding="utf-8") as f:
            f.write("last session\n")
        app.reset_log()
        self.assertEqual(os.path.getsize(path), 0)

    def test_tasks_write_to_7thdroid_log(self):
        self.assertEqual(os.path.basename(self.app.task_log()), "7thdroid.log")

    # ---- View logs ------------------------------------------------------------------------------

    def write_state_log(self, name, text, when):
        folder = paths.state_dir()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.utime(path, (when, when))

    def test_view_logs_lists_the_runs_and_the_files_of_the_selected_one(self):
        self.write_state_log("install.log", "installing\n", 1_800_000_000)
        self.write_state_log("launch.log", "launching\n", 1_800_000_500)
        self.tab("Logs")
        self.assertIn("View logs", [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())])
        self.app.show_logs()
        self.settle()
        keys = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertEqual(keys[:2], ["run0", "run1"])
        self.assertIn("Launch log", keys)  # the newest run is selected first
        self.assertNotIn("Install or update log", keys)
        self.app.show_logs(1)
        self.settle()
        keys = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertIn("Install or update log", keys)
        self.assertNotIn("Launch log", keys)

    def test_a_log_opens_and_back_returns_to_the_same_run(self):
        self.write_state_log("install.log", "installing\n", 1_800_000_000)
        self.write_state_log("launch.log", "launching\n", 1_800_000_500)
        self.app.show_logs(1)
        self.settle()
        run = self.app.log_runs()[1]
        self.app.show_log(run.entries[0], 1)
        self.settle()
        self.press("cancel")
        self.assertIn("Install or update log",
                      [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())])

    # ---- Clear logs -----------------------------------------------------------------------------

    def test_clear_logs_asks_first_and_then_removes_only_7thdroids_logs(self):
        self.write_state_log("install.log", "installing\n", 1_800_000_000)
        self.write_state_log("launch.log", "launching\n", 1_800_000_500)
        keep = os.path.join(self.dir, "a-bundle.zip")
        with open(keep, "w") as f:
            f.write("saved bundle")
        self.tab("Logs")
        self.assertIn("Clear logs", [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())])
        self.app.confirm_clear_logs()
        self.settle()
        text = "\n".join(self.texts())
        self.assertIn("Clear the logs?", text)
        self.assertIn("Task logs", text)
        self.assertIn("not touched", text)
        self.assertTrue(os.path.exists(os.path.join(paths.state_dir(), "install.log")))  # nothing is gone yet
        self.assertEqual(self.focus(), "Cancel")  # the safe button has the focus
        self.press("cancel")
        self.assertTrue(os.path.exists(os.path.join(paths.state_dir(), "launch.log")))
        self.app.confirm_clear_logs()
        self.settle()
        self.app.clear_logs()
        self.settle()
        self.assertIn("Logs cleared", "\n".join(self.texts()))
        self.assertFalse(os.path.exists(os.path.join(paths.state_dir(), "install.log")))
        self.assertFalse(os.path.exists(os.path.join(paths.state_dir(), "launch.log")))
        self.assertTrue(os.path.exists(keep))
        self.tab("Logs")
        keys = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertNotIn("Clear logs", keys)  # nothing left to clear
        self.assertNotIn("View logs", keys)


    # ---- Back ---------------------------------------------------------------------------------
    #
    # B and the Back button return to the page the user came from (lib/ui_history.py).

    def open(self, show, *args):
        show(*args)
        self.settle()

    def assert_page(self, key):
        self.assertTrue(self.app.on_entry, "a page that is not an entry is on screen: %s" % self.texts())
        self.assertEqual(self.app.page_key, key)

    def history_keys(self):
        return [entry.key for entry in self.app.history.entries]

    def catalog_for(self, mod_id):
        """A cached catalog whose one mod has MOD_ID."""
        with mock.patch.object(sys.modules[__name__], "CATALOG",
                               CATALOG.replace("8db9ba1a-99ec-4d07-9341-8f87e4ab07e7", mod_id)):
            self.cache_catalog()

    def test_back_from_a_catalog_page_returns_to_the_mod_it_was_opened_from(self):
        self.catalog_for("m01")
        self.go_to("Installed mods")
        self.press("activate")
        self.assert_page("installed")
        self.go_to("mod/m01")
        self.press("activate")
        self.assert_page("mod/m01")
        self.go_to("Catalog page")
        self.press("activate")
        self.assert_page("catalog-mod/m01")
        self.press("cancel")
        self.assert_page("mod/m01")
        self.assertEqual(self.focus(), "Catalog page")
        self.press("cancel")
        self.assert_page("installed")
        self.assertEqual(self.focus(), "mod/m01")
        self.press("cancel")
        self.assert_page("menu/Play")
        self.assertEqual(self.focus(), "Installed mods")

    def test_the_same_catalog_page_opened_from_catalogs_returns_to_catalogs(self):
        self.catalog_for("m01")
        self.open(self.app.show_catalogs)
        self.open(self.app.show_catalog_mod, "m01")
        self.press("cancel")
        self.assert_page("catalogs")

    def test_a_link_to_a_page_already_visited_unwinds_to_it(self):
        self.catalog_for("m01")
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.show_catalog_mod, "m01")
        self.go_to("Open Installed mods")
        self.press("activate")
        self.assert_page("installed")
        self.assertEqual(self.history_keys(), ["menu/Play", "installed"])
        self.press("cancel")
        self.assert_page("menu/Play")

    def test_showing_a_page_again_adds_nothing(self):
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.go_to("toggle")
        self.press("activate")
        self.assertEqual(self.history_keys(), ["menu/Play", "installed", "mod/m01"])

    def view_downloads(self):
        self.cache_catalog()
        mod_id = "8db9ba1a-99ec-4d07-9341-8f87e4ab07e7"
        self.app.queue().add(mod_id, "Example Mod", "1", "full", "example.iro")
        self.settle()
        self.open(self.app.show_catalogs)
        self.open(self.app.show_catalog_mod, mod_id)
        self.go_to("install")
        self.press("activate")
        self.assert_page("menu/Downloads")
        return mod_id

    def test_view_downloads_returns_to_the_catalog_page(self):
        mod_id = self.view_downloads()
        self.assertIn("back", self.control_keys())  # for touch, which has no B
        self.press("cancel")
        self.assert_page("catalog-mod/" + mod_id)
        self.press("cancel")
        self.assert_page("catalogs")

    def test_switching_tabs_starts_over(self):
        self.view_downloads()
        self.press("next_tab")
        self.assert_page("menu/Manage")
        self.assertEqual(self.history_keys(), ["menu/Manage"])
        self.assertNotIn("back", self.control_keys())
        self.press("cancel")
        self.assertIn("Exit 7thDroid?", self.texts())
        self.press("cancel")
        self.assert_page("menu/Manage")

    def test_tapping_the_tab_a_link_led_to_starts_over(self):
        self.view_downloads()
        self.app.tab_buttons[self.app.tab_index].clicked()
        self.settle()
        self.assertEqual(self.history_keys(), ["menu/Downloads"])
        self.assertNotIn("back", self.control_keys())

    def test_the_tab_list_starts_over(self):
        self.view_downloads()
        self.collapse()
        self.app.tab_pill.clicked()
        self.settle()
        self.press("activate")  # the current tab
        self.assertEqual(self.history_keys(), ["menu/Downloads"])

    def test_cancel_on_remove_returns_to_the_mod(self):
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.confirm_remove_mod, "m01")
        self.press("cancel")
        self.assert_page("mod/m01")

    def test_a_removed_mod_is_not_returned_to(self):
        self.catalog_for("m01")
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.show_catalog_mod, "m01")
        self.open(self.app.confirm_remove_mod, "m01")
        self.open(self.app.remove_mod, "m01")
        self.assert_page("installed")
        self.assertIn("Mod 01 was removed.", self.texts())
        self.assertEqual(self.history_keys(), ["menu/Play", "installed"])
        self.press("cancel")
        self.assert_page("menu/Play")

    def test_a_deleted_profile_is_not_returned_to(self):
        self.open(self.app.show_profiles)
        self.app.shop().create_profile("Spare")
        self.open(self.app.show_profile, "Spare")
        self.open(self.app.confirm_delete_profile, "Spare")
        self.press("cancel")
        self.assert_page("profile/Spare")
        self.open(self.app.delete_profile, "Spare")
        self.assert_page("profiles")
        self.assertEqual(self.history_keys(), ["menu/Play", "profiles"])

    def test_a_new_profile_returns_to_the_list(self):
        self.open(self.app.show_profiles)
        self.open(self.app.show_new_profile)
        self.press("cancel")
        self.assert_page("profiles")
        self.open(self.app.show_new_profile)
        self.open(self.app.create_profile, "Spare")
        self.assert_page("profile/Spare")
        self.press("cancel")
        self.assert_page("profiles")

    def test_a_removed_subscription_is_not_returned_to(self):
        url = self.app.shop().settings.subscriptions[0].url
        self.open(self.app.show_catalogs)
        self.open(self.app.show_subscriptions)
        self.open(self.app.show_subscription, url)
        self.assert_page("subscription/" + url)
        self.open(self.app.confirm_remove_subscription, url)
        self.press("cancel")
        self.assert_page("subscription/" + url)
        self.open(self.app.remove_subscription, url)
        self.assert_page("subscriptions")
        self.assertEqual(self.history_keys(), ["menu/Play", "catalogs", "subscriptions"])
        self.press("cancel")
        self.assert_page("catalogs")

    def test_a_successful_import_leaves_the_picker_out_of_the_history(self):
        folder = os.path.join(self.dir, "picker")
        os.makedirs(os.path.join(folder, "inner"))
        self.open(self.app.show_installed)
        self.open(self.app.show_import, folder)
        self.open(self.app.show_import, os.path.join(folder, "inner"))
        result = mock.Mock(version="1.0", location="x", updated=False, pending_delete=[], warnings=[])
        result.mod.name = "Imported mod"
        self.open(self.app._import_finished, result, None)
        self.assertIn("Open Installed mods", self.control_keys())
        self.press("cancel")
        self.assert_page("installed")
        self.press("cancel")
        self.assert_page("menu/Play")

    def test_a_failed_import_returns_to_the_folder(self):
        folder = os.path.join(self.dir, "picker")
        os.makedirs(folder)
        self.open(self.app.show_installed)
        self.open(self.app.show_import, folder)
        self.open(self.app._import_finished, None, "not a mod")
        self.assertIn("OK", self.texts())
        self.press("cancel")
        self.assert_page("import/" + folder)

    def test_a_page_that_fails_to_build_on_the_way_back_does_not_trap_b(self):
        self.open(self.app.show_profiles)
        self.app.shop().create_profile("Spare")
        self.open(self.app.show_profile, "Spare")
        self.open(self.app.show_catalog_sort)  # a page above the one that will fail
        with mock.patch.object(workshop.Workshop, "load_profile",
                               side_effect=workshop.WorkshopError("unreadable")):
            self.press("cancel")
            self.assertIn("unreadable", self.texts())
            self.press("cancel")
        self.assert_page("profiles")

    def test_configure_and_readme_return_to_the_mod(self):
        folder = os.path.join(self.compatdata, "pfx", "drive_c", "mods", "m01")
        with open(os.path.join(folder, "readme.txt"), "w") as f:
            f.write("read me")
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.show_readme, "m01")
        self.assert_page("readme/m01")
        self.press("cancel")
        self.assert_page("mod/m01")

    def test_filters_and_sort_return_to_catalogs(self):
        self.cache_catalog()
        self.open(self.app.show_catalogs)
        self.open(self.app.show_catalog_filters)
        self.press("cancel")
        self.assert_page("catalogs")
        self.open(self.app.show_catalog_sort)
        self.open(self.app.set_catalog_sort, "author")
        self.assert_page("catalogs")
        self.assertEqual(self.history_keys(), ["menu/Play", "catalogs"])

    def test_finish_setup_returns_to_play(self):
        self.app.fixture_status["ffnx_state"] = "none"
        self.app.refresh()
        self.open(self.app.show_menu)
        self.go_to("Finish setup")
        self.press("activate")
        self.assert_page("setup")
        self.press("cancel")
        self.assert_page("menu/Play")
        self.assertEqual(self.history_keys(), ["menu/Play"])

    def test_later_on_the_first_page_makes_the_menu_the_first_page(self):
        self.app.history.reset()
        self.open(self.app.show_setup)
        self.press("cancel")
        self.assert_page("menu/Play")
        self.assertEqual(self.history_keys(), ["menu/Play"])

    def test_setup_without_the_game_is_the_first_page(self):
        self.open(self.app.show_installed)
        self.app.fixture_status = {"installed": False}
        self.open(self.app.on_task_done, 12345, 0)
        self.assert_page("setup")
        self.assertEqual(self.history_keys(), ["setup"])
        self.press("cancel")
        self.assertIn("Exit 7thDroid?", self.texts())
        self.press("cancel")
        self.assert_page("setup")

    def test_play_from_a_finished_checklist_ends_on_the_play_tab(self):
        self.app.history.reset()
        self.open(self.app.show_setup)
        with mock.patch.object(self.app, "setup_needed", return_value=False):
            self.open(self.app.after_play)
        self.assert_page("menu/Play")
        self.assertEqual(self.history_keys(), ["menu/Play"])

    def run_task(self, code, cancel=False):
        process = mock.Mock(pid=12345)
        with mock.patch.object(app.subprocess, "Popen", return_value=process), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.press("activate")
        self.assertEqual(self.app.task, 12345)
        if cancel:
            with mock.patch.object(app.os, "killpg"):
                self.open(self.app.cancel_task)
        self.open(self.app.on_task_done, 12345, code)

    def test_a_finished_task_returns_to_the_row_that_started_it(self):
        self.tab("Manage")
        self.go_to("Restore a backup")
        self.run_task(0)
        self.assert_page("menu/Manage")
        self.assertEqual(self.focus(), "Restore a backup")

    def test_a_cancelled_task_returns_to_the_row_that_started_it(self):
        self.tab("Manage")
        self.go_to("Update or repair")
        self.press("down")
        self.press("up")
        self.run_task(15, cancel=True)
        self.assertIn("Continue", self.control_keys())
        self.press("cancel")
        self.assert_page("menu/Manage")
        self.assertEqual(self.focus(), "Update or repair")

    def test_a_task_started_from_an_error_page_returns_to_the_page_under_it(self):
        self.open(self.app.show_installed)
        self.open(self.app.error_page, "It broke", "details")
        self.go_to("Save logs", "right")
        self.run_task(0)
        self.assert_page("installed")


    # ---- the Catalog page row of an installed mod -------------------------------------------------
    #
    # It needs the catalog cache, which is read in the background when a page first wants it.

    def unread_catalog(self):
        """A cached catalog listing m01 that the app has not read yet, as after a start."""
        self.catalog_for("m01")
        self.app.catalog_cache_store = None

    def hold_catalog_read(self):
        """Keep background reads of the catalog cache from finishing until the event is set."""
        release = threading.Event()
        load = catalog_store.CatalogStore.load

        def held(store):
            if threading.current_thread() is not threading.main_thread():
                release.wait(10)
            return load(store)

        patcher = mock.patch.object(catalog_store.CatalogStore, "load", held)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(release.set)
        return release

    def finish_catalog_read(self):
        deadline = time.monotonic() + 5
        while self.app.catalog_loading and time.monotonic() < deadline:
            self.pump_for(0.02)
        self.assertFalse(self.app.catalog_loading)
        self.settle()

    def test_the_catalog_page_row_appears_without_visiting_catalogs(self):
        self.unread_catalog()
        release = self.hold_catalog_read()
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.assert_page("mod/m01")  # the page does not wait for the read
        self.assertNotIn("Catalog page", self.control_keys())
        self.go_to("Configure")
        release.set()
        self.finish_catalog_read()
        self.assert_page("mod/m01")
        self.assertIn("Catalog page", self.control_keys())
        self.assertEqual(self.focus(), "Configure")
        self.assertEqual(self.history_keys(), ["menu/Play", "installed", "mod/m01"])

    def test_a_page_left_before_the_catalogs_are_read_is_not_brought_back(self):
        self.unread_catalog()
        release = self.hold_catalog_read()
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.press("cancel")
        release.set()
        self.finish_catalog_read()
        self.assert_page("installed")

    def test_a_question_over_the_mod_is_not_replaced_when_the_catalogs_are_read(self):
        self.unread_catalog()
        release = self.hold_catalog_read()
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.confirm_remove_mod, "m01")
        release.set()
        self.finish_catalog_read()
        self.assertIn("Remove Mod 01?", self.texts())
        self.press("cancel")
        self.assertIn("Catalog page", self.control_keys())

    def test_a_popup_stays_open_when_the_catalogs_are_read(self):
        self.unread_catalog()
        release = self.hold_catalog_read()
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.alert, "Look", "at this")
        release.set()
        self.finish_catalog_read()
        self.assertIsNotNone(self.app.popup)
        self.press("cancel")
        self.pump_for(0.6)
        self.settle()
        self.assertIn("Catalog page", self.control_keys())

    def test_a_note_on_the_mod_page_survives_the_catalogs_being_read(self):
        self.unread_catalog()
        release = self.hold_catalog_read()
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01", "Something to know")
        release.set()
        self.finish_catalog_read()
        self.assertIn("Catalog page", self.control_keys())
        self.assertIn("Something to know", self.texts())

    def test_catalogs_opened_during_the_read_open_when_it_is_done(self):
        self.unread_catalog()
        release = self.hold_catalog_read()
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.open(self.app.show_catalogs)
        self.assertIn("Reading the catalog cache", self.texts())
        release.set()
        self.finish_catalog_read()
        self.assert_page("catalogs")

    def test_the_catalog_page_row_comes_back_after_a_subscription_change(self):
        self.catalog_for("m01")
        url = self.app.shop().settings.subscriptions[0].url
        self.open(self.app.remove_subscription, url)
        self.open(self.app.show_installed)
        self.open(self.app.show_mod, "m01")
        self.finish_catalog_read()
        self.assertIn("Catalog page", self.control_keys())


    # ---- the background catalog refresh ---------------------------------------------------------

    def hold_catalog_fetch(self, error=None):
        """Downloads of a catalog wait until the event is set, then give the example catalog (with m01
        as its mod) or raise ERROR."""
        release = threading.Event()
        self.fetched = []

        def fetch(url, timeout=None):
            self.fetched.append(url)
            release.wait(10)
            if error:
                raise OSError(error)
            text = CATALOG.replace("8db9ba1a-99ec-4d07-9341-8f87e4ab07e7", "m01")
            return text.replace("<PreviewImage>https://example.com/preview.png</PreviewImage>",
                                "").encode()

        patcher = mock.patch.object(catalog_store, "fetch_url", fetch)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(release.set)
        return release

    def finish_refresh(self, release=None):
        if release is not None:
            release.set()
        deadline = time.monotonic() + 5
        while self.app.catalog_run is not None and time.monotonic() < deadline:
            self.pump_for(0.02)
        self.assertIsNone(self.app.catalog_run)
        self.settle()

    def start_refresh(self, error=None):
        release = self.hold_catalog_fetch(error)
        self.app.refresh_catalogs()
        self.settle()
        self.assertIsNotNone(self.app.catalog_run)
        return release

    def subscription_url(self):
        return self.app.shop().settings.subscriptions[0].url

    def test_play_works_while_the_catalogs_refresh(self):
        self.start_refresh()
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_play(vanilla=True)
        self.assertEqual(self.app.task, 12345)
        self.assertFalse(self.app.catalog_run["cancel"].cancelled)

    def test_a_mod_install_works_while_the_catalogs_refresh(self):
        self.cache_catalog()
        self.start_refresh()
        self.app.start_install(self.example_mod())
        self.assertEqual([item.mod_id for item in self.queue().items()], [self.example_mod()])

    def test_an_import_is_not_refused_while_the_catalogs_refresh(self):
        self.start_refresh()
        with mock.patch.object(self.app, "_import_worker"):
            self.app.import_mod(os.path.join(self.dir, "some-mod"))
        self.assertIn("Importing some-mod", self.texts())

    def test_downloads_do_not_hold_a_refresh_up(self):
        self.add_download("a")
        self.start_refresh()

    def test_a_refresh_saves_the_check_time(self):
        self.finish_refresh(self.start_refresh())
        self.assertTrue(self.app.shop().settings.subscriptions[0].last_check)
        self.assertIsNotNone(self.app.catalog_cache().mod("m01"))

    def test_a_setting_changed_during_a_refresh_survives_it(self):
        release = self.start_refresh()
        self.app.save_option("AutoUpdateMods", True)
        self.finish_refresh(release)
        settings = self.app.shop().settings
        self.assertIn("AutoUpdateMods", settings.options)
        self.assertTrue(settings.subscriptions[0].last_check)

    def test_a_subscription_removed_during_a_refresh_stays_removed(self):
        shop = self.app.shop()
        shop.settings.add_subscription("Other", "iros://Url/https$example.com/b.xml")
        shop.settings.save()
        url = self.subscription_url()
        release = self.start_refresh()
        self.app.remove_subscription(url)
        self.finish_refresh(release)
        self.assertEqual([s.name for s in self.app.shop().settings.subscriptions], ["Other"])
        self.assertEqual([e["url"] for e in catalog_store.CatalogStore().sources()],
                         ["iros://Url/https$example.com/b.xml"])

    def test_a_subscription_added_during_a_refresh_is_fetched(self):
        release = self.start_refresh()
        self.app.add_subscription("Other", "https://example.com/b.xml")
        self.finish_refresh(release)
        self.assertIn("https://example.com/b.xml", self.fetched)
        self.assertTrue(all(s.last_check for s in self.app.shop().settings.subscriptions))

    def test_adding_a_subscription_fetches_it(self):
        release = self.hold_catalog_fetch()
        self.app.add_subscription("Other", "https://example.com/b.xml")
        self.finish_refresh(release)
        self.assertIn("https://example.com/b.xml", self.fetched)

    def test_at_start_a_missing_catalog_is_fetched(self):
        release = self.hold_catalog_fetch()
        self.catalogs_at_start(self.app)
        self.assertIsNotNone(self.app.catalog_run)
        self.finish_refresh(release)
        self.fetched.clear()
        self.catalogs_at_start(self.app)  # it is fresh now
        self.assertIsNone(self.app.catalog_run)
        self.assertEqual(self.fetched, [])

    def test_the_empty_catalogs_page_says_they_are_downloading(self):
        release = self.hold_catalog_fetch()
        self.app.request_catalog_refresh()
        self.open(self.app.show_catalogs)
        self.assertIn("Downloading the catalogs…", self.texts())
        self.finish_refresh(release)
        self.assert_page("catalogs")
        self.assertNotIn("Downloading the catalogs…", self.texts())
        self.assertIn("catalog/m01", self.control_keys())

    def test_a_failed_first_download_offers_another_try(self):
        release = self.hold_catalog_fetch(error="the network is off")
        self.app.request_catalog_refresh()
        self.open(self.app.show_catalogs)
        self.finish_refresh(release)
        self.assert_page("catalogs")  # no message page
        self.assertIn("Could not fetch:\n· Example: the network is off", self.texts())
        self.assertIn("retry", self.control_keys())
        release = self.hold_catalog_fetch()
        self.go_to("retry")
        self.press("activate")
        self.assertIn("Downloading the catalogs…", self.texts())
        self.finish_refresh(release)
        self.assertIn("catalog/m01", self.control_keys())

    def test_a_failure_with_a_cached_copy_keeps_the_list(self):
        self.finish_refresh(self.start_refresh())
        release = self.start_refresh(error="the network is off")
        self.open(self.app.show_catalogs)
        self.assertIn("Refreshing the catalogs…", self.texts())
        self.finish_refresh(release)
        self.assertIn("Could not fetch:\n· Example: the network is off\nThe list is from the last download.",
                      self.texts())
        self.assertIn("catalog/m01", self.control_keys())
        self.assertNotIn("retry", self.control_keys())

    def test_a_refresh_that_ends_does_not_leave_the_page_the_user_is_on(self):
        release = self.start_refresh()
        self.tab("Settings")
        self.go_to("renderer_backend")
        place = self.scroll()
        self.finish_refresh(release)
        self.assert_page("menu/Settings")
        self.assertEqual(self.focus(), "renderer_backend")
        self.assertEqual(self.scroll(), place)

    def test_a_refresh_that_ends_keeps_the_selection_on_the_catalogs_page(self):
        self.cache_catalog(30)
        release = self.start_refresh()
        self.open(self.app.show_catalogs)
        self.go_to("Subscriptions")
        self.finish_refresh(release)
        self.assert_page("catalogs")
        self.assertEqual(self.focus(), "Subscriptions")
        self.assertEqual(self.history_keys(), ["menu/Play", "catalogs"])

    def test_the_catalogs_page_waits_for_a_popup_to_close(self):
        release = self.hold_catalog_fetch()
        self.app.request_catalog_refresh()
        self.open(self.app.show_catalogs)
        self.open(self.app.alert, "Look", "at this")
        self.finish_refresh(release)
        self.assertIsNotNone(self.app.popup)
        self.press("cancel")
        self.pump_for(0.6)
        self.settle()
        self.assertIn("catalog/m01", self.control_keys())

    def test_the_refresh_buttons_say_when_a_refresh_is_running(self):
        url = self.subscription_url()
        self.open(self.app.show_subscriptions)
        release = self.hold_catalog_fetch()
        self.app.refresh_catalogs()
        self.settle()
        self.assert_page("subscriptions")
        self.assertIn("Refreshing…", self.texts())
        self.open(self.app.show_subscription, url)
        self.assertIn("Refreshing…", self.texts())
        self.finish_refresh(release)
        self.assert_page("subscription/" + url)
        self.assertIn("Refresh now", self.texts())
        self.assertIn("Updated 1 catalog.", self.texts())
        self.press("cancel")
        self.assert_page("subscriptions")
        self.assertIn("Refresh all catalogs", self.texts())
        self.assertNotIn("Updated 1 catalog.", self.texts())  # the note was for once

    def test_the_selection_stays_on_the_refresh_button_through_a_refresh(self):
        self.subscription_url()
        self.open(self.app.show_subscriptions)
        self.go_to("refresh")
        release = self.hold_catalog_fetch()
        self.press("activate")
        self.assertIn("Refreshing…", self.texts())
        self.assertEqual(self.focus(), "refresh")
        run = self.app.catalog_run
        self.press("activate")
        self.assert_page("subscriptions")
        self.assertIs(self.app.catalog_run, run)
        self.assertIsNone(self.app.catalog_again)
        self.finish_refresh(release)
        self.assertEqual(self.focus(), "refresh")

    def test_a_result_that_came_in_on_another_page_shows_on_the_next_visit(self):
        release = self.start_refresh()
        self.tab("Manage")
        self.finish_refresh(release)
        self.assert_page("menu/Manage")
        self.open(self.app.show_subscriptions)
        self.assertIn("Updated 1 catalog.", self.texts())

    def test_a_refresh_nobody_asked_for_leaves_no_note(self):
        release = self.hold_catalog_fetch()
        self.app.request_catalog_refresh()
        self.finish_refresh(release)
        self.assertIsNone(self.app.catalog_note)

    def test_check_times_wait_for_a_running_task(self):
        release = self.start_refresh()
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_task(["--backup"])
        self.finish_refresh(release)
        self.assertFalse(self.app.shop().settings.subscriptions[0].last_check)
        self.open(self.app.on_task_done, 12345, 0)
        self.assertTrue(self.app.shop().settings.subscriptions[0].last_check)

    def test_check_times_are_dropped_when_the_install_is_gone(self):
        release = self.start_refresh()
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_task(["--backup"])
        self.finish_refresh(release)
        self.app.fixture_status = {"installed": False}
        self.open(self.app.on_task_done, 12345, 0)
        self.assertIsNone(self.app.catalog_merge)
        self.assertFalse(workshop.Workshop(self.compatdata).load().settings.subscriptions[0].last_check)

    def test_uninstall_cancels_a_running_refresh(self):
        release = self.start_refresh()
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_task(["--uninstall"])
        self.finish_refresh(release)
        self.assertFalse(os.path.exists(os.path.join(paths.cache_dir(), "catalogs")))
        self.app.fixture_status = {"installed": False}
        self.open(self.app.on_task_done, 12345, 0)
        self.assertIsNone(self.app.catalog_run)
        self.assertFalse(os.path.exists(os.path.join(paths.cache_dir(), "catalogs")))

    def test_a_declined_uninstall_starts_the_refresh_over(self):
        release = self.start_refresh()
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_task(["--uninstall"])
        self.finish_refresh(release)
        self.open(self.app.on_task_done, 12345, 1 << 8)
        self.finish_refresh()
        self.assertTrue(self.app.shop().settings.subscriptions[0].last_check)

    def test_an_install_or_restore_fetches_the_catalogs_it_needs(self):
        for task in ("--install", "--restore"):
            with self.subTest(task=task):
                shutil.rmtree(os.path.join(paths.cache_dir(), "catalogs"), ignore_errors=True)
                release = self.hold_catalog_fetch()
                release.set()
                with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                        mock.patch.object(app.GLib, "child_watch_add"):
                    self.app.start_task([task])
                self.open(self.app.on_task_done, 12345, 0)
                self.finish_refresh()
                self.assertEqual(len(self.fetched), 1)

    def test_uncached_catalogs_are_not_a_setup_step(self):
        self.assertTrue(self.app.setup_required_done())
        self.assertNotIn("Finish setup", self.control_keys())
        self.open(self.app.show_setup)
        self.assertFalse(any("catalog" in text.lower() for text in self.texts()))


    # ---- preview pictures -----------------------------------------------------------------------

    PREVIEW_URL = "https://example.com/preview.png"

    def cache_catalog_with_preview(self):
        cache = os.path.join(paths.cache_dir(), "catalogs")
        os.makedirs(cache)
        with open(os.path.join(cache, "a.xml"), "w", encoding="utf-8") as f:
            f.write(CATALOG)
        with open(os.path.join(cache, "index.json"), "w", encoding="utf-8") as f:
            json.dump({"version": catalog_store.INDEX_VERSION,
                       "sources": [{"file": "a.xml", "name": "Example"}]}, f)

    def picture_fetches(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return TINY_GIF

        self.app.previews.fetcher = fetch
        self.addCleanup(self.app.previews.pause)
        return calls

    def wait_for(self, check):
        deadline = time.monotonic() + 5
        while not check() and time.monotonic() < deadline:
            self.pump_for(0.02)
        self.assertTrue(check())

    def test_reading_the_catalogs_at_start_prefetches_their_pictures(self):
        self.cache_catalog_with_preview()
        calls = self.picture_fetches()
        with mock.patch.object(self.app, "request_catalog_refresh"):
            self.catalogs_at_start(self.app)
        self.wait_for(lambda: self.app.previews.get(self.PREVIEW_URL) == TINY_GIF)
        self.assertEqual(calls, [self.PREVIEW_URL])

    def test_a_catalog_page_shows_a_cached_picture_without_downloading(self):
        self.cache_catalog_with_preview()
        calls = self.picture_fetches()
        self.app.previews.load(self.PREVIEW_URL)
        calls.clear()
        self.app.catalog_cache().load()
        shown = []
        with mock.patch.object(app.preview_gtk.Preview, "show_data",
                               lambda _preview, data: shown.append(data)):
            self.app.show_catalog_mod(self.example_mod())
            self.wait_for(lambda: shown)
        self.assertEqual(shown, [TINY_GIF])
        self.assertEqual(calls, [])

    def test_no_pictures_are_prefetched_while_a_task_runs(self):
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_task(["--backup"])
        self.assertTrue(self.app.previews._paused)
        self.open(self.app.on_task_done, 12345, 0)
        self.assertFalse(self.app.previews._paused)

    def test_the_listed_mods_pictures_are_downloaded_first(self):
        self.cache_catalog_with_preview()
        self.picture_fetches()
        self.app.previews.pause()
        self.app.previews.prefetch(["https://example.com/other.png", self.PREVIEW_URL])
        self.app.catalog_cache().load()
        self.open(self.app.show_catalogs)
        self.assertEqual(self.app.previews.waiting()[0], self.PREVIEW_URL)

    def cached_pictures(self, *urls):
        self.picture_fetches()
        for url in urls:
            self.app.previews.load(url)

    def test_a_full_refresh_prunes_pictures_nobody_names(self):
        installed = "https://example.com/installed.png"
        path = os.path.join(self.compatdata, "pfx", "drive_c", "7thDroid", "7thWorkshop", "library.xml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("<Version>1.0</Version></LatestVersion>",
                                 "<Version>1.0</Version><PreviewImage>%s</PreviewImage></LatestVersion>"
                                 % installed, 1))
        self.cached_pictures(self.PREVIEW_URL, installed, "https://example.com/gone.png")
        self.app.previews.pause()

        def fetch(url, timeout=None):
            return CATALOG.encode()

        with mock.patch.object(catalog_store, "fetch_url", fetch):
            self.app.refresh_catalogs()
            self.finish_refresh()
        self.assertIsNotNone(self.app.previews.get(self.PREVIEW_URL))
        self.assertIsNotNone(self.app.previews.get(installed))
        self.assertIsNone(self.app.previews.get("https://example.com/gone.png"))

    def test_a_refresh_with_a_failure_prunes_nothing(self):
        self.cached_pictures("https://example.com/gone.png")
        self.app.refresh_catalogs()  # every fetch fails
        self.finish_refresh()
        self.assertIsNotNone(self.app.previews.get("https://example.com/gone.png"))

    def test_a_refresh_that_brings_no_mods_prunes_nothing(self):
        self.cached_pictures("https://example.com/gone.png")
        with mock.patch.object(catalog_store, "fetch_url",
                               lambda url, timeout=None: b'<Catalog Name="Empty"><Mods/></Catalog>'):
            self.app.refresh_catalogs()
            self.finish_refresh()
        self.assertIsNotNone(self.app.previews.get("https://example.com/gone.png"))


# A 1x1 GIF.
TINY_GIF = base64.b64decode("R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==")


if __name__ == "__main__":
    unittest.main()
