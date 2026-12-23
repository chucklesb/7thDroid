"""Tests for catalogs, downloads and mod installation.

    python3 -m unittest discover -s tests

The catalog and download tests never touch the real network: a fake fetcher serves the catalog
bytes and a local HTTP server serves the downloads.
"""

import http.server
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from decimal import Decimal

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import catalog, catalog_store, download, iro, install, package, workshop  # noqa: E402
from manager.model import Mod, ModPatch, Requirement, Subscription  # noqa: E402

SETTINGS = """<?xml version="1.0" encoding="utf-8"?>
<Settings xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <AppLanguage>en</AppLanguage>
  <SubscribedUrls />
  <ExtraFolders />
  <Subscriptions />
  <LibraryLocation>C:\\mods</LibraryLocation>
  <FF7Exe>C:\\game\\ff7_en.exe</FF7Exe>
  <FF7InstalledVersion>Unknown</FF7InstalledVersion>
  <Options />
  <CurrentProfile>Default</CurrentProfile>
  <GameLaunchSettings><SelectedGameLanguage>en</SelectedGameLanguage></GameLaunchSettings>
</Settings>
"""

EMPTY_LIBRARY = """<?xml version="1.0" encoding="utf-8"?>
<Library xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <DefaultUpdate>Notify</DefaultUpdate>
  <Items />
  <PendingDelete />
</Library>
"""

MOD_XML = """<?xml version="1.0" encoding="utf-8"?>
<ModInfo>
  <ID>{mod_id}</ID>
  <Name>{name}</Name>
  <Author>7thDroid</Author>
  <Version>{version}</Version>
  <Description>{name}.</Description>
  <Category>Gameplay</Category>
  <ConfigOption>
    <Name>Golden option</Name><ID>GoldenOption</ID><Type>Bool</Type><Default>1</Default>
    <Option Value="0" Name="Off" /><Option Value="1" Name="On" />
  </ConfigOption>
  {constraints}
</ModInfo>
"""

CATALOG = """<?xml version="1.0"?>
<Catalog Name="Example Catalog" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <Mods>
    <Mod>
      <ID>8db9ba1a-99ec-4d07-9341-8f87e4ab07e7</ID>
      <Name>Example Mod</Name>
      <Author>Example Author</Author>
      <Description>A gameplay mod.</Description>
      <Category>Gameplay</Category>
      <Tags><string>Example</string><string>Gameplay</string></Tags>
      <GameLanguage>EN, FR</GameLanguage>
      <LatestVersion>
        <Link>iros://Url/https$example.com/mod.iro</Link>
        <Version>1.2</Version>
        <DownloadSize>4096</DownloadSize>
        <PreviewImage>https://example.com/preview.png</PreviewImage>
        <ReleaseNotes>Notes.</ReleaseNotes>
        <ReleaseDate>2026-10-03</ReleaseDate>
      </LatestVersion>
      <Requirement><Description>Another mod</Description><ModID>bdd7d71d-8ffd-4aa5-93c1-bf5ae182ad66</ModID></Requirement>
    </Mod>
  </Mods>
</Catalog>
"""


def make_iro(path, files, compress=False):
    version = 0x10002
    entries, payload = [], []
    def entry_size(name):
        return 4 + len(name.encode("utf-16-le")) + 4 + 8 + 4
    data_start = 16 + 4 + sum(entry_size(name) for name in files)
    offset = data_start
    for name, data in files.items():
        flags = 0
        stored = data
        if compress:
            import lzma
            raw = lzma.compress(data, format=lzma.FORMAT_ALONE)
            stored = struct.pack("<ii", len(data), 5) + raw[:5] + raw[13:]
            flags = 2
        entries.append((name, flags, offset, len(stored)))
        payload.append(stored)
        offset += len(stored)
    with open(path, "wb") as f:
        f.write(struct.pack("<iiii", iro.SIG, version, 0, 16))
        f.write(struct.pack("<i", len(entries)))
        for name, flags, off, length in entries:
            encoded = name.encode("utf-16-le")
            f.write(struct.pack("<HH", 20 + len(encoded), len(encoded)))
            f.write(encoded)
            f.write(struct.pack("<i", flags))
            f.write(struct.pack("<q", off))
            f.write(struct.pack("<i", length))
        for data in payload:
            f.write(data)


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def mod_xml(mod_id="id-a", name="Mod A", version="1.0", constraints=""):
    return MOD_XML.format(mod_id=mod_id, name=name, version=version, constraints=constraints)


