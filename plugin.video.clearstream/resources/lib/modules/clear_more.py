# -*- coding: utf-8 -*-
"""More ClearStream extras.

* Next episode on show tiles ("Next: S02E05")
* Rewind a few seconds when you carry on after a pause
* "Are you still watching?" only when nobody has touched the remote
* IMDb / Rotten Tomatoes / Metacritic line at the top of the plot
* Watch together: the same thing on two or more TVs, kept in step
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


# --------------------------------------------------- hide the source details --
def sources_masked():
    """Netflix-style: hide file names, sizes and where the stream came from
    while it starts. The source list (Choose source / Settings) still shows
    everything for anyone who goes looking."""
    return str(g.get_setting("clear.hideSourceDetails")).lower() != "false"


def friendly_title(item_information):
    info = (item_information or {}).get("info", {})
    if info.get("mediatype") == "episode" and info.get("tvshowtitle"):
        try:
            return f"{info['tvshowtitle']}  \u00b7  S{int(info['season']):02d}E{int(info['episode']):02d}"
        except (KeyError, TypeError, ValueError):
            return info["tvshowtitle"]
    return info.get("title", "")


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
    from resources.lib.modules import clear_tvs

    return clear_tvs.rpc(device, method, timeout=timeout, **params)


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


SHOW_VIDEO = "clearstream.show_video"


def show_video(close_dialogs=False, wait=8):
    """Go from the menu back to what is playing on this TV, full screen.
    Kodi won't leave a menu while a dialog is open, so wait for it to go."""
    monitor = xbmc.Monitor()
    end = time.time() + wait
    while time.time() < end:
        if not xbmc.getCondVisibility("Player.HasVideo"):
            return False
        if xbmc.getCondVisibility("Window.IsVisible(fullscreenvideo)"):
            return True
        if not xbmc.getCondVisibility("System.HasModalDialog"):
            xbmc.executebuiltin("ActivateWindow(fullscreenvideo)")
        elif close_dialogs:
            xbmc.executebuiltin("Dialog.Close(all,true)")
        if monitor.waitForAbort(0.4):
            return False
    return False


def show_video_if_sent():
    """This TV was asked to play by another TV: show the picture, whatever
    menu was open here."""
    if not HOME.getProperty(SHOW_VIDEO):
        return
    HOME.clearProperty(SHOW_VIDEO)
    show_video(close_dialogs=True)


def _local_paused():
    return xbmc.getCondVisibility("Player.Paused")


def _set_local_paused(paused):
    from resources.lib.modules.clear_features import _jsonrpc_local

    _jsonrpc_local("Player.PlayPause", playerid=1, play=not paused)


def watch_together():
    """Start the film or episode playing here on other TVs too, at the same
    point, and keep them in step (pause, play or stop on any of them)."""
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
    from resources.lib.modules import clear_tvs

    chosen = dialog.multiselect(g.get_language_string(31020), [clear_tvs.describe(d) for d in devices])
    if chosen:
        _start_together(playing, [devices[i] for i in chosen])


