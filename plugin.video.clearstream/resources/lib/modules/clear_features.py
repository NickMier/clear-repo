# -*- coding: utf-8 -*-
"""ClearStream extras: remembered source choices, instant play, Continue
watching, the family watchlist and new-episode alerts.

Watchlist changes and source choices travel between devices through the
sync folder (see clear_sync), like watched status does.
"""
import datetime
import json
import os
import time

import xbmc
import xbmcgui
import xbmcvfs

from resources.lib.modules.globals import g

QUALITY_OK = ("4K", "1080p")


def _local(name):
    base = xbmcvfs.translatePath(g.ADDON_USERDATA_PATH)
    if not os.path.exists(base):
        os.makedirs(base)
    return os.path.join(base, name)


def _read(name, default):
    try:
        with open(_local(name), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, data):
    path = _local(name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)


def _setting_on(key, default=True):
    val = g.get_setting(key)
    if val in (None, "", "None"):
        return default
    return str(val).lower() == "true"


def _quality(source):
    q = source.get("quality") or ""
    return q.split("/")[0]


# ------------------------------------------------- remembered source choice --
def remember_source(item_information, sources, release_title):
    """After a source resolves for an episode, remember its quality and
    release for the show (and share it with the other devices)."""
    try:
        if not _setting_on("clear.rememberSource"):
            return
        info = item_information.get("info", {})
        if info.get("mediatype") != g.MEDIA_EPISODE or not release_title:
            return
        show_id = info.get("trakt_show_id")
        src = next((s for s in (sources or []) if s.get("release_title") == release_title), None)
        pref = {
            "release": release_title,
            "quality": _quality(src) if src else "",
            "type": (src or {}).get("type", ""),
            "at": time.time(),
        }
        set_show_pref(show_id, pref)
        from resources.lib.modules import clear_sync

        clear_sync.record("src_pref", show=show_id, **pref)
    except Exception as e:
        g.log(f"ClearStream: remember source failed: {e}", "warning")


def set_show_pref(show_id, pref):
    prefs = _read("clear_source_prefs.json", {})
    cur = prefs.get(str(show_id))
    if cur and cur.get("at", 0) > pref.get("at", 0):
        return
    prefs[str(show_id)] = pref
    _write("clear_source_prefs.json", prefs)


def get_show_pref(show_id):
    if not _setting_on("clear.rememberSource"):
        return None
    return _read("clear_source_prefs.json", {}).get(str(show_id))


# -------------------------------------------------------------- instant play --
def instant_play_source(sources, item_information):
    """The source to play instantly, or None to show the source list.
    Only for ready-to-play (cached) 4K/1080p sources; for shows with a
    remembered quality, only if the top source matches it."""
    if not _setting_on("clear.instantPlay") or not sources:
        return None
    top = sources[0]
    if _quality(top) not in QUALITY_OK:
        return None
    info = item_information.get("info", {})
    if info.get("mediatype") == g.MEDIA_EPISODE:
        pref = get_show_pref(info.get("trakt_show_id"))
        if pref and pref.get("quality") and pref["quality"] != _quality(top):
            return None
    return top


def instant_play_countdown(source, seconds=5):
    """Short cancellable countdown. True = go ahead and play."""
    dialog = xbmcgui.DialogProgress()
    from resources.lib.modules import clear_more

    title = "" if clear_more.sources_masked() else source.get("release_title", "")
    dialog.create(g.ADDON_NAME, "")
    try:
        steps = seconds * 4
        for i in range(steps):
            left = seconds - i // 4
            dialog.update(
                int(i * 100 / steps),
                g.get_language_string(30930).format(_quality(source), left)
                + (f"\n[COLOR gray]{title}[/COLOR]" if title else ""),
            )
            if dialog.iscanceled() or g.wait_for_abort(0.25):
                return False
        return True
    finally:
        dialog.close()


