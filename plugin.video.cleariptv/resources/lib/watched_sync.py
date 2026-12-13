# -*- coding: utf-8 -*-
"""Share watched status, resume points and watch history between devices.

Each device copies its watched files to <sync folder>/watched/ and picks up
newer copies from the other devices. Whole files are exchanged, newest wins:
simple, and it means "mark as unwatched" and finished films (removed resume
points) carry across too. If two devices change the same profile's file
between syncs, the most recent change wins.

Used by the add-on (after playback stops, when the menu opens) and by the
background service (every few minutes).
"""
import json
import os
import threading
import time

import xbmc
import xbmcvfs

PREFIXES = ("watch_history_p", "resume_points_p", "watched_movies_p", "watched_episodes_p")
INDEX = "index.json"
STATE = "watched_sync_state.json"
_lock = threading.Lock()


def _log(msg):
    xbmc.log(f"[ClearIPTV] Watched sync: {msg}", xbmc.LOGINFO)


def enabled(addon):
    return (
        addon.getSetting("share_watched").lower() == "true"
        and bool((addon.getSetting("sync_folder") or "").strip())
    )


def _remote_dir(addon):
    folder = (addon.getSetting("sync_folder") or "").strip()
    if "://" in folder:
        return folder.rstrip("/") + "/cleariptv/watched/"
    return os.path.join(folder, "cleariptv", "watched") + os.sep


def _read_remote_json(path):
    if not xbmcvfs.exists(path):
        return {}
    f = xbmcvfs.File(path)
    try:
        return json.loads(f.read() or "{}")
    except ValueError:
        return {}
    finally:
        f.close()


def _write_remote_json(path, data):
    f = xbmcvfs.File(path, "w")
    try:
        f.write(json.dumps(data))
    finally:
        f.close()


def sync(addon):
    """Exchange watched files with the sync folder. Safe to call often."""
    if not enabled(addon):
        return False
    if not _lock.acquire(blocking=False):
        return False
    try:
        profile = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
        remote = _remote_dir(addon)
        if not xbmcvfs.exists(remote):
            xbmcvfs.mkdirs(remote.rstrip("/\\"))
        index = _read_remote_json(remote + INDEX)
        state_path = os.path.join(profile, STATE)
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}

        local_names = {
            n for n in os.listdir(profile)
            if n.startswith(PREFIXES) and n.endswith(".json")
        }
        names = local_names | {n for n in index if n.startswith(PREFIXES) and "/" not in n and "\\" not in n}
        changed_index = False
        pulled = pushed = 0
        for name in sorted(names):
            lpath = os.path.join(profile, name)
            lm = os.path.getmtime(lpath) if os.path.exists(lpath) else None
            rstamp = index.get(name)
            st = state.get(name, {})
            local_changed = lm is not None and lm != st.get("local_mtime")
            remote_changed = rstamp is not None and rstamp != st.get("remote_stamp")
            if remote_changed and (not local_changed or rstamp > (lm or 0)):
                tmp = lpath + ".synctmp"
                if xbmcvfs.copy(remote + name, tmp):
                    os.replace(tmp, lpath)
                    state[name] = {"local_mtime": os.path.getmtime(lpath), "remote_stamp": rstamp}
                    pulled += 1
            elif local_changed:
                if xbmcvfs.copy(lpath, remote + name):
                    index[name] = lm
                    changed_index = True
                    state[name] = {"local_mtime": lm, "remote_stamp": lm}
                    pushed += 1
        if changed_index:
            # Re-read just before writing so two devices pushing different
            # files at the same moment don't drop each other's entries.
            latest = _read_remote_json(remote + INDEX)
            for k, v in index.items():
                if v is not None and v >= latest.get(k, 0):
                    latest[k] = v
            _write_remote_json(remote + INDEX, latest)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f)
        if pulled or pushed:
            _log(f"{pulled} received, {pushed} sent")
        return pulled > 0
    except Exception as e:
        _log(f"failed: {e}")
        return False
    finally:
        _lock.release()


def sync_throttled(addon, seconds=120):
    """For menu opens: at most once every `seconds` per Kodi session."""
    import xbmcgui

    win = xbmcgui.Window(10000)
    last = win.getProperty("cleariptv.watched.synced")
    try:
        if last and time.time() - float(last) < seconds:
            return False
    except ValueError:
        pass
    win.setProperty("cleariptv.watched.synced", str(time.time()))
    return sync(addon)
