"""Tests for the mod download queue (lib/manager/dlqueue.py): the states, persistence and the runner.

    python3 -m unittest tests.test_dlqueue

The runner tests download from the local range-capable server of tests/test_install.py and use a fake
installer, so nothing here touches the network or a real library.
"""

import http.server
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
sys.path.insert(0, HERE)

from manager import dlqueue, download, install  # noqa: E402
from manager.model import Mod, ModPatch  # noqa: E402
from test_install import RangeHandler  # noqa: E402


def wait_for(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def catalog_mod(mod_id="a", name="Mod A", version="2.0", link=None):
    mod = Mod(id=mod_id, name=name)
    mod.latest.version = Decimal(version)
    mod.latest.links = [link] if link else []
    return mod


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.queue = dlqueue.Queue(self.dir.name)
        self.changes = 0
        self.queue.on_change = self.changed

    def changed(self):
        self.changes += 1

    def add(self, mod_id, **extra):
        item, added = self.queue.add(mod_id, extra.get("name", mod_id.upper()), "2.0", "full",
                                     "%s.iro" % mod_id)
        return item

    def state(self, item):
        return self.queue.get(item.id).state

    def partial(self, item, size=100):
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        with open(self.queue.partial_path(item), "wb") as f:
            f.write(b"x" * size)

    def has_partial(self, item):
        return os.path.exists(self.queue.partial_path(item))

    # ---- adding -----------------------------------------------------------------------------

    def test_add_queues_an_item_and_reports_the_change(self):
        item, added = self.queue.add("a", "Mod A", "2.0", "full", "a.iro")
        self.assertTrue(added)
        self.assertEqual((item.state, item.mod_id, item.name, item.version), ("queued", "a", "Mod A", "2.0"))
        self.assertEqual(self.changes, 1)

    def test_add_returns_the_existing_item_for_a_mod_already_in_the_queue(self):
        first = self.add("a")
        for action in (lambda: None, lambda: self.queue.claim_next(),
                       lambda: self.queue.begin_install(first.id)):
            action()
            again, added = self.queue.add("A", "Mod A", "2.0", "full", "a.iro")
            self.assertFalse(added)
            self.assertEqual(again.id, first.id)
        self.assertEqual(len(self.queue.items()), 1)

    def test_add_returns_the_existing_item_for_a_paused_mod(self):
        first = self.add("a")
        self.queue.pause(first.id)
        again, added = self.queue.add("a", "Mod A", "2.0", "full", "a.iro")
        self.assertFalse(added)
        self.assertEqual(again.state, "paused")

    def test_add_replaces_a_finished_failed_or_cancelled_item(self):
        for finish in (lambda i: (self.queue.claim_next(), self.queue.fail(i.id, "boom")),
                       lambda i: self.queue.cancel(i.id),
                       lambda i: (self.queue.claim_next(), self.queue.finish(i.id))):
            first = self.add("a")
            finish(first)
            self.assertNotEqual(self.state(first), "queued")
            second, added = self.queue.add("a", "Mod A", "2.0", "full", "a.iro")
            self.assertTrue(added)
            self.assertNotEqual(second.id, first.id)
            self.assertEqual([i.id for i in self.queue.items()], [second.id])
            self.queue.cancel(second.id)
            self.queue.clear_finished()

    def test_add_without_a_library_folder_is_an_error(self):
        with self.assertRaises(dlqueue.QueueError):
            dlqueue.Queue(None).add("a", "A", "1", "full", "a.iro")

    def test_a_new_item_shows_the_size_of_a_partial_file_already_there(self):
        os.makedirs(os.path.join(self.dir.name, "temp"))
        with open(os.path.join(self.dir.name, "temp", "a.iro"), "wb") as f:
            f.write(b"x" * 40)
        self.assertEqual(self.add("a").done, 40)

    # ---- transitions ------------------------------------------------------------------------

    def test_claim_runs_the_first_queued_item_one_at_a_time(self):
        a, b = self.add("a"), self.add("b")
        claimed = self.queue.claim_next()
        self.assertEqual(claimed.id, a.id)
        self.assertEqual(self.state(a), "downloading")
        self.assertIsNone(self.queue.claim_next())  # one at a time
        self.queue.begin_install(a.id)
        self.assertIsNone(self.queue.claim_next())
        self.queue.finish(a.id)
        self.assertEqual(self.queue.claim_next().id, b.id)

    def test_download_install_done(self):
        a = self.add("a")
        self.queue.claim_next()
        self.assertEqual(self.state(a), "downloading")
        self.queue.begin_install(a.id)
        self.assertEqual(self.state(a), "installing")
        self.queue.finish(a.id, note="Updated with a patch.")
        done = self.queue.get(a.id)
        self.assertEqual((done.state, done.note), ("done", "Updated with a patch."))

    def test_a_failure_keeps_the_partial_file_and_retry_queues_it_again(self):
        a = self.add("a")
        self.partial(a)
        self.queue.claim_next()
        self.queue.fail(a.id, "no network")
        failed = self.queue.get(a.id)
        self.assertEqual((failed.state, failed.error), ("failed", "no network"))
        self.assertTrue(self.has_partial(a))
        self.assertTrue(self.queue.retry(a.id))
        retried = self.queue.get(a.id)
        self.assertEqual((retried.state, retried.error, retried.done), ("queued", "", 100))

    def test_cancel_a_queued_or_paused_item_deletes_the_partial_file(self):
        a, b = self.add("a"), self.add("b")
        self.partial(a)
        self.partial(b)
        self.queue.pause(b.id)
        self.assertTrue(self.queue.cancel(a.id))
        self.assertTrue(self.queue.cancel(b.id))
        self.assertEqual((self.state(a), self.state(b)), ("cancelled", "cancelled"))
        self.assertFalse(self.has_partial(a))
        self.assertFalse(self.has_partial(b))

    def test_cancel_a_running_download_is_a_request_the_runner_completes(self):
        a = self.add("a")
        self.partial(a)
        self.queue.claim_next()
        self.assertTrue(self.queue.cancel(a.id))
        self.assertEqual(self.queue.requested(a.id), "cancel")
        self.assertEqual(self.state(a), "downloading")
        self.queue.finish_stopped(a.id, cancelled=True)
        self.assertEqual(self.state(a), "cancelled")
        self.assertFalse(self.has_partial(a))
        self.assertTrue(self.queue.retry(a.id))  # a cancelled one starts over
        self.assertEqual(self.queue.get(a.id).done, 0)

    def test_pause_a_queued_item_and_resume_it(self):
        a = self.add("a")
        self.assertTrue(self.queue.pause(a.id))
        self.assertEqual(self.state(a), "paused")
        self.assertIsNone(self.queue.claim_next())
        self.assertTrue(self.queue.resume(a.id))
        self.assertEqual(self.state(a), "queued")

    def test_pause_a_running_download_keeps_the_partial_file(self):
        a = self.add("a")
        self.partial(a, 60)
        self.queue.claim_next()
        self.assertTrue(self.queue.pause(a.id))
        self.assertEqual(self.queue.requested(a.id), "pause")
        self.queue.finish_stopped(a.id, cancelled=False)
        paused = self.queue.get(a.id)
        self.assertEqual((paused.state, paused.done), ("paused", 60))
        self.assertTrue(self.has_partial(a))
        self.assertIsNone(self.queue.requested(a.id))

    def test_a_cancel_wins_over_a_pause_asked_for_the_same_download(self):
        a = self.add("a")
        self.queue.claim_next()
        self.queue.cancel(a.id)
        self.queue.pause(a.id)
        self.assertEqual(self.queue.requested(a.id), "cancel")

    def test_pause_and_cancel_are_refused_while_installing(self):
        a = self.add("a")
        self.queue.claim_next()
        self.queue.begin_install(a.id)
        self.assertFalse(self.queue.pause(a.id))
        self.assertFalse(self.queue.cancel(a.id))
        self.assertIsNone(self.queue.requested(a.id))
        self.assertEqual(self.state(a), "installing")

    def test_actions_that_do_not_fit_the_state_are_refused(self):
        a = self.add("a")
        self.assertFalse(self.queue.resume(a.id))  # queued, not paused
        self.assertFalse(self.queue.retry(a.id))
        self.assertFalse(self.queue.remove(a.id))
        self.assertFalse(self.queue.pause("nope"))
        self.queue.claim_next()
        self.queue.finish(a.id)
        self.assertFalse(self.queue.pause(a.id))
        self.assertFalse(self.queue.cancel(a.id))
        self.assertFalse(self.queue.retry(a.id))

    def test_pause_all_pauses_queued_items_and_asks_the_running_one(self):
        a, b, c = self.add("a"), self.add("b"), self.add("c")
        self.queue.claim_next()
        self.queue.pause_all()
        self.assertEqual(self.queue.requested(a.id), "pause")
        self.assertEqual((self.state(b), self.state(c)), ("paused", "paused"))

    def test_remove_and_clear_finished(self):
        a, b, c, d = self.add("a"), self.add("b"), self.add("c"), self.add("d")
        self.queue.claim_next()
        self.queue.finish(a.id)
        self.queue.cancel(b.id)
        self.queue.claim_next()
        self.partial(c)
        self.queue.fail(c.id, "x")
        self.queue.clear_finished()
        self.assertEqual([i.id for i in self.queue.items()], [c.id, d.id])  # failed stays
        self.assertTrue(self.has_partial(c))
        self.assertTrue(self.queue.remove(c.id))
        self.assertFalse(self.has_partial(c))
        self.assertEqual([i.id for i in self.queue.items()], [d.id])

    def test_clear_finished_can_include_the_failed(self):
        a = self.add("a")
        self.queue.claim_next()
        self.queue.fail(a.id, "x")
        self.queue.clear_finished(failed=True)
        self.assertEqual(self.queue.items(), [])

    # ---- order ------------------------------------------------------------------------------

    def test_move_swaps_with_the_neighbour_and_stops_at_the_ends(self):
        a, b, c = self.add("a"), self.add("b"), self.add("c")
        self.assertIsNone(self.queue.move(a.id, -1))
        self.assertEqual(self.queue.move(c.id, -1), 1)
        self.assertEqual([i.mod_id for i in self.queue.items()], ["a", "c", "b"])
        self.assertIsNone(self.queue.move(b.id, 1))
        self.assertEqual(self.queue.move(a.id, 1), 1)
        self.assertEqual([i.mod_id for i in self.queue.items()], ["c", "a", "b"])

    def test_move_skips_items_that_cannot_move_and_never_passes_the_running_one(self):
        a, b, c, d = self.add("a"), self.add("b"), self.add("c"), self.add("d")
        self.queue.claim_next()          # a is downloading
        self.queue.cancel(c.id)          # c is cancelled, not movable
        self.assertIsNone(self.queue.move(a.id, 1))   # the running item does not move
        self.assertIsNone(self.queue.move(b.id, -1))  # not above the running one
        self.assertEqual(self.queue.move(b.id, 1), 3)  # past the cancelled one, swapping with d
        self.assertEqual([i.mod_id for i in self.queue.items()], ["a", "d", "c", "b"])
        self.assertIsNone(self.queue.move(d.id, -1))   # d is the first movable item now
        self.assertEqual(self.queue.move(b.id, -1), 1)  # b swaps with d again
        self.assertEqual([i.mod_id for i in self.queue.items()], ["a", "b", "c", "d"])

    def test_move_works_on_paused_items_too(self):
        a, b = self.add("a"), self.add("b")
        self.queue.pause(a.id)
        self.assertEqual(self.queue.move(b.id, -1), 0)
        self.assertEqual([i.mod_id for i in self.queue.items()], ["b", "a"])

    # ---- counts -----------------------------------------------------------------------------

    def test_active_installing_and_counts(self):
        self.assertFalse(self.queue.active())
        a, b, c = self.add("a"), self.add("b"), self.add("c")
        self.assertTrue(self.queue.active())
        self.assertFalse(self.queue.installing())
        self.queue.claim_next()
        self.queue.begin_install(a.id)
        self.assertTrue(self.queue.installing())
        self.queue.pause(b.id)
        counts = self.queue.counts()
        self.assertEqual((counts["installing"], counts["paused"], counts["queued"], counts["active"]),
                         (1, 1, 1, 2))
        self.queue.finish(a.id)
        self.queue.cancel(c.id)
        self.assertFalse(self.queue.active())  # paused, cancelled and done items do not count
        self.assertFalse(self.queue.installing())

    def test_the_speed_is_an_average_of_the_last_seconds(self):
        item = self.add("a")
        self.queue.claim_next()
        clock = mock.patch.object(dlqueue.time, "monotonic")
        now = clock.start()
        self.addCleanup(clock.stop)

        def at(second, done):
            now.return_value = 100.0 + second
            self.queue.progress(item.id, done, 10000)
            return self.queue.speed(item.id)

        self.assertEqual(at(0, 5000), 0)  # resumed: what was there before is no speed
        self.assertEqual(at(0.5, 5100), 0)  # too early to tell
        self.assertEqual(at(1, 5200), 200)
        self.assertEqual(at(1.5, 9000), 200)  # changes once a second at most
        for second in range(2, 9):
            speed = at(second, 9000 + second * 10)
        self.assertEqual(speed, 10)  # the burst has left the window
        self.assertEqual(at(9, 50), 0)  # started over
        at(11, 250)
        self.assertEqual(self.queue.speed(item.id), 100)
        self.queue.finish_stopped(item.id, cancelled=False)
        self.assertEqual(self.queue.speed(item.id), 0)

    # ---- persistence ------------------------------------------------------------------------

    def reload(self):
        return dlqueue.Queue(self.dir.name)

    def test_the_queue_round_trips_through_queue_json(self):
        a, b = self.add("a"), self.add("b")
        self.queue.pause(b.id)
        again = self.reload()
        self.assertEqual([(i.id, i.state, i.mod_id, i.name, i.version, i.kind, i.filename)
                          for i in again.items()],
                         [(i.id, i.state, i.mod_id, i.name, i.version, i.kind, i.filename)
                          for i in self.queue.items()])
        self.assertTrue(os.path.isfile(os.path.join(self.dir.name, "temp", "queue.json")))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "temp", "queue.json.tmp")))

    def test_load_rules(self):
        states = ["downloading", "installing", "queued", "paused", "failed", "cancelled", "done"]
        entries = [{"id": "id-%s" % state, "mod_id": state, "name": state, "version": "1", "kind": "full",
                    "filename": "%s.iro" % state, "state": state} for state in states]
        os.makedirs(os.path.join(self.dir.name, "temp"))
        with open(os.path.join(self.dir.name, "temp", "downloading.iro"), "wb") as f:
            f.write(b"x" * 30)
        with open(os.path.join(self.dir.name, "temp", "queue.json"), "w") as f:
            json.dump({"version": 1, "items": entries}, f)
        again = self.reload()
        self.assertEqual({i.mod_id: i.state for i in again.items()},
                         {"downloading": "paused", "installing": "queued", "queued": "queued",
                          "paused": "paused", "failed": "failed"})
        self.assertEqual({i.mod_id: i.done for i in again.items()}["downloading"], 30)  # shown at once

    def test_the_history_ends_with_the_run(self):
        done, cancelled, failed = self.add("done"), self.add("Cancelled"), self.add("failed")
        self.queue.finish(done.id)
        self.queue.cancel(cancelled.id)
        self.queue.fail(failed.id, "no network")
        self.assertEqual(len(self.queue.items()), 3)  # all listed while the app is open
        self.reload()
        with open(os.path.join(self.dir.name, "temp", "queue.json")) as f:
            self.assertEqual([entry["mod_id"] for entry in json.load(f)["items"]], ["failed"])
        again = self.reload()  # what was cancelled is still known a run later
        self.assertEqual([i.mod_id for i in again.items()], ["failed"])
        self.assertTrue(again.declined("cancelled", "2.0"))
        self.assertFalse(again.declined("cancelled", "2.1"))
        self.assertFalse(again.declined("done", "2.0"))
        again.add("cancelled", "Cancelled", "2.0", "full", "c.iro")
        self.assertFalse(again.declined("cancelled", "2.0"))

    def test_a_corrupt_file_is_set_aside_with_a_note(self):
        os.makedirs(os.path.join(self.dir.name, "temp"))
        path = os.path.join(self.dir.name, "temp", "queue.json")
        with open(path, "w") as f:
            f.write("{not json")
        with open(os.path.join(self.dir.name, "temp", "a.iro"), "wb") as f:
            f.write(b"partial")
        again = dlqueue.Queue(self.dir.name)
        self.assertEqual(again.items(), [])
        self.assertIn("could not be read", again.load_note)
        self.assertTrue(os.path.exists(path + ".bad"))
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, "temp", "a.iro")))

    def test_a_file_from_a_newer_version_is_ignored(self):
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        path = os.path.join(self.dir.name, "temp", "queue.json")
        with open(path, "w") as f:
            json.dump({"version": 99, "items": [{"id": "x"}]}, f)
        again = dlqueue.Queue(self.dir.name)
        self.assertEqual(again.items(), [])
        self.assertIn("another version", again.load_note)
        self.assertTrue(os.path.exists(path + ".bad"))

    def test_an_entry_that_cannot_be_read_is_skipped(self):
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        with open(os.path.join(self.dir.name, "temp", "queue.json"), "w") as f:
            json.dump({"version": 1, "items": [
                {"nonsense": True},
                {"id": "1", "mod_id": "a", "name": "A", "version": "1", "kind": "full",
                 "filename": "../../etc/a.iro", "state": "queued"}]}, f)
        again = dlqueue.Queue(self.dir.name)
        self.assertEqual([(i.mod_id, i.filename) for i in again.items()], [("a", "a.iro")])

    def test_stored_items_have_no_progress_fields(self):
        self.add("a")
        with open(os.path.join(self.dir.name, "temp", "queue.json")) as f:
            stored = json.load(f)
        self.assertEqual(stored["version"], 1)
        self.assertNotIn("done", stored["items"][0])
        self.assertNotIn("total", stored["items"][0])

    def test_leaving_the_app_puts_the_running_item_back_in_the_queue(self):
        a, b = self.add("a"), self.add("b")
        self.queue.claim_next()
        self.queue.quitting = True
        self.queue.finish_stopped(a.id, cancelled=False)
        self.assertEqual(self.state(a), "queued")
        self.assertIsNone(self.queue.claim_next())  # nothing new starts while leaving


