# -*- coding: utf-8 -*-
"""Radarr and Sonarr.

* Long-press a film > Add to Radarr, a show > Add to Sonarr: they download it
  to your NAS library as usual.
* Films and shows already in your library get "On NAS" in lists, and the NAS
  copy plays first (no scraping, no debrid) when this TV can reach it.

Radarr/Sonarr see files by their own paths (e.g. /movies/...). Tell
ClearStream how Kodi reaches the same folder (e.g. smb://nas/video/Movies)
in Settings > Radarr and Sonarr.
"""
import time

import xbmcgui
import xbmcvfs

from resources.lib.modules.clear_features import _read, _write
from resources.lib.modules.globals import g

CACHE = "clear_arr_library.json"
REFRESH = 15 * 60
QUALITY_RANK = {"4K": 4, "1080p": 3, "720p": 2, "SD": 1}
MAX_RES_RANK = {"0": 4, "1": 3, "2": 2, "3": 1}  # general.maxResolution options


# ------------------------------------------------------------------ config --
def _cfg(app):
    url = (g.get_setting(f"clear.{app}.url") or "").strip().rstrip("/")
    key = (g.get_setting(f"clear.{app}.key") or "").strip()
    if url and "://" not in url:
        url = "http://" + url
    return url, key


def configured(app):
    url, key = _cfg(app)
    return bool(url and key)


def _api(app, method, path, timeout=10, **kwargs):
    import requests

    url, key = _cfg(app)
    r = requests.request(method, f"{url}/api/v3/{path.lstrip('/')}", headers={"X-Api-Key": key}, timeout=timeout, **kwargs)
    if r.status_code == 401:
        raise PermissionError("api key")
    r.raise_for_status()
    return r.json() if r.content else None


def map_path(app, path):
    """Radarr/Sonarr's path -> the path Kodi uses for the same file."""
    src = (g.get_setting(f"clear.{app}.pathFrom") or "").strip()
    dst = (g.get_setting(f"clear.{app}.pathTo") or "").strip()
    if not path:
        return None
    if src and dst and path.startswith(src):
        rest = path[len(src):].lstrip("/\\").replace("\\", "/")
        return dst.rstrip("/") + "/" + rest
    return path if "://" in path else None


# ------------------------------------------------------------------- tests --
def test(app):
    name = "Radarr" if app == "radarr" else "Sonarr"
    if not configured(app):
        xbmcgui.Dialog().ok(name, g.get_language_string(31220).format(name))
        return
    try:
        status = _api(app, "GET", "system/status") or {}
        roots = _api(app, "GET", "rootfolder") or []
    except PermissionError:
        xbmcgui.Dialog().ok(name, g.get_language_string(31221).format(name))
        return
    except Exception as e:
        g.log(f"ClearStream {name} test failed: {e}", "warning")
        xbmcgui.Dialog().ok(name, g.get_language_string(31222).format(name))
        return
    folders = ", ".join(r.get("path", "") for r in roots) or "-"
    mapped = g.get_setting(f"clear.{app}.pathTo") or ""
    msg = g.get_language_string(31223).format(name, status.get("version", "?"), folders)
    if not mapped:
        msg += "[CR][CR]" + g.get_language_string(31224)
    xbmcgui.Dialog().ok(name, msg)
    refresh_library(force=True)


# ---------------------------------------------------------------- adding --
def _pick_profile(app):
    profiles = _api(app, "GET", "qualityprofile") or []
    wanted = (g.get_setting(f"clear.{app}.profile") or "").strip().lower()
    for p in profiles:
        if wanted and p.get("name", "").lower() == wanted:
            return p["id"]
    return profiles[0]["id"] if profiles else None


def _pick_root(app):
    roots = _api(app, "GET", "rootfolder") or []
    return roots[0]["path"] if roots else None


