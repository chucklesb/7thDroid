"""Read and write FINAL FANTASY VII's `ff7input.cfg` control presets.

7thDroid keeps presets under `7thDroid/Resources/Controls`. The file is a fixed block of
32-bit slots; 7th Heaven reads one byte from each slot, so the first byte is the binding and the
next three stay zero. Editing keeps every other byte (unknown slots and padding) untouched.

The slot tables and input values mirror AppUI/Classes/ControlMapper.cs.
"""

import os
import shutil


class ControlError(Exception):
    pass


# The game's actions, in the order the editor lists them.
ACTION_LABELS = {
    "Ok": "Confirm",
    "Cancel": "Cancel",
    "Menu": "Menu",
    "Switch": "Switch",
    "Pageup": "Scroll up",
    "Pagedown": "Scroll down",
    "Camera": "Camera",
    "Target": "Target",
    "Assist": "Assist",
    "Start": "Start",
    "Up": "Up",
    "Down": "Down",
    "Left": "Left",
    "Right": "Right",
}

ACTIONS = tuple(ACTION_LABELS)

KEYBOARD_OFFSETS = {
    "Camera": 0x01,
    "Target": 0x05,
    "Pageup": 0x09,
    "Pagedown": 0x0D,
    "Menu": 0x11,
    "Ok": 0x15,
    "Cancel": 0x19,
    "Switch": 0x1D,
    "Assist": 0x21,
    "Start": 0x2D,
    "Up": 0x31,
    "Right": 0x35,
    "Down": 0x39,
    "Left": 0x3D,
}

GAMEPAD_OFFSETS = {
    "Camera": 0x65,
    "Target": 0x69,
    "Pageup": 0x6D,
    "Pagedown": 0x71,
    "Menu": 0x75,
    "Ok": 0x79,
    "Cancel": 0x7D,
    "Switch": 0x81,
    "Assist": 0x85,
    "Start": 0x91,
    "Up": 0x95,
    "Right": 0x99,
    "Down": 0x9D,
    "Left": 0xA1,
}

MINIMUM_SIZE = max(KEYBOARD_OFFSETS.values()) + 1
MINIMUM_SIZE = max(MINIMUM_SIZE, max(GAMEPAD_OFFSETS.values()) + 1)

