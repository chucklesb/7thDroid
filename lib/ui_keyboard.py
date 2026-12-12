"""The on-screen keyboard for text entries, and the rules it follows.

The layout is Steam's, five rows of 30 width units: US QWERTY with the shifted symbol on every
number and punctuation key, function keys (Tab, Backspace, Caps, Enter and both Shifts) the width
Steam gives them, and a space bar with four arrow keys on the last row. The pure part below has no
GTK: the rows, the neighbour search, the character a key gives under Shift/Caps, and a plain text
model. The widget is built from Gtk.Buttons over a grid, one column per width unit, so the keys
keep their proportions at every size. It is always dark, like Steam's keyboard, whatever the app
theme.
"""

from ui_gamepad import REPEAT_DELAY, REPEAT_EVERY

ROW_WIDTH = 30
DEFAULT_FOCUS = "g"

FUNCTION_KINDS = {"backspace", "tab", "caps", "enter", "shift", "hide", "left", "right", "up", "down"}
REPEAT_KINDS = {"backspace", "left", "right", "up", "down"}
# Pad actions that depend on which key is highlighted.
CURSOR_ACTIONS = {"up", "down", "left", "right", "activate"}


class Key:
    """One key: its identifier, what is drawn, its width in 30ths, and its shifted symbol."""

    def __init__(self, name, label=None, width=2, kind="char", shift=None, hint=None):
        self.name = name
        self.label = name if label is None else label
        self.width = width
        self.kind = kind
        self.shift = shift
        self.hint = hint

    def __repr__(self):
        return "Key(%r)" % self.name


def _letters(lower, upper):
    return [Key(letter, shift=upper_letter) for letter, upper_letter in zip(lower, upper)]


ROWS = [
    [Key("`", shift="~"), Key("1", shift="!"), Key("2", shift="@"), Key("3", shift="#"),
     Key("4", shift="$"), Key("5", shift="%"), Key("6", shift="^"), Key("7", shift="&"),
     Key("8", shift="*"), Key("9", shift="("), Key("0", shift=")"), Key("-", shift="_"),
     Key("=", shift="+"), Key("backspace", "Backspace", width=4, kind="backspace", hint="X")],
    [Key("tab", "Tab", width=3, kind="tab")]
    + _letters("qwertyuiop", "QWERTYUIOP")
    + [Key("[", shift="{"), Key("]", shift="}"), Key("\\", shift="|", width=3)],
    [Key("caps", "Caps", width=4, kind="caps", hint="L3")]
    + _letters("asdfghjkl", "ASDFGHJKL")
    + [Key(";", shift=":"), Key("'", shift="\""),
       Key("enter", "Enter", width=4, kind="enter", hint="R2")],
    [Key("shift", "Shift", width=5, kind="shift", hint="L2")]
    + _letters("zxcvbnm", "ZXCVBNM")
    + [Key(",", shift="<"), Key(".", shift=">"), Key("/", shift="?"),
       Key("shift", "Shift", width=5, kind="shift", hint="L2")],
    [Key("hide", "Hide", width=4, kind="hide"),
     Key("space", "Space", width=18, kind="space", hint="Y"),
     Key("left", "◀", kind="left"), Key("right", "▶", kind="right"),
     Key("up", "▲", kind="up"), Key("down", "▼", kind="down")],
]


def key(name):
    """The first key called NAME."""
    row, index = by_name(name)
    return ROWS[row][index]


def by_name(name):
    """(row, index) of the first key called NAME."""
    for row_number, row in enumerate(ROWS):
        for index, item in enumerate(row):
            if item.name == name:
                return row_number, index
    raise KeyError(name)


def row_spans(row):
    """The (start, end) of every key in ROW, in width units."""
    spans = []
    start = 0
    for item in row:
        spans.append((start, start + item.width))
        start += item.width
    return spans


def _centre(span):
    return (span[0] + span[1]) / 2.0


