"""The on-screen keyboard's layout and text rules, without GTK.

    python3 -m unittest tests.test_osk
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
sys.path.insert(0, HERE)

import xvfb  # noqa: E402,F401  (ui_keyboard imports GTK when it can; this keeps that off the desktop)
import ui_keyboard as osk  # noqa: E402


class LayoutTest(unittest.TestCase):
    def test_every_row_is_thirty_units_wide(self):
        for number, row in enumerate(osk.ROWS, 1):
            self.assertEqual(sum(key.width for key in row), osk.ROW_WIDTH, "row %d" % number)
        self.assertEqual(len(osk.ROWS), 5)
        labels = [key.label for row in osk.ROWS for key in row]
        for label in ("Tab", "Caps", "Enter", "Hide", "Space"):
            self.assertIn(label, labels)
        self.assertIn("backspace", [key.name for row in osk.ROWS for key in row])

    def test_the_keyboard_opens_on_g(self):
        row, index = osk.by_name(osk.DEFAULT_FOCUS)
        self.assertEqual(osk.ROWS[row][index].label, "g")
        self.assertEqual((row, index), osk.by_name("g"))

    def test_left_and_right_stop_at_the_row_ends(self):
        self.assertEqual(osk.move_focus(osk.ROWS, 0, 0, "left"), (0, 0))
        self.assertEqual(osk.move_focus(osk.ROWS, 0, len(osk.ROWS[0]) - 1, "right"),
                         (0, len(osk.ROWS[0]) - 1))
        self.assertEqual(osk.move_focus(osk.ROWS, 0, 0, "right"), (0, 1))
        self.assertEqual(osk.move_focus(osk.ROWS, 4, 1, "left"), (4, 0))

    def test_up_and_down_cross_rows_and_keep_a_column(self):
        g = osk.by_name("g")
        anchor = sum(key.width for key in osk.ROWS[g[0]][:g[1]]) + osk.ROWS[g[0]][g[1]].width / 2.0
        down = osk.move_focus(osk.ROWS, g[0], g[1], "down", anchor)
        self.assertEqual(osk.ROWS[down[0]][down[1]].name, "b")
        # The same anchor comes back to g on the next row up.
        self.assertEqual(osk.move_focus(osk.ROWS, down[0], down[1], "up", anchor), g)
        # The last row is the end: Down stays put.
        self.assertEqual(osk.move_focus(osk.ROWS, 4, 0, "down"), (4, 0))
        # From the number row, Up stays on it.
        self.assertEqual(osk.move_focus(osk.ROWS, 0, 3, "up"), (0, 3))

    def test_a_wide_key_finds_the_key_over_its_centre(self):
        # Space is 18 units wide between Hide and the arrows; Up from its centre reaches the
        # row above's middle.
        row, index = osk.by_name("space")
        start, end = osk.row_spans(osk.ROWS[row])[index]
        anchor = (start + end) / 2.0
        target = osk.move_focus(osk.ROWS, row, index, "up", anchor)
        self.assertEqual(osk.ROWS[target[0]][target[1]].name, "b")
        # And back down stays on the space bar.
        self.assertEqual(osk.move_focus(osk.ROWS, target[0], target[1], "down", anchor), (row, index))


class TypingTest(unittest.TestCase):
    def test_letters_follow_shift_and_caps(self):
        typing = osk.Typing()
        a = osk.key("a")
        self.assertEqual(typing.press(a), "a")
        typing.toggle_shift()
        self.assertEqual(typing.press(a), "A")
        self.assertEqual(typing.press(a), "a", "Shift is one character")
        typing.toggle_caps()
        self.assertEqual(typing.press(a), "A")
        self.assertEqual(typing.press(a), "A", "Caps stays on")
        typing.set_held_shift(True)
        self.assertEqual(typing.press(a), "A")
        typing.set_held_shift(False)
        self.assertEqual(typing.press(a), "A")

    def test_number_and_punctuation_keys_have_shifted_symbols(self):
        typing = osk.Typing()
        one = osk.key("1")
        comma = osk.key(",")
        self.assertEqual(typing.press(one), "1")
        typing.toggle_shift()
        self.assertEqual(typing.press(one), "!")
        typing.toggle_caps()
        self.assertEqual(typing.press(one), "1", "Caps does not shift symbols")
        typing.toggle_shift()
        self.assertEqual(typing.press(comma), "<")
        self.assertEqual(typing.press(comma), ",")

    def test_space_is_a_character_and_function_keys_are_not(self):
        typing = osk.Typing()
        self.assertEqual(typing.press(osk.key("space")), " ")
        self.assertIsNone(typing.press(osk.key("enter")))
        self.assertIsNone(typing.press(osk.key("backspace")))
        self.assertIsNone(typing.press(osk.key("hide")))
        typing.toggle_shift()
        typing.press(osk.key("space"))
        self.assertFalse(typing.shift, "the space typed the shifted character")


class TextTest(unittest.TestCase):
    def test_typing_replaces_a_selection(self):
        text = osk.Text("Profile 1")
        text.select_all()
        text.insert("a")
        self.assertEqual((text.value, text.cursor), ("a", 1))

    def test_typing_inserts_at_the_cursor(self):
        text = osk.Text("ac")
        text.move("left")
        text.insert("b")
        self.assertEqual((text.value, text.cursor), ("abc", 2))

    def test_backspace_deletes_the_selection_or_one_character(self):
        text = osk.Text("abc")
        text.select_all()
        text.backspace()
        self.assertEqual((text.value, text.cursor), ("", 0))
        text = osk.Text("abc")
        text.backspace()
        self.assertEqual((text.value, text.cursor), ("ab", 2))
        text = osk.Text("abc")
        text.move("left")
        text.move("end")
        text.backspace()
        self.assertEqual(text.value, "ab")

    def test_arrows_move_or_clear_the_selection(self):
        text = osk.Text("abc")
        text.move("left")
        self.assertEqual(text.cursor, 2)
        text.move("start")
        self.assertEqual(text.cursor, 0)
        text.move("left")
        self.assertEqual(text.cursor, 0)
        text.select_all()
        text.move("right")
        self.assertEqual(text.cursor, 3)


if __name__ == "__main__":
    unittest.main()