# ---------------------------------------------------------- continue watching --
def _fetch_missing_details(db):
    """Resume points come from the other TVs too, and this one may never have
    seen the film or show. Get the details first, or it can't be listed."""
    from resources.lib.database.trakt_sync import movies as movies_db
    from resources.lib.modules import clear_sync

    movies = db.fetchall(
        """
        SELECT trakt_id FROM bookmarks WHERE type = 'movie' AND trakt_id NOT IN
            (SELECT m.trakt_id FROM movies AS m
                 INNER JOIN movies_meta AS mm ON mm.id = m.trakt_id AND mm.type = 'trakt')
        ORDER BY paused_at DESC LIMIT 25
        """
    )
    episodes = db.fetchall(
        """
        SELECT trakt_id FROM bookmarks WHERE type = 'episode' AND trakt_id NOT IN
            (SELECT e.trakt_id FROM episodes AS e
                 INNER JOIN episodes_meta AS em ON em.id = e.trakt_id AND em.type = 'trakt')
        ORDER BY paused_at DESC LIMIT 25
        """
    )
    for item in movies:
        try:
            movies_db.TraktSyncDatabase()._get_single_movie_meta(item["trakt_id"])
        except Exception as e:
            g.log(f"Continue watching: no details for film {item['trakt_id']}: {e}", "warning")
    shows = set()
    for item in episodes:
        try:
            response = db.trakt_api.get(f"search/trakt/{item['trakt_id']}", type="episode")
            show_id = response.json()[0]["show"]["ids"]["trakt"]
            if show_id not in shows:
                shows.add(show_id)
                clear_sync.fetch_show(show_id)
        except Exception as e:
            g.log(f"Continue watching: no details for episode {item['trakt_id']}: {e}", "warning")


def continue_watching_menu():
    """Everything in progress on any device (resume points are shared),
    newest first: pause in one room, carry on in another."""
    from resources.lib.database.trakt_sync import bookmark
    from resources.lib.modules.list_builder import ListBuilder

    db = bookmark.TraktSyncDatabase()
    _fetch_missing_details(db)
    latest = db.fetchone("SELECT type FROM bookmarks ORDER BY paused_at DESC LIMIT 1") or {}
    episodes = db.get_all_bookmark_items("episode")[:25]
    # A film whose details can't be had right now must not break the whole list
    movies = [m for m in db.get_all_bookmark_items("movie") if m.get("trakt_object")][:25]
    builder = ListBuilder()
    groups = []
    # Started again after being watched before: still in progress
    options = {"smart_play": True, "no_paging": True, "hide_watched": False, "hide_unaired": False}
    if episodes:
        groups.append(("episode", builder.mixed_episode_builder(episodes, **options) or []))
    if movies:
        groups.append(("movie", builder.movie_menu_builder(movies, **options) or []))
    groups.sort(key=lambda gr: 0 if gr[0] == latest.get("type") else 1)
    items = [it for _t, lst in groups for it in lst]
    if not items:
        g.cancel_directory()
        return
    import xbmcplugin

    xbmcplugin.addDirectoryItems(g.PLUGIN_HANDLE, items, len(items))
    g.close_directory(g.CONTENT_EPISODE if groups[0][0] == "episode" else g.CONTENT_MOVIE)


def has_in_progress():
    try:
        from resources.lib.database.trakt_sync import bookmark

        return bool(bookmark.TraktSyncDatabase().fetchone("SELECT trakt_id FROM bookmarks LIMIT 1"))
    except Exception:
        return False


# ---------------------------------------------------------- family watchlist --
def watchlist():
    return _read("clear_family_watchlist.json", {})


def watchlist_apply(event):
    """Apply a watchlist change (local or from another device)."""
    wl = watchlist()
    key = f"{event['kind']}:{event['id']}"
    cur = wl.get(key)
    if event["t"] == "wl_add":
        if not cur or cur.get("at", 0) <= event.get("at", 0):
            wl[key] = {
                "kind": event["kind"],
                "id": event["id"],
                "title": event.get("title", ""),
                "by": event.get("by", ""),
                "at": event.get("at", time.time()),
            }
    else:
        if cur and cur.get("at", 0) <= event.get("at", 0):
            wl.pop(key, None)
    _write("clear_family_watchlist.json", wl)


def watchlist_toggle(action_args):
    from resources.lib.common import tools
    from resources.lib.modules import clear_sync

    info = tools.get_item_information(action_args) or {}
    meta = info.get("info", {})
    mediatype = meta.get("mediatype")
    if mediatype in (g.MEDIA_EPISODE, g.MEDIA_SEASON):
        kind, trakt_id, title = "show", meta.get("trakt_show_id"), meta.get("tvshowtitle", "")
    elif mediatype == g.MEDIA_SHOW:
        kind, trakt_id, title = "show", meta.get("trakt_id"), meta.get("tvshowtitle") or meta.get("title", "")
    else:
        kind, trakt_id, title = "movie", meta.get("trakt_id"), meta.get("title", "")
    if not trakt_id:
        return
    key = f"{kind}:{trakt_id}"
    ev = {"kind": kind, "id": trakt_id, "title": title, "by": clear_sync.device()["name"], "at": time.time()}
    if key in watchlist():
        ev["t"] = "wl_del"
        msg = g.get_language_string(30932).format(title)
    else:
        ev["t"] = "wl_add"
        msg = g.get_language_string(30931).format(title)
    watchlist_apply(ev)
    clear_sync.record(ev["t"], **{k: v for k, v in ev.items() if k != "t"})
    g.notification(g.ADDON_NAME, msg, time=3000)
    if "familyWatchlist" in (xbmc.getInfoLabel("Container.FolderPath") or ""):
        g.container_refresh()