def move_focus(rows, row, index, direction, anchor=None):
    """The (row, index) DIRECTION from rows[row][index]; at an edge, the same key.

    Up and down go to the adjacent row and pick the key whose span covers ANCHOR, the horizontal
    point kept through repeated up/down moves, then the one nearest it. A caller that keeps the
    anchor (like Window.nav_column) holds its column across rows of different key widths.
    """
    if direction in ("left", "right"):
        target = index + (1 if direction == "right" else -1)
        return row, min(max(target, 0), len(rows[row]) - 1)
    target_row = row + (-1 if direction == "up" else 1)
    if not 0 <= target_row < len(rows):
        return row, index
    if anchor is None:
        anchor = _centre(row_spans(rows[row])[index])
    spans = row_spans(rows[target_row])

    def score(i):
        span = spans[i]
        covers = 1.0 if span[0] <= anchor < span[1] else 0.0
        return covers, -abs(_centre(span) - anchor), -span[0]

    best = max(range(len(spans)), key=score)
    return target_row, best


def key_character(item, shifted=False, caps=False):
    """The character ITEM types, or None for a function key."""
    if item.kind == "space":
        return " "
    if item.kind != "char":
        return None
    if len(item.label) == 1 and item.label.isalpha():
        return item.label.upper() if shifted or caps else item.label.lower()
    return item.shift if shifted and item.shift else item.label


class Typing:
    """Shift and Caps: one-shot Shift, Shift held (L2) and Caps lock."""

    def __init__(self):
        self.shift = False       # the on-screen Shift key: one character
        self.held_shift = False  # L2 held
        self.caps = False

    def shifted(self):
        return self.shift or self.held_shift

    def character(self, item):
        return key_character(item, self.shifted(), self.caps)

    def press(self, item):
        """The character ITEM gives; a one-shot Shift is used up by a character key."""
        value = self.character(item)
        if item.kind in ("char", "space") and self.shift:
            self.shift = False
        return value

    def toggle_shift(self):
        self.shift = not self.shift

    def set_held_shift(self, on):
        self.held_shift = bool(on)

    def toggle_caps(self):
        self.caps = not self.caps


class Text:
    """A one-line field's text, cursor and selection, for the keyboard's text actions."""

    def __init__(self, value="", cursor=None):
        self.value = value
        self.cursor = len(value) if cursor is None else min(max(cursor, 0), len(value))
        self.anchor = self.cursor

    def selection(self):
        return min(self.anchor, self.cursor), max(self.anchor, self.cursor)

    def select_all(self):
        self.anchor, self.cursor = 0, len(self.value)

    def insert(self, text):
        start, end = self.selection()
        self.value = self.value[:start] + text + self.value[end:]
        self.cursor = self.anchor = start + len(text)

    def backspace(self):
        start, end = self.selection()
        if start == end and start:
            start -= 1
        if start != end:
            self.value = self.value[:start] + self.value[end:]
            self.cursor = self.anchor = start

    def move(self, direction):
        """Clear the selection and move: left, right, start or end."""
        start, end = self.selection()
        if direction == "start":
            position = 0
        elif direction == "end":
            position = len(self.value)
        elif direction == "left":
            position = start if start != end else self.cursor - 1
        else:
            position = end if start != end else self.cursor + 1
        self.cursor = self.anchor = min(max(position, 0), len(self.value))


try:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk, Pango
except (ImportError, ValueError):
    Gtk = None