def _start_together(playing, guests):
    """Open what is playing here on the guests, wait for them to be ready,
    then let every TV go from the same point."""
    from urllib.parse import quote

    dialog = xbmcgui.Dialog()
    player = xbmc.Player()
    _set_local_paused(True)
    names = ", ".join(d.get("name") or "?" for d in guests)
    started = []
    problems = []
    progress = xbmcgui.DialogProgress()
    progress.create(g.ADDON_NAME, g.get_language_string(31021).format(names))
    try:
        position = int(player.getTime())
        url = (
            "plugin://plugin.video.clearstream/?action=getSources"
            f"&action_args={quote(json.dumps(playing['action_args']))}"
            f"&resume={position}&forceresumeon=true&fromtv=true"
        )
        waiting = []
        for guest in guests:
            try:
                _stop_guest_video(guest)
                _rpc(guest, "Player.Open", timeout=8, item={"file": url})
                waiting.append(guest)
            except PermissionError:
                problems.append(g.get_language_string(30979))
            except Exception as e:
                g.log(f"ClearStream: watch together with {guest.get('name')} failed: {e}", "warning")
                problems.append(g.get_language_string(30980).format(guest.get("name", "")))
        ready = []  # (guest, player id), paused until every TV is there
        end = time.time() + 120  # up to 2 minutes to find a source
        while waiting and time.time() < end and not progress.iscanceled():
            if not player.isPlayingVideo():
                break
            progress.update(max(0, min(99, int(100 - (end - time.time()) / 1.2))))
            xbmc.sleep(500)
            for guest in list(waiting):
                try:
                    state = _guest_state(guest)
                    if state and state[0] > 1:
                        _rpc(guest, "Player.PlayPause", playerid=state[2], play=False)
                        ready.append((guest, state[2]))
                        waiting.remove(guest)
                except Exception:
                    continue
        if not player.isPlayingVideo():  # stopped here while the others were getting ready
            for guest, pid in ready:
                _quietly(guest, "Player.Stop", playerid=pid)
            return
        if not progress.iscanceled():
            problems += [g.get_language_string(31022).format(d.get("name", "")) for d in waiting]
        here = int(player.getTime())
        for guest, pid in ready:
            _quietly(guest, "Player.Seek", playerid=pid, value={"time": _time_obj(here)})
        if ready:
            xbmc.sleep(800)
        for guest, pid in ready:
            if _quietly(guest, "Player.PlayPause", playerid=pid, play=True):
                started.append(guest)
            else:
                problems.append(g.get_language_string(30980).format(guest.get("name", "")))
        if started:
            _set_local_paused(False)
            keep = ("id", "name", "ip", "port", "user", "pass")
            _set_together(_together() + [{k: d.get(k) for k in keep if d.get(k)} for d in started])
    except Exception as e:
        g.log(f"ClearStream: watch together failed: {e}", "warning")
        problems.append(g.get_language_string(30980).format(names))
    finally:
        progress.close()
        if player.isPlayingVideo() and _local_paused():
            _set_local_paused(False)
    if started:
        names = ", ".join(d.get("name") or "?" for d in started)
        g.notification(g.ADDON_NAME, g.get_language_string(31023).format(names), time=4000)
    if problems:
        dialog.ok(g.ADDON_NAME, "[CR]".join(dict.fromkeys(problems)))
    if started:
        show_video()


def _quietly(guest, method, **params):
    try:
        _rpc(guest, method, **params)
        return True
    except Exception as e:
        g.log(f"ClearStream together: {guest.get('name')} {method}: {e}", "warning")
        return False


def _stop_guest_video(guest):
    """Something else on that TV would look as if ours had already started."""
    state = _guest_state(guest)
    if not state:
        return
    _rpc(guest, "Player.Stop", playerid=state[2])
    for _ in range(10):
        xbmc.sleep(500)
        if not _guest_state(guest):
            break
    xbmc.sleep(1000)


# Long-press > Watch together on other TVs: choose the TVs first, then it
# starts here, and on the others as soon as the picture is up.
PENDING = "clearstream.together_pending"


def _same_args(a, b):
    a, b = a or {}, b or {}
    return bool(a.get("trakt_id")) and all(str(a.get(k)) == str(b.get(k)) for k in ("trakt_id", "mediatype"))


def _pending():
    try:
        return json.loads(HOME.getProperty(PENDING) or "{}")
    except ValueError:
        return {}


def forget_pending_together():
    HOME.clearProperty(PENDING)


def watch_item_together(action_args):
    from urllib.parse import quote

    from resources.lib.modules import clear_features
    from resources.lib.modules import clear_tvs

    if not action_args:
        return
    playing = clear_features.now_playing()
    if playing and not _same_args(playing.get("action_args"), action_args):
        playing = None
    already = {d["id"] for d in _together()} if playing else set()
    devices = [d for d in clear_features._other_devices() if d.get("id") not in already]
    dialog = xbmcgui.Dialog()
    if not devices:
        dialog.ok(g.ADDON_NAME, g.get_language_string(30976))
        return
    chosen = dialog.multiselect(g.get_language_string(31020), [clear_tvs.describe(d) for d in devices])
    if not chosen:
        return
    guests = [devices[i] for i in chosen]
    if playing:  # it's already on here: just bring the others in
        _start_together(playing, guests)
        return
    HOME.setProperty(PENDING, json.dumps({"action_args": action_args, "guests": guests, "at": time.time()}))
    url = (
        "plugin://plugin.video.clearstream/?action=getSources"
        f"&action_args={quote(json.dumps(action_args))}&forceresumecheck=true"
    )
    xbmc.executebuiltin(f"PlayMedia({url})")


