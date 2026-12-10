"""A mod's preview picture: centred, fitted to the page, and played when it is an animated GIF."""

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk  # noqa: E402

import ui_gtk  # noqa: E402

# Some GIFs ask for no delay at all between frames.
MIN_FRAME_MS = 20


def fit(width, height, max_width, max_height):
    """WIDTH x HEIGHT scaled up or down to the largest size that fits the box, keeping its shape."""
    scale = min(max_width / width, max_height / height)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


class Preview(Gtk.Box):
    """Starts as a "Loading" line; show_data() puts the picture in its place.

    BOUNDS returns the (width, height) the picture may take. Frames are decoded and scaled only
    while the widget is on screen.
    """

    def __init__(self, bounds):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.bounds = bounds
        self.animation = self.frames = self.timer = None
        self.gone = False
        self.image = Gtk.Image()
        self.image.set_halign(Gtk.Align.CENTER)
        self.note = ui_gtk.label("Loading preview…", "muted")
        self.pack_start(self.note, False, False, 0)
        self.connect("map", lambda *_: self._play())
        self.connect("unmap", lambda *_: self._pause())
        self.connect("destroy", lambda *_: self._close())

    def show_data(self, data):
        """Show the downloaded file DATA, or say that it couldn't be shown. Returns False."""
        if self.gone:
            return False
        try:
            loader = GdkPixbuf.PixbufLoader()
            try:
                loader.write(data or b"")
            finally:
                loader.close()
            animation = loader.get_animation()
        except GLib.Error:
            animation = None
        if animation is None:
            self.note.set_text("The preview couldn't be loaded.")
            return False
        self.animation = animation
        self.remove(self.note)
        self.pack_start(self.image, False, False, 0)
        self.image.show()
        if self.get_mapped():
            self._play()
        return False

    def refit(self):
        """Draw again at the current bounds (the window turned)."""
        if self.get_mapped():
            self._play()

    def _draw(self, pixbuf):
        width, height = fit(pixbuf.get_width(), pixbuf.get_height(), *self.bounds())
        self.image.set_from_pixbuf(pixbuf.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR))

    def _play(self):
        self._pause()
        if self.animation is None:
            return
        if self.animation.is_static_image():
            self._draw(self.animation.get_static_image())
            return
        self.frames = self.animation.get_iter(None)
        self._draw(self.frames.get_pixbuf())
        self._wait()

    def _wait(self):
        delay = self.frames.get_delay_time()
        if delay >= 0:  # -1 means the current frame stays
            self.timer = GLib.timeout_add(max(delay, MIN_FRAME_MS), self._next_frame)

    def _next_frame(self):
        self.timer = None
        if self.frames.advance(None):
            self._draw(self.frames.get_pixbuf())
        self._wait()
        return False

    def _pause(self):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def _close(self):
        self.gone = True
        self._pause()
