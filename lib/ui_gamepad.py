"""Controller input for 7thDroid's window.

DroidDeck gives Linux programs its controllers (physical ones and the on-screen pad) as evdev
gamepads under /dev/input ("Xbox 360 Controller (0)", "Generic HID Gamepad 1"), through its
preloaded input library. They are read here with plain os.read and ioctl, without libraries.

Mapper turns raw events into the window's actions; it does no I/O, so it is tested on its own:
  D-pad / left stick -> "up", "down", "left", "right" (repeating while held)
  A                  -> "activate"
  B                  -> "cancel"
  X / Y              -> "x" / "y"                   (the keyboard: Backspace, Space)
  L3 / R3            -> "l3" / "r3"                 (the keyboard: Caps, unused)
  LB / RB            -> "prev_tab" / "next_tab", and ("hold", "lb"/"rb", pressed)
  L2 / R2            -> "prev_tab" / "next_tab", and ("hold", "lt"/"rt", pressed)
  right stick (Y)    -> ("scroll", amount) while held
The hold reports let the on-screen keyboard use LB/RB as cursor keys, L2 as Shift and R2 as Enter;
page navigation ignores them. The other buttons do nothing.
"""

import fcntl
import glob
import os
import struct
import time

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 304, 305, 307, 308
BTN_TL, BTN_TR, BTN_TL2, BTN_TR2 = 310, 311, 312, 313
BTN_THUMBL, BTN_THUMBR = 317, 318
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 544, 545, 546, 547
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ = 0, 1, 2, 3, 4, 5
ABS_HAT0X, ABS_HAT0Y = 16, 17

# struct input_event on 64-bit Linux: timeval (two longs), type, code, value
EVENT = struct.Struct("llHHi")
ABSINFO = struct.Struct("6i")  # value, minimum, maximum, fuzz, flat, resolution

REPEAT_DELAY = 0.35
REPEAT_EVERY = 0.12
STICK_DEADZONE = 0.5
SCROLL_DEADZONE = 0.2
# The buttons that do something in the window. Only these hold input back after a game: others, like
# the guide button, can have their release kept by Steam or DroidDeck and would look held for good.
USED_BUTTONS = frozenset((BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST, BTN_TL, BTN_TR, BTN_TL2, BTN_TR2,
                          BTN_THUMBL, BTN_THUMBR, BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT))
# Events in this long after a device is opened report its current state, not presses.
SETTLE = 0.2


def _ioc(direction, number, size):
    return (direction << 30) | (size << 16) | (ord("E") << 8) | number


def eviocgname(length=256):
    return _ioc(2, 0x06, length)


def eviocgbit(event_type, length):
    return _ioc(2, 0x20 + event_type, length)


def eviocgabs(axis):
    return _ioc(2, 0x40 + axis, ABSINFO.size)


def _held_direction(x, y):
    """The direction a stick or hat points, or None in the middle."""
    if abs(x) < STICK_DEADZONE and abs(y) < STICK_DEADZONE:
        return None
    if abs(y) >= abs(x):
        return "up" if y < 0 else "down"
    return "left" if x < 0 else "right"


