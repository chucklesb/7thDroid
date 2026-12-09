"""Tests for the mod preview widget (lib/preview_gtk.py).

The window test needs GTK 3 for Python and a display (xvfb-run).

    xvfb-run -a python3 -m unittest tests.test_preview
"""
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")

PROBE = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import preview_gtk
from gi.repository import GLib, Gtk

def gif(frames):
    '''A 2x1 GIF with one solid frame per palette index, 3/100 s each.'''
    data = b"GIF89a\x02\x00\x01\x00\x80\x00\x00\xff\x00\x00\x00\x00\xff"
    data += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    for index in frames:
        # LZW with 2-bit codes: clear, index, clear, index, end
        bits = 0
        for shift, code in enumerate((4, index, 4, index, 5)):
            bits |= code << (shift * 3)
        data += b"\x21\xf9\x04\x00\x03\x00\x00\x00"
        data += b"\x2c\x00\x00\x00\x00\x02\x00\x01\x00\x00\x02\x02" + bits.to_bytes(2, "little") + b"\x00"
    return data + b"\x3b"

def run(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        Gtk.main_iteration_do(False)
        time.sleep(0.005)

def colour(preview):
    return tuple(preview.image.get_pixbuf().get_pixels()[:3])

def size(preview):
    pixbuf = preview.image.get_pixbuf()
    return pixbuf.get_width(), pixbuf.get_height()

window = Gtk.Window()
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
window.add(box)
moving = preview_gtk.Preview(lambda: (200, 80))
still = preview_gtk.Preview(lambda: (60, 300))
broken = preview_gtk.Preview(lambda: (60, 60))
for preview in (moving, still, broken):
    box.add(preview)
window.show_all()
run(0.2)
moving.show_data(gif([0, 1]))
still.show_data(gif([1]))
broken.show_data(b"not a picture")
seen = set()
run(3, lambda: seen.add(colour(moving)) or len(seen) > 1)
print("frames", len(seen))
print("moving", *size(moving))
print("still", *size(still), still.timer)
print("broken", broken.note.get_text())
moving.hide()
print("hidden", moving.timer)
box.remove(moving)
moving.destroy()
print("late", moving.show_data(gif([0])))
"""


def gtk_available():
    probe = subprocess.run([sys.executable, "-c", "import gi; gi.require_version('Gtk', '3.0'); "
                            "from gi.repository import Gtk; raise SystemExit(not Gtk.init_check()[0])"],
                           capture_output=True)
    return probe.returncode == 0


@unittest.skipUnless(gtk_available(), "needs GTK 3 for Python and a display (xvfb-run)")
class PreviewTest(unittest.TestCase):
    def test_pictures_are_fitted_and_animations_play(self):
        run = subprocess.run([sys.executable, "-c", PROBE, LIB], capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [
            "frames 2",
            "moving 160 80",  # 2x1 grown until the height limit
            "still 60 30 None",  # grown until the width limit; no timer for one frame
            "broken The preview couldn't be loaded.",
            "hidden None",
            "late False",
        ])
        self.assertNotIn("CRITICAL", run.stderr)


if __name__ == "__main__":
    unittest.main()
