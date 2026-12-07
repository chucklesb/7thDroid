"""7th Heaven's subscribed catalogs: fetch, cache and search.

A subscription URL is an `iros://Url/...` link; the cached copy is the catalog XML as it was
fetched, one file per subscription, with an index that records the source URL, its name, the last
successful check and the failure count. The merged catalog is what the app shows; opening the
catalogs page never touches the network.
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import catalog, paths

USER_AGENT = "7thDroid/1.0 (+https://github.com/Droid-Deck/7thDroid)"
INDEX_VERSION = 1
TIMEOUT = 45


class CatalogStoreError(Exception):
    pass


def fetch_url(url, timeout=TIMEOUT):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _key(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def now_text():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def search(catalog_or_mods, text):
    """Mods whose name, author, tags, category, language or description match every word."""
    mods = catalog_or_mods.mods if hasattr(catalog_or_mods, "mods") else catalog_or_mods
    words = [word for word in str(text or "").casefold().split() if word]
    if not words:
        return list(mods)
    found = []
    for mod in mods:
        fields = [mod.name, mod.author, mod.description, mod.category, mod.id]
        fields += list(mod.tags)
        fields += list(mod.game_languages)
        haystack = " ".join(entry for entry in fields if entry).casefold()
        if all(word in haystack for word in words):
            found.append(mod)
    return found


@dataclass
class RefreshResult:
    catalog: object = None
    fetched: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    subscriptions: list = field(default_factory=list)


class CatalogStore:
    """The app's catalog cache under XDG_CACHE_HOME/7thdroid/catalogs."""

    def __init__(self, folder=None):
        self.folder = folder or os.path.join(paths.cache_dir(), "catalogs")
        self.index_path = os.path.join(self.folder, "index.json")
        self._catalog = None

    @property
    def loaded(self):
        return self._catalog is not None

    # -- index ------------------------------------------------------------------------------

    def _read_index(self):
        try:
            with open(self.index_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {"version": INDEX_VERSION, "sources": []}
        if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
            return {"version": INDEX_VERSION, "sources": []}
        return data

    def _write_index(self, index):
        os.makedirs(self.folder, exist_ok=True)
        temporary = self.index_path + ".tmp"
        with open(temporary, "w", encoding="utf-8", newline="\n") as f:
            json.dump(index, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(temporary, self.index_path)

    def sources(self):
        return self._read_index()["sources"]

    def _source_file(self, entry):
        return os.path.join(self.folder, entry.get("file", ""))

    def _parse_source(self, entry):
        try:
            parsed = catalog.parse_file(self._source_file(entry))
        except (OSError, catalog.CatalogError):
            return None
        if entry.get("name"):
            parsed.name = entry["name"]
        return parsed

    # -- reading ----------------------------------------------------------------------------

    def load(self):
        """The merged catalog from the cache; no network and no writes."""
        if self._catalog is not None:
            return self._catalog
        catalogs = []
        for entry in self.sources():
            parsed = self._parse_source(entry)
            if parsed is not None:
                catalogs.append(parsed)
        merged = catalog.merge(catalogs)
        if not merged.name:
            merged.name = "Catalogs"
        self._catalog = merged
        return merged

    def mod(self, mod_id):
        key = str(mod_id or "").strip().casefold()
        for mod in self.load().mods:
            if mod.id.strip().casefold() == key:
                return mod
        return None

    # -- refreshing -------------------------------------------------------------------------

    def refresh(self, subscriptions, fetcher=fetch_url, timeout=TIMEOUT):
        """Fetch every subscription, keeping the last good copy of any that fail."""
        index = self._read_index()
        old = {entry.get("url", ""): entry for entry in index["sources"]}
        sources = []
        catalogs = []
        result = RefreshResult(subscriptions=[])
        for subscription in subscriptions:
            url = catalog.http_url(subscription.url)
            entry = dict(old.get(subscription.url, {}))
            entry["url"] = subscription.url
            entry["name"] = subscription.name or entry.get("name", "")
            entry["file"] = entry.get("file") or _key(subscription.url) + ".xml"
            if not url:
                subscription.failures += 1
                result.failed.append((subscription.name or subscription.url,
                                      "unsupported catalog link"))
                sources.append(entry)
                parsed = self._parse_source(entry)
                if parsed is not None:
                    catalogs.append(parsed)
            else:
                try:
                    data = fetcher(url, timeout) if _takes_timeout(fetcher) else fetcher(url)
                    parsed = catalog.parse_bytes(data, source=url, name=subscription.name or None)
                except Exception as e:  # a broken catalog must not stop the others
                    subscription.failures += 1
                    result.failed.append((subscription.name or subscription.url, str(e)))
                    sources.append(entry)
                    stale = self._parse_source(entry)
                    if stale is not None:
                        catalogs.append(stale)
                else:
                    os.makedirs(self.folder, exist_ok=True)
                    target = os.path.join(self.folder, entry["file"])
                    temporary = target + ".tmp"
                    with open(temporary, "wb") as f:
                        f.write(data)
                    os.replace(temporary, target)
                    entry["fetched"] = now_text()
                    entry["last_success"] = entry["fetched"]
                    subscription.last_check = entry["fetched"]
                    subscription.failures = 0
                    sources.append(entry)
                    catalogs.append(parsed)
                    result.fetched.append(subscription.name or subscription.url)
            result.subscriptions.append(subscription)
        index = {"version": INDEX_VERSION, "sources": sources}
        self._write_index(index)
        merged = catalog.merge(catalogs)
        if not merged.name:
            merged.name = "Catalogs"
        self._catalog = merged
        result.catalog = merged
        return result


def _takes_timeout(fetcher):
    try:
        import inspect
        return "timeout" in inspect.signature(fetcher).parameters
    except (TypeError, ValueError):
        return False