class Mapper:
    """Raw evdev events in, window actions out. Axis ranges come from the device (default ±32767)."""

    def __init__(self, ranges=None):
        self.ranges = dict(ranges or {})
        self.axes = {}
        self.dpad_buttons = set()
        self.buttons = set()
        self.trigger_axes = set()
        self.held = None
        self.next_repeat = 0.0

    def _normalized(self, code, value):
        low, high = self.ranges.get(code, (-32767, 32767))
        if code in (ABS_HAT0X, ABS_HAT0Y):
            return float(max(-1, min(1, value)))
        middle = (low + high) / 2.0
        half = (high - low) / 2.0 or 1.0
        return max(-1.0, min(1.0, (value - middle) / half))

    def _direction(self):
        for x_code, y_code in ((ABS_HAT0X, ABS_HAT0Y), (ABS_X, ABS_Y)):
            direction = _held_direction(self.axes.get(x_code, 0.0), self.axes.get(y_code, 0.0))
            if direction:
                return direction
        for button, direction in ((BTN_DPAD_UP, "up"), (BTN_DPAD_DOWN, "down"),
                                  (BTN_DPAD_LEFT, "left"), (BTN_DPAD_RIGHT, "right")):
            if button in self.dpad_buttons:
                return direction
        return None

    def feed(self, event_type, code, value, now):
        """One event; returns the actions it causes right away."""
        actions = []
        if event_type == EV_KEY:
            if code in USED_BUTTONS:
                if value == 1:
                    self.buttons.add(code)
                elif value == 0:
                    self.buttons.discard(code)
            if code in (BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT):
                if value:
                    self.dpad_buttons.add(code)
                else:
                    self.dpad_buttons.discard(code)
            elif value == 1:
                action = {BTN_SOUTH: "activate", BTN_EAST: "cancel",
                          BTN_TL: "prev_tab", BTN_TR: "next_tab",
                          BTN_TL2: "prev_tab", BTN_TR2: "next_tab"}.get(code)
                if action:
                    actions.append(action)
                hold = {BTN_TL: "lb", BTN_TR: "rb", BTN_TL2: "lt",
                        BTN_TR2: "rt"}.get(code)
                if hold:
                    actions.append(("hold", hold, True))
                # DroidDeck's pad names 307 X and 308 Y, as Steam's keyboard shows them; Linux's
                # usual BTN_NORTH/BTN_WEST names are the other way round.
                button = {BTN_NORTH: "x", BTN_WEST: "y",
                          BTN_THUMBL: "l3", BTN_THUMBR: "r3"}.get(code)
                if button:
                    actions.append(button)
            elif value == 0:
                hold = {BTN_TL: "lb", BTN_TR: "rb", BTN_TL2: "lt",
                        BTN_TR2: "rt"}.get(code)
                if hold:
                    actions.append(("hold", hold, False))
        elif event_type == EV_ABS and code in (ABS_Z, ABS_RZ):
            pressed = self._normalized(code, value) >= 0.6
            was = code in self.trigger_axes
            if pressed and not was:
                self.trigger_axes.add(code)
                side = "lt" if code == ABS_Z else "rt"
                actions.append("prev_tab" if code == ABS_Z else "next_tab")
                actions.append(("hold", side, True))
            elif not pressed and was:
                self.trigger_axes.discard(code)
                actions.append(("hold", "lt" if code == ABS_Z else "rt", False))
            return actions
        elif event_type == EV_ABS and code in (ABS_X, ABS_Y, ABS_RX, ABS_RY, ABS_HAT0X, ABS_HAT0Y):
            self.axes[code] = self._normalized(code, value)
        else:
            return actions
        direction = self._direction()
        if direction != self.held:
            self.held = direction
            if direction:
                actions.append(direction)
                self.next_repeat = now + REPEAT_DELAY
        return actions

    def tick(self, now):
        """Actions due from held directions and the right stick; call it every ~30 ms."""
        actions = []
        if self.held and now >= self.next_repeat:
            actions.append(self.held)
            self.next_repeat = now + REPEAT_EVERY
        scroll = self.axes.get(ABS_RY, 0.0)
        if abs(scroll) >= SCROLL_DEADZONE:
            actions.append(("scroll", scroll))
        return actions

    def active(self):
        return bool(self.held) or abs(self.axes.get(ABS_RY, 0.0)) >= SCROLL_DEADZONE

    def neutral(self):
        """True when nothing the window reacts to is pressed or pushed."""
        if self.buttons or self.trigger_axes or self.held:
            return False
        return all(abs(self.axes.get(axis, 0.0)) < SCROLL_DEADZONE for axis in (ABS_RX, ABS_RY))


