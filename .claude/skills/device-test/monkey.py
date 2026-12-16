#!/usr/bin/env python3
"""A user at the controller: browse the running app with a virtual pad, to look for crashes.

Run inside the DroidDeck session, beside the app the user launches from its tile, with Detailed logs on
(Settings > Debug), which makes the app write its UI trace to ui-trace.jsonl in its state folder:

    python3 -I monkey.py [--minutes 20] [--seed 1] [--speed 1] [--session] [--log monkey.log]

(--trace names another trace file, such as one set with SEVENTHDROID_UI_TRACE.)

It makes its own Xbox 360-style pad through /dev/uinput, which DroidDeck's input layer emulates for
guest programs, so the app reads its presses exactly as it reads the session's pad, at the speed of
a real one (an input through DroidDeck's agent costs about a second of Java start-up). The fake-input
settings come from the app's own environment. After each input it reads the page, selection and
popup from the trace.

It behaves like a person with something in mind, one errand at a time:
  installed  open Installed mods, scroll to a mod, open it, look at it for a moment or a while
             (now and then its catalog page too, or a scroll down its page), go back, pick another
             With --favour, most picks are those mods (found by scrolling to them).
  catalog    the same through Downloads > Browse catalogs
  wander     a few moves and tab switches anywhere, the odd mashed B
With --session it follows a settings session instead: Play with mods (the game is ended after 8-20 s),
review the Settings tab changing some values, play again, then go through every installed mod in list
order (its page, Configure, some options changed, back to the mod page, back to the list), play, and the
mods again, until time is up. Changes stay: the device is a test device.
Lists are scrolled at a person's pace (a press every 0.1-0.4 s), and a mod page is sometimes left at
once and sometimes watched for several seconds, so page changes meet the preview at every stage.

Outside --session it only browses: A is only sent when the selected control's key is on the SAFE_FOCUS
list (rows that open pages, Back, the search box); a popup is closed with B and a page off the SAFE_PAGE
list is left with B. That keeps a browsing run on course (an Uninstall would take away the mod under
test, Update or repair starts a long task); it is not there to protect the device, which is a test device.

Every input and where it led goes to --log, with the seed, and a summary at the end. Every 20 inputs
it also logs the app's memory (resident, peak, anonymous, address space, threads, open files) and the
system's available memory, with the page on screen. It ends after
--minutes, or when the app's process is gone; then the end of the log and the fault handler's output
in 7thdroid.log tell what happened.
"""

import argparse
import collections
import json
import os
import random
import re
import struct
import sys
import time

PROCESS = "lib/app.py"
TABS = ["Play", "Downloads", "Manage", "Settings", "Logs"]
SAFE_PAGE = re.compile(
    r"^(menu/(Play|Manage|Downloads|Settings|Logs)|installed|mod/[^/]+|catalogs|catalog-mod/[^/]+|"
    r"readme/[^/]+|configure/[^/]+)$")
# Controls A may press: they open a page or the search box (closed again with B) and change nothing.
# A list row's own key is "mod/<id>"; its ▲ and ▼ (mod/<id>/up, /down) move it in the profile.
SAFE_FOCUS = re.compile(
    r"^(mod/[^/]+|catalog/[^/]+|back|search|Installed mods|Catalogs|Browse catalogs|Catalog page|"
    r"Open Installed mods|Configure)$")
MOD_ROW = re.compile(r"^mod/[^/]+$")
CATALOG_ROW = re.compile(r"^catalog/[^/]+$")
# Settings a session may change: every switch and choice on the Settings tab (rows that open pages
# have keys with spaces or are "back").
SETTING = re.compile(r"^(?!back$)[A-Za-z0-9_]+$")
ERRANDS = {"installed": 55, "catalog": 30, "wander": 15}


class Gone(Exception):
    """The app's process is gone."""