def watchlist_menu():
    wl = watchlist()
    has_movies = any(v["kind"] == "movie" for v in wl.values())
    has_shows = any(v["kind"] == "show" for v in wl.values())
    if has_movies:
        g.add_directory_item(
            g.get_language_string(30933),
            action="familyWatchlistMovies",
            menu_item=g.create_icon_dict("movies", g.ICONS_PATH),
        )
    if has_shows:
        g.add_directory_item(
            g.get_language_string(30934),
            action="familyWatchlistShows",
            menu_item=g.create_icon_dict("shows", g.ICONS_PATH),
        )
    if not wl:
        g.add_directory_item(
            g.get_language_string(30935),
            action="familyWatchlist",
            menu_item=g.create_icon_dict("list", g.ICONS_PATH),
            is_folder=False,
        )
    g.close_directory(g.CONTENT_MENU)


def watchlist_list(kind):
    from resources.lib.modules.list_builder import ListBuilder

    entries = sorted(
        (v for v in watchlist().values() if v["kind"] == kind), key=lambda v: v.get("at", 0), reverse=True
    )
    if kind == "movie":
        from resources.lib.database.trakt_sync import movies

        db = movies.TraktSyncDatabase()
        objs = [o for o in (_safe(db._get_single_movie_meta, e["id"]) for e in entries) if o]
        ListBuilder().movie_menu_builder(objs, no_paging=True, hide_watched=False, hide_unaired=False)
    else:
        from resources.lib.database.trakt_sync import shows

        db = shows.TraktSyncDatabase()
        objs = [o for o in (_safe(db._get_single_show_meta, e["id"]) for e in entries) if o]
        ListBuilder().show_list_builder(objs, no_paging=True, hide_watched=False, hide_unaired=False)


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        g.log(f"ClearStream watchlist item fetch failed: {e}", "warning")
        return None


# -------------------------------------------------------- new episode alerts --
def check_new_episodes():
    """Quiet notification when a show you watch has a new episode out.
    At most every 3 hours, never while something is playing."""
    if not _setting_on("clear.newEpisodeAlerts") or xbmc.Player().isPlaying():
        return
    state = _read("clear_episode_alerts.json", {})
    now = datetime.datetime.utcnow()
    last_check = state.get("last_check")
    if last_check and time.time() - state.get("checked_at", 0) < 3 * 3600:
        return
    since = last_check or (now - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    until = now.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        from resources.lib.database.trakt_sync import shows

        rows = shows.TraktSyncDatabase().fetchall(
            """
            SELECT e.trakt_show_id, e.season, e.number, s.info AS show_info
            FROM episodes AS e
                     INNER JOIN shows AS s ON s.trakt_id = e.trakt_show_id
            WHERE s.watched_episodes > 0
              AND e.season > 0
              AND e.watched = 0
              AND e.air_date IS NOT NULL
              AND Datetime(e.air_date) > Datetime(?)
              AND Datetime(e.air_date) <= Datetime(?)
            ORDER BY e.air_date
            """,
            (since, until),
        )
    except Exception as e:
        g.log(f"ClearStream new-episode check failed: {e}", "warning")
        return
    _write("clear_episode_alerts.json", {"last_check": until, "checked_at": time.time()})
    if not rows:
        return
    seen = set()
    lines = []
    for r in rows:
        info = r.get("show_info") or {}
        title = (info.get("tvshowtitle") or info.get("title")) if isinstance(info, dict) else None
        title = title or g.get_language_string(30936)
        key = (r["trakt_show_id"], r["season"], r["number"])
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"{title} S{int(r['season']):02d}E{int(r['number']):02d}")
    text = ", ".join(lines[:3]) + (f" +{len(lines) - 3}" if len(lines) > 3 else "")
    g.notification(g.get_language_string(30937), text, time=8000)


