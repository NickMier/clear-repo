# -*- coding: utf-8 -*-
"""TVs in other rooms: the Kodi boxes ClearStream can send to or watch
together with.

Each TV announces itself through the sync folder (name, IP and the web
server port Kodi is set to). On top of that you can add TVs by hand, or
change any TV's name, IP, port, username and password - for custom ports,
fixed addresses, or a different password in one room. Your changes are
shared with every TV through the sync folder, so you set them up once.
"""
import json
import time

import xbmc
import xbmcgui

from resources.lib.modules.clear_features import _read, _write
from resources.lib.modules.globals import g

STORE = "clear_tvs.json"
FIELDS = ("name", "ip", "port", "user", "pass", "hidden", "manual", "quality")


# ------------------------------------------------------------ addresses --
def valid_ip(value):
    import ipaddress

    try:
        ip = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_unspecified or ip.is_link_local)


def local_ip():
    """This TV's address on the home network. Kodi's own Network.IPAddress
    answers "Busy" while the box is starting up, so ask the network first:
    the address used to reach the NAS (or the internet) is the right one."""
    import re
    import socket

    from resources.lib.modules import clear_sync

    host = None
    found = re.match(r"^[a-z]+://(?:[^@/]*@)?([^/:]+)", clear_sync._folder() or "", re.I)
    if found:
        host = found.group(1)
    for target in [t for t in (host, "8.8.8.8") if t]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect((target, 80))  # no packet is sent for UDP connect
                ip = s.getsockname()[0]
            finally:
                s.close()
            if valid_ip(ip):
                return ip
        except (OSError, socket.gaierror):
            continue
    for _ in range(10):
        ip = xbmc.getInfoLabel("Network.IPAddress")
        if valid_ip(ip):
            return ip
        xbmc.sleep(300)
    return None


# ---------------------------------------------------------------- storage --
def load_overrides():
    return _read(STORE, {})


def tv_apply(event):
    """tv_set / tv_del events, from this TV or another one. Newest wins."""
    data = load_overrides()
    key = str(event["id"])
    cur = data.get(key) or {}
    if cur.get("at", 0) > event.get("at", 0):
        return
    if event["t"] == "tv_del":
        data.pop(key, None)
    else:
        merged = dict(cur)
        for f in FIELDS:
            if f in event:
                if event[f] in (None, ""):
                    merged.pop(f, None)
                else:
                    merged[f] = event[f]
        merged["at"] = event.get("at", time.time())
        data[key] = merged
    _write(STORE, data)


def _change(tv_id, t="tv_set", **fields):
    from resources.lib.modules import clear_sync

    ev = dict(fields, id=str(tv_id), at=time.time(), t=t)
    tv_apply(ev)
    clear_sync.record(t, **{k: v for k, v in ev.items() if k != "t"})


# ------------------------------------------------------------------ lists --
def _auto_devices():
    """TVs that announced themselves in the sync folder."""
    import xbmcvfs

    from resources.lib.modules import clear_sync
    from resources.lib.modules.clear_features import _devices_dir

    d = _devices_dir()
    if not d or not xbmcvfs.exists(d):
        return []
    out = []
    _dirs, files = xbmcvfs.listdir(d)
    for f in files:
        if not f.endswith(".json"):
            continue
        try:
            info = json.loads(clear_sync._remote_read_text(d + f) or "{}")
        except ValueError:
            continue
        if info.get("id"):
            out.append(info)
    return out


