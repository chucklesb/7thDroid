"""The fling and lazy-list arithmetic in lib/ui_scroll.py (no GTK needed)."""

import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import ui_scroll  # noqa: E402


def travel(fling, frame=1 / 60, limit=20.0):
    """Total distance and time until the fling stops."""
    total, elapsed = 0.0, 0.0
    while not fling.done and elapsed < limit:
        total += fling.step(frame)
        elapsed += frame
    return total, elapsed


class ReleaseVelocityTest(unittest.TestCase):
    def test_dragging_up_scrolls_down(self):
        samples = [(0.00, 0.0), (0.02, -20.0), (0.04, -40.0), (0.06, -60.0)]
        self.assertAlmostEqual(ui_scroll.release_velocity(samples, 0.06), 1000.0)

    def test_dragging_down_scrolls_up(self):
        samples = [(0.00, 0.0), (0.05, 50.0)]
        self.assertAlmostEqual(ui_scroll.release_velocity(samples, 0.05), -1000.0)

    def test_only_the_end_of_the_drag_counts(self):
        # A slow start, then a fast flick in the last 100 ms.
        samples = [(0.0, 0.0), (0.5, -50.0), (0.9, -60.0), (0.95, -110.0), (1.0, -160.0)]
        self.assertAlmostEqual(ui_scroll.release_velocity(samples, 1.0), 1000.0, delta=60.0)

    def test_a_finger_that_rested_has_no_speed(self):
        samples = [(0.00, 0.0), (0.02, -40.0), (0.04, -80.0)]
        self.assertEqual(ui_scroll.release_velocity(samples, 0.04 + ui_scroll.REST_AFTER + 0.01), 0.0)

    def test_too_few_samples(self):
        self.assertEqual(ui_scroll.release_velocity([], 1.0), 0.0)
        self.assertEqual(ui_scroll.release_velocity([(0.0, 0.0)], 0.0), 0.0)
        self.assertEqual(ui_scroll.release_velocity([(0.0, 0.0), (0.001, -5.0)], 0.001), 0.0)


class FlingTest(unittest.TestCase):
    def test_a_slow_release_does_not_fling(self):
        fling = ui_scroll.Fling(ui_scroll.MIN_RELEASE_SPEED - 1)
        self.assertTrue(fling.done)
        self.assertEqual(fling.step(1 / 60), 0.0)

    def test_it_coasts_in_the_flicked_direction_and_stops(self):
        for velocity in (1500.0, -1500.0):
            distance, elapsed = travel(ui_scroll.Fling(velocity))
            self.assertGreater(abs(distance), 200.0)
            self.assertEqual(distance > 0, velocity > 0)
            self.assertLess(elapsed, 3.0)

    def test_the_distance_does_not_depend_on_the_frame_rate(self):
        at_60, _ = travel(ui_scroll.Fling(2000.0), 1 / 60)
        at_30, _ = travel(ui_scroll.Fling(2000.0), 1 / 30)
        at_144, _ = travel(ui_scroll.Fling(2000.0), 1 / 144)
        self.assertAlmostEqual(at_60, at_30, delta=at_60 * 0.05)
        self.assertAlmostEqual(at_60, at_144, delta=at_60 * 0.05)

    def test_a_faster_flick_goes_further(self):
        slow, _ = travel(ui_scroll.Fling(800.0))
        fast, _ = travel(ui_scroll.Fling(2400.0))
        self.assertGreater(fast, slow * 2)

    def test_the_start_speed_is_capped(self):
        wild, _ = travel(ui_scroll.Fling(1e6))
        capped, _ = travel(ui_scroll.Fling(ui_scroll.MAX_SPEED))
        self.assertAlmostEqual(wild, capped, delta=1.0)

    def test_the_total_matches_the_closed_form(self):
        distance, _ = travel(ui_scroll.Fling(2000.0))
        # speed * decay, less what is left when it drops under the stop speed.
        self.assertAlmostEqual(distance, (2000.0 - ui_scroll.STOP_SPEED) * ui_scroll.DECAY, delta=2.0)

    def test_scale_stretches_the_distances(self):
        plain, _ = travel(ui_scroll.Fling(2000.0))
        scaled, _ = travel(ui_scroll.Fling(4000.0, scale=2.0))
        self.assertAlmostEqual(scaled, plain * 2, delta=plain * 0.02)

    def test_no_time_no_movement_and_stop_ends_it(self):
        fling = ui_scroll.Fling(2000.0)
        self.assertEqual(fling.step(0.0), 0.0)
        self.assertFalse(fling.done)
        fling.stop()
        self.assertTrue(fling.done)
        self.assertEqual(fling.step(0.1), 0.0)
        self.assertTrue(math.isfinite(fling.speed))