# ------------------------------------------------- mark watched / unwatched --
def mark_watched(action_args, watched):
    """Long-press > Mark as watched / unwatched, for a film, episode, season or
    whole show. Saved in ClearStream (no Trakt needed) and shared with the
    other devices through the sync folder."""
    from resources.lib.common import tools
    from resources.lib.database.trakt_sync import bookmark, movies, shows

    watched = 1 if str(watched) in ("1", "true", "True") else 0
    if not isinstance(action_args, dict) or not action_args.get("mediatype"):
        return
    mediatype = action_args["mediatype"]
    info = (tools.get_item_information(action_args) or {}).get("info", {})
    title = info.get("title") or info.get("tvshowtitle") or ""
    if mediatype == "movie":
        db = movies.TraktSyncDatabase()
        db.mark_movie_watched(action_args["trakt_id"]) if watched else db.mark_movie_unwatched(action_args["trakt_id"])
        if watched:
            bookmark.TraktSyncDatabase().remove_bookmark(action_args["trakt_id"])
    elif mediatype == "episode":
        show_id = action_args.get("trakt_show_id") or info.get("trakt_show_id")
        season, number = info.get("season"), info.get("episode")
        if show_id is None or season is None or number is None:
            g.notification(g.ADDON_NAME, g.get_language_string(30962), time=4000)
            return
        db = shows.TraktSyncDatabase()
        if watched:
            db.mark_episode_watched(show_id, season, number)
            bookmark.TraktSyncDatabase().remove_bookmark(action_args["trakt_id"])
        else:
            db.mark_episode_unwatched(show_id, season, number)
        title = f"{info.get('tvshowtitle', '')} S{int(season):02d}E{int(number):02d}".strip()
    elif mediatype == "season":
        show_id = action_args.get("trakt_show_id") or info.get("trakt_show_id")
        season = info.get("season")
        if show_id is None or season is None:
            g.notification(g.ADDON_NAME, g.get_language_string(30962), time=4000)
            return
        shows.TraktSyncDatabase().mark_season_watched(show_id, season, watched)
        title = f"{info.get('tvshowtitle', '')} - {g.get_language_string(30963).format(season)}".strip(" -")
    elif mediatype == "tvshow":
        shows.TraktSyncDatabase().mark_show_watched(action_args["trakt_id"], watched)
    else:
        return
    g.notification(
        g.ADDON_NAME,
        g.get_language_string(30960 if watched else 30961).format(title),
        time=3000,
    )
    g.container_refresh()