def merge(auto, overrides, my_id, include_hidden=False):
    tvs = {}
    for info in auto:
        if info["id"] == my_id or time.time() - info.get("updated", 0) > 30 * 86400:
            continue
        tv = dict(info, source="auto")
        tvs[info["id"]] = tv
    for key, o in overrides.items():
        if key == my_id:
            continue
        if key in tvs:
            tv = tvs[key]
            for f in FIELDS:
                if f in o:
                    tv[f] = o[f]
            if any(f in o for f in ("name", "ip", "port")):
                tv["source"] = "edited"
        elif o.get("manual") and o.get("ip"):
            tvs[key] = dict(o, id=key, source="manual", web=True)
    # a TV added by hand that also announces itself: keep only the one you added
    manual_ips = {t.get("ip") for t in tvs.values() if t["source"] == "manual"}
    tvs = {k: t for k, t in tvs.items() if t["source"] == "manual" or t.get("ip") not in manual_ips}
    out = [t for t in tvs.values() if include_hidden or not t.get("hidden")]
    for t in out:
        t["ip_ok"] = valid_ip(t.get("ip"))
        try:
            t["port"] = int(t.get("port") or 8080)
        except (TypeError, ValueError):
            t["port"] = 8080
    return sorted(out, key=lambda t: (t.get("name") or "").lower())


def all_tvs(include_hidden=False):
    from resources.lib.modules import clear_sync

    return merge(_auto_devices(), load_overrides(), clear_sync.device()["id"], include_hidden)


def find(tv_id, include_hidden=True):
    return next((t for t in all_tvs(include_hidden) if t["id"] == str(tv_id)), None)


def describe(tv):
    if not tv.get("ip_ok", valid_ip(tv.get("ip"))):
        return f"{tv.get('name') or '?'}  [COLOR FFFFC857]{g.get_language_string(31153)}[/COLOR]"
    return f"{tv.get('name') or '?'}  [COLOR FF8F9BB3]{tv.get('ip')}:{tv.get('port')}[/COLOR]"


# ------------------------------------------------------------- talking to --
def creds(tv):
    user = tv.get("user") or g.get_setting("clear.remoteUser") or "kodi"
    pwd = tv.get("pass") or g.get_setting("clear.remotePass") or ""
    return user, pwd


def rpc(tv, method, timeout=2.0, **params):
    """JSON-RPC call to another TV. PermissionError = wrong password."""
    import requests

    r = requests.post(
        f"http://{tv['ip']}:{int(tv.get('port') or 8080)}/jsonrpc",
        json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1},
        auth=creds(tv),
        timeout=timeout,
    )
    if r.status_code == 401:
        raise PermissionError("login")
    r.raise_for_status()
    data = r.json() or {}
    if "error" in data:
        raise IOError(data["error"].get("message", "refused"))
    return data.get("result")


def test(tv):
    """(ok, message)"""
    if not valid_ip(tv.get("ip")):
        return False, g.get_language_string(31154)
    try:
        if rpc(tv, "JSONRPC.Ping", timeout=4) != "pong":
            return False, g.get_language_string(31127)
        app = rpc(tv, "Application.GetProperties", timeout=4, properties=["name", "version"]) or {}
        v = app.get("version") or {}
        has_cs = rpc(tv, "Addons.GetAddonDetails", timeout=4, addonid="plugin.video.clearstream", properties=["enabled"])
        enabled = ((has_cs or {}).get("addon") or {}).get("enabled")
    except PermissionError:
        return False, g.get_language_string(31125)
    except IOError as e:
        if "addon" in str(e).lower() or "invalid params" in str(e).lower():
            return True, g.get_language_string(31128)
        return False, g.get_language_string(31126)
    except Exception:
        return False, g.get_language_string(31126)
    kodi = f"{app.get('name', 'Kodi')} {v.get('major', '')}.{v.get('minor', '')}".strip()
    if not enabled:
        return True, g.get_language_string(31128) + f" ({kodi})"
    return True, g.get_language_string(31124).format(kodi)


