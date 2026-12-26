# -*- coding: utf-8 -*-
"""Saves the last session's log and crash report, and shares them.

Everything is prepared in this box's outbox first and only leaves it once the
sync folder can be reached, so nothing is lost while the NAS is off.

<sync folder>/clearlogs/
    crashes.txt                      every TV's crashes, newest first
    <TV>/box.json                    versions and video settings
    <TV>/sessions.json               what happened in each session
    <TV>/2026-12-26_142800.log       log ("_CRASH" in the name after a crash)
    <TV>/2026-12-26_142800_CRASH_report.log
"""
import glob
import json
import os
import re
import time
import uuid

import xbmc
import xbmcaddon
import xbmcvfs

import analyse
import redact

ID = "service.clearlogs"
KEEP = 10                 # ordinary sessions a TV
KEEP_CRASH_DAYS = 90
SETTINGS = {
    "Adjust refresh rate (0 off, 1 always, 2 on start/stop, 3 on start)": "videoplayer.adjustrefreshrate",
    "Sync playback to display": "videoplayer.usedisplayasclock",
    "Delay after refresh rate change": "videoscreen.delayrefreshchange",
    "Hardware decoding, DRM PRIME": "videoplayer.useprimedecoder",
    "DRM PRIME render method": "videoplayer.useprimerenderer",
    "Hardware decoding, VAAPI": "videoplayer.usevaapi",
    "Screen mode": "videoscreen.screenmode",
}


def log(msg, level=xbmc.LOGINFO):
    xbmc.log("[ClearLogs] " + msg, level)


def addon():
    return xbmcaddon.Addon(ID)


def profile(*parts):
    root = xbmcvfs.translatePath(addon().getAddonInfo("profile"))
    path = os.path.join(root, *parts)
    os.makedirs(path if not parts or "." not in parts[-1] else os.path.dirname(path), exist_ok=True)
    return path


def rpc(method, **params):
    try:
        r = json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})))
        return r.get("result") or {}
    except ValueError:
        return {}


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def write_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=1, ensure_ascii=False))


def read_log(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


# ---- where things are -------------------------------------------------------
def folder():
    """The sync folder set here, else in ClearStream, else in ClearIPTV."""
    own = (addon().getSetting("folder") or "").strip()
    if own:
        return own
    for aid, key in (("plugin.video.clearstream", "clearsync.folder"), ("plugin.video.cleariptv", "sync_folder")):
        try:
            other = (xbmcaddon.Addon(aid).getSetting(key) or "").strip()
        except Exception:
            continue
        if other:
            return other
    return ""


def join(root, *names):
    sep = "/" if "://" in root else os.sep
    return root.rstrip("/\\") + sep + sep.join(names)


def box_id():
    path = profile("id.json")
    data = read_json(path, {})
    if not data.get("id"):
        data = {"id": uuid.uuid4().hex[:6]}
        write_json(path, data)
    return data["id"]


def box_name():
    name = (addon().getSetting("name") or "").strip() or xbmc.getInfoLabel("System.FriendlyName") or "Kodi"
    return re.sub(r"[^\w .()-]", "_", name).strip(" .") or "Kodi"


def redactor():
    secrets = set()
    data = xbmcvfs.translatePath("special://profile/")
    for path in glob.glob(os.path.join(data, "addon_data", "*", "settings.xml")) + [os.path.join(data, "guisettings.xml")]:
        try:
            secrets |= redact.secrets_from_settings(read_log(path))
        except OSError:
            pass
    return redact.Redactor(secrets)


# ---- collecting -------------------------------------------------------------
def collect():
    """Prepare the last session for sharing. Returns it, or None if it was
    already saved (the service restarted, not Kodi)."""
    logs = xbmcvfs.translatePath("special://logpath/")
    old = os.path.join(logs, "kodi.old.log")
    if not os.path.isfile(old):
        return None
    raw = read_log(old)
    first, last = analyse.stamps(raw)
    if not first:
        return None
    state = read_json(profile("state.json"), {})
    if state.get("last") == first:
        return None
    # The crash report written during (or just after) that session
    done, report, report_path = set(state.get("reports", [])), "", ""
    began = time.mktime(time.strptime(first, "%Y-%m-%d %H:%M:%S"))
    ended = time.mktime(time.strptime(last, "%Y-%m-%d %H:%M:%S"))
    found = sorted((p for p in glob.glob(os.path.join(logs, "kodi_crash*.log"))
                    if os.path.isfile(p) and not os.path.islink(p)), key=os.path.getmtime)
    for path in found:
        if os.path.basename(path) not in done and began <= os.path.getmtime(path) <= max(ended + 600, began):
            report_path = path
    if report_path:
        report = read_log(report_path)

    clean = redactor()
    info = analyse.session(raw, report)
    played = read_json(profile("playing.json"), {})
    if began - 5 <= played.get("at", 0) <= ended + 60:
        info["playing"] = {k: v for k, v in played.items() if k != "at"}
        if played.get("stopped"):
            info["playing"]["stopped"] = time.strftime("%H:%M:%S", time.localtime(played["stopped"]))
            info["seconds_after_stop"] = max(0, round(ended - played["stopped"]))
    name = first.replace(" ", "_").replace(":", "") + ("_CRASH" if report else "")
    out = profile("outbox")
    write_text(os.path.join(out, name + ".log"), clean(analyse.shorten(raw)))
    if report:
        write_text(os.path.join(out, name + "_report.log"), clean(analyse.shorten(report)))
    info["file"] = name
    sessions = read_json(profile("sessions.json"), [])
    sessions = trim([json.loads(clean(json.dumps(info)))] + sessions)
    write_json(profile("sessions.json"), sessions)
    state["last"] = first
    state["reports"] = sorted(os.path.basename(p) for p in found)
    write_json(profile("state.json"), state)
    # Should the NAS be off for weeks, the outbox must not fill the box
    keep = {s["file"] for s in sessions}
    for path in glob.glob(os.path.join(out, "*.log")):
        if stem(path) not in keep and not path.endswith("current.log"):
            os.remove(path)
    log("Saved the last session: %s%s" % (info["kind"], " in " + info["reason"] if report else ""))
    return sessions[0]


def stem(path):
    return re.sub(r"(_report)?\.log$", "", os.path.basename(path.replace("\\", "/")))


def trim(sessions):
    """Newest first: every crash for 90 days, the last 10 of the others."""
    oldest = time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP_CRASH_DAYS * 86400))
    kept, plain = [], 0
    for s in sessions:
        if s["kind"] == "crash":
            if s.get("started", "") >= oldest:
                kept.append(s)
        elif plain < KEEP:
            plain += 1
            kept.append(s)
    return kept


