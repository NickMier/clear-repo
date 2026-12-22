# -*- coding: utf-8 -*-
"""Watching extras.

* Next episode ready in advance: near the end of an episode the next one is
  found and its link prepared, so it starts straight away.
* Buffering rescue: a stream that keeps stopping to load gets an offer to
  switch to a smaller copy (never above 1080p), carrying on at the same point.
* Audio and subtitles remembered per show (shared between TVs).
* Sleep timer with the volume faded down.
* Carry on in this room: what another TV was just watching.
* Debrid account expiry warnings.
"""
import datetime
import json
import threading
import time

import xbmc
import xbmcgui

from resources.lib.modules.clear_features import _jsonrpc_local, _read, _setting_on, _write
from resources.lib.modules.globals import g

HOME = xbmcgui.Window(10000)
QUALITY_RANK = {"4K": 4, "1080p": 3, "720p": 2, "SD": 1}


# ------------------------------------------------- next episode in advance --
READY = "clear_ready_next.json"
READY_FRESH = 40 * 60


def ready_next_on():
    return _setting_on("clear.readyNext")


def store_ready(item_information, stream_link, release_title):
    """Called after the pre-scrape resolved the next episode's best source."""
    if not ready_next_on() or not isinstance(stream_link, str) or not stream_link:
        return
    trakt_id = (item_information or {}).get("info", {}).get("trakt_id")
    if not trakt_id:
        return
    data = {k: v for k, v in _read(READY, {}).items() if time.time() - v.get("ts", 0) < READY_FRESH}
    data[str(trakt_id)] = {"url": stream_link, "release": release_title or "", "ts": time.time()}
    _write(READY, data)
    g.log(f"ClearStream: next episode ready ({release_title})", "info")


def take_ready(item_information):
    """A prepared link for this item (used once), as a ready-to-play source."""
    if not ready_next_on():
        return None
    trakt_id = str((item_information or {}).get("info", {}).get("trakt_id", ""))
    data = _read(READY, {})
    entry = data.pop(trakt_id, None)
    if entry is None:
        return None
    _write(READY, data)
    if time.time() - entry.get("ts", 0) > READY_FRESH:
        return None
    return {
        "type": "direct",
        "release_title": entry.get("release") or "",
        "url": entry["url"],
        "quality": "1080p",
        "size": "Variable",
        "info": set(),
        "source": "READY",
        "provider": "READY",
        "clear_direct": True,
    }


# ---------------------------------------------------------- buffering rescue --
LAST_SOURCE = "clearstream.last_source"


def note_resolved(source):
    """Remember what's playing, so a smaller copy can be picked later."""
    try:
        HOME.setProperty(
            LAST_SOURCE,
            json.dumps(
                {
                    "release": source.get("release_title", ""),
                    "hash": source.get("hash", ""),
                    "size": source.get("size") if isinstance(source.get("size"), (int, float)) else 0,
                    "quality": source.get("quality", ""),
                }
            ),
        )
    except Exception:
        pass


def smaller_filter(sources):
    """Sources left when asking for a smaller copy: never above 1080p, not
    the one that was struggling, and clearly smaller when sizes are known."""
    try:
        last = json.loads(HOME.getProperty(LAST_SOURCE) or "{}")
    except ValueError:
        last = {}
    cur_rank = QUALITY_RANK.get(last.get("quality"), 4)
    cap = min(3, cur_rank) if cur_rank > 1 else 1
    cur_size = last.get("size") or 0
    out = []
    for s in sources or []:
        if last.get("hash") and s.get("hash") == last["hash"]:
            continue
        if last.get("release") and s.get("release_title") == last["release"]:
            continue
        if QUALITY_RANK.get(s.get("quality"), 3) > cap:
            continue
        size = s.get("size")
        if cur_size and isinstance(size, (int, float)) and size > cur_size * 0.7:
            continue
        out.append(s)
    return out