# ------------------------------------------------------------------- menus --
def manage_menu():
    from resources.lib.modules import clear_sync
    from resources.lib.modules.clear_features import _jsonrpc_local

    me = clear_sync.device()
    port = (_jsonrpc_local("Settings.GetSettingValue", setting="services.webserverport") or {}).get("value") or 8080
    web = bool((_jsonrpc_local("Settings.GetSettingValue", setting="services.webserver") or {}).get("value"))
    state = "" if web else "  [COLOR FFFF6B6B]" + g.get_language_string(30977) + "[/COLOR]"
    my_q = quality_label((load_overrides().get(me["id"]) or {}).get("quality"))
    g.add_directory_item(
        g.get_language_string(31113).format(f"{me['name']}  [COLOR FF8F9BB3]{local_ip() or '?'}:{port}  \u00b7  {my_q}[/COLOR]{state}"),
        action="clearTvQuality",
        id=me["id"],
        is_folder=False,
        description=g.get_language_string(31114) + " " + g.get_language_string(31283),
        menu_item=g.create_icon_dict("list_liked", g.ICONS_PATH),
    )
    g.add_directory_item(
        g.get_language_string(31115),
        action="clearTvAdd",
        is_folder=False,
        description=g.get_language_string(31116),
        menu_item=g.create_icon_dict("list_liked", g.ICONS_PATH),
    )
    tvs = all_tvs(include_hidden=True)
    if tvs:
        g.add_directory_item(
            g.get_language_string(31117),
            action="clearTvTestAll",
            is_folder=False,
            description=g.get_language_string(31118),
            menu_item=g.create_icon_dict("list_liked", g.ICONS_PATH),
        )
    for tv in tvs:
        tag = {"auto": 31119, "edited": 31120, "manual": 31121}[tv["source"]]
        label = describe(tv) + f"  [COLOR FF8F9BB3]\u00b7 {quality_label(tv.get('quality'))} \u00b7 {g.get_language_string(tag)}[/COLOR]"
        if tv.get("hidden"):
            label = f"[COLOR FF6B7280]{tv.get('name')} - {g.get_language_string(31122)}[/COLOR]"
        g.add_directory_item(
            label,
            action="clearTvEdit",
            id=tv["id"],
            is_folder=False,
            description=g.get_language_string(31123),
            menu_item=g.create_icon_dict("list_liked", g.ICONS_PATH),
        )
    g.close_directory(g.CONTENT_MENU)


def _ask_ip(default=""):
    value = xbmcgui.Dialog().input(g.get_language_string(31131), default, type=xbmcgui.INPUT_IPADDRESS)
    return value.strip() if value and value.strip() not in ("", "0.0.0.0") else None


def _ask_port(default=8080):
    value = xbmcgui.Dialog().input(g.get_language_string(31132), str(default), type=xbmcgui.INPUT_NUMERIC)
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def _ask_text(label_id, default="", hidden=False):
    option = xbmcgui.ALPHANUM_HIDE_INPUT if hidden else 0
    return xbmcgui.Dialog().input(g.get_language_string(label_id), default, option=option)


def add_tv():
    import uuid

    dialog = xbmcgui.Dialog()
    name = _ask_text(31130)
    if not name:
        return
    ip = _ask_ip()
    if not ip:
        return
    port = _ask_port()
    if not port:
        return
    tv = {"name": name.strip(), "ip": ip, "port": port}
    if dialog.yesno(g.ADDON_NAME, g.get_language_string(31133)):
        tv["user"] = _ask_text(31134, g.get_setting("clear.remoteUser") or "kodi") or ""
        tv["pass"] = _ask_text(31135, hidden=True) or ""
    ok, message = test(tv)
    if not ok and not dialog.yesno(g.ADDON_NAME, message + "[CR][CR]" + g.get_language_string(31136)):
        return
    _change("m" + uuid.uuid4().hex[:11], manual=True, **tv)
    g.notification(g.ADDON_NAME, g.get_language_string(31137).format(tv["name"]), time=3000)
    g.container_refresh()


