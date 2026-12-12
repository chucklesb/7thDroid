"""Controller navigation in the real app window: the selection, the scroll position and the page memory.

The app runs in this process on a fixture prefix (no 7thdroid.sh, no game); a test presses pad
buttons through the same pad_action the controller uses and reads where the selection went. Needs
GTK 3 for Python and a display; skipped without them:

    xvfb-run -a python3 -m unittest tests.test_ui_nav
"""

import base64
import gc
import json
import os
import shutil
import sys
import tempfile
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
    from gi.repository import Gtk

    GTK = Gtk.init_check()[0]
except (ImportError, ValueError):
    GTK = False

if GTK:
    import app  # noqa: E402
    import ui_gtk  # noqa: E402
    import ui_keyboard  # noqa: E402
    from manager import prefs, workshop  # noqa: E402
    from manager import catalog_store, paths  # noqa: E402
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
        self.app.show_menu(names.index(name))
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
        self.assertEqual(self.app.page_key, "menu/Manage")
        self.assertEqual(self.focus(), "Update or repair")
        self.press("next_tab")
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

    def test_catalogs_search_first_then_sources_then_the_list(self):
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
        self.assertEqual(keys[-4:], ["Subscriptions", "Refresh catalogs",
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

    def test_b_closes_the_keyboard_and_restores_selection_and_scroll(self):
        self.cache_catalog()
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


# A 1x1 GIF.
TINY_GIF = base64.b64decode("R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==")


if __name__ == "__main__":
    unittest.main()
