# -*- coding: utf-8 -*-
"""More ClearStream extras.

* Next episode on show tiles ("Next: S02E05")
* Rewind a few seconds when you carry on after a pause
* "Are you still watching?" only when nobody has touched the remote
* IMDb / Rotten Tomatoes / Metacritic line at the top of the plot
* Watch together: the same thing on two TVs, kept in step
* This week: new episodes and films arriving on digital
* Source health: how fast each source is and whether it still finds anything
* Easynews account check
"""
import datetime
import json
import time

import xbmc
import xbmcgui

from resources.lib.modules.clear_features import _read, _write
from resources.lib.modules.globals import g

HOME = xbmcgui.Window(10000)


def _int_setting(key, default):
    value = g.get_setting(key)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------ next episode label --
def next_episodes(show_ids):
    """{trakt_show_id: 'S02E05'} for shows you've started, from the local
    watched list (no Trakt call). Only episodes that have aired."""
    ids = sorted({int(i) for i in show_ids if str(i).isdigit()})
    if not ids:
        return {}
    now = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
    marks = ",".join("?" * len(ids))
    try:
        from resources.lib.database.trakt_sync import shows

        rows = shows.TraktSyncDatabase().fetchall(
            f"""
            SELECT e.trakt_show_id, MIN(e.season * 10000 + e.number) AS nxt
            FROM episodes AS e
                     INNER JOIN (SELECT trakt_show_id, MAX(season * 10000 + number) AS last
                                 FROM episodes
                                 WHERE watched >= 1 AND season > 0 AND trakt_show_id IN ({marks})
                                 GROUP BY trakt_show_id) AS w ON w.trakt_show_id = e.trakt_show_id
            WHERE e.season > 0
              AND e.watched = 0
              AND e.season * 10000 + e.number > w.last
              AND e.air_date IS NOT NULL
              AND Datetime(e.air_date) <= Datetime(?)
            GROUP BY e.trakt_show_id
            """,
            tuple(ids) + (now,),
        )
    except Exception as e:
        g.log(f"ClearStream next-episode lookup failed: {e}", "warning")
        return {}
    return {int(r["trakt_show_id"]): episode_code(r["nxt"]) for r in rows or [] if r.get("nxt")}


def episode_code(packed):
    packed = int(packed)
    return f"S{packed // 10000:02d}E{packed % 10000:02d}"


# --------------------------------------------------------- score line -----
def scores_line(info):
    """'IMDb 7.8 · Rotten Tomatoes 92% · Metacritic 81', or '' if none."""
    parts = []
    try:
        imdb = float((info.get("rating.imdb") or {}).get("rating") or 0)
    except (TypeError, ValueError, AttributeError):
        imdb = 0
    if imdb > 0:
        parts.append(f"[COLOR FFF5C518]IMDb[/COLOR] {imdb:.1f}")
    rt = str(info.get("rottentomatoes_rating") or "").strip().rstrip("%")
    if rt.isdigit() and int(rt) > 0:
        parts.append(f"[COLOR FFFA6B5C]Rotten Tomatoes[/COLOR] {int(rt)}%")
    mc = str(info.get("metacritic_rating") or "").strip().split("/")[0]
    if mc.isdigit() and int(mc) > 0:
        parts.append(f"[COLOR FF66CC33]Metacritic[/COLOR] {int(mc)}")
    return "  \u00b7  ".join(parts)


def add_scores_to_plot(info):
    line = scores_line(info)
    if not line:
        return
    plot = info.get("plot") or ""
    if plot.startswith("[B]"):
        return
    info["plot"] = f"[B]{line}[/B][CR]{plot}" if plot else f"[B]{line}[/B]"


# ---------------------------------------------------- rewind after a pause --
def on_paused(player):
    player.clear_paused_at = time.time()


