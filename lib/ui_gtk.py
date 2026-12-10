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

The look follows DroidDeck's own pages: tab chips beside the title, upper-case section headers and
rows grouped into cards, in its dark or light colours. Touch comes first: big rows and buttons, a
drag anywhere on a page scrolls it, and the layout follows the window's shape (landscape or
portrait) and size (720p or native). Controllers: the D-pad or left stick moves the focus, A
selects, B cancels or goes back, LB/RB and L2/R2 switch tabs, the right stick scrolls
(lib/ui_gamepad.py). Keyboard: arrows, Enter, PageUp/PageDown for tabs, Escape to cancel.

Set SEVENTHDROID_UI_AUTOANSWER=1 to have every page answer itself with its default (tests).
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
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import build_info  # noqa: E402
import ui_gamepad  # noqa: E402
from manager import prefs  # noqa: E402
from ui_model import friendly_path, human_size, list_folder, log_excerpt  # noqa: E402

APP_NAME = "7thDroid"

# DroidDeck's Graphite (dark) and White (light) surfaces
# (app/src/main/java/com/droiddeck/launcher/ui/Theme.kt), with the same blue accent in both.
DARK = {
    "background": "#0A0B0D", "surface": "#121417", "surface_variant": "#1A1D22",
    "line": "#262A31", "line2": "#343A43", "text": "#F2F4F7", "muted": "#9AA3AF",
    "primary": "#1A9FFF", "primary2": "#1487DB", "on_primary": "#03111F",
    "good": "#4CD37F", "error": "#FF8A80",
}
LIGHT = {
    "background": "#F8F8F8", "surface": "#FFFFFF", "surface_variant": "#F0F0F0",
    "line": "#DDDDDD", "line2": "#C8C8C8", "text": "#191919", "muted": "#555555",
    "primary": "#1A9FFF", "primary2": "#1487DB", "on_primary": "#03111F",
    "good": "#248548", "error": "#B3261E",
}

# Sizes at 720p; apply_scale multiplies them for the window's size.
SIZES = {
    "font": 21, "font_s": 18, "font_l": 24, "font_xl": 30, "title": 38, "chip_font": 20,
    "section": 18, "pad": 20, "pad_s": 12, "radius": 20, "radius_s": 14, "touch": 58, "row": 62,
    "tab": 62, "tab_pad": 24, "tab_bar": 4, "focus": 3, "scroll": 8,
    "switch_w": 76, "switch_h": 42, "knob": 30, "knob_gap": 5, "chip_w": 230, "ring": 52,
    "ring_line": 6, "check": 46,
}

# How far a press may wander, at 720p, before it is a drag that scrolls instead of a tap.
DRAG_SLOP = 16

