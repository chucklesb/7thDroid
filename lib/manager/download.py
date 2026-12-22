"""HTTP downloads for the mod library: redirects, Range resume, retries, progress, pause and cancel.

7th Heaven downloads to `LibraryLocation/temp` and resumes a partial file with a Range request.
The same rules apply here; a cancelled download removes its partial file, while a failed network
attempt or a pause leaves it so the next try can resume.
"""

import html.parser
import http.cookiejar
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from .catalog import encode_url

USER_AGENT = "7thDroid/1.0 (+https://github.com/Droid-Deck/7thDroid)"
CHUNK = 65536


class DownloadError(Exception):
    pass


class Cancelled(DownloadError):
    pass


class Paused(DownloadError):
    """The download was stopped on request; the partial file is kept so a later run resumes it."""


class _DrivePage(html.parser.HTMLParser):
    """The form Google Drive returns when a file needs a confirmation click."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.form_action = ""
        self.inputs = {}
        self.links = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "form" and values.get("action"):
            self.form_action = values["action"]
        elif tag == "input" and values.get("name"):
            self.inputs[values["name"]] = values.get("value", "")
        elif tag == "a" and values.get("href"):
            self.links.append(values["href"])


def gdrive_confirmation(markup, base_url):
    """The URL that confirms a large/download-quota Google Drive download."""
    page = _DrivePage()
    try:
        page.feed(markup)
    except Exception:
        return ""
    if page.form_action:
        action = urllib.parse.urljoin(base_url, page.form_action)
        parts = urllib.parse.urlsplit(action)
        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        query += [(name, value) for name, value in page.inputs.items()
                  if name not in ("submit", "cancel")]
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path,
                                        urllib.parse.urlencode(query), parts.fragment))
    for href in page.links:
        if "confirm" in href and ("download" in href or "/uc" in href):
            return urllib.parse.urljoin(base_url, href)
    return ""


class Download:
    def __init__(self, urls, destination, expected_size=0, timeout=45, retries=2,
                 progress=None, cancel=None, stop=None):
        self.urls = [url for url in urls if url]
        self.destination = os.fspath(destination)
        self.expected_size = int(expected_size or 0)
        self.timeout = timeout
        self.retries = retries
        self.progress = progress or (lambda done, total: None)
        # STOP returns None, "pause" or "cancel"; the older CANCEL returns a bool.
        if stop is None:
            cancel = cancel or (lambda: False)
            stop = lambda: "cancel" if cancel() else None  # noqa: E731
        self.stop = stop
        self.size_mismatch = None
        self._cancelled = False
        self._confirmed = False
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def run(self):
        if not self.urls:
            raise DownloadError("The catalog has no working download link for this mod.")
        errors = []
        for url in self.urls:
            for attempt in range(self.retries + 1):
                self._check_stop()
                try:
                    self._one(url)
                    return self.destination
                except (Cancelled, Paused):
                    raise
                except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as e:
                    errors.append("%s: %s" % (url, e))
                    if attempt < self.retries:
                        self._pause(min(2.0, 0.5 * (attempt + 1)))
        self._remove()
        raise DownloadError("Could not download the mod. " + "; ".join(errors[-2:]))

    def _check_stop(self):
        """Raise Cancelled (the partial is removed) or Paused (it is kept) when asked to stop."""
        why = self.stop()
        if why == "cancel":
            self._remove()
            raise Cancelled("The download was cancelled.")
        if why == "pause":
            raise Paused("The download was paused.")

    def _pause(self, seconds):
        """The retry backoff, cut short when the download is cancelled or paused."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check_stop()
            time.sleep(min(0.1, end - time.monotonic()))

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

    def _one(self, url, referer=None):
        os.makedirs(os.path.dirname(self.destination), exist_ok=True)
        offset = self._size()
        headers = {"User-Agent": USER_AGENT}
        if offset:
            headers["Range"] = "bytes=%d-" % offset
        if referer:
            headers["Referer"] = referer
        request = urllib.request.Request(encode_url(url), headers=headers)
        try:
            response = self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 416 and offset:
                # The partial file is as long as the server's file or longer: finished when the
                # lengths agree (the catalog's size is often stale, so the server's counts first),
                # otherwise it is not a prefix of this file and the download starts again.
                total = _range_total(e.headers.get("Content-Range")) or self.expected_size
                e.close()
                if total == offset:
                    self.progress(offset, offset)
                    return
                self._remove()
                return self._one(url, referer=referer)
            e.close()
            raise
        with response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type and not self._confirmed:
                body = response.read(300000)
                confirm = gdrive_confirmation(body.decode("utf-8", "replace"), response.geturl())
                if not confirm:
                    raise DownloadError("The download link returned an HTML page, not a mod.")
                self._confirmed = True
                return self._one(confirm, referer=response.geturl())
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
                    if self.stop():
                        f.close()  # a cancel removes the file, a pause keeps what is written
                        self._check_stop()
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


def _range_total(header):
    """The file size in a `Content-Range: bytes */N` or `bytes a-b/N` header, or 0."""
    return _int(str(header or "").rpartition("/")[2], 0)


def _int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def download_to_temp(library_folder, filename, urls, expected_size=0, progress=None, cancel=None,
                     timeout=45, retries=2, stop=None):
    """Download FILENAME under the library's temp folder and return its path."""
    folder = os.path.join(library_folder, "temp")
    os.makedirs(folder, exist_ok=True)
    destination = os.path.join(folder, filename)
    task = Download(urls, destination, expected_size=expected_size, progress=progress,
                    cancel=cancel, stop=stop, timeout=timeout, retries=retries)
    return task.run()