class BufferWatch:
    """Counts loading pauses during playback (ignoring the start and seeks)."""

    WINDOW = 180
    LIMIT = 3

    def __init__(self):
        self.started = time.time()
        self.last_seek = 0
        self.caching = False
        self.events = []
        self.offered = False

    def seeked(self):
        self.last_seek = time.time()

    def tick(self, player, item_information, now=None, caching=None):
        if self.offered or not _setting_on("clear.bufferRescue"):
            return False
        now = time.time() if now is None else now
        caching = xbmc.getCondVisibility("Player.Caching") if caching is None else caching
        if caching and not self.caching:
            if now - self.started > 30 and now - self.last_seek > 10:
                self.events.append(now)
        self.caching = caching
        self.events = [t for t in self.events if now - t < self.WINDOW]
        if len(self.events) < self.LIMIT:
            return False
        self.offered = True
        if player is not None:
            threading.Thread(target=self._offer, args=(player, item_information), daemon=True).start()
        return True

    @staticmethod
    def _offer(player, item_information):
        if not xbmcgui.Dialog().yesno(
            g.ADDON_NAME,
            g.get_language_string(31300),
            nolabel=g.get_language_string(31301),
            yeslabel=g.get_language_string(31302),
            autoclose=20000,
        ):
            return
        try:
            position = int(player.getTime())
        except RuntimeError:
            return
        args = (item_information or {}).get("action_args") or {
            "trakt_id": item_information.get("info", {}).get("trakt_id"),
            "mediatype": item_information.get("info", {}).get("mediatype"),
        }
        from urllib.parse import quote

        url = (
            "plugin://plugin.video.clearstream/?action=getSources"
            f"&action_args={quote(json.dumps(args) if not isinstance(args, str) else args)}"
            f"&resume={position}&forceresumeon=true&clear_smaller=1"
        )
        xbmc.executebuiltin(f"PlayMedia({url})")


# ------------------------------------------------ audio / subtitles per show --
AV_FILE = "clear_show_av.json"
AUTO_SUBS = "clearstream.subs_auto_at"


def av_prefs():
    return _read(AV_FILE, {})


def av_apply_event(ev):
    data = av_prefs()
    key = str(ev["show"])
    if data.get(key, {}).get("at", 0) > ev.get("at", 0):
        return
    data[key] = {"audio": ev.get("audio"), "subs": ev.get("subs"), "at": ev.get("at", time.time())}
    _write(AV_FILE, data)


def _player_av():
    res = _jsonrpc_local(
        "Player.GetProperties",
        playerid=1,
        properties=["currentaudiostream", "audiostreams", "currentsubtitle", "subtitleenabled", "subtitles"],
    ) or {}
    audio = (res.get("currentaudiostream") or {}).get("language") or ""
    subs = "off"
    if res.get("subtitleenabled"):
        subs = (res.get("currentsubtitle") or {}).get("language") or "on"
    return audio, subs, res


def choose_streams(pref, props):
    """(audio index or None, subtitle action) for a saved preference."""
    audio_idx = None
    want_audio = (pref or {}).get("audio")
    if want_audio:
        current = (props.get("currentaudiostream") or {}).get("language")
        if current != want_audio:
            for a in props.get("audiostreams") or []:
                if a.get("language") == want_audio:
                    audio_idx = a.get("index")
                    break
    want_subs = (pref or {}).get("subs")
    subs_action = None
    if want_subs == "off":
        if props.get("subtitleenabled"):
            subs_action = "off"
    elif want_subs:
        for s in props.get("subtitles") or []:
            if s.get("language") == want_subs or want_subs == "on":
                subs_action = s.get("index")
                break
    return audio_idx, subs_action


class AvWatch:
    """Applies a show's saved audio/subtitles, and saves your changes."""

    def __init__(self, item_information):
        info = (item_information or {}).get("info", {})
        self.show = info.get("trakt_show_id") if info.get("mediatype") == "episode" else None
        self.baseline = None
        self.baseline_at = 0
        self.last_tick = 0
        self.started = time.time()
        self.applied = False

    def tick(self):
        if not self.show or not _setting_on("clear.rememberAv"):
            return
        now = time.time()
        if now - self.last_tick < 5 or now - self.started < 4:
            return
        self.last_tick = now
        try:
            audio, subs, props = _player_av()
        except Exception:
            return
        if not self.applied:
            self.applied = True
            pref = av_prefs().get(str(self.show))
            if pref:
                a_idx, s_act = choose_streams(pref, props)
                if a_idx is not None:
                    _jsonrpc_local("Player.SetAudioStream", playerid=1, stream=a_idx)
                if s_act == "off":
                    _jsonrpc_local("Player.SetSubtitle", playerid=1, subtitle="off")
                elif s_act is not None:
                    _jsonrpc_local("Player.SetSubtitle", playerid=1, subtitle=s_act, enable=True)
                return  # take the baseline on the next tick
        auto_at = float(HOME.getProperty(AUTO_SUBS) or 0)
        if self.baseline is None or auto_at > self.baseline_at or now - self.started < 20:
            self.baseline, self.baseline_at = (audio, subs), now
            return
        if (audio, subs) != self.baseline:
            self.baseline, self.baseline_at = (audio, subs), now
            ev = {"show": self.show, "audio": audio, "subs": subs, "at": now, "t": "show_av"}
            av_apply_event(ev)
            from resources.lib.modules import clear_sync

            clear_sync.record("show_av", show=self.show, audio=audio, subs=subs, at=now)
            g.log(f"ClearStream: remembered audio '{audio}' and subtitles '{subs}' for this show", "info")


