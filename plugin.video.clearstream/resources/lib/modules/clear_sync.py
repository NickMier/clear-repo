# -*- coding: utf-8 -*-
"""ClearStream: share activity and setup between devices via a sync folder.

Activity (watched / unwatched, resume points, search history) is shared as a
small event log. Each device only ever writes its own file
(<folder>/clearstream/events/<device>.jsonl), so devices never overwrite one
another. Every device reads the others' logs and replays anything new, oldest
first, so the most recent action wins (watch on one box, unwatch on another:
whichever happened last is what every box ends up with).

Setup (settings, debrid accounts) is published once from a main device and
pulled by the others, like ClearIPTV. Trakt sign-ins are never copied: Trakt
replaces its token on every refresh, so sharing one would sign the other
devices out. Each device signs in to Trakt itself (if you use Trakt at all).
"""
import json
import os
import re
import threading
import time
import uuid
import zipfile
import xml.etree.ElementTree as ET

import xbmc
import xbmcgui
import xbmcvfs

from resources.lib.modules.globals import g

_KEEP_EVENTS = 5000
_PENDING_MAX_AGE = 60 * 86400
_tls = threading.local()
_io_lock = threading.Lock()

SETUP_ZIP = "clearstream-setup.zip"
SETUP_STAMP = "clearstream-setup.json"
# Never copied between devices
_SETUP_SKIP_PREFIXES = ("clearsync.",)
_SETUP_SKIP = {
    "trakt.auth",
    "trakt.refresh",
    "trakt.expires",
    "trakt.username",
    "trakt.user_id",
}

# Picture quality: kept per TV when "Keep this TV's own picture quality" is on
_QUALITY_SETTINGS = {
    "general.maxResolution",
    "general.minResolution",
    "general.enablesizelimit",
    "general.sizelimit.movie",
    "general.sizelimit.episode",
    "general.filters",
    "general.hdrsort.1",
    "general.hdrsort.2",
}


QUALITY_INDEX = {"4K": "0", "1080p": "1", "720p": "2"}  # general.maxResolution options


def device_quality():
    """Picture quality set for this TV in TVs in other rooms (from any TV)."""
    try:
        from resources.lib.modules import clear_tvs

        q = (clear_tvs.load_overrides().get(device()["id"]) or {}).get("quality")
    except Exception:
        q = None
    return q if q in QUALITY_INDEX else None


def _own_quality():
    return str(g.get_setting("clearsync.ownQuality")).lower() == "true" or bool(device_quality())


def enforce_device_quality():
    """Keep this TV's maximum quality at what was chosen for it, so scraped
    results above it are filtered out before anything plays."""
    q = device_quality()
    if not q:
        return False
    want = QUALITY_INDEX[q]
    changed = False
    if str(g.get_setting("general.maxResolution")) != want:
        g.set_setting("general.maxResolution", want)
        changed = True
    try:
        if int(g.get_setting("general.minResolution") or 3) < int(want):
            g.set_setting("general.minResolution", "3")
            changed = True
    except ValueError:
        g.set_setting("general.minResolution", "3")
        changed = True
    if changed:
        _log(f"picture quality on this TV kept at {q}")
    return changed


# Settings ClearStream or Kodi change by themselves: never a reason to send
# the setup to the other TVs (they still travel when it's sent).
_VOLATILE = re.compile(
    r"(expir|premiumstatus|version|failure|\.status$|^rd\.(auth|refresh)$|^tvdb\.jw$|localtimezone|^trakt\.)"
)


def settings_hash(own_quality=None):
    """Fingerprint of the settings that are shared, to notice your changes."""
    import hashlib

    own_quality = _own_quality() if own_quality is None else own_quality
    path = os.path.join(xbmcvfs.translatePath(g.ADDON_USERDATA_PATH), "settings.xml")
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return ""
    # values as ClearStream holds them now (the file can be written a moment later)
    items = sorted(
        (el.get("id"), str(g.get_setting(el.get("id")) or "").strip())
        for el in root.iter("setting")
        if el.get("id") and not _skip_setting(el.get("id"), own_quality) and not _VOLATILE.search(el.get("id"))
    )
    return hashlib.sha1(json.dumps(items).encode("utf-8")).hexdigest()