def playing_started(item_information, offset=None):
    """The player calls this once the picture is up (and moved to the resume
    point). Runs the rest on its own: the player loop must carry on."""
    pending = _pending()
    if not pending:
        return
    wanted = _same_args((item_information or {}).get("action_args"), pending.get("action_args"))
    if not wanted or time.time() - pending.get("at", 0) > 900:
        forget_pending_together()
        return
    pending["offset"] = float(offset or 0)
    HOME.setProperty(PENDING, json.dumps(pending))
    xbmc.executebuiltin("RunPlugin(plugin://plugin.video.clearstream/?action=clearTogetherStart)")


def start_pending_together():
    from resources.lib.modules import clear_features

    pending = _pending()
    forget_pending_together()
    playing = clear_features.now_playing()
    if not pending.get("guests") or not playing or not _same_args(playing.get("action_args"), pending["action_args"]):
        return
    player = xbmc.Player()
    for _ in range(20):  # let the jump to the resume point land first
        if not player.isPlayingVideo():
            return
        if player.getTime() > max(0.5, pending.get("offset", 0) - 15):
            break
        xbmc.sleep(500)
    _start_together(playing, pending["guests"])


class TogetherSync:
    """Runs inside the playing TV's player loop while watching together."""

    def __init__(self):
        self.last_tick = 0
        self.last_drift_check = 0
        self.last_push = 0
        self.host_paused = None
        self.agreed = {}  # TV id: the pause state it was last known to share with us
        self.quiet_until = {}  # TVs that didn't answer are left alone for a bit

    def _push_pause(self, guest, pid, paused):
        try:
            _rpc(guest, "Player.PlayPause", playerid=pid, play=not paused)
            self.agreed[guest["id"]] = paused
        except Exception as e:
            g.log(f"ClearStream together: {guest.get('name')} missed a pause/play: {e}", "debug")

    def _states(self, guests):
        """[(guest, state)] for the TVs that answer; state None = nothing playing."""
        out = []
        for guest in guests:
            if time.time() < self.quiet_until.get(guest["id"], 0):
                continue
            try:
                out.append((guest, _guest_state(guest)))
            except Exception:
                self.quiet_until[guest["id"]] = time.time() + 10
        return out

    def tick(self, player):
        """Pause, play or stop on any of the TVs goes for all of them."""
        if time.time() - self.last_tick < 1:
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
        states = self._states(guests)
        for guest, state in states:
            if not state and _stopped_by_hand(guest):
                g.notification(g.ADDON_NAME, g.get_language_string(31350).format(guest.get("name", "")), time=4000)
                together_stopped_by_user()
                player.stop()
                return
        states = [(guest, state) for guest, state in states if state]
        if self.host_paused is None:
            self.host_paused = paused
        if paused != self.host_paused:  # pressed on this TV
            self.host_paused = paused
            self.last_push = time.time()
            for guest, state in states:
                self._push_pause(guest, state[2], paused)
            return
        settled = time.time() - self.last_push > 1.5
        drift_due = time.time() - self.last_drift_check > 10
        for guest, (g_time, g_paused, pid) in states:
            if g_paused == paused:
                self.agreed[guest["id"]] = paused
            elif settled and self.agreed.get(guest["id"]) == paused:
                # It was in step with us, so somebody pressed pause/play there.
                self.host_paused = g_paused
                self.last_push = time.time()
                self.agreed[guest["id"]] = g_paused
                _set_local_paused(g_paused)
                for other, state in states:
                    if other["id"] != guest["id"]:
                        self._push_pause(other, state[2], g_paused)
                return
            elif settled:  # it missed ours
                self._push_pause(guest, pid, paused)
                continue
            if drift_due and not paused and abs(g_time - here) > 3 and self._same_item(guest, pid):
                _quietly(guest, "Player.Seek", playerid=pid, value={"time": _time_obj(here + 1)})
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


