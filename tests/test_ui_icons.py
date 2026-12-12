import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

import ui_icons  # noqa: E402

WHITE = (255, 255, 255, 255)


def alphas(kind, size=32, colour=WHITE):
    data = ui_icons.render(kind, size, colour)
    return [[data[(y * size + x) * 4 + 3] for x in range(size)] for y in range(size)]


def ink(kind, size=32):
    return sum(1 for row in alphas(kind, size) for a in row if a)


class IconTest(unittest.TestCase):
    def test_every_kind_fills_its_square_with_some_ink(self):
        for kind in ui_icons.KINDS:
            data = ui_icons.render(kind, 24, WHITE)
            self.assertEqual(len(data), 24 * 24 * 4, kind)
            self.assertGreater(ink(kind, 24), 20, kind)
            self.assertLess(ink(kind, 24), 24 * 24 * 0.7, kind)

    def test_the_colour_is_the_one_asked_for(self):
        data = ui_icons.render("funnel", 24, (26, 159, 255, 255))
        solid = [data[i:i + 4] for i in range(0, len(data), 4) if data[i + 3] == 255]
        self.assertTrue(solid)
        self.assertTrue(all(pixel == bytes((26, 159, 255, 255)) for pixel in solid))

    def test_edges_are_smoothed(self):
        values = {a for row in alphas("clear", 32) for a in row}
        self.assertGreater(len(values), 3)

    def test_the_two_sort_directions_point_their_arrows_opposite_ways(self):
        up, down = alphas("sort-asc"), alphas("sort-desc")
        self.assertNotEqual(up, down)
        # The arrow's head is its widest part: in the top half for up, the bottom half for down.
        def widest(grid):
            widths = [sum(1 for a in row[18:] if a) for row in grid]
            return widths.index(max(widths))
        self.assertLess(widest(up), 16)
        self.assertGreaterEqual(widest(down), 16)

    def test_the_clear_cross_leaves_room_to_tap_around_it(self):
        grid = alphas("clear", 48)
        rows = [y for y, row in enumerate(grid) if any(row)]
        cols = [x for x in range(48) if any(row[x] for row in grid)]
        self.assertGreaterEqual(min(rows), 8)
        self.assertLessEqual(max(rows), 40)
        self.assertGreaterEqual(min(cols), 8)
        self.assertLessEqual(max(cols), 40)
        self.assertGreaterEqual(max(rows) - min(rows), 24)


if __name__ == "__main__":
    unittest.main()