def catalog_mod(mod_id="id-a", name="Mod A", version="1.0"):
    mod = Mod(id=mod_id, name=name, author="A", category="Gameplay")
    mod.latest.version = Decimal(version)
    return mod


class WorkshopFixture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        self.workshop_dir = os.path.join(self.cd, "pfx", "drive_c", "7thDroid", "7thWorkshop")
        self.profiles = os.path.join(self.workshop_dir, "profiles")
        self.mods = os.path.join(self.cd, "pfx", "drive_c", "mods")
        os.makedirs(self.profiles)
        os.makedirs(self.mods)
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS)
        with open(os.path.join(self.workshop_dir, "library.xml"), "w", encoding="utf-8") as f:
            f.write(EMPTY_LIBRARY)
        with open(os.path.join(self.profiles, "Default.xml"), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>\n<Profile><Items /></Profile>\n')

    def tearDown(self):
        self.dir.cleanup()

    def shop(self):
        return workshop.Workshop(self.cd).load()


class SafeNameTest(unittest.TestCase):
    def test_safe_str_replaces_every_non_alphanumeric(self):
        self.assertEqual(install.safe_str("60/30 FPS Gameplay"), "60_30_FPS_Gameplay")
        self.assertEqual(install.safe_str("A-B (C)"), "A_B__C_")
        self.assertEqual(install.downloaded_name(catalog_mod(), Decimal("1.2")),
                         "id-a_Mod_A_1.2.iro")
        self.assertEqual(install.imported_name(catalog_mod(), "Mod A", True), "id-a_Mod A.iro")
        self.assertEqual(install.imported_name(catalog_mod(), "Mod A", False), "id-a_Mod A")


class CatalogStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = catalog_store.CatalogStore(os.path.join(self.dir.name, "catalogs"))
        self.requests = []

    def tearDown(self):
        self.dir.cleanup()

    def fetcher(self, url, timeout=0):
        self.requests.append(url)
        if "broken" in url:
            raise OSError("offline")
        return CATALOG.encode("utf-8")

    def subscription(self, name="Example", url="iros://Url/https$example.com/catalog.xml"):
        return Subscription(name=name, url=url)

    def test_refresh_caches_and_loads_without_network(self):
        self.assertFalse(self.store.has_cache())
        self.assertEqual(self.store.last_success(), "")
        result = self.store.refresh([self.subscription()], fetcher=self.fetcher)
        self.assertTrue(self.store.has_cache())
        self.assertTrue(self.store.last_success())
        self.assertEqual(self.requests, ["https://example.com/catalog.xml"])
        self.assertEqual(result.fetched, ["Example"])
        self.assertEqual(result.failed, [])
        self.assertEqual(len(result.catalog.mods), 1)
        self.assertEqual(result.catalog.mods[0].name, "Example Mod")
        self.assertEqual(result.subscriptions[0].failures, 0)
        self.assertTrue(result.subscriptions[0].last_check)
        index = os.path.join(self.dir.name, "catalogs", "index.json")
        self.assertTrue(os.path.isfile(index))
        again = catalog_store.CatalogStore(os.path.join(self.dir.name, "catalogs"))
        self.assertEqual([mod.name for mod in again.load().mods], ["Example Mod"])
        self.assertEqual(again.load().mods[0].latest.download_size, 4096)

    def test_failure_keeps_the_previous_catalog_and_counts(self):
        self.store.refresh([self.subscription()], fetcher=self.fetcher)
        broken = self.subscription(url="iros://Url/https$example.com/broken.xml")
        result = self.store.refresh([broken], fetcher=self.fetcher)
        self.assertEqual(result.failed[0][0], "Example")
        self.assertEqual(result.subscriptions[0].failures, 1)
        # The old cache belonged to another URL, so there is no fallback here.
        self.assertEqual(result.catalog.mods, [])
        again = self.store.refresh([broken], fetcher=self.fetcher)
        self.assertEqual(again.subscriptions[0].failures, 2)
        self.assertIn("offline", again.failed[0][1])

    def due_after(self, seconds, failures=0):
        self.store.refresh([self.subscription()], fetcher=self.fetcher)
        succeeded = catalog_store.parse_time(self.store.sources()[0]["last_success"])
        subscription = self.subscription()
        subscription.failures = failures
        return self.store.refresh_due([subscription], succeeded + seconds)

    def test_refresh_is_due_without_a_cached_copy(self):
        self.assertTrue(self.store.refresh_due([self.subscription()], time.time()))

    def test_refresh_is_due_when_the_cached_file_is_gone_or_empty(self):
        self.store.refresh([self.subscription()], fetcher=self.fetcher)
        path = self.store._source_file(self.store.sources()[0])
        open(path, "w").close()
        self.assertTrue(self.store.refresh_due([self.subscription()], time.time()))
        os.remove(path)
        self.assertTrue(self.store.refresh_due([self.subscription()], time.time()))

    def test_refresh_is_due_after_a_failure(self):
        self.assertTrue(self.due_after(60, failures=1))

    def test_refresh_is_not_due_within_a_day(self):
        self.assertFalse(self.due_after(23 * 3600))

    def test_refresh_is_due_after_a_day(self):
        self.assertTrue(self.due_after(25 * 3600))

    def test_refresh_is_due_when_the_last_success_is_in_the_future(self):
        self.assertTrue(self.due_after(-3600))

    def test_no_subscriptions_are_never_due(self):
        self.assertFalse(self.store.refresh_due([], time.time()))

    def test_a_subscription_added_beside_a_fresh_one_is_due(self):
        self.store.refresh([self.subscription()], fetcher=self.fetcher)
        other = self.subscription()
        other.url += "-other"
        self.assertTrue(self.store.refresh_due([self.subscription(), other], time.time()))

    def test_a_refresh_cancelled_during_a_fetch_writes_nothing(self):
        cancel = catalog_store.Cancel()

        def fetcher(url):
            cancel.set()  # as an uninstall does while the download runs
            return self.fetcher(url)

        with self.assertRaises(catalog_store.RefreshCancelled):
            self.store.refresh([self.subscription()], fetcher=fetcher, cancel=cancel)
        self.assertFalse(os.path.exists(self.store.folder))

    def test_a_refresh_cancelled_before_it_starts_fetches_nothing(self):
        cancel = catalog_store.Cancel()
        cancel.set()
        called = []
        with self.assertRaises(catalog_store.RefreshCancelled):
            self.store.refresh([self.subscription()], fetcher=called.append, cancel=cancel)
        self.assertEqual(called, [])
        self.assertFalse(os.path.exists(self.store.folder))

    def test_json_cache_corruption_is_tolerated(self):
        os.makedirs(os.path.join(self.dir.name, "catalogs"))
        with open(os.path.join(self.dir.name, "catalogs", "index.json"), "w") as f:
            f.write("not json")
        self.assertEqual(self.store.load().mods, [])

    def test_search_matches_name_author_tag_category_language(self):
        parsed = catalog.parse_bytes(CATALOG.encode("utf-8"))
        for text in ("example mod", "example author", "gameplay", "example", "fr"):
            with self.subTest(text=text):
                self.assertEqual([mod.name for mod in catalog_store.search(parsed, text)],
                                 ["Example Mod"])
        self.assertEqual(catalog_store.search(parsed, "nothing"), [])

    def test_sort_and_filter_catalog_mods(self):
        from decimal import Decimal
        from manager.model import InstalledItem
        one = catalog_mod("id-one", "Alpha", "1.0")
        one.author, one.category = "Zed", "Gameplay"
        one.game_languages = ["EN, FR"]
        one.latest.download_size = 100
        one.latest.release_date = "2020-01-01"
        two = catalog_mod("id-two", "Beta", "2.0")
        two.author, two.category = "Amy", "User Interface"
        two.game_languages = []
        two.latest.download_size = 50
        two.latest.release_date = "2021-01-01"
        three = catalog_mod("id-three", "Gamma", "1.1")
        three.author, three.category = "Bob", "Gameplay"
        three.game_languages = ["DE"]
        three.latest.download_size = 75
        three.latest.release_date = ""
        mods = [one, two, three]
        installed = {"id-one": InstalledItem(mod_id="id-one", versions=[])}
        installed["id-one"].versions = []
        # InstalledItem.version is 0 without a version entry, so id-one has 1.0 available.
        self.assertEqual([m.name for m in catalog_store.sort_mods(mods)], ["Alpha", "Beta", "Gamma"])
        self.assertEqual([m.name for m in catalog_store.sort_mods(mods, "author")],
                         ["Beta", "Gamma", "Alpha"])
        self.assertEqual([m.name for m in catalog_store.filter_mods(
            mods, category="Gameplay")], ["Alpha", "Gamma"])
        self.assertEqual([m.name for m in catalog_store.filter_mods(
            mods, language="fr")], ["Alpha", "Beta"])
        self.assertEqual([m.name for m in catalog_store.filter_mods(
            mods, installed=installed, install_filter="installed")], ["Alpha"])
        self.assertEqual([m.name for m in catalog_store.filter_mods(
            mods, installed=installed, update_filter="available")], ["Alpha"])
        installed["id-one"].update_type = "Ignore"
        self.assertEqual(catalog_store.filter_mods(mods, installed=installed, update_filter="available"), [])
        installed["id-one"].update_type = "Install"
        installed["id-three"] = InstalledItem(mod_id="id-three", update_type="Install")
        self.assertEqual(catalog_store.auto_update_candidate(mods, installed).name, "Alpha")
        self.assertEqual([m.name for m in catalog_store.auto_update_candidates(mods, installed)],
                         ["Alpha", "Gamma"])

    def test_unsupported_link_is_a_failure(self):
        result = self.store.refresh(
            [self.subscription(url="iros://MegaSharedFolder/abc")], fetcher=self.fetcher)
        self.assertEqual(result.fetched, [])
        self.assertIn("unsupported", result.failed[0][1])
        self.assertEqual(result.subscriptions[0].failures, 1)


class RangeHandler(http.server.BaseHTTPRequestHandler):
    data = b"0123456789" * 1000
    cancel_after = None
    counter = 2

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path == "/missing":
            self.send_error(404)
            return
        if self.path == "/gdrive":
            body = (b'<html><body><p>Google Drive</p><form action="/gdrive-file" method="get">'
                    b'<input type="hidden" name="id" value="abc123">'
                    b'<input type="hidden" name="export" value="download">'
                    b'<input type="hidden" name="confirm" value="t">'
                    b'<input type="submit" name="submit" value="Download anyway"></form>'
                    b'</body></html>')
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/gdrive-file"):
            body = type(self).data
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/html":
            body = b"<html><body>not a mod</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        type(self).counter -= 1
        range_header = self.headers.get("Range")
        start = 0
        if range_header and range_header.startswith("bytes="):
            start = int(range_header[6:].split("-", 1)[0])
        body = type(self).data[start:]
        if start and start >= len(type(self).data):
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % len(type(self).data))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if start:
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (
                start, len(type(self).data) - 1, len(type(self).data)))
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class DownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "temp", "mod.iro")

    def tearDown(self):
        self.dir.cleanup()

    def test_full_download_reports_progress(self):
        seen = []
        task = download.Download([self.base + "/mod"], self.path, expected_size=len(RangeHandler.data),
                                 progress=lambda done, total: seen.append((done, total)))
        task.run()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), RangeHandler.data)
        self.assertEqual(seen[-1], (len(RangeHandler.data), len(RangeHandler.data)))

    def test_resume_sends_a_range_request(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "wb") as f:
            f.write(RangeHandler.data[:4000])
        task = download.Download([self.base + "/mod"], self.path, expected_size=len(RangeHandler.data))
        task.run()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), RangeHandler.data)

    def test_stale_catalog_size_keeps_the_file(self):
        # Enhanced Stock UI's catalog says 43 KB for a 61 MB archive; 7th Heaven ignores this.
        task = download.Download([self.base + "/mod"], self.path, expected_size=12)
        task.run()
        self.assertTrue(os.path.isfile(self.path))
        self.assertEqual(task.size_mismatch, (12, len(RangeHandler.data)))

    def test_tries_the_next_link(self):
        task = download.Download([self.base + "/missing", self.base + "/mod"], self.path,
                                 expected_size=len(RangeHandler.data), retries=0)
        task.run()
        self.assertTrue(os.path.isfile(self.path))

    def test_gdrive_confirmation_page_is_followed(self):
        task = download.Download([self.base + "/gdrive"], self.path,
                                 expected_size=len(RangeHandler.data))
        task.run()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), RangeHandler.data)

    def test_html_without_a_confirmation_is_an_error(self):
        task = download.Download([self.base + "/html"], self.path, retries=0)
        with self.assertRaises(download.DownloadError):
            task.run()
        self.assertFalse(os.path.exists(self.path))

    def test_cancel_deletes_the_partial_file(self):
        state = {"cancel": False}

        def progress(done, total):
            if done:
                state["cancel"] = True

        task = download.Download([self.base + "/mod"], self.path, cancel=lambda: state["cancel"],
                                 progress=progress)
        with self.assertRaises(download.Cancelled):
            task.run()
        self.assertFalse(os.path.exists(self.path))

    def test_cancel_shortens_the_retry_wait_and_deletes_the_partial_file(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "wb") as f:
            f.write(b"partial")
        state = {"cancel": False}
        timer = threading.Timer(0.1, lambda: state.update(cancel=True))
        timer.start()
        task = download.Download([self.base + "/mod"], self.path, cancel=lambda: state["cancel"])
        start = time.monotonic()
        try:
            with self.assertRaises(download.Cancelled):
                task._pause(5)
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertFalse(os.path.exists(self.path))

    def seed_partial(self, size=4000):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "wb") as f:
            f.write(RangeHandler.data[:size])

    def test_pause_keeps_the_partial_file_and_resumes_by_range(self):
        self.seed_partial()
        state = {"stop": None}

        def progress(done, total):
            if done:
                state["stop"] = "pause"

        task = download.Download([self.base + "/mod"], self.path, stop=lambda: state["stop"],
                                 progress=progress)
        with self.assertRaises(download.Paused):
            task.run()
        self.assertEqual(os.path.getsize(self.path), 4000)
        resumed = download.Download([self.base + "/mod"], self.path,
                                    expected_size=len(RangeHandler.data), stop=lambda: None)
        resumed.run()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), RangeHandler.data)

    def test_pause_before_the_first_request_keeps_the_partial_file(self):
        self.seed_partial()
        task = download.Download([self.base + "/mod"], self.path, stop=lambda: "pause")
        with self.assertRaises(download.Paused):
            task.run()
        self.assertEqual(os.path.getsize(self.path), 4000)

    def test_pause_shortens_the_retry_wait_and_keeps_the_partial_file(self):
        self.seed_partial()
        state = {"stop": None}
        timer = threading.Timer(0.1, lambda: state.update(stop="pause"))
        timer.start()
        task = download.Download([self.base + "/mod"], self.path, stop=lambda: state["stop"])
        start = time.monotonic()
        try:
            with self.assertRaises(download.Paused):
                task._pause(5)
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(os.path.getsize(self.path), 4000)

    def test_stop_cancel_deletes_the_partial_file(self):
        self.seed_partial()
        task = download.Download([self.base + "/mod"], self.path, stop=lambda: "cancel")
        with self.assertRaises(download.Cancelled):
            task.run()
        self.assertFalse(os.path.exists(self.path))

    def test_a_pause_is_not_retried_as_a_network_error(self):
        self.seed_partial()
        calls = []

        def stop():
            calls.append(1)
            return "pause" if len(calls) > 2 else None

        task = download.Download([self.base + "/missing", self.base + "/mod"], self.path,
                                 stop=stop, retries=3)
        with self.assertRaises(download.Paused):
            task.run()
        self.assertEqual(os.path.getsize(self.path), 4000)

    def test_a_complete_partial_file_is_finished_even_with_a_stale_catalog_size(self):
        self.seed_partial(len(RangeHandler.data))
        task = download.Download([self.base + "/mod"], self.path, expected_size=12, retries=0)
        task.run()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), RangeHandler.data)

    def test_a_partial_file_longer_than_the_server_file_starts_again(self):
        self.seed_partial(len(RangeHandler.data))
        with open(self.path, "ab") as f:
            f.write(b"junk")
        task = download.Download([self.base + "/mod"], self.path, retries=0)
        task.run()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), RangeHandler.data)

    def test_download_to_temp_passes_stop_through(self):
        with self.assertRaises(download.Paused):
            download.download_to_temp(self.dir.name, "x.iro", [self.base + "/mod"], stop=lambda: "pause")


