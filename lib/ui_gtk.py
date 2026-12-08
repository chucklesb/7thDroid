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

Ops: question, entry, choose, menu, paths, info, error, done, text, progress_begin, progress,
progress_end, close. See handle_* below for each one's fields.

Touch comes first: big rows and buttons, a layout that follows the window's shape (landscape or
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

import ui_gamepad  # noqa: E402
from ui_model import friendly_path, group_tabs, human_size, list_folder  # noqa: E402

APP_NAME = "7thDroid"

# DroidDeck's default dark theme (app/src/main/java/com/droiddeck/launcher/ui/Theme.kt).
PALETTE = {
    "background": "#0A0B0D", "surface": "#121417", "surface_variant": "#1A1D22",
    "line": "#262A31", "line2": "#343A43", "text": "#F2F4F7", "muted": "#9AA3AF",
    "primary": "#1A9FFF", "primary2": "#1487DB", "on_primary": "#03111F",
    "good": "#4CD37F", "error": "#FF8A80",
}

CSS = """
window, .root {{ background-color: {background}; color: {text}; font-size: {font}px; }}
label {{ color: {text}; }}
.muted {{ color: {muted}; }}
.header {{ padding: {pad_s}px {pad}px; border-bottom: 1px solid {line}; background-color: {background}; }}
.app-title {{ font-weight: 700; font-size: {font_l}px; }}
.page-title {{ font-weight: 700; font-size: {font_xl}px; }}
.error-title {{ color: {error}; }}
.good-title {{ color: {good}; }}
.column {{ padding: {pad}px 0; }}
.card {{ background-color: {surface}; border: 1px solid {line}; border-radius: {radius}px; padding: {pad}px; }}
.note {{ background-color: {surface_variant}; border-radius: {radius}px; padding: {pad_s}px {pad}px; }}
button {{ background-image: none; box-shadow: none; text-shadow: none; border-radius: {radius}px;
          border: 1px solid {line2}; background-color: {surface_variant}; color: {text};
          padding: {pad_s}px {pad}px; min-height: {touch}px; min-width: {touch}px; outline-width: 0; }}
button:active, button:checked {{ background-color: {line2}; }}
button label {{ color: inherit; }}
button.primary {{ background-color: {primary}; border-color: {primary}; color: {on_primary}; font-weight: 700; }}
button.primary:active {{ background-color: {primary2}; }}
button.primary:disabled {{ background-color: {surface_variant}; border-color: {line}; color: {muted}; }}
button.row {{ background-color: {surface}; border-color: {line}; padding: {pad_s}px {pad}px; min-height: {row}px; }}
button.row.selected {{ border-color: {primary}; background-color: {surface_variant}; }}
button.flat-button {{ background-color: transparent; border-color: transparent; color: {muted}; }}
.check {{ color: {primary}; font-weight: 700; }}
.chevron {{ color: {muted}; font-size: {font_l}px; }}
button.tab {{ border-radius: 999px; background-color: transparent; border-color: transparent; color: {muted};
              min-height: {tab}px; padding: 0 {pad}px; font-size: {font}px; }}
button.tab.active {{ background-color: {surface_variant}; border-color: {line2}; color: {text}; font-weight: 700; }}
.progress-track {{ background-color: {line}; border-radius: 999px; }}
.progress-segment {{ background-color: {primary}; border-radius: 999px; }}
.text-shield {{ background-color: transparent; border-color: transparent; padding: 0; min-width: 0; min-height: 0; }}
button.text-shield:active {{ background-color: transparent; }}
.tab-hint {{ color: {muted}; background-color: {surface_variant}; border: 1px solid {line}; border-radius: 999px;
             font-size: {font_s}px; font-weight: 700; padding: 2px {pad_s}px; }}
.keynav button:focus, .keynav entry:focus {{ border-color: {primary}; box-shadow: 0 0 0 {focus}px {primary}; }}
.keynav button.primary:focus {{ border-color: {text}; box-shadow: 0 0 0 {focus}px {text}; }}
entry {{ background-image: none; background-color: {surface_variant}; color: {text}; border: 1px solid {line2};
         border-radius: {radius}px; padding: {pad_s}px {pad}px; min-height: {touch}px; font-size: {font}px;
         box-shadow: none; caret-color: {primary}; }}
entry:focus {{ border-color: {primary}; }}
textview, textview text {{ background-color: {background}; color: {text}; }}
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
        self.tabs = []
        self.tab_index = 0
        self.on_tab = None
        self.menu_tab = None
        self.menu_item = {}
        self.progress = None
        self.progress_line = None
        self.step_label = None
        self.recent_label = None

        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-application-prefer-dark-theme", True)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.apply_scale(1.0)

        self.win = Gtk.Window(title=APP_NAME)
        self.win.set_default_size(1280, 720)
        styled(self.win, "root")
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header_area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header = styled(Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12), "header")
        self.title = label(APP_NAME, "app-title", wrap=False)
        self.title.set_valign(Gtk.Align.CENTER)
        self.title.set_halign(Gtk.Align.START)
        self.tab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.tab_box.set_valign(Gtk.Align.CENTER)
        self.tab_left_hint = styled(Gtk.Label(label="LB"), "tab-hint")
        self.tab_left_hint.set_valign(Gtk.Align.CENTER)
        self.tab_right_hint = styled(Gtk.Label(label="RB"), "tab-hint")
        self.tab_right_hint.set_valign(Gtk.Align.CENTER)
        self.tab_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.tab_row.set_halign(Gtk.Align.CENTER)
        self.tab_row.set_valign(Gtk.Align.CENTER)
        self.tab_row.set_size_request(-1, max(1, int(round(50 * self.scale))))
        self.tab_row.pack_start(self.tab_left_hint, False, False, 0)
        self.tab_row.pack_start(self.tab_box, False, False, 0)
        self.tab_row.pack_end(self.tab_right_hint, False, False, 0)
        # The tabs are the centre child, so the static app title cannot push them sideways.
        header_overlay = Gtk.Overlay()
        header_overlay.add(self.tab_row)
        header_overlay.add_overlay(self.title)
        header.pack_start(header_overlay, True, True, 0)
        header_area.pack_start(header, False, False, 0)
        self.progress_line = ProgressLine()
        self.progress_line.set_thickness(max(3, int(round(6 * self.scale))))
        header_area.pack_start(self.progress_line, False, False, 0)
        root.pack_start(header_area, False, False, 0)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(120)
        root.pack_start(self.stack, True, True, 0)
        self.win.add(root)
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

    def apply_scale(self, scale):
        if abs(scale - self.scale) < 0.02:
            return
        self.scale = scale

        def px(value):
            return max(1, int(round(value * scale)))

        values = dict(PALETTE)
        values.update(font=px(20), font_s=px(16), font_l=px(24), font_xl=px(30), pad=px(20),
                      pad_s=px(12), radius=px(16), touch=px(54), row=px(54), tab=px(50),
                      focus=px(3), scroll=px(8))
        self.css.load_from_data(CSS.format(**values).encode("utf-8"))
        if getattr(self, "tab_row", None) is not None:
            # Keep the header tall enough for the static title even when a page has no tabs.
            self.tab_row.set_size_request(-1, px(50))
        if self.progress_line is not None:
            self.progress_line.set_thickness(max(3, int(round(6 * scale))))

    def on_size(self, _widget, allocation):
        width, height = allocation.width, allocation.height
        if width < 200 or height < 200:
            return
        self.apply_scale(max(0.75, min(2.2, min(width, height) / 720.0)))
        landscape = width >= height
        changed = landscape != self.landscape
        self.landscape = landscape
        self.relayout(width, changed)

    def relayout(self, width=None, orientation_changed=True):
        width = width or self.win.get_allocated_width()
        margin = int(24 * self.scale)
        column = min(int(width * 0.74), int(1150 * self.scale)) if self.landscape else width - 2 * margin
        # The static title shares the header with the tabs; drop it in narrow portrait so the
        # centred tabs keep their full row. A page with no tabs keeps the title instead.
        self.title.set_visible(not self.tabs or width >= 900 * self.scale)
        # Side margins, not a width request: long wrapped text would otherwise widen the column.
        side = max(margin, (width - column) // 2)
        for widget in self.columns:
            widget.set_margin_start(side)
            widget.set_margin_end(side)
        if orientation_changed:
            for box in self.button_boxes:
                box.set_orientation(Gtk.Orientation.HORIZONTAL if self.landscape else Gtk.Orientation.VERTICAL)

    def column(self, *children, scroll=True, expand_last=False):
        """A page body: a centred column (landscape) or full width (portrait), scrolling when tall."""
        box = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=int(14 * self.scale) or 12), "column")
        for index, child in enumerate(children):
            if child is not None:
                last = expand_last and index == len(children) - 1
                box.pack_start(child, last, last, 0)
        self.columns.append(box)
        if not scroll:
            box.set_vexpand(expand_last)  # only a column with a growing last child takes spare height
            return box
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_kinetic_scrolling(True)
        scroller.set_vexpand(True)
        viewport = Gtk.Viewport()
        viewport.set_shadow_type(Gtk.ShadowType.NONE)
        viewport.add(box)
        scroller.add(viewport)
        box.set_focus_vadjustment(scroller.get_vadjustment())
        self.page_scroller = scroller
        return scroller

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

    def _scroller_for(self, widget):
        widget = widget.get_parent()
        while widget is not None and not isinstance(widget, Gtk.ScrolledWindow):
            widget = widget.get_parent()
        return widget

    def _drag_row(self, widget, callback):
        """Touch drags on a row scroll its page; a small tap still activates the row."""
        widget.set_focus_on_click(False)
        widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                          Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.TOUCH_MASK)
        state = {"pressed": False, "moved": False, "start": 0.0, "value": 0.0,
                 "scroller": None}

        def press(_widget, event):
            state["pressed"] = True
            state["moved"] = False
            state["start"] = event.y_root
            state["scroller"] = self._scroller_for(widget)
            if state["scroller"] is not None:
                state["value"] = state["scroller"].get_vadjustment().get_value()
            return False

        def motion(_widget, event):
            if not state["pressed"] or state["scroller"] is None:
                return False
            dy = event.y_root - state["start"]
            if abs(dy) > 8:
                state["moved"] = True
            if state["moved"]:
                adjustment = state["scroller"].get_vadjustment()
                lower = adjustment.get_lower()
                upper = max(lower, adjustment.get_upper() - adjustment.get_page_size())
                adjustment.set_value(min(upper, max(lower, state["value"] - dy)))
            return False

        def release(_widget, _event):
            state["pressed"] = False
            return False

        def activate(*_):
            if state["moved"]:
                state["moved"] = False
                return
            callback()

        widget.connect("button-press-event", press)
        widget.connect("motion-notify-event", motion)
        widget.connect("button-release-event", release)
        widget.connect("clicked", activate)

    def _drag_scroll(self, widget, scroller):
        """Touch drags on the transparent text shield scroll its view."""
        widget.set_can_focus(False)
        widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                          Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.TOUCH_MASK |
                          Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        state = {"pressed": False, "moved": False, "start": 0.0, "value": 0.0}

        def press(_widget, event):
            state["pressed"] = True
            state["moved"] = False
            state["start"] = event.y_root
            state["value"] = scroller.get_vadjustment().get_value()
            return True

        def motion(_widget, event):
            if not state["pressed"]:
                return False
            dy = event.y_root - state["start"]
            if abs(dy) > 6:
                state["moved"] = True
            if state["moved"]:
                adjustment = scroller.get_vadjustment()
                lower = adjustment.get_lower()
                upper = max(lower, adjustment.get_upper() - adjustment.get_page_size())
                adjustment.set_value(min(upper, max(lower, state["value"] - dy)))
            return True

        def release(_widget, _event):
            state["pressed"] = False
            return True

        def scroll(_widget, event):
            adjustment = scroller.get_vadjustment()
            if event.direction == Gdk.ScrollDirection.SMOOTH:
                delta = event.delta_y
            elif event.direction == Gdk.ScrollDirection.UP:
                delta = -1.0
            elif event.direction == Gdk.ScrollDirection.DOWN:
                delta = 1.0
            else:
                return False
            adjustment.set_value(adjustment.get_value() +
                                 delta * max(8.0, adjustment.get_page_size() * 0.06))
            return True

        widget.connect("button-press-event", press)
        widget.connect("motion-notify-event", motion)
        widget.connect("button-release-event", release)
        widget.connect("scroll-event", scroll)

    def text_view(self, text):
        """A read-only, wrapped text view and its scroller; touch drags scroll it."""
        view = styled(Gtk.TextView(), "log")
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_sensitive(False)
        view.get_buffer().set_text(text)
        scroller = styled(Gtk.ScrolledWindow(), "card")
        scroller.set_kinetic_scrolling(True)
        scroller.add(view)
        scroller.set_vexpand(True)
        box = styled(Gtk.Button(), "text-shield")
        box.set_relief(Gtk.ReliefStyle.NONE)
        box.set_can_focus(False)
        box.set_focus_on_click(False)
        box.add(scroller)
        self._drag_scroll(box, scroller)
        return view, scroller, box

    def row(self, text, callback, detail=None, chevron=True):
        widget = styled(Gtk.Button(), "row")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texts.set_valign(Gtk.Align.CENTER)
        texts.pack_start(label(text), False, False, 0)
        if detail:
            details = detail if isinstance(detail, (list, tuple)) else [detail]
            for line in details:
                if line:
                    texts.pack_start(label(line, "muted"), False, False, 0)
        inner.pack_start(texts, True, True, 0)
        if chevron:
            mark = label("›", "chevron", wrap=False)
            mark.set_valign(Gtk.Align.CENTER)
            inner.pack_end(mark, False, False, 0)
        widget.add(inner)
        self._drag_row(widget, callback)
        return widget

    def show(self, page, tabs=None, tab_index=0, on_tab=None, title=None, focus=None,
             activity=False):
        """Replace the page; TABS are names in the header, ON_TAB(index) switches them.

        TITLE only names the window in the task switcher; the header keeps the app name.
        ACTIVITY shows the blue line under the tabs while a task or loading page is working.
        """
        old = self.stack.get_visible_child()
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
        else:
            self.win.set_focus(None)
            page.child_focus(Gtk.DirectionType.TAB_FORWARD)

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
        hints = len(self.tabs) > 1
        self.tab_left_hint.set_visible(hints)
        self.tab_right_hint.set_visible(hints)
        for position, name in enumerate(self.tabs):
            tab = styled(Gtk.Button(label=name), "tab")
            if position == index:
                styled(tab, "active")
            tab.set_can_focus(False)
            tab.connect("clicked", lambda *_, p=position: self.switch_tab(p))
            self.tab_box.pack_start(tab, False, False, 0)
        self.tab_box.show_all()

    def switch_tab(self, position):
        if not self.tabs or self.on_tab is None:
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
            actions = pad.read()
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
                page = self.stack.get_visible_child()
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
        if self.on_cancel is not None:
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

    def waiting_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_valign(Gtk.Align.CENTER)
        working = label("Working…", "step", xalign=0.5)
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

    def handle_menu(self, request):
        """title, note, items [{label, tab}]: tabs in order of first appearance. Reply ok <item index> or
        cancel (closed)."""
        tabs = group_tabs(request.get("items", []))
        names = [name for name, _ in tabs]
        index = names.index(self.menu_tab) if self.menu_tab in names else 0

        def render(position):
            self.menu_tab = names[position]
            _, entries = tabs[position]
            status = None
            if position == 0 and (request.get("title") or request.get("note")):
                status = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "note")
                if request.get("title"):
                    status.pack_start(label(request["title"]), False, False, 0)
                if request.get("note"):
                    status.pack_start(label(request["note"].strip(), "muted"), False, False, 0)
            name = names[position]

            def remember(_row, _event, item):
                self.menu_item[name] = item
                return False

            rows = []
            for row_number, (item, text) in enumerate(entries):
                def choose(item=item, row_number=row_number):
                    self.menu_item[name] = row_number
                    self.answer("ok", str(item))
                row = self.row(text, choose)
                row.connect("focus-in-event", remember, row_number)
                rows.append(row)
            wanted = min(self.menu_item.get(name, 0), len(rows) - 1) if rows else None
            self.show(self.column(status, *rows), tabs=names, tab_index=position, on_tab=render,
                      focus=rows[wanted] if rows else None)
            self.on_cancel = lambda: self.answer("cancel")

        render(index)
        self.wait_for_user("menu", lambda: self.answer("ok", str(tabs[0][1][0][0])))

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
        self.message(request, request.get("title") or "Something went wrong", "error-title", "OK",
                     save_logs=True)

    def handle_text(self, request):
        """title, file or text: a read-only viewer (the last MB of a file). Reply ok once closed."""
        text = request.get("text")
        if text is None:
            try:
                with open(request.get("file", ""), "rb") as f:
                    f.seek(0, os.SEEK_END)
                    f.seek(max(0, f.tell() - 1048576))
                    text = f.read().decode("utf-8", "replace")
            except OSError as e:
                text = "Could not read %s: %s" % (request.get("file"), e.strerror)
        view, scroller, box = self.text_view(text)
        close = self.button("Close", lambda: self.answer("ok"), primary=True)
        title = label(request.get("title", ""), "page-title") if request.get("title") else None
        body = self.column(title, box, scroll=False, expand_last=True)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(body, True, True, 0)
        page.pack_start(self.column(self.buttons(close), scroll=False), False, False, 0)
        self.page_scroller = scroller
        self.on_cancel = lambda: self.answer("ok")
        self.show(page, focus=close)
        GLib.idle_add(lambda: (scroller.get_vadjustment().set_value(0), False)[1])
        self.wait_for_user("text", lambda: self.answer("ok"))

    # ---- progress -----------------------------------------------------------------------------

    def handle_progress_begin(self, request):
        """title, log (a file to show live on the Log tab). Reply ok at once."""
        self.stop_progress()
        self.progress = {"title": request.get("title") or "Working", "log": request.get("log"),
                         "step": "Starting…", "recent": [], "offset": 0, "timer": None, "view": None,
                         "tab": 0, "shown": False}
        self.render_progress(0)
        self.channel.send("ok")

    def handle_progress(self, request):
        """text: the current step. Reply ok."""
        progress = self.progress
        if progress is not None:
            text = request.get("text", "")
            if progress["step"] and progress["step"] != "Starting…":
                progress["recent"] = (progress["recent"] + [progress["step"]])[-6:]
            progress["step"] = text
            if progress["shown"] and progress["tab"] == 0:
                self.step_label.set_text(text)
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
        self.step_label = self.recent_label = None

    def stop_progress(self):
        if self.progress and self.progress.get("timer"):
            GLib.source_remove(self.progress["timer"])
        self.progress = None
        self.step_label = self.recent_label = None

    def render_progress(self, position):
        progress = self.progress
        progress["tab"] = position
        progress["shown"] = True
        self.on_cancel = None
        if progress.get("timer"):
            GLib.source_remove(progress["timer"])
            progress["timer"] = None
        heading = label(progress["title"], "page-title")
        if position == 0:
            self.step_label = label(progress["step"], "step")
            self.recent_label = label("\n".join(reversed(progress["recent"])), "recent")
            page = self.column(heading, self.step_label, self.recent_label)
        else:
            view, scroller, box = self.text_view("")
            progress["view"] = (view, scroller)
            progress["offset"] = 0
            page = self.column(heading, box, scroll=False, expand_last=True)
            self.page_scroller = scroller
            self.tail_log()
            progress["timer"] = GLib.timeout_add(1000, self.tail_log)
        self.show(page, tabs=["Progress", "Log"], tab_index=position, on_tab=self.render_progress,
                  title=progress["title"], activity=True)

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