# (config value, kind, label, keyboard group)
INPUTS = (
    (1, "keyboard", "ESC", "Navigation"),
    (2, "keyboard", "1", "Numbers"),
    (3, "keyboard", "2", "Numbers"),
    (4, "keyboard", "3", "Numbers"),
    (5, "keyboard", "4", "Numbers"),
    (6, "keyboard", "5", "Numbers"),
    (7, "keyboard", "6", "Numbers"),
    (8, "keyboard", "7", "Numbers"),
    (9, "keyboard", "8", "Numbers"),
    (10, "keyboard", "9", "Numbers"),
    (11, "keyboard", "0", "Numbers"),
    (12, "keyboard", "MINUS", "Symbols"),
    (13, "keyboard", "EQUALS", "Symbols"),
    (14, "keyboard", "BACKSPACE", "Navigation"),
    (15, "keyboard", "TAB", "Navigation"),
    (16, "keyboard", "Q", "Letters"),
    (17, "keyboard", "W", "Letters"),
    (18, "keyboard", "E", "Letters"),
    (19, "keyboard", "R", "Letters"),
    (20, "keyboard", "T", "Letters"),
    (21, "keyboard", "Y", "Letters"),
    (22, "keyboard", "U", "Letters"),
    (23, "keyboard", "I", "Letters"),
    (24, "keyboard", "O", "Letters"),
    (25, "keyboard", "P", "Letters"),
    (26, "keyboard", "LEFTBRACKET", "Symbols"),
    (27, "keyboard", "RIGHTBRACKET", "Symbols"),
    (28, "keyboard", "RETURN", "Navigation"),
    (29, "keyboard", "LEFTCTRL", "Modifiers"),
    (30, "keyboard", "A", "Letters"),
    (31, "keyboard", "S", "Letters"),
    (32, "keyboard", "D", "Letters"),
    (33, "keyboard", "F", "Letters"),
    (34, "keyboard", "G", "Letters"),
    (35, "keyboard", "H", "Letters"),
    (36, "keyboard", "J", "Letters"),
    (37, "keyboard", "K", "Letters"),
    (38, "keyboard", "L", "Letters"),
    (39, "keyboard", "SEMICOLON", "Symbols"),
    (40, "keyboard", "APOSTROPHE", "Symbols"),
    (41, "keyboard", "BACKQUOTE", "Symbols"),
    (42, "keyboard", "LEFTSHIFT", "Modifiers"),
    (43, "keyboard", "BACKSLASH", "Symbols"),
    (44, "keyboard", "Z", "Letters"),
    (45, "keyboard", "X", "Letters"),
    (46, "keyboard", "C", "Letters"),
    (47, "keyboard", "V", "Letters"),
    (48, "keyboard", "B", "Letters"),
    (49, "keyboard", "N", "Letters"),
    (50, "keyboard", "M", "Letters"),
    (51, "keyboard", "COMMA", "Symbols"),
    (52, "keyboard", "PERIOD", "Symbols"),
    (53, "keyboard", "SLASH (FORWARD)", "Symbols"),
    (54, "keyboard", "RIGHTSHIFT", "Modifiers"),
    (55, "keyboard", "NUMPADMULTIPLY", "Numpad"),
    (56, "keyboard", "LEFTALT", "Modifiers"),
    (57, "keyboard", "SPACE", "Navigation"),
    (58, "keyboard", "CAPS", "Navigation"),
    (59, "keyboard", "F1", "Function keys"),
    (60, "keyboard", "F2", "Function keys"),
    (61, "keyboard", "F3", "Function keys"),
    (62, "keyboard", "F4", "Function keys"),
    (63, "keyboard", "F5", "Function keys"),
    (64, "keyboard", "F6", "Function keys"),
    (65, "keyboard", "F7", "Function keys"),
    (66, "keyboard", "F8", "Function keys"),
    (67, "keyboard", "F9", "Function keys"),
    (68, "keyboard", "F10", "Function keys"),
    (69, "keyboard", "NUMLOCK", "Navigation"),
    (70, "keyboard", "SCROLLLOCK", "Navigation"),
    (71, "keyboard", "NUMPAD7", "Numpad"),
    (72, "keyboard", "NUMPAD8", "Numpad"),
    (73, "keyboard", "NUMPAD9", "Numpad"),
    (74, "keyboard", "NUMPADSUBTRACT", "Numpad"),
    (75, "keyboard", "NUMPAD4", "Numpad"),
    (76, "keyboard", "NUMPAD5", "Numpad"),
    (77, "keyboard", "NUMPAD6", "Numpad"),
    (78, "keyboard", "NUMPADADD", "Numpad"),
    (79, "keyboard", "NUMPAD1", "Numpad"),
    (80, "keyboard", "NUMPAD2", "Numpad"),
    (81, "keyboard", "NUMPAD3", "Numpad"),
    (82, "keyboard", "NUMPAD0", "Numpad"),
    (83, "keyboard", "NUMPADDECIMAL", "Numpad"),
    (87, "keyboard", "F11", "Function keys"),
    (88, "keyboard", "F12", "Function keys"),
    (156, "keyboard", "NUMPADENTER", "Numpad"),
    (157, "keyboard", "RIGHTCTRL", "Modifiers"),
    (158, "gamepad", "DPAD UP", "Gamepad"),
    (159, "gamepad", "DPAD DOWN", "Gamepad"),
    (160, "gamepad", "DPAD LEFT", "Gamepad"),
    (161, "gamepad", "DPAD RIGHT", "Gamepad"),
    (181, "keyboard", "NUMPADDIVIDE", "Numpad"),
    (183, "keyboard", "PRTSCN", "Navigation"),
    (184, "keyboard", "RIGHTALT", "Modifiers"),
    (197, "keyboard", "PAUSEBREAK", "Navigation"),
    (199, "keyboard", "HOME", "Navigation"),
    (200, "keyboard", "UP", "Navigation"),
    (201, "keyboard", "PAGEUP", "Navigation"),
    (203, "keyboard", "LEFT", "Navigation"),
    (205, "keyboard", "RIGHT", "Navigation"),
    (207, "keyboard", "END", "Navigation"),
    (208, "keyboard", "DOWN", "Navigation"),
    (209, "keyboard", "PAGEDOWN", "Navigation"),
    (210, "keyboard", "INSERT", "Navigation"),
    (211, "keyboard", "DELETE", "Navigation"),
    (219, "keyboard", "LEFTWINKEY", "Modifiers"),
    (220, "keyboard", "RIGHTWINKEY", "Modifiers"),
    (221, "keyboard", "APPS (CONTEXT MENU)", "Modifiers"),
    (227, "gamepad", "UP", "Gamepad"),
    (228, "gamepad", "DOWN", "Gamepad"),
    (229, "gamepad", "LEFT", "Gamepad"),
    (230, "gamepad", "RIGHT", "Gamepad"),
    (235, "gamepad", "Button 1", "Gamepad"),
    (236, "gamepad", "Button 2", "Gamepad"),
    (237, "gamepad", "Button 3", "Gamepad"),
    (238, "gamepad", "Button 4", "Gamepad"),
    (239, "gamepad", "Button 5", "Gamepad"),
    (240, "gamepad", "Button 6", "Gamepad"),
    (241, "gamepad", "Button 7", "Gamepad"),
    (242, "gamepad", "Button 8", "Gamepad"),
    (243, "gamepad", "Button 9", "Gamepad"),
    (244, "gamepad", "Button 10", "Gamepad"),
    (245, "gamepad", "Button 11", "Gamepad"),
    (246, "gamepad", "Button 12", "Gamepad"),
    (247, "gamepad", "Button 13", "Gamepad"),
    (248, "gamepad", "Button 14", "Gamepad"),
)