# ----------------------------------------------------------------- sleep timer --
SLEEP = "clearstream.sleep"


def sleep_menu():
    labels = [g.get_language_string(i) for i in (31310, 31311, 31312, 31313, 31314)]
    values = ["end", 30, 60, 90, None]
    choice = xbmcgui.Dialog().select(g.get_language_string(31315), labels)
    if choice < 0:
        return
    value = values[choice]
    from resources.lib.modules import clear_features

    if value is None:
        HOME.clearProperty(SLEEP)
        HOME.clearProperty(clear_features.STOP_AFTER)
        g.notification(g.ADDON_NAME, g.get_language_string(31316), time=3000)
    elif value == "end":
        HOME.clearProperty(SLEEP)
        HOME.setProperty(clear_features.STOP_AFTER, "1")
        g.notification(g.ADDON_NAME, g.get_language_string(31317), time=3000)
    else:
        HOME.setProperty(SLEEP, str(time.time() + value * 60))
        g.notification(g.ADDON_NAME, g.get_language_string(31318).format(value), time=3000)


def sleep_due(now=None):
    raw = HOME.getProperty(SLEEP)
    if not raw:
        return False
    try:
        return (time.time() if now is None else now) >= float(raw) - 30
    except ValueError:
        return False


def fade_and_stop(player):
    """30-second fade, then stop. Pressing any button cancels it."""
    HOME.clearProperty(SLEEP)
    vol = (_jsonrpc_local("Application.GetProperties", properties=["volume"]) or {}).get("volume", 100)
    steps = 15
    for i in range(1, steps + 1):
        if xbmc.getGlobalIdleTime() < 3:
            _jsonrpc_local("Application.SetVolume", volume=vol)
            g.notification(g.ADDON_NAME, g.get_language_string(31319), time=3000)
            return
        _jsonrpc_local("Application.SetVolume", volume=max(0, int(vol * (1 - i / steps))))
        xbmc.sleep(2000)
    player.stop()
    xbmc.sleep(1500)
    _jsonrpc_local("Application.SetVolume", volume=vol)


# ------------------------------------------------------------ carry on here --
CARRY = "clear_carry_on.json"
CARRY_WINDOW = 60 * 60


def note_remote_bookmark(ev, device_id):
    """A resume point from another TV: remember the latest one."""
    try:
        pct = float(ev.get("pct") or 0)
    except (TypeError, ValueError):
        pct = 0
    if not (2 <= pct <= 92):
        return
    cur = _read(CARRY, {})
    if cur.get("ts", 0) > ev.get("ts", 0):
        return
    _write(CARRY, {"id": ev["id"], "type": ev.get("type"), "time": ev.get("time"), "pct": pct, "dev": device_id, "ts": ev.get("ts", time.time())})


def _title_for(trakt_id, mediatype):
    try:
        if mediatype == "movie":
            from resources.lib.database.trakt_sync import movies
            from resources.lib.modules.clear_features import _safe

            meta = _safe(movies.TraktSyncDatabase()._get_single_movie_meta, trakt_id) or {}
            return meta.get("info", {}).get("title", "")
        from resources.lib.database.trakt_sync import shows

        row = shows.TraktSyncDatabase().fetchone(
            """
            SELECT e.season, e.number, s.info AS show_info
            FROM episodes AS e INNER JOIN shows AS s ON s.trakt_id = e.trakt_show_id
            WHERE e.trakt_id = ?
            """,
            (int(trakt_id),),
        )
        if not row:
            return ""
        info = row.get("show_info") or {}
        name = info.get("tvshowtitle") or info.get("title") or "" if isinstance(info, dict) else ""
        return f"{name} S{int(row['season']):02d}E{int(row['number']):02d}"
    except Exception:
        return ""