if Gtk is not None:
    def _style(widget, *names):
        for name in names:
            widget.get_style_context().add_class(name)
        return widget

    class Keyboard(Gtk.Revealer):
        """The window's keyboard: a dark grid of keys, shown below the page while a text entry is
        being edited."""

        def __init__(self, window):
            super().__init__()
            self.window = window
            self.entry = None
            self.opened = False
            self.typing = Typing()
            self.focus = by_name(DEFAULT_FOCUS)
            self.column = None
            self.repeat_key = None
            self.repeat_timer = None
            self.set_transition_type(Gtk.RevealerTransitionType.NONE
                                     if window.TRANSITION_MS <= 0
                                     else Gtk.RevealerTransitionType.SLIDE_UP)
            self.set_transition_duration(window.TRANSITION_MS)
            self.panel = _style(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "osk")
            self.grid = Gtk.Grid()
            self.grid.set_column_homogeneous(True)
            self.grid.set_row_homogeneous(True)
            self.grid.set_column_spacing(max(1, window.px(2)))
            self.grid.set_row_spacing(max(1, window.px(2)))
            self.grid.set_hexpand(True)
            # Explicitly not expanding: the keys expand to fill their rows, and without this the
            # grid reports that upwards, so Gtk.Box shares the spare height with the page and
            # centres the keyboard in its row. Its height is set in resize() instead.
            self.grid.set_vexpand(False)
            self.buttons = []
            for row_number, row in enumerate(ROWS):
                made = []
                column = 0
                for item in row:
                    button = self._button(item)
                    self.grid.attach(button, column, row_number, item.width, 1)
                    column += item.width
                    made.append(button)
                self.buttons.append(made)
            self.panel.pack_start(self.grid, True, True, 0)
            self.add(self.panel)

        def _button(self, item):
            button = Gtk.Button()
            button.set_focus_on_click(False)
            button.set_can_focus(False)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_hexpand(True)
            button.set_vexpand(True)
            _style(button, "osk-key")
            if item.kind in FUNCTION_KINDS:
                _style(button, "osk-fn")
            if item.kind == "space":
                _style(button, "osk-space")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            inner.set_margin_start(max(2, self.window.px(6)))
            inner.set_margin_end(max(2, self.window.px(6)))
            inner.set_margin_top(max(1, self.window.px(3)))
            inner.set_margin_bottom(max(1, self.window.px(2)))
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            if item.shift:
                mark = Gtk.Label(label=item.shift)
                mark.set_xalign(0.0)
                mark.set_line_wrap(False)
                _style(mark, "osk-shift")
                top.pack_start(mark, False, False, 0)
            if item.hint:
                hint = Gtk.Label(label=item.hint)
                hint.set_xalign(1.0)
                hint.set_line_wrap(False)
                _style(hint, "osk-hint")
                top.pack_end(hint, False, False, 0)
            if item.shift or item.hint:
                inner.pack_start(top, False, False, 0)
            main = Gtk.Label(label=item.label)
            main.set_line_wrap(False)
            main.set_ellipsize(Pango.EllipsizeMode.END)
            main.set_max_width_chars(2 if item.kind == "char" else 4)
            main.set_justify(Gtk.Justification.CENTER)
            main.set_valign(Gtk.Align.END if item.shift else Gtk.Align.CENTER)
            _style(main, "osk-main")
            inner.pack_start(main, True, True, 0)
            button.add(inner)
            button.connect("clicked", self._clicked, item)
            if item.kind in REPEAT_KINDS:
                button.connect("button-press-event", self._pressed, item)
                button.connect("button-release-event", self._released, item)
            return button

        # ---- show and hide -----------------------------------------------------------------

        def is_open(self):
            return self.opened

        def open(self, entry):
            self.entry = entry
            self.opened = True
            self.typing = Typing()
            self.focus = by_name(DEFAULT_FOCUS)
            self.column = None
            self._hot()
            self._sync_modifiers()
            entry.select_region(0, -1)
            entry.grab_focus()

        def close(self):
            self._stop_repeat()
            self.opened = False
            self.entry = None

        def resize(self, _width, height):
            """About 44% of the window's height, as Steam's keyboard is."""
            self.grid.set_size_request(-1, max(self.window.px(160), int(height * 0.44)))

        # ---- focus and typing --------------------------------------------------------------

        def focus_name(self):
            return ROWS[self.focus[0]][self.focus[1]].name

        def set_focus(self, row, index):
            self.focus = (row, index)
            self.column = None
            self._hot()

        def _move_to(self, row, index):
            self.focus = (row, index)
            self._hot()

        def set_focus_by_name(self, name):
            self.set_focus(*by_name(name))

        def _position(self, item):
            for row_number, row in enumerate(ROWS):
                for index, candidate in enumerate(row):
                    if candidate is item:
                        return row_number, index
            return self.focus

        def _focus_centre(self):
            row, index = self.focus
            span = row_spans(ROWS[row])[index]
            return (span[0] + span[1]) / 2.0

        def move(self, direction):
            if direction in ("left", "right"):
                self.column = None
            elif self.column is None:
                self.column = self._focus_centre()
            self._move_to(*move_focus(ROWS, self.focus[0], self.focus[1], direction, self.column))

        def _hot(self):
            for row, buttons in enumerate(self.buttons):
                for index, button in enumerate(buttons):
                    context = button.get_style_context()
                    if (row, index) == self.focus:
                        context.add_class("osk-hot")
                    else:
                        context.remove_class("osk-hot")

        def _sync_modifiers(self):
            for row, buttons in enumerate(self.buttons):
                for index, button in enumerate(buttons):
                    kind = ROWS[row][index].kind
                    context = button.get_style_context()
                    on = ((kind == "shift" and self.typing.shifted())
                          or (kind == "caps" and self.typing.caps))
                    context.add_class("osk-on") if on else context.remove_class("osk-on")

        def activate_focused(self):
            self.type_key(ROWS[self.focus[0]][self.focus[1]])

        def type_key(self, item):
            if item.kind in ("char", "space"):
                value = self.typing.press(item)
                if value is not None:
                    self.insert(value)
                self._sync_modifiers()
            elif item.kind == "backspace":
                self.backspace()
            elif item.kind == "enter":
                self.enter()
            elif item.kind == "hide":
                self.window.close_keyboard()
            elif item.kind == "tab":
                self.insert("\t")
            elif item.kind == "shift":
                self.typing.toggle_shift()
                self._sync_modifiers()
            elif item.kind == "caps":
                self.typing.toggle_caps()
                self._sync_modifiers()
            elif item.kind in ("left", "right", "up", "down"):
                self.move_cursor(item.kind)

        # ---- text actions ------------------------------------------------------------------

        def insert(self, text):
            if self.entry is not None:
                # GtkEntry's insert-at-cursor appends at the cursor; a selection must go first so
                # the first key replaces the text selected when the keyboard opened.
                self.entry.delete_selection()
                self.entry.emit("insert-at-cursor", text)

        def backspace(self):
            if self.entry is not None:
                self.entry.emit("backspace")

        def move_cursor(self, direction):
            if self.entry is None:
                return
            if direction in ("left", "right"):
                step = Gtk.MovementStep.LOGICAL_POSITIONS
                count = -1 if direction == "left" else 1
            else:
                step = Gtk.MovementStep.BUFFER_ENDS
                count = -1 if direction == "up" else 1
            self.entry.emit("move-cursor", step, count, False)

        def enter(self):
            entry = self.entry
            self.window.close_keyboard()
            if entry is not None:
                entry.emit("activate")

        # ---- controller --------------------------------------------------------------------

        def handle(self, action):
            """Do ACTION from the pad; True when it changed the keyboard."""
            if not self.opened:
                return False
            if isinstance(action, tuple):
                if action[0] != "hold":
                    return False
                _, name, pressed = action
                if name == "lt":
                    self.typing.set_held_shift(pressed)
                    self._sync_modifiers()
                    return pressed
                if name == "rt":
                    if pressed:
                        self.enter()
                    return pressed
                if name == "lb":
                    if pressed:
                        self.move_cursor("left")
                    return pressed
                if name == "rb":
                    if pressed:
                        self.move_cursor("right")
                    return pressed
                return False
            if action in ("up", "down", "left", "right"):
                self.move(action)
                return True
            if action == "activate":
                self.activate_focused()
                return True
            if action == "cancel":
                self.window.close_keyboard()
                return True
            if action == "x":
                self.backspace()
                return True
            if action == "y":
                self.insert(" ")
                return True
            if action == "l3":
                self.typing.toggle_caps()
                self._sync_modifiers()
                return True
            return False

        # ---- touch -------------------------------------------------------------------------

        def _clicked(self, _button, item):
            if not self.opened:
                return
            self.set_focus(*self._position(item))
            self.type_key(item)

        def _pressed(self, button, _event, item):
            """Backspace and the arrows act at once and repeat while held."""
            self.set_focus(*self._position(item))
            self.type_key(item)
            self._stop_repeat()
            self.repeat_key = item
            _style(button, "osk-down")
            self.repeat_timer = GLib.timeout_add(max(10, int(REPEAT_DELAY * 1000)), self._repeat_start)
            return True

        def _released(self, _button, _event, _item):
            self._stop_repeat()
            return False

        def _repeat_start(self):
            self.repeat_timer = None
            if self.repeat_key is None:
                return False
            self.type_key(self.repeat_key)
            self.repeat_timer = GLib.timeout_add(max(10, int(REPEAT_EVERY * 1000)), self._repeat_tick)
            return False

        def _repeat_tick(self):
            if self.repeat_key is None or not self.opened:
                self.repeat_timer = None
                return False
            self.type_key(self.repeat_key)
            return True

        def _stop_repeat(self):
            if self.repeat_timer is not None:
                GLib.source_remove(self.repeat_timer)
                self.repeat_timer = None
            self.repeat_key = None
            for buttons in self.buttons:
                for button in buttons:
                    button.get_style_context().remove_class("osk-down")
