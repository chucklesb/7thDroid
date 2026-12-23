"""The preview picture cache: what is stored, what is downloaded and in which order. No network."""

import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

from manager import preview_cache  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"picture"


def url(name):
    return "https://example.com/%s.png" % name


class PreviewCacheTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = os.path.join(directory.name, "previews")
        self.calls = []
        self.answers = {}
        self.cache = preview_cache.PreviewCache(self.folder, fetcher=self.fetch)
        self.addCleanup(self.cache.pause)

    def fetch(self, address):
        self.calls.append(address)
        answer = self.answers.get(address, PNG)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def wait_until(self, check):
        deadline = time.monotonic() + 5
        while not check():
            if time.monotonic() > deadline:
                self.fail("timed out")
            time.sleep(0.005)

    def test_a_miss_downloads_and_stores(self):
        self.assertEqual(self.cache.load(url("a")), PNG)
        self.assertEqual(self.calls, [url("a")])
        self.assertEqual(self.cache.get(url("a")), PNG)

    def test_a_hit_does_not_download(self):
        self.cache.load(url("a"))
        again = preview_cache.PreviewCache(self.folder, fetcher=self.fetch)
        self.assertEqual(again.load(url("a")), PNG)
        self.assertEqual(self.calls, [url("a")])

    def test_get_never_downloads(self):
        self.assertIsNone(self.cache.get(url("a")))
        self.assertEqual(self.calls, [])

    def test_the_image_formats_are_recognised(self):
        for data in (PNG, b"\xff\xd8\xff\xe0jpeg", b"GIF87a..", b"GIF89a..",
                     b"RIFF\x10\0\0\0WEBPVP8 ", b"BM\x36\0\0\0\0\0\0\0\x36\0\0\0"):
            self.assertTrue(preview_cache.is_image(data), data)
        for data in (b"", b"<html>not found</html>", b"BMW is a car", b"RIFF\x10\0\0\0WAVE"):
            self.assertFalse(preview_cache.is_image(data), data)

    def test_an_error_page_is_not_stored(self):
        self.answers[url("a")] = b"<!DOCTYPE html><title>Sign in</title>"
        self.cache.load(url("a"))
        self.assertIsNone(self.cache.get(url("a")))
        self.assertFalse(os.path.exists(self.cache.path(url("a"))))

    def test_a_picture_over_the_cap_is_not_stored(self):
        self.answers[url("a")] = PNG + b"x" * 100
        with mock.patch.object(preview_cache, "MAX_BYTES", 50):
            self.assertIsNone(self.cache.load(url("a")))
        self.assertFalse(os.path.exists(self.cache.path(url("a"))))

    def test_the_download_stops_reading_at_the_cap(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"x" * 51
        with mock.patch.object(preview_cache, "MAX_BYTES", 50), \
                mock.patch.object(preview_cache.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(ValueError):
                preview_cache.fetch(url("a"))
        response.read.assert_called_once_with(51)

    def test_an_imgur_page_is_fetched_as_its_picture(self):
        picture = "https://i.imgur.com/0TOMiE9.png"
        for page in ("https://imgur.com/0TOMiE9", "http://www.imgur.com/0TOMiE9.jpg", "https://m.imgur.com/0TOMiE9/"):
            self.assertEqual(preview_cache.picture_url(page), picture)
        for other in (picture, "https://imgur.com/a/2PIIThx.jpeg", "https://i.imgur.com/Ao7LELA.gif",
                      "https://example.com/0TOMiE9", "https://imgur.com/"):
            self.assertEqual(preview_cache.picture_url(other), other)

    def test_a_picture_imgur_removed_is_no_picture(self):
        response = mock.MagicMock()
        response.__enter__.return_value.geturl.return_value = preview_cache.IMGUR_REMOVED
        with mock.patch.object(preview_cache.urllib.request, "urlopen", return_value=response) as opened:
            self.assertRaises(ValueError, preview_cache.fetch, "https://imgur.com/0TOMiE9")
        self.assertEqual(opened.call_args.args[0].full_url, "https://i.imgur.com/0TOMiE9.png")

    def test_a_failed_download_is_no_picture_and_leaves_no_file(self):
        self.answers[url("a")] = OSError("offline")
        self.assertIsNone(self.cache.load(url("a")))
        self.assertFalse(os.path.exists(self.folder))

    def test_a_failed_download_can_be_asked_for_again(self):
        self.answers[url("a")] = OSError("offline")
        self.cache.load(url("a"))
        del self.answers[url("a")]
        self.assertEqual(self.cache.load(url("a")), PNG)

    def test_a_url_in_flight_is_not_downloaded_twice(self):
        release = threading.Event()
        started = threading.Event()

        def slow(address):
            self.calls.append(address)
            started.set()
            release.wait(5)
            return PNG

        self.cache.fetcher = slow
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.cache.load(url("a"))))
                   for _ in range(2)]
        threads[0].start()
        self.assertTrue(started.wait(5))
        threads[1].start()
        time.sleep(0.05)
        release.set()
        for thread in threads:
            thread.join(5)
        self.assertEqual(results, [PNG, PNG])
        self.assertEqual(self.calls, [url("a")])

    def test_prefetch_downloads_what_is_missing_in_order(self):
        self.cache.load(url("b"))
        self.calls.clear()
        self.cache.prefetch([url("a"), url("b"), url("c"), "", "preview.png", url("a")])
        self.wait_until(lambda: self.cache.get(url("c")) is not None)
        self.assertEqual(self.calls, [url("a"), url("c")])

    def test_prioritized_urls_go_first(self):
        self.cache.pause()
        self.cache.prefetch([url(name) for name in "abcd"])
        self.cache.prioritize([url("c"), url("b"), url("elsewhere")])
        self.assertEqual(self.cache.waiting(), [url(name) for name in "cbad"])
        self.cache.resume()
        self.wait_until(lambda: len(self.calls) == 4)
        self.assertEqual(self.calls, [url(name) for name in "cbad"])

    def test_nothing_is_prefetched_while_paused(self):
        self.cache.pause()
        self.cache.prefetch([url("a")])
        time.sleep(0.1)
        self.assertEqual(self.calls, [])
        self.cache.resume()
        self.wait_until(lambda: self.cache.get(url("a")) is not None)

    def test_an_open_page_is_not_held_up_by_the_pause(self):
        self.cache.pause()
        self.assertEqual(self.cache.load(url("a")), PNG)

    def test_a_failed_url_is_not_prefetched_again(self):
        self.answers[url("a")] = OSError("offline")
        self.cache.prefetch([url("a")])
        self.wait_until(lambda: url("a") in self.cache._failed)
        self.cache.prefetch([url("a"), url("b")])
        self.wait_until(lambda: self.cache.get(url("b")) is not None)
        self.assertEqual(self.calls, [url("a"), url("b")])

    def test_an_error_page_is_not_prefetched_again(self):
        self.answers[url("a")] = b"<html>gone</html>"
        self.cache.prefetch([url("a")])
        self.wait_until(lambda: url("a") in self.cache._failed)
        self.cache.prefetch([url("a"), url("b")])
        self.wait_until(lambda: self.cache.get(url("b")) is not None)
        self.assertEqual(self.calls, [url("a"), url("b")])

    def test_prune_keeps_only_the_urls_given(self):
        for name in "abc":
            self.cache.load(url(name))
        open(self.cache.path(url("a")) + ".tmp", "wb").close()
        self.cache.prune([url("a"), url("c"), ""])
        self.assertEqual(sorted(os.listdir(self.folder)),
                         sorted(os.path.basename(self.cache.path(url(name))) for name in "ac"))

    def test_prune_without_a_folder_does_nothing(self):
        self.cache.prune([url("a")])
        self.assertFalse(os.path.exists(self.folder))

    def test_a_download_from_before_a_reset_is_not_stored(self):
        def fetch(address):
            self.cache.reset()  # an uninstall starts while the download runs
            return PNG

        self.cache.fetcher = fetch
        self.assertEqual(self.cache.load(url("a")), PNG)
        self.assertFalse(os.path.exists(self.folder))


if __name__ == "__main__":
    unittest.main()
