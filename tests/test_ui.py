"""Tests for 7thDroid's window: lib/ui_model.py, lib/ui_gamepad.py, lib/ui.sh's request encoding, and
(under xvfb-run, with GTK 3 for Python) lib/ui_gtk.py answering every request.

    python3 -m unittest discover -s tests
    xvfb-run -a python3 -m unittest tests.test_ui      # includes the window
"""
import base64
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(REPO, "tests"))

import ui_gamepad  # noqa: E402
import ui_model  # noqa: E402
from xvfb import gtk_available  # noqa: E402
from ui_gamepad import (ABS_HAT0X, ABS_HAT0Y, ABS_RY, ABS_RZ, ABS_X, ABS_Y, ABS_Z,  # noqa: E402
                        BTN_EAST, BTN_NORTH, BTN_SOUTH, BTN_THUMBL, BTN_THUMBR, BTN_TL,
                        BTN_TL2, BTN_TR, BTN_TR2, BTN_WEST, EV_ABS, EV_KEY, Mapper)


class TabStripTest(unittest.TestCase):
    def test_fit(self):
        self.assertTrue(ui_model.tabs_fit([], 9, 0))
        self.assertTrue(ui_model.tabs_fit([100, 100], 10, 210))
        self.assertFalse(ui_model.tabs_fit([100, 100], 10, 209))

    def test_label_with_a_badge(self):
        self.assertEqual(ui_model.tab_label("Downloads", {"Downloads": "2"}), "Downloads 2")
        self.assertEqual(ui_model.tab_label("Play", {"Downloads": "2"}), "Play")
        self.assertEqual(ui_model.tab_label("Play", None), "Play")

    def test_pill_badge_is_for_the_other_tabs(self):
        names = ["Play", "Downloads", "Manage"]
        badges = {"Downloads": "!"}
        self.assertEqual(ui_model.pill_badge(names, 0, badges), "!")
        self.assertEqual(ui_model.pill_badge(names, 1, badges), "")
        self.assertEqual(ui_model.pill_badge(names, 0, {}), "")


    def test_downloads_badge(self):
        self.assertEqual(ui_model.downloads_badge({}), "")
        self.assertEqual(ui_model.downloads_badge({"active": 2, "failed": 0}), "2")
        self.assertEqual(ui_model.downloads_badge({"active": 0, "failed": 1}), "!")
        self.assertEqual(ui_model.downloads_badge({"active": 3, "failed": 1}), "3 !")