def _skip_setting(sid, own_quality=None):
    if not sid or sid in _SETUP_SKIP or sid.startswith(_SETUP_SKIP_PREFIXES):
        return True
    if own_quality is None:
        own_quality = _own_quality()
    return own_quality and sid in _QUALITY_SETTINGS


def _settings_for_publish(path, own_quality):
    """settings.xml as shared. A TV keeping its own picture quality leaves
    those settings out, so the other TVs keep whatever they have."""
    with open(path, "rb") as f:
        raw = f.read()
    if not own_quality:
        return raw
    root = ET.fromstring(raw)
    for el in list(root):
        if el.tag == "setting" and el.get("id") in _QUALITY_SETTINGS:
            root.remove(el)
    return ET.tostring(root, encoding="utf-8")


# ----------------------------------------------------------------- helpers --
def _log(msg, level="info"):
    g.log(f"ClearSync: {msg}", level)


def _folder():
    return (g.get_setting("clearsync.folder") or "").strip()


def adopt_folder_from_cleariptv():
    """Sync folder set in ClearIPTV but not here: use the same one, so a new
    TV needs pointing at the sync folder only once."""
    if _folder():
        return False
    try:
        import xbmcaddon

        other = (xbmcaddon.Addon("plugin.video.cleariptv").getSetting("sync_folder") or "").strip()
    except Exception:
        return False
    if not other:
        return False
    g.set_setting("clearsync.folder", other)
    _log("using the sync folder set in ClearIPTV")
    return True


def activity_enabled():
    return bool(_folder()) and g.get_bool_setting("clearsync.shareActivity")


def _join(base, *parts):
    if "://" in base:
        return base.rstrip("/") + "/" + "/".join(parts)
    return os.path.join(base, *parts)


def _local(name):
    base = xbmcvfs.translatePath(g.ADDON_USERDATA_PATH)
    if not os.path.exists(base):
        os.makedirs(base)
    return os.path.join(base, name)


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _remote_read_text(path):
    if not xbmcvfs.exists(path):
        return None
    f = xbmcvfs.File(path)
    try:
        return f.read()
    finally:
        f.close()


def _remote_write_text(path, text):
    f = xbmcvfs.File(path, "w")
    try:
        return f.write(text)
    finally:
        f.close()


def device():
    path = _local("clearsync_device.json")
    d = _read_json(path, None)
    if not d or not d.get("id"):
        d = {"id": uuid.uuid4().hex[:12]}
        _write_json(path, d)
    d["name"] = xbmc.getInfoLabel("System.FriendlyName") or "Kodi"
    return d


def _events_dir():
    return _join(_folder(), "clearstream", "events") + ("/" if "://" in _folder() else os.sep)


# --------------------------------------------------------------- recording --
def record(event_type, **data):
    """Called by the database layer whenever the user's activity changes."""
    if getattr(_tls, "applying", False) or not activity_enabled():
        return
    try:
        with _io_lock:
            meta = _read_json(_local("clearsync_outbox_meta.json"), {"seq": 0})
            meta["seq"] += 1
            ev = {"t": event_type, "seq": meta["seq"], "ts": time.time(), **data}
            path = _local("clearsync_outbox.jsonl")
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev) + "\n")
            _write_json(_local("clearsync_outbox_meta.json"), meta)
            _compact_outbox(path)
        t = threading.Thread(target=_push_quietly)
        t.daemon = True
        t.start()
        # Give the send a moment to finish, so it isn't cut off when this
        # ClearStream call ends (a slow/unreachable NAS won't hold things up
        # for long: the service sends anything left over within 2 minutes).
        t.join(3)
    except Exception as e:
        _log(f"record failed: {e}", "warning")


