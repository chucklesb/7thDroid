"""lib/log_index.py: which logs exist and which run each belongs to."""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import log_index  # noqa: E402


class Base(unittest.TestCase):
    T = 1_800_000_000  # a plausible clock; DroidDeck's event times are epoch milliseconds

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.state = self.make("state")
        self.game = self.make("game")
        self.dd = self.make("droiddeck")
        self.addCleanup(shutil.rmtree, self.root, True)

    def make(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def write(self, folder, name, text="line\n", when=None):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(text)
        if when is not None:
            os.utime(path, (when, when))
        return path

    def session(self, name, start_ms, files=("session.log",)):
        folder = self.make("droiddeck", name)
        self.write(folder, "events.jsonl", '{"t":%d,"event":"session.created"}\n' % start_ms)
        for file in files:
            self.write(folder, file)
        return folder


class LogIndexTests(Base):
    def test_runs_are_newest_first_and_empty_logs_are_left_out(self):
        self.write(self.state, "install.log", when=self.T + 1000)
        self.write(self.state, "install.log.1", when=self.T + 500)
        self.write(self.state, "launch.log", when=self.T + 2000)
        self.write(self.state, "save-logs.log", text="", when=self.T + 3000)
        runs = log_index.runs(self.state)
        self.assertEqual([(r.kind, r.when - self.T) for r in runs],
                         [("Launch", 2000), ("Install or update", 1000),
                          ("Install or update", 500)])

    def test_every_task_has_a_log_of_its_own(self):
        names = ("install", "install-ffnx", "uninstall", "backup", "restore", "steam-shortcut", "save-logs", "launch")
        for number, name in enumerate(names):
            self.write(self.state, name + ".log", when=self.T + 100 * number)
        self.assertEqual([r.kind for r in log_index.runs(self.state)],
                         ["Launch", "Save logs", "Steam shortcut", "Restore", "Backup", "Uninstall",
                          "FFNx install", "Install or update"])

    def test_only_the_newest_launch_owns_the_game_and_session_logs(self):
        self.write(self.state, "launch.log", when=self.T + 2000)
        self.write(self.state, "launch.log.1", when=self.T + 1000)
        self.write(self.game, "FFNx.log")
        self.write(self.game, "AppLoader.log")
        self.write(self.game, "log.txt", text="")  # empty: left out
        self.session("2026-12-15-08-desktop", (self.T + 1500) * 1000, ("session.log", "device.txt"))
        runs = log_index.runs(self.state, [self.game], self.dd)
        newest, older = runs
        self.assertEqual([e.label for e in newest.entries],
                         ["Launch log", "Game · FFNx.log", "Game · AppLoader.log",
                          "DroidDeck · device.txt", "DroidDeck · events.jsonl",
                          "DroidDeck · session.log"])
        self.assertEqual([e.label for e in older.entries], ["Launch log"])

    def test_the_session_is_the_newest_that_began_before_the_launch_ended(self):
        self.write(self.state, "launch.log", when=self.T + 2000)
        self.session("2026-12-14-01-desktop", (self.T + 100) * 1000)
        self.session("2026-12-15-02-steam", (self.T + 1900) * 1000)
        self.session("2026-12-15-03-desktop", (self.T + 2500) * 1000)
        files = log_index.session_entries(self.dd, self.T + 2000)
        self.assertTrue(all("2026-12-15-02-steam" in e.path for e in files))
        self.assertEqual(log_index.session_entries(self.dd, self.T + 50), [])

    def test_binary_files_in_a_session_are_skipped(self):
        folder = self.session("2026-12-15-02-steam", (self.T + 1000) * 1000)
        with open(os.path.join(folder, "dump.bin"), "wb") as f:
            f.write(b"ab\0cd")
        names = [os.path.basename(e.path) for e in log_index.session_entries(self.dd, self.T + 2000)]
        self.write(folder, ".complete", "x")
        names = [os.path.basename(e.path) for e in log_index.session_entries(self.dd, self.T + 2000)]
        self.assertNotIn(".complete", names)
        self.assertNotIn("dump.bin", names)
        self.assertIn("session.log", names)

    def test_launch_details_are_for_tools_not_the_viewer_but_are_bundled(self):
        self.write(self.state, "launch.log", when=self.T + 2000)
        self.write(self.state, "launch.log.1", when=self.T + 1000)
        self.write(self.state, "launch-info.json", text="{}", when=self.T + 2000)
        self.write(self.state, "launch-info.json.1", text="{}", when=self.T + 1000)
        newest, older = log_index.runs(self.state)
        self.assertEqual([e.label for e in newest.entries], ["Launch log"])
        self.assertEqual([e.label for e in older.entries], ["Launch log"])
        names = [n for n, _ in log_index.bundle_items(self.state)]
        self.assertIn("7thdroid/launch-info.json", names)
        self.assertIn("7thdroid/launch-info.json.1", names)

    def test_the_7thdroid_log_goes_with_the_newest_run(self):
        self.write(self.state, "install.log", when=self.T + 1000)
        self.write(self.state, "launch.log", when=self.T + 2000)
        self.write(self.state, "7thdroid.log")
        runs = log_index.runs(self.state)
        self.assertEqual([e.label for e in runs[0].entries], ["Launch log", "7thDroid log"])
        self.assertEqual([e.label for e in runs[1].entries], ["Install or update log"])

    def test_nothing_is_listed_when_there_are_no_logs(self):
        self.assertEqual(log_index.runs(self.state, [self.game], self.dd), [])
        self.assertEqual(log_index.runs(os.path.join(self.root, "missing")), [])

    def test_bundle_items_name_every_kept_log(self):
        for name in ("install.log", "install.log.2", "launch.log", "launch.log.1", "launch.log.2",
                     "save-logs.log", "7thdroid.log"):
            self.write(self.state, name)
        self.write(self.game, "FFNx.log")
        self.write(self.game, "AppLoader.log")
        items = dict(log_index.bundle_items(self.state, [self.game]))
        self.assertEqual(sorted(items), [
            "7thdroid/7thdroid.log", "7thdroid/install.log", "7thdroid/install.log.2",
            "7thdroid/launch.log", "7thdroid/launch.log.1", "7thdroid/launch.log.2",
            "7thdroid/save-logs.log", "game/AppLoader.log", "game/FFNx.log"])
        self.assertEqual(items["game/FFNx.log"], os.path.join(self.game, "FFNx.log"))

    def test_title_names_the_time_and_the_kind(self):
        run = log_index.Run("Launch", 0, [])
        self.assertTrue(run.title().endswith(" · Launch"))

    def test_droiddeck_log_dir_prefers_the_override_then_the_debug_folder(self):
        self.assertEqual(log_index.droiddeck_log_dir({"DROIDDECK_LOG_DIR": "/x"}), "/x")
        debug = os.path.join(self.dd, "debug")
        self.assertEqual(log_index.droiddeck_log_dir({"BL_DEBUG_DIR": debug}), self.dd)
        self.assertEqual(log_index.droiddeck_log_dir({}), log_index.DEFAULT_DROIDDECK_LOGS)

    def test_droiddeck_log_dir_finds_another_package_by_its_launch_folder(self):
        files = self.make("dev", "files")
        logs = self.make("dev", "files", "logs")
        launch = os.path.join(files, "session")
        self.assertEqual(log_index.droiddeck_log_dir({"BL_LAUNCH_DIR": launch}), logs)
        self.assertEqual(log_index.droiddeck_log_dir({"BL_LAUNCH_DIR": launch + "/"}), logs)
        # the debug folder still wins, and a package without a logs folder falls back to the default
        debug = os.path.join(self.dd, "debug")
        self.assertEqual(log_index.droiddeck_log_dir({"BL_DEBUG_DIR": debug, "BL_LAUNCH_DIR": launch}), self.dd)
        none = os.path.join(self.root, "none", "files", "session")
        self.assertEqual(log_index.droiddeck_log_dir({"BL_LAUNCH_DIR": none}), log_index.DEFAULT_DROIDDECK_LOGS)


class ClearLogsTests(Base):
    """Clear logs removes 7thDroid's own logs and nothing else."""

    def fill(self):
        for name in ("install.log", "install.log.1", "install.log.2", "launch.log", "backup.log",
                     "launch-info.json", "launch-info.json.1"):
            self.write(self.state, name, text="x" * 100)
        self.write(self.state, "7thdroid.log", text="y" * 50)
        for key in ("111", "222"):
            self.make("state", "game-logs", key, "game")
            self.write(os.path.join(self.state, "game-logs", key, "game"), "FFNx.log", text="g" * 10)
            self.write(os.path.join(self.state, "game-logs", key), "meta.json", text="{}")
        # what must survive
        self.write(self.game, "FFNx.log")
        self.write(self.game, "AppLoader.log")
        self.write(self.game, "log.txt")
        self.make("droiddeck", "2026-12-15-01-bash")
        self.write(os.path.join(self.dd, "2026-12-15-01-bash"), "session.log")
        self.make("documents")
        bundle = self.write(os.path.join(self.root, "documents"), "7thDroid-logs-1.zip")
        self.write(self.state, "install.env.keep", text="not a log")
        return bundle

    def test_the_plan_lists_each_kind_with_its_size(self):
        self.fill()
        groups = {g.label: g for g in log_index.clear_plan(self.state)}
        self.assertEqual(list(groups), ["Task logs", "Launch details", "Game and DroidDeck logs kept for earlier launches",
                                        "7thDroid log"])
        self.assertEqual(len(groups["Task logs"].paths), 5)
        self.assertEqual(groups["Task logs"].size, 500)
        self.assertEqual(len(groups["Launch details"].paths), 2)
        self.assertEqual(len(groups["Game and DroidDeck logs kept for earlier launches"].paths), 2)
        self.assertEqual(groups["Game and DroidDeck logs kept for earlier launches"].size, 2 * (10 + 2))
        self.assertEqual(groups["7thDroid log"].size, 50)

    def test_clearing_removes_only_what_7thdroid_versions(self):
        bundle = self.fill()
        cleared, freed, errors = log_index.clear(self.state)
        self.assertEqual(errors, [])
        self.assertEqual(cleared, 5 + 2 + 2 + 1)
        self.assertEqual(freed, 500 + 200 + 24 + 50)
        left = sorted(os.listdir(self.state))
        self.assertEqual(left, ["7thdroid.log", "install.env.keep"])  # the live log is emptied, not removed
        self.assertEqual(os.path.getsize(os.path.join(self.state, "7thdroid.log")), 0)
        for name in ("FFNx.log", "AppLoader.log", "log.txt"):
            self.assertTrue(os.path.exists(os.path.join(self.game, name)), name)
        self.assertTrue(os.path.exists(os.path.join(self.dd, "2026-12-15-01-bash", "session.log")))
        self.assertTrue(os.path.exists(bundle))

    def test_nothing_is_listed_or_removed_when_there_is_nothing(self):
        self.assertEqual(log_index.clear_plan(self.state), [])
        self.assertEqual(log_index.clear(self.state), (0, 0, []))
        self.write(self.state, "7thdroid.log", text="")  # an emptied live log is not something to clear
        self.assertEqual(log_index.clear_plan(self.state), [])

    def test_clearing_twice_is_harmless_and_the_index_shows_no_runs_afterwards(self):
        self.fill()
        log_index.clear(self.state)
        self.assertEqual(log_index.clear(self.state), (0, 0, []))
        self.assertEqual(log_index.runs(self.state, [self.game]), [])

    def test_a_link_is_removed_but_never_followed(self):
        outside = self.write(self.root, "precious.txt", text="keep me")
        self.make("state", "game-logs")
        os.symlink(self.root, os.path.join(self.state, "game-logs", "333"))
        os.symlink(outside, os.path.join(self.state, "backup.log"))
        log_index.clear(self.state)
        self.assertTrue(os.path.exists(outside))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "state")))
        self.assertFalse(os.path.lexists(os.path.join(self.state, "game-logs", "333")))


if __name__ == "__main__":
    unittest.main()