class ModelTest(unittest.TestCase):
    def test_log_lines_set_steps_apart(self):
        text = "\n==> One\n    did it\n\n==> Two\n==> Three\n    10%\r    50%\r    done\r\n"
        self.assertEqual(ui_model.log_lines(text), [
            ("One", True), ("    did it", False), ("", False), ("Two", True), ("", False), ("Three", True),
            ("    done", False)])
        # read in pieces, the blank line does not double or go missing
        self.assertEqual(ui_model.log_lines("==> Four\n", "    done"), [("", False), ("Four", True)])
        self.assertEqual(ui_model.log_lines("==> Four\n", ""), [("Four", True)])

    def test_the_launch_details_are_left_out(self):
        before, after = "==> Loading mods\n    1 mod(s)\n", "\n==> Starting the game\n      deep\n"
        details = ("    Launch details (2026-12-23)\n      7thDroid:      v1\n        a = 1\n\n"
                   "      FFNx.toml:     1 settings\n        b = 2\n")
        self.assertEqual(ui_model.without_details(before + details + after),
                         (before + "==> Starting the game\n      deep\n", False))
        # read in pieces
        cut = details.index("        a = 1")
        head, rest = details[:cut], details[cut:]
        self.assertEqual(ui_model.without_details(before + head), (before, True))
        self.assertEqual(ui_model.without_details(rest, True), ("", True))
        self.assertEqual(ui_model.without_details("    Finished.\n", True), ("    Finished.\n", False))

    def test_the_launch_details_start_as_the_page_expects(self):
        import launch_info
        lines = ["    " + line for line in launch_info.render_text({"settings": {}, "ffnx_toml": ["a = 1"]})]
        self.assertTrue(lines[0].startswith(ui_model.DETAILS_START))
        self.assertTrue(all(line.startswith(ui_model.DETAILS_INDENT) for line in lines[1:]))

    def test_friendly_paths(self):
        self.assertEqual(ui_model.friendly_path("/root/Storage/Download/ff7/setup.exe"), "Downloads/ff7/setup.exe")
        self.assertEqual(ui_model.friendly_path("/root/Storage/Documents"), "Documents")
        self.assertEqual(ui_model.friendly_path("/root/Storage/DCIM"), "Phone storage/DCIM")
        self.assertEqual(ui_model.friendly_path("/root/Storage/Downloads2"), "Phone storage/Downloads2")
        self.assertEqual(ui_model.friendly_path("/opt/games"), "/opt/games")

    def test_list_folder_filters_and_sorts(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("b.ISO", "a.iso", "notes.txt", ".hidden.iso", "Setup.EXE"):
                open(os.path.join(d, name), "w").close()
            for name in ("Zeta", "alpha", ".cache"):
                os.mkdir(os.path.join(d, name))
            folders, files = ui_model.list_folder(d, ["*.iso", "*.ISO"], True)
            self.assertEqual(folders, ["alpha", "Zeta"])
            self.assertEqual(files, ["a.iso", "b.ISO"])
            self.assertEqual(ui_model.list_folder(d, [], False), (["alpha", "Zeta"], []))
            self.assertEqual(ui_model.list_folder(d, [], True)[1], ["a.iso", "b.ISO", "notes.txt", "Setup.EXE"])
        self.assertEqual(ui_model.list_folder("/no/such/folder", [], True), ([], []))

    def test_human_size(self):
        self.assertEqual(ui_model.human_size(512), "512 bytes")
        self.assertEqual(ui_model.human_size(1536), "1.5 KB")
        self.assertEqual(ui_model.human_size(3 * 1024 ** 3), "3.0 GB")

    def test_cancel_words(self):
        self.assertEqual(ui_model.cancel_words(["--install"]),
                         ("Cancel installation", "Installation cancelled"))
        self.assertEqual(ui_model.cancel_words(["--install-ffnx"]),
                         ("Cancel FFNx install", "FFNx installation cancelled"))
        self.assertEqual(ui_model.cancel_words(["--backup"]), ("", ""))

    def test_setup_steps(self):
        no_game = {"installed": False, "ffnx_state": ""}
        steps = ui_model.setup_steps(no_game, False, False)
        self.assertEqual([step["key"] for step in steps],
                         ["game", "ffnx", "steam"])
        self.assertFalse(ui_model.setup_required_done(steps))
        self.assertEqual(ui_model.setup_next(steps)["key"], "game")

        installed = {"installed": True, "ffnx_state": "current"}
        steps = ui_model.setup_steps(installed, False, False)
        self.assertTrue(ui_model.setup_required_done(steps))
        self.assertEqual(ui_model.setup_next(steps)["key"], "steam")
        self.assertTrue(steps[-1]["optional"])

        steps = ui_model.setup_steps(installed, False, True)
        self.assertTrue(ui_model.setup_required_done(steps))
        self.assertIsNone(ui_model.setup_next(steps))

    def test_log_excerpt(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "install.log")

            def write(lines):
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))

            write(["line %d" % i for i in range(1, 6)])
            self.assertEqual(ui_model.log_excerpt(path),
                             ("\n".join("line %d" % i for i in range(1, 6)), False))

            write(["line %d" % i for i in range(1, 101)])
            text, truncated = ui_model.log_excerpt(path)
            self.assertEqual(len(text.splitlines()), 100)
            self.assertFalse(truncated)

            write(["line %d" % i for i in range(1, 102)])
            text, truncated = ui_model.log_excerpt(path)
            self.assertEqual(text.splitlines()[0], "line 2")
            self.assertEqual(text.splitlines()[-1], "line 101")
            self.assertEqual(len(text.splitlines()), 100)
            self.assertTrue(truncated)

            # A log larger than the read window starts mid-file: the partial first line is dropped.
            write(["x" * 1024 for _ in range(300)])
            text, truncated = ui_model.log_excerpt(path)
            self.assertTrue(truncated)
            self.assertEqual(len(text.splitlines()), 100)
            self.assertEqual(text.splitlines()[0], "x" * 1024)

            self.assertEqual(ui_model.log_excerpt(os.path.join(d, "missing")), ("", False))