class InstallerTest(WorkshopFixture):
    def download_package(self, name, version="1.0", folder=False):
        folder_path = os.path.join(self.mods, "temp")
        os.makedirs(folder_path, exist_ok=True)
        target = os.path.join(folder_path, name)
        if folder:
            os.makedirs(target, exist_ok=True)
            with open(os.path.join(target, "mod.xml"), "w", encoding="utf-8") as f:
                f.write(mod_xml(name="Mod A", version=version))
            with open(os.path.join(target, "data.bin"), "wb") as f:
                f.write(b"x")
        else:
            make_iro(target, {"mod.xml": mod_xml(name="Mod A", version=version).encode(),
                              "data.bin": b"x"})
        return target

    def test_install_plain_iro_moves_it_into_the_library(self):
        mod = catalog_mod(version="1.2")
        source = self.download_package("id-a_Mod_A_1.2.iro", "1.2")
        result = install.Installer(self.shop()).install_download(mod, source)
        self.assertFalse(os.path.exists(source))
        self.assertEqual(result.location, "id-a_Mod_A_1.2.iro")
        self.assertFalse(result.updated)
        library = self.shop().load_library()
        self.assertEqual(str(library.get("id-a").version), "1.2")
        self.assertEqual(library.get("id-a").location, "id-a_Mod_A_1.2.iro")
        profile = self.shop().load_profile()
        self.assertEqual(profile.get("id-a").name, "Mod A")
        self.assertFalse(profile.get("id-a").active)

    def test_install_zip_with_a_root_iro(self):
        zipped = os.path.join(self.mods, "temp", "id-a_Mod_A_1.0.iro")
        os.makedirs(os.path.dirname(zipped), exist_ok=True)
        inner = os.path.join(self.mods, "inner.iro")
        make_iro(inner, {"mod.xml": mod_xml().encode()})
        with zipfile.ZipFile(zipped, "w") as z:
            z.write(inner, "Mod.iro")
        result = install.Installer(self.shop()).install_download(catalog_mod(), zipped)
        self.assertEqual(result.location, "id-a_Mod_A_1.0.iro")
        installed = os.path.join(self.mods, "id-a_Mod_A_1.0.iro")
        self.assertTrue(os.path.isfile(installed))
        with iro.IroArchive(installed) as archive:
            self.assertTrue(archive.has("mod.xml"))
        self.assertFalse(os.path.exists(zipped))

    def test_install_zip_without_an_iro_extracts_a_folder(self):
        zipped = os.path.join(self.mods, "temp", "id-a_Mod_A_1.0.iro")
        os.makedirs(os.path.dirname(zipped), exist_ok=True)
        with zipfile.ZipFile(zipped, "w") as z:
            z.writestr("mod.xml", mod_xml())
            z.writestr("field/a.tex", "texture")
        result = install.Installer(self.shop()).install_download(catalog_mod(), zipped)
        self.assertEqual(result.location, "id-a_Mod_A_1.0")
        folder = os.path.join(self.mods, "id-a_Mod_A_1.0")
        self.assertTrue(os.path.isfile(os.path.join(folder, "mod.xml")))
        self.assertTrue(os.path.isfile(os.path.join(folder, "field", "a.tex")))
        self.assertFalse(os.path.exists(zipped))

    def test_install_zip_refuses_a_path_outside_the_library(self):
        zipped = os.path.join(self.mods, "temp", "evil.iro")
        os.makedirs(os.path.dirname(zipped), exist_ok=True)
        with zipfile.ZipFile(zipped, "w") as z:
            z.writestr("mod.xml", mod_xml())
            z.writestr("../escape.txt", "no")
        with self.assertRaises(install.InstallError):
            install.Installer(self.shop()).install_download(catalog_mod(), zipped)
        self.assertFalse(os.path.exists(os.path.join(self.cd, "pfx", "drive_c", "escape.txt")))

    @unittest.skipUnless(package.sevenzip(), "7z is not installed")
    def test_install_7z(self):
        source_dir = os.path.join(self.mods, "source7z")
        os.makedirs(source_dir)
        with open(os.path.join(source_dir, "mod.xml"), "w", encoding="utf-8") as f:
            f.write(mod_xml())
        with open(os.path.join(source_dir, "data.bin"), "wb") as f:
            f.write(b"x")
        archive = os.path.join(self.mods, "temp", "id-a_Mod_A_1.0.iro")
        os.makedirs(os.path.dirname(archive), exist_ok=True)
        subprocess.run([package.sevenzip(), "a", "-bd", archive,
                        os.path.join(source_dir, "mod.xml"), os.path.join(source_dir, "data.bin")],
                       check=True, capture_output=True)
        result = install.Installer(self.shop()).install_download(catalog_mod(), archive)
        self.assertEqual(result.location, "id-a_Mod_A_1.0")
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "id-a_Mod_A_1.0", "mod.xml")))

    def test_import_iro_and_folder_leave_the_sources(self):
        source = os.path.join(self.dir.name, "Local.iro")
        make_iro(source, {"mod.xml": mod_xml("id-local", "Local Mod").encode()})
        shop = self.shop()
        result = install.Installer(shop).import_local(source)
        self.assertEqual(result.location, "id-local_Local Mod.iro")
        self.assertTrue(os.path.isfile(source), "an import copies; it does not move")
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "id-local_Local Mod.iro")))

        folder = os.path.join(self.dir.name, "FolderMod")
        os.makedirs(folder)
        with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
            f.write(mod_xml("id-folder", "Folder Mod", "2.0"))
        result = install.Installer(self.shop()).import_local(folder)
        self.assertEqual(result.location, "id-folder_Folder Mod")
        self.assertTrue(os.path.isfile(os.path.join(folder, "mod.xml")))
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "id-folder_Folder Mod",
                                                    "mod.xml")))

    def test_import_zip_with_an_iro_keeps_the_iro_extension(self):
        inner = os.path.join(self.dir.name, "Inner.iro")
        make_iro(inner, {"mod.xml": mod_xml("id-zip", "Zip Mod").encode()})
        zipped = os.path.join(self.dir.name, "Zip Mod.zip")
        with zipfile.ZipFile(zipped, "w") as z:
            z.write(inner, "Inner.iro")
        result = install.Installer(self.shop()).import_local(zipped)
        self.assertEqual(result.location, "id-zip_Zip Mod.iro")
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "id-zip_Zip Mod.iro")))
        with iro.IroArchive(os.path.join(self.mods, "id-zip_Zip Mod.iro")) as archive:
            self.assertTrue(archive.has("mod.xml"))

    def test_duplicate_and_newer_imports(self):
        source = os.path.join(self.dir.name, "Local.iro")
        make_iro(source, {"mod.xml": mod_xml("id-local", "Local Mod", "1.0").encode()})
        install.Installer(self.shop()).import_local(source)
        with self.assertRaises(install.DuplicateModError):
            install.Installer(self.shop()).import_local(source)
        make_iro(source, {"mod.xml": mod_xml("id-local", "Local Mod", "2.0").encode()})
        result = install.Installer(self.shop()).import_local(source)
        self.assertTrue(result.updated)
        self.assertEqual(str(self.shop().load_library().get("id-local").version), "2.0")
        self.assertEqual(sum(1 for item in self.shop().load_profile().items
                             if item.mod_id == "id-local"), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "id-local_Local Mod.iro")))

    def test_update_with_an_irop_patch_keeps_the_same_file(self):
        old = self.download_package("id-a_Mod_A_1.0.iro", "1.0")
        install.Installer(self.shop()).install_download(catalog_mod(version="1.0"), old)
        shop = self.shop()
        shop.set_mod_active("id-a", True)
        target = self.mods + "/id-a_Mod_A_1.0.iro"
        with iro.IroArchive(target) as archive:
            self.assertEqual(archive.read("data.bin"), b"x")
        patch = os.path.join(self.mods, "temp", "id-a_Mod_A_1.1.irop")
        os.makedirs(os.path.dirname(patch), exist_ok=True)
        make_iro(patch, {"mod.xml": mod_xml("id-a", "Mod A", "1.1").encode(),
                         "data.bin": b"patched"})
        mod = catalog_mod(version="1.1")
        mod.patches.append(ModPatch(ver_from="1.0", ver_to=Decimal("1.1"),
                                    link="iros://Url/https$example.com/p.irop",
                                    download_size=123))
        found = install.find_update_patch(mod, self.shop().load_library().get("id-a").version)
        self.assertIs(found, mod.patches[0])
        result = install.Installer(self.shop()).apply_patch_update(mod, patch)
        self.assertTrue(result.updated)
        self.assertEqual(result.location, "id-a_Mod_A_1.0.iro")
        self.assertEqual(str(self.shop().load_library().get("id-a").version), "1.1")
        self.assertTrue(self.shop().load_profile().get("id-a").active)
        with iro.IroArchive(target) as archive:
            self.assertEqual(archive.read("data.bin"), b"patched")

    def test_update_keeps_the_profile_state_and_deletes_the_old_version(self):
        old = self.download_package("id-a_Mod_A_1.0.iro", "1.0")
        install.Installer(self.shop()).install_download(catalog_mod(version="1.0"), old)
        shop = self.shop()
        shop.set_mod_active("id-a", True)
        new = self.download_package("id-a_Mod_A_2.0.iro", "2.0")
        result = install.Installer(self.shop()).install_download(catalog_mod(version="2.0"), new)
        self.assertTrue(result.updated)
        self.assertTrue(self.shop().load_profile().get("id-a").active)
        self.assertEqual(str(self.shop().load_library().get("id-a").version), "2.0")
        self.assertFalse(os.path.exists(os.path.join(self.mods, "id-a_Mod_A_1.0.iro")))
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "id-a_Mod_A_2.0.iro")))

    def test_auto_sort_holds_order_constraints_after_install(self):
        text = SETTINGS.replace(
            "<Options />", "<Options><GeneralOptions>AutoSortMods</GeneralOptions></Options>")
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(text)
        before = os.path.join(self.dir.name, "Auto A")
        after = os.path.join(self.dir.name, "Auto B")
        os.makedirs(before)
        os.makedirs(after)
        with open(os.path.join(before, "mod.xml"), "w", encoding="utf-8") as f:
            f.write(mod_xml("id-auto-a", "Auto A", "1.0",
                            "<OrderConstraints><Before>id-auto-b</Before></OrderConstraints>"))
        with open(os.path.join(after, "mod.xml"), "w", encoding="utf-8") as f:
            f.write(mod_xml("id-auto-b", "Auto B", "1.0"))
        install.Installer(self.shop()).import_local(after)
        install.Installer(self.shop()).import_local(before)
        self.assertEqual([item.mod_id for item in self.shop().load_profile().items],
                         ["id-auto-a", "id-auto-b"])

    def test_requirement_warning_is_reported(self):
        mod = catalog_mod()
        mod.requirements.append(Requirement(mod_id="missing-mod", description="Missing Mod"))
        source = self.download_package("id-a_Mod_A_1.0.iro")
        result = install.Installer(self.shop()).install_download(mod, source)
        self.assertEqual(result.warnings, ["Needs Missing Mod, which is not installed."])
        self.assertEqual([item.mod_id for item in self.shop().load_profile().items], ["id-a"])

    def test_auto_active_new_mods_setting(self):
        text = SETTINGS.replace("<Options />", "<Options><GeneralOptions>AutoActiveNewMods"
                               "</GeneralOptions></Options>")
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(text)
        source = self.download_package("id-a_Mod_A_1.0.iro")
        result = install.Installer(self.shop()).install_download(catalog_mod(), source)
        self.assertTrue(result.active)
        self.assertTrue(self.shop().load_profile().get("id-a").active)

    def test_failed_install_leaves_library_and_profile_unchanged(self):
        before_library = read_text(os.path.join(self.workshop_dir, "library.xml"))
        before_profile = read_text(os.path.join(self.profiles, "Default.xml"))
        bad = os.path.join(self.mods, "temp", "bad.iro")
        os.makedirs(os.path.dirname(bad), exist_ok=True)
        with open(bad, "wb") as f:
            f.write(b"not an archive")
        with self.assertRaises(install.InstallError):
            install.Installer(self.shop()).install_download(catalog_mod(), bad)
        self.assertEqual(read_text(os.path.join(self.workshop_dir, "library.xml")),
                         before_library)
        self.assertEqual(read_text(os.path.join(self.profiles, "Default.xml")), before_profile)


class SubscriptionSettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "settings.xml")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(SETTINGS)

    def tearDown(self):
        self.dir.cleanup()

    def test_empty_last_check_is_omitted_for_xml_serializer(self):
        settings = workshop.Settings.load(self.path)
        settings.set_subscriptions([Subscription(name="New",
                                                 url="iros://Url/https$example.com/a.xml")])
        settings.save()
        text = read_text(self.path)
        self.assertNotIn("LastSuccessfulCheck", text)
        again = workshop.Settings.load(self.path)
        self.assertEqual(again.subscriptions[0].last_check, "")

    def test_plain_http_subscription_becomes_an_iros_url(self):
        settings = workshop.Settings.load(self.path)
        settings.add_subscription("Web", "https://example.com/catalog.xml")
        settings.save()
        again = workshop.Settings.load(self.path)
        self.assertEqual(again.subscriptions[0].url,
                         "iros://Url/https$example.com/catalog.xml")
        self.assertEqual(again.subscribed_urls,
                         ["iros://Url/https$example.com/catalog.xml"])

    def test_add_remove_keeps_subscribed_urls_in_step(self):
        settings = workshop.Settings.load(self.path)
        settings.add_subscription("Example", "iros://Url/https$example.com/a.xml")
        settings.save()
        again = workshop.Settings.load(self.path)
        self.assertEqual([s.url for s in again.subscriptions],
                         ["iros://Url/https$example.com/a.xml"])
        self.assertEqual(again.subscribed_urls, ["iros://Url/https$example.com/a.xml"])
        again.add_subscription("Second", "iros://Url/https$example.com/b.xml")
        again.save()
        self.assertEqual(len(workshop.Settings.load(self.path).subscriptions), 2)
        removed = workshop.Settings.load(self.path)
        removed.remove_subscription("Example")
        removed.save()
        removed = workshop.Settings.load(self.path)
        self.assertEqual([s.name for s in removed.subscriptions], ["Second"])
        self.assertEqual(removed.subscribed_urls, ["iros://Url/https$example.com/b.xml"])


if __name__ == "__main__":
    unittest.main()
