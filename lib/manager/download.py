"""HTTP downloads for the mod library: redirects, Range resume, retries, progress and cancel.

7th Heaven downloads to `LibraryLocation/temp` and resumes a partial file with a Range request.
The same rules apply here; a cancelled download removes its partial file, while a failed network
attempt leaves it so the next try can resume.
"""

import os
import time
import urllib.error
import urllib.request

USER_AGENT = "7thDroid/1.0 (+https://github.com/Droid-Deck/7thDroid)"
CHUNK = 65536


class DownloadError(Exception):
    pass


class Cancelled(DownloadError):
    pass


class Download:
    def __init__(self, urls, destination, expected_size=0, timeout=45, retries=2,
                 progress=None, cancel=None):
        self.urls = [url for url in urls if url]
        self.destination = os.fspath(destination)
        self.expected_size = int(expected_size or 0)
        self.timeout = timeout
        self.retries = retries
        self.progress = progress or (lambda done, total: None)
        self.cancel = cancel or (lambda: False)
        self.size_mismatch = None
        self._cancelled = False

    def run(self):
        if not self.urls:
            raise DownloadError("The catalog has no working download link for this mod.")
        errors = []
        for url in self.urls:
            for attempt in range(self.retries + 1):
                if self.cancel():
                    self._remove()
                    raise Cancelled("The download was cancelled.")
                try:
                    self._one(url)
                    return self.destination
                except Cancelled:
                    raise
                except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as e:
                    errors.append("%s: %s" % (url, e))
                    if attempt < self.retries:
                        time.sleep(min(2.0, 0.5 * (attempt + 1)))
        self._remove()
        raise DownloadError("Could not download the mod. " + "; ".join(errors[-2:]))

    def _size(self):
        try:
            return os.path.getsize(self.destination)
        except OSError:
            return 0

    def _remove(self):
        try:
            os.unlink(self.destination)
        except OSError:
            pass

    def _one(self, url):
        os.makedirs(os.path.dirname(self.destination), exist_ok=True)
        offset = self._size()
        headers = {"User-Agent": USER_AGENT}
        if offset:
            headers["Range"] = "bytes=%d-" % offset
        request = urllib.request.Request(url, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 416 and offset and self.expected_size and offset == self.expected_size:
                e.close()
                self.progress(offset, offset)
                return
            e.close()
            raise
        with response:
            status = getattr(response, "status", None) or response.getcode()
            length = _int(response.headers.get("Content-Length"))
            if offset and status == 206:
                total = offset + length if length else (self.expected_size or 0)
                mode = "ab"
            else:
                offset = 0
                total = length or self.expected_size or 0
                mode = "wb"
            done = offset
            if self.progress:
                self.progress(done, total)
            with open(self.destination, mode) as f:
                while True:
                    if self.cancel():
                        f.close()
                        self._remove()
                        raise Cancelled("The download was cancelled.")
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if self.progress:
                        self.progress(done, total)
        size = self._size()
        if self.expected_size and size != self.expected_size:
            # 7th Heaven's DownloadSize is display metadata, not a hash: catalogs often leave it
            # stale (Enhanced Stock UI says 43 KB for a 61 MB archive). Keep the file; the
            # installer validates that it really is a readable .iro/archive.
            self.size_mismatch = (self.expected_size, size)
        if self.progress:
            self.progress(size, size)


def _int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def download_to_temp(library_folder, filename, urls, expected_size=0, progress=None, cancel=None,
                     timeout=45, retries=2):
    """Download FILENAME under the library's temp folder and return its path."""
    folder = os.path.join(library_folder, "temp")
    os.makedirs(folder, exist_ok=True)
    destination = os.path.join(folder, filename)
    task = Download(urls, destination, expected_size=expected_size, progress=progress,
                    cancel=cancel, timeout=timeout, retries=retries)
    return task.run()