def _compact_outbox(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > _KEEP_EVENTS * 1.2:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(lines[-_KEEP_EVENTS:])
            os.replace(path + ".tmp", path)
    except OSError:
        pass


def _push_quietly():
    try:
        push()
    except Exception as e:
        _log(f"push failed: {e}", "warning")


def push():
    if not activity_enabled():
        return
    path = _local("clearsync_outbox.jsonl")
    if not os.path.exists(path):
        return
    remote = _events_dir()
    if not xbmcvfs.exists(remote):
        xbmcvfs.mkdirs(remote)
    with _io_lock:
        xbmcvfs.copy(path, remote + device()["id"] + ".jsonl")


# ----------------------------------------------------------------- pulling --
def pull():
    """Replay new events from the other devices. Returns number applied."""
    if not activity_enabled():
        return 0
    remote = _events_dir()
    if not xbmcvfs.exists(remote):
        return 0
    me = device()["id"]
    state = _read_json(_local("clearsync_state.json"), {})
    _dirs, files = xbmcvfs.listdir(remote)
    new_events = []
    for name in files:
        if not name.endswith(".jsonl") or name[:-6] == me:
            continue
        dev = name[:-6]
        text = _remote_read_text(remote + name) or ""
        last = state.get(dev, 0)
        top = last
        for line in text.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("seq", 0) > last:
                ev["_dev"] = dev
                new_events.append(ev)
                top = max(top, ev["seq"])
        state[dev] = top
    pending = _read_json(_local("clearsync_pending.json"), [])
    queue = sorted(pending + new_events, key=lambda e: e.get("ts", 0))
    applied, still_pending = 0, []
    for ev in queue:
        result = _apply(ev)
        if result:
            applied += 1
        elif result is None and time.time() - ev.get("ts", 0) < _PENDING_MAX_AGE:
            still_pending.append(ev)  # item not in this device's library yet
    _write_json(_local("clearsync_state.json"), state)
    _write_json(_local("clearsync_pending.json"), still_pending[-_KEEP_EVENTS:])
    if applied:
        _log(f"applied {applied} change(s) from other devices")
    return applied


def fetch_show(show_id):
    """Get a show this TV has never seen, with its episodes. The episodes need
    the show's full details: given only its id, they are saved without it."""
    from resources.lib.database.trakt_sync import shows as shows_db

    db = shows_db.TraktSyncDatabase()
    show = db._get_single_show_meta(show_id)
    if show:
        db._mill_if_needed([show])


def _apply(ev):
    """True = applied, None = can't yet (retry later), False = drop."""
    from resources.lib.database.trakt_sync import shows as shows_db
    from resources.lib.database.trakt_sync import bookmark as bm_db
    from resources.lib.database.searchHistory import SearchHistory

    t = ev.get("t")
    _tls.applying = True
    try:
        if t in ("movie_watched", "movie_unwatched"):
            db = shows_db.TraktSyncDatabase()
            if not db.fetchone("SELECT trakt_id FROM movies WHERE trakt_id=?", (ev["id"],)):
                from resources.lib.database.trakt_sync import movies as movies_db

                movies_db.TraktSyncDatabase()._get_single_movie_meta(ev["id"])  # fetch the film's details
                if not db.fetchone("SELECT trakt_id FROM movies WHERE trakt_id=?", (ev["id"],)):
                    return None
            if t == "movie_watched":
                db.execute_sql(
                    "UPDATE movies SET watched=CASE WHEN watched>0 THEN watched ELSE 1 END, last_watched_at=? WHERE trakt_id=?",
                    (ev.get("at"), ev["id"]),
                )
            else:
                db.execute_sql("UPDATE movies SET watched=0, last_watched_at=NULL WHERE trakt_id=?", (ev["id"],))
            return True
        if t in ("ep_watched", "ep_unwatched"):
            db = shows_db.TraktSyncDatabase()
            q = "SELECT trakt_id FROM episodes WHERE trakt_show_id=? AND season=? AND number=?"
            args = (ev["show"], ev["s"], ev["n"])
            if not db.fetchone(q, args):
                fetch_show(ev["show"])
                if not db.fetchone(q, args):
                    return None
            if t == "ep_watched":
                db.execute_sql(
                    "UPDATE episodes SET watched=CASE WHEN watched>0 THEN watched ELSE 1 END, last_watched_at=? "
                    "WHERE trakt_show_id=? AND season=? AND number=?",
                    (ev.get("at"),) + args,
                )
            else:
                db.execute_sql(
                    "UPDATE episodes SET watched=0, last_watched_at=NULL WHERE trakt_show_id=? AND season=? AND number=?",
                    args,
                )
            db._update_shows_statistics_from_show_id(ev["show"])
            return True
        if t == "show_watched":
            shows_db.TraktSyncDatabase().mark_show_watched(ev["show"], ev["v"])
            return True
        if t == "season_watched":
            shows_db.TraktSyncDatabase().mark_season_watched(ev["show"], ev["s"], ev["v"])
            return True
        if t == "bm_set":
            db = bm_db.TraktSyncDatabase()
            cur = db.get_bookmark(ev["id"])
            if cur and str(cur.get("paused_at", "")) > str(ev.get("at", "")):
                return True  # this device has a newer position already
            db.execute_sql(
                "REPLACE INTO bookmarks Values (?, ?, ?, ?, ?)",
                (ev["id"], ev["time"], ev["pct"], ev["type"], ev.get("at")),
            )
            if ev.get("_dev"):
                from resources.lib.modules import clear_watch

                clear_watch.note_remote_bookmark(ev, ev["_dev"])
            return True
        if t == "show_av":
            from resources.lib.modules import clear_watch

            clear_watch.av_apply_event(ev)
            return True
        if t == "bm_del":
            bm_db.TraktSyncDatabase().execute_sql("DELETE FROM bookmarks WHERE trakt_id=?", (ev["id"],))
            return True
        if t == "src_pref":
            from resources.lib.modules import clear_features

            clear_features.set_show_pref(
                ev["show"], {k: ev.get(k) for k in ("release", "quality", "type", "at")}
            )
            return True
        if t in ("wl_add", "wl_del"):
            from resources.lib.modules import clear_features

            clear_features.watchlist_apply(ev)
            return True
        if t in ("tv_set", "tv_del"):
            from resources.lib.modules import clear_tvs

            clear_tvs.tv_apply(ev)
            return True
        if t in ("rem_add", "rem_del"):
            from resources.lib.modules import clear_more

            clear_more.reminder_apply(ev)
            return True
        if t == "search_add":
            SearchHistory().execute_sql("REPLACE INTO search_history Values (?,?)", (ev["type"], ev["value"]))
            return True
        if t == "search_del":
            SearchHistory().execute_sql(
                "DELETE FROM search_history where type = ? and value = ?", (ev["type"], ev["value"])
            )
            return True
        if t == "search_clear":
            if ev.get("type"):
                SearchHistory().execute_sql("DELETE FROM search_history where type = ?", (ev["type"],))
            else:
                SearchHistory().execute_sql("DELETE FROM search_history")
            return True
        return False
    except Exception as e:
        _log(f"couldn't apply {t}: {e}", "warning")
        return None
    finally:
        _tls.applying = False


def sync_throttled(seconds=60):
    """Pull activity from other devices at most once per `seconds` (shared
    across menu opens in this Kodi session)."""
    if not activity_enabled():
        return 0
    win = xbmcgui.Window(10000)
    try:
        last = float(win.getProperty("clearstream.sync.last") or 0)
    except ValueError:
        last = 0
    if time.time() - last < seconds:
        return 0
    win.setProperty("clearstream.sync.last", str(time.time()))
    return sync_now()


def sync_now(refresh=False):
    """Push this device's changes and pull everyone else's."""
    if not activity_enabled():
        return 0
    push()
    n = pull()
    if n and refresh:
        g.container_refresh()
    return n


# ------------------------------------------------------------------- setup --
def _setup_target(name):
    return _join(_folder(), "clearstream", name)


def _has_accounts(get):
    return any(str(get(k) or "").strip() for keys in _ACCOUNTS.values() for k in keys)


def publish_setup(auto=False):
    if not _folder():
        if not auto:
            xbmcgui.Dialog().ok(g.ADDON_NAME, g.get_language_string(30912))
        return False
    if auto and not _has_accounts(g.get_setting):
        # Never send a setup with no accounts at all: it would wipe the other TVs'
        _log("not sending: this TV has no accounts set up yet")
        return False
    profile = xbmcvfs.translatePath(g.ADDON_USERDATA_PATH)
    tmp = _local("clearstream-setup-out.zip")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("settings.xml", _settings_for_publish(os.path.join(profile, "settings.xml"), _own_quality()))
            if _share_providers():
                for rel in _provider_files(profile):
                    zf.write(os.path.join(profile, rel), rel.replace(os.sep, "/"))
        remote_dir = _join(_folder(), "clearstream")
        if not xbmcvfs.exists(remote_dir + ("/" if "://" in remote_dir else os.sep)):
            xbmcvfs.mkdirs(remote_dir)
        if not xbmcvfs.copy(tmp, _setup_target(SETUP_ZIP)):
            raise IOError("couldn't write to the sync folder")
        stamp = {
            "stamp": time.strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:6],
            "from": device()["name"],
            "from_id": device()["id"],
            "version": g.VERSION,
        }
        _remote_write_text(_setup_target(SETUP_STAMP), json.dumps(stamp))
        _write_json(_local("clearsync_setup_applied.json"), dict(stamp, hash=settings_hash(), gaps_checked=True))
        if auto:
            _log("settings changed here: sent to the other TVs")
            xbmcgui.Dialog().notification(g.ADDON_NAME, g.get_language_string(31270), time=2500)
        else:
            xbmcgui.Dialog().notification(g.ADDON_NAME, g.get_language_string(30913), time=3000)
        return True
    except Exception as e:
        _log(f"publish failed: {e}", "error")
        if not auto:
            xbmcgui.Dialog().ok(g.ADDON_NAME, f"{g.get_language_string(30914)}\n\n{e}")
        return False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# Account sign-ins: if this TV has one and the shared setup doesn't, this TV
