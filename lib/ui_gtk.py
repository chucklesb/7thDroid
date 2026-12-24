#!/usr/bin/env python3
"""7thDroid's window: one full-screen GTK 3 window for a whole run, driven by the bash scripts.

It runs on DroidDeck's own python3 and GTK 3 (python3-gi, gir1.2-gtk-3.0, in its base runtime since
0.6.9), so nothing is bundled: it works with and without proot. lib/ui.sh starts it and sends one
request at a time; every request gets one reply. lib/app.py also uses this window for the app's own
menu and manager pages: in that mode it owns the FIFOs and starts the bash tasks, which attach here.

Protocol (one line each way):
  request  JSON object with "op" and its fields, on the request FIFO
  reply    "ok", "ok <base64 value>", "cancel" or "error <message>", on the reply FIFO
At start the window sends "ready" once it is up.

Ops: question, entry, choose, paths, info, error, done, progress_begin, progress, progress_end,
close. See handle_* below for each one's fields.

The look follows DroidDeck's own pages: tab chips beside the logo, upper-case section headers and
rows grouped into cards, in its dark or light colours. Touch comes first: big rows and buttons, a
drag anywhere on a page scrolls it (a flick keeps coasting), and the layout follows the window's shape (landscape or
portrait) and size (720p or native). Controllers: the D-pad or left stick moves the focus, A
selects, B cancels or goes back, LB/RB and L2/R2 switch tabs, the right stick scrolls
(lib/ui_gamepad.py). A on a text entry, or a tap on it, opens the on-screen keyboard
(lib/ui_keyboard.py): the D-pad moves its highlight, A types, X is Backspace, Y Space, L2 Shift,
R2 Enter, L3 Caps, LB/RB move the cursor and B closes it; its keys also react to touch, and show
as pressed only while held (the highlight follows the controller and hides after touch, like the
blue outline). Every entry
has a ✕ that clears it. Keyboard: arrows, Enter, PageUp/PageDown for tabs, Escape to cancel.

Controller and arrow-key navigation does not use GTK's focus chain. nav() walks lines built from the
widget tree (nav_lines: a row of buttons side by side is one line), so a press always lands on the
same control: it stops at the ends of a list, keeps its column across rows, and selects what is on
screen after the right stick scrolled the selection away. Pages shown with a key remember their
selection and scroll position until the window closes (show, _remember, _recall); popups return to
the row that opened them. The blue outline shows only while the controller or keyboard is in use.

Set SEVENTHDROID_UI_AUTOANSWER=1 to have every page answer itself with its default (tests), and
SEVENTHDROID_UI_TRACE=<file> to append one JSON line per input with the page, selection and scroll
once its result is on screen (device tests read it). The app writes the same trace to ui-trace.jsonl in
its state folder while Detailed logs is on.
"""

import argparse
import base64
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, GObject, Gtk, Pango  # noqa: E402

import build_info  # noqa: E402
import ui_gamepad  # noqa: E402
import ui_history  # noqa: E402
import ui_icons  # noqa: E402
import ui_keyboard  # noqa: E402
import ui_scroll  # noqa: E402
from manager import prefs  # noqa: E402
from ui_model import (friendly_path, human_size, list_folder, log_excerpt, log_lines, pill_badge,  # noqa: E402
                      tab_label, tabs_fit, without_details)

APP_NAME = "7thDroid"
LOGO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets",
                    "7thdroid-canary.png" if build_info.is_canary() else "7thdroid.png")  # as its tile has
LOGO_MARGIN = 6  # clear pixels around the 512 px picture

# DroidDeck's Graphite (dark) and White (light) surfaces
# (app/src/main/java/com/droiddeck/launcher/ui/Theme.kt), with the same blue accent in both.
DARK = {
    "background": "#0A0B0D", "surface": "#121417", "surface_variant": "#1A1D22",
    "line": "#262A31", "line2": "#343A43", "text": "#F2F4F7", "muted": "#9AA3AF",
    "primary": "#1A9FFF", "primary2": "#1487DB", "on_primary": "#03111F",
    "good": "#4CD37F", "error": "#FF8A80",
    # The selected primary button keeps its fill; a lighter blue edge and a glow mark it, as on
    # DroidDeck's tile page, instead of a white ring.
    "focus_edge": "#7CC4FF",
}
LIGHT = {
    "background": "#F8F8F8", "surface": "#FFFFFF", "surface_variant": "#F0F0F0",
    "line": "#DDDDDD", "line2": "#C8C8C8", "text": "#191919", "muted": "#555555",
    "primary": "#1A9FFF", "primary2": "#1487DB", "on_primary": "#03111F",
    "good": "#248548", "error": "#B3261E",
    "focus_edge": "#0B6FC2",
}

# Sizes at 720p; apply_scale multiplies them for the window's size.
SIZES = {
    "font": 21, "font_s": 18, "font_l": 24, "font_xl": 30, "chip_font": 20,
    "section": 18, "pad": 20, "pad_s": 12, "radius": 20, "radius_s": 14, "touch": 58, "row": 62,
    "tab": 62, "tab_pad": 24, "tab_bar": 4, "tab_badge_pad": 8, "focus": 3, "scroll": 8,
    "switch_w": 76, "switch_h": 42, "knob": 30, "knob_gap": 5, "chip_w": 230, "ring": 52,
    "ring_line": 6, "check": 46, "glow": 14, "clear": 28, "field": 82,
    "osk_font": 24, "osk_fn_font": 15, "osk_shift": 11, "osk_hint": 10, "osk_pad": 5,
    "osk_gap": 2, "osk_radius": 5,
}

# Page heights the right stick scrolls per 30 ms tick at full deflection; less when pushed less, more
# the longer it is held (ui_scroll.StickHold).
STICK_SCROLL = 0.10

# How far a press may wander, at 720p, before it is a drag that scrolls instead of a tap.
DRAG_SLOP = 16
# The scrollbar is thin, so a press this far from the window's edge, and this far above or below the
# handle, still takes hold of it (px at 720p). On the handle a drag starts after BAR_SLOP.
BAR_REACH = 52
BAR_REACH_ENDS = 24
BAR_SLOP = 5
# A list that shows its first rows at once adds the rest this many at a time, this often (ms).
QUIET_ROWS = 15
QUIET_EVERY_MS = 60

CSS = """
window, .root {{ background-color: {background}; color: {text}; font-size: {font}px; }}
label {{ color: {text}; }}
.muted {{ color: {muted}; }}
.header {{ padding: {pad_s}px 0; background-color: {background}; }}
.app-version {{ color: {muted}; font-size: {font_s}px; }}
.page-title {{ font-weight: 700; font-size: {font_xl}px; }}
.error-title {{ color: {error}; }}
.good-title {{ color: {good}; }}
.column {{ padding: {pad_s}px 0; }}
.card {{ background-color: {surface}; border: 1px solid {line}; border-radius: {radius}px; padding: {pad}px; }}
.note {{ background-color: {surface_variant}; border-radius: {radius}px; padding: {pad_s}px {pad}px; }}
.section {{ color: {muted}; font-weight: 700; font-size: {section}px; letter-spacing: 2px; }}
.section-row {{ margin: {pad_s}px 0; }}
.rule, .divider {{ background-color: {line}; min-height: 1px; }}
.group {{ background-color: {surface}; border: 1px solid {line}; border-radius: {radius}px; }}
.hero {{ padding: {pad_s}px {pad}px; }}
.hero-title {{ font-weight: 700; font-size: {font_l}px; }}
.ring {{ border: {ring_line}px solid {good}; border-radius: 999px; min-width: {ring}px; min-height: {ring}px; }}
.ring.warn {{ border-color: {line2}; }}
.ring-mark {{ font-weight: 700; font-size: {font_l}px; color: {good}; }}
.ring-mark.check {{ font-size: {check}px; }}
.ring-mark.warn {{ color: {muted}; }}
button {{ background-image: none; box-shadow: none; text-shadow: none; border-radius: {radius_s}px;
          border: 1px solid {line2}; background-color: {surface_variant}; color: {text};
          padding: {pad_s}px {pad}px; min-height: {touch}px; min-width: {touch}px; outline-width: 0; }}
button:active, button:checked {{ background-color: {line2}; }}
button label {{ color: inherit; }}
button.primary {{ background-color: {primary}; border-color: {primary}; color: {on_primary}; font-weight: 700; }}
button.primary:active {{ background-color: {primary2}; }}
button.primary:disabled {{ background-color: {surface_variant}; border-color: {line}; color: {muted}; }}
button.row {{ background-color: {surface}; border-color: {line}; padding: {pad_s}px {pad}px;
              min-height: {row}px; border-radius: {radius}px; }}
button.row:active {{ background-color: {surface_variant}; }}
.group button.row {{ background-color: transparent; border-color: transparent; }}
.group button.row:active {{ background-color: {surface_variant}; }}
button.row:disabled {{ opacity: 0.5; }}
.group button.row.selected, button.row.selected {{ border-color: {primary}; background-color: alpha({primary}, 0.14); }}
.info-row {{ padding: {pad_s}px {pad}px; min-height: {row}px; }}
.row-title {{ font-weight: 600; }}
.row-detail {{ color: {muted}; font-size: {font_s}px; }}
.chevron {{ color: {muted}; font-size: {font_l}px; }}
.switch {{ background-color: {surface_variant}; border: 1px solid {line2}; border-radius: 999px;
           min-width: {switch_w}px; min-height: {switch_h}px; }}
.knob {{ background-color: {muted}; border-radius: 999px; min-width: {knob}px; min-height: {knob}px;
         margin: 0 {knob_gap}px; }}
.switch.on {{ background-color: {primary}; border-color: {primary}; }}
.switch.on .knob {{ background-color: {on_primary}; }}
.chip {{ background-color: {surface_variant}; border: 1px solid {line2}; border-radius: {radius_s}px;
         padding: 0 {pad_s}px; min-width: {chip_w}px; min-height: {touch}px; }}
.chip label {{ font-weight: 600; font-size: {chip_font}px; }}
.chip .chip-arrow {{ color: {muted}; }}
.value {{ color: {muted}; font-size: {chip_font}px; }}
button.tab {{ border-radius: 999px; background-color: alpha({surface_variant}, 0.5); border: 1px solid {line};
              color: {muted}; font-weight: 700; font-size: {chip_font}px; min-height: {tab}px; min-width: 0;
              padding: 0 {tab_pad}px; }}
button.tab.active {{ background-color: alpha({primary}, 0.14); border-color: alpha({primary}, 0.7); color: {text};
                     background-image: linear-gradient({primary}, {primary}); background-repeat: no-repeat;
                     background-position: 50% 100%; background-size: 36% {tab_bar}px; }}
button.tab .tab-badge {{ background-color: {primary}; color: {on_primary}; border-radius: 999px;
                         padding: 0 {tab_badge_pad}px; min-width: {tab_badge_pad}px; margin-left: {tab_badge_pad}px; font-size: {font_s}px; }}
button.logo {{ padding: 0; border: none; min-width: 0; min-height: 0; }}
button.logo, button.logo:active {{ background-color: transparent; -gtk-icon-shadow: none; }}
.scrim {{ background-color: rgba(0, 0, 0, 0.62); }}
.popup {{ background-color: {surface}; border: 1px solid {line2}; border-radius: {radius}px; padding: {pad}px; }}
.toast {{ background-color: {surface_variant}; border: 1px solid {primary}; border-radius: 999px;
          padding: {pad_s}px {tab_pad}px; }}
.popup .group {{ background-color: {background}; }}
.progress-track {{ background-color: {line}; border-radius: 999px; }}
.progress-segment {{ background-color: {primary}; border-radius: 999px; }}
.keynav button:focus, .keynav entry:focus {{ border-color: {primary}; box-shadow: inset 0 0 0 {focus}px {primary};
                                              background-color: alpha({primary}, 0.14); }}
.keynav .group button.row:focus {{ background-color: alpha({primary}, 0.14); }}
/* As in DroidDeck, a row with a switch or a drop-down marks that control instead of itself. */
.keynav button.row.control:focus {{ background-color: {surface}; border-color: {line}; box-shadow: none; }}
.keynav .group button.row.control:focus {{ background-color: transparent; border-color: transparent; }}
.keynav button.row.control:focus .switch, .keynav button.row.control:focus .chip
    {{ border-color: {primary}; box-shadow: inset 0 0 0 {focus}px {primary}; }}
.keynav button.row.control:focus .switch.on {{ border-color: {text}; box-shadow: inset 0 0 0 {focus}px {text}; }}
.keynav button.primary:focus {{ background-color: {primary}; border-color: {primary};
                                box-shadow: inset 0 0 0 {focus}px {focus_edge}, 0 0 {glow}px alpha({primary}, 0.8); }}
button.arrow {{ min-width: {touch}px; padding: 0; font-size: {font_l}px; color: {muted};
                background-color: transparent; border-color: transparent; }}
button.arrow:disabled {{ color: alpha({muted}, 0.35); }}
button.icon-button {{ padding: 0; min-width: {field}px; min-height: {field}px; }}
button.clear-button {{ padding: 0; min-width: {field}px; min-height: {field}px;
                       background-color: transparent; border-color: transparent; }}
button.icon-button.on {{ border-color: alpha({primary}, 0.7); background-color: alpha({primary}, 0.14); }}
.summary {{ color: {muted}; font-size: {font_s}px; }}
entry {{ background-image: none; background-color: {surface_variant}; color: {text}; border: 1px solid {line2};
         border-radius: {radius_s}px; padding: {pad_s}px {field}px {pad_s}px {pad}px; min-height: {touch}px;
         font-size: {font}px; box-shadow: none; caret-color: {primary}; }}
entry:focus {{ border-color: {primary}; }}
.osk {{ background-color: #24262D; padding: {osk_pad}px; }}
button.osk-key {{ background-color: #0F141A; border: none; border-radius: {osk_radius}px;
                  color: #F2F4F7; padding: 0; min-height: 0; min-width: 0; font-size: {osk_font}px; }}
button.osk-fn {{ background-color: #000000; }}
button.osk-on {{ background-color: #343A43; }}
button.osk-key:active, button.osk-key.osk-down, .keynav button.osk-hot, .keynav button.osk-hot:active
    {{ background-color: #FFFFFF; }}
button.osk-key:active label, button.osk-key.osk-down label, .keynav button.osk-hot label {{ color: #0F141A; }}
.osk-main {{ font-size: {osk_font}px; font-weight: 600; }}
button.osk-fn .osk-main {{ font-size: {osk_fn_font}px; }}
button.osk-space .osk-main {{ color: #8A9099; font-size: {font_s}px; }}
.osk-shift {{ color: #8A9099; font-size: {osk_shift}px; }}
.osk-hint {{ color: #9AA3AF; background-color: #2B2F37; border-radius: {osk_gap}px;
             padding: 0 {osk_gap}px; font-size: {osk_hint}px; font-weight: 700; }}
button.osk-key:active .osk-shift, button.osk-key.osk-down .osk-shift, .keynav button.osk-hot .osk-shift,
button.osk-key:active .osk-hint, button.osk-key.osk-down .osk-hint, .keynav button.osk-hot .osk-hint
    {{ color: #4A5059; }}
button.osk-key:active .osk-hint, button.osk-key.osk-down .osk-hint, .keynav button.osk-hot .osk-hint
    {{ background-color: #E4E6E9; }}
textview, textview text {{ background-color: {surface}; color: {text}; }}
.log text {{ font-family: monospace; font-size: {font_s}px; }}
.pathbar {{ color: {muted}; font-size: {font_s}px; }}
.step {{ font-size: {font_l}px; font-weight: 700; }}
scrollbar slider {{ background-color: {line2}; min-width: {scroll}px; border-radius: 999px; }}
"""