def box_details():
    system = ""
    try:
        system = re.search(r'^PRETTY_NAME="?([^"\n]+)', read_log("/etc/os-release"), re.M).group(1)
    except (OSError, AttributeError):
        pass
    addons = {}
    for a in rpc("Addons.GetAddons", properties=["version", "enabled"]).get("addons", []):
        aid = a["addonid"]
        if aid.startswith(("inputstream.", "pvr.")) or ".clear" in aid:
            addons[aid] = a["version"] + ("" if a["enabled"] else " (off)")
    settings = {}
    for label, key in SETTINGS.items():
        value = rpc("Settings.GetSettingValue", setting=key).get("value")
        if value is not None:
            settings[label] = value
    return {"id": box_id(), "name": box_name(), "seen": time.strftime("%Y-%m-%d %H:%M"), "system": system,
            "kodi": xbmc.getInfoLabel("System.BuildVersion"), "addons": addons, "settings": settings}


def kodi_major():
    m = re.match(r"(\d+)", xbmc.getInfoLabel("System.BuildVersion"))
    return int(m.group(1)) if m else 0


# ---- sharing ----------------------------------------------------------------
def _read_shared(path, default):
    if not xbmcvfs.exists(path):
        return default
    f = xbmcvfs.File(path)
    try:
        data = json.loads(f.read())
    except ValueError:
        return default
    finally:
        f.close()
    return data if isinstance(data, type(default)) else default


def _write_shared(path, text):
    f = xbmcvfs.File(path, "w")
    try:
        ok = f.write(bytearray(text.encode("utf-8")))
    finally:
        f.close()
    if not ok:
        raise OSError("can't write " + path.rsplit("/", 1)[-1])


def _mkdir(path):
    sep = "/" if "://" in path else os.sep
    if not xbmcvfs.exists(path + sep):
        xbmcvfs.mkdirs(path)
        if not xbmcvfs.exists(path + sep):
            raise OSError("can't make the clearlogs folder")


def _my_dir(root):
    """This TV's folder. If another box already uses the name, add our id."""
    me, name = box_id(), box_name()
    owner = _read_shared(join(root, name, "box.json"), {}).get("id")
    if owner and owner != me:
        name = "%s (%s)" % (name, me)
    return join(root, name)