INPUT_LABELS = {(kind, value): label for value, kind, label, _group in INPUTS}
KEYBOARD_GROUPS = []
for _value, _kind, _label, _group in INPUTS:
    if _kind == "keyboard" and _group not in KEYBOARD_GROUPS:
        KEYBOARD_GROUPS.append(_group)
KEYBOARD_GROUPS = tuple(KEYBOARD_GROUPS)


# The presets 7th Heaven ships. They are never edited: changing one makes a copy.
BUILT_IN_PRESETS = (
    "1998 KB+PlayStation (Stock).cfg",
    "1998 KB+PlayStation (Swap AB-XO).cfg",
    "[Default] Steam KB+PlayStation (Stock).cfg",
    "[Default-Alt] Steam KB+PlayStation (Swap AB-XO).cfg",
    "unab0mb's Choice+PlayStation (Stock).cfg",
    "unab0mb's Choice+PlayStation (Swap AB-XO).cfg",
)

DEFAULT_PRESET = "[Default] Steam KB+PlayStation (Stock).cfg"

# The gamepad values as an Xbox-style controller names them.
GAMEPAD_NAMES = {
    235: "X", 236: "A", 237: "B", 238: "Y", 239: "LB", 240: "RB", 241: "LT", 242: "RT",
    243: "Back", 244: "Start", 245: "L3", 246: "R3",
    158: "D-pad up", 159: "D-pad down", 160: "D-pad left", 161: "D-pad right",
    227: "Stick up", 228: "Stick down", 229: "Stick left", 230: "Stick right",
}

# evdev button code -> config value
_PAD_BUTTONS = {
    304: 236, 305: 237, 307: 235, 308: 238, 310: 239, 311: 240, 312: 241, 313: 242,
    314: 243, 315: 244, 317: 245, 318: 246, 544: 158, 545: 159, 546: 160, 547: 161,
}

# evdev key code -> DirectInput scan code, where the two differ
_EXTENDED_KEYS = {
    96: 156, 97: 157, 98: 181, 99: 183, 100: 184, 102: 199, 103: 200, 104: 201, 105: 203,
    106: 205, 107: 207, 108: 208, 109: 209, 110: 210, 111: 211, 119: 197, 125: 219,
    126: 220, 127: 221,
}


def key_value(code):
    """The config value for an evdev keyboard code, or None for a key FF7 can't bind."""
    value = _EXTENDED_KEYS.get(code, code if 1 <= code <= 83 or code in (87, 88) else None)
    return value if ("keyboard", value) in INPUT_LABELS else None