def b64(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def label(text, cls=None, wrap=True, xalign=0.0, selectable=False):
    widget = Gtk.Label(label=text)
    widget.set_xalign(xalign)
    widget.set_line_wrap(wrap)
    widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    widget.set_selectable(selectable)
    if cls:
        for name in cls.split():
            widget.get_style_context().add_class(name)
    return widget


def styled(widget, *classes):
    for name in classes:
        widget.get_style_context().add_class(name)
    return widget


def destroy_widget(widget):
    """Destroy WIDGET after taking the overlay scrollbars off every scrolled window inside it.

    GTK 3 fades a scrolled window's overlay scrollbar out with a 500 ms timer. Destroying the window
    while its scrollbar is fading unmaps it, which starts a second timer for the same scrollbar and
    removes only that one, so the first keeps firing on memory that is freed once the widget is
    finalized: a segmentation fault inside gtk_widget_get_mapped, some time after a popup closed.
    Without overlay scrolling there is no fade and no timer.
    """
    def retire(w):
        if isinstance(w, Gtk.ScrolledWindow):
            w.set_overlay_scrolling(False)
        if isinstance(w, Gtk.Container):
            for child in w.get_children():
                retire(child)
    retire(widget)
    widget.destroy()


def nav_key(widget):
    """What the page memory and the trace call a control: its key, else its label."""
    if widget is None:
        return None
    key = getattr(widget, "nav_key", None)
    if key:
        return key
    if isinstance(widget, Gtk.Button) and widget.get_label():
        return widget.get_label()
    return type(widget).__name__


def heading(text):
    """A section heading's text. GTK 3 first measures a letter-spaced label at twice its height,
    so it is measured again once it is on screen."""
    widget = label(text, "section", wrap=False)
    widget.connect("map", lambda mapped: GLib.idle_add(mapped.queue_resize))
    return widget


class Switch(Gtk.Box):
    """DroidDeck's pill switch, drawn from two boxes. The row around it does the toggling."""

    def __init__(self, on):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        styled(self, "switch")
        self.set_valign(Gtk.Align.CENTER)
        self.knob = styled(Gtk.Box(), "knob")
        self.knob.set_valign(Gtk.Align.CENTER)
        self.pack_start(self.knob, True, True, 0)
        self.set_on(on)

    def set_on(self, on):
        self.on = bool(on)
        context = self.get_style_context()
        context.add_class("on") if self.on else context.remove_class("on")
        self.knob.set_halign(Gtk.Align.END if self.on else Gtk.Align.START)


class ProgressLine(Gtk.Fixed):
    """The blue activity line under the tabs: a segment that grows, crosses and shrinks.

    It is built from ordinary widgets rather than a custom drawing area: a fixed-height track
    with a rounded segment child that is repositioned and resized on a timer. DroidDeck's GTK
    stack reliably paints these, and the line is hidden entirely when no task is running.
    """

    PERIOD = 2.2

    def __init__(self):
        super().__init__()
        self.timer = None
        self.started = 0.0
        self.set_size_request(-1, 6)
        self.set_no_show_all(True)
        self.track = styled(Gtk.Box(), "progress-track")
        self.segment = styled(Gtk.Box(), "progress-segment")
        self.put(self.track, 0, 0)
        self.put(self.segment, 0, 0)
        self.track.show()
        self.segment.show()
        self.hide()
        self.connect("size-allocate", lambda *_: self._layout())

    def set_thickness(self, height):
        self.set_size_request(-1, max(3, height))
        self._layout()

    def start(self):
        if self.timer is None:
            self.started = time.monotonic()
            self.timer = GLib.timeout_add(16, self._tick)
        self.show()
        self._layout()

    def stop(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None
        self.hide()

    def _tick(self):
        self._layout()
        return True

    def _layout(self):
        width, height = self.get_allocated_width(), self.get_allocated_height()
        if width <= 1 or height <= 1:
            return
        self.track.set_size_request(width, height)
        self.move(self.track, 0, 0)
        if self.timer is None:
            self.segment.hide()
            return
        phase = ((time.monotonic() - self.started) / self.PERIOD) % 1.0
        minimum = max(height * 2.0, width * 0.08)
        maximum = max(minimum, width * 0.34)
        length = minimum + (maximum - minimum) * math.sin(math.pi * phase)
        left = phase * (width + length) - length
        x0 = max(0, int(round(left)))
        x1 = min(width, int(round(left + length)))
        if x1 <= x0:
            self.segment.hide()
        else:
            self.segment.show()
            self.segment.set_size_request(x1 - x0, height)
            self.move(self.segment, x0, 0)


class Channel:
    """The two FIFOs to lib/ui.sh: requests in, one reply out for each."""

    def __init__(self, request_path, reply_path, handler, read_write=False):
        self.handler = handler
        self.buffer = b""
        # App mode keeps both ends read-write, so the bash tasks it starts inherit working fds.
        request_flags = (os.O_RDWR if read_write else os.O_RDONLY) | os.O_NONBLOCK
        reply_flags = os.O_RDWR if read_write else os.O_WRONLY
        self.request_path = request_path
        self.reply_path = reply_path
        self.request_fd = os.open(request_path, request_flags)
        self.reply_fd = os.open(reply_path, reply_flags)
        GLib.io_add_watch(self.request_fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self._readable)

    def _readable(self, fd, condition):
        try:
            data = os.read(fd, 65536)
        except BlockingIOError:
            return True
        if not data:
            return True  # lib/ui.sh keeps a writer open; no EOF while it lives
        self.buffer += data
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            if line.strip():
                try:
                    request = json.loads(line.decode("utf-8", "replace"), strict=False)
                except ValueError as e:
                    print("bad request %r: %s" % (line[:200], e), file=sys.stderr)
                    self.send("error bad request")
                    continue
                self.handler(request)
        return True

    def send(self, line):
        data = (line + "\n").encode("utf-8")
        while data:
            data = data[os.write(self.reply_fd, data):]


class Window:
    TRANSITION_MS = 120  # the page crossfade; tests set 0

    def __init__(self, channel_paths, owner, autoanswer=False, read_write=False, ready=True):
        self.autoanswer = autoanswer
        self.owner = owner
        self.pending = None  # op waiting for the user
        self.scale = 0.0
        self.landscape = True
        self.columns = []
        self.button_boxes = []
        self.media_boxes = []
        self.lazy_lists = []
        self.stick = ui_scroll.StickHold()
        self.page_scroller = None
        self.on_cancel = None
        self.cancelling = False  # a task is being stopped by the app
        self.tabs = []
        self.badges_shown = {}
        self.tab_buttons = []
        self.tab_strip = None
        self.logo = None
        self.logo_holder = None
        self.toast = None
        self.fit_queued = False
        self.tab_pill = None
        self.tab_index = 0
        self.on_tab = None
        self.popup = None
        self.pad_capture = None
        self.key_capture = None
        self.dark = prefs.Prefs().get("dark_theme")
        self.progress = None
        self.progress_line = None
        # Controller navigation: where each page was left (by page key, for this run only), the
        # page on screen, the control last selected or pressed on it, and the column kept through
        # up/down moves.
        self.memory = {}
        self.history = ui_history.History()
        self.on_entry = False  # the page on screen is the history's top entry
        self.page_key = None
        self.shown = {"page": None, "scroller": None}
        self.nav_last = None
        self.nav_column = None
        self.quiet = 0
        self.settling = None
        self.trace_path = os.environ.get("SEVENTHDROID_UI_TRACE") or None
        self.trace_seq = 0
        self.trace_action = None
        self.layout_watches = []
        self.settled_at = {}

        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.scale = self._screen_scale()  # so the first page is spaced right before it is sized
        self.set_dark(self.dark)

        self.win = Gtk.Window(title=APP_NAME)
        self.win.set_default_size(1280, 720)
        styled(self.win, "root")
        self.root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header_area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.header = styled(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18), "header")
        self.logo = Gtk.Image()
        self.logo.set_valign(Gtk.Align.CENTER)
        self.load_logo()
        self.tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        self.tab_box.set_valign(Gtk.Align.CENTER)
        # Chips that don't fit a narrow window can be reached with a sideways drag or LB/RB.
        tab_scroller = self.tab_scroller = Gtk.ScrolledWindow()
        tab_scroller.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        tab_scroller.set_propagate_natural_height(True)
        tab_scroller.add(self.tab_box)
        # The logo and the tab strip are hidden through their holders, never the widgets themselves: a
        # hidden widget reports no width, and the tabs are measured on every layout. The pill sits in the
        # header, not in the scroller, which would squeeze it.
        self.logo_holder = Gtk.Box()
        home = self.logo_button = styled(Gtk.Button(), "logo")
        home.add(self.logo)
        home.set_valign(Gtk.Align.CENTER)
        home.set_can_focus(False)  # for touch; the controller has B
        home.get_accessible().set_name(APP_NAME)
        home.connect("clicked", lambda *_: self.go_home())
        self.logo_holder.pack_start(home, False, False, 0)
        self.header.pack_start(self.logo_holder, False, False, 0)
        self.header.pack_start(tab_scroller, True, True, 0)
        self.pill_slot = Gtk.Box()
        self.pill_slot.set_valign(Gtk.Align.CENTER)
        self.header.pack_start(self.pill_slot, False, False, 0)
        self.version = label(build_info.version_text(), "app-version", wrap=False)
        self.version.set_valign(Gtk.Align.CENTER)
        self.show_app_version = prefs.Prefs().get("show_app_version")
        self.version.set_visible(self.show_app_version and bool(self.version.get_text()))
        self.header.pack_end(self.version, False, False, 0)
        header_area.pack_start(self.header, False, False, 0)
        self.progress_line = ProgressLine()
        self.progress_line.set_thickness(self.px(5))
        header_area.pack_start(self.progress_line, False, False, 0)
        self.root_box.pack_start(header_area, False, False, 0)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(self.TRANSITION_MS)
        self.root_box.pack_start(self.stack, True, True, 0)
        # The on-screen keyboard docks below the page while it is open, shrunk by the box then.
        self.keyboard = ui_keyboard.Keyboard(self)
        self.keyboard_scroll = None
        self.overlay = Gtk.Overlay()
        self.overlay.add(self.root_box)
        self.win.add(self.overlay)
        self.win.connect("size-allocate", self.on_size)
        self.win.connect("key-press-event", self.on_key)
        self.win.connect_after("set-focus", self._on_set_focus)
        self.win.connect("delete-event", lambda *_: self.cancel() or True)
        # A touch or a click anywhere hides the selection ring until the next pad or key input;
        # outside the open keyboard it closes the keyboard too, keeping a tap on its entry.
        self.touch = Gtk.GestureMultiPress.new(self.win)
        self.touch.set_button(0)
        self.touch.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.touch.connect("pressed", self._window_pressed)
        self.keynav(True)  # a handheld: the controller comes first
        if os.environ.get("SEVENTHDROID_UI_WINDOWED") != "1":
            self.win.fullscreen()
        self.show(self.waiting_page())
        self.win.show_all()

        self.channel = Channel(*channel_paths, handler=self.handle, read_write=read_write)
        self.pads = ui_gamepad.Pads()
        self.pad_timer = None
        # None: the pad drives the window. "game": it belongs to the running game. "releasing": the
        # game has exited, and input stays off until everything on the pad has been let go.
        self.pad_gate = None
        self.scan_pads()
        GLib.timeout_add_seconds(2, self.scan_pads)
        if owner:
            GLib.timeout_add_seconds(2, self.check_owner)
        if ready:
            GLib.idle_add(lambda: self.channel.send("ready") and False)

    # ---- layout -------------------------------------------------------------------------------

    @staticmethod
    def _fit(width, height):
        return max(0.75, min(2.2, min(width, height) / 720.0))

    def _screen_scale(self):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        if monitor is None or os.environ.get("SEVENTHDROID_UI_WINDOWED") == "1":
            return 1.0
        area = monitor.get_geometry()
        return self._fit(area.width, area.height)

    def px(self, value):
        return max(1, int(round(value * (self.scale or 1.0))))

    def load_logo(self):
        """7thDroid's icon in the header, as tall as the tabs and redrawn at each scale."""
        size = self.px(SIZES["tab"]) + 2  # a tab's own height and its 1 px border on each side
        try:
            picture = GdkPixbuf.Pixbuf.new_from_file(LOGO)
            # Without the picture's clear margin, which would leave the icon looking shorter than the tabs.
            side = picture.get_width() - 2 * LOGO_MARGIN
            picture = picture.new_subpixbuf(LOGO_MARGIN, LOGO_MARGIN, side, side)
            self.logo.set_from_pixbuf(picture.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR))
        except GLib.Error as e:
            print("could not load %s: %s" % (LOGO, e.message), file=sys.stderr)

    def set_version_visible(self, visible):
        self.show_app_version = bool(visible)
        self.version.set_visible(self.show_app_version and bool(self.version.get_text()))

    def set_dark(self, dark):
        self.dark = bool(dark)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", self.dark)
        scale, self.scale = self.scale or 1.0, 0.0
        self.apply_scale(scale)

    def apply_scale(self, scale):
        if abs(scale - self.scale) < 0.02:
            return
        self.scale = scale
        values = dict(DARK if self.dark else LIGHT)
        values.update((name, self.px(size)) for name, size in SIZES.items())
        self.css.load_from_data(CSS.format(**values).encode("utf-8"))
        if self.progress_line is not None:
            self.progress_line.set_thickness(self.px(5))
        if self.logo is not None:
            self.load_logo()
        self.schedule_fit()  # the new style is in force by then, so the tabs measure true

    def schedule_fit(self):
        """Fit the tabs once the layout in progress is done. Showing and hiding header widgets from
        inside a window allocation leaves the page below unallocated, so it is never done there."""
        if not self.fit_queued:
            self.fit_queued = True
            GLib.idle_add(self.refit_tabs)

    def refit_tabs(self):
        self.fit_queued = False
        width = self.win.get_allocated_width()
        if self.tabs and width >= 200:
            self.fit_tabs(width, self.header.get_margin_start())
        return False

    def on_size(self, _widget, allocation):
        width, height = allocation.width, allocation.height
        if width < 200 or height < 200:
            return
        self.apply_scale(self._fit(width, height))
        landscape = width >= height
        changed = landscape != self.landscape
        self.landscape = landscape
        self.keyboard.resize(width, height)
        self.relayout(width, changed, fit=False)
        self.schedule_fit()

    def column_width(self, width=None):
        """How wide a page's column is in a window WIDTH wide."""
        width = width or self.win.get_allocated_width()
        margin = self.px(32 if self.landscape else 18)
        return min(width - 2 * margin, self.px(1150))

    def relayout(self, width=None, orientation_changed=True, fit=True):
        width = width or self.win.get_allocated_width()
        margin = self.px(32 if self.landscape else 18)
        column = self.column_width(width)
        # Side margins, not a width request: long wrapped text would otherwise widen the column.
        side = max(margin, (width - column) // 2)
        for widget in self.columns + [self.header]:
            widget.set_margin_start(side)
            widget.set_margin_end(side)
        if fit:
            self.fit_tabs(width, side)
        if orientation_changed:
            for box in self.button_boxes:
                box.set_orientation(Gtk.Orientation.HORIZONTAL if self.landscape else Gtk.Orientation.VERTICAL)
            for box in self.media_boxes:
                box.set_orientation(Gtk.Orientation.HORIZONTAL if self.landscape else Gtk.Orientation.VERTICAL)
                media = box.get_children()[0]
                if hasattr(media, "refit"):
                    media.refit()

    TAB_SPACING = 9
    HEADER_SPACING = 18

    def fit_tabs(self, width, side):
        """Choose how the header shows the tabs: side by side when they fit, else one pill.

        The logo makes way first (a narrow window). A strip that still does not fit collapses to a
        pill naming the current tab, and the logo comes back since the pill is small."""
        if not self.tabs:
            self.logo_holder.set_visible(True)
            return
        widths = [button.get_preferred_width()[1] for button in self.tab_buttons]
        room = width - 2 * side
        if self.version.get_visible():
            room -= self.version.get_preferred_width()[1] + self.px(self.HEADER_SPACING)
        logo = self.logo.get_preferred_width()[1] + self.px(self.HEADER_SPACING)
        spacing = self.px(self.TAB_SPACING)
        beside_logo = tabs_fit(widths, spacing, room - logo)
        collapsed = not tabs_fit(widths, spacing, room)
        self.logo_holder.set_visible(beside_logo or collapsed)
        self.tab_scroller.set_visible(not collapsed)
        self.pill_slot.set_visible(collapsed)

    def column(self, *children, scroll=True, expand_last=False):
        """A page body, scrolling when tall. Rows next to each other are grouped into one card."""
        box = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(10)), "column")
        rows = []

        def close_group():
            if rows:
                box.pack_start(self.group(rows), False, False, 0)
                del rows[:]

        for index, child in enumerate(children):
            if child is None:
                continue
            if getattr(child, "grouped", False):
                rows.append(child)
                continue
            close_group()
            last = expand_last and index == len(children) - 1
            box.pack_start(child, last, last, 0)
        close_group()
        self.columns.append(box)
        if not scroll:
            box.set_vexpand(expand_last)  # only a column with a growing last child takes spare height
            return box
        # No focus adjustment: the navigation below scrolls the page itself, so a focus change
        # (a popup closing, a page coming back) never moves it on its own.
        scroller = self.scroller(box)
        scroller.set_vexpand(True)
        self.page_scroller = scroller
        return scroller

    def scroller(self, child):
        """CHILD in a vertical scroller that a drag moves, wherever it starts."""
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_kinetic_scrolling(False)
        viewport = Gtk.Viewport()
        viewport.set_shadow_type(Gtk.ShadowType.NONE)
        viewport.add(child)
        scroller.add(viewport)
        self._drag_scrolls(scroller, scroller)
        return scroller

    def group(self, rows):
        card = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "group")
        for index, row in enumerate(rows):
            if index:
                card.pack_start(styled(Gtk.Box(), "divider"), False, False, 0)
            card.pack_start(row, False, False, 0)
        return card

    def lazy_group(self, items, build, loaded, batch, on_leave=None):
        """A group of rows for ITEMS, built as the page is read instead of all at once.

        BUILD(item) makes a row; the first LOADED are made now, then BATCH more whenever the page
        scrolls within a few screens of the end of what is built (ui_scroll.wants_more), so a long
        list shows no seam and a row already on screen is never rebuilt. The rest follows quietly in
        small steps, so the scrollbar soon covers the whole list. ON_LEAVE(count) hears how many rows
        it takes to come back to the same place, when the page is left or built again.
        """
        card = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "group")
        state = {"built": 0, "idle": None, "quiet": None, "adjustment": None, "then": None,
                 "handlers": []}
        rows = []

        def add(count):
            end = min(len(items), state["built"] + count)
            fresh = []
            while state["built"] < end:
                if state["built"]:
                    divider = styled(Gtk.Box(), "divider")
                    card.pack_start(divider, False, False, 0)
                    fresh.append(divider)
                row = build(items[state["built"]])
                card.pack_start(row, False, False, 0)
                fresh.append(row)
                rows.append(row)
                state["built"] += 1
            return fresh

        def show_more(count):
            for widget in add(count):
                widget.show_all()
                self._motion_events(widget)

        def quietly():
            if card.get_mapped():
                show_more(QUIET_ROWS)
            if state["built"] < len(items):
                return True
            state["quiet"] = None
            return False

        def leave():
            adjustment = state["adjustment"]
            if on_leave is None or adjustment is None or not card.get_mapped():
                return
            count = ui_scroll.rows_needed(adjustment.get_value(), adjustment.get_page_size(),
                                          adjustment.get_upper(), state["built"])
            focus = self.win.get_focus()
            if focus in rows:  # the stick may have scrolled the selection away
                count = max(count, rows.index(focus) + 1)
            on_leave(count)

        def wanted():
            adjustment = state["adjustment"]
            return adjustment is not None and card.get_mapped() and ui_scroll.wants_more(
                adjustment.get_value(), adjustment.get_page_size(), adjustment.get_upper(),
                len(items) - state["built"])

        def fill():
            state["idle"] = None
            if wanted():
                show_more(batch)
            return False

        def check(*_):
            # Not inside the signal: adding rows changes the very adjustment that sent it.
            if state["idle"] is None and wanted():
                state["idle"] = GLib.idle_add(fill)

        def mapped(_card):
            scroller = card.get_ancestor(Gtk.ScrolledWindow)
            if scroller is None or state["adjustment"] is not None:
                return
            adjustment = state["adjustment"] = scroller.get_vadjustment()
            state["handlers"] = [adjustment.connect("value-changed", check),
                                 adjustment.connect("changed", check)]
            check()
            if state["built"] < len(items):
                state["quiet"] = GLib.timeout_add(QUIET_EVERY_MS, quietly,
                                                  priority=GLib.PRIORITY_LOW)

        def gone(_card):
            # The page outlives a list that is replaced (a new search), and so does its adjustment.
            if state["idle"] is not None:
                GLib.source_remove(state["idle"])
                state["idle"] = None
            if state["quiet"] is not None:
                GLib.source_remove(state["quiet"])
                state["quiet"] = None
            for handler in state["handlers"]:
                state["adjustment"].disconnect(handler)
            state["handlers"] = []

        def allocated(_card, _rectangle):
            then, state["then"] = state["then"], None
            if then is not None:
                GLib.idle_add(lambda: (then(), False)[1])

        def load_more(then):
            """Build a batch now and call THEN once it has its place; False when all are built."""
            if state["built"] >= len(items):
                return False
            state["then"] = then
            show_more(batch)
            return True

        add(loaded)
        card.connect("map", mapped)
        card.connect("destroy", gone)
        card.connect("size-allocate", allocated)
        card.load_more = load_more
        card.leave = leave
        self.lazy_lists.append(card)
        return card

    def leave_lists(self):
        """Note how much of the lists on screen it takes to come back to the same place."""
        for card in self.lazy_lists:
            card.leave()

    def _more_rows(self, root, then):
        """Build the next rows of a lazy list on ROOT, if it has any left, and call THEN when they
        are laid out. False when there are none."""
        return any(card.is_ancestor(root) and card.load_more(then) for card in self.lazy_lists)

    def gap(self):
        """Empty space that sets what follows apart from the group above, without a heading."""
        space = Gtk.Box()
        space.set_size_request(-1, self.px(SIZES["pad"]))
        return space

    def section(self, title, detail=None):
        """An upper-case heading with a rule to the right of it."""
        line = styled(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(14)), "section-row")
        line.pack_start(heading(title.upper()), False, False, 0)
        rule = styled(Gtk.Box(), "rule")
        rule.set_valign(Gtk.Align.CENTER)
        line.pack_start(rule, True, True, 0)
        if detail:
            line.pack_end(heading(detail), False, False, 0)
        return line

    def hero(self, mark, title, detail, ready=True):
        """The card at the top of a page: a ring, a headline and a line of detail."""
        card = styled(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(22)), "group", "hero")
        ring = styled(Gtk.Box(), "ring")
        symbol = label(mark, "ring-mark", wrap=False, xalign=0.5)
        if mark == "✓":
            styled(symbol, "check")
        if not ready:
            styled(ring, "warn")
            styled(symbol, "warn")
        # Laid over the ring rather than packed in it, so a large mark doesn't widen the circle.
        badge = Gtk.Overlay()
        badge.set_valign(Gtk.Align.CENTER)
        badge.add(ring)
        badge.add_overlay(symbol)
        card.pack_start(badge, False, False, 0)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        texts.set_valign(Gtk.Align.CENTER)
        texts.pack_start(label(title, "hero-title"), False, False, 0)
        texts.pack_start(label(detail, "row-detail"), False, False, 0)
        card.pack_start(texts, True, True, 0)
        return card

    def buttons(self, *buttons):
        """Side by side in landscape, stacked in portrait (primary first)."""
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL if self.landscape else Gtk.Orientation.VERTICAL,
                      spacing=int(12 * self.scale) or 10)
        box.set_homogeneous(True)
        for button in buttons:
            if button is not None:
                box.pack_start(button, True, True, 0)
        self.button_boxes.append(box)
        return box

    def media_box(self, media, side):
        """MEDIA (a preview picture) beside SIDE in landscape, above it in portrait. SIDE alone
        takes the width when there is no MEDIA."""
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL if self.landscape else Gtk.Orientation.VERTICAL,
                      spacing=self.px(22))
        if media is None:
            box.pack_start(side, True, True, 0)
            return box
        media.set_valign(Gtk.Align.START)
        box.pack_start(media, False, False, 0)
        box.pack_start(side, True, True, 0)
        self.media_boxes.append(box)
        return box

    def media_bounds(self):
        """The room a picture in a media_box has: beside the side column in landscape, above it
        (and smaller, so the actions under it stay in view) in portrait."""
        height = self.win.get_allocated_height()
        if self.landscape:
            return int(self.column_width() * 0.55), int(height * 0.6)
        return self.column_width(), int(height * 0.4)

    def button(self, text, callback, primary=False, key=None):
        """KEY names the button for the page memory; its text by default."""
        widget = Gtk.Button(label=text)
        # GTK's own focus-on-click would scroll; _pressed selects the button quietly instead.
        widget.set_focus_on_click(False)
        if primary:
            styled(widget, "primary")
        widget.nav_key = key or text
        widget.connect("clicked", self._pressed)  # before the callback, which may change the page
        widget.connect("clicked", lambda *_: callback())
        return widget

    # ---- text entries and the on-screen keyboard ----------------------------------------------

    # The ✕ in a text entry, centred in a square zone of the "field" size.
    CLEAR_ICON_SIZE = SIZES["clear"]

    def icon_pixbuf(self, kind, size, colour):
        """The ui_icons shape KIND, SIZE px (before scaling) square, in the palette colour COLOUR."""
        value = (DARK if self.dark else LIGHT)[colour].lstrip("#")
        rgba = tuple(int(value[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
        size = self.px(size)
        return GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(ui_icons.render(kind, size, rgba)), GdkPixbuf.Colorspace.RGB, True, 8,
            size, size, size * 4)

    def clear_icon(self):
        """The ✕ for an entry."""
        return self.icon_pixbuf("clear", self.CLEAR_ICON_SIZE, "muted")

    ICON_BUTTON_SIZE = 34

    def icon_button(self, kind, callback, key, active=False):
        """A square button with the picture KIND (a ui_icons shape); ACTIVE tints it with the accent
        colour, for a setting that is on. KEY names it for the page memory."""
        widget = Gtk.Button()
        widget.set_focus_on_click(False)
        # As tall as an entry (the "field" size: its touch height plus its padding), so it is square
        # beside one.
        styled(widget, "icon-button")
        if active:
            styled(widget, "on")
        widget.add(Gtk.Image.new_from_pixbuf(
            self.icon_pixbuf(kind, self.ICON_BUTTON_SIZE, "primary" if active else "text")))
        widget.nav_key = key
        widget.connect("clicked", self._pressed)
        widget.connect("clicked", lambda *_: callback())
        return widget

    def text_entry(self, text="", placeholder=None, nav_key=None):
        """A one-line text field with a ✕ that clears it and a tap that opens the keyboard.

        Put entry.field on the page, not the entry: it holds the entry with the ✕ laid over its
        right end. The ✕ is a button of its own, because GtkEntry's own icon is shrunk to a small
        fixed size, with a tap area to match. It is not a stop for the controller, which has
        Backspace on the on-screen keyboard."""
        entry = Gtk.Entry()
        entry.set_text(text)
        entry.set_activates_default(False)
        if placeholder:
            entry.set_placeholder_text(placeholder)
        if nav_key:
            entry.nav_key = nav_key
        entry.clear_visible = False

        clear_button = styled(Gtk.Button(), "clear-button")
        clear_button.set_can_focus(False)
        clear_button.set_focus_on_click(False)
        picture = Gtk.Image.new_from_pixbuf(self.clear_icon())
        picture.show()  # no_show_all below keeps show_all from reaching it
        clear_button.add(picture)
        clear_button.set_halign(Gtk.Align.END)
        clear_button.set_valign(Gtk.Align.CENTER)
        clear_button.set_no_show_all(True)  # shown only while there is text
        field = Gtk.Overlay()
        field.add(entry)
        field.add_overlay(clear_button)
        entry.field = field
        entry.clear_button = clear_button

        def update_clear(*_):
            entry.clear_visible = bool(entry.get_text())
            clear_button.set_visible(entry.clear_visible)

        def clear(*_):
            entry.set_text("")
            entry.set_position(-1)

        def tapped(widget, event):
            if event.button == 1:
                GLib.idle_add(self._open_entry_keyboard, widget)
            return False

        entry.connect("changed", update_clear)
        entry.connect("button-release-event", tapped)
        clear_button.connect("clicked", clear)
        update_clear()
        return entry

    def _open_entry_keyboard(self, entry):
        page = self.stack.get_visible_child()
        if entry.get_mapped() and page is not None and entry.is_ancestor(page) \
                and self.popup is None:
            self.open_keyboard(entry)
        return False

    def open_keyboard(self, entry):
        """Edit ENTRY with the on-screen keyboard, selecting all its text first."""
        if entry is None:
            return
        page = self.stack.get_visible_child()
        if page is None or not entry.is_ancestor(page):
            return
        if self.popup is not None:
            self.close_popup()
        if not self.keyboard.is_open():
            scroller = self.shown["scroller"]
            self.keyboard_scroll = (scroller.get_vadjustment().get_value()
                                    if scroller is not None else None)
        self.keyboard.open(entry)
        if self.TRANSITION_MS <= 0:
            self.keyboard.set_reveal_child(True)
        if self.keyboard.get_parent() is None:
            self.root_box.pack_start(self.keyboard, False, False, 0)
        self.keyboard.show_all()
        self.root_box.check_resize()
        self.win.check_resize()  # packing a revealer into a live window doesn't always reallocate
        if self.TRANSITION_MS > 0:
            # A revealer packed into an already mapped window needs a layout pass before its slide.
            GLib.timeout_add(1, self._reveal_keyboard, entry)
        else:
            self._after_layout(self.keyboard, lambda: self._reveal(entry, *self._edges(entry)))

    def _reveal_keyboard(self, entry):
        if not self.keyboard.is_open():
            return False
        self.keyboard.set_reveal_child(True)
        self.root_box.check_resize()
        self.win.check_resize()
        # The page is shorter now: keep the entry above the keyboard.
        self._after_layout(self.keyboard, lambda: self._reveal(entry, *self._edges(entry)))
        GLib.timeout_add(self.TRANSITION_MS + 20, self._settle_keyboard)
        return False

    def _settle_keyboard(self):
        if not self.keyboard.is_open():
            return False
        self.root_box.check_resize()
        self.win.check_resize()
        entry = self.keyboard.entry
        page = self.stack.get_visible_child()
        if entry is not None and entry.get_mapped() and page is not None \
                and entry.is_ancestor(page):
            self._reveal(entry, *self._edges(entry))
        return False

    def close_keyboard(self):
        """Put the keyboard away, select the entry again and restore the page's scroll."""
        if not self.keyboard.is_open():
            return False
        entry = self.keyboard.entry
        scroll = self.keyboard_scroll
        self.keyboard_scroll = None
        self.keyboard.set_reveal_child(False)
        self.keyboard.close()
        # Take the revealer out of the layout again once it has slid away (unless it reopened).
        if self.TRANSITION_MS > 0:
            GLib.timeout_add(self.TRANSITION_MS, self._hide_keyboard)
        else:
            self._hide_keyboard()
        page = self.stack.get_visible_child()
        if entry is not None and entry.get_mapped() and page is not None \
                and entry.is_ancestor(page):
            self._select(entry)
        scroller = self.shown["scroller"]
        if scroller is not None and scroll is not None:
            scroller.get_vadjustment().set_value(scroll)
        return True

    def _hide_keyboard(self):
        if not self.keyboard.is_open():
            self.keyboard.hide()
            parent = self.keyboard.get_parent()
            if parent is not None:
                parent.remove(self.keyboard)
        return False

    def _drag_scrolls(self, widget, scroller):
        """A drag that starts anywhere on WIDGET moves SCROLLER, and a flick keeps it coasting.

        The gesture watches in the capture phase, ahead of the buttons, and takes the press over only
        once it has clearly become a vertical drag with somewhere to go. Until then, and on a page that
        fits, the press stays an ordinary tap however much the finger wobbles. A press on a page that
        is still coasting only stops it: it never taps what is underneath.

        A drag that starts on or near the scrollbar's handle, while it shows, moves the handle
        instead. GTK's own handling is not used: the bar is too thin for a finger, and a press beside
        the handle would jump there.
        """
        gesture = Gtk.GestureDrag.new(widget)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        state = {"value": 0.0, "dragging": False, "samples": [], "tick": None, "bar": None, "keep": None}

        def let_go():
            state["bar"] = None
            if state["keep"] is not None:
                GLib.source_remove(state["keep"])
                state["keep"] = None

        def keep_showing():
            scroller.get_vadjustment().value_changed()  # GTK hides a bar that rests for 2 s
            return True

        def stop_coasting():
            if state["tick"] is not None:
                widget.remove_tick_callback(state["tick"])
                state["tick"] = None
                return True
            return False

        def coast(velocity):
            fling = ui_scroll.Fling(velocity, self.px(DRAG_SLOP) / DRAG_SLOP)
            if fling.done:
                return
            adjustment = scroller.get_vadjustment()
            frame = {"time": None, "value": adjustment.get_value()}

            def tick(_widget, clock):
                now = clock.get_frame_time() / 1e6
                last, frame["time"] = frame["time"], now
                if abs(adjustment.get_value() - frame["value"]) > 1:
                    state["tick"] = None  # something else moved the page: the pad, a new page
                    return False
                top = adjustment.get_lower()
                bottom = adjustment.get_upper() - adjustment.get_page_size()
                wanted = frame["value"] + fling.step(0.0 if last is None else min(now - last, 0.05))
                adjustment.set_value(max(top, min(wanted, bottom)))
                frame["value"] = adjustment.get_value()
                if fling.done or not top < wanted < bottom:
                    state["tick"] = None
                    return False
                return True

            state["tick"] = widget.add_tick_callback(tick)

        def begin(gesture, x, y):
            let_go()
            state["value"] = scroller.get_vadjustment().get_value()
            state["dragging"] = False
            state["samples"] = []
            coasting = stop_coasting()
            on_bar, on_handle = self._bar_hit(widget, scroller, x, y)
            if on_handle:
                state["bar"] = ui_scroll.BarDrag(state["value"])
            if coasting or on_bar:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        def update_bar(gesture, dy):
            if not state["dragging"]:
                if abs(dy) < self.px(BAR_SLOP):
                    return
                state["dragging"] = True
                state["bar"].offset = dy  # no jump by the slop
                state["keep"] = GLib.timeout_add(1000, keep_showing)
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            adjustment = scroller.get_vadjustment()
            bar = scroller.get_vscrollbar()
            start, end = bar.get_slider_range()
            adjustment.set_value(state["bar"].move(
                dy, bar.get_range_rect().height - (end - start), adjustment.get_lower(),
                adjustment.get_upper() - adjustment.get_page_size()))

        def update(gesture, dx, dy):
            if state["bar"] is not None:
                update_bar(gesture, dy)
                return
            adjustment = scroller.get_vadjustment()
            if not state["dragging"]:
                if abs(dy) < self.px(DRAG_SLOP) or abs(dy) < abs(dx):
                    return
                value = adjustment.get_value()
                bottom = adjustment.get_upper() - adjustment.get_page_size()
                if not (value > adjustment.get_lower() + 1 if dy > 0 else value < bottom - 1):
                    return
                state["dragging"] = True
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            adjustment.set_value(state["value"] - dy)
            now = time.monotonic()
            samples = state["samples"]
            samples.append((now, dy))
            while len(samples) > 2 and now - samples[0][0] > ui_scroll.SAMPLE_WINDOW * 2:
                samples.pop(0)

        def end(_gesture, _dx, _dy):
            if state["bar"] is not None:
                state["dragging"] = False
                let_go()
            elif state["dragging"]:
                state["dragging"] = False
                coast(ui_scroll.release_velocity(state["samples"], time.monotonic()))
            state["samples"] = []

        gesture.connect("drag-begin", begin)
        gesture.connect("drag-update", update)
        gesture.connect("drag-end", end)
        widget.drag_gesture = gesture  # keeps it alive as long as the widget
        # The gesture and the widget refer to each other through this attribute and the handlers'
        # closures. Left to the garbage collector, the gesture is freed after its widget and GTK
        # warns "instance has no handler with id N" while unhooking it. Dropping it on destroy frees
        # it in step with the widget.
        widget.connect("destroy", lambda w: (let_go(), setattr(w, "drag_gesture", None)))

    def _bar_hit(self, widget, scroller, x, y):
        """(on the bar, near its handle) for a press at X, Y in WIDGET; both False while it is hidden."""
        bar = scroller.get_vscrollbar()
        if bar is None or not bar.get_mapped() or bar.get_opacity() <= 0:
            return False, False
        place = bar.translate_coordinates(widget, 0, 0)
        if place is None:
            return False, False
        left, top = place
        start, end = bar.get_slider_range()
        ends = self.px(BAR_REACH_ENDS)
        right = left + bar.get_allocated_width()
        return (left <= x <= right,
                right - self.px(BAR_REACH) <= x <= right and top + start - ends <= y <= top + end + ends)

    def _motion_events(self, widget):
        """Ask for drag events on everything that has a window of its own, so no drag goes unseen."""
        if isinstance(widget, (Gtk.Button, Gtk.Entry, Gtk.Viewport, Gtk.EventBox)):
            widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                              Gdk.EventMask.BUTTON1_MOTION_MASK)
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                self._motion_events(child)

    def swap_contents(self, box, widgets):
        """Replace what BOX holds with WIDGETS, on a page that stays where it is."""
        for child in box.get_children():
            destroy_widget(child)
        for widget in widgets:
            box.pack_start(widget, False, False, 0)
            widget.show_all()
            self._motion_events(widget)

    def text_view(self, text):
        """A read-only, wrapped text view and its scroller; drags and the wheel scroll it."""
        view = styled(Gtk.TextView(), "log")
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_can_focus(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(text)
        scroller = styled(Gtk.ScrolledWindow(), "card")
        scroller.set_kinetic_scrolling(False)
        scroller.add(view)
        scroller.set_vexpand(True)
        # The box lies over the view, so a press never starts selecting text.
        box = Gtk.EventBox()
        box.set_visible_window(False)
        box.set_above_child(True)
        box.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        box.add(scroller)
        self._drag_scrolls(box, scroller)
        box.connect("scroll-event", lambda _box, event: self._wheel(scroller, event))
        return view, scroller, box

    def _wheel(self, scroller, event):
        adjustment = scroller.get_vadjustment()
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            delta = event.delta_y
        elif event.direction == Gdk.ScrollDirection.UP:
            delta = -1.0
        elif event.direction == Gdk.ScrollDirection.DOWN:
            delta = 1.0
        else:
            return False
        adjustment.set_value(adjustment.get_value() + delta * max(8.0, adjustment.get_page_size() * 0.06))
        return True

    def _row_content(self, text, detail=None, suffix=None):
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(14))
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.set_valign(Gtk.Align.CENTER)
        texts.pack_start(label(text, "row-title"), False, False, 0)
        if detail:
            details = detail if isinstance(detail, (list, tuple)) else [detail]
            for line in details:
                if line:
                    texts.pack_start(label(line, "row-detail"), False, False, 0)
        inner.pack_start(texts, True, True, 0)
        if suffix is not None:
            suffix.set_valign(Gtk.Align.CENTER)
            inner.pack_end(suffix, False, False, 0)
        return inner

    def row(self, text, callback, detail=None, chevron=True, suffix=None, key=None):
        widget = styled(Gtk.Button(), "row")
        widget.set_focus_on_click(False)
        if suffix is None and chevron:
            suffix = label("›", "chevron", wrap=False)
        widget.add(self._row_content(text, detail, suffix))
        widget.nav_key = key or text
        widget.connect("clicked", self._pressed)
        widget.connect("clicked", lambda *_: callback())
        widget.grouped = True
        return widget

    def arrow_row(self, row, arrows):
        """ROW with small buttons (ARROWS) at its right, in one card line: Right moves onto them."""
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(4))
        line.pack_start(row, True, True, 0)
        for arrow in arrows:
            styled(arrow, "arrow")
            arrow.set_valign(Gtk.Align.CENTER)
            line.pack_start(arrow, False, False, 0)
        line.set_margin_end(self.px(8))
        line.grouped = True
        return line

    def info_row(self, text, detail=None, value=None):
        """A row that only tells: nothing to press."""
        suffix = label(value, "value", wrap=False) if value else None
        widget = styled(Gtk.Box(), "info-row")
        widget.pack_start(self._row_content(text, detail, suffix), True, True, 0)
        widget.grouped = True
        return widget

    def switch_row(self, text, on, on_change, detail=None):
        """ON_CHANGE(new state) saves it; returning False leaves the switch as it was."""
        switch = Switch(on)

        def toggle():
            if on_change(not switch.on) is not False:
                switch.set_on(not switch.on)

        widget = styled(self.row(text, toggle, detail=detail, suffix=switch), "control")
        widget.switch = switch
        return widget

    def choice_row(self, text, options, current, on_pick, detail=None, description=None):
        """A value with a drop-down list. OPTIONS are (value, label); ON_PICK(value) saves one,
        and returning False keeps the old value."""
        shown = Gtk.Label()
        shown.set_xalign(0.0)
        shown.set_ellipsize(Pango.EllipsizeMode.END)
        shown.set_max_width_chars(34)
        chip = styled(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.px(12)), "chip")
        chip.pack_start(shown, True, True, 0)
        chip.pack_end(styled(Gtk.Label(label="▾"), "chip-arrow"), False, False, 0)
        state = {"value": current}

        def set_value(value):
            state["value"] = value
            shown.set_text(dict(options).get(value, str(value)))

        def pick(value):
            if value != state["value"] and on_pick(value) is not False:
                set_value(value)

        set_value(current)
        widget = styled(self.row(text, lambda: self.choose_value(text, options, state["value"], pick, description),
                                 detail=detail, suffix=chip), "control")
        widget.set_value = set_value
        return widget

    def choose_value(self, title, options, current, on_pick, description=None):
        """The list behind a value chip, in a box over the page."""
        def chosen(value):
            self.close_popup()
            on_pick(value)

        rows = []
        focus = None
        for value, name in options:
            mark = label("✓", "chevron", wrap=False) if value == current else None
            row = self.row(name, lambda v=value: chosen(v), chevron=False, suffix=mark)
            if value == current:
                focus = row
            rows.append(row)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(12))
        if description:
            body.pack_start(label(description, "muted"), False, False, 0)
        body.pack_start(self.group(rows), False, False, 0)
        self.open_popup(title, body, focus=focus or (rows[0] if rows else None))

    def open_popup(self, title, body, focus=None, buttons=None, on_close=None, scroll=True,
                   origin=None):
        """A box over the page. B, Escape or a tap outside it closes it; nothing behind it reacts.

        Closing it selects ORIGIN again (the control that opened it, by default the selected one)
        and puts the page back where it was scrolled to."""
        self.close_keyboard()
        reopened = self.popup is not None
        if reopened:
            kept = self.popup
            self.close_popup(restore=False)
        page = self.stack.get_visible_child()
        if origin is None:
            origin = kept["origin"] if reopened else self.win.get_focus()
            if origin is not None and (page is None or not origin.is_ancestor(page)):
                origin = self.nav_last if self.nav_last is not None and page is not None \
                    and self.nav_last.is_ancestor(page) else None
        scroller = self.shown["scroller"]
        position = kept["scroll"] if reopened else (
            scroller.get_vadjustment().get_value() if scroller is not None else None)
        card = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(14)), "popup")
        card.pack_start(label(title, "hero-title"), False, False, 0)
        if scroll:
            scroller = self.scroller(body)
            scroller.set_propagate_natural_height(True)
            scroller.set_max_content_height(int(self.win.get_allocated_height() * 0.66))
            body = scroller
        card.pack_start(body, True, True, 0)
        if buttons:
            card.pack_start(self.buttons(*buttons), False, False, 0)
        # Presses on the box stay in it; only those on the shade around it reach the shade.
        holder = Gtk.EventBox()
        holder.set_visible_window(False)
        holder.add(card)
        holder.set_halign(Gtk.Align.CENTER)
        holder.set_valign(Gtk.Align.CENTER)
        holder.set_size_request(min(self.px(660), self.win.get_allocated_width() - self.px(40)), -1)
        holder.connect("button-press-event", lambda *_: True)
        holder.connect("button-release-event", lambda *_: True)
        scrim = styled(Gtk.EventBox(), "scrim")
        scrim.add(holder)
        pressed = {"outside": False}
        scrim.connect("button-press-event", lambda *_: pressed.update(outside=True) or True)
        scrim.connect("button-release-event",
                      lambda *_: (pressed["outside"] and self.close_popup(), True)[1])
        self._motion_events(scrim)
        self.popup = {"widget": scrim, "origin": origin, "scroll": position, "on_close": on_close}
        self.root_box.set_sensitive(False)
        self.overlay.add_overlay(scrim)
        scrim.show_all()
        self.nav_column = None
        target = focus if focus is not None else self._first(scrim)
        if target is not None:
            self._select(target)
            self._after_layout(scrim, lambda: self._reveal(target, *self._edges(target)))
        else:
            self.win.set_focus(None)

    TOAST_MS = 5000

    def show_toast(self, text):
        """TEXT over the bottom of the window for a few seconds. It never takes the selection, and
        touches go through it to the page."""
        self.hide_toast()
        toast = styled(Gtk.Box(), "toast")
        toast.pack_start(label(text, "row-title", wrap=False), False, False, 0)
        toast.set_halign(Gtk.Align.CENTER)
        toast.set_valign(Gtk.Align.END)
        toast.set_margin_bottom(self.px(24))
        self.overlay.add_overlay(toast)
        self.overlay.set_overlay_pass_through(toast, True)
        toast.show_all()
        self.toast = {"widget": toast, "text": text,
                      "timer": GLib.timeout_add(self.TOAST_MS, self._toast_done)}

    def _toast_done(self):
        self.toast["timer"] = None  # this source ends with the call
        self.hide_toast()
        return False

    def hide_toast(self):
        toast, self.toast = self.toast, None
        if toast is not None:
            if toast["timer"] is not None:
                GLib.source_remove(toast["timer"])
            destroy_widget(toast["widget"])

    def close_popup(self, restore=True):
        """Close the popup; RESTORE selects its origin again at the page's old scroll position."""
        if self.popup is None:
            return
        popup, self.popup = self.popup, None
        self.pad_capture = self.key_capture = None
        self.root_box.set_sensitive(True)
        destroy_widget(popup["widget"])
        self.nav_column = None
        if restore:
            scroller = self.shown["scroller"]
            if scroller is not None and popup["scroll"] is not None:
                scroller.get_vadjustment().set_value(popup["scroll"])
            origin = popup["origin"]
            if origin is not None and origin.get_mapped() and origin.is_sensitive():
                self._select(origin)
            else:
                page = self.stack.get_visible_child()
                first = self._first(page) if page is not None else None
                if first is not None:
                    self._select(first)
        if popup["on_close"] is not None:
            popup["on_close"]()

    def show(self, page, tabs=None, tab_index=0, on_tab=None, title=None, focus=None,
             activity=False, key=None, badges=None, reopen=None, alive=None):
        """Replace the page; TABS are names in the header, ON_TAB(index) switches them.

        TITLE only names the window in the task switcher; the header keeps the logo.
        ACTIVITY shows the blue line under the tabs while a task or loading page is working.
        BADGES maps a tab name to a small text drawn on it (see set_tabs).
        KEY names the page for the memory: coming back to it selects the same control at the same
        scroll position. FOCUS selects a control explicitly; otherwise a page seen for the first
        time starts on its first control, scrolled to the top.
        REOPEN shows the page again and makes it an entry of the history under KEY; ALIVE says
        whether it still can (see go_back). A page without REOPEN lies on top of the entry it was
        opened from.
        """
        self.on_entry = bool(key and reopen)
        if self.on_entry:
            self.history.visit(key, reopen, alive)
        self.close_keyboard()
        self.close_popup(restore=False)
        self._remember()
        self.leave_lists()
        old = self.stack.get_visible_child()
        self._motion_events(page)
        self.stack.add(page)
        page.show_all()
        self.stack.set_visible_child(page)
        if old is not None:
            GLib.timeout_add(200, lambda: (destroy_widget(old), False)[1])
        # Layout bookkeeping only for what is on this page now.
        self.columns = [w for w in self.columns if w is page or w.is_ancestor(page)]
        self.button_boxes = [w for w in self.button_boxes if w is page or w.is_ancestor(page)]
        self.media_boxes = [w for w in self.media_boxes if w is page or w.is_ancestor(page)]
        self.lazy_lists = [w for w in self.lazy_lists if w.is_ancestor(page)]
        if self.page_scroller is not None and not (self.page_scroller is page or self.page_scroller.is_ancestor(page)):
            self.page_scroller = None
        self.shown = {"page": page, "scroller": self.page_scroller}
        self.win.set_title("%s — %s" % (APP_NAME, title) if title and title != APP_NAME else APP_NAME)
        self.set_tabs(tabs or [], tab_index, on_tab, badges)
        self.set_activity(activity)
        self.relayout()
        self.page_key = key
        self.nav_column = None
        memory = self.memory.get(key) if key else None
        target = focus or self._recall(page, memory) or self._first(page)
        if target is not None:
            self._select(target)
        else:
            self.win.set_focus(None)
            self.nav_last = None
        scroll = memory["scroll"] if memory else None
        self.settling = page
        self._after_layout(page, lambda: self._settle(page, scroll),
                           settled=lambda: self._settled(page, scroll))

    def go_back(self):
        """Show the previous page: the one under the page on screen, or the start when none is left."""
        self._reopen(self.history.back(self.on_entry))

    def resume_page(self, **kwargs):
        """Show the page an action was started from, or the nearest earlier one that still exists.
        KWARGS go to the page's reopen (a note with the result)."""
        self._reopen(self.history.back(False), **kwargs)

    def _reopen(self, entry, **kwargs):
        if entry is None:
            self.go_root()
            return
        entry.reopen(**kwargs)
        if not self.on_entry:  # the page could not be built: the next Back goes further
            self.history.drop(lambda key: key == entry.key)

    def go_root(self):
        """Show the first page; the history has nothing to return to."""

    def go_home(self):
        """The header's icon was tapped."""

    def forget(self, key):
        """Start the page KEY afresh next time (its list changed: a new search, filter or sort)."""
        self.memory.pop(key, None)
        if self.page_key == key:
            self.page_key = None  # on screen now: leaving it must not note it again

    LAYOUT_SETTLE_MS = 400

    def _after_layout(self, widget, callback, settled=None):
        """Run CALLBACK once WIDGET has its size, when positions can be measured, and again after
        each new layout in its first LAYOUT_SETTLE_MS (wrapped text is measured again once its
        width is known, which moves what is under it), until the first input. Then SETTLED, once."""
        state = {"pending": None, "id": None}

        def run():
            state["pending"] = None
            callback()
            return False

        def allocated(*_):
            if state["pending"] is None:
                state["pending"] = GLib.idle_add(run)

        def stop():
            if state["id"] is not None:
                if GObject.signal_handler_is_connected(widget, state["id"]):
                    widget.disconnect(state["id"])
                state["id"] = None
                if state["pending"] is not None:
                    GLib.source_remove(state["pending"])
                    run()  # the last layout counts, now
                if settled is not None:
                    settled()
            return False

        state["id"] = widget.connect("size-allocate", allocated)
        self.layout_watches.append(stop)
        GLib.timeout_add(self.LAYOUT_SETTLE_MS, stop)
        # A page that was allocated before the watch went on still gets its first pass.
        state["pending"] = GLib.timeout_add(1, run)
        widget.queue_resize()

    def _end_layout_watches(self):
        """Input arrived: from now on the page stays where the user puts it."""
        watches, self.layout_watches = self.layout_watches, []
        for stop in watches:
            stop()

    def _settle(self, page, scroll):
        """The new page is laid out: put back its scroll position and keep the selection in view.
        Runs again after each later layout of its first moments (see _after_layout)."""
        first = self.settling is page
        if first:
            self.settling = None
        if self.stack.get_visible_child() is not page:
            return
        scroller = self.shown["scroller"]
        if not first and scroller is not None and \
                scroller.get_vadjustment().get_value() != self.settled_at.get(page):
            return  # moved since (a wheel, a finger): it stays where it was put
        if scroller is not None and scroll is not None and self.popup is None:
            adjustment = scroller.get_vadjustment()
            adjustment.set_value(min(scroll, adjustment.get_upper() - adjustment.get_page_size()))
        focus = self.win.get_focus()
        if scroll is None and self.popup is None and focus is not None and focus.is_ancestor(page):
            self._reveal(focus, *self._edges(focus))
        # A restored scroll is not corrected while the layout may still change (see _settled).
        if scroller is not None:
            self.settled_at = {page: scroller.get_vadjustment().get_value()}
        if first:
            self._trace("show")

    def _settled(self, page, scroll):
        """The layout is final (or input came): a restored scroll that no longer shows the
        selection whole (the page changed meanwhile) is corrected now, once."""
        if scroll is None or self.stack.get_visible_child() is not page or self.popup is not None:
            return
        focus = self.win.get_focus()
        if focus is not None and focus.is_ancestor(page) and not self._in_view(focus, full=True):
            self._reveal(focus)

    def _remember(self):
        """Note where the page on screen was left, under its key."""
        page, key = self.shown["page"], self.page_key
        if page is None or key is None or page.get_parent() is None:
            return
        focus = self.win.get_focus()
        if focus is None or not focus.is_ancestor(page):
            focus = self.nav_last if self.nav_last is not None and self.nav_last.is_ancestor(page) else None
        controls = self._controls(page)
        scroller = self.shown["scroller"]
        self.memory[key] = {
            "focus": nav_key(focus) if focus is not None else None,
            "index": controls.index(focus) if focus in controls else 0,
            "scroll": scroller.get_vadjustment().get_value() if scroller is not None else 0.0,
        }

    def _recall(self, page, memory):
        """The control MEMORY names on PAGE: the same key nearest its old place, or the control
        now at that place (the remembered one is gone, say a removed mod)."""
        if not memory:
            return None
        controls = self._controls(page)
        if not controls:
            return None
        index = memory["index"]
        same = [i for i, widget in enumerate(controls) if nav_key(widget) == memory["focus"]]
        if same:
            return controls[min(same, key=lambda i: (abs(i - index), i))]
        return controls[min(index, len(controls) - 1)]

    # ---- navigation ---------------------------------------------------------------------------
    #
    # Lines come from the widget tree, not from screen positions, so a move never depends on
    # pixels: every control is a line of its own, except the controls of a horizontal box (a
    # button bar, a row with its arrows), which form one line. A horizontal box whose children
    # hold several lines each (a preview beside a column of actions) just lists them in order.
    # Up and down move a line, left and right within one; at either end the selection stays.

    def _lines(self, widget):
        if not widget.get_visible():
            return []
        if isinstance(widget, (Gtk.Button, Gtk.Entry)):
            return [[widget]] if widget.get_can_focus() else []
        if not isinstance(widget, Gtk.Container):
            return []
        parts = [self._lines(child) for child in widget.get_children()]
        if (isinstance(widget, Gtk.Box) and widget.get_orientation() == Gtk.Orientation.HORIZONTAL
                and all(len(part) <= 1 for part in parts)):
            merged = [item for part in parts for line in part for item in line]
            return [merged] if merged else []
        return [line for part in parts for line in part]

    def nav_lines(self, root):
        """ROOT's controls in lines, insensitive ones included as place holders for the column."""
        return [line for line in self._lines(root) if any(item.is_sensitive() for item in line)]

    def _controls(self, root):
        return [item for line in self.nav_lines(root) for item in line if item.is_sensitive()]

    def _first(self, root):
        controls = self._controls(root)
        return controls[0] if controls else None

    def nav_root(self):
        return self.popup["widget"] if self.popup else self.stack.get_visible_child()

    def _select(self, widget):
        """Select WIDGET without scrolling: the caller decides what the page shows."""
        self.quiet += 1
        try:
            widget.grab_focus()
        finally:
            self.quiet -= 1
        self.nav_last = widget

    def _on_set_focus(self, _window, widget):
        if widget is None:
            return
        page = self.stack.get_visible_child()
        if page is not None and widget.is_ancestor(page):
            self.nav_last = widget
        if not self.quiet:  # GTK moved it (Tab): keep it in view
            self._reveal(widget)

    def _pressed(self, widget):
        """A press (touch, click or A) selects the control, so the page memory and a popup's way
        back follow taps as well as the controller."""
        root = self.nav_root()
        if root is not None and widget.is_ancestor(root) and widget.get_can_focus() \
                and self.win.get_focus() is not widget:
            self._select(widget)
            self.nav_column = None
        self.nav_last = widget

    def _touched(self):
        self._end_layout_watches()
        self.keynav(False)
        self.nav_column = None

    def _window_pressed(self, _gesture, _n_press, x, y):
        """A touch anywhere hides the ring; outside the open keyboard it closes the keyboard.

        A tap on the entry keeps it open (the entry's own handler then moves the cursor or
        selects all), and taps on the keyboard belong to its keys.
        """
        self._touched()
        if not self.keyboard.is_open():
            return
        if self._point_in(self.keyboard, x, y) or self._point_in(self.keyboard.entry, x, y):
            return
        self.close_keyboard()

    def _point_in(self, widget, x, y):
        """Whether window point (X, Y) is inside WIDGET's allocation."""
        if widget is None or not widget.get_mapped():
            return False
        point = widget.translate_coordinates(self.win, 0, 0)
        if point is None:
            return False
        left, top = point
        allocation = widget.get_allocation()
        return left <= x < left + allocation.width and top <= y < top + allocation.height

    def _scroller_of(self, widget):
        root = self.nav_root()
        parent = widget.get_parent()
        while parent is not None:
            if isinstance(parent, Gtk.ScrolledWindow):
                return parent  # a tab's page is its scroller itself
            if parent is root:
                break
            parent = parent.get_parent()
        return None

    @staticmethod
    def _content(scroller):
        child = scroller.get_child()
        return child.get_child() if isinstance(child, Gtk.Viewport) else child

    def _span(self, widget, scroller):
        """WIDGET's top and bottom in SCROLLER's content, or None before it is laid out."""
        place = widget.translate_coordinates(self._content(scroller), 0, 0)
        if not place or widget.get_allocated_height() <= 1:
            return None
        return place[1], place[1] + widget.get_allocated_height()

    def _in_view(self, widget, full=False):
        scroller = self._scroller_of(widget)
        if scroller is None:
            return widget.get_mapped()
        span = self._span(widget, scroller)
        if span is None:
            return False
        adjustment = scroller.get_vadjustment()
        top, bottom = adjustment.get_value(), adjustment.get_value() + adjustment.get_page_size()
        if full:
            return span[0] >= top - 1 and span[1] <= bottom + 1
        return span[1] > top and span[0] < bottom

    def _edges(self, widget):
        """(first, last): whether WIDGET is on the first or last line of its scrolling area."""
        scroller = self._scroller_of(widget)
        if scroller is None:
            return False, False
        lines = [line for line in self.nav_lines(self.nav_root())
                 if self._scroller_of(line[0]) is scroller]
        if not lines:
            return False, False
        return widget in lines[0], widget in lines[-1]

    def _reveal(self, widget, first=False, last=False):
        """Scroll so WIDGET shows with a margin. The first line also shows the top of the page
        and the last line the bottom, as far as WIDGET stays in view."""
        scroller = self._scroller_of(widget)
        if scroller is None:
            return False
        span = self._span(widget, scroller)
        if span is None:
            return False
        adjustment = scroller.get_vadjustment()
        lower, page = adjustment.get_lower(), adjustment.get_page_size()
        bottom = max(lower, adjustment.get_upper() - page)
        margin = self.px(40)
        value = lower if first else bottom if last else adjustment.get_value()
        top, end = span[0] - margin, span[1] + margin
        if end - top <= page:
            value = max(min(value, top), end - page)
        else:
            value = top
        adjustment.set_value(max(lower, min(value, bottom)))
        return False

    def _scroll_step(self, scroller, forward):
        """Half a screen towards FORWARD; False when the page can't move that way."""
        adjustment = scroller.get_vadjustment()
        value, page = adjustment.get_value(), adjustment.get_page_size()
        bottom = adjustment.get_upper() - page
        target = min(bottom, value + page * 0.5) if forward else max(adjustment.get_lower(), value - page * 0.5)
        if abs(target - value) < 1:
            return False
        adjustment.set_value(target)
        return True

    @staticmethod
    def _in_column(line, column):
        """The sensitive control in LINE nearest to COLUMN (ties to the left)."""
        usable = [i for i, item in enumerate(line) if item.is_sensitive()]
        return line[min(usable, key=lambda i: (abs(i - column), i))]

    def _visible_lines(self, lines, scroller):
        return [index for index, line in enumerate(lines)
                if self._scroller_of(line[0]) is scroller
                and any(item.is_sensitive() and self._in_view(item, full=True) for item in line)]

    def nav(self, direction):
        """Move the selection: "up", "down", "left" or "right"."""
        root = self.nav_root()
        if root is None:
            return
        lines = self.nav_lines(root)
        forward = direction in ("down", "right")
        focus = self.win.get_focus()
        if self.tab_pill is not None and focus is self.tab_pill:
            if direction == "down":  # back into the page
                target = self._first(root)
                if target is not None:
                    self.nav_column = None
                    self._select(target)
                    self._reveal(target, *self._edges(target))
            return
        where = None
        if focus is not None:
            where = next(((li, line.index(focus)) for li, line in enumerate(lines) if focus in line),
                         None)
        if where is None or not self._in_view(focus):
            self._nav_into_view(lines, forward, focus)
            return
        li, ii = where
        if direction in ("left", "right"):
            line, step = lines[li], 1 if forward else -1
            j = ii + step
            while 0 <= j < len(line) and not line[j].is_sensitive():
                j += step
            if 0 <= j < len(line):
                self.nav_column = j
                self._select(line[j])
                self._reveal(line[j])
            return
        scroller = self._scroller_of(focus)
        j = li + (1 if forward else -1)
        if not 0 <= j < len(lines):
            if j < 0 and self.popup is None and self.tab_pill is not None and self.pill_slot.get_visible():
                self._reveal(focus, True, False)  # the top of the page shows as the selection leaves it
                self._select(self.tab_pill)
                return
            if forward and self._more_rows(root, lambda: self.nav(direction)):
                return  # the list was cut short here: the move goes on once its rows are in
            # The end: content after the last control (or a page of text) still scrolls into view.
            area = scroller or self.shown["scroller"]
            if area is not None and (scroller is not None or not self._visible_lines(lines, area)):
                self._scroll_step(area, forward)
            return
        target_scroller = self._scroller_of(lines[j][0])
        if target_scroller is not None and target_scroller is not scroller:
            # Into a list from outside it (Up from the Back bar): the nearest line on screen.
            seen = self._visible_lines(lines, target_scroller)
            if seen:
                j = seen[-1] if not forward else seen[0]
        column = self.nav_column if self.nav_column is not None else ii
        target = self._in_column(lines[j], column)
        if target_scroller is not None and target_scroller is scroller and self._far(target, scroller, forward):
            self._scroll_step(scroller, forward)  # text between here and there is read first
            return
        self.nav_column = column
        self._select(target)
        if self._in_view(focus, full=True) or not self._in_view(target, full=True):
            self._reveal(target, *self._edges(target))
        # else the stick left the selection half off screen and the next control is in full
        # view: the page stays where the reader put it, without the usual margin.

    def _far(self, widget, scroller, forward):
        """WIDGET is more than half a screen past the visible part of SCROLLER."""
        span = self._span(widget, scroller)
        if span is None:
            return False
        adjustment = scroller.get_vadjustment()
        value, page = adjustment.get_value(), adjustment.get_page_size()
        if forward:
            return span[1] > value + page * 1.5
        return span[0] < value - page * 0.5

    def _nav_into_view(self, lines, forward, focus):
        """Nothing selected on screen (the stick scrolled it away): select the first control in
        view going down, the last going up."""
        scroller = (self._scroller_of(focus) if focus is not None and focus.is_ancestor(self.nav_root())
                    else None) or self.shown["scroller"]
        if self.popup is not None:
            scroller = None
            for line in lines:
                scroller = self._scroller_of(line[0])
                if scroller is not None:
                    break
        seen = self._visible_lines(lines, scroller) if scroller is not None else []
        if seen:
            j = seen[0] if forward else seen[-1]
        elif scroller is not None and self._scroll_step(scroller, forward):
            return
        elif lines:
            j = 0 if forward else len(lines) - 1
        else:
            return
        column = self.nav_column if self.nav_column is not None else 0
        target = self._in_column(lines[j], column)
        self._select(target)
        if not seen:  # a control on screen stays put: the page doesn't move under the reader
            self._reveal(target, *self._edges(target))

    def set_activity(self, active):
        if self.progress_line is None:
            return
        if active:
            self.progress_line.start()
        else:
            self.progress_line.stop()

    def tab_content(self, text, badge, arrow=False):
        """The inside of a tab or pill: TEXT, a badge chip when there is one, and a chevron for the pill."""
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        box.pack_start(label(text, wrap=False), False, False, 0)
        if badge:
            chip = label(badge, "tab-badge", wrap=False)
            chip.set_valign(Gtk.Align.CENTER)  # as tall as its text, not as the tab
            chip.set_xalign(0.5)
            box.pack_start(chip, False, False, 0)
        if arrow:
            chevron = label("▾", wrap=False)
            chevron.set_margin_start(self.px(10))
            box.pack_start(chevron, False, False, 0)
        return box

    def set_tabs(self, names, index, on_tab, badges=None):
        """NAMES are the header tabs, INDEX the current one. BADGES maps a name to a small text (a count
        or "!") drawn on it. When the strip does not fit the window it collapses to one pill that opens
        the list."""
        for child in self.tab_box.get_children() + self.pill_slot.get_children():
            child.destroy()
        self.tabs, self.tab_index, self.on_tab = list(names), index, on_tab
        self.badges_shown = dict(badges or {})
        self.tab_buttons = []
        self.tab_pill = None
        self.tab_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        self.tab_box.pack_start(self.tab_strip, False, False, 0)
        for position, name in enumerate(self.tabs):
            tab = styled(Gtk.Button(), "tab")
            tab.add(self.tab_content(name, self.badges_shown.get(name)))
            if position == index:
                styled(tab, "active")
            tab.set_can_focus(False)
            tab.connect("clicked", lambda *_, p=position: self.switch_tab(p))
            self.tab_strip.pack_start(tab, False, False, 0)
            self.tab_buttons.append(tab)
        if self.tabs:
            pill = styled(Gtk.Button(), "tab", "active")
            pill.add(self.tab_content(self.tabs[index], pill_badge(self.tabs, index, self.badges_shown),
                                      arrow=True))
            pill.set_focus_on_click(False)  # the controller reaches it with Up from the page's top line
            pill.nav_key = "tab-pill"
            pill.connect("clicked", lambda *_: self.show_tab_list())
            self.pill_slot.pack_start(pill, False, False, 0)
            self.tab_pill = pill
        self.tab_box.show_all()
        self.pill_slot.show_all()
        width = self.win.get_allocated_width()
        if self.scale and width >= 200:  # before the first size the next relayout decides
            self.fit_tabs(width, self.header.get_margin_start())

    def show_tab_list(self):
        """The pill's list: every tab, a check on the current one."""
        if not self.tabs or self.popup is not None:
            return

        def chosen(position):
            self.close_popup()
            self.switch_tab(position)

        rows = []
        for position, name in enumerate(self.tabs):
            mark = label("✓", "chevron", wrap=False) if position == self.tab_index else None
            rows.append(self.row(tab_label(name, self.badges_shown), lambda p=position: chosen(p),
                                 chevron=False, suffix=mark, key="tab/" + name))
        body = self.group(rows)
        self.open_popup("Tabs", body, focus=rows[self.tab_index], origin=self.tab_pill)

    def update_tab_badges(self, badges):
        """Redraw the badges without touching the page."""
        badges = dict(badges or {})
        if badges != self.badges_shown and self.tabs:
            self.set_tabs(self.tabs, self.tab_index, self.on_tab, badges)

    def switch_tab(self, position):
        if not self.tabs or self.on_tab is None or self.popup is not None:
            return
        position %= len(self.tabs)
        # The current tab again matters only when a link led to it: that starts over too.
        if position != self.tab_index or (self.on_entry and self.history.depth > 1):
            self.on_tab(position)

    # ---- input --------------------------------------------------------------------------------

    def keynav(self, on=True):
        """Show the selection ring (pad or key input) or hide it (touch). Returns whether it was
        shown before."""
        context = self.win.get_style_context()
        was = context.has_class("keynav")
        if on and not was:
            context.add_class("keynav")
        elif not on and was:
            context.remove_class("keynav")
        return was

    def _wake(self):
        """Pad or key input. True when the selection was already showing; when it was hidden
        (after touch), the first input only shows it, unless it is off screen."""
        if self.keynav(True):
            return True
        focus = self.win.get_focus()
        root = self.nav_root()
        return focus is None or root is None or not focus.is_ancestor(root) or not self._in_view(focus)

    def on_key(self, _widget, event):
        if self.key_capture is not None:
            self.key_capture(event.hardware_keycode - 8)  # X11 key codes are evdev's plus 8
            return True
        name = Gdk.keyval_name(event.keyval) or ""
        self._end_layout_watches()
        arrows = {"Up": "up", "Down": "down", "Left": "left", "Right": "right"}
        if name in arrows:
            if name in ("Left", "Right") and isinstance(self.win.get_focus(), Gtk.Entry):
                self.keynav(True)
                return False  # the text cursor
            if self._wake():
                self.nav(arrows[name])
            self._trace_soon(arrows[name])
            return True
        if name in ("Tab", "ISO_Left_Tab", "Return", "KP_Enter", "space"):
            self.keynav(True)
            self._trace_soon(name)
        if name == "Escape":
            self.cancel()
            self._trace_soon("cancel")
            return True
        if name in ("Page_Up", "Page_Down") and self.tabs:
            self.switch_tab(self.tab_index + (-1 if name == "Page_Up" else 1))
            self._trace_soon(name)
            return True
        return False

    def _trace_soon(self, action):
        """Write the trace line for ACTION once its result is on screen (see _trace)."""
        if not self.trace_path:
            return
        self.trace_seq += 1
        self.trace_action = action
        GLib.idle_add(self._trace_idle, priority=GLib.PRIORITY_LOW)

    def _trace_idle(self):
        if self.settling is None and self.trace_action is not None:
            self._trace("action")
        return False

    def _trace(self, event):
        """SEVENTHDROID_UI_TRACE=<file>: one JSON line per input action, once its page is laid out,
        and per page shown. Device tests read it instead of taking screenshots."""
        if not self.trace_path:
            return
        action, self.trace_action = self.trace_action, None
        if action is not None:
            event = "action"
        root = self.nav_root()
        focus = self.win.get_focus()
        controls = self._controls(root) if root is not None else []
        scroller = self.shown["scroller"]
        keyboard_open = self.keyboard.is_open()
        record = {"seq": self.trace_seq, "event": event, "action": action,
                  "page": "keyboard" if keyboard_open else self.page_key,
                  "popup": self.popup is not None,
                  "focus": self.keyboard.focus_name() if keyboard_open else nav_key(focus),
                  "index": None if keyboard_open else (controls.index(focus)
                                                       if focus in controls else None),
                  "scroll": int(round(scroller.get_vadjustment().get_value())) if scroller else None,
                  "keynav": self.win.get_style_context().has_class("keynav")}
        try:
            with open(self.trace_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError as e:
            print("trace: %s" % e, file=sys.stderr)
            self.trace_path = None

    def scan_pads(self):
        for pad in self.pads.scan():
            print("controller: %s (%s)" % (pad.name, pad.path), file=sys.stderr)
            GLib.io_add_watch(pad.fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
                              self.on_pad, pad)
        return True

    def on_pad(self, _fd, condition, pad):
        capture = self.pad_capture
        if self.pad_gate is not None:
            capture = lambda *_event: None  # noqa: E731
        try:
            actions = pad.read(capture)
        except OSError:
            self.pads.drop(pad)
            self._open_pad_gate()
            return False
        if self.pad_gate is not None:
            # Checked after the read, so the event that lets go of the last button is dropped too.
            self._open_pad_gate()
            return True
        for action in actions:
            self.pad_action(action)
        if self.pad_timer is None and self.pads.active():
            self.pad_timer = GLib.timeout_add(30, self.pad_tick)
        return True

    def _open_pad_gate(self):
        if self.pad_gate == "releasing" and self.pads.neutral():
            self.pad_gate = None

    def release_pad_after_game(self):
        """The game no longer has the pad; take it back once nothing is held."""
        if self.pad_gate is None:
            return
        self.pads.drain()  # a press made before the exit and not read yet belongs to the game
        self.pad_gate = "releasing"
        self._open_pad_gate()

    def pad_tick(self):
        if self.pad_gate is not None:
            self.pad_timer = None
            return False
        for action in self.pads.tick(time.monotonic()):
            if self.pad_capture is None:
                self.pad_action(action)
        if self.pads.active():
            return True
        self.stick.reset()
        self.pad_timer = None
        return False

    def pad_action(self, action):
        # A shoulder button's press and release come as ("hold", ...) right after the press that
        # switched the tab. They are no input of their own; ending the layout watch for them left a
        # page that was not laid out yet (a remembered scroll position clamped to 0) as it was.
        if not (isinstance(action, tuple) and action[0] == "hold"):
            self._end_layout_watches()
        if self.keyboard.is_open():
            # The keyboard owns the pad while it is open: no page navigation, no tab switching.
            shown = self.keynav(True)
            if not shown and action in ui_keyboard.CURSOR_ACTIONS:
                # After a touch the first press only brings the highlight back, so A cannot type a
                # key the player cannot see.
                self._trace_soon(self._action_name(action))
                return
            if self.keyboard.handle(action):
                self._trace_soon(self._action_name(action))
            return
        if isinstance(action, tuple):
            if action[0] == "scroll":
                self.keynav(True)
                self.scroll(action[1])
                self._trace_soon("scroll")
            return
        if action in ("up", "down", "left", "right"):
            if self._wake():
                self.nav(action)
        elif action == "cancel":
            self.keynav(True)
            self.cancel()
        elif action == "activate":
            if self.keynav(True):  # with the ring hidden, A first shows what it would press
                focus = self.win.get_focus()
                if isinstance(focus, Gtk.Button):
                    focus.clicked()
                elif isinstance(focus, Gtk.Entry):
                    self.open_keyboard(focus)
                elif focus is not None:
                    focus.activate()
        elif action in ("prev_tab", "next_tab") and self.tabs:
            self.keynav(True)
            self.switch_tab(self.tab_index + (-1 if action == "prev_tab" else 1))
        else:
            return  # x, y, l3, r3 and the hold reports belong to the keyboard only
        self._trace_soon(action)

    @staticmethod
    def _action_name(action):
        if isinstance(action, tuple):
            return "%s %s" % (action[1], "press" if action[2] else "release")
        return action

    def scroll(self, amount):
        widget = self.win.get_focus()
        scroller = None
        while widget is not None:
            if isinstance(widget, Gtk.ScrolledWindow):
                scroller = widget
                break
            widget = widget.get_parent()
        scroller = scroller or self.page_scroller
        if scroller is None:
            return
        adjustment = scroller.get_vadjustment()
        step = max(8.0, adjustment.get_page_size() * STICK_SCROLL)
        step *= self.stick.factor(amount, time.monotonic())
        adjustment.set_value(adjustment.get_value() + amount * step)

    def check_owner(self):
        try:
            os.kill(self.owner, 0)
        except ProcessLookupError:
            print("7thDroid's script is gone; closing the window", file=sys.stderr)
            Gtk.main_quit()
            return False
        except PermissionError:
            pass
        return True

    # ---- requests -----------------------------------------------------------------------------

    def answer(self, status, value=None):
        """Reply to the request waiting for the user (once)."""
        if self.pending is None:
            return
        self.pending = None
        self.on_cancel = None
        self.channel.send(status if value is None else "%s %s" % (status, b64(value)))
        if self.progress is not None:
            self.render_progress()  # a question asked during a task: back to it
        else:
            self.show(self.waiting_page())

    def cancel(self):
        if self.close_keyboard():
            return
        if self.popup is not None:
            self.close_popup()
        elif self.on_cancel is not None:
            self.on_cancel()

    def handle(self, request):
        op = request.get("op", "")
        method = getattr(self, "handle_" + op, None)
        if method is None:
            self.channel.send("error unknown op %s" % op)
            return
        try:
            method(request)
        except Exception as e:  # a broken page must not hang the script waiting for its reply
            import traceback
            traceback.print_exc()
            self.pending = None
            self.channel.send("error %s: %s" % (op, e))

    def wait_for_user(self, op, default_reply):
        self.pending = op
        if self.autoanswer:
            GLib.timeout_add(60, lambda: (default_reply(), False)[1])

    def waiting_page(self, text="Working…"):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_valign(Gtk.Align.CENTER)
        working = label(text, "step", xalign=0.5)
        working.set_halign(Gtk.Align.CENTER)
        box.pack_start(working, True, True, 0)
        return box

    def text_card(self, text, cls=None):
        card = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "card")
        card.pack_start(label(text, cls), False, False, 0)
        return card

    def handle_question(self, request):
        """text, ok ("Yes"), cancel ("No"), default "y"/"n", title. Reply ok or cancel."""
        yes = self.button(request.get("ok") or "Yes", lambda: self.answer("ok"), primary=True)
        no = self.button(request.get("cancel") or "No", lambda: self.answer("cancel"))
        title = label(request["title"], "page-title") if request.get("title") else None
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(title, self.text_card(request.get("text", ""))), True, True, 0)
        page.pack_start(self.column(self.buttons(yes, no), scroll=False), False, False, 0)
        self.on_cancel = lambda: self.answer("cancel")
        self.show(page, focus=no if request.get("default") == "n" else yes)
        self.wait_for_user("question", lambda: self.answer("cancel" if request.get("default") == "n" else "ok"))

    def handle_entry(self, request):
        """text, default. Reply ok <value> or cancel."""
        entry = self.text_entry(request.get("default", ""))
        entry.connect("activate", lambda *_: self.answer("ok", entry.get_text()))
        ok = self.button("OK", lambda: self.answer("ok", entry.get_text()), primary=True)
        cancel = self.button("Cancel", lambda: self.answer("cancel"))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label(request.get("text", "")), entry.field), True, True, 0)
        page.pack_start(self.column(self.buttons(ok, cancel), scroll=False), False, False, 0)
        self.on_cancel = lambda: self.answer("cancel")
        self.show(page, focus=entry)
        self.wait_for_user("entry", lambda: self.answer("ok", entry.get_text()))

    def handle_choose(self, request):
        """text, options [...]; the first is the default. Reply ok <index> or cancel."""
        rows = [self.row(option, lambda i=i: self.answer("ok", str(i)))
                for i, option in enumerate(request.get("options", []))]
        question = label(request.get("text", ""), "page-title")
        cancel = self.button("Cancel", lambda: self.answer("cancel"))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(question, *rows), True, True, 0)
        page.pack_start(self.column(self.buttons(cancel), scroll=False), False, False, 0)
        self.on_cancel = lambda: self.answer("cancel")
        self.show(page, focus=rows[0] if rows else cancel)
        self.wait_for_user("choose", lambda: self.answer("ok", "0"))

    def handle_paths(self, request):
        """title, kind (file, files, folder, folders), patterns ["*.exe"], filter (its name), start.
        Reply ok <paths, one per line> or cancel."""
        kind = request.get("kind", "file")
        patterns = request.get("patterns") or []
        many = kind in ("files", "folders")
        folders_kind = kind in ("folder", "folders")
        state = {"cwd": request.get("start") or os.path.expanduser("~"), "picked": []}
        if not os.path.isdir(state["cwd"]):
            state["cwd"] = os.path.expanduser("~")

        def done(paths):
            self.answer("ok", "\n".join(paths))

        def toggle(path):
            if path in state["picked"]:
                state["picked"].remove(path)
            else:
                state["picked"].append(path)
            render()

        def go(path):
            state["cwd"] = path
            render()

        def render():
            cwd = state["cwd"]
            folders, files = list_folder(cwd, patterns, not folders_kind)
            rows = []
            parent = os.path.dirname(cwd.rstrip("/")) or "/"
            if cwd != "/":
                rows.append(self.row("← Up to %s" % (friendly_path(parent).rsplit("/", 1)[-1] or "/"),
                                     lambda: go(parent), chevron=False, key="up"))
            for name in folders:
                full = os.path.join(cwd, name)
                if folders_kind and many:
                    picked = full in state["picked"]
                    row = self.row(("✓ " if picked else "") + name, lambda f=full: toggle(f),
                                   detail="Folder · tap to select", chevron=False, key=full)
                    if picked:
                        styled(row, "selected")
                    opener = self.button("Open ›", lambda f=full: go(f), key=full + "/open")
                    line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                    line.pack_start(row, True, True, 0)
                    line.pack_start(opener, False, False, 0)
                    rows.append(line)
                else:
                    rows.append(self.row(name, lambda f=full: go(f), detail="Folder"))
            for name in files:
                full = os.path.join(cwd, name)
                try:
                    size = human_size(os.path.getsize(full))
                except OSError:
                    size = None
                if many:
                    picked = full in state["picked"]
                    row = self.row(("✓ " if picked else "") + name, lambda f=full: toggle(f), detail=size,
                                   chevron=False, key=full)
                    if picked:
                        styled(row, "selected")
                    rows.append(row)
                else:
                    rows.append(self.row(name, lambda f=full: done([f]), detail=size))
            if len(rows) == (1 if cwd != "/" else 0):
                rows.append(label("Nothing here%s." % (" that fits (%s)" % request.get("filter")
                                                        if request.get("filter") else ""), "muted"))
            title = label(request.get("title", "Choose"), "page-title")
            where = label(friendly_path(cwd), "pathbar")
            if many:
                use = self.button("Use %d selected" % len(state["picked"]) if state["picked"] else "Select items above",
                                  lambda: done(state["picked"]), primary=True, key="use")
                use.set_sensitive(bool(state["picked"]))
            elif folders_kind:
                use = self.button("Use this folder", lambda: done([state["cwd"]]), primary=True)
            else:
                use = None
            cancel = self.button("Cancel", lambda: self.answer("cancel"))
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.pack_start(self.column(title, where, *rows), True, True, 0)
            page.pack_start(self.column(self.buttons(use, cancel), scroll=False), False, False, 0)
            # Each folder remembers its place: a toggle keeps it, and Up returns to the folder row.
            self.show(page, key="paths/" + cwd)
            self.on_cancel = lambda: self.answer("cancel")

        render()
        self.wait_for_user("paths", lambda: self.answer("cancel"))

    def message(self, request, title, title_class, button_text, save_logs=False):
        heading = label(title, "page-title " + title_class) if title else None
        ok = self.button(button_text, lambda: self.answer("ok"), primary=True)
        buttons = [ok]
        if save_logs:
            buttons.append(self.button("Save logs", lambda: self.answer("save-logs")))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(heading, self.text_card(request.get("text", ""))), True, True, 0)
        page.pack_start(self.column(self.buttons(*buttons), scroll=False), False, False, 0)
        self.on_cancel = lambda: self.answer("ok")
        self.show(page, focus=ok)
        self.wait_for_user(request.get("op"), lambda: self.answer("ok"))

    def handle_info(self, request):
        """text, title. Reply ok once dismissed."""
        self.message(request, request.get("title"), "", "OK")

    def handle_done(self, request):
        self.message(request, request.get("title") or "Done", "good-title", "Continue")

    def handle_error(self, request):
        """text, title, log: what went wrong, then the end of the task's log. Reply ok or save-logs."""
        title = request.get("title") or "Something went wrong"
        excerpt, truncated = log_excerpt(request.get("log") or "")
        if not excerpt:
            self.message(request, title, "error-title", "OK", save_logs=True)
            return
        heading = label(title, "page-title error-title")
        ok = self.button("OK", lambda: self.answer("ok"), primary=True)
        save = self.button("Save logs", lambda: self.answer("save-logs"))
        note = label("Log truncated; showing the last 100 lines.", "muted") if truncated else None
        _view, scroller, box = self.text_view(excerpt)
        body = self.column(heading, self.text_card(request.get("text", "")), note, box,
                           scroll=False, expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(ok, save), scroll=False), False, False, 0)
        self.page_scroller = scroller
        self.on_cancel = lambda: self.answer("ok")
        self.show(page, focus=ok)
        self.wait_for_user(request.get("op"), lambda: self.answer("ok"))

    # ---- progress -----------------------------------------------------------------------------

    def handle_progress_begin(self, request):
        """title, log (the file the page shows live). Reply ok at once."""
        self.stop_progress()
        self.progress = {"title": request.get("title") or "Working", "log": request.get("log"),
                         "page": None, "timer": None}
        self.render_progress()
        self.channel.send("ok")

    def handle_progress(self, _request):
        """The task wrote a line (step and text say which); it is in the log. Reply ok."""
        self.tail_log()
        self.channel.send("ok")

    def handle_progress_end(self, _request):
        """The task's work is over; its page stays until the next one replaces it."""
        self.tail_log()
        self.set_activity(False)
        self.stop_progress()
        self.channel.send("ok")

    def stop_progress(self):
        if self.progress and self.progress["timer"]:
            GLib.source_remove(self.progress["timer"])
        self.progress = None

    def render_progress(self):
        """The running task's page: what it is, and its log filling the rest."""
        progress = self.progress
        view, scroller, box = self.text_view("")
        view.get_buffer().create_tag("step", weight=Pango.Weight.BOLD)
        body = self.column(label(progress["title"], "page-title"), box, scroll=False, expand_last=True)
        self.page_scroller = scroller
        # A task the app started can be stopped; while it is stopping there is nothing more to press.
        text = "" if self.cancelling else self.task_cancel_label()
        cancel = self.button(text, self.request_cancel) if text else None
        if cancel is not None:
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.pack_start(body, True, True, 0)
            page.pack_start(self.column(self.buttons(cancel), scroll=False), False, False, 0)
        else:
            page = body
        self.on_cancel = self.request_cancel if cancel is not None else None
        progress.update(page=page, view=view, offset=0, last=None, in_details=False)
        self._stay_at_end(scroller.get_vadjustment())
        self.show(page, title=progress["title"], activity=True)
        self.follow_log()

    @staticmethod
    def _stay_at_end(adjustment):
        """Keep the newest line in view as text is added, unless the user has scrolled up from it."""
        state = {"follow": True, "value": 0.0}

        def end():
            return adjustment.get_upper() - adjustment.get_page_size()

        def grown(_adjustment):
            if state["follow"]:
                adjustment.set_value(end())

        def moved(_adjustment):
            value = adjustment.get_value()
            if value >= end() - 4:
                state["follow"] = True
            elif value < state["value"]:
                state["follow"] = False
            state["value"] = value

        adjustment.connect("changed", grown)
        adjustment.connect("value-changed", moved)

    def task_cancel_label(self):
        """The Cancel control's label on the waiting and progress pages; empty when there is no task."""
        return ""

    def request_cancel(self):
        """Cancel was chosen for the running task; the app asks first and then stops it."""

    LOG_POLL_MS = 200
    LOG_READ_MAX = 65536  # more than this at once (a finished game's output): only the end is shown

    def follow_log(self):
        """Show the running task's log from here on, as it is written."""
        progress = self.progress
        if progress is not None and progress["timer"] is None and self.tail_log():
            progress["timer"] = GLib.timeout_add(self.LOG_POLL_MS, self._poll_log)

    def _poll_log(self):
        if self.tail_log():
            return True
        if self.progress is not None:
            self.progress["timer"] = None
        return False

    def tail_log(self):
        """Add the log's new lines to the task's page, all but the launch details, which only the file
        needs; False when there is no page to keep up."""
        progress = self.progress
        if progress is None or not progress["log"] or self.pad_gate == "game" \
                or self.stack.get_visible_child() is not progress["page"]:
            return False
        try:
            with open(progress["log"], "rb") as f:
                end = f.seek(0, os.SEEK_END)
                start = max(progress["offset"], end - self.LOG_READ_MAX)
                f.seek(start)
                data = f.read(end - start)
        except OSError:
            return True
        if start > progress["offset"]:
            data = data[data.find(b"\n") + 1:]  # the rest of a line that was cut
            start = end - len(data)
        data = data[:data.rfind(b"\n") + 1]  # a line still being written waits for its end
        progress["offset"] = start + len(data)
        buffer = progress["view"].get_buffer()
        text, progress["in_details"] = without_details(data.decode("utf-8", "replace"), progress["in_details"])
        for text, is_step in log_lines(text, progress["last"]):
            if progress["last"] is not None:
                buffer.insert(buffer.get_end_iter(), "\n")
            if is_step:
                buffer.insert_with_tags_by_name(buffer.get_end_iter(), text, "step")
            else:
                buffer.insert(buffer.get_end_iter(), text)
            progress["last"] = text
        return True

    def handle_game(self, request):
        """running: the task is starting the game, or the game has exited. Reply ok.

        Controllers are read from evdev, which delivers their events whichever window is in front, so
        without this every press in the game would also drive this window. The log is left alone too:
        Wine can write a lot to it, and showing that behind the game would only take time from it.
        """
        if request.get("running"):
            self.tail_log()
            self.pad_gate = "game"
        else:
            self.release_pad_after_game()
            self.follow_log()
        self.channel.send("ok")

    def handle_close(self, _request):
        self.channel.send("ok")
        Gtk.main_quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--req", required=True, help="request FIFO")
    parser.add_argument("--resp", required=True, help="reply FIFO")
    parser.add_argument("--owner", type=int, default=0, help="quit when this process is gone")
    args = parser.parse_args()
    Window((args.req, args.resp), args.owner, autoanswer=os.environ.get("SEVENTHDROID_UI_AUTOANSWER") == "1")
    Gtk.main()


if __name__ == "__main__":
    main()