def edit_tv(tv_id):
    dialog = xbmcgui.Dialog()
    tv = find(tv_id)
    if not tv:
        return
    while True:
        tv = find(tv_id)
        if not tv:
            return
        custom_login = bool(tv.get("user") or tv.get("pass"))
        options = [
            (31140, "test"),
            (31280, "quality"),
            (31141, "name"),
            (31142, "ip"),
            (31143, "port"),
            (31144, "login"),
        ]
        if custom_login:
            options.append((31145, "shared_login"))
        if tv["source"] == "edited":
            options.append((31146, "auto"))
        if tv["source"] == "manual":
            options.append((31147, "remove"))
        elif tv.get("hidden"):
            options.append((31148, "unhide"))
        else:
            options.append((31149, "hide"))
        labels = []
        for label_id, key in options:
            text = g.get_language_string(label_id)
            value = {
                "quality": quality_label(tv.get("quality")),
                "name": tv.get("name"),
                "ip": tv.get("ip"),
                "port": tv.get("port"),
                "login": (tv.get("user") or "") if custom_login else g.get_language_string(31150),
            }.get(key)
            labels.append(f"{text}  [COLOR FF8F9BB3]{value}[/COLOR]" if value not in (None, "") else text)
        choice = dialog.select(tv.get("name") or "?", labels)
        if choice < 0:
            break
        key = options[choice][1]
        if key == "test":
            ok, message = test(tv)
            dialog.ok(tv.get("name") or "?", message)
        elif key == "quality":
            choose_quality(tv_id, tv.get("name") or "")
        elif key == "name":
            new = _ask_text(31130, tv.get("name") or "")
            if new:
                _change(tv_id, name=new.strip())
        elif key == "ip":
            new = _ask_ip(tv.get("ip") or "")
            if new:
                _change(tv_id, ip=new)
        elif key == "port":
            new = _ask_port(tv.get("port") or 8080)
            if new:
                _change(tv_id, port=new)
        elif key == "login":
            user = _ask_text(31134, tv.get("user") or g.get_setting("clear.remoteUser") or "kodi")
            if user:
                pwd = _ask_text(31135, hidden=True)
                _change(tv_id, user=user, **{"pass": pwd or ""})
        elif key == "shared_login":
            _change(tv_id, user="", **{"pass": ""})
        elif key == "auto":
            _change(tv_id, name="", ip="", port="")
        elif key == "remove":
            if dialog.yesno(g.ADDON_NAME, g.get_language_string(31151).format(tv.get("name"))):
                _change(tv_id, t="tv_del")
                break
        elif key == "hide":
            _change(tv_id, hidden=True)
        elif key == "unhide":
            _change(tv_id, hidden="")
    g.container_refresh()


QUALITIES = ["4K", "1080p", "720p"]


def quality_label(q):
    return q if q in QUALITIES else g.get_language_string(31281)


def choose_quality(tv_id, name=""):
    """Picture quality for a TV, set from any TV. That TV keeps its own
    maximum quality (scraped results above it are never played) and the
    shared setup leaves it alone."""
    current = (load_overrides().get(str(tv_id)) or {}).get("quality")
    labels = [g.get_language_string(31281)] + QUALITIES
    choice = xbmcgui.Dialog().select(g.get_language_string(31282).format(name), labels, preselect=labels.index(current) if current in labels else 0)
    if choice < 0:
        return
    _change(tv_id, quality="" if choice == 0 else labels[choice])
    from resources.lib.modules import clear_sync

    if str(tv_id) == clear_sync.device()["id"]:
        clear_sync.enforce_device_quality()
    g.container_refresh()


def test_all():
    from concurrent.futures import ThreadPoolExecutor

    tvs = all_tvs()
    if not tvs:
        return
    progress = xbmcgui.DialogProgress()
    progress.create(g.ADDON_NAME, g.get_language_string(31152))
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(test, tvs))
    finally:
        progress.close()
    lines = []
    for tv, (ok, message) in zip(tvs, results):
        colour = "FF7FE0A0" if ok else "FFFF6B6B"
        lines.append(f"[B]{tv.get('name')}[/B]  {tv.get('ip')}:{tv.get('port')}[CR]   [COLOR {colour}]{message}[/COLOR]")
    xbmcgui.Dialog().textviewer(g.get_language_string(31117), "[CR][CR]".join(lines))