def _device_name(device_id):
    try:
        from resources.lib.modules import clear_tvs

        for tv in clear_tvs.all_tvs(include_hidden=True):
            if tv["id"] == device_id:
                return tv.get("name") or ""
    except Exception:
        pass
    return ""


def offer_carry_on():
    """When ClearStream opens: offer what another TV was just watching."""
    if not _setting_on("clear.carryOn") or xbmc.Player().isPlaying():
        return
    c = _read(CARRY, {})
    if not c or c.get("offered") or time.time() - c.get("ts", 0) > CARRY_WINDOW:
        return
    try:
        from resources.lib.database.trakt_sync import bookmark

        mine = bookmark.TraktSyncDatabase().get_bookmark(c["id"]) or {}
        if mine and abs(float(mine.get("resume_time", c["time"])) - float(c["time"])) > 30:
            return  # this TV has a different position: it's been watched here since
    except Exception:
        pass
    c["offered"] = True
    _write(CARRY, c)
    title = _title_for(c["id"], c.get("type"))
    if not title:
        return
    room = _device_name(c.get("dev")) or g.get_language_string(31321)
    pos = int(float(c.get("time") or 0))
    when = f"{pos // 3600}:{(pos % 3600) // 60:02d}:{pos % 60:02d}" if pos >= 3600 else f"{pos // 60}:{pos % 60:02d}"
    if not xbmcgui.Dialog().yesno(
        g.ADDON_NAME,
        g.get_language_string(31320).format(title, room, when),
        nolabel=g.get_language_string(31301),
        yeslabel=g.get_language_string(31322),
        autoclose=30000,
    ):
        return
    from urllib.parse import quote

    args = json.dumps({"trakt_id": int(c["id"]), "mediatype": "movie" if c.get("type") == "movie" else "episode"})
    xbmc.executebuiltin(
        f"PlayMedia(plugin://plugin.video.clearstream/?action=getSources&action_args={quote(args)}&resume={pos}&forceresumeon=true)"
    )


# -------------------------------------------------------- account expiry --
EXPIRY_CHECK = "clear_expiry_check.json"
WARN_DAYS = 7


def days_left(expiry_ts, now=None):
    if not expiry_ts:
        return None
    return (float(expiry_ts) - (time.time() if now is None else now)) / 86400


def _rd_expiry():
    from resources.lib.debrid import real_debrid

    user = real_debrid.RealDebrid().get_url("user")
    exp = (user or {}).get("expiration") if isinstance(user, dict) else None
    if not exp:
        return None
    return datetime.datetime.fromisoformat(exp.replace("Z", "+00:00")).timestamp()


def _pm_expiry():
    from resources.lib.debrid import premiumize

    info = premiumize.Premiumize().account_info() or {}
    return info.get("premium_until") if isinstance(info.get("premium_until"), (int, float)) else None


def _ad_expiry():
    from resources.lib.debrid import all_debrid

    return (all_debrid.AllDebrid().get_user_info() or {}).get("premiumUntil")


def check_expiry():
    """Once a day per TV (only on a TV someone's using): warn a week before
    a debrid account runs out."""
    if not _setting_on("clear.expiryWarn"):
        return
    state = _read(EXPIRY_CHECK, {})
    today = datetime.date.today().isoformat()
    if state.get("day") == today or xbmc.getGlobalIdleTime() > 1800:
        return
    checks = []
    if g.get_bool_setting("premiumize.enabled") and g.get_setting("premiumize.token"):
        checks.append(("Premiumize", _pm_expiry))
    if g.get_bool_setting("realdebrid.enabled") and g.get_setting("rd.auth"):
        checks.append(("Real-Debrid", _rd_expiry))
    if g.get_bool_setting("alldebrid.enabled") and g.get_setting("alldebrid.apikey"):
        checks.append(("AllDebrid", _ad_expiry))
    if not checks:
        return
    _write(EXPIRY_CHECK, {"day": today})
    for name, fetch in checks:
        try:
            left = days_left(fetch())
        except Exception as e:
            g.log(f"ClearStream: {name} expiry check failed: {e}", "warning")
            continue
        if left is None:
            continue
        if left <= 0:
            xbmcgui.Dialog().notification(g.ADDON_NAME, g.get_language_string(31331).format(name), time=10000)
        elif left <= WARN_DAYS:
            xbmcgui.Dialog().notification(
                g.ADDON_NAME, g.get_language_string(31330).format(name, max(1, int(left + 0.5))), time=10000
            )