# keeps it and adds it to the shared setup (whichever TV sent it last).
_ACCOUNTS = {
    "premiumize.": ("premiumize.token",),
    "rd.": ("rd.auth", "rd.refresh"),
    "alldebrid.": ("alldebrid.apikey",),
    "omdb.": ("omdb.apikey",),
    "fanart.": ("fanart.apikey",),
    "tmdb.": ("tmdb.apikey",),
    "tvdb.apikey": ("tvdb.apikey",),
    "clear.easynews.": ("clear.easynews.pass",),
    "clear.os.": ("clear.os.apikey",),
    "clear.radarr.": ("clear.radarr.key",),
    "clear.sonarr.": ("clear.sonarr.key",),
}


def _remote_settings():
    """{id: value} of the shared setup's settings, or None."""
    tmp = _local("clearstream-setup-peek.zip")
    try:
        if not xbmcvfs.copy(_setup_target(SETUP_ZIP), tmp):
            return None
        with zipfile.ZipFile(tmp, "r") as zf:
            root = ET.fromstring(zf.read("settings.xml"))
        return {el.get("id"): (el.text or "").strip() for el in root.iter("setting") if el.get("id")}
    except Exception as e:
        _log(f"couldn't read the shared settings: {e}", "warning")
        return None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def account_gaps(remote_values, local_get=None):
    """Account groups (prefixes) signed in here but missing from the shared setup."""
    local_get = local_get or (lambda k: g.get_setting(k))
    gaps = set()
    for prefix, keys in _ACCOUNTS.items():
        here = any(str(local_get(k) or "").strip() for k in keys)
        shared = any((remote_values or {}).get(k) for k in keys)
        if here and not shared:
            gaps.add(prefix)
    return gaps


