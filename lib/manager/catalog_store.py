"""7th Heaven's subscribed catalogs: fetch, cache and search.

A subscription URL is an `iros://Url/...` link; the cached copy is the catalog XML as it was
fetched, one file per subscription, with an index that records the source URL, its name and the last
successful check. The merged catalog is what the app shows; reading it never touches the network,
and `refresh_due` says when the app should fetch the catalogs again.
"""

import contextlib
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import catalog, paths

USER_AGENT = "7thDroid/1.0 (+https://github.com/Droid-Deck/7thDroid)"
INDEX_VERSION = 1
TIMEOUT = 45
# How old the last successful fetch of a catalog may get before it is fetched again.
MAX_AGE = 24 * 60 * 60


class CatalogStoreError(Exception):
    pass


class RefreshCancelled(Exception):
    pass


class Cancel:
    """Stops a refresh from another thread. Once set() has returned, the refresh writes nothing
    more, so whoever cancelled it can remove or replace the cache folder."""

    def __init__(self):
        self._lock = threading.Lock()
        self.cancelled = False

    def set(self):
        with self._lock:
            self.cancelled = True

    @contextlib.contextmanager
    def writing(self):
        with self._lock:
            if self.cancelled:
                raise RefreshCancelled()
            yield


def fetch_url(url, timeout=TIMEOUT):
    request = urllib.request.Request(catalog.encode_url(url), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _key(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"


def now_text():
    return time.strftime(TIME_FORMAT)


def parse_time(text):
    """A time written by now_text() as seconds since the epoch, or None."""
    try:
        return time.mktime(time.strptime(str(text or ""), TIME_FORMAT))
    except (ValueError, OverflowError):
        return None


def languages(mod):
    """The language tokens in a catalog entry (`EN, FR`, `en`, `any`)."""
    found = []
    for entry in getattr(mod, "game_languages", []) or []:
        for token in re.split(r"[,;\s/]+", str(entry).strip()):
            if token:
                found.append(token)
    return found


def categories(mods):
    return sorted({mod.category.strip() for mod in mods if mod.category and mod.category.strip()},
                  key=str.casefold)


def language_options(mods):
    return sorted({token.upper() for mod in mods for token in languages(mod)},
                  key=str.casefold)


def has_update(mod, installed):
    """Whether the catalog's MOD is newer than its INSTALLED record, unless that ignores updates."""
    return (installed is not None and installed.version < mod.latest.version
            and (installed.update_type or "").casefold() != "ignore")


def _seen_path():
    return os.path.join(paths.cache_dir(), "updates-seen.json")


def updates_seen():
    """The updates the player has been told about: mod id -> version."""
    try:
        with open(_seen_path(), encoding="utf-8") as f:
            seen = json.load(f)
    except (OSError, ValueError):
        return {}
    return seen if isinstance(seen, dict) else {}


def save_updates_seen(updates):
    try:
        os.makedirs(paths.cache_dir(), exist_ok=True)
        with open(_seen_path() + ".part", "w", encoding="utf-8") as f:
            json.dump(updates, f, indent=1, sort_keys=True)
        os.replace(_seen_path() + ".part", _seen_path())
    except OSError:  # a full disk: the player is told again next time
        pass


def auto_update_candidates(mods, installed):
    """Installed mods whose update policy is Install and whose catalog is newer."""
    installed = installed or {}
    found = []
    for mod in mods:
        record = installed.get(mod.id.strip().casefold())
        if (record is not None and (record.update_type or "").casefold() == "install"
                and has_update(mod, record)):
            found.append(mod)
    return found


def auto_update_candidate(mods, installed):
    found = auto_update_candidates(mods, installed)
    return found[0] if found else None


def filter_mods(mods, category="", language="", installed=None, install_filter="all",
                update_filter="all"):
    """Filter by category, game language, installed state or an available update.

    INSTALLED maps case-folded mod IDs to InstalledItem records. A mod with no declared
    languages is compatible with every selection, like 7th Heaven's IsSupportedBy.
    """
    installed = installed or {}
    result = []
    for mod in mods:
        record = installed.get(mod.id.strip().casefold())
        if category and (mod.category or "").casefold() != category.casefold():
            continue
        if language:
            declared = [token.casefold() for token in languages(mod)]
            if declared and language.casefold() not in declared and "any" not in declared:
                continue
        if install_filter == "installed" and record is None:
            continue
        if install_filter == "not-installed" and record is not None:
            continue
        update = has_update(mod, record)
        if update_filter == "available" and not update:
            continue
        if update_filter == "none" and update:
            continue
        result.append(mod)
    return result


def sort_mods(mods, key="name", descending=False):
    """Stable mobile-list sorting; empty release dates sort last."""
    keys = {
        "name": lambda mod: (mod.name or "").casefold(),
        "author": lambda mod: (mod.author or "").casefold(),
        "category": lambda mod: (mod.category or "").casefold(),
        "release": lambda mod: mod.latest.release_date or "9999-99-99",
        "size": lambda mod: mod.latest.download_size,
    }
    if key not in keys:
        key = "name"
    ordered = sorted(mods, key=lambda mod: (keys[key](mod), (mod.name or "").casefold()))
    if descending:
        ordered.reverse()
    return ordered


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

    def has_cache(self):
        """True when at least one subscribed catalog has a non-empty cached copy."""
        for entry in self.sources():
            try:
                if os.path.getsize(self._source_file(entry)) > 0:
                    return True
            except OSError:
                pass
        return False

    def last_success(self):
        """The newest LastSuccessfulCheck in the index, or an empty string."""
        return max((entry.get("last_success", "") for entry in self.sources()), default="")

    def refresh_due(self, subscriptions, now):
        """Whether SUBSCRIPTIONS should be fetched at NOW (seconds since the epoch): one has no
        cached copy, failed its last attempt, or last succeeded over MAX_AGE ago. A success in the
        future is due too, so a clock that was wrong once does not stop the refreshes. Reads only."""
        cached = {entry.get("url", ""): entry for entry in self.sources()}
        for subscription in subscriptions:
            entry = cached.get(subscription.url)
            if entry is None or subscription.failures:
                return True
            try:
                if os.path.getsize(self._source_file(entry)) <= 0:
                    return True
            except OSError:
                return True
            succeeded = parse_time(entry.get("last_success"))
            if succeeded is None or not 0 <= now - succeeded <= MAX_AGE:
                return True
        return False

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

    def refresh(self, subscriptions, fetcher=fetch_url, timeout=TIMEOUT, cancel=None):
        """Fetch every subscription, keeping the last good copy of any that fail.

        Updates last_check and failures on SUBSCRIPTIONS and saves nothing but the cache. Raises
        RefreshCancelled once CANCEL (a Cancel) is set."""
        cancel = cancel or Cancel()
        index = self._read_index()
        old = {entry.get("url", ""): entry for entry in index["sources"]}
        sources = []
        catalogs = []
        result = RefreshResult(subscriptions=[])
        for subscription in subscriptions:
            if cancel.cancelled:
                raise RefreshCancelled()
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
                    with cancel.writing():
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
        with cancel.writing():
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