class MapperTest(unittest.TestCase):
    def test_buttons(self):
        m = Mapper()
        self.assertEqual(m.feed(EV_KEY, BTN_SOUTH, 1, 0), ["activate"])
        self.assertEqual(m.feed(EV_KEY, BTN_SOUTH, 0, 0), [])
        self.assertEqual(m.feed(EV_KEY, BTN_TL, 1, 0), ["prev_tab", ("hold", "lb", True)])
        self.assertEqual(m.feed(EV_KEY, BTN_TL, 0, 0), [("hold", "lb", False)])
        self.assertEqual(m.feed(EV_KEY, BTN_TR, 1, 0), ["next_tab", ("hold", "rb", True)])
        self.assertEqual(m.feed(EV_KEY, BTN_TR, 0, 0), [("hold", "rb", False)])
        self.assertEqual(m.feed(EV_KEY, BTN_TL2, 1, 0), ["prev_tab", ("hold", "lt", True)])
        self.assertEqual(m.feed(EV_KEY, BTN_TL2, 0, 0), [("hold", "lt", False)])
        self.assertEqual(m.feed(EV_KEY, BTN_TR2, 1, 0), ["next_tab", ("hold", "rt", True)])
        self.assertEqual(m.feed(EV_KEY, BTN_TR2, 0, 0), [("hold", "rt", False)])
        self.assertEqual(m.feed(EV_KEY, BTN_EAST, 1, 0), ["cancel"])
        self.assertEqual(m.feed(EV_KEY, BTN_EAST, 0, 0), [])

    def test_the_keyboard_buttons_report_on_press(self):
        m = Mapper()
        # DroidDeck's pad names evdev 307 X and 308 Y (opposite Linux's usual faces), as
        # Steam's own keyboard shows: 307 is Backspace, 308 is Space.
        self.assertEqual(m.feed(EV_KEY, BTN_NORTH, 1, 0), ["x"])
        self.assertEqual(m.feed(EV_KEY, BTN_NORTH, 0, 0), [])
        self.assertEqual(m.feed(EV_KEY, BTN_WEST, 1, 0), ["y"])
        self.assertEqual(m.feed(EV_KEY, BTN_THUMBL, 1, 0), ["l3"])
        self.assertEqual(m.feed(EV_KEY, BTN_THUMBR, 1, 0), ["r3"])
        self.assertEqual(m.feed(EV_KEY, BTN_NORTH, 2, 0), [], "autorepeat isn't a press")

    def test_trigger_axes_switch_tabs_once_per_pull(self):
        m = Mapper({ABS_Z: (0, 255), ABS_RZ: (0, 255)})
        self.assertEqual(m.feed(EV_ABS, ABS_Z, 255, 0), ["prev_tab", ("hold", "lt", True)])
        self.assertEqual(m.feed(EV_ABS, ABS_Z, 255, 0), [], "held trigger doesn't repeat")
        self.assertEqual(m.feed(EV_ABS, ABS_Z, 0, 0), [("hold", "lt", False)])
        self.assertEqual(m.feed(EV_ABS, ABS_RZ, 255, 0), ["next_tab", ("hold", "rt", True)])
        self.assertEqual(m.feed(EV_ABS, ABS_RZ, 0, 0), [("hold", "rt", False)])
        self.assertEqual(m.feed(EV_KEY, BTN_SOUTH, 2, 0), [], "autorepeat isn't a press")

    def test_dpad_hat_repeats_while_held(self):
        m = Mapper()
        self.assertEqual(m.feed(EV_ABS, ABS_HAT0Y, 1, 10.0), ["down"])
        self.assertEqual(m.tick(10.2), [])
        self.assertEqual(m.tick(10.36), ["down"])
        self.assertEqual(m.tick(10.40), [])
        self.assertEqual(m.tick(10.49), ["down"])
        self.assertEqual(m.feed(EV_ABS, ABS_HAT0Y, 0, 10.5), [])
        self.assertEqual(m.tick(11.0), [])
        self.assertFalse(m.active())
        self.assertEqual(m.feed(EV_ABS, ABS_HAT0X, -1, 12.0), ["left"])

    def test_left_stick_uses_the_device_range_and_deadzone(self):
        m = Mapper({ABS_X: (0, 255), ABS_Y: (0, 255)})
        self.assertEqual(m.feed(EV_ABS, ABS_X, 128, 0), [])
        self.assertEqual(m.feed(EV_ABS, ABS_Y, 150, 0), [], "inside the deadzone")
        self.assertEqual(m.feed(EV_ABS, ABS_Y, 0, 0), ["up"])
        self.assertEqual(m.feed(EV_ABS, ABS_Y, 128, 0), [])
        m2 = Mapper()
        self.assertEqual(m2.feed(EV_ABS, ABS_X, 32767, 0), ["right"])

    def test_right_stick_scrolls(self):
        m = Mapper()
        m.feed(EV_ABS, ABS_RY, 32767, 0)
        self.assertTrue(m.active())
        actions = m.tick(0.03)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0][0], "scroll")
        self.assertGreater(actions[0][1], 0.9)
        m.feed(EV_ABS, ABS_RY, 0, 0.1)
        self.assertEqual(m.tick(0.2), [])

    def test_neutral_needs_every_button_released(self):
        for code in (BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR, BTN_TL2, BTN_TR2,
                     BTN_THUMBL, BTN_THUMBR, ui_gamepad.BTN_DPAD_DOWN):
            m = Mapper()
            self.assertTrue(m.neutral())
            m.feed(EV_KEY, code, 1, 0)
            self.assertFalse(m.neutral(), code)
            m.feed(EV_KEY, code, 2, 0)
            self.assertFalse(m.neutral(), code)
            m.feed(EV_KEY, code, 0, 0)
            self.assertTrue(m.neutral(), code)

    def test_neutral_ignores_buttons_the_window_does_not_use(self):
        m = Mapper()
        m.feed(EV_KEY, 316, 1, 0)  # guide: Steam can keep its release for itself
        self.assertTrue(m.neutral())

    def test_neutral_needs_the_hat_sticks_and_triggers_at_rest(self):
        ranges = {ABS_Z: (0, 255), ABS_RZ: (0, 255)}
        for code, pushed in ((ABS_HAT0X, 1), (ABS_HAT0Y, -1), (ABS_X, 32767), (ABS_Y, -32767),
                             (ui_gamepad.ABS_RX, 32767), (ABS_RY, -32767), (ABS_Z, 255), (ABS_RZ, 255)):
            m = Mapper(ranges)
            m.feed(EV_ABS, code, pushed, 0)
            self.assertFalse(m.neutral(), code)
            m.feed(EV_ABS, code, 0, 0)
            self.assertTrue(m.neutral(), code)

    def test_pads_are_neutral_only_together(self):
        pads = ui_gamepad.Pads()
        self.assertTrue(pads.neutral())
        for number in (0, 1):
            pads.pads[number] = ui_gamepad.Pad(number, -1, "pad", {})
        pads.pads[1].mapper.feed(EV_KEY, BTN_SOUTH, 1, 0)
        self.assertFalse(pads.neutral())

    def test_pad_reads_events_after_settling(self):
        r, w = os.pipe()
        try:
            os.set_blocking(r, False)
            pad = ui_gamepad.Pad("/dev/input/event-test", r, "Xbox 360 Controller (0)", {})
            event = ui_gamepad.EVENT
            os.write(w, event.pack(0, 0, EV_KEY, BTN_SOUTH, 1) + event.pack(0, 0, 0, 0, 0))
            self.assertEqual(pad.read(), [], "state reported on open isn't a press")
            pad.opened -= 1.0
            os.write(w, event.pack(0, 0, EV_KEY, BTN_SOUTH, 0) + event.pack(0, 0, EV_KEY, BTN_SOUTH, 1)[:10])
            self.assertEqual(pad.read(), [])
            os.write(w, event.pack(0, 0, EV_KEY, BTN_SOUTH, 1)[10:])
            self.assertEqual(pad.read(), ["activate"], "an event split across reads still counts")
        finally:
            os.close(w)
            os.close(r)

    def test_ioctl_numbers(self):
        self.assertEqual(ui_gamepad.eviocgname(256), 0x81004506)
        self.assertEqual(ui_gamepad.eviocgabs(ABS_Y), 0x80184541)