def on_resumed(player):
    paused_at = getattr(player, "clear_paused_at", 0)
    player.clear_paused_at = 0
    seconds = _int_setting("clear.resumeRewind", 10)
    min_pause = _int_setting("clear.resumeRewindAfter", 1) * 60
    if not paused_at or seconds <= 0 or time.time() - paused_at < max(min_pause, 3):
        return
    try:
        position = player.getTime()
        if position > seconds:
            player.seekTime(position - seconds)
    except RuntimeError:
        pass


# ------------------------------------------------- are you still watching --
STARTS = "clearstream.episodestarts"


def note_episode_start():
    try:
        starts = json.loads(HOME.getProperty(STARTS) or "[]")
    except ValueError:
        starts = []
    starts = (starts + [time.time()])[-12:]
    HOME.setProperty(STARTS, json.dumps(starts))


def reset_episode_starts():
    HOME.clearProperty(STARTS)


def passout_episodes():
    return _int_setting("clear.passoutEpisodes", 3)


def passout_on():
    return passout_episodes() > 0


def passout_due(now=None, idle=None, starts=None):
    """True when this is at least the Nth episode in a row and the remote
    hasn't been touched since the first of them started."""
    n = passout_episodes()
    if n <= 0:
        return False
    if starts is None:
        try:
            starts = json.loads(HOME.getProperty(STARTS) or "[]")
        except ValueError:
            starts = []
    if len(starts) < n:
        return False
    now = time.time() if now is None else now
    idle = xbmc.getGlobalIdleTime() if idle is None else idle
    return idle >= (now - starts[-n]) - 5


# ----------------------------------------------------------- watch together --
TOGETHER = "clearstream.together"


def _together():
    try:
        return json.loads(HOME.getProperty(TOGETHER) or "[]")
    except ValueError:
        return []


def _set_together(devices):
    if devices:
        HOME.setProperty(TOGETHER, json.dumps(devices))
    else:
        HOME.clearProperty(TOGETHER)


def together_active():
    return bool(_together())


def _rpc(device, method, timeout=2.0, **params):
    import requests

    user = g.get_setting("clear.remoteUser") or "kodi"
    pwd = g.get_setting("clear.remotePass") or ""
    r = requests.post(
        f"http://{device['ip']}:{device.get('port', 8080)}/jsonrpc",
        json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1},
        auth=(user, pwd),
        timeout=timeout,
    )
    if r.status_code == 401:
        raise PermissionError("login")
    data = r.json() or {}
    if "error" in data:
        raise IOError(data["error"].get("message", "refused"))
    return data.get("result")