def add_movie(tmdb_id, title=""):
    if not configured("radarr"):
        return xbmcgui.Dialog().ok("Radarr", g.get_language_string(31220).format("Radarr"))
    try:
        movie = _api("radarr", "GET", "movie/lookup/tmdb", params={"tmdbId": int(tmdb_id)})
        if isinstance(movie, list):
            movie = movie[0] if movie else None
        if not movie:
            return g.notification("Radarr", g.get_language_string(31225).format(title), time=4000)
        if movie.get("id"):
            return g.notification("Radarr", g.get_language_string(31226).format(movie.get("title", title)), time=4000)
        movie.update(
            qualityProfileId=_pick_profile("radarr"),
            rootFolderPath=_pick_root("radarr"),
            monitored=True,
            minimumAvailability="released",
            addOptions={"searchForMovie": True},
        )
        _api("radarr", "POST", "movie", json=movie)
        g.notification("Radarr", g.get_language_string(31227).format(movie.get("title", title)), time=4000)
    except PermissionError:
        xbmcgui.Dialog().ok("Radarr", g.get_language_string(31221).format("Radarr"))
    except Exception as e:
        g.log(f"ClearStream: Radarr add failed: {e}", "warning")
        xbmcgui.Dialog().ok("Radarr", g.get_language_string(31228).format("Radarr"))


def add_show(tvdb_id, title=""):
    if not configured("sonarr"):
        return xbmcgui.Dialog().ok("Sonarr", g.get_language_string(31220).format("Sonarr"))
    try:
        found = _api("sonarr", "GET", "series/lookup", params={"term": f"tvdb:{int(tvdb_id)}"}) or []
        show = found[0] if found else None
        if not show:
            return g.notification("Sonarr", g.get_language_string(31225).format(title), time=4000)
        if show.get("id"):
            return g.notification("Sonarr", g.get_language_string(31226).format(show.get("title", title)), time=4000)
        show.update(
            qualityProfileId=_pick_profile("sonarr"),
            rootFolderPath=_pick_root("sonarr"),
            monitored=True,
            seasonFolder=True,
            addOptions={"monitor": "all", "searchForMissingEpisodes": True},
        )
        try:  # Sonarr v3 needs a language profile; v4 doesn't have them
            langs = _api("sonarr", "GET", "languageprofile") or []
            if langs:
                show["languageProfileId"] = langs[0]["id"]
        except Exception:
            pass
        _api("sonarr", "POST", "series", json=show)
        g.notification("Sonarr", g.get_language_string(31227).format(show.get("title", title)), time=4000)
    except PermissionError:
        xbmcgui.Dialog().ok("Sonarr", g.get_language_string(31221).format("Sonarr"))
    except Exception as e:
        g.log(f"ClearStream: Sonarr add failed: {e}", "warning")
        xbmcgui.Dialog().ok("Sonarr", g.get_language_string(31228).format("Sonarr"))


def add_from_args(app, action_args):
    """Context menu: action_args holds the Trakt id; look up TMDb/TVDB ids."""
    import json

    from resources.lib.modules.clear_features import _safe

    args = json.loads(action_args) if isinstance(action_args, str) else action_args
    trakt_id = args.get("trakt_id")
    if app == "radarr":
        from resources.lib.database.trakt_sync import movies

        meta = _safe(movies.TraktSyncDatabase()._get_single_movie_meta, trakt_id) or {}
        info = meta.get("info", {})
        if not info.get("tmdb_id"):
            return g.notification("Radarr", g.get_language_string(31229), time=4000)
        add_movie(info["tmdb_id"], info.get("title", ""))
    else:
        from resources.lib.database.trakt_sync import shows

        meta = _safe(shows.TraktSyncDatabase().get_show, trakt_id) or {}
        info = meta.get("info", {})
        if not info.get("tvdb_id"):
            return g.notification("Sonarr", g.get_language_string(31229), time=4000)
        add_show(info["tvdb_id"], info.get("tvshowtitle") or info.get("title", ""))