class BashEncodingTest(unittest.TestCase):
    """lib/ui.sh's JSON strings, as the window reads them."""

    def test_strings_round_trip(self):
        text = 'C:\\7thDroid\t"quoted"\nline two & <markup> \u00e9 $HOME `x`'
        env = dict(os.environ, X=text, STATE_DIR=tempfile.gettempdir())
        out = subprocess.run(["bash", "-c", '. "$1"; ui_str "$X"; echo; ui_strs "$X" b ""', "-",
                              os.path.join(LIB, "ui.sh")], capture_output=True, text=True, env=env, check=True).stdout
        first, second = out.splitlines()
        self.assertEqual(json.loads(first, strict=False), text)
        self.assertEqual(json.loads(second, strict=False), [text, "b", ""])


HEADING_PROBE = """
import sys, time
sys.path.insert(0, sys.argv[1])
import ui_gtk
from gi.repository import Gdk, Gtk

css = Gtk.CssProvider()
css.load_from_data(ui_gtk.CSS.format(**dict(ui_gtk.DARK, **ui_gtk.SIZES)).encode())
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
window = Gtk.Window()
widget = ui_gtk.heading("APPEARANCE")
window.add(widget)
window.show_all()
end = time.monotonic() + 1
while time.monotonic() < end:
    Gtk.main_iteration_do(False)
    time.sleep(0.01)
print(widget.get_preferred_height()[1], widget.get_layout().get_pixel_size()[1])
"""