def _has_bit(bits, number):
    return len(bits) > number // 8 and bits[number // 8] & (1 << (number % 8))


class Pad:
    def __init__(self, path, fd, name, ranges):
        self.path, self.fd, self.name = path, fd, name
        self.mapper = Mapper(ranges)
        self.opened = time.monotonic()
        self.buffer = b""

    def read(self, capture=None):
        """The window actions from whatever the device has sent since the last read.

        With CAPTURE, events go to CAPTURE(type, code, value, ranges) instead and cause no actions.
        """
        try:
            data = os.read(self.fd, EVENT.size * 64)
        except BlockingIOError:
            return []
        if not data:
            raise OSError("the device went away")
        data = self.buffer + data
        whole = len(data) - len(data) % EVENT.size
        self.buffer = data[whole:]
        now = time.monotonic()
        actions = []
        for offset in range(0, whole, EVENT.size):
            _sec, _usec, event_type, code, value = EVENT.unpack_from(data, offset)
            if event_type == EV_SYN:
                continue
            caused = self.mapper.feed(event_type, code, value, now)
            if now - self.opened < SETTLE:
                continue
            if capture is not None:
                capture(event_type, code, value, self.mapper.ranges)
            else:
                actions.extend(caused)
        return actions

    def drain(self):
        """Read everything the device has waiting, for its state only."""
        while True:
            try:
                data = os.read(self.fd, EVENT.size * 64)
            except BlockingIOError:
                return
            if not data:
                raise OSError("the device went away")
            data = self.buffer + data
            whole = len(data) - len(data) % EVENT.size
            self.buffer = data[whole:]
            now = time.monotonic()
            for offset in range(0, whole, EVENT.size):
                _sec, _usec, event_type, code, value = EVENT.unpack_from(data, offset)
                if event_type != EV_SYN:
                    self.mapper.feed(event_type, code, value, now)


def open_pad(path):
    """A Pad for a gamepad device, or None when it isn't one (or can't be opened)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        keys = fcntl.ioctl(fd, eviocgbit(EV_KEY, 96), bytes(96))
        if not _has_bit(keys, BTN_SOUTH):
            os.close(fd)
            return None
        try:
            name = fcntl.ioctl(fd, eviocgname(), bytes(256)).split(b"\0")[0].decode("utf-8", "replace")
        except OSError:
            name = path
        ranges = {}
        for axis in (ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ):
            try:
                info = ABSINFO.unpack(fcntl.ioctl(fd, eviocgabs(axis), bytes(ABSINFO.size)))
                if info[2] > info[1]:
                    ranges[axis] = (info[1], info[2])
            except OSError:
                pass
        return Pad(path, fd, name, ranges)
    except OSError:
        os.close(fd)
        return None


class Pads:
    """Every gamepad DroidDeck offers, found again when one is added."""

    def __init__(self, pattern="/dev/input/event*"):
        self.pattern = pattern
        self.pads = {}
        self.ignored = set()

    def scan(self):
        """Newly found pads."""
        found = []
        for path in sorted(glob.glob(self.pattern)):
            if path in self.pads or path in self.ignored:
                continue
            pad = open_pad(path)
            if pad is None:
                self.ignored.add(path)
            else:
                self.pads[path] = pad
                found.append(pad)
        return found

    def drop(self, pad):
        self.pads.pop(pad.path, None)
        try:
            os.close(pad.fd)
        except OSError:
            pass

    def tick(self, now):
        actions = []
        for pad in self.pads.values():
            actions.extend(pad.mapper.tick(now))
        return actions

    def drain(self):
        for pad in list(self.pads.values()):
            try:
                pad.drain()
            except OSError:
                self.drop(pad)

    def neutral(self):
        return all(pad.mapper.neutral() for pad in self.pads.values())

    def active(self):
        return any(pad.mapper.active() for pad in self.pads.values())