class WantsMoreTest(unittest.TestCase):
    def test_wants_rows_when_the_end_is_near(self):
        # 600 px page, content 5000 px: the visible bottom at 3400 is 1600 px from the end.
        self.assertTrue(ui_scroll.wants_more(2800, 600, 5000, 40))

    def test_waits_while_the_end_is_far(self):
        self.assertFalse(ui_scroll.wants_more(0, 600, 5000, 40))

    def test_threshold_is_ahead_pages_from_the_end(self):
        # The visible bottom is exactly three pages from the end: far enough, no rows yet.
        self.assertFalse(ui_scroll.wants_more(1400, 600, 3800, 40))
        self.assertTrue(ui_scroll.wants_more(1401, 600, 3800, 40))

    def test_nothing_left_wants_nothing(self):
        self.assertFalse(ui_scroll.wants_more(4400, 600, 5000, 0))

    def test_content_shorter_than_the_page_wants_rows(self):
        self.assertTrue(ui_scroll.wants_more(0, 600, 400, 40))

    def test_unallocated_page_waits(self):
        self.assertFalse(ui_scroll.wants_more(0, 0, 0, 40))

    def test_ahead_can_be_set(self):
        self.assertFalse(ui_scroll.wants_more(0, 600, 1500, 40, ahead=1.0))
        self.assertTrue(ui_scroll.wants_more(0, 600, 1500, 40, ahead=2.0))


class RowsNeededTest(unittest.TestCase):
    def test_the_top_needs_two_pages(self):
        self.assertEqual(ui_scroll.rows_needed(0, 600, 6000, 100), 20)

    def test_never_more_than_were_built(self):
        self.assertEqual(ui_scroll.rows_needed(5400, 600, 6000, 100), 100)

    def test_without_a_layout_all_are_needed(self):
        self.assertEqual(ui_scroll.rows_needed(0, 0, 0, 60), 60)


class StickHoldTest(unittest.TestCase):
    @staticmethod
    def hold(stick, amount, start, end):
        factor, now = None, start
        while now <= end + 1e-9:
            factor = stick.factor(amount, now)
            now += 0.03125
        return factor

    def test_the_speed_is_the_seconds_held_up_to_eight(self):
        for seconds, factor in ((0, 1), (1, 1), (2, 2), (4, 4), (8, 8), (12, 8)):
            self.assertAlmostEqual(self.hold(ui_scroll.StickHold(), -1.0, 0.0, seconds), factor)

    def test_turning_round_easing_off_or_letting_go_starts_over(self):
        for interrupt in (lambda stick: stick.factor(-1.0, 4.03), lambda stick: stick.factor(0.4, 4.03),
                          lambda stick: stick.reset()):
            stick = ui_scroll.StickHold()
            self.assertAlmostEqual(self.hold(stick, 1.0, 0.0, 4.0), 4)
            interrupt(stick)
            self.assertEqual(stick.factor(1.0, 4.06), 1.0)

    def test_a_small_push_never_speeds_up(self):
        self.assertEqual(self.hold(ui_scroll.StickHold(), 0.5, 0.0, 9.0), 1.0)


class BarDragTest(unittest.TestCase):
    def test_the_handle_crosses_the_page(self):
        drag = ui_scroll.BarDrag(0)
        self.assertEqual(drag.move(250, 500, 0, 4000), 2000)
        self.assertEqual(drag.move(500, 500, 0, 4000), 4000)

    def test_past_the_end_the_finger_has_to_come_back_first(self):
        drag = ui_scroll.BarDrag(0)
        self.assertEqual(drag.move(600, 500, 0, 4000), 4000)
        self.assertEqual(drag.move(500, 500, 0, 4000), 4000)
        self.assertEqual(drag.move(250, 500, 0, 4000), 2000)

    def test_a_list_that_grows_does_not_move_the_page(self):
        drag = ui_scroll.BarDrag(0)
        self.assertEqual(drag.move(100, 500, 0, 4000), 800)
        self.assertEqual(drag.move(100, 480, 0, 8000), 800)

    def test_a_page_that_fits_stays(self):
        self.assertEqual(ui_scroll.BarDrag(0).move(50, 0, 0, 0), 0)


if __name__ == "__main__":
    unittest.main()
