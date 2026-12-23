"""Catalog preview pictures on disk, with a background worker that downloads the missing ones.

A picture is a file under XDG_CACHE_HOME/7thdroid/previews, named by a hash of its URL. The URL is
the only key: a picture replaced upstream at the same URL stays as it was cached.
"""

import hashlib
import os
import re
import threading
import urllib.parse
import urllib.request

from . import paths
from .catalog import encode_url
from .catalog_store import USER_AGENT

# The largest catalog preview is 2.8 MB.
MAX_BYTES = 16 * 1024 * 1024
TIMEOUT = 20


# Where Imgur sends a request for a picture it no longer has.
IMGUR_REMOVED = "https://i.imgur.com/removed.png"


def picture_url(url):
    """URL, or for the Imgur page of one picture (which some catalogs give) the picture itself. Imgur
    answers with the picture's real format whatever the extension. An album's address does not name one."""
    parts = urllib.parse.urlsplit(url)
    if (parts.hostname or "").lower() in ("imgur.com", "www.imgur.com", "m.imgur.com"):
        page = re.fullmatch(r"/([A-Za-z0-9]{5,8})(\.[A-Za-z0-9]+)?/?", parts.path)
        if page:
            return "https://i.imgur.com/%s.png" % page.group(1)
    return url


def fetch(url, timeout=TIMEOUT):
    """The picture at URL; raises ValueError for one over MAX_BYTES, without reading the rest, and for
    one that Imgur has removed."""
    request = urllib.request.Request(encode_url(picture_url(url)), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.geturl() == IMGUR_REMOVED:
            raise ValueError("Imgur has removed the picture")
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("the picture is over %d bytes" % MAX_BYTES)
    return data


def is_image(data):
    """Whether DATA starts like a PNG, JPEG, GIF, WebP or BMP file."""
    if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")):
        return True
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    # "BM" alone could be text, so the reserved header fields are checked too.
    return data[:2] == b"BM" and data[6:10] == b"\0\0\0\0"


def is_url(text):
    return str(text or "").lower().startswith(("http://", "https://"))


def _name(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


class _Download:
    def __init__(self):
        self.done = threading.Event()
        self.data = None


class PreviewCache:
    def __init__(self, folder=None, fetcher=None):
        self.folder = folder or os.path.join(paths.cache_dir(), "previews")
        self.fetcher = fetcher
        self._lock = threading.Condition()
        self._inflight = {}  # url -> _Download
        self._wanted = []  # urls for the worker, next first
        self._failed = set()  # not prefetched again this session
        self._paused = False
        self._generation = 0  # reset() moves on: a download from before it is not stored
        self._worker = None

    def path(self, url):
        return os.path.join(self.folder, _name(url))

    def get(self, url):
        """The cached picture for URL, or None. Never touches the network."""
        try:
            with open(self.path(url), "rb") as f:
                data = f.read(MAX_BYTES + 1)
        except OSError:
            return None
        return data if len(data) <= MAX_BYTES and is_image(data) else None

    def load(self, url):
        """The picture for URL from the cache, else downloaded now and cached; None when it can't
        be had. Blocks, so not for the GTK thread. A URL that is already downloading is waited for."""
        data = self.get(url)
        if data is not None:
            return data
        with self._lock:
            download = self._inflight.get(url)
            mine = download is None
            if mine:
                download = self._inflight[url] = _Download()
            generation = self._generation
        if not mine:
            download.done.wait()
            return download.data
        stored = False
        try:
            data = self.get(url)  # it may have arrived between the first look and the lock
            if data is None:
                data = (self.fetcher or fetch)(url)
                if len(data) > MAX_BYTES:
                    data = None
            if data is not None and is_image(data):
                stored = self._store(url, data, generation)
            download.data = data
        except Exception:  # offline, a dead link: there is no picture
            data = None
        finally:
            with self._lock:
                del self._inflight[url]
                if stored:
                    self._failed.discard(url)
                elif data is None or not is_image(data):
                    self._failed.add(url)
            download.done.set()
        return data

    def _store(self, url, data, generation):
        with self._lock:
            if generation != self._generation:
                return False
            target = self.path(url)
            temporary = target + ".tmp"
            try:
                os.makedirs(self.folder, exist_ok=True)
                with open(temporary, "wb") as f:
                    f.write(data)
                os.replace(temporary, target)
            except OSError:  # a full disk: the picture is still shown
                return False
        return True

    # -- prefetching ------------------------------------------------------------------------------

    def prefetch(self, urls):
        """Download those of URLS that are not cached, one at a time in the background. Replaces
        what was still waiting."""
        with self._lock:
            self._wanted = [url for url in dict.fromkeys(urls) if is_url(url)]
            if self._wanted and self._worker is None:
                self._worker = threading.Thread(target=self._work, name="preview-prefetch", daemon=True)
                self._worker.start()
            self._lock.notify_all()

    def prioritize(self, urls):
        """Move those of URLS that are waiting to the front, in the order given."""
        with self._lock:
            waiting = set(self._wanted)
            first = [url for url in dict.fromkeys(urls) if url in waiting]
            chosen = set(first)
            self._wanted = first + [url for url in self._wanted if url not in chosen]

    def waiting(self):
        with self._lock:
            return list(self._wanted)

    def pause(self):
        """Start no more prefetches until resume(). One that is running finishes."""
        with self._lock:
            self._paused = True

    def resume(self):
        with self._lock:
            self._paused = False
            self._lock.notify_all()

    def reset(self):
        """Forget what is waiting and keep running downloads out of the cache, because the cache
        folder is about to be removed."""
        with self._lock:
            self._generation += 1
            self._wanted = []

    def _work(self):
        while True:
            with self._lock:
                while self._paused or not self._wanted:
                    self._lock.wait()
                url = self._wanted.pop(0)
                if url in self._failed or url in self._inflight:
                    continue
            if not os.path.exists(self.path(url)):
                self.load(url)

    # -- pruning ----------------------------------------------------------------------------------

    def prune(self, keep_urls):
        """Remove the cached pictures whose URL is not in KEEP_URLS."""
        keep = {_name(url) for url in keep_urls if url}
        with self._lock:
            try:
                names = os.listdir(self.folder)
            except OSError:
                return
            for name in names:
                if name not in keep:
                    try:
                        os.remove(os.path.join(self.folder, name))
                    except OSError:
                        pass
