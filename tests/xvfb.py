"""Whether the window tests may run: only under xvfb-run, so they never open windows on a desktop.

xvfb-run alone is not enough. It provides an X display, but GTK 3 prefers Wayland and connects to
wayland-0 even with WAYLAND_DISPLAY unset, so the X11 backend is forced as well.

Importing GTK is enough to connect to a display, so importing this module sets the backend: X11
under xvfb-run, and one that does not exist otherwise. Import it before anything that imports GTK.
"""

import os
import subprocess
import sys

UNDER_XVFB = os.path.basename(os.path.dirname(os.environ.get("XAUTHORITY", ""))).startswith("xvfb-run.")
# Inherited by the processes the tests start.
os.environ["GDK_BACKEND"] = "x11" if UNDER_XVFB else "none"


def gtk_available():
    if not UNDER_XVFB:
        return False
    probe = subprocess.run([sys.executable, "-c", "import gi; gi.require_version('Gtk', '3.0'); "
                            "from gi.repository import Gtk; raise SystemExit(0 if Gtk.init_check()[0] else 1)"],
                           capture_output=True)
    return probe.returncode == 0