# ------------------------------------------- fill in IMDb scores for new films --
def backfill_imdb_ratings(per_day=20, days_back=75):
    """New films have no IMDb score until enough people vote. Once a day,
    re-ask OMDb for up to `per_day` films released in the last ~2 months
    that still have none, so scores appear in lists by themselves.
    Kept small so six devices sharing one free OMDb key stay well within
    its 1,000 lookups a day."""
    if not g.get_setting("omdb.apikey") or xbmc.Player().isPlaying():
        return
    state = _read("clear_imdb_backfill.json", {})
    today = datetime.date.today().isoformat()
    if state.get("day") == today:
        return
    _write("clear_imdb_backfill.json", {"day": today})
    try:
        from resources.lib.database.trakt_sync import movies

        db = movies.TraktSyncDatabase()
        now = datetime.datetime.utcnow()
        rows = db.fetchall(
            """
            SELECT trakt_id, imdb_id, info, air_date FROM movies
            WHERE imdb_id IS NOT NULL AND imdb_id != ''
              AND air_date IS NOT NULL
              AND Datetime(air_date) >= Datetime(?)
              AND Datetime(air_date) <= Datetime(?)
            ORDER BY air_date DESC
            """,
            (
                (now - datetime.timedelta(days=days_back)).strftime("%Y-%m-%dT%H:%M:%S"),
                (now + datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S"),
            ),
        )
        missing = []
        for r in rows:
            info = r.get("info") if isinstance(r.get("info"), dict) else {}
            if not (info.get("rating.imdb") or {}).get("rating"):
                missing.append(r)
            if len(missing) >= per_day:
                break
        if not missing:
            return
        for r in missing:  # forget the empty OMDb answer so it's asked again
            db.execute_sql("DELETE FROM movies_meta WHERE type='omdb' AND id=?", (r["imdb_id"],))
        db._update_movies([{"trakt_id": r["trakt_id"]} for r in missing])
        g.log(f"ClearStream: re-checked IMDb scores for {len(missing)} recent film(s)")
    except Exception as e:
        g.log(f"ClearStream IMDb re-check failed: {e}", "warning")


# ----------------------------------------------------------- Christmas row --
def christmas_season():
    today = datetime.date.today()
    return today.month == 12 or (today.month == 1 and today.day <= 6)


def _christmas_trakt_ids(limit=40):
    """Popular Christmas films (TMDb 'christmas' keyword), as Trakt IDs.
    Worked out once a day and cached."""
    cache = _read("clear_christmas.json", {})
    today = datetime.date.today().isoformat()
    if cache.get("day") == today and cache.get("ids"):
        return cache["ids"]
    from concurrent.futures import ThreadPoolExecutor

    from resources.lib.indexers.tmdb import TMDBAPI
    from resources.lib.indexers.trakt import TraktAPI

    tmdb = TMDBAPI()
    kw = tmdb.get("search/keyword", query="christmas")
    kw_ids = [str(k["id"]) for k in ((kw.json() if kw is not None else {}) or {}).get("results", []) if k.get("name", "").lower() == "christmas"]
    if not kw_ids:
        return cache.get("ids", [])
    tmdb_ids = []
    for page in (1, 2):
        r = tmdb.get(
            "discover/movie",
            with_keywords="|".join(kw_ids),
            sort_by="popularity.desc",
            include_adult="false",
            page=page,
            **{"vote_count.gte": 50},
        )
        tmdb_ids += [m["id"] for m in ((r.json() if r is not None else {}) or {}).get("results", [])]
    tmdb_ids = tmdb_ids[:limit]
    trakt = TraktAPI()

    def _to_trakt(tid):
        try:
            res = trakt.get(f"search/tmdb/{tid}", type="movie")
            data = res.json() if res is not None else []
            return data[0]["movie"]["ids"]["trakt"] if data else None
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = [i for i in pool.map(_to_trakt, tmdb_ids) if i]
    if ids:
        _write("clear_christmas.json", {"day": today, "ids": ids})
    return ids or cache.get("ids", [])


def christmas_menu():
    from concurrent.futures import ThreadPoolExecutor

    from resources.lib.database.trakt_sync import movies
    from resources.lib.modules.list_builder import ListBuilder

    ids = _christmas_trakt_ids()
    db = movies.TraktSyncDatabase()
    with ThreadPoolExecutor(max_workers=6) as pool:
        objs = [o for o in pool.map(lambda i: _safe(db._get_single_movie_meta, i), ids) if o]
    if not objs:
        g.notification(g.ADDON_NAME, g.get_language_string(30970), time=4000)
        g.cancel_directory()
        return
    ListBuilder().movie_menu_builder(objs, no_paging=True, hide_watched=False, hide_unaired=True)


# ------------------------------------------------- what's playing right now --
NOW_PLAYING = "clearstream.nowplaying"
STOP_AFTER = "clearstream.stopafter"


def set_now_playing(item_information):
    try:
        xbmcgui.Window(10000).setProperty(
            NOW_PLAYING,
            json.dumps(
                {
                    "action_args": item_information.get("action_args"),
                    "mediatype": item_information.get("info", {}).get("mediatype"),
                    "title": item_information.get("info", {}).get("title", ""),
                    "season": item_information.get("info", {}).get("season"),
                    "episode": item_information.get("info", {}).get("episode"),
                }
            ),
        )
    except Exception as e:
        g.log(f"ClearStream: now-playing note failed: {e}", "warning")


def clear_now_playing():
    win = xbmcgui.Window(10000)
    win.clearProperty(NOW_PLAYING)
    win.clearProperty(STOP_AFTER)


def now_playing():
    """What ClearStream is playing (None when nothing of ours is playing)."""
    raw = xbmcgui.Window(10000).getProperty(NOW_PLAYING)
    if not raw or not xbmc.Player().isPlayingVideo():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


# ---------------------------------------------------- stop after this episode --
def stop_after_requested():
    return bool(xbmcgui.Window(10000).getProperty(STOP_AFTER))


def stop_after_this_episode():
    """Finish the current episode, then stop: removes the queued next
    episodes and suppresses the 'Playing next' countdown."""
    if not now_playing():
        return
    xbmcgui.Window(10000).setProperty(STOP_AFTER, "1")
    try:
        pos = json.loads(
            xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "method": "Player.GetProperties", "id": 1,
                                            "params": {"playerid": 1, "properties": ["position"]}}))
        ).get("result", {}).get("position", -1)
        size = json.loads(
            xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "method": "Playlist.GetProperties", "id": 1,
                                            "params": {"playlistid": 1, "properties": ["size"]}}))
        ).get("result", {}).get("size", 0)
        for p in range(size - 1, pos, -1):
            xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "method": "Playlist.Remove", "id": 1,
                                            "params": {"playlistid": 1, "position": p}}))
    except Exception as e:
        g.log(f"ClearStream: stop-after playlist trim failed: {e}", "warning")
    g.notification(g.ADDON_NAME, g.get_language_string(30973), time=3000)