@unittest.skipUnless(gtk_available(), "needs GTK 3 for Python and xvfb-run")
class HeadingTest(unittest.TestCase):
    def test_a_section_heading_is_as_tall_as_its_text(self):
        result = subprocess.run([sys.executable, "-c", HEADING_PROBE, LIB], capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        widget, text = result.stdout.split()
        self.assertEqual(widget, text)


@unittest.skipUnless(gtk_available(), "needs GTK 3 for Python and xvfb-run")
class WindowTest(unittest.TestCase):
    """The real window, answering each page with its default (SEVENTHDROID_UI_AUTOANSWER)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.req, self.resp = os.path.join(self.dir, "req"), os.path.join(self.dir, "resp")
        os.mkfifo(self.req)
        os.mkfifo(self.resp)
        self.req_fd = os.open(self.req, os.O_RDWR)
        self.resp_fd = os.open(self.resp, os.O_RDWR)
        env = dict(os.environ, SEVENTHDROID_UI_AUTOANSWER="1", SEVENTHDROID_UI_WINDOWED="1")
        self.proc = subprocess.Popen([sys.executable, os.path.join(LIB, "ui_gtk.py"), "--req", self.req,
                                      "--resp", self.resp, "--owner", str(os.getpid())], env=env,
                                     stderr=subprocess.PIPE)
        self.buffer = b""
        self.assertEqual(self.read_line(), "ready")

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(5)
        self.proc.stderr.close()
        os.close(self.req_fd)
        os.close(self.resp_fd)
        shutil.rmtree(self.dir)

    def read_line(self, timeout=20):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            # asked before the read: a window that replies and quits at once is not a failure
            gone = self.proc.poll() is not None
            os.set_blocking(self.resp_fd, False)
            try:
                self.buffer += os.read(self.resp_fd, 65536)
            except BlockingIOError:
                if gone:
                    self.fail("no reply; window stderr: %s"
                              % self.proc.stderr.read1(65536).decode(errors="replace"))
                if time.monotonic() > deadline:
                    self.fail("no reply in time")
                time.sleep(0.02)
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line.decode()

    def ask(self, **request):
        os.write(self.req_fd, (json.dumps(request) + "\n").encode())
        return self.read_line()

    @staticmethod
    def value(reply):
        status, _, data = reply.partition(" ")
        return status, base64.b64decode(data).decode() if data else ""

    def test_every_page_answers(self):
        self.assertEqual(self.ask(op="question", text="Install?", ok="Yes", cancel="No", default="y"), "ok")
        self.assertEqual(self.ask(op="question", text="Back up?", default="n"), "cancel")
        self.assertEqual(self.value(self.ask(op="entry", text="Where?", default="/root/Games")), ("ok", "/root/Games"))
        self.assertEqual(self.value(self.ask(op="choose", text="Which?", options=["One", "Two"])), ("ok", "0"))
        self.assertEqual(self.ask(op="paths", title="Pick", kind="files", patterns=["*.iso"], filter="Discs",
                                  start=self.dir), "cancel")
        self.assertEqual(self.ask(op="progress_begin", title="Installing", log=os.path.join(self.dir, "none.log")), "ok")
        task_log = os.path.join(self.dir, "task.log")
        with open(task_log, "w", encoding="utf-8") as f:
            f.write("\n==> Step one\n    Doing it\n")
        self.assertEqual(self.ask(op="progress_begin", title="Installing", log=task_log), "ok")
        self.assertEqual(self.ask(op="progress", step="Step one", text="Doing it"), "ok")
        self.assertEqual(self.ask(op="question", text="Asked during the task", default="y"), "ok")
        self.assertEqual(self.ask(op="progress", step="Step two"), "ok")
        self.assertEqual(self.ask(op="progress_end"), "ok")
        self.assertEqual(self.ask(op="info", text="Note"), "ok")
        log = os.path.join(self.dir, "install.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write("\n".join("line %d" % i for i in range(1, 151)))
        self.assertEqual(self.ask(op="error", text="It broke", log=log), "ok")
        self.assertEqual(self.ask(op="error", text="It broke again"), "ok")
        self.assertEqual(self.ask(op="done", text="Finished"), "ok")
        self.assertEqual(self.ask(op="game", running=True), "ok")
        self.assertEqual(self.ask(op="game", running=False), "ok")
        self.assertTrue(self.ask(op="nonsense").startswith("error"))
        self.assertEqual(self.ask(op="close"), "ok")
        self.assertEqual(self.proc.wait(10), 0)

    def test_closes_when_its_script_is_gone(self):
        owner = subprocess.Popen(["sleep", "30"])
        env = dict(os.environ, SEVENTHDROID_UI_WINDOWED="1")
        other = subprocess.Popen([sys.executable, os.path.join(LIB, "ui_gtk.py"), "--req", self.req, "--resp",
                                  self.resp, "--owner", str(owner.pid)], env=env, stderr=subprocess.DEVNULL)
        try:
            owner.kill()
            owner.wait()
            self.assertEqual(other.wait(15), 0)
        finally:
            if other.poll() is None:
                other.kill()


class TaskEnvTest(unittest.TestCase):
    def test_steams_overlay_is_kept_for_the_game(self):
        both = "/s/bin32/gameoverlayrenderer.so:/s/bin64/gameoverlayrenderer.so"
        env = {"HOME": "/root", "LD_PRELOAD": both}
        self.assertEqual(ui_model.task_env(env), {"HOME": "/root", "SEVENTHDROID_GAME_PRELOAD": both})
        self.assertEqual(env["LD_PRELOAD"], both)

    def test_other_preloads_stay(self):
        mixed = "/usr/lib/a.so /s/bin64/gameoverlayrenderer.so:/usr/lib/b.so"
        self.assertEqual(ui_model.task_env({"LD_PRELOAD": mixed}),
                         {"LD_PRELOAD": "/usr/lib/a.so:/usr/lib/b.so", "SEVENTHDROID_GAME_PRELOAD": mixed})

    def test_nothing_changes_without_the_overlay(self):
        for env in ({}, {"LD_PRELOAD": "/usr/lib/a.so /usr/lib/b.so"}):
            self.assertEqual(ui_model.task_env(env), env)
        self.assertEqual(ui_model.task_env({"SEVENTHDROID_GAME_PRELOAD": "stale"}), {})


if __name__ == "__main__":
    unittest.main()
