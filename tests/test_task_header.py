"""lib/task_header.py: the common start of every task's log, and the shared lines of the bundle's info.txt."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
sys.path.insert(0, HERE)

import task_header  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "droiddeck-session")
NOW = 1_800_000_000


class HeaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        # a DroidDeck log folder with one session of the tile kind
        self.logs = os.path.join(self.tmp, "logs")
        session = os.path.join(self.logs, "2026-12-15-01-bash")
        os.makedirs(session)
        for name in ("device.txt", "session.log", "graphics-report.txt"):
            shutil.copy(os.path.join(FIXTURES, "tile", name), session)
        with open(os.path.join(session, "events.jsonl"), "w") as f:
            f.write('{"t":%d000,"event":"session.created"}\n' % (NOW - 100))
        self.env = {"SEVENTHDROID_LOGS_DROIDDECK": "", "DROIDDECK_LOG_DIR": self.logs}
        patch = mock.patch.object(task_header.launch_info.log_index, "droiddeck_log_dir", return_value=self.logs)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_shared_facts_say_what_ran_where(self):
        facts = dict(task_header.shared_facts({}, NOW))
        self.assertTrue(facts["7thDroid"].startswith("v"))
        self.assertIn("Linux", facts["System"])
        self.assertEqual(facts["DroidDeck"], "0.8.0085 (22), a program under gamescope")
        self.assertEqual(facts["Started from"], "app tile or program")
        self.assertIn("1280x720", facts["Session"])

    def test_without_a_session_folder_the_facts_still_come(self):
        with mock.patch.object(task_header.launch_info.log_index, "droiddeck_log_dir", return_value=os.path.join(self.tmp, "none")):
            facts = dict(task_header.shared_facts({"SteamGameId": "1"}, NOW))
        self.assertIn("no session log folder", facts["DroidDeck"])
        self.assertEqual(facts["Started from"], "Steam")

    def test_the_header_names_the_task_and_a_dry_run(self):
        lines = task_header.header_lines("install-ffnx", True, {}, NOW)
        self.assertTrue(lines[0].startswith("Task details ("))
        self.assertIn("  Task:          FFNx install (dry run)", lines)
        self.assertTrue(any(l.startswith("  DroidDeck:") for l in lines))

    def test_install_tasks_name_the_earlier_install_and_others_do_not(self):
        data = os.path.join(self.home, "data")
        os.makedirs(data)
        with open(os.path.join(data, "install.env"), "w") as f:
            f.write("FF7_VERSION=Steam\nSOURCE_KIND=steam\nAPPID=39140\nCOMPATDATA=/x/compatdata/2843694199\n")
        with mock.patch("manager.paths.data_dir", return_value=data):
            install = task_header.header_lines("install", False, {}, NOW)
            logs = task_header.header_lines("save-logs", False, {}, NOW)
        earlier = [l for l in install if "Install:" in l]
        self.assertEqual(len(earlier), 1)
        self.assertIn("39140", earlier[0])
        self.assertIn("prefix 2843694199", earlier[0])
        self.assertFalse(any("Install:" in l for l in logs))

    def test_a_first_install_says_none_found(self):
        with mock.patch("manager.paths.data_dir", return_value=os.path.join(self.home, "empty")):
            lines = task_header.header_lines("install", False, {}, NOW)
        self.assertTrue(any("Install:" in l and "none found" in l for l in lines))

    def test_free_space_is_found_for_a_folder_that_does_not_exist_yet(self):
        self.assertRegex(task_header.free_space(os.path.join(self.tmp, "a", "b")), r"^\d+(\.\d)? (bytes|KB|MB|GB|TB)$")


if __name__ == "__main__":
    unittest.main()