def _remote_stamp():
    try:
        return json.loads(_remote_read_text(_setup_target(SETUP_STAMP)) or "{}")
    except (ValueError, TypeError):
        return {}


def auto_setup():
    """Keeps every TV's setup the same with no buttons to press:
    * a TV that has never had the setup takes it as soon as the sync
      folder is set;
    * a change made on any TV is sent to the others;
    * a newer setup from another TV is taken."""
    if not _folder():
        return
    applied = _read_json(_local("clearsync_setup_applied.json"), {})
    remote = _remote_stamp()
    me = device()
    if not applied.get("hash"):
        if not remote.get("stamp"):
            publish_setup(auto=True)  # first TV on this sync folder
        elif remote.get("from_id") == me["id"] or (
            not remote.get("from_id") and remote.get("from") == me["name"] and applied.get("stamp") == remote.get("stamp")
        ):
            publish_setup(auto=True)  # this TV made the shared setup: send its current one
        else:
            # New (or just updated) TV: take everything, but keep any account
            # sign-in the shared setup is missing, and add it for the others.
            gaps = account_gaps(_remote_settings())
            pull_setup(auto=True, keep=gaps, force=bool(gaps))
            if gaps:
                _log(f"adding sign-ins the shared setup was missing: {', '.join(sorted(gaps))}")
                publish_setup(auto=True)
        return
    if not applied.get("gaps_checked") and remote.get("stamp"):
        # Once, for TVs already syncing: add sign-ins the shared setup lacks
        gaps = account_gaps(_remote_settings())
        if gaps:
            _log(f"adding sign-ins the shared setup was missing: {', '.join(sorted(gaps))}")
            publish_setup(auto=True)
            return
        _write_json(_local("clearsync_setup_applied.json"), dict(applied, gaps_checked=True))
    if settings_hash() != applied["hash"]:
        publish_setup(auto=True)
    elif remote.get("stamp") and remote["stamp"] != applied.get("stamp"):
        pull_setup(auto=True)