# Set on a TV when somebody stops what's on (not when it ends or changes to
# the next episode). The TV that started Watch together reads it from there.
STOPPED = "clearstream.stopped_by_hand"


def note_stopped():
    HOME.setProperty(STOPPED, "1")


def forget_stopped():
    HOME.clearProperty(STOPPED)


def _stopped_by_hand(guest):
    label = f"Window(Home).Property({STOPPED})"
    try:
        for _ in range(2):  # twice, in case it is only changing to something else
            if (_rpc(guest, "XBMC.GetInfoLabels", labels=[label]) or {}).get(label) != "1":
                return False
            xbmc.sleep(400)
        return not _guest_state(guest)
    except Exception:
        return False


def together_stopped_by_user():
    """Somebody stopped watching: stop the other TVs too."""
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
    entries = [
        (31030, {"action": "clearCalendarEpisodes", "start": "-1", "days": "8"}, 31032, "shows_calendar"),
        (31090, {"action": "clearCalendarEpisodes", "start": "0", "days": "30", "paged": "0"}, 31091, "shows_calendar"),
        (31033, {"action": "clearCalendarFilms"}, 31034, "movies_calendar"),
        (31092, {"action": "clearReminders"}, 31093, "shows_progress"),
    ]
    for label, params, desc, icon in entries:
        g.add_directory_item(
            g.get_language_string(label),
            description=g.get_language_string(desc),
            menu_item=g.create_icon_dict(icon, g.ICONS_PATH),
            **params,
        )
    g.close_directory(g.CONTENT_MENU)


def _utc(value):
    """'2026-12-19T21:00:00.000Z' -> naive UTC datetime (or None)."""
    if not value:
        return None
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "").split("+")[0][:19])
    except ValueError:
        return None


def _local(utc_dt):
    try:
        from resources.lib.common import tools

        return tools.parse_datetime(g.utc_to_local(utc_dt.strftime("%Y-%m-%dT%H:%M:%S")), False)
    except Exception:
        return utc_dt


def day_heading(day, today):
    delta = (day - today).days
    if delta == 0:
        name = g.get_language_string(31094)
    elif delta == 1:
        name = g.get_language_string(31095)
    elif delta == -1:
        name = g.get_language_string(31096)
    else:
        name = day.strftime("%A")
    return f"{name}  \u00b7  {day.strftime('%d %b').lstrip('0')}"


def _calendar_items(start, end):
    """Episodes airing between two dates (inclusive), each with 'first_aired'."""
    items = []
    if g.get_setting("trakt.auth"):
        try:
            from resources.lib.indexers.trakt import TraktAPI

            days = min(33, (end - start).days + 1)
            items = TraktAPI().get_json(
                f"calendars/my/shows/{start.isoformat()}/{days}", extended="full", pull_all=True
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
                ((start - datetime.timedelta(days=1)).isoformat(), (end + datetime.timedelta(days=1)).isoformat()),
            )
            items = [
                {"trakt_id": r["trakt_id"], "trakt_show_id": r["trakt_show_id"], "first_aired": r["air_date"]}
                for r in rows or []
            ]
        except Exception as e:
            g.log(f"ClearStream calendar: local lookup failed: {e}", "warning")
    return items


def _trakt_id_from_url(url):
    from urllib.parse import parse_qsl

    try:
        args = dict(parse_qsl(url.split("?", 1)[1])).get("action_args", "")
        data = json.loads(args)
        if isinstance(data, str):
            data = json.loads(data)
        return int(data.get("trakt_id"))
    except (ValueError, TypeError, AttributeError, IndexError):
        return None


def group_by_day(items, start, end):
    """[(day, [(local_time, item), ...]), ...] for days start..end, soonest first."""
    days = {}
    for item in items:
        aired = _utc(item.get("first_aired") or item.get("air_date"))
        if not aired:
            continue
        local = _local(aired)
        if start <= local.date() <= end:
            days.setdefault(local.date(), []).append((local, item))
    return [(d, sorted(days[d], key=lambda x: x[0])) for d in sorted(days)]