# ---------------------------------------------------------- send to another TV --
def _devices_dir():
    from resources.lib.modules import clear_sync

    folder = clear_sync._folder()
    if not folder:
        return ""
    return clear_sync._join(folder, "clearstream", "devices") + ("/" if "://" in folder else os.sep)


def _jsonrpc_local(method, **params):
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}))).get("result")
    except Exception:
        return None


def register_device():
    """Tell the other TVs how to reach this one (via the sync folder).
    Every 30 minutes; only the address, port and name, never a password."""
    from resources.lib.modules import clear_sync

    d = _devices_dir()
    if not d:
        return
    from resources.lib.modules import clear_tvs

    state = _read("clear_device_reg.json", {})
    web = bool((_jsonrpc_local("Settings.GetSettingValue", setting="services.webserver") or {}).get("value"))
    port = (_jsonrpc_local("Settings.GetSettingValue", setting="services.webserverport") or {}).get("value") or 8080
    me = clear_sync.device()
    ip = clear_tvs.local_ip()
    if not ip:
        return  # try again next time rather than telling the others a wrong address
    same = state.get("sent") == [me["name"], ip, port, web]
    if same and time.time() - state.get("at", 0) < 1800:
        return
    info = {
        "id": me["id"],
        "name": me["name"],
        "ip": ip,
        "port": port,
        "web": web,
        "updated": time.time(),
    }
    try:
        if not xbmcvfs.exists(d):
            xbmcvfs.mkdirs(d.rstrip("/\\"))
        clear_sync._remote_write_text(d + me["id"] + ".json", json.dumps(info))
        _write("clear_device_reg.json", {"at": time.time(), "sent": [me["name"], ip, port, web]})
    except Exception as e:
        g.log(f"ClearStream: device registration failed: {e}", "warning")


def _other_devices():
    """Other TVs: announced ones plus any added or changed in Manage TVs."""
    from resources.lib.modules import clear_tvs

    return [t for t in clear_tvs.all_tvs() if t.get("ip_ok")]


def send_to_another_tv():
    """Carry on watching on another TV from the same point, then stop here."""
    from urllib.parse import quote

    dialog = xbmcgui.Dialog()
    playing = now_playing()
    if not playing or not playing.get("action_args"):
        dialog.ok(g.ADDON_NAME, g.get_language_string(30975))
        return
    devices = _other_devices()
    if not devices:
        dialog.ok(g.ADDON_NAME, g.get_language_string(30976))
        return
    from resources.lib.modules import clear_tvs

    names = [
        clear_tvs.describe(d) + ("" if d.get("web", True) else "  [COLOR gray](" + g.get_language_string(30977) + ")[/COLOR]")
        for d in devices
    ]
    choice = dialog.select(g.get_language_string(30978), names)
    if choice < 0:
        return
    target = devices[choice]
    position = int(xbmc.Player().getTime())
    url = (
        "plugin://plugin.video.clearstream/?action=getSources"
        f"&action_args={quote(json.dumps(playing['action_args']))}"
        f"&resume={position}&forceresumeon=true&fromtv=true"
    )
    try:
        clear_tvs.rpc(target, "Player.Open", timeout=8, item={"file": url})
    except PermissionError:
        dialog.ok(g.ADDON_NAME, g.get_language_string(30979))
        return
    except Exception as e:
        g.log(f"ClearStream: send to {target.get('name')} failed: {e}", "warning")
        dialog.ok(g.ADDON_NAME, g.get_language_string(30980).format(target.get("name", "")))
        return
    xbmc.Player().stop()
    g.notification(g.ADDON_NAME, g.get_language_string(30981).format(target.get("name", "")), time=4000)
