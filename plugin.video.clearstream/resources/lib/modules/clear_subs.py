# -*- coding: utf-8 -*-
"""Subtitles only for the foreign-language parts of a film or episode.

When playback starts:
1. If the file has its own "forced" subtitles in your language, they're
   switched on.
2. Otherwise OpenSubtitles is asked for subtitles marked "foreign parts
   only". If there are some, they're loaded and shown; if not (the whole
   thing is in your language), nothing happens.
Needs a free OpenSubtitles account and API key (Settings > Subtitles).
"""
import os
import threading
import time

import xbmc
import xbmcvfs

from resources.lib.modules.clear_features import _jsonrpc_local, _read, _write
from resources.lib.modules.globals import g

API = "https://api.opensubtitles.com/api/v1"
UA = "ClearStream v1.5"
CACHE = "clear_forced_subs.json"
NONE_FOR = 30 * 86400
TOKEN = "clear_os_token.json"


def enabled():
    return str(g.get_setting("clear.forcedSubs")).lower() == "true"


def language():
    return (g.get_setting("clear.subLang") or "en").strip().lower()[:2] or "en"


def _headers(token=None):
    h = {"Api-Key": (g.get_setting("clear.os.apikey") or "").strip(), "User-Agent": UA, "Accept": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def has_account():
    return bool((g.get_setting("clear.os.apikey") or "").strip())


def _login():
    import requests

    cached = _read(TOKEN, {})
    if cached.get("token") and time.time() - cached.get("at", 0) < 20 * 3600:
        return cached["token"], cached.get("base", API)
    user = (g.get_setting("clear.os.user") or "").strip()
    pwd = g.get_setting("clear.os.pass") or ""
    if not user or not pwd:
        return None, API
    r = requests.post(f"{API}/login", json={"username": user, "password": pwd}, headers=_headers(), timeout=15)
    if r.status_code in (401, 403):
        raise PermissionError("login")
    r.raise_for_status()
    data = r.json() or {}
    base = data.get("base_url")
    base = f"https://{base}/api/v1" if base and "://" not in base else (base or API)
    _write(TOKEN, {"token": data.get("token"), "at": time.time(), "base": base})
    return data.get("token"), base


def pick_result(results, lang):
    """The best 'foreign parts only' subtitle for the language, or None."""
    best = None
    for item in results or []:
        attrs = item.get("attributes") or {}
        if not attrs.get("foreign_parts_only"):
            continue
        if (attrs.get("language") or "").lower()[:2] != lang:
            continue
        files = attrs.get("files") or []
        if not files:
            continue
        score = (attrs.get("download_count") or 0) + (5000 if attrs.get("from_trusted") else 0)
        if best is None or score > best[0]:
            best = (score, files[0].get("file_id"))
    return best[1] if best else None


def search(info, lang):
    import requests

    params = {"languages": lang, "foreign_parts_only": "only"}
    if info.get("mediatype") == "episode":
        imdb = (info.get("tvshow.imdb_id") or "").replace("tt", "")
        if not imdb:
            return None
        params.update(parent_imdb_id=int(imdb), season_number=info.get("season"), episode_number=info.get("episode"))
    else:
        imdb = (info.get("imdb_id") or "").replace("tt", "")
        if not imdb:
            return None
        params["imdb_id"] = int(imdb)
    r = requests.get(f"{API}/subtitles", params=params, headers=_headers(), timeout=15)
    if r.status_code in (401, 403):
        raise PermissionError("api key")
    r.raise_for_status()
    return pick_result((r.json() or {}).get("data"), lang)


def download(file_id, dest):
    import requests

    token, base = _login()
    r = requests.post(f"{base}/download", json={"file_id": file_id}, headers=_headers(token), timeout=15)
    if r.status_code in (401, 403, 406):
        raise PermissionError(r.text[:200])
    r.raise_for_status()
    link = (r.json() or {}).get("link")
    if not link:
        return None
    srt = requests.get(link, timeout=20)
    srt.raise_for_status()
    with open(dest, "wb") as f:
        f.write(srt.content)
    return dest


def _embedded_forced(lang):
    """Index of a forced subtitle track in the playing file, or None."""
    try:
        res = _jsonrpc_local("Player.GetProperties", playerid=1, properties=["subtitles"]) or {}
    except Exception:
        return None
    for sub in res.get("subtitles") or []:
        if sub.get("isforced") and (sub.get("language") or "").lower()[:2] in (lang, ""):
            return sub.get("index")
    return None


def _mark_auto():
    """Tell the per-show audio/subtitle memory this wasn't your choice."""
    import xbmcgui

    xbmcgui.Window(10000).setProperty("clearstream.subs_auto_at", str(time.time()))


def _key(info):
    if info.get("mediatype") == "episode":
        return f"{info.get('tvshow.imdb_id')}:{info.get('season')}:{info.get('episode')}"
    return str(info.get("imdb_id"))


def handle_playback(item_information):
    """Called as playback starts (in its own thread)."""
    if not enabled():
        return
    info = (item_information or {}).get("info", {})
    if info.get("mediatype") not in ("movie", "episode"):
        return
    lang = language()
    player = xbmc.Player()
    monitor = xbmc.Monitor()
    for _ in range(30):  # wait for the picture
        if monitor.waitForAbort(1):
            return
        try:
            if player.isPlayingVideo() and player.getTime() > 0:
                break
        except RuntimeError:
            pass
    else:
        return
    if xbmc.getCondVisibility("VideoPlayer.SubtitlesEnabled"):
        return  # subtitles already on (your own choice or Kodi's settings)
    idx = _embedded_forced(lang)
    if idx is not None:
        _jsonrpc_local("Player.SetSubtitle", playerid=1, subtitle=idx, enable=True)
        _mark_auto()
        g.log(f"ClearStream: using the file's own forced {lang} subtitles", "info")
        return
    if not has_account():
        return
    key = _key(info)
    cache = _read(CACHE, {})
    hit = cache.get(key)
    if hit and hit.get("none") and time.time() - hit.get("at", 0) < NONE_FOR:
        return
    try:
        file_id = search(info, lang)
        if not file_id:
            cache[key] = {"none": True, "at": time.time()}
            _write(CACHE, cache)
            return
        folder = xbmcvfs.translatePath("special://temp/")
        dest = download(file_id, os.path.join(folder, f"clearstream.forced.{lang}.srt"))
    except PermissionError:
        g.log("ClearStream: OpenSubtitles refused the API key or login", "warning")
        return
    except Exception as e:
        g.log(f"ClearStream: forced subtitles failed: {e}", "warning")
        return
    if dest and player.isPlayingVideo():
        player.setSubtitles(dest)
        player.showSubtitles(True)
        _mark_auto()
        g.log("ClearStream: loaded foreign-parts-only subtitles", "info")


def start(item_information):
    if not enabled():
        return
    t = threading.Thread(target=handle_playback, args=(item_information,))
    t.daemon = True
    t.start()


def test_account():
    import xbmcgui

    if not has_account():
        return xbmcgui.Dialog().ok("OpenSubtitles", g.get_language_string(31240))
    try:
        token, _base = _login()
        if not token:
            return xbmcgui.Dialog().ok("OpenSubtitles", g.get_language_string(31241))
        xbmcgui.Dialog().ok("OpenSubtitles", g.get_language_string(31242))
    except PermissionError:
        xbmcgui.Dialog().ok("OpenSubtitles", g.get_language_string(31243))
    except Exception:
        xbmcgui.Dialog().ok("OpenSubtitles", g.get_language_string(31244))
