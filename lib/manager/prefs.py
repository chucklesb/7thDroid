"""7thDroid's own settings, and what they mean for FFNx.toml.

They live in `prefs.json` in 7thDroid's data folder. 7th Heaven's general options stay in its
settings.xml, which only accepts the names it knows. Everything here that is an FFNx setting is
written into FFNx.toml just before each launch, so these values win over what the file held.
"""

import json
import os

from . import paths

FILE_NAME = "prefs.json"

OFF_ON = ((False, "Off"), (True, "On"))

# key -> (default, ((value, label), ...) or None for a switch)
CHOICES = {
    "renderer_backend": (0, ((0, "Auto"), (1, "OpenGL"), (3, "DirectX 11"), (4, "DirectX 12"),
                             (5, "Vulkan"))),
    "display_index": (-1, ((-1, "Primary display"),)),
    "resolution": ("1280x720", tuple((value, label) for value, label in (
        ("auto", "Auto"), ("640x480", "640 × 480"), ("960x720", "960 × 720"),
        ("1280x720", "1280 × 720"), ("1280x960", "1280 × 960"), ("1600x900", "1600 × 900"),
        ("1920x1080", "1920 × 1080"), ("1920x1440", "1920 × 1440"),
        ("2560x1440", "2560 × 1440")))),
    "internal_resolution_scale": (0, ((0, "Auto"), (1, "1×"), (2, "2×"), (4, "4×"), (6, "6×"),
                                      (8, "8×"))),
    "window_mode": ("windowed", (("windowed", "Windowed"), ("fullscreen", "Fullscreen"),
                                 ("borderless", "Borderless"))),
    "aspect_ratio": (0, ((0, "Native (4:3)"), (1, "Stretch to fill"), (2, "Widescreen (16:9)"),
                         (3, "Widescreen (16:10)"))),
    "enable_antialiasing": (0, ((0, "Off"), (2, "2× MSAA"), (4, "4× MSAA"))),
    "ff7_field_autosize_text_box": (0, ((0, "Off"), (1, "Width"), (2, "Width and height"))),
    "speedhack_step": (0.0, ((0.0, "Off"), (0.5, "0.5×"), (1.0, "1×"), (2.0, "2×"))),
    "speedhack_max": (1.0, ((1.0, "Off"), (2.0, "2×"), (4.0, "4×"), (6.0, "6×"), (8.0, "8×"),
                            (10.0, "10×"))),
}

# App-only flags: never written to FFNx.toml.
APP_FLAGS = {
    "setup_later": False,
    "setup_steam_skipped": False,
    "ffnx_debug_logging": False,
    "show_app_version": True,
}

SWITCHES = {
    "warn_mod_code": True,
    "dark_theme": True,
    "enable_analogue_controls": False,
    "enable_auto_run": False,
    "enable_inverted_horizontal_camera_controls": False,
    "enable_inverted_vertical_camera_controls": False,
    "show_fps": False,
    "enable_uncrop": True,
    "enable_anisotropic": True,
    "enable_vsync": False,
    "enable_lighting": False,
    "enable_ntscj_gamut_mode": False,
    "show_stats": False,
    "show_version": False,
    "show_renderer_backend": False,
}

# Switches that are written to FFNx.toml under their own name.
FFNX_SWITCHES = tuple(key for key in SWITCHES if key not in ("warn_mod_code", "dark_theme"))
# Choices that are written to FFNx.toml under their own name.
FFNX_CHOICES = ("renderer_backend", "display_index", "internal_resolution_scale", "aspect_ratio",
                "enable_antialiasing", "ff7_field_autosize_text_box")

# The step and limit FFNx ships with, used when only one of the two is switched on.
SPEEDHACK_STEP, SPEEDHACK_MAX = 0.5, 8.0


def default_path():
    return os.path.join(paths.data_dir(), FILE_NAME)


class Prefs:
    def __init__(self, path=None):
        self.path = os.fspath(path or default_path())
        self.values = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
            if isinstance(stored, dict):
                self.values = stored
        except (OSError, ValueError):
            pass

    def default(self, key):
        if key in CHOICES:
            return CHOICES[key][0]
        if key in SWITCHES:
            return SWITCHES[key]
        return APP_FLAGS[key]

    def get(self, key):
        value = self.values.get(key, self.default(key))
        if key in APP_FLAGS:
            return value if isinstance(value, bool) else APP_FLAGS[key]
        if key in SWITCHES:
            return value if isinstance(value, bool) else SWITCHES[key]
        if key == "display_index":
            return value if isinstance(value, int) and value >= -1 else -1
        allowed = [entry for entry, _label in CHOICES[key][1]]
        return value if value in allowed else CHOICES[key][0]

    def set(self, key, value):
        """Store one setting. The speed hack's step and limit switch on and off together."""
        self.default(key)  # an unknown key is a programming error
        self.values[key] = value
        if key == "speedhack_step":
            if not value:
                self.values["speedhack_max"] = 1.0
            elif self.get("speedhack_max") <= 1.0:
                self.values["speedhack_max"] = SPEEDHACK_MAX
        elif key == "speedhack_max":
            if value <= 1.0:
                self.values["speedhack_step"] = 0.0
            elif not self.get("speedhack_step"):
                self.values["speedhack_step"] = SPEEDHACK_STEP
        self.save()

    def label(self, key):
        value = self.get(key)
        if key == "display_index":
            return "Primary display" if value < 0 else "Display %d" % (value + 1)
        return dict(CHOICES[key][1]).get(value, str(value))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        part = self.path + ".part"
        with open(part, "w", encoding="utf-8") as f:
            json.dump(self.values, f, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(part, self.path)

    def ffnx_values(self):
        """FFNx.toml key -> value for every setting FFNx reads."""
        values = {key: self.get(key) for key in FFNX_CHOICES}
        for key in FFNX_SWITCHES:
            values[key] = "true" if self.get(key) else "false"
        size = self.get("resolution")
        width, height = (0, 0) if size == "auto" else (int(part) for part in size.split("x"))
        values["window_size_x"], values["window_size_y"] = width, height
        mode = self.get("window_mode")
        values["fullscreen"] = "true" if mode == "fullscreen" else "false"
        values["borderless"] = "true" if mode == "borderless" else "false"
        step, limit = self.get("speedhack_step"), self.get("speedhack_max")
        if not step or limit <= 1.0:
            step, limit = SPEEDHACK_STEP, 1.0  # a limit of 1× leaves the speed hack nothing to do
        values["speedhack_step"], values["speedhack_max"] = step, limit
        debug = self.get("ffnx_debug_logging")
        values["more_debug"] = "true" if debug else "false"
        values["renderer_debug"] = "true" if debug else "false"
        return values