def calendar_episodes(start_offset=-1, days=8, paged=True):
    """Episodes of shows you watch under a heading for each day, with
    'Next week' at the bottom. Upcoming ones can be set to remind you."""
    import xbmcplugin

    from resources.lib.modules.list_builder import ListBuilder

    today = datetime.date.today()
    start = today + datetime.timedelta(days=start_offset)
    end = start + datetime.timedelta(days=days - 1)
    grouped = group_by_day(_calendar_items(start, end), start, end)
    wanted = [item for _day, rows in grouped for _t, item in rows]

    built = []
    if wanted:
        from resources.lib.database.trakt_sync import shows

        db_items = shows.TraktSyncDatabase().get_mixed_episode_list(wanted, hide_unaired=False, hide_watched=False)
        if db_items:
            built = ListBuilder()._common_menu_builder(
                db_items,
                g.CONTENT_EPISODE,
                "getSources",
                is_folder=False,
                is_playable=True,
                mixed_list=True,
                prepend_date="time",
                no_paging=True,
                smart_play=True,
            ) or []
    by_id = {}
    for entry in built:
        trakt_id = _trakt_id_from_url(entry[0])
        if trakt_id is not None:
            by_id[trakt_id] = entry

    reminders = load_reminders()
    now_utc = datetime.datetime.utcnow()
    out = []
    if paged and start_offset > 0:
        previous = start_offset - 7
        out.append(_calendar_link(31098, previous if previous > 0 else -1, "shows_calendar"))
    for day, rows in grouped:
        entries = []
        for _local_time, item in rows:
            entry = by_id.get(int(item.get("trakt_id") or 0))
            if not entry:
                continue
            aired = _utc(item.get("first_aired") or item.get("air_date"))
            if aired and aired > now_utc:
                _add_reminder_option(entry[1], int(item["trakt_id"]), str(int(item["trakt_id"])) in reminders)
            entries.append(entry)
        if entries:
            out.append(_heading(day_heading(day, today)))
            out.extend(entries)
    if not any(e for e in out if "clearNoop" not in e[0] and "clearCalendarEpisodes" not in e[0]):
        out.append(_heading(g.get_language_string(31035)))
    if paged and start_offset + days < 35:
        out.append(_calendar_link(31097, start_offset + days, "shows_calendar"))
    xbmcplugin.addDirectoryItems(g.PLUGIN_HANDLE, out, len(out))
    g.close_directory(g.CONTENT_EPISODE)


def _heading(label):
    return g.add_directory_item(
        f"[B][COLOR FFB45CFF]{label}[/COLOR][/B]",
        action="clearNoop",
        is_folder=False,
        bulk_add=True,
        menu_item=g.create_icon_dict("shows_calendar", g.ICONS_PATH),
    )


def _calendar_link(label, start_offset, icon):
    return g.add_directory_item(
        g.get_language_string(label),
        action="clearCalendarEpisodes",
        start=str(start_offset),
        days="7" if start_offset >= 0 else "8",
        bulk_add=True,
        menu_item=g.create_icon_dict(icon, g.ICONS_PATH),
    )


# ---------------------------------------------------------------- reminders --
REMINDERS = "clear_reminders.json"


def load_reminders():
    return _read(REMINDERS, {})


def reminder_apply(event):
    """rem_add / rem_del, from this TV or another one."""
    rem = load_reminders()
    key = str(event["id"])
    cur = rem.get(key)
    if event["t"] == "rem_add":
        if not cur or cur.get("at", 0) <= event.get("at", 0):
            rem[key] = {k: event.get(k) for k in ("title", "code", "air", "at")}
    elif cur and cur.get("at", 0) <= event.get("at", 0):
        rem.pop(key, None)
    _write(REMINDERS, rem)


def _add_reminder_option(listitem, trakt_id, is_set):
    label = g.get_language_string(31101 if is_set else 31100)
    url = f"plugin://plugin.video.clearstream/?action=clearRemind&id={trakt_id}"
    listitem.addContextMenuItems([(label, f"RunPlugin({url})")])
    if is_set:
        listitem.setLabel(f"{listitem.getLabel()}  [COLOR FFFFC857]{g.get_language_string(31102)}[/COLOR]")