def pull_setup(auto=False, keep=(), force=False):
    if not _folder():
        if not auto:
            xbmcgui.Dialog().ok(g.ADDON_NAME, g.get_language_string(30912))
        return False
    try:
        remote = json.loads(_remote_read_text(_setup_target(SETUP_STAMP)) or "{}")
    except ValueError:
        remote = {}
    if not remote.get("stamp"):
        if not auto:
            xbmcgui.Dialog().ok(g.ADDON_NAME, g.get_language_string(30915))
        return False
    local = _read_json(_local("clearsync_setup_applied.json"), {})
    if auto and not force and local.get("stamp") == remote["stamp"]:
        if not local.get("hash"):  # already up to date (from before automatic sending)
            _write_json(_local("clearsync_setup_applied.json"), dict(local, hash=settings_hash()))
        return False
    tmp = _local("clearstream-setup-in.zip")
    try:
        if not xbmcvfs.copy(_setup_target(SETUP_ZIP), tmp):
            raise IOError("couldn't read the shared setup")
        with zipfile.ZipFile(tmp, "r") as zf:
            root = ET.fromstring(zf.read("settings.xml"))
            if _share_providers():
                _apply_providers(zf)
        changed = 0
        own_quality = _own_quality()
        remote_vals = {el.get("id"): (el.text or "").strip() for el in root.iter("setting") if el.get("id")}
        if auto and not _has_accounts(remote_vals.get) and _has_accounts(g.get_setting):
            _log("the shared setup has no accounts: keeping this TV's and sending them instead")
            publish_setup(auto=True)
            return False
        for el in root.iter("setting"):
            sid = el.get("id")
            if _skip_setting(sid, own_quality):
                continue
            if keep and any(sid == p or sid.startswith(p) for p in keep):
                continue  # this TV's own sign-in, missing from the shared setup
            val = (el.text or "").strip()
            if g.get_setting(sid) != val:
                g.set_setting(sid, val)
                changed += 1
        enforce_device_quality()
        _write_json(
            _local("clearsync_setup_applied.json"), dict(remote, hash=settings_hash(own_quality), gaps_checked=True)
        )
        _log(f"setup from {remote.get('from')}: {changed} setting(s) changed")
        xbmcgui.Dialog().notification(
            g.ADDON_NAME, g.get_language_string(30916).format(remote.get("from", "")), time=3000
        )
        return True
    except Exception as e:
        _log(f"pull setup failed: {e}", "error")
        if not auto:
            xbmcgui.Dialog().ok(g.ADDON_NAME, f"{g.get_language_string(30914)}\n\n{e}")
        return False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