def _time_obj(seconds):
    seconds = max(0, int(seconds))
    return {"hours": seconds // 3600, "minutes": (seconds % 3600) // 60, "seconds": seconds % 60, "milliseconds": 0}


def _from_time_obj(t):
    t = t or {}
    return t.get("hours", 0) * 3600 + t.get("minutes", 0) * 60 + t.get("seconds", 0) + t.get("milliseconds", 0) / 1000.0


def _guest_state(device):
    """(seconds, paused) for the guest's video player, or None."""
    players = _rpc(device, "Player.GetActivePlayers") or []
    video = [p for p in players if p.get("type") == "video"]
    if not video:
        return None
    pid = video[0]["playerid"]
    props = _rpc(device, "Player.GetProperties", playerid=pid, properties=["time", "speed"]) or {}
    return _from_time_obj(props.get("time")), props.get("speed", 1) == 0, pid


def _local_paused():
    return xbmc.getCondVisibility("Player.Paused")


def _set_local_paused(paused):
    from resources.lib.modules.clear_features import _jsonrpc_local

    _jsonrpc_local("Player.PlayPause", playerid=1, play=not paused)


def watch_together():
    """Start the film or episode playing here on another TV too, at the same
    point, and keep both in step (pause, play and skipping on either TV)."""
    from urllib.parse import quote

    from resources.lib.modules import clear_features

    dialog = xbmcgui.Dialog()
    playing = clear_features.now_playing()
    if not playing or not playing.get("action_args"):
        dialog.ok(g.ADDON_NAME, g.get_language_string(30975))
        return
    already = {d["id"] for d in _together()}
    devices = [d for d in clear_features._other_devices() if d.get("id") not in already]
    if not devices:
        dialog.ok(g.ADDON_NAME, g.get_language_string(30976))
        return
    choice = dialog.select(g.get_language_string(31020), [d.get("name", "?") for d in devices])
    if choice < 0:
        return
    guest = devices[choice]
    player = xbmc.Player()
    _set_local_paused(True)
    position = int(player.getTime())
    url = (
        "plugin://plugin.video.clearstream/?action=getSources"
        f"&action_args={quote(json.dumps(playing['action_args']))}"
        f"&resume={position}&forceresumeon=true"
    )
    progress = xbmcgui.DialogProgress()
    progress.create(g.ADDON_NAME, g.get_language_string(31021).format(guest.get("name", "")))
    try:
        _rpc(guest, "Player.Open", timeout=8, item={"file": url})
        state = None
        for i in range(240):  # up to 2 minutes for the other TV to find a source
            if progress.iscanceled():
                return
            progress.update(min(99, i // 2))
            xbmc.sleep(500)
            try:
                state = _guest_state(guest)
            except Exception:
                state = None
            if state and state[0] > 1:
                break
        if not state:
            dialog.ok(g.ADDON_NAME, g.get_language_string(31022).format(guest.get("name", "")))
            return
        _, _, pid = state
        here = int(player.getTime())
        _rpc(guest, "Player.PlayPause", playerid=pid, play=False)
        _rpc(guest, "Player.Seek", playerid=pid, value={"time": _time_obj(here)})
        xbmc.sleep(800)
        _rpc(guest, "Player.PlayPause", playerid=pid, play=True)
        _set_local_paused(False)
        _set_together(_together() + [{"id": guest["id"], "name": guest.get("name", ""), "ip": guest["ip"], "port": guest.get("port", 8080)}])
        g.notification(g.ADDON_NAME, g.get_language_string(31023).format(guest.get("name", "")), time=4000)
    except PermissionError:
        dialog.ok(g.ADDON_NAME, g.get_language_string(30979))
    except Exception as e:
        g.log(f"ClearStream: watch together with {guest.get('name')} failed: {e}", "warning")
        dialog.ok(g.ADDON_NAME, g.get_language_string(30980).format(guest.get("name", "")))
    finally:
        progress.close()
        if _local_paused() and not together_active():
            _set_local_paused(False)


class TogetherSync:
    """Runs inside the playing TV's player loop while watching together."""

    def __init__(self):
        self.last_tick = 0
        self.last_drift_check = 0
        self.last_push = 0
        self.host_paused = None

    def tick(self, player):
        if time.time() - self.last_tick < 2:
            return
        self.last_tick = time.time()
        guests = _together()
        if not guests:
            return
        paused = _local_paused()
        try:
            here = player.getTime()
        except RuntimeError:
            return
        if self.host_paused is None:
            self.host_paused = paused
        if paused != self.host_paused:
            self.host_paused = paused
            self.last_push = time.time()
            self._each(guests, lambda d, s: _rpc(d, "Player.PlayPause", playerid=s[2], play=not paused))
            return
        drift_due = time.time() - self.last_drift_check > 10
        for guest in guests:
            try:
                state = _guest_state(guest)
            except Exception:
                continue
            if not state:
                continue
            g_time, g_paused, pid = state
            if g_paused != paused and time.time() - self.last_push > 4:
                # Someone pressed pause/play on the other TV: follow it.
                self.host_paused = g_paused
                self.last_push = time.time()
                _set_local_paused(g_paused)
                others = [d for d in guests if d["id"] != guest["id"]]
                self._each(others, lambda d, s: _rpc(d, "Player.PlayPause", playerid=s[2], play=not g_paused))
                return
            if drift_due and not paused and abs(g_time - here) > 3 and self._same_item(guest, pid):
                _rpc(guest, "Player.Seek", playerid=pid, value={"time": _time_obj(here + 1)})
        if drift_due:
            self.last_drift_check = time.time()

    @staticmethod
    def _same_item(guest, pid):
        """Both TVs on the same episode? (Never line up different episodes.)"""
        from resources.lib.modules.clear_features import now_playing

        mine = now_playing() or {}
        if mine.get("mediatype") != "episode":
            return True
        try:
            item = (_rpc(guest, "Player.GetItem", playerid=pid, properties=["season", "episode"]) or {}).get("item", {})
        except Exception:
            return False
        return (item.get("season"), item.get("episode")) == (mine.get("season"), mine.get("episode"))

    def seeked(self, player):
        guests = _together()
        if not guests:
            return
        try:
            here = player.getTime()
        except RuntimeError:
            return
        self.last_push = time.time()

        def _seek(d, s):
            if self._same_item(d, s[2]):
                _rpc(d, "Player.Seek", playerid=s[2], value={"time": _time_obj(here + 1)})

        self._each(guests, _seek)

    @staticmethod
    def _each(guests, fn):
        for guest in guests:
            try:
                state = _guest_state(guest)
                if state:
                    fn(guest, state)
            except Exception as e:
                g.log(f"ClearStream together: {guest.get('name')} didn't respond: {e}", "debug")


def together_stopped_by_user():
    """You stopped watching on the main TV: stop the other TVs too."""
    guests = _together()
    _set_together([])
    for guest in guests:
        try:
            state = _guest_state(guest)
            if state:
                _rpc(guest, "Player.Stop", playerid=state[2])
        except Exception:
            continue


def stop_watching_together():
    _set_together([])
    g.notification(g.ADDON_NAME, g.get_language_string(31024), time=3000)


# ---------------------------------------------------------------- this week --
def calendar_menu():
    g.add_directory_item(
        g.get_language_string(31031),
        action="clearCalendarEpisodes",
        description=g.get_language_string(31032),
        menu_item=g.create_icon_dict("shows_calendar", g.ICONS_PATH),
    )
    g.add_directory_item(
        g.get_language_string(31033),
        action="clearCalendarFilms",
        description=g.get_language_string(31034),
        menu_item=g.create_icon_dict("movies_calendar", g.ICONS_PATH),
    )
    g.close_directory(g.CONTENT_MENU)


def _week_window():
    today = datetime.date.today()
    return today - datetime.timedelta(days=1), today + datetime.timedelta(days=7)


def calendar_episodes():
    """Episodes of shows you watch, from yesterday to a week ahead,
    soonest first, each with its day and time."""
    from resources.lib.modules.list_builder import ListBuilder

    start, end = _week_window()
    items = []
    if g.get_setting("trakt.auth"):
        try:
            from resources.lib.indexers.trakt import TraktAPI

            items = TraktAPI().get_json(
                f"calendars/my/shows/{start.isoformat()}/{(end - start).days}", extended="full", pull_all=True
            ) or []
        except Exception as e:
            g.log(f"ClearStream calendar: Trakt failed, using local list: {e}", "warning")
            items = []
    if not items:
        try:
            from resources.lib.database.trakt_sync import shows

            rows = shows.TraktSyncDatabase().fetchall(
                """
                SELECT e.trakt_id, e.trakt_show_id, e.air_date
                FROM episodes AS e
                         INNER JOIN shows AS s ON s.trakt_id = e.trakt_show_id
                WHERE s.watched_episodes > 0
                  AND e.season > 0
                  AND e.air_date IS NOT NULL
                  AND Date(e.air_date) >= Date(?)
                  AND Date(e.air_date) <= Date(?)
                ORDER BY e.air_date
                """,
                (start.isoformat(), end.isoformat()),
            )
            items = [{"trakt_id": r["trakt_id"], "trakt_show_id": r["trakt_show_id"], "first_aired": r["air_date"]} for r in rows or []]
        except Exception as e:
            g.log(f"ClearStream calendar: local lookup failed: {e}", "warning")
    items = sorted(items, key=lambda i: i.get("first_aired") or i.get("air_date") or "")
    if not items:
        g.notification(g.ADDON_NAME, g.get_language_string(31035), time=4000)
        g.cancel_directory()
        return
    ListBuilder().mixed_episode_builder(items, prepend_date=True, no_paging=True, hide_unaired=False, hide_watched=False)


def _digital_trakt_ids(limit=40):
    """Films released to buy/rent online in the UK in the last week or the
    week ahead (TMDb), as Trakt IDs. Cached for the day."""
    cache = _read("clear_digital.json", {})
    today = datetime.date.today().isoformat()
    if cache.get("day") == today and cache.get("ids"):
        return cache["ids"]
    from concurrent.futures import ThreadPoolExecutor

    from resources.lib.indexers.tmdb import TMDBAPI
    from resources.lib.indexers.trakt import TraktAPI

    start = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
    end = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()
    tmdb = TMDBAPI()
    tmdb_ids = []
    for page in (1, 2):
        r = tmdb.get(
            "discover/movie",
            region="GB",
            with_release_type="4",
            sort_by="popularity.desc",
            include_adult="false",
            page=page,
            **{"release_date.gte": start, "release_date.lte": end},
        )
        tmdb_ids += [m["id"] for m in ((r.json() if r is not None else {}) or {}).get("results", [])]
    trakt = TraktAPI()

    def _to_trakt(tid):
        try:
            res = trakt.get(f"search/tmdb/{tid}", type="movie")
            data = res.json() if res is not None else []
            return data[0]["movie"]["ids"]["trakt"] if data else None
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = [i for i in pool.map(_to_trakt, tmdb_ids[:limit]) if i]
    if ids:
        _write("clear_digital.json", {"day": today, "ids": ids})
    return ids or cache.get("ids", [])


def calendar_films():
    from concurrent.futures import ThreadPoolExecutor

    from resources.lib.database.trakt_sync import movies
    from resources.lib.modules.clear_features import _safe
    from resources.lib.modules.list_builder import ListBuilder

    ids = _digital_trakt_ids()
    db = movies.TraktSyncDatabase()
    with ThreadPoolExecutor(max_workers=6) as pool:
        objs = [o for o in pool.map(lambda i: _safe(db._get_single_movie_meta, i), ids) if o]
    if not objs:
        g.notification(g.ADDON_NAME, g.get_language_string(31036), time=4000)
        g.cancel_directory()
        return
    ListBuilder().movie_menu_builder(objs, no_paging=True, hide_watched=False, hide_unaired=True)


# --------------------------------------------------------- home screen rows --
def widgets_menu():
    """Lists that work as home-screen rows in skins that let you add
    add-on widgets (Arctic Fuse 2, Arctic Horizon 2, Aeon Nox: SiLVO...)."""
    rows = [
        (31041, {"action": "showsNextUp"}, "shows_progress"),
        (30938, {"action": "clearContinue"}, "movies_progress"),
        (31031, {"action": "clearCalendarEpisodes"}, "shows_calendar"),
        (31033, {"action": "clearCalendarFilms"}, "movies_calendar"),
        (30940, {"action": "familyWatchlist"}, "list_liked"),
        (31042, {"action": "genericEndpoint", "mediatype": "movies", "endpoint": "trending"}, "movies_trending"),
        (31043, {"action": "genericEndpoint", "mediatype": "shows", "endpoint": "trending"}, "shows_trending"),
    ]
    for label, params, icon in rows:
        g.add_directory_item(
            g.get_language_string(label),
            description=g.get_language_string(31044),
            menu_item=g.create_icon_dict(icon, g.ICONS_PATH),
            **params,
        )
    g.close_directory(g.CONTENT_MENU)


# ------------------------------------------------------------ source health --
STATS_FILE = "clear_provider_stats.json"
KEEP_RUNS = 20


def record_scrape(stats, unfinished, now=None):
    """stats: {NAME: (seconds, results or None)}; unfinished: names still
    running when the search ended (counted as timed out)."""
    now = time.time() if now is None else now
    data = _read(STATS_FILE, {})
    for name, (secs, found) in stats.items():
        runs = data.setdefault(name, [])
        runs.append([int(now), round(float(secs), 1), -1 if found is None else int(found)])
        data[name] = runs[-KEEP_RUNS:]
    for name in unfinished:
        if name in stats or name == "Cloud Inspection":
            continue
        runs = data.setdefault(name, [])
        runs.append([int(now), -1, -2])
        data[name] = runs[-KEEP_RUNS:]
    _write(STATS_FILE, data)


def summarise(data):
    """Rows of (name, avg_seconds, found_rate, timeouts, dead) sorted worst first."""
    rows = []
    for name, runs in data.items():
        if not runs:
            continue
        timed = [r[1] for r in runs if r[1] >= 0]
        avg = sum(timed) / len(timed) if timed else None
        finished = [r for r in runs if r[2] >= 0]
        found_rate = (sum(1 for r in finished if r[2] > 0) / len(finished)) if finished else 0.0
        timeouts = sum(1 for r in runs if r[2] == -2)
        last5 = runs[-5:]
        dead = len(last5) >= 5 and all(r[2] <= 0 for r in last5)
        rows.append((name, avg, found_rate, timeouts, dead))
    rows.sort(key=lambda r: (not r[4], r[2], -(r[1] or 99)))
    return rows


def provider_health():
    dialog = xbmcgui.Dialog()
    data = _read(STATS_FILE, {})
    rows = summarise(data)
    if not rows:
        dialog.ok(g.ADDON_NAME, g.get_language_string(31061))
        return
    lines = [g.get_language_string(31062), ""]
    for name, avg, rate, timeouts, dead in rows:
        if dead:
            flag = "[COLOR FFFF6B6B]" + g.get_language_string(31063) + "[/COLOR]"
        elif avg is not None and avg > 10:
            flag = "[COLOR FFFFC857]" + g.get_language_string(31064) + "[/COLOR]"
        else:
            flag = "[COLOR FF7FE0A0]" + g.get_language_string(31065) + "[/COLOR]"
        speed = f"{avg:.1f}s" if avg is not None else "-"
        extra = f", {timeouts} timed out" if timeouts else ""
        lines.append(f"[B]{name}[/B]  {flag}   {speed} avg, found results {int(rate * 100)}% of the time{extra}")
    dialog.textviewer(g.get_language_string(31060), "\n".join(lines))

    dead = [r[0] for r in rows if r[4]]
    if not dead:
        return
    from resources.lib.database.providerCache import ProviderCache

    cache = ProviderCache()
    installed = {
        p["provider_name"].upper(): p for p in cache.get_providers() or [] if p.get("status") == "enabled"
    }
    switchable = [n for n in dead if n in installed]
    if switchable and dialog.yesno(
        g.ADDON_NAME, g.get_language_string(31066).format(len(switchable), ", ".join(switchable))
    ):
        for name in switchable:
            p = installed[name]
            cache.adjust_provider_status(p["provider_name"], p["package"], "disabled")
        for name in switchable:
            data.pop(name, None)
        _write(STATS_FILE, data)
        g.notification(g.ADDON_NAME, g.get_language_string(31067).format(len(switchable)), time=4000)
    if "COCOSCRAPERS" in dead:
        dialog.ok(g.ADDON_NAME, g.get_language_string(31068))


# ------------------------------------------------------------------ easynews --
def easynews_check():
    from resources.lib.modules.clear_scrapers import easynews

    ok, why = easynews.check_account()
    msg = {"ok": 31008, "missing": 31009, "login": 31010, "network": 31011}[why if not ok else "ok"]
    xbmcgui.Dialog().ok("Easynews", g.get_language_string(msg))
