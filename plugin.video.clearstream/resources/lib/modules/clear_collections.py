# -*- coding: utf-8 -*-
"""Film series in watching order: James Bond, Star Wars, Marvel...

Each entry is looked up on TMDb when opened (so names and films stay
current), then shown in release order with ClearStream's usual watched
ticks. Long-press a film > Films in this series opens its own series.
"""
import datetime
import json
import time

from resources.lib.modules.clear_features import _read, _safe, _write
from resources.lib.modules.globals import g

CACHE = "clear_collections.json"
KEEP = 7 * 86400

# (shown name, how to find it on TMDb). "kw:" = a TMDb keyword (for series
# that aren't one TMDb collection, like the Marvel films).
SERIES = [
    ("Marvel Cinematic Universe", "kw:marvel cinematic universe (mcu)"),
    ("James Bond", "James Bond"),
    ("Star Wars", "Star Wars"),
    ("Harry Potter", "Harry Potter"),
    ("Fantastic Beasts", "Fantastic Beasts"),
    ("The Lord of the Rings", "The Lord of the Rings"),
    ("The Hobbit", "The Hobbit"),
    ("Jurassic Park", "Jurassic Park"),
    ("Mission: Impossible", "Mission: Impossible"),
    ("Fast & Furious", "The Fast and the Furious"),
    ("John Wick", "John Wick"),
    ("Indiana Jones", "Indiana Jones"),
    ("Back to the Future", "Back to the Future"),
    ("Toy Story", "Toy Story"),
    ("Pirates of the Caribbean", "Pirates of the Caribbean"),
    ("The Dark Knight", "The Dark Knight"),
    ("The Hunger Games", "The Hunger Games"),
    ("Alien", "Alien"),
    ("Terminator", "The Terminator"),
    ("Rocky", "Rocky"),
    ("Creed", "Creed"),
    ("Die Hard", "Die Hard"),
    ("The Matrix", "The Matrix"),
    ("Shrek", "Shrek"),
    ("Despicable Me", "Despicable Me"),
    ("Ice Age", "Ice Age"),
    ("How to Train Your Dragon", "How to Train Your Dragon"),
    ("Mad Max", "Mad Max"),
    ("Ocean's", "Ocean's"),
    ("Planet of the Apes", "Planet of the Apes"),
]


def menu():
    for i, (name, _q) in enumerate(SERIES):
        g.add_directory_item(
            name,
            action="clearCollection",
            action_args=str(i),
            description=g.get_language_string(31250),
            menu_item=g.create_icon_dict("movies_collected", g.ICONS_PATH),
        )
    g.close_directory(g.CONTENT_MENU)


def _tmdb():
    from resources.lib.indexers.tmdb import TMDBAPI

    return TMDBAPI()


def _json(resp):
    try:
        return resp.json() if resp is not None else {}
    except ValueError:
        return {}


def order_parts(parts, today=None):
    """Released films (and dated upcoming ones last), in release order."""
    today = today or datetime.date.today().isoformat()
    dated = [p for p in parts if p.get("release_date")]
    released = sorted([p for p in dated if p["release_date"] <= today], key=lambda p: p["release_date"])
    return [p["id"] for p in released]


def _collection_tmdb_ids(query):
    tmdb = _tmdb()
    if query.startswith("kw:"):
        kw = _json(tmdb.get("search/keyword", query=query[3:])).get("results") or []
        if not kw:
            return []
        ids, page, total = [], 1, 1
        while page <= min(total, 5):
            data = _json(
                tmdb.get("discover/movie", with_keywords=str(kw[0]["id"]), sort_by="primary_release_date.asc", page=page)
            )
            total = data.get("total_pages", 1)
            ids += order_parts(data.get("results") or [])
            page += 1
        return ids
    found = _json(tmdb.get("search/collection", query=query)).get("results") or []
    if not found:
        return []
    return collection_parts(found[0]["id"])


def collection_parts(collection_id):
    data = _json(_tmdb().get(f"collection/{collection_id}"))
    return order_parts(data.get("parts") or [])


def _to_trakt(tmdb_ids):
    from concurrent.futures import ThreadPoolExecutor

    from resources.lib.indexers.trakt import TraktAPI

    trakt = TraktAPI()

    def one(tid):
        try:
            res = trakt.get(f"search/tmdb/{tid}", type="movie")
            data = res.json() if res is not None else []
            return data[0]["movie"]["ids"]["trakt"] if data else None
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        return [i for i in pool.map(one, tmdb_ids) if i]


def _cached(key, build):
    cache = _read(CACHE, {})
    hit = cache.get(key)
    if hit and time.time() - hit.get("at", 0) < KEEP and hit.get("ids"):
        return hit["ids"]
    ids = build()
    if ids:
        cache[key] = {"at": time.time(), "ids": ids}
        _write(CACHE, cache)
    return ids or (hit or {}).get("ids", [])


def _show(trakt_ids):
    from concurrent.futures import ThreadPoolExecutor

    from resources.lib.database.trakt_sync import movies
    from resources.lib.modules.list_builder import ListBuilder

    db = movies.TraktSyncDatabase()
    with ThreadPoolExecutor(max_workers=6) as pool:
        objs = [o for o in pool.map(lambda i: _safe(db._get_single_movie_meta, i), trakt_ids) if o]
    if not objs:
        g.notification(g.ADDON_NAME, g.get_language_string(31251), time=4000)
        g.cancel_directory()
        return
    ListBuilder().movie_menu_builder(objs, no_paging=True, hide_watched=False, hide_unaired=False)


def open_series(index):
    try:
        name, query = SERIES[int(index)]
    except (ValueError, IndexError):
        return g.cancel_directory()
    ids = _cached(f"s:{query}", lambda: _to_trakt(_collection_tmdb_ids(query)))
    _show(ids)


def series_for(action_args):
    """Long-press a film > Films in this series."""
    from resources.lib.database.trakt_sync import movies

    args = json.loads(action_args) if isinstance(action_args, str) else (action_args or {})
    meta = _safe(movies.TraktSyncDatabase()._get_single_movie_meta, args.get("trakt_id")) or {}
    tmdb_id = meta.get("info", {}).get("tmdb_id")
    if not tmdb_id:
        g.notification(g.ADDON_NAME, g.get_language_string(31252), time=4000)
        return g.cancel_directory()
    details = _json(_tmdb().get(f"movie/{tmdb_id}"))
    coll = (details.get("belongs_to_collection") or {}).get("id")
    if not coll:
        g.notification(g.ADDON_NAME, g.get_language_string(31252), time=4000)
        return g.cancel_directory()
    ids = _cached(f"c:{coll}", lambda: _to_trakt(collection_parts(coll)))
    _show(ids)