class DescribeTest(unittest.TestCase):
    def installed(self, version, location="a.iro"):
        class Record:
            pass
        record = Record()
        record.version, record.location = Decimal(version), location
        return record

    def test_full_download_name(self):
        mod = catalog_mod("a", "Mod A", "2.0")
        self.assertEqual(dlqueue.describe(mod, None), ("full", "a_Mod_A_2.0.iro"))
        self.assertEqual(dlqueue.describe(mod, self.installed("1.0"))[0], "full")  # no patch listed

    def test_a_patch_when_the_catalog_has_one_for_the_installed_iro(self):
        mod = catalog_mod("a", "Mod A", "2.0")
        mod.patches = [ModPatch(ver_from="1.0", ver_to=Decimal("2.0"), link="http://x/p.irop")]
        self.assertEqual(dlqueue.describe(mod, self.installed("1.0")), ("patch", "a_Mod_A_2.0.irop"))
        self.assertEqual(dlqueue.describe(mod, self.installed("1.5"))[0], "full")
        self.assertEqual(dlqueue.describe(mod, self.installed("1.0", "folder"))[0], "full")


class FakeResult:
    def __init__(self):
        self.version = "2.0"
        self.warnings = []


class FakeRecord:
    def __init__(self, version, location):
        self.version, self.location = Decimal(version), location