def pad_value(event_type, code, value, ranges=None):
    """The config value for a controller event that presses something, or None."""
    if event_type == 1:  # EV_KEY
        return _PAD_BUTTONS.get(code) if value == 1 else None
    if event_type != 3:  # EV_ABS
        return None
    if code in (16, 17):  # the D-pad as a hat
        if not value:
            return None
        if code == 16:
            return 160 if value < 0 else 161
        return 158 if value < 0 else 159
    low, high = (ranges or {}).get(code, (-32767, 32767))
    if code in (2, 5):  # the triggers
        if (value - low) / float(high - low or 1) < 0.7:
            return None
        return 241 if code == 2 else 242
    if code in (0, 1):  # the left stick
        offset = (value - (low + high) / 2.0) / ((high - low) / 2.0 or 1.0)
        if abs(offset) < 0.7:
            return None
        if code == 0:
            return 229 if offset < 0 else 230
        return 227 if offset < 0 else 228
    return None


def describe(value, kind):
    """label(), with a controller's own button names."""
    if kind == "gamepad" and value in GAMEPAD_NAMES:
        return GAMEPAD_NAMES[value]
    return label(value, kind)


def label(value, kind):
    """The input's name, or a readable placeholder for unbound/unknown slots."""
    if not value:
        return "Unbound"
    return INPUT_LABELS.get((kind, value), "Unknown (%d)" % value)


def inputs(kind):
    return [(value, name) for value, entry_kind, name, _group in INPUTS if entry_kind == kind]


def keyboard_inputs(group):
    return [(value, name) for value, kind, name, entry_group in INPUTS
            if kind == "keyboard" and entry_group == group]


def read(path):
    """The keyboard and gamepad binding of every game action in a preset."""
    path = os.fspath(path)
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ControlError("Could not read the controls preset: %s" % e) from e
    if len(data) < MINIMUM_SIZE:
        raise ControlError("The controls preset is too short to contain FF7's bindings.")
    result = {}
    for action in ACTIONS:
        result[action] = {
            "keyboard": data[KEYBOARD_OFFSETS[action]],
            "gamepad": data[GAMEPAD_OFFSETS[action]],
        }
    return result


def write(path, bindings):
    """Write the bindings into an existing preset, keeping every other byte intact."""
    path = os.fspath(path)
    try:
        with open(path, "rb") as f:
            data = bytearray(f.read())
    except OSError as e:
        raise ControlError("Could not read the controls preset: %s" % e) from e
    if len(data) < MINIMUM_SIZE:
        raise ControlError("The controls preset is too short to contain FF7's bindings.")
    for action in ACTIONS:
        entry = bindings.get(action)
        if not isinstance(entry, dict):
            raise ControlError("The binding for %s is missing." % ACTION_LABELS[action])
        for kind, offsets in (("keyboard", KEYBOARD_OFFSETS),
                              ("gamepad", GAMEPAD_OFFSETS)):
            binding = entry.get(kind, 0)
            if not isinstance(binding, int) or not 0 <= binding <= 255:
                raise ControlError("The %s binding for %s is invalid." %
                                   (kind, ACTION_LABELS[action]))
            data[offsets[action]] = binding
    temporary = path + ".7thdroid-controls"
    try:
        shutil.copy2(path, temporary)
        with open(temporary, "r+b") as f:
            f.seek(0)
            f.write(data)
        os.replace(temporary, path)
    except OSError as e:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise ControlError("Could not save the controls preset: %s" % e) from e


def assign(bindings, action, kind, value):
    """Bind VALUE to ACTION, clearing the same input from another action first.

    Returns the actions that lost the input, like 7th Heaven's ControlConfiguration.
    """
    if action not in ACTION_LABELS:
        raise ControlError("Unknown game action: %s" % action)
    if kind not in ("keyboard", "gamepad"):
        raise ControlError("Unknown input device: %s" % kind)
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ControlError("The binding needs a number.")
    if not 0 <= value <= 255:
        raise ControlError("The binding is outside the file's range.")
    cleared = []
    if value:
        for other in ACTIONS:
            if other != action and bindings[other][kind] == value:
                bindings[other][kind] = 0
                cleared.append(other)
    bindings[action][kind] = value
    return cleared