_PROVIDER_DIRS = ("providerModules", "providers", "providerMedia")


def _share_providers():
    val = g.get_setting("clearsync.shareProviders")
    return val in (None, "", "None") or str(val).lower() == "true"


def _provider_files(profile):
    """Installed provider packages (code, settings, artwork) + their database."""
    out = []
    if os.path.isfile(os.path.join(profile, "providers.db")):
        out.append("providers.db")
    for top in _PROVIDER_DIRS:
        base = os.path.join(profile, top)
        for root, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith((".pyc", ".pyo")):
                    continue
                out.append(os.path.relpath(os.path.join(root, f), profile))
    return out


def _apply_providers(zf):
    """Mirror the main device's provider packages onto this device."""
    import shutil

    names = [
        n for n in zf.namelist()
        if (n == "providers.db" or n.split("/", 1)[0] in _PROVIDER_DIRS)
        and ".." not in n.split("/") and not n.startswith("/")
    ]
    if not names:
        return
    profile = xbmcvfs.translatePath(g.ADDON_USERDATA_PATH)
    staging = os.path.join(profile, "clearsync_providers_in")
    shutil.rmtree(staging, ignore_errors=True)
    for n in names:
        target = os.path.normpath(os.path.join(staging, n))
        if not target.startswith(os.path.normpath(staging) + os.sep):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(zf.read(n))
    for top in _PROVIDER_DIRS:
        new = os.path.join(staging, top)
        if os.path.isdir(new):
            old = os.path.join(profile, top)
            shutil.rmtree(old, ignore_errors=True)
            shutil.move(new, old)
    if os.path.isfile(os.path.join(staging, "providers.db")):
        os.replace(os.path.join(staging, "providers.db"), os.path.join(profile, "providers.db"))
    shutil.rmtree(staging, ignore_errors=True)
    _log("provider packages updated from the sync folder")


def service_tick(first=False):
    """Run from the background service every couple of minutes."""
    try:
        from resources.lib.modules import clear_more

        clear_more.check_reminders()
    except Exception as e:
        _log(f"reminder check failed: {e}", "warning")
    try:
        from resources.lib.modules import clear_watch

        clear_watch.check_expiry()
    except Exception as e:
        _log(f"account expiry check failed: {e}", "warning")
    try:
        from resources.lib.modules import clear_arr

        clear_arr.set_window_flags()
        if clear_arr.configured("radarr") or clear_arr.configured("sonarr"):
            clear_arr.refresh_library()
    except Exception as e:
        _log(f"Radarr/Sonarr refresh failed: {e}", "warning")
    try:
        if xbmc.Player().isPlaying() and not first:
            if activity_enabled():
                push()  # stay light while something is playing
            return
        adopt_folder_from_cleariptv()
        enforce_device_quality()
        if str(g.get_setting("clearsync.autoSetup")).lower() != "false":
            auto_setup()  # cheap: a small stamp file and a fingerprint
        sync_now()
    except Exception as e:
        _log(f"service tick failed: {e}", "warning")
    try:
        from resources.lib.modules import clear_features

        clear_features.check_new_episodes()
    except Exception as e:
        _log(f"new episode check failed: {e}", "warning")
    try:
        from resources.lib.modules import clear_features

        clear_features.backfill_imdb_ratings()
    except Exception as e:
        _log(f"IMDb re-check failed: {e}", "warning")
    try:
        from resources.lib.modules import clear_features

        clear_features.register_device()
    except Exception as e:
        _log(f"device registration failed: {e}", "warning")