# --------------------------------------------------------------- library --
def refresh_library(force=False):
    """What's on the NAS, cached for 15 minutes:
    {'movies': {tmdb_id: path}, 'shows': {tvdb_id: [series_id, files]}}"""
    cache = _read(CACHE, {})
    if not force and time.time() - cache.get("at", 0) < REFRESH:
        return cache
    out = {"at": time.time(), "movies": {}, "shows": {}}
    if configured("radarr"):
        try:
            for m in _api("radarr", "GET", "movie", timeout=30) or []:
                if m.get("hasFile") and m.get("tmdbId") and (m.get("movieFile") or {}).get("path"):
                    out["movies"][str(m["tmdbId"])] = m["movieFile"]["path"]
        except Exception as e:
            g.log(f"ClearStream: Radarr library refresh failed: {e}", "warning")
            out["movies"] = cache.get("movies", {})
    if configured("sonarr"):
        try:
            for s in _api("sonarr", "GET", "series", timeout=30) or []:
                files = (s.get("statistics") or {}).get("episodeFileCount", 0)
                if s.get("tvdbId") and files:
                    out["shows"][str(s["tvdbId"])] = [s["id"], files]
        except Exception as e:
            g.log(f"ClearStream: Sonarr library refresh failed: {e}", "warning")
            out["shows"] = cache.get("shows", {})
    _write(CACHE, out)
    return out


def library():
    return _read(CACHE, {})


def on_nas(info, lib=None):
    lib = library() if lib is None else lib
    mediatype = info.get("mediatype")
    if mediatype == "movie" and info.get("tmdb_id"):
        return str(info["tmdb_id"]) in lib.get("movies", {})
    if mediatype == "tvshow" and info.get("tvdb_id"):
        return str(info["tvdb_id"]) in lib.get("shows", {})
    return False


def _episode_path(tvdb_id, season, episode):
    entry = library().get("shows", {}).get(str(tvdb_id))
    if not entry:
        return None
    eps = _api("sonarr", "GET", "episode", params={"seriesId": entry[0]}) or []
    for e in eps:
        if e.get("seasonNumber") == int(season) and e.get("episodeNumber") == int(episode) and e.get("hasFile"):
            f = _api("sonarr", "GET", f"episodefile/{e['episodeFileId']}") or {}
            return f.get("path")
    return None


def nas_source(item_information):
    """A ready-to-play source for the NAS copy, or None. Skipped when this
    TV's maximum quality is below the file's (a 4K file on a 1080p TV)."""
    if str(g.get_setting("clear.arr.nasFirst")).lower() == "false":
        return None
    info = item_information.get("info", {})
    try:
        if info.get("mediatype") == "movie" and configured("radarr"):
            path = library().get("movies", {}).get(str(info.get("tmdb_id")))
            app = "radarr"
        elif info.get("mediatype") == "episode" and configured("sonarr"):
            path = _episode_path(info.get("tvshow.tvdb_id") or info.get("tvdb_id"), info.get("season"), info.get("episode"))
            app = "sonarr"
        else:
            return None
    except Exception as e:
        g.log(f"ClearStream: NAS lookup failed: {e}", "warning")
        return None
    kodi_path = map_path(app, path)
    if not kodi_path or not xbmcvfs.exists(kodi_path):
        return None
    from resources.lib.common import source_utils

    name = kodi_path.rsplit("/", 1)[-1]
    quality = source_utils.get_quality(name)
    max_rank = MAX_RES_RANK.get(str(g.get_setting("general.maxResolution") or "0"), 4)
    if QUALITY_RANK.get(quality, 3) > max_rank:
        return None
    return {
        "type": "direct",
        "release_title": name,
        "url": kodi_path,
        "quality": quality,
        "size": "Variable",
        "info": set(),
        "source": "NAS",
        "provider": "NAS",
        "clear_direct": True,
    }


def set_window_flags():
    win = xbmcgui.Window(10000)
    for app in ("radarr", "sonarr"):
        if configured(app):
            win.setProperty(f"clearstream.{app}", "1")
        else:
            win.clearProperty(f"clearstream.{app}")