# Linux input constants (linux/input-event-codes.h, linux/uinput.h; 64-bit layouts).
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BUTTONS = {"a": 304, "b": 305, "x": 307, "y": 308, "lb": 310, "rb": 311, "select": 314, "start": 315}
HAT = {"up": (17, -1), "down": (17, 1), "left": (16, -1), "right": (16, 1)}
ABS_RANGE = {0: 32767, 1: 32767, 3: 32767, 4: 32767, 2: 255, 5: 255, 16: 1, 17: 1}
ABS_RY = 4
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045567
UI_DEV_SETUP, UI_ABS_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405C5503, 0x401C5504, 0x5501, 0x5502


class VirtualPad:
    """An Xbox 360-style pad made through /dev/uinput, which DroidDeck's input layer emulates for
    guest programs (FAKE_EVDEV_UINPUT=1): the app finds it at its next scan, within 2 s, and reads it
    like the pad DroidDeck gives every session."""

    def __init__(self):
        import fcntl
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
        for code in BUTTONS.values():
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
        for code, top in ABS_RANGE.items():
            fcntl.ioctl(self.fd, UI_SET_ABSBIT, code)
            low = -top - 1 if top > 255 else (-1 if top == 1 else 0)
            fcntl.ioctl(self.fd, UI_ABS_SETUP, struct.pack("<HH6i", code, 0, 0, low, top, 0, 0, 0))
        name = b"7thDroid test pad"
        fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack("<4H80sI", 3, 0x045E, 0x028E, 1, name, 0))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)

    def emit(self, events):
        data = b"".join(struct.pack("<qqHHi", 0, 0, t, c, v) for t, c, v in events)
        os.write(self.fd, data + struct.pack("<qqHHi", 0, 0, EV_SYN, 0, 0))

    def press(self, button, hold=0.05):
        if button in HAT:
            code, value = HAT[button]
            self.emit([(EV_ABS, code, value)])
            time.sleep(hold)
            self.emit([(EV_ABS, code, 0)])
        else:
            self.emit([(EV_KEY, BUTTONS[button], 1)])
            time.sleep(hold)
            self.emit([(EV_KEY, BUTTONS[button], 0)])

    def stick(self, dy, ms):
        self.emit([(EV_ABS, ABS_RY, int(dy * 32767))])
        time.sleep(ms / 1000)
        self.emit([(EV_ABS, ABS_RY, 0)])

    def close(self):
        import fcntl
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


class Device:
    """The app as seen from inside the guest: a virtual pad to press, its trace file to read."""

    def __init__(self, trace):
        self.trace = trace
        self.pad = VirtualPad()
        self.lines = self._count()

    def _count(self):
        try:
            with open(self.trace, "rb") as f:
                return f.read().count(b"\n")
        except OSError:
            return 0

    def send(self, requests, gap=0.0):
        """Send REQUESTS, wait for the trace to settle, return its last record (or None)."""
        before = self._count()
        for i, (kind, *rest) in enumerate(requests):
            if i and gap:
                time.sleep(gap)
            if kind == "pad":
                self.pad.press(rest[0])
            else:
                self.pad.stick(*rest)
        # The app writes a trace line once the result is laid out; then let it stay quiet a moment.
        deadline = time.monotonic() + 1.5
        while self._count() == before and time.monotonic() < deadline:
            time.sleep(0.01)
        quiet, last = 0.0, self._count()
        while quiet < 0.05:
            time.sleep(0.01)
            now = self._count()
            quiet, last = (quiet + 0.01, last) if now == last else (0.0, now)
        return self.state()

    def state(self):
        try:
            with open(self.trace, "rb") as f:
                return json.loads(f.read().rstrip().rsplit(b"\n", 1)[-1])
        except (OSError, ValueError, IndexError):
            return None

    def memory(self):
        """The app's memory and the system's, for the log: a dict, or None when the app is gone."""
        pid = self.app_pid()
        if pid is None:
            return None
        info = {}
        try:
            with open("/proc/%d/status" % pid) as f:
                for line in f:
                    key, _, value = line.partition(":")
                    if key in ("VmRSS", "VmHWM", "VmSize", "RssAnon", "RssFile", "RssShmem", "Threads"):
                        info[key] = int(value.split()[0])
            info["fds"] = len(os.listdir("/proc/%d/fd" % pid))
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        info["MemAvailable"] = int(line.split()[1])
        except OSError:
            pass
        return info

    def app_pid(self):
        for pid in os.listdir("/proc"):
            if pid.isdigit() and int(pid) != os.getpid():
                try:
                    with open("/proc/%s/cmdline" % pid, "rb") as f:
                        if PROCESS.encode() in f.read():
                            return int(pid)
                except OSError:
                    pass
        return None

    def alive(self):
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    with open("/proc/%s/cmdline" % pid, "rb") as f:
                        if PROCESS.encode() in f.read() and int(pid) != os.getpid():
                            return True
                except OSError:
                    pass
        return False