CSS = """
window, .root {{ background-color: {background}; color: {text}; font-size: {font}px; }}
label {{ color: {text}; }}
.muted {{ color: {muted}; }}
.header {{ padding: {pad_s}px 0; background-color: {background}; }}
.app-title {{ font-weight: 700; font-size: {title}px; }}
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
.group button.row.selected, button.row.selected {{ border-color: {primary}; background-color: alpha({primary}, 0.14); }}
.info-row {{ padding: {pad_s}px {pad}px; min-height: {row}px; }}
.row-title {{ font-weight: 600; }}
.row-detail {{ color: {muted}; font-size: {font_s}px; }}
button.flat-button {{ background-color: transparent; border-color: transparent; color: {muted}; }}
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
.scrim {{ background-color: rgba(0, 0, 0, 0.62); }}
.popup {{ background-color: {surface}; border: 1px solid {line2}; border-radius: {radius}px; padding: {pad}px; }}
.popup .group {{ background-color: {background}; }}
.progress-track {{ background-color: {line}; border-radius: 999px; }}
.progress-segment {{ background-color: {primary}; border-radius: 999px; }}
.keynav button:focus, .keynav entry:focus {{ border-color: {primary}; box-shadow: 0 0 0 {focus}px {primary}; }}
.keynav button.row:focus {{ box-shadow: inset 0 0 0 {focus}px {primary}; }}
.keynav button.primary:focus {{ border-color: {text}; box-shadow: 0 0 0 {focus}px {text}; }}
entry {{ background-image: none; background-color: {surface_variant}; color: {text}; border: 1px solid {line2};
         border-radius: {radius_s}px; padding: {pad_s}px {pad}px; min-height: {touch}px; font-size: {font}px;
         box-shadow: none; caret-color: {primary}; }}
entry:focus {{ border-color: {primary}; }}
textview, textview text {{ background-color: {surface}; color: {text}; }}
.log text {{ font-family: monospace; font-size: {font_s}px; }}
.pathbar {{ color: {muted}; font-size: {font_s}px; }}
.step {{ font-size: {font_l}px; font-weight: 700; }}
.recent {{ color: {muted}; font-size: {font_s}px; }}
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
    def __init__(self, channel_paths, owner, autoanswer=False, read_write=False, ready=True):
        self.autoanswer = autoanswer
        self.owner = owner
        self.pending = None  # op waiting for the user
        self.scale = 0.0
        self.landscape = True
        self.columns = []
        self.button_boxes = []
        self.page_scroller = None
        self.on_cancel = None
        self.cancelling = False  # a task is being stopped by the app
        self.tabs = []
        self.tab_index = 0
        self.on_tab = None
        self.popup = None
        self.pad_capture = None
        self.key_capture = None
        self.dark = prefs.Prefs().get("dark_theme")
        self.progress = None
        self.progress_line = None
        self.step_label = None
        self.detail_label = None
        self.recent_label = None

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
        self.title = label(APP_NAME, "app-title", wrap=False)
        self.title.set_valign(Gtk.Align.CENTER)
        self.tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        self.tab_box.set_valign(Gtk.Align.CENTER)
        # Chips that don't fit a narrow window can be reached with a sideways drag or LB/RB.
        tab_scroller = Gtk.ScrolledWindow()
        tab_scroller.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        tab_scroller.set_propagate_natural_height(True)
        tab_scroller.add(self.tab_box)
        self.header.pack_start(self.title, False, False, 0)
        self.header.pack_start(tab_scroller, True, True, 0)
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
        self.stack.set_transition_duration(120)
        self.root_box.pack_start(self.stack, True, True, 0)
        self.overlay = Gtk.Overlay()
        self.overlay.add(self.root_box)
        self.win.add(self.overlay)
        self.win.connect("size-allocate", self.on_size)
        self.win.connect("key-press-event", self.on_key)
        self.win.connect("delete-event", lambda *_: self.cancel() or True)
        if os.environ.get("SEVENTHDROID_UI_WINDOWED") != "1":
            self.win.fullscreen()
        self.show(self.waiting_page())
        self.win.show_all()

        self.channel = Channel(*channel_paths, handler=self.handle, read_write=read_write)
        self.pads = ui_gamepad.Pads()
        self.pad_timer = None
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

    def on_size(self, _widget, allocation):
        width, height = allocation.width, allocation.height
        if width < 200 or height < 200:
            return
        self.apply_scale(self._fit(width, height))
        landscape = width >= height
        changed = landscape != self.landscape
        self.landscape = landscape
        self.relayout(width, changed)

    def column_width(self, width=None):
        """How wide a page's column is in a window WIDTH wide."""
        width = width or self.win.get_allocated_width()
        margin = self.px(32 if self.landscape else 18)
        return min(width - 2 * margin, self.px(1150))

    def relayout(self, width=None, orientation_changed=True):
        width = width or self.win.get_allocated_width()
        margin = self.px(32 if self.landscape else 18)
        column = self.column_width(width)
        # The tabs need the whole header in a narrow window, so the title makes way for them.
        self.title.set_visible(not self.tabs or width >= self.px(820))
        # Side margins, not a width request: long wrapped text would otherwise widen the column.
        side = max(margin, (width - column) // 2)
        for widget in self.columns + [self.header]:
            widget.set_margin_start(side)
            widget.set_margin_end(side)
        if orientation_changed:
            for box in self.button_boxes:
                box.set_orientation(Gtk.Orientation.HORIZONTAL if self.landscape else Gtk.Orientation.VERTICAL)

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
        scroller = self.scroller(box)
        scroller.set_vexpand(True)
        box.set_focus_vadjustment(scroller.get_vadjustment())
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

    def button(self, text, callback, primary=False):
        widget = Gtk.Button(label=text)
        # Touch taps activate the control without moving the controller/keyboard focus ring.
        widget.set_focus_on_click(False)
        if primary:
            styled(widget, "primary")
        widget.connect("clicked", lambda *_: callback())
        return widget

    def _drag_scrolls(self, widget, scroller):
        """A drag that starts anywhere on WIDGET moves SCROLLER.

        The gesture watches in the capture phase, ahead of the buttons, and takes the press over only
        once it has clearly become a vertical drag with somewhere to go. Until then, and on a page that
        fits, the press stays an ordinary tap however much the finger wobbles.
        """
        gesture = Gtk.GestureDrag.new(widget)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        state = {"value": 0.0, "dragging": False}

        def begin(_gesture, _x, _y):
            state["value"] = scroller.get_vadjustment().get_value()
            state["dragging"] = False

        def update(gesture, dx, dy):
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

        gesture.connect("drag-begin", begin)
        gesture.connect("drag-update", update)
        widget.drag_gesture = gesture  # keeps it alive as long as the widget

    def _motion_events(self, widget):
        """Ask for drag events on everything that has a window of its own, so no drag goes unseen."""
        if isinstance(widget, (Gtk.Button, Gtk.Entry, Gtk.Viewport, Gtk.EventBox)):
            widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                              Gdk.EventMask.BUTTON1_MOTION_MASK)
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                self._motion_events(child)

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

    def row(self, text, callback, detail=None, chevron=True, suffix=None):
        widget = styled(Gtk.Button(), "row")
        widget.set_focus_on_click(False)
        if suffix is None and chevron:
            suffix = label("›", "chevron", wrap=False)
        widget.add(self._row_content(text, detail, suffix))
        widget.connect("clicked", lambda *_: callback())
        widget.grouped = True
        return widget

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

        widget = self.row(text, toggle, detail=detail, suffix=switch)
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
        widget = self.row(text, lambda: self.choose_value(text, options, state["value"], pick, description),
                          detail=detail, suffix=chip)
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

    def open_popup(self, title, body, focus=None, buttons=None, on_close=None, scroll=True):
        """A box over the page. B, Escape or a tap outside it closes it; nothing behind it reacts."""
        self.close_popup()
        previous = self.win.get_focus()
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
        self.popup = {"widget": scrim, "previous": previous, "on_close": on_close}
        self.root_box.set_sensitive(False)
        self.overlay.add_overlay(scrim)
        scrim.show_all()
        if focus is not None:
            focus.grab_focus()
        else:
            self.win.set_focus(None)

    def close_popup(self):
        if self.popup is None:
            return
        popup, self.popup = self.popup, None
        self.pad_capture = self.key_capture = None
        self.root_box.set_sensitive(True)
        popup["widget"].destroy()
        previous = popup["previous"]
        if previous is not None and previous.get_mapped():
            previous.grab_focus()
        if popup["on_close"] is not None:
            popup["on_close"]()

    def show(self, page, tabs=None, tab_index=0, on_tab=None, title=None, focus=None,
             activity=False):
        """Replace the page; TABS are names in the header, ON_TAB(index) switches them.

        TITLE only names the window in the task switcher; the header keeps the app name.
        ACTIVITY shows the blue line under the tabs while a task or loading page is working.
        """
        self.close_popup()
        old = self.stack.get_visible_child()
        self._motion_events(page)
        self.stack.add(page)
        page.show_all()
        self.stack.set_visible_child(page)
        if old is not None:
            GLib.timeout_add(200, lambda: (old.destroy(), False)[1])
        # Layout bookkeeping only for what is on this page now.
        self.columns = [w for w in self.columns if w is page or w.is_ancestor(page)]
        self.button_boxes = [w for w in self.button_boxes if w is page or w.is_ancestor(page)]
        if self.page_scroller is not None and not (self.page_scroller is page or self.page_scroller.is_ancestor(page)):
            self.page_scroller = None
        self.win.set_title("%s — %s" % (APP_NAME, title) if title and title != APP_NAME else APP_NAME)
        self.set_tabs(tabs or [], tab_index, on_tab)
        self.set_activity(activity)
        self.relayout()
        self.keynav(focus is not None)
        if focus is not None:
            focus.grab_focus()
            GLib.timeout_add(60, self._reveal, focus)
        else:
            self.win.set_focus(None)
            page.child_focus(Gtk.DirectionType.TAB_FORWARD)

    def _reveal(self, widget):
        """Scroll the page so WIDGET shows; focus alone can't before the page has been laid out."""
        scroller = self.page_scroller
        if scroller is None or widget.get_parent() is None or not widget.is_ancestor(scroller):
            return False
        place = widget.translate_coordinates(scroller.get_child().get_child(), 0, 0)
        if place:
            margin = self.px(60)
            scroller.get_vadjustment().clamp_page(place[1] - margin,
                                                  place[1] + widget.get_allocated_height() + margin)
        return False

    def set_activity(self, active):
        if self.progress_line is None:
            return
        if active:
            self.progress_line.start()
        else:
            self.progress_line.stop()

    def set_tabs(self, names, index, on_tab):
        for child in self.tab_box.get_children():
            child.destroy()
        self.tabs, self.tab_index, self.on_tab = list(names), index, on_tab
        for position, name in enumerate(self.tabs):
            tab = styled(Gtk.Button(label=name), "tab")
            if position == index:
                styled(tab, "active")
            tab.set_can_focus(False)
            tab.connect("clicked", lambda *_, p=position: self.switch_tab(p))
            self.tab_box.pack_start(tab, False, False, 0)
        self.tab_box.show_all()

    def switch_tab(self, position):
        if not self.tabs or self.on_tab is None or self.popup is not None:
            return
        position %= len(self.tabs)
        if position != self.tab_index:
            self.on_tab(position)

    # ---- input --------------------------------------------------------------------------------

    def keynav(self, on=True):
        context = self.win.get_style_context()
        if on and not context.has_class("keynav"):
            context.add_class("keynav")
        elif not on and context.has_class("keynav"):
            context.remove_class("keynav")

    def on_key(self, _widget, event):
        if self.key_capture is not None:
            self.key_capture(event.hardware_keycode - 8)  # X11 key codes are evdev's plus 8
            return True
        name = Gdk.keyval_name(event.keyval) or ""
        if name in ("Up", "Down", "Left", "Right", "Tab", "ISO_Left_Tab", "Return", "KP_Enter", "space"):
            self.keynav(True)
        if name == "Escape":
            self.cancel()
            return True
        if name in ("Page_Up", "Page_Down") and self.tabs:
            self.switch_tab(self.tab_index + (-1 if name == "Page_Up" else 1))
            return True
        return False

    def scan_pads(self):
        for pad in self.pads.scan():
            print("controller: %s (%s)" % (pad.name, pad.path), file=sys.stderr)
            GLib.io_add_watch(pad.fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
                              self.on_pad, pad)
        return True

    def on_pad(self, _fd, condition, pad):
        try:
            actions = pad.read(self.pad_capture)
        except OSError:
            self.pads.drop(pad)
            return False
        for action in actions:
            self.pad_action(action)
        if self.pad_timer is None and self.pads.active():
            self.pad_timer = GLib.timeout_add(30, self.pad_tick)
        return True

    def pad_tick(self):
        for action in self.pads.tick(time.monotonic()):
            if self.pad_capture is None:
                self.pad_action(action)
        if self.pads.active():
            return True
        self.pad_timer = None
        return False

    def pad_action(self, action):
        self.keynav(True)
        if isinstance(action, tuple):
            self.scroll(action[1])
        elif action in ("up", "down", "left", "right"):
            direction = {"up": Gtk.DirectionType.UP, "down": Gtk.DirectionType.DOWN,
                         "left": Gtk.DirectionType.LEFT, "right": Gtk.DirectionType.RIGHT}[action]
            if self.win.get_focus() is None:
                page = self.popup["widget"] if self.popup else self.stack.get_visible_child()
                if page is not None:
                    page.child_focus(Gtk.DirectionType.TAB_FORWARD)
            else:
                self.win.emit("move-focus", direction)
        elif action == "cancel":
            self.cancel()
        elif action == "activate":
            focus = self.win.get_focus()
            if isinstance(focus, Gtk.Button):
                focus.clicked()
            elif isinstance(focus, Gtk.Entry):
                focus.emit("activate")
            elif focus is not None:
                focus.activate()
        elif action in ("prev_tab", "next_tab") and self.tabs:
            self.switch_tab(self.tab_index + (-1 if action == "prev_tab" else 1))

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
        step = max(8.0, adjustment.get_page_size() * 0.04)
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
            self.render_progress(self.progress["tab"])  # a question asked during a task: back to it
        else:
            self.show(self.waiting_page())

    def cancel(self):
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
        if op not in ("progress", "progress_end", "close", "progress_begin") and self.progress is not None:
            self.hide_progress()  # the page this op shows covers the progress page until it is answered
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
        entry = Gtk.Entry()
        entry.set_text(request.get("default", ""))
        entry.set_activates_default(False)
        entry.connect("activate", lambda *_: self.answer("ok", entry.get_text()))
        ok = self.button("OK", lambda: self.answer("ok", entry.get_text()), primary=True)
        cancel = self.button("Cancel", lambda: self.answer("cancel"))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.column(label(request.get("text", "")), entry), True, True, 0)
        page.pack_start(self.column(self.buttons(ok, cancel), scroll=False), False, False, 0)
        self.on_cancel = lambda: self.answer("cancel")
        self.show(page, focus=entry)
        self.wait_for_user("entry", lambda: self.answer("ok", entry.get_text()))

    def handle_choose(self, request):
        """text, options [...]; the first is the default. Reply ok <index> or cancel."""
        rows = [self.row(option, lambda i=i: self.answer("ok", str(i)))
                for i, option in enumerate(request.get("options", []))]
        question = label(request.get("text", ""), "page-title")
        cancel = styled(self.button("Cancel", lambda: self.answer("cancel")), "flat-button")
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
            render(keep_scroll=True)

        def go(path):
            state["cwd"] = path
            render()

        def render(keep_scroll=False):
            position = self.page_scroller.get_vadjustment().get_value() if keep_scroll and self.page_scroller else 0
            cwd = state["cwd"]
            folders, files = list_folder(cwd, patterns, not folders_kind)
            rows = []
            parent = os.path.dirname(cwd.rstrip("/")) or "/"
            if cwd != "/":
                rows.append(self.row("← Up to %s" % (friendly_path(parent).rsplit("/", 1)[-1] or "/"),
                                     lambda: go(parent), chevron=False))
            for name in folders:
                full = os.path.join(cwd, name)
                if folders_kind and many:
                    picked = full in state["picked"]
                    row = self.row(("✓ " if picked else "") + name, lambda f=full: toggle(f),
                                   detail="Folder · tap to select", chevron=False)
                    if picked:
                        styled(row, "selected")
                    opener = self.button("Open ›", lambda f=full: go(f))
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
                                   chevron=False)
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
                                  lambda: done(state["picked"]), primary=True)
                use.set_sensitive(bool(state["picked"]))
            elif folders_kind:
                use = self.button("Use this folder", lambda: done([state["cwd"]]), primary=True)
            else:
                use = None
            cancel = self.button("Cancel", lambda: self.answer("cancel"))
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.pack_start(self.column(title, where, *rows), True, True, 0)
            page.pack_start(self.column(self.buttons(use, cancel), scroll=False), False, False, 0)
            self.show(page)
            self.on_cancel = lambda: self.answer("cancel")
            if keep_scroll and self.page_scroller:
                GLib.idle_add(lambda: (self.page_scroller.get_vadjustment().set_value(position), False)[1])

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
        """title, log (a file to show live on the Log tab). Reply ok at once."""
        self.stop_progress()
        self.progress = {"title": request.get("title") or "Working", "log": request.get("log"),
                         "step": "Starting…", "text": "", "recent": [], "offset": 0, "timer": None, "view": None,
                         "tab": 0, "shown": False}
        self.render_progress(0)
        self.channel.send("ok")

    def handle_progress(self, request):
        """step: what the task is doing; text: the latest line about it, if any. Reply ok."""
        progress = self.progress
        if progress is not None:
            step = request.get("step") or progress["step"]
            text = request.get("text", "")
            if text.rstrip(".…") == step.rstrip(".…"):
                text = ""
            if progress["text"]:
                progress["recent"] = (progress["recent"] + [progress["text"]])[-6:]
            progress["step"], progress["text"] = step, text
            if progress["shown"] and progress["tab"] == 0:
                self.step_label.set_text(step)
                self.detail_label.set_text(text)
                self.recent_label.set_text("\n".join(reversed(progress["recent"])))
        self.channel.send("ok")

    def handle_progress_end(self, _request):
        """The task's work is over; its page stays until the next one replaces it."""
        self.set_activity(False)
        self.stop_progress()
        self.channel.send("ok")

    def hide_progress(self):
        progress = self.progress
        progress["shown"] = False
        if progress.get("timer"):
            GLib.source_remove(progress["timer"])
            progress["timer"] = None
        self.step_label = self.detail_label = self.recent_label = None

    def stop_progress(self):
        if self.progress and self.progress.get("timer"):
            GLib.source_remove(self.progress["timer"])
        self.progress = None
        self.step_label = self.detail_label = self.recent_label = None

    def render_progress(self, position):
        progress = self.progress
        progress["tab"] = position
        progress["shown"] = True
        if progress.get("timer"):
            GLib.source_remove(progress["timer"])
            progress["timer"] = None
        heading = label(progress["title"], "page-title")
        if position == 0:
            self.step_label = label(progress["step"], "step")
            self.detail_label = label(progress["text"])
            self.recent_label = label("\n".join(reversed(progress["recent"])), "recent")
            body = self.column(heading, self.step_label, self.detail_label, self.recent_label)
        else:
            view, scroller, box = self.text_view("")
            progress["view"] = (view, scroller)
            progress["offset"] = 0
            body = self.column(heading, box, scroll=False, expand_last=True)
            self.page_scroller = scroller
            self.tail_log()
            progress["timer"] = GLib.timeout_add(1000, self.tail_log)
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
        self.show(page, tabs=["Progress", "Log"], tab_index=position, on_tab=self.render_progress,
                  title=progress["title"], activity=True)

    def task_cancel_label(self):
        """The Cancel control's label on the waiting and progress pages; empty when there is no task."""
        return ""

    def request_cancel(self):
        """Cancel was chosen for the running task; the app asks first and then stops it."""

    def tail_log(self):
        progress = self.progress
        if progress is None or not progress["shown"] or progress["tab"] != 1 or not progress.get("log"):
            return False
        view, scroller = progress["view"]
        try:
            with open(progress["log"], "rb") as f:
                f.seek(0, os.SEEK_END)
                end = f.tell()
                start = progress["offset"] or max(0, end - 262144)
                f.seek(start)
                data = f.read()
                progress["offset"] = f.tell()
        except OSError:
            return True
        if data:
            adjustment = scroller.get_vadjustment()
            at_bottom = adjustment.get_value() >= adjustment.get_upper() - adjustment.get_page_size() - 4
            text = data.decode("utf-8", "replace")
            buffer = view.get_buffer()
            buffer.insert(buffer.get_end_iter(), text)
            if at_bottom:
                GLib.idle_add(lambda: (adjustment.set_value(adjustment.get_upper()), False)[1])
        return True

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
