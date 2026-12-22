#!/usr/bin/env python3
"""Catalog links with spaces or non-ASCII characters are fetched, against a local server."""

import http.server
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

from manager import catalog_store, download, preview_cache  # noqa: E402

BODY = b"mod data"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.paths.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)

    def log_message(self, *args):
        pass


class UrlEncodingTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.server.paths = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_port

    def test_mod_download(self):
        with tempfile.TemporaryDirectory() as folder:
            path = download.download_to_temp(folder, "mod.iro", [self.base + "/Catalog 4.0/é [1].iro"],
                                             retries=0)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), BODY)
        self.assertEqual(self.server.paths, ["/Catalog%204.0/%C3%A9%20[1].iro"])

    def test_catalog_and_preview(self):
        url = self.base + "/Catalog 4.0/file"
        self.assertEqual(catalog_store.fetch_url(url), BODY)
        self.assertEqual(preview_cache.fetch(url), BODY)
        self.assertEqual(self.server.paths, ["/Catalog%204.0/file"] * 2)

    def test_encoded_link_is_unchanged(self):
        catalog_store.fetch_url(self.base + "/a%20b?id=1&export=download")
        self.assertEqual(self.server.paths, ["/a%20b?id=1&export=download"])


if __name__ == "__main__":
    unittest.main()