class FakeShop:
    def __init__(self, folder, record=None):
        self.folder, self.record = folder, record

    def library_folder(self):
        return self.folder

    def load_library(self):
        shop = self

        class Library:
            def get(self, _mod_id):
                return shop.record
        return Library()


class FakeInstaller:
    """Records what it installs; deletes the source like the real one."""

    installed = []
    fail_patch = False
    fail_install = None
    entered = None
    release = None

    def __init__(self, shop):
        self.shop = shop

    def install_download(self, mod, path):
        if type(self).entered is not None:
            type(self).entered.set()
            type(self).release.wait(5)
        if type(self).fail_install is not None:
            raise type(self).fail_install
        with open(path, "rb") as f:
            type(self).installed.append((mod.id, "full", f.read()))
        os.unlink(path)
        return FakeResult()

    def apply_patch_update(self, mod, path):
        if type(self).fail_patch:
            raise install.InstallError("bad patch")
        with open(path, "rb") as f:
            type(self).installed.append((mod.id, "patch", f.read()))
        return FakeResult()


class RunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.mods = {}
        self.record = None
        FakeInstaller.installed = []
        FakeInstaller.fail_patch = False
        FakeInstaller.fail_install = None
        FakeInstaller.entered = FakeInstaller.release = None
        self.queue = dlqueue.Queue(self.dir.name)
        self.runner = dlqueue.Runner(self.queue, lambda mod_id: self.mods.get(mod_id),
                                     lambda: FakeShop(self.dir.name, self.record),
                                     installer=FakeInstaller)

    def mod(self, mod_id, path="/mod", **extra):
        mod = catalog_mod(mod_id, mod_id.upper(), link=self.base + path)
        mod.latest.download_size = len(RangeHandler.data)
        self.mods[mod_id] = mod
        return mod

    def enqueue(self, mod_id, **extra):
        mod = self.mod(mod_id, **extra)
        kind, filename = dlqueue.describe(mod, self.record)
        item, _added = self.queue.add(mod.id, mod.name, mod.latest.version, kind, filename)
        return item

    def settled(self, item, state, timeout=5.0):
        return wait_for(lambda: self.queue.get(item.id).state == state, timeout)

    def test_two_items_download_and_install_in_order(self):
        a, b = self.enqueue("a"), self.enqueue("b")
        self.runner.kick()
        self.assertTrue(self.settled(b, "done"))
        self.assertEqual(self.queue.get(a.id).state, "done")
        self.assertEqual([entry[0] for entry in FakeInstaller.installed], ["a", "b"])
        self.assertEqual(FakeInstaller.installed[0][2], RangeHandler.data)
        self.assertEqual(self.queue.get(a.id).done, len(RangeHandler.data))
        self.assertTrue(wait_for(self.runner.idle))

    def test_a_failure_is_recorded_and_the_next_item_still_runs(self):
        bad = self.enqueue("bad", path="/missing")
        good = self.enqueue("good")
        self.runner.kick()
        self.assertTrue(self.settled(good, "done"))
        failed = self.queue.get(bad.id)
        self.assertEqual(failed.state, "failed")
        self.assertIn("Could not download", failed.error)

    def test_a_mod_gone_from_the_catalogs_fails_with_a_message(self):
        a = self.enqueue("a")
        del self.mods["a"]
        self.runner.kick()
        self.assertTrue(self.settled(a, "failed"))
        self.assertIn("no longer in the catalogs", self.queue.get(a.id).error)

    def test_a_mod_without_a_link_fails_with_a_message(self):
        a = self.enqueue("a")
        self.mods["a"].latest.links = []
        self.runner.kick()
        self.assertTrue(self.settled(a, "failed"))
        self.assertIn("no HTTP or Google Drive download link", self.queue.get(a.id).error)

    def test_retry_after_a_failure_resumes_from_the_partial_file(self):
        bad = self.enqueue("bad", path="/missing")
        self.runner.kick()
        self.assertTrue(self.settled(bad, "failed"))
        wait_for(self.runner.idle)
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        partial = self.queue.partial_path(self.queue.get(bad.id))
        with open(partial, "wb") as f:
            f.write(RangeHandler.data[:4000])
        self.mods["bad"].latest.links = [self.base + "/mod"]
        self.assertTrue(self.queue.retry(bad.id))
        self.runner.kick()
        self.assertTrue(self.settled(bad, "done"))
        self.assertEqual(FakeInstaller.installed[0][2], RangeHandler.data)

    def test_pause_keeps_the_partial_file_and_resume_finishes(self):
        a = self.enqueue("a")
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        with open(self.queue.partial_path(a), "wb") as f:
            f.write(RangeHandler.data[:4000])
        paused = []

        def on_progress(item_id):
            if not paused:
                paused.append(item_id)
                self.queue.pause(item_id)
        self.queue.on_progress = on_progress
        self.runner.kick()
        self.assertTrue(self.settled(a, "paused"))
        self.assertEqual(os.path.getsize(self.queue.partial_path(a)), 4000)
        self.assertEqual(FakeInstaller.installed, [])
        wait_for(self.runner.idle)
        self.assertTrue(self.queue.resume(a.id))
        self.runner.kick()
        self.assertTrue(self.settled(a, "done"))
        self.assertEqual(FakeInstaller.installed[0][2], RangeHandler.data)

    def test_cancel_removes_the_partial_file(self):
        a = self.enqueue("a")
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        with open(self.queue.partial_path(a), "wb") as f:
            f.write(RangeHandler.data[:4000])
        self.queue.on_progress = lambda item_id: self.queue.cancel(item_id)
        self.runner.kick()
        self.assertTrue(self.settled(a, "cancelled"))
        self.assertFalse(os.path.exists(self.queue.partial_path(a)))
        self.assertEqual(FakeInstaller.installed, [])

    def test_a_full_install_that_fails_fails_the_item_and_removes_the_file(self):
        FakeInstaller.fail_install = install.InstallError("not a mod")
        a = self.enqueue("a")
        self.runner.kick()
        self.assertTrue(self.settled(a, "failed"))
        self.assertEqual(self.queue.get(a.id).error, "not a mod")
        self.assertFalse(os.path.exists(self.queue.partial_path(a)))

    def test_a_duplicate_counts_as_done_with_a_note(self):
        FakeInstaller.fail_install = install.DuplicateModError("A v2.0 is already installed.")
        a = self.enqueue("a")
        self.runner.kick()
        self.assertTrue(self.settled(a, "done"))
        self.assertIn("already installed", self.queue.get(a.id).note)
        self.assertFalse(os.path.exists(self.queue.partial_path(a)))

    def patch_setup(self):
        self.record = FakeRecord("1.0", "a.iro")
        mod = self.mod("a")
        mod.patches = [ModPatch(ver_from="1.0", ver_to=Decimal("2.0"), link=self.base + "/mod")]
        kind, filename = dlqueue.describe(mod, self.record)
        self.assertEqual(kind, "patch")
        item, _added = self.queue.add("a", "A", "2.0", kind, filename)
        return item

    def test_a_patch_is_applied_and_its_file_removed(self):
        a = self.patch_setup()
        self.runner.kick()
        self.assertTrue(self.settled(a, "done"))
        self.assertEqual([entry[1] for entry in FakeInstaller.installed], ["patch"])
        self.assertEqual(self.queue.get(a.id).note, "Updated with a patch.")
        self.assertFalse(os.path.exists(self.queue.partial_path(a)))

    def test_a_patch_that_fails_falls_back_to_the_full_download(self):
        FakeInstaller.fail_patch = True
        a = self.patch_setup()
        self.runner.kick()
        self.assertTrue(self.settled(a, "done"))
        self.assertEqual([entry[1] for entry in FakeInstaller.installed], ["full"])
        done = self.queue.get(a.id)
        self.assertIn("full version was installed", done.note)
        self.assertEqual((done.kind, done.filename), ("full", "a_A_2.0.iro"))
        self.assertEqual(os.listdir(os.path.join(self.dir.name, "temp")), ["queue.json"])

    def test_an_install_cannot_be_paused_or_cancelled_and_play_can_see_it(self):
        FakeInstaller.entered, FakeInstaller.release = threading.Event(), threading.Event()
        a = self.enqueue("a")
        self.runner.kick()
        self.assertTrue(FakeInstaller.entered.wait(5))
        self.assertTrue(self.queue.installing())
        self.assertFalse(self.queue.pause(a.id))
        self.assertFalse(self.queue.cancel(a.id))
        FakeInstaller.release.set()
        self.assertTrue(self.settled(a, "done"))
        self.assertFalse(self.queue.installing())

    def test_leaving_pauses_the_download_for_next_time(self):
        a, b = self.enqueue("a"), self.enqueue("b")
        os.makedirs(os.path.join(self.dir.name, "temp"), exist_ok=True)
        with open(self.queue.partial_path(a), "wb") as f:
            f.write(RangeHandler.data[:4000])
        started = threading.Event()
        self.queue.on_progress = lambda item_id: started.set()
        quitter = threading.Thread(target=lambda: (started.wait(5), self.runner.stop_for_quit(5)))
        quitter.start()
        self.runner.kick()
        quitter.join(10)
        self.assertTrue(wait_for(self.runner.idle))
        # Either the quit came first (a goes back to queued, b never starts) or a had finished.
        first = self.queue.get(a.id).state
        self.assertIn(first, ("queued", "done"))
        if first == "queued":
            self.assertEqual(self.queue.get(b.id).state, "queued")
            self.assertEqual(FakeInstaller.installed, [])
        self.assertNotIn("downloading", [i.state for i in dlqueue.Queue(self.dir.name).items()])


if __name__ == "__main__":
    unittest.main()
