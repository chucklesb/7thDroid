"""The arithmetic of scrolling a page, kept apart from GTK so it can be tested without a display.

A drag that ends while the finger is still moving hands its release speed to a Fling, which then
says how far the page travels in each frame until it has slowed to a stop (lib/ui_gtk.py).
Distances are in pixels at 720p; the caller passes a scale for other window sizes.
wants_more() says when a list that loads as it is read should add its next rows.
"""

import math

# Only the last part of a drag says how fast the finger left: earlier movement is a different gesture.
SAMPLE_WINDOW = 0.1
# A finger that rested this long before lifting has stopped, whatever it did earlier.
REST_AFTER = 0.08
# The speed (px/s) below which a release is a plain lift, not a flick.
MIN_RELEASE_SPEED = 150.0
# Slower than this (px/s) and the page counts as stopped.
STOP_SPEED = 25.0
# Cap on the starting speed, so one wild sample can't throw the page the length of the catalog.
MAX_SPEED = 6000.0
# Seconds for the speed to fall to 1/e of itself: a flick travels about DECAY times its release speed.
DECAY = 0.35
# A list that loads as it is read keeps this many page heights of rows below the visible part: a fast
# flick covers a page in about a tenth of a second, so the rows have to be there before it arrives.
LAZY_AHEAD = 3.0


def wants_more(value, page, upper, remaining, ahead=LAZY_AHEAD):
    """Whether a lazy list should add rows now.

    VALUE, PAGE and UPPER are the scroll adjustment's value, page size and upper bound; REMAINING is
    how many rows are not built yet. An unallocated page (PAGE of 0) waits for its layout.
    """
    return remaining > 0 and page > 0 and upper - (value + page) < ahead * page


def release_velocity(samples, released):
    """Scroll speed in px/s (positive = further down the page) when the finger lifted at RELEASED.

    SAMPLES are (time, offset) pairs of the finger's drag offset, oldest first; the page moved by
    minus that offset. Zero when there is too little to go on or the finger had come to rest.
    """
    if len(samples) < 2 or released - samples[-1][0] > REST_AFTER:
        return 0.0
    end_time, end_offset = samples[-1]
    start_time, start_offset = end_time, end_offset
    for time_, offset in reversed(samples):
        if end_time - time_ > SAMPLE_WINDOW:
            break
        start_time, start_offset = time_, offset
    if end_time - start_time < 0.01:
        return 0.0
    return -(end_offset - start_offset) / (end_time - start_time)


class Fling:
    """A page coasting to a stop after a flick; step() it once per frame."""

    def __init__(self, velocity, scale=1.0):
        self.scale = scale
        speed = min(abs(velocity) / scale, MAX_SPEED)
        self.done = speed < MIN_RELEASE_SPEED
        self.speed = 0.0 if self.done else math.copysign(speed * scale, velocity)

    def step(self, dt):
        """How far to move this frame, DT seconds after the last (negative = up the page)."""
        if self.done or dt <= 0:
            return 0.0
        fall = math.exp(-dt / DECAY)
        distance = self.speed * DECAY * (1.0 - fall)
        self.speed *= fall
        if abs(self.speed) < STOP_SPEED * self.scale:
            self.done = True
        return distance

    def stop(self):
        self.done = True
