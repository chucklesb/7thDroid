"""lib/log_archive.py: the game's and DroidDeck's logs of a launch are kept before the next start overwrites them."""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import log_archive  # noqa: E402
import log_index  # noqa: E402

T = 1_800_000_000


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.state = os.path.join(self.root, "state")
        self.game = os.path.join(self.root, "game")
        self.dd = os.path.join(self.root, "dd")
        for folder in (self.state, self.game, self.dd):
            os.makedirs(folder)

    def write(self, folder, name, text="line\n", when=None):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(text)
        if when is not None:
            os.utime(path, (when, when))
        return path

    def session(self, name, start):
        folder = os.path.join(self.dd, name)
        os.makedirs(folder)
        self.write(folder, "events.jsonl", '{"t":%d}\n' % (start * 1000))
        for file in ("device.txt", "session.log", "graphics-report.txt", "clocks.log"):
            self.write(folder, file, file + "\n")
        self.write(folder, "app.log", "".join("app line %06d\n" % n for n in range(40000)))
        os.makedirs(os.path.join(folder, "steam"))
        self.write(os.path.join(folder, "steam"), "console_log.txt", "big\n")
        return folder

    def launch(self, when, text="game\n"):
        self.write(self.game, "FFNx.log", text, when=when)
        self.write(self.game, "AppLoader.log", "loader\n", when=when - 5)

    def run_archive(self):
        return log_archive.archive(self.state, [self.game], self.dd)


class ArchiveTests(Base):
    def test_game_logs_and_the_small_session_files_are_copied(self):
        self.session("2026-12-15-01-steam", T - 100)
        self.launch(T)
        folder = self.run_archive()
        self.assertEqual(os.path.basename(folder), str(T))
        self.assertEqual(sorted(os.listdir(os.path.join(folder, "game"))), ["AppLoader.log", "FFNx.log"])
        kept = sorted(os.listdir(os.path.join(folder, "droiddeck")))
        self.assertEqual(kept, ["app.log", "device.txt", "events.jsonl", "graphics-report.txt", "session.log"])
        with open(os.path.join(folder, "droiddeck", "app.log")) as f:
            text = f.read()
        self.assertTrue(text.startswith("app line 000000\n"))  # the head is kept
        self.assertTrue(text.endswith("app line 039999\n"))  # and the tail
        self.assertIn("7thDroid left out", text)  # with a note where the middle was
        self.assertLessEqual(len(text), log_archive.APP_LOG_HEAD + log_archive.APP_LOG_TAIL + 200)
        head, _note, rest = text.partition("[... 7thDroid left out")
        tail = rest.split("\n", 1)[1]
        self.assertTrue(head.endswith("\n") and all(l.startswith("app line") for l in head.splitlines()))
        self.assertTrue(tail.startswith("app line") and all(l.startswith("app line") for l in tail.splitlines()))

    def test_a_short_app_log_is_kept_whole(self):
        folder = self.session("2026-12-15-01-steam", T - 100)
        self.write(folder, "app.log", "short\n")
        self.launch(T)
        archived = self.run_archive()
        with open(os.path.join(archived, "droiddeck", "app.log")) as f:
            self.assertEqual(f.read(), "short\n")

    def test_running_again_changes_nothing_until_a_source_changes(self):
        self.launch(T)
        self.assertIsNotNone(self.run_archive())
        self.assertIsNone(self.run_archive())
        self.write(self.game, "FFNx.log", "game\nmore\n", when=T + 30)
        folder = self.run_archive()
        self.assertEqual(os.path.basename(folder), str(T + 30))

    def test_the_same_launch_growing_replaces_its_archive(self):
        self.write(self.game, "FFNx.log", "a\n", when=T)
        first = self.run_archive()
        self.write(self.game, "FFNx.log", "a\nb\n", when=T)  # same second, more text
        second = self.run_archive()
        self.assertEqual(first, second)
        with open(os.path.join(second, "game", "FFNx.log")) as f:
            self.assertEqual(f.read(), "a\nb\n")

    def test_only_the_newest_three_launches_are_kept(self):
        for n in range(5):
            self.launch(T + n * 100)
            self.run_archive()
        kept = sorted(os.listdir(os.path.join(self.state, "game-logs")))
        self.assertEqual(kept, [str(T + 200), str(T + 300), str(T + 400)])

    def test_nothing_is_kept_when_the_game_left_no_logs(self):
        self.assertIsNone(self.run_archive())
        self.assertFalse(os.path.exists(os.path.join(self.state, "game-logs")))

    def test_an_interrupted_copy_is_cleaned_up_on_the_next_run(self):
        os.makedirs(os.path.join(self.state, "game-logs", "5.part"))
        self.launch(T)
        self.run_archive()
        self.assertEqual(os.listdir(os.path.join(self.state, "game-logs")), [str(T)])

    def test_a_long_game_log_keeps_its_end(self):
        old = log_archive.MAX_BYTES
        log_archive.MAX_BYTES = 100
        self.addCleanup(setattr, log_archive, "MAX_BYTES", old)
        self.write(self.game, "FFNx.log", "".join("line %03d\n" % n for n in range(100)), when=T)
        folder = self.run_archive()
        with open(os.path.join(folder, "game", "FFNx.log")) as f:
            text = f.read()
        self.assertTrue(text.startswith("[7thDroid kept the last"))
        self.assertTrue(text.endswith("line 099\n"))

    def test_the_launch_is_found_through_the_launch_info_written_before_it_started(self):
        self.write(self.state, "launch-info.json", json.dumps({"epoch": T - 50}))
        self.launch(T)
        folder = self.run_archive()
        with open(os.path.join(folder, "meta.json")) as f:
            self.assertEqual(json.load(f)["launch_epoch"], T - 50)


class IndexLinkTests(Base):
    def test_each_launch_lists_the_files_kept_for_it(self):
        # Two launches; the second one overwrote the first one's game logs, but the first was archived.
        self.write(self.state, "launch.log.1", when=T + 1010)
        self.write(self.state, "launch-info.json.1", json.dumps({"epoch": T + 940}))
        self.write(self.state, "launch.log", when=T + 2010)
        self.write(self.state, "launch-info.json", json.dumps({"epoch": T + 1940}))
        self.write(self.game, "FFNx.log", "first\n", when=T + 1000)
        log_archive.archive(self.state, [self.game], self.dd)
        self.write(self.game, "FFNx.log", "second\n", when=T + 2000)
        log_archive.archive(self.state, [self.game], self.dd)
        newest, older = log_index.runs(self.state, [self.game], self.dd)

        def ffnx(run):
            return [e for e in run.entries if e.label == "Game · FFNx.log"]

        self.assertEqual(len(ffnx(newest)), 1)
        self.assertEqual(len(ffnx(older)), 1)
        with open(ffnx(older)[0].path) as f:
            self.assertEqual(f.read(), "first\n")
        with open(ffnx(newest)[0].path) as f:
            self.assertEqual(f.read(), "second\n")

    def test_the_bundle_includes_the_archives(self):
        self.launch(T)
        folder = self.run_archive()
        items = dict(log_index.bundle_items(self.state))
        self.assertEqual(items["7thdroid/game-logs/%d" % T], folder)



if __name__ == "__main__":
    unittest.main()
