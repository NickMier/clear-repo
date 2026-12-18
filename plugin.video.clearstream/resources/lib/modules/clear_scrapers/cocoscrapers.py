# -*- coding: utf-8 -*-
"""CocoScrapers as a ClearStream torrent provider.

All enabled CocoScrapers scrapers (switched on or off in CocoScrapers' own
settings) run side by side; their results are turned into the torrent
format ClearStream's cache check expects. Season packs are included for
episodes.
"""
import re
import threading
import time

from resources.lib.modules.clear_scrapers import coco_available
from resources.lib.modules.globals import g

HASH_RE = re.compile(r"btih:([a-fA-F0-9]{40})")
PACKAGES = {"season": "season", "show": "show"}


def _timeout():
    try:
        value = int(g.get_int_setting("general.timeout"))
    except (TypeError, ValueError):
        value = 0
    return max(8, (value or 20) - 2)


def to_clear_source(item):
    """Converts one CocoScrapers result to a ClearStream torrent source, or None."""
    url = item.get("url") or ""
    hash_ = (item.get("hash") or "").lower()
    if not hash_:
        found = HASH_RE.search(url)
        hash_ = found.group(1).lower() if found else ""
    if not hash_ or len(hash_) != 40:
        return None
    try:
        size_mb = int(float(item.get("size") or 0) * 1024)
    except (TypeError, ValueError):
        size_mb = 0
    try:
        seeds = int(item.get("seeders") or 0)
    except (TypeError, ValueError):
        seeds = 0
    name = item.get("name") or hash_
    return {
        "magnet": url if url.startswith("magnet:") else f"magnet:?xt=urn:btih:{hash_}&dn={name}",
        "release_title": name,
        "hash": hash_,
        "size": size_mb,
        "seeds": seeds,
        "package": PACKAGES.get(item.get("package"), "single"),
        "provider_name_override": str(item.get("provider") or "coco").upper(),
    }


class sources:  # noqa: N801 - name required by ClearStream's provider loader
    def __init__(self):
        self.results = []
        self.lock = threading.Lock()

    # ------------------------------------------------------------ requests --
    def movie(self, title, year, imdb=None, simple_info=None, info=None):
        simple_info = simple_info or {}
        data = {
            "title": title,
            "localtitle": title,
            "aliases": list(simple_info.get("aliases", [])),
            "year": str(year),
            "imdb": imdb or (info or {}).get("info", {}).get("imdb_id", ""),
        }
        return self._run(data, episode=False)

    def episode(self, simple_info, info):
        meta = info.get("info", {})
        data = {
            "tvshowtitle": simple_info.get("show_title", ""),
            "title": meta.get("title", "") or simple_info.get("episode_title", ""),
            "aliases": list(simple_info.get("show_aliases", [])),
            "year": simple_info.get("year", ""),
            "imdb": meta.get("tvshow.imdb_id") or meta.get("imdb_id", ""),
            "tvdb": meta.get("tvshow.tvdb_id") or meta.get("tvdb_id", ""),
            "premiered": meta.get("premiered", ""),
            "season": simple_info.get("season_number", ""),
            "episode": simple_info.get("episode_number", ""),
        }
        return self._run(data, episode=True, total_seasons=simple_info.get("no_seasons"))

    # ------------------------------------------------------------- workers --
    def _add(self, items):
        converted = [c for c in (to_clear_source(i) for i in items or []) if c]
        with self.lock:
            self.results.extend(converted)

    def _single(self, scraper, data):
        try:
            self._add(scraper().sources(data, []))
        except Exception as e:  # one broken scraper must not stop the rest
            g.log(f"CocoScrapers {getattr(scraper, '__module__', '?')} failed: {e}", "warning")

    def _packs(self, scraper, data, total_seasons):
        try:
            self._add(scraper().sources_packs(data, [], search_series=False, total_seasons=total_seasons))
        except Exception as e:
            g.log(f"CocoScrapers pack {getattr(scraper, '__module__', '?')} failed: {e}", "warning")

    def _run(self, data, episode, total_seasons=None):
        if not coco_available():
            return []
        try:
            import cocoscrapers
        except ImportError as e:
            g.log(f"CocoScrapers could not be loaded: {e}", "warning")
            return []

        threads = []
        for _name, scraper in cocoscrapers.sources():
            if episode and not getattr(scraper, "hasEpisodes", True):
                continue
            if not episode and not getattr(scraper, "hasMovies", True):
                continue
            threads.append(threading.Thread(target=self._single, args=(scraper, data)))
            if episode and getattr(scraper, "pack_capable", False):
                threads.append(threading.Thread(target=self._packs, args=(scraper, data, total_seasons)))

        for t in threads:
            t.daemon = True
            t.start()
        deadline = time.time() + _timeout()
        for t in threads:
            t.join(max(0.0, deadline - time.time()))

        with self.lock:
            unique = {}
            for source in self.results:
                old = unique.get(source["hash"])
                if old is None or source["seeds"] > old["seeds"]:
                    unique[source["hash"]] = source
        return list(unique.values())