def toggle_reminder(trakt_id):
    from resources.lib.database.trakt_sync import shows
    from resources.lib.modules import clear_sync

    key = str(trakt_id)
    rem = load_reminders()
    ev = {"id": int(trakt_id), "at": time.time()}
    if key in rem:
        ev["t"] = "rem_del"
        reminder_apply(ev)
        clear_sync.record("rem_del", **{k: v for k, v in ev.items() if k != "t"})
        g.notification(g.ADDON_NAME, g.get_language_string(31103), time=3000)
    else:
        row = shows.TraktSyncDatabase().fetchone(
            """
            SELECT e.season, e.number, e.air_date, s.info AS show_info
            FROM episodes AS e INNER JOIN shows AS s ON s.trakt_id = e.trakt_show_id
            WHERE e.trakt_id = ?
            """,
            (int(trakt_id),),
        )
        if not row or not row.get("air_date"):
            g.notification(g.ADDON_NAME, g.get_language_string(31104), time=3000)
            return
        info = row.get("show_info") or {}
        ev.update(
            t="rem_add",
            title=(info.get("tvshowtitle") or info.get("title") or "") if isinstance(info, dict) else "",
            code=f"S{int(row['season']):02d}E{int(row['number']):02d}",
            air=str(row["air_date"]),
        )
        reminder_apply(ev)
        clear_sync.record("rem_add", **{k: v for k, v in ev.items() if k != "t"})
        g.notification(g.ADDON_NAME, g.get_language_string(31105).format(ev["title"], ev["code"]), time=3000)
    g.container_refresh()


def due_reminders(rem, now_utc):
    return [(k, v) for k, v in rem.items() if (_utc(v.get("air")) or now_utc) <= now_utc]


def check_reminders():
    """Run by the background service. When a reminded episode is out: a
    'Watch it now?' question on a TV someone's using (nothing playing),
    otherwise a quiet notice. Each TV tells its own viewers."""
    rem = load_reminders()
    if not rem:
        return
    now_utc = datetime.datetime.utcnow()
    due = due_reminders(rem, now_utc)
    if not due:
        return
    fired = _read("clear_reminders_fired.json", {})
    for key, r in due:
        if key in fired:
            continue
        fired[key] = time.time()
        text = g.get_language_string(31106).format(r.get("title", ""), r.get("code", ""))
        player_busy = xbmc.Player().isPlaying()
        if not player_busy and xbmc.getGlobalIdleTime() < 1800:
            if xbmcgui.Dialog().yesno(
                g.ADDON_NAME, text + "[CR]" + g.get_language_string(31107), autoclose=60000
            ):
                args = json.dumps({"trakt_id": int(key), "mediatype": "episode"})
                from urllib.parse import quote

                xbmc.executebuiltin(
                    f"PlayMedia(plugin://plugin.video.clearstream/?action=getSources&action_args={quote(args)})"
                )
        else:
            g.notification(g.ADDON_NAME, text, time=10000)
    # forget fired reminders after a day, so the lists stay small
    for key in [k for k, at in fired.items() if time.time() - at > 86400]:
        fired.pop(key, None)
        rem.pop(key, None)
    _write("clear_reminders_fired.json", fired)
    _write(REMINDERS, rem)


def reminders_menu():
    rem = load_reminders()
    rows = sorted(rem.items(), key=lambda kv: kv[1].get("air") or "")
    if not rows:
        g.notification(g.ADDON_NAME, g.get_language_string(31108), time=4000)
        g.cancel_directory()
        return
    for key, r in rows:
        aired = _utc(r.get("air"))
        when = _local(aired).strftime(f"%a %d %b {g.KODI_TIME_NO_SECONDS_FORMAT}") if aired else ""
        g.add_directory_item(
            f"{r.get('title', '')} {r.get('code', '')}  [COLOR FF8F9BB3]{when}[/COLOR]",
            action="clearRemind",
            id=key,
            is_folder=False,
            description=g.get_language_string(31109),
            menu_item=g.create_icon_dict("shows_calendar", g.ICONS_PATH),
        )
    g.close_directory(g.CONTENT_MENU)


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
