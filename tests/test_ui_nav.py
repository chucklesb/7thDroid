"""The real app window, driven by controller: a smoke test of navigation, and what the window must get
right about the game, downloads, logs and background catalog work.

The app runs in this process on a fixture prefix (no 7thdroid.sh, no game); a test presses pad
buttons through the same pad_action the controller uses. Needs GTK 3 for Python and runs only under
xvfb-run; skipped otherwise:

    xvfb-run -a python3 -m unittest tests.test_ui_nav
"""

import base64
import ctypes
import copy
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

from xvfb import gtk_available  # noqa: E402

GTK = gtk_available()
if GTK:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    import app  # noqa: E402
    import ui_gamepad  # noqa: E402
    import ui_gtk  # noqa: E402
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


@unittest.skipUnless(GTK, "needs GTK 3 for Python and xvfb-run")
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
        delay = mock.patch.object(app.App, "UPDATE_TOAST_MS", 30)
        delay.start()
        self.addCleanup(delay.stop)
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

    def choose(self, key):
        """Press A on the control KEY, wherever the selection was."""
        next(w for w in self.app._controls(self.app.nav_root()) if ui_gtk.nav_key(w) == key).grab_focus()
        self.press("activate")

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

    def active_order(self):
        profile = workshop.Workshop(self.compatdata).load().load_profile()
        return [item.mod_id for item in profile.items if item.active]

    # ---- tests --------------------------------------------------------------------------------

    def test_the_selection_stops_at_both_ends_and_passes_every_control(self):
        self.tab("Settings")
        self.press("up")
        self.assertEqual(self.focus(), "AutoActiveNewMods")
        down = self.walk("down")
        controls = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertEqual(down, controls)  # one line at a time, nothing skipped
        up = self.walk("up")
        self.assertEqual(up, list(reversed(down)))

    def test_the_camera_switches_need_analog_controls(self):
        inverted = list(app.ANALOG_ONLY)
        prefs.Prefs().set(inverted[0], True)
        self.tab("Settings")
        self.go_to("enable_analogue_controls")  # on by default
        self.press("down", "down")
        self.assertEqual(self.focus(), inverted[0])
        self.press("up", "up", "activate")
        self.assertFalse(prefs.Prefs().get("enable_analogue_controls"))
        keys = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertFalse(set(inverted) & set(keys))  # grayed out: the selection passes them
        self.assertTrue(prefs.Prefs().get(inverted[0]))  # and the choice is kept
        self.tab("Play")
        self.tab("Settings")
        keys = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertFalse(set(inverted) & set(keys))
        self.go_to("enable_analogue_controls", "down" if self.focus() == "AutoActiveNewMods" else "up")
        self.press("activate")
        keys = [ui_gtk.nav_key(w) for w in self.app._controls(self.app.nav_root())]
        self.assertTrue(set(inverted) <= set(keys))

    def test_resetting_the_settings_asks_first(self):
        prefs.Prefs().set("aspect_ratio", 2)
        prefs.Prefs().set("dark_theme", False)
        self.app.set_dark(False)
        self.tab("Settings")
        self.go_to("Reset settings to defaults")
        self.press("activate")
        self.assertEqual(self.focus(), "Cancel")
        self.press("activate")
        self.assertEqual(self.app.page_key, "menu/Settings")
        self.assertEqual(prefs.Prefs().get("aspect_ratio"), 2)
        self.press("activate")
        self.choose("Reset settings")
        self.assertEqual(self.app.page_key, "menu/Settings")
        self.assertEqual(self.focus(), "Reset settings to defaults")
        self.assertEqual(prefs.Prefs().get("aspect_ratio"), 0)
        self.assertTrue(self.app.dark)
        self.assertIsNotNone(self.app.toast)

    def test_a_choice_popup_opens_and_closes(self):
        self.tab("Settings")
        self.go_to("internal_resolution_scale")
        self.press("activate")
        self.assertIsNotNone(self.app.popup)
        self.press("down", "activate")  # pick another scale
        self.assertIsNone(self.app.popup)
        self.press("activate")
        self.assertIsNotNone(self.app.popup)
        self.press("cancel")
        self.assertIsNone(self.app.popup)
        self.assertEqual(self.app.page_key, "menu/Settings")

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

    def test_b_goes_back_one_page_at_a_time(self):
        self.go_to("Installed mods")
        self.press("activate")
        self.assertEqual(self.app.page_key, "installed")
        self.go_to("mod/m01")
        self.press("activate")
        self.assertEqual(self.app.page_key, "mod/m01")
        self.press("cancel")
        self.assertEqual(self.app.page_key, "installed")
        self.press("cancel")
        self.assertEqual(self.app.page_key, "menu/Play")

    def test_left_and_right_reach_the_controls_side_by_side(self):
        self.assertEqual(self.focus(), "Play with mods")
        self.press("right")
        self.assertEqual(self.focus(), "Play without mods")
        self.press("left")
        self.assertEqual(self.focus(), "Play with mods")

    def test_arrows_move_an_active_mod_past_inactive_ones(self):
        self.app.show_installed()
        self.settle()
        self.assertEqual(self.active_order(), ["m01", "m02", "m04", "m05", "m07", "m08", "m10", "m11"])
        self.choose("mod/m04/up")  # past m02; the inactive m03 between them doesn't count
        self.assertEqual(self.active_order()[:3], ["m01", "m04", "m02"])
        self.choose("mod/m04/up")
        self.assertEqual(self.active_order()[:3], ["m04", "m01", "m02"])
        self.choose("mod/m04/down")
        self.assertEqual(self.active_order()[:3], ["m01", "m04", "m02"])

    def test_down_reaches_every_catalog_row_and_then_back(self):
        self.cache_catalog(70)  # more than the page builds at first
        self.app.show_catalogs()
        self.settle()
        keys = [key for key in self.walk("down", limit=400) if key.startswith("catalog/")]
        self.assertEqual(keys, ["catalog/" + self.mod_id(number) if number > 1
                                else "catalog/8db9ba1a-99ec-4d07-9341-8f87e4ab07e7"
                                for number in range(1, 71)])
        self.assertEqual(self.focus(), "back")

    def test_the_rest_of_the_catalog_loads_by_itself_and_back_keeps_the_place(self):
        self.cache_catalog(100)
        rows = lambda: sum(1 for w in self.app._controls(self.app.nav_root())  # noqa: E731
                           if str(ui_gtk.nav_key(w)).startswith("catalog/"))
        self.app.show_catalogs()
        self.settle()
        self.pump_for(1.0)
        self.assertEqual(rows(), 100)
        self.choose("catalog/" + self.mod_id(90))
        self.press("cancel")
        self.assertEqual(self.focus(), "catalog/" + self.mod_id(90))
        # From the top, coming back builds only the first rows at once.
        self.choose("catalog/" + self.mod_id(2))
        self.assertEqual(self.app.catalog_limit, app.CATALOG_BATCH)

    def test_moving_between_pages_does_not_run_the_status_script(self):
        self.cache_catalog(3)
        with mock.patch.object(self.app, "refresh") as refresh:
            self.app.show_installed()
            self.app.show_catalogs()
            self.settle()
            self.choose("catalog/" + self.mod_id(2))
            self.press("cancel")
        refresh.assert_not_called()

    def entry(self, key="search"):
        return next(widget for widget in self.app._controls(self.app.nav_root())
                    if ui_gtk.nav_key(widget) == key)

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

    def test_b_closes_the_keyboard(self):
        self.cache_catalog()
        self.app.show_catalogs()
        self.settle()
        self.press("activate")
        self.assertTrue(self.app.keyboard.is_open())
        self.press("cancel")
        self.assertFalse(self.app.keyboard.is_open())
        self.assertEqual(self.app.page_key, "catalogs")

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

    def test_an_update_cancelled_in_an_earlier_run_is_not_queued_again(self):
        self.add_download("a", "cancelled")
        self.app.dlq = None  # the next start
        self.assertEqual(self.queue().items(), [])

        def queued(version):
            mod = mock.Mock(id="a")
            mod.latest.version = version
            with mock.patch.object(self.app, "queue_mod") as queue_mod, \
                    mock.patch.object(app.catalog, "download_links", return_value=["link"]):
                self.app.queue_auto_updates([mod], {})
            return queue_mod.called

        self.assertFalse(queued("2.0"))
        self.assertTrue(queued("2.1"))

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

    def test_a_running_download_shows_its_speed(self):
        item = self.add_download("a", "downloading")
        self.tab("Downloads")
        bar = self.app.dl_widgets[item.id]["bar"]
        with mock.patch.object(self.queue(), "speed", return_value=2 * 1024 * 1024):
            self.queue().progress(item.id, 1024 * 1024, 4 * 1024 * 1024)
            self.settle()
        self.assertEqual(bar.get_text(), "1.0 MB / 4.0 MB · 2.0 MB/s")

    def test_the_badge_is_not_as_tall_as_its_tab(self):
        self.add_download("a")
        self.tab("Downloads")
        chip = self.app.tab_buttons[1].get_child().get_children()[1]
        self.assertEqual(chip.get_text(), "1")
        size = chip.get_allocation()
        self.assertLess(size.height, self.app.tab_buttons[1].get_allocation().height * 0.6)

    def test_the_empty_downloads_tab_says_what_it_is_for(self):
        self.tab("Downloads")
        self.assertIn("Nothing to download", self.texts())
        self.assertIn("Mod downloads and updates will appear here.", self.texts())

    def test_pause_then_resume(self):
        item = self.add_download("a")
        self.tab("Downloads")
        self.choose("download/%s/pause" % item.id)
        self.assertEqual(self.queue().get(item.id).state, "paused")
        self.choose("download/%s/resume" % item.id)
        self.assertEqual(self.queue().get(item.id).state, "queued")

    def test_arrows_reorder_downloads(self):
        first, second, third = (self.add_download(name) for name in ("a", "b", "c"))
        self.tab("Downloads")
        self.choose("download/%s/down" % first.id)
        self.assertEqual([i.mod_id for i in self.queue().items()], ["b", "a", "c"])
        self.choose("download/%s/down" % first.id)
        self.assertEqual([i.mod_id for i in self.queue().items()], ["b", "c", "a"])
        self.choose("download/%s/up" % first.id)
        self.assertEqual([i.mod_id for i in self.queue().items()], ["b", "a", "c"])

    def test_clear_finished_and_clear_one(self):
        self.add_download("a", "cancelled")
        failed = self.add_download("b", "failed")
        self.tab("Downloads")
        self.choose("download/clear")
        self.assertEqual([i.id for i in self.queue().items()], [failed.id])
        self.choose("download/%s/clear" % failed.id)
        self.assertEqual(self.queue().items(), [])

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

    def test_switching_tabs_starts_over(self):
        self.view_downloads()
        self.press("next_tab")
        self.assert_page("menu/Manage")
        self.assertEqual(self.history_keys(), ["menu/Manage"])
        self.assertNotIn("back", self.control_keys())

    def test_b_on_any_tab_leads_to_play_and_then_asks_to_exit(self):
        for name in self.app.tab_names()[1:]:
            self.tab(name)
            self.press("cancel")
            self.assert_page("menu/Play")
            self.assertEqual(self.history_keys(), ["menu/Play"])
        self.press("cancel")
        self.assertIn("Are you sure you want to exit 7thDroid?", self.texts())
        self.press("cancel")
        self.assert_page("menu/Play")

    def test_b_goes_all_the_way_back_from_a_page_to_play(self):
        self.tab("Settings")
        self.go_to("Reset settings to defaults")
        self.press("activate")
        self.press("cancel")
        self.assert_page("menu/Settings")
        self.press("cancel")
        self.assert_page("menu/Play")

    def tap_logo(self):
        self.app.logo_button.clicked()
        self.settle()

    def test_the_icon_leads_to_play_from_anywhere(self):
        self.tab("Settings")
        self.tap_logo()
        self.assert_page("menu/Play")
        self.view_downloads()  # a tab a link led to, with pages under it
        self.tap_logo()
        self.assert_page("menu/Play")
        self.assertEqual(self.history_keys(), ["menu/Play"])
        self.open(self.app.show_profiles)
        self.tap_logo()
        self.assert_page("menu/Play")
        self.tap_logo()
        self.assert_page("menu/Play")

    def test_both_icons_are_bundled(self):
        for name in ("7thdroid.png", "7thdroid-canary.png"):
            picture = ui_gtk.GdkPixbuf.Pixbuf.new_from_file(os.path.join(os.path.dirname(ui_gtk.LOGO), name))
            self.assertEqual((picture.get_width(), picture.get_height()), (512, 512))

    def test_the_icon_does_not_leave_a_task_a_popup_or_a_loading_page(self):
        self.tab("Settings")
        self.app.task = 12345
        self.tap_logo()
        self.app.task = None
        self.assert_page("menu/Settings")
        self.go_to("aspect_ratio")
        self.press("activate")
        self.tap_logo()
        self.assertIsNotNone(self.app.popup)
        self.press("cancel")
        self.assert_page("menu/Settings")
        self.open(self.app.show_loading_page, "Reading")
        self.tap_logo()
        self.assertIn("Reading", self.texts())

    def test_the_icon_shows_the_setup_while_it_is_needed(self):
        self.app.fixture_status = {"installed": False}
        self.open(self.app.on_task_done, 12345, 0)
        self.tap_logo()
        self.assert_page("setup")

    def test_quit_asks_first(self):
        self.tab("Play")
        with mock.patch.object(self.app, "quit") as leave:
            self.app.find_control([self.app.nav_root()], "Quit").clicked()
            self.settle()
            self.assertIn("Are you sure you want to exit 7thDroid?", self.texts())
            leave.assert_not_called()
            self.press("activate")  # Stay is selected
            leave.assert_not_called()
        self.assert_page("menu/Play")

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

    def test_setup_without_the_game_is_the_first_page(self):
        self.open(self.app.show_installed)
        self.app.fixture_status = {"installed": False}
        self.open(self.app.on_task_done, 12345, 0)
        self.assert_page("setup")
        self.assertEqual(self.history_keys(), ["setup"])
        self.press("cancel")
        self.assertIn("Are you sure you want to exit 7thDroid?", self.texts())
        self.press("cancel")
        self.assert_page("setup")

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

    def test_a_finished_task_returns_to_the_app(self):
        self.tab("Manage")
        self.go_to("Restore a backup")
        self.run_task(0)
        self.assert_page("menu/Manage")

    def test_a_cancelled_task_returns_to_the_app(self):
        self.tab("Manage")
        self.go_to("Update or repair")
        self.run_task(15, cancel=True)
        self.assertIn("Continue", self.control_keys())
        self.press("cancel")
        self.assert_page("menu/Manage")


    # ---- catalogs read in the background --------------------------------------------------------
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

    def test_at_start_a_missing_catalog_is_fetched(self):
        release = self.hold_catalog_fetch()
        self.catalogs_at_start(self.app)
        self.assertIsNotNone(self.app.catalog_run)
        self.finish_refresh(release)
        self.fetched.clear()
        self.catalogs_at_start(self.app)  # it is fresh now
        self.assertIsNone(self.app.catalog_run)
        self.assertEqual(self.fetched, [])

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

    # ---- mod updates ----------------------------------------------------------------------------

    def refresh_with_update(self):
        """Finish a refresh whose catalog has version 1.2 of the installed m01 (1.0)."""
        self.finish_refresh(self.start_refresh())
        self.wait_for_the_toast()

    def wait_for_the_toast(self):
        """Until the message about updates has had its delay, if one is on its way."""
        deadline = time.monotonic() + 5
        while self.app.toast_timer is not None and time.monotonic() < deadline:
            self.pump_for(0.01)
        self.assertIsNone(self.app.toast_timer)

    def test_an_update_is_announced_once_a_run_and_stays_marked(self):
        self.tab("Play")
        selected = self.focus()
        self.refresh_with_update()
        self.assertEqual(self.app.toast["text"], "1 mod update available · see Downloads")
        self.assertEqual(self.focus(), selected)
        self.app.hide_toast()
        self.app.check_updates()
        self.assertIsNone(self.app.toast)
        self.tab("Play")
        self.assertIn("Default · 12 installed · 1 update available", self.texts())
        self.open(self.app.show_installed)
        self.assertEqual([t for t in self.texts() if "update v" in t], ["v1.0 · Gameplay · update v1.2 available"])
        self.open(self.app.show_mod, "m01")
        self.assertIn("Update to v1.2", self.texts())
        self.choose("install")
        self.assertEqual([item.mod_id for item in self.queue().items()], ["m01"])
        self.assertEqual(self.app.mod_updates(), {})
        self.open(self.app.show_mod, "m01")
        self.assertIn("Queued · View downloads", self.texts())

    def test_the_next_start_announces_a_waiting_update_again(self):
        self.refresh_with_update()
        self.app.win.destroy()
        shutil.rmtree(self.app.fifo_dir, ignore_errors=True)
        self.app = FixtureApp(self.app.fixture_status)
        self.settle()
        self.assertIsNone(self.app.toast)
        self.app.read_catalogs(None)  # what a start does; no refresh is due
        deadline = time.monotonic() + 5
        while self.app.toast is None and time.monotonic() < deadline:
            self.pump_for(0.01)
        self.assertIsNotNone(self.app.toast)
        self.assertEqual(self.app.toast["text"], "1 mod update available · see Downloads")

    def update_keys(self):
        return [key for key in self.control_keys() if key.startswith("update/")]

    def test_the_downloads_tab_offers_the_updates(self):
        self.refresh_with_update()
        self.tab("Downloads")
        self.assertNotIn("Nothing to download", self.texts())
        self.assertTrue([t for t in self.texts() if t.startswith("v1.0 → v1.2 · about 2.0 MB")])
        self.assertEqual(self.update_keys(), ["update/m01", "update/m01/details"])  # one needs no Update all
        self.choose("update/m01/details")
        self.assert_page("catalog-mod/m01")
        self.press("cancel")
        self.assert_page("menu/Downloads")
        self.choose("update/m01")
        item = self.queue().for_mod("m01")
        self.assertEqual(item.state, "queued")
        self.assertEqual(self.update_keys(), [])
        self.assertEqual(ui_gtk.nav_key(self.app.win.get_focus()), "download/%s/pause" % item.id)
        self.choose("download/%s/cancel" % item.id)
        self.assertEqual(self.update_keys(), [])  # listed above with Retry
        self.choose("download/%s/clear" % item.id)
        self.assertEqual(self.update_keys(), ["update/m01", "update/m01/details"])

    def test_update_all_queues_only_what_can_be_queued(self):
        self.refresh_with_update()
        mod = self.app.mod_updates()["m01"]
        updates = {key: copy.replace(mod, id=key, name=key) for key in ("m01", "m02", "m03")}
        updates["m02"].latest = copy.replace(mod.latest, links=[])
        waiting = lambda: {key: mod for key, mod in updates.items() if not self.app._waiting(key)}  # noqa: E731
        with mock.patch.object(self.app, "mod_updates", waiting), \
                mock.patch.object(app.catalog, "download_links", lambda links: links):
            self.tab("Downloads")
            self.assertEqual(self.update_keys(), ["update/m01", "update/m01/details", "update/m02/details",
                                                  "update/m03", "update/m03/details", "update/all"])
            self.choose("update/all")
            self.assertEqual([item.mod_id for item in self.queue().items()], ["m01", "m03"])
            self.assertEqual(self.update_keys(), ["update/m02/details"])

    def test_a_toast_goes_away_by_itself(self):
        with mock.patch.object(ui_gtk.Window, "TOAST_MS", 20):
            self.app.show_toast("Hello")
        self.pump_for(0.1)
        self.assertIsNone(self.app.toast)

    def test_an_automatic_update_is_queued_without_opening_the_catalogs(self):
        self.app.shop().set_update_type("m01", "Install")
        self.refresh_with_update()
        self.assertEqual([item.mod_id for item in self.queue().items()], ["m01"])
        self.assertIsNone(self.app.toast)

    def test_an_ignored_update_is_not_mentioned(self):
        self.app.shop().set_update_type("m01", "Ignore")
        self.refresh_with_update()
        self.assertIsNone(self.app.toast)
        self.assertEqual(self.app.mod_updates(), {})
        self.open(self.app.show_catalogs)
        self.assertFalse([t for t in self.texts() if "update v" in t])

    def test_an_update_waits_for_the_task_and_a_popup(self):
        release = self.start_refresh()
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_play(vanilla=True)
        self.finish_refresh(release)
        self.assertIsNone(self.app.toast)
        self.open(self.app.on_task_done, 12345, 0)
        self.app.alert("Hello", "A popup")
        self.app._check_updates_again()
        self.assertIsNone(self.app.toast)
        self.app.close_popup()
        self.assertFalse(self.app._check_updates_again())
        self.assertIsNone(self.app.toast)  # not at once
        self.app.alert("Hello", "A popup during the delay")
        self.pump_for(0.1)
        self.assertIsNone(self.app.toast)
        self.app.close_popup()
        self.wait_for_the_toast()
        self.assertIsNotNone(self.app.toast)

    # ---- preview pictures -----------------------------------------------------------------------

    PREVIEW_URL = "https://example.com/preview.png"

    def picture_fetches(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return TINY_GIF

        self.app.previews.fetcher = fetch
        self.addCleanup(self.app.previews.pause)
        return calls

    def test_no_pictures_are_prefetched_while_a_task_runs(self):
        with mock.patch.object(app.subprocess, "Popen", return_value=mock.Mock(pid=12345)), \
                mock.patch.object(app.GLib, "child_watch_add"):
            self.app.start_task(["--backup"])
        self.assertTrue(self.app.previews._paused)
        self.open(self.app.on_task_done, 12345, 0)
        self.assertFalse(self.app.previews._paused)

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