def waiting():
    return bool(glob.glob(os.path.join(profile("outbox"), "*.log")))


def share():
    """Send what is waiting. Returns "" or the reason it couldn't."""
    base = folder()
    if not base:
        return "no sync folder is set"
    if not xbmcvfs.exists(join(base, "")):
        return "the sync folder can't be reached"
    try:
        root = join(base, "clearlogs")
        _mkdir(root)
        mine = _my_dir(root)
        _mkdir(mine)
        for path in sorted(glob.glob(os.path.join(profile("outbox"), "*.log"))):
            target = join(mine, os.path.basename(path))
            if not xbmcvfs.copy(path, target):
                raise OSError("can't copy " + os.path.basename(path))
            size = xbmcvfs.Stat(target).st_size()
            if size != os.path.getsize(path):
                raise OSError("%s arrived incomplete" % os.path.basename(path))
            os.remove(path)
        sessions = read_json(profile("sessions.json"), [])
        _write_shared(join(mine, "box.json"), json.dumps(box_details(), indent=1, ensure_ascii=False))
        _write_shared(join(mine, "sessions.json"), json.dumps(sessions, indent=1, ensure_ascii=False))
        keep = {s["file"] for s in sessions} | {"current"}
        for name in xbmcvfs.listdir(join(mine, ""))[1]:
            # only files this add-on made
            if re.match(r"\d{4}-\d\d-\d\d_\d{6}(_CRASH)?(_report)?\.log$", name) and stem(name) not in keep:
                xbmcvfs.delete(join(mine, name))
        _write_shared(join(root, "crashes.txt"), overview(everything(root)))
    except Exception as e:  # noqa: BLE001 - tried again later
        reason = redact.Redactor()(str(e))
        log("Not shared yet: " + reason, xbmc.LOGWARNING)
        return reason
    return ""


def everything(root=None):
    """[(box, sessions)] for every TV that has shared something."""
    if root is None:
        base = folder()
        if not base:
            return []
        root = join(base, "clearlogs")
    out = []
    for d in sorted(xbmcvfs.listdir(join(root, ""))[0]):
        box = _read_shared(join(root, d, "box.json"), {})
        if box:
            box["folder"] = d
            out.append((box, _read_shared(join(root, d, "sessions.json"), [])))
    return out


def describe(box, s):
    lines = ["%s  %s" % (s.get("ended") or s.get("started"), box["folder"])]
    if s["kind"] == "crash":
        lines.append("  What failed: " + s.get("reason", ""))
        if s.get("frames"):
            lines.append("  Report: %s %s" % (s.get("signal", ""), " < ".join(s["frames"][:3])))
    else:
        lines.append("  Kodi closed without saying why, and left no crash report (power cut, or switched off?)")
    p = s.get("playing")
    if p:
        what = "%s, %s" % (p.get("name") or "a video", s.get("player") or "Kodi's own player")
        if "seconds_after_stop" in s:
            lines.append("  %d s after stopping: %s" % (s["seconds_after_stop"], what))
        else:
            lines.append("  While playing: " + what)
    if s.get("player_never_finished"):
        lines.append("  The video player never logged that it finished (a sign of Kodi bug 31334)")
    lines.append("  File: %s/%s.log" % (box["folder"], s["file"]))
    return "\n".join(lines)


def overview(boxes):
    found = [(s.get("ended") or "", box, s) for box, sessions in boxes for s in sessions if s["kind"] != "ok"]
    found.sort(key=lambda x: x[0], reverse=True)
    out = ["CRASHES", ""] + ([describe(b, s) + "\n" for _, b, s in found] or ["None so far.\n"]) + ["TVS", ""]
    for box, _ in boxes:
        out.append("%s  (last seen %s)" % (box["folder"], box.get("seen", "")))
        out.append("  %s, Kodi %s" % (box.get("system", ""), box.get("kodi", "")))
        major = int((re.match(r"\d+", box.get("kodi", "")) or [0])[0])
        bad = {a for a, _ in analyse.wrong_players(box.get("addons", {}), major)}
        for aid, ver in sorted(box.get("addons", {}).items()):
            out.append("  %s %s%s" % (aid, ver, "   <-- not made for this Kodi" if aid in bad else ""))
        for label, value in box.get("settings", {}).items():
            out.append("  %s: %s" % (label, value))
        out.append("")
    return "\n".join(out)