def app_environment():
    """The fake-input settings of the running app, which this process needs to make its pad."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                if PROCESS.encode() not in f.read():
                    continue
            with open("/proc/%s/environ" % pid, "rb") as f:
                pairs = [item.split(b"=", 1) for item in f.read().split(b"\0") if b"=" in item]
        except OSError:
            continue
        return {k.decode(): v.decode() for k, v in pairs
                if k.startswith((b"FAKE_EVDEV", b"LD_PRELOAD"))}
    return None


def game_pids():
    """The game's processes (the exe under Wine and its launchers)."""
    found = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open("/proc/%s/cmdline" % pid, "rb") as f:
                    command = f.read().lower()
                if b"ff7_en.exe" in command or b"\\ff7.exe" in command:
                    found.append(int(pid))
            except OSError:
                pass
    return found


def pad(button):
    return ("pad", button)


def stick(dy, ms):
    return ("stick", dy, ms)


class Bot:
    def __init__(self, device, rng, speed, log, favour=()):
        self.device, self.rng, self.speed, self.log = device, rng, speed, log
        self.favour = list(favour)
        self.state = device.state() or {}
        self.inputs = 0
        self.pages = collections.Counter()
        self.opened = collections.Counter()
        self.skipped = collections.Counter()

    # ---- basics ---------------------------------------------------------------------------------

    @property
    def page(self):
        return self.state.get("page") or ""

    @property
    def focus(self):
        return self.state.get("focus") or ""

    def pause(self, low, high):
        time.sleep(self.rng.uniform(low, high) * self.speed)

    def press(self, *buttons, note=None, gap=0.1):
        before = (self.page, self.focus)
        record = self.device.send([pad(b) for b in buttons], gap=gap * self.speed)
        self.after(note or " ".join(buttons), before, record)

    def scroll(self, dy, ms):
        before = (self.page, self.focus)
        self.after("stick %+d %d ms" % (dy, ms), before, self.device.send([stick(dy, ms)]))

    def after(self, note, before, record):
        if record is not None:
            self.state = record
        self.inputs += 1
        self.pages[self.page] += 1
        if self.page != before[0] and self.page.startswith(("mod/", "catalog-mod/")):
            self.opened[self.page.split("/")[0]] += 1
        self.log.write("%5d %s  %-28s | %s -> %s | %s\n" % (
            self.inputs, time.strftime("%H:%M:%S"), note, before[0], self.page, self.focus))
        self.log.flush()
        if self.inputs % 20 == 0:
            memory = self.device.memory()
            if memory is None:
                raise Gone()
            self.log.write("== memory on %s: rss %d MB (peak %d MB; anon %d, file %d, shmem %d MB), size %d MB, "
                           "%d threads, %d fds; system available %d MB\n" % (
                               self.page, memory.get("VmRSS", 0) // 1024, memory.get("VmHWM", 0) // 1024,
                               memory.get("RssAnon", 0) // 1024, memory.get("RssFile", 0) // 1024,
                               memory.get("RssShmem", 0) // 1024, memory.get("VmSize", 0) // 1024,
                               memory.get("Threads", 0), memory.get("fds", 0),
                               memory.get("MemAvailable", 0) // 1024))

    def a(self):
        """A on the selection, if that is safe; otherwise count it and do nothing."""
        if SAFE_FOCUS.match(self.focus) and SAFE_PAGE.match(self.page):
            self.press("a")
            return True
        self.skipped[(self.page, self.focus)] += 1
        return False

    def tidy(self):
        """Close popups and leave pages that are not safe to stay on."""
        for _ in range(6):
            if not self.state.get("popup") and SAFE_PAGE.match(self.page):
                return
            self.press("b", note="b (tidy)")

    def to_menu(self):
        for _ in range(6):
            self.tidy()
            if self.page.startswith("menu/"):
                return True
            self.press("b", note="b (to menu)")
        return self.page.startswith("menu/")

    def to_tab(self, name):
        if not self.to_menu():
            return False
        for _ in range(len(TABS)):
            current = self.page.split("/", 1)[1]
            if current == name:
                return True
            if current not in TABS:
                return False
            self.press("rb" if TABS.index(name) > TABS.index(current) else "lb")
            self.pause(0.1, 0.3)
        return self.page == "menu/" + name

    def move(self, way, times):
        """Press WAY up to TIMES times, turning round at the end of the list. Returns the way."""
        for _ in range(times):
            before = self.focus
            self.press(way)
            if self.focus == before:
                way = "up" if way == "down" else "down"
            self.pause(0.05, 0.3)
        return way

    def to_top(self):
        """Up until the selection stops moving: the first control of the page."""
        for _ in range(60):
            before = self.focus
            self.press("up")
            if self.focus == before:
                return

    def select(self, pattern, limit=25):
        """Move the selection until its key matches PATTERN, turning round at either end."""
        way, turns = "down", 0
        for _ in range(2 * limit):
            if pattern.match(self.focus):
                return True
            before = self.focus
            self.press(way)
            self.pause(0.05, 0.25)
            if self.focus == before:
                way, turns = ("up" if way == "down" else "down"), turns + 1
                if turns > 2:
                    break
        return pattern.match(self.focus) is not None

    def look_at_page(self):
        """On a mod page: a glance or a long look, sometimes a scroll, sometimes its catalog page."""
        roll = self.rng.random()
        if roll < 0.25:
            self.pause(0.0, 0.4)  # changed its mind at once
        elif roll < 0.75:
            self.pause(0.8, 3.0)
        else:
            self.pause(3.0, 8.0)  # watches the preview
        if self.rng.random() < 0.3:
            self.scroll(1, self.rng.choice((400, 900, 1800)))
            self.pause(0.3, 2.0)
            if self.rng.random() < 0.5:
                self.scroll(-1, 1500)
        favoured = any(self.page.lower() == ("mod/" + m).lower() for m in self.favour)
        if self.page.startswith("mod/") and self.rng.random() < (0.5 if favoured else 0.3):
            if self.select(re.compile(r"^Catalog page$"), limit=6) and self.a():
                self.pause(0.3, 4.0)
                self.press("b")
                self.pause(0.1, 1.0)

    # ---- errands --------------------------------------------------------------------------------

    def browse(self, tab, entry, list_page, row):
        if not self.to_tab(tab) or not self.select(re.compile("^%s$" % re.escape(entry)), 12):
            return
        if not self.a() or self.page != list_page:
            return
        for _ in range(self.rng.randint(2, 7)):
            self.pause(0.2, 1.2)
            if list_page == "installed" and self.favour and self.rng.random() < 0.6:
                # One of the mods under suspicion: look for it as a person scrolling the list would.
                wanted = self.rng.choice(self.favour)
                self.select(re.compile(r"^mod/%s$" % re.escape(wanted), re.I), limit=30)
            else:
                self.move(self.rng.choice(("down", "down", "up")), self.rng.choice((0, 1, 1, 2, 3, 5, 8)))
            if not row.match(self.focus):
                self.select(row, limit=4)
            if not self.a():
                continue
            if self.page.startswith(("mod/", "catalog-mod/")):
                self.look_at_page()
                if self.rng.random() < 0.15:
                    self.press("b", "b", note="b b", gap=0.08)  # one B too many
                else:
                    self.press("b")
            self.tidy()
            if self.page != list_page:
                return
        if self.rng.random() < 0.5:
            self.press("b")

    def wander(self):
        for _ in range(self.rng.randint(3, 10)):
            self.tidy()
            roll = self.rng.random()
            if roll < 0.55:
                self.press(self.rng.choice(("down", "down", "up", "left", "right")))
            elif roll < 0.75 and self.page.startswith("menu/"):
                self.press(self.rng.choice(("lb", "rb")))
            elif roll < 0.85:
                self.scroll(self.rng.choice((1, -1)), self.rng.choice((300, 800, 1500)))
            elif roll < 0.92 and not self.page.startswith("menu/"):
                self.press(*["b"] * self.rng.randint(2, 4), note="mash b", gap=0.08)
            else:
                self.a()
            self.pause(0.1, 0.8)

    # ---- a settings session: play, review and change settings, play again ------------------------

    def play(self):
        """Play with mods, stay in the game a short while, end it the way a crash or quit would."""
        if not self.to_tab("Play") or not self.select(re.compile(r"^Play with mods$"), 6):
            return
        self.log.write("== play\n")
        self.press("a", note="a (play with mods)")
        if (self.state or {}).get("focus") == "Play anyway":  # the mod-problems page: a player goes on
            self.press("a", note="a (play anyway)")
        deadline = time.monotonic() + 120
        while not game_pids() and time.monotonic() < deadline:
            time.sleep(1)
            if not self.device.alive():
                raise Gone()
        if not game_pids():
            self.log.write("== the game did not start\n")
            self.state = self.device.state() or self.state
            self.tidy()
            return
        time.sleep(self.rng.uniform(8, 20))
        for pid in game_pids():
            try:
                os.kill(pid, 15)
            except OSError:
                pass
        self.log.write("== game ended\n")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(0.5)
            record = self.device.state()
            if record and (record.get("page") or "").startswith("menu/"):
                self.state = record
                break
        self.pause(0.5, 2.0)

    def change(self):
        """Change the selected setting as a person would: flip a switch, or open a choice and pick
        another value. It stays changed."""
        row = self.focus
        self.press("a", note="a (change %s)" % row)
        if not self.state.get("popup"):
            return
        self.move(self.rng.choice(("down", "up")), self.rng.randint(1, 3))
        self.press("a", note="a (pick %s)" % self.focus)
        self.tidy()

    def review(self, page, changeable, chance):
        """Walk down PAGE's controls at reading pace, changing some of them."""
        self.to_top()
        for _ in range(80):
            if self.page != page:
                return
            if changeable(self.focus) and self.rng.random() < chance:
                self.change()
            before = self.focus
            self.press("down")
            self.pause(0.2, 1.0)
            if self.focus == before:
                return  # the end of the page

    def review_settings(self):
        if not self.to_tab("Settings"):
            return
        self.log.write("== review settings\n")
        self.review("menu/Settings", lambda key: SETTING.match(key) is not None, 0.35)

    def review_mods(self):
        """Every mod in list order: its page, its options (some changed and put back), back."""
        if not self.to_tab("Play") or not self.select(re.compile(r"^Installed mods$"), 12):
            return
        self.log.write("== review mods\n")
        if not self.a() or self.page != "installed":
            return
        self.to_top()  # the list comes back where it was left; a review starts at the first mod
        self.select(MOD_ROW, limit=4)
        while self.page == "installed":
            row = self.focus
            if not MOD_ROW.match(row):
                break
            self.press("a", note="a (open %s)" % row)
            self.pause(0.5, 3.0)
            if self.page.startswith("mod/") and self.select(re.compile(r"^Configure$"), limit=6):
                self.press("a", note="a (configure)")
                if self.page.startswith("configure/"):
                    self.review(self.page, lambda key: key != "back", 0.3)
                    self.press("b", note="b (to the mod)")
                    self.pause(0.5, 2.5)
            self.press("b", note="b (to the list)")
            self.tidy()
            if self.page != "installed" or self.focus != row:
                return
            self.press("down")
            if self.focus == row:
                return  # the last mod
            self.pause(0.2, 1.0)

    def session(self, round_number):
        """Play, review the settings, play, then mods and play in turn."""
        self.play()
        if round_number == 0:
            self.review_settings()
            self.play()
        self.review_mods()

    def errand(self):
        name = self.rng.choices(list(ERRANDS), list(ERRANDS.values()))[0]
        self.log.write("== %s\n" % name)
        if name == "installed":
            self.browse("Play", "Installed mods", "installed", MOD_ROW)
        elif name == "catalog":
            self.browse("Downloads", "Browse catalogs", "catalogs", CATALOG_ROW)
        else:
            self.wander()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trace", default="/root/.local/state/7thdroid/ui-trace.jsonl",
                        help="the app's UI trace: ui-trace.jsonl in its state folder (Detailed logs on), "
                             "or the file SEVENTHDROID_UI_TRACE names")
    parser.add_argument("--minutes", type=float, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--speed", type=float, default=1.0, help="pauses times this; 0.5 is hurried")
    parser.add_argument("--log", default="monkey.log")
    parser.add_argument("--session", action="store_true",
                        help="play, review and change settings, play, review each mod's options, ...")
    parser.add_argument("--favour", default="",
                        help="mod ids, comma-separated: most Installed-mods picks go to these")
    args = parser.parse_args()

    if "FAKE_EVDEV_DIR" not in os.environ:
        env = app_environment()
        if not env:
            sys.exit("the app is not running (no process with %s)" % PROCESS)
        os.execve(sys.executable, [sys.executable, "-I"] + sys.argv, dict(os.environ, **env))

    log = open(args.log, "w", encoding="utf-8")
    log.write("seed %d speed %s\n" % (args.seed, args.speed))
    device = Device(args.trace)
    time.sleep(2.5)  # the app looks for new pads every 2 s
    bot = Bot(device, random.Random(args.seed), args.speed, log,
              favour=[m for m in args.favour.split(",") if m])
    end = time.monotonic() + args.minutes * 60
    ended = "time is up"
    try:
        rounds = 0
        while time.monotonic() < end:
            if args.session:
                bot.session(rounds)
                rounds += 1
            else:
                bot.errand()
        if not device.alive():
            raise Gone()
    except Gone:
        ended = "the app's process is gone after input %d" % bot.inputs
        log.write("== %s\n" % ended)
    finally:
        device.pad.close()
    summary = ["ended: %s (%d inputs)" % (ended, bot.inputs), "pages opened: %s" % dict(bot.opened),
               "inputs per page:"]
    for page, n in collections.Counter(
            re.sub(r"^(mod|catalog-mod|readme|configure)/.*", r"\1/*", p) for p in bot.pages.elements()).most_common():
        summary.append("  %5d  %s" % (n, page))
    summary.append("A skipped (page | selected control):")
    for (page, focus), n in bot.skipped.most_common(15):
        summary.append("  %5d  %s | %s" % (n, page, focus))
    log.write("\n".join(summary) + "\n")
    print("\n".join(summary))
    sys.exit(0 if ended == "time is up" else 1)


if __name__ == "__main__":
    main()
