# -*- coding: utf-8 -*-
"""Easynews as a ClearStream direct-link provider.

Uses the Easynews member search with the username and password from
ClearStream settings > Sources. Links play straight from Easynews, so no
debrid service is needed for these.
"""
import base64
import re
from urllib.parse import quote

import requests

from resources.lib.modules.globals import g

SEARCH_URL = "https://members.easynews.com/2.0/search/solr-search/advanced"
VIDEO_EXT = "m4v,3gp,mov,divx,xvid,wmv,avi,mpg,mpeg,mp4,mkv,avc,flv,webm"
BASE_PARAMS = {
    "st": "adv", "sb": 1, "fex": VIDEO_EXT, "fty[]": "VIDEO", "spamf": 1, "u": "1",
    "gx": 1, "pno": 1, "sS": 3, "s1": "relevance", "s1d": "-", "s2": "dsize",
    "s2d": "-", "s3": "dtime", "s3d": "-", "pby": 500, "safeO": 1,
}


def auth_header(user=None, password=None):
    user = user if user is not None else g.get_setting("clear.easynews.user")
    password = password if password is not None else g.get_setting("clear.easynews.pass")
    if not user or not password:
        return None
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def clean(text):
    text = (text or "").lower().replace("&", "and")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_the(text):
    return text[4:] if text.startswith("the ") else text


def title_matches(release, titles, marker):
    """True when the part of the release name before marker (a year or
    SxxEyy) is one of the titles."""
    name = clean(release)
    marker = clean(marker)
    if not marker or f" {marker}" not in f" {name} ":
        return False
    before = f" {name} ".split(f" {marker} ", 1)[0].strip()
    wanted = {_strip_the(clean(t)) for t in titles if t}
    return _strip_the(before) in wanted


def too_short(duration):
    """Easynews durations look like '42m 10s' or '1h 3m'; skip clips."""
    duration = (duration or "").strip()
    return bool(re.match(r"^\d+s", duration) or re.match(r"^[0-5]m", duration))


def parse_results(results, titles, markers, auth):
    down_url = results.get("downURL")
    farm, port = results.get("dlFarm"), results.get("dlPort")
    found = []
    if not down_url:
        return found
    for item in results.get("data", []):
        try:
            post_hash, post_title, ext = item["0"], item["10"], item["11"]
            if item.get("virus") or str(item.get("type", "VIDEO")).upper() != "VIDEO":
                continue
            if too_short(item.get("14", "")):
                continue
            if not any(title_matches(post_title, titles, m) for m in markers):
                continue
            path = quote(f"/{farm}/{port}/{post_hash}{ext}/{post_title}{ext}")
            try:
                size_mb = int(int(item.get("rawSize", 0)) / 1048576)
            except (TypeError, ValueError):
                size_mb = 0
            found.append({
                "release_title": f"{post_title}{ext}",
                "url": f"{down_url}{path}|Authorization={quote(auth)}",
                "size": size_mb,
                "provider_name_override": "EASYNEWS",
                "clear_direct": True,
            })
        except (KeyError, TypeError):
            continue
    return found


def resolve(url):
    return url


def search(query, safe=True):
    auth = auth_header()
    if not auth:
        return None, None
    params = dict(BASE_PARAMS, gps=query, safeO=1 if safe else 0)
    try:
        response = requests.get(SEARCH_URL, params=params, headers={"Authorization": auth}, timeout=20)
    except requests.exceptions.RequestException as e:
        g.log(f"Easynews search failed: {e}", "warning")
        return None, auth
    if response.status_code == 401:
        g.log("Easynews rejected the username or password", "warning")
        return None, auth
    try:
        return response.json(), auth
    except ValueError:
        return None, auth


def check_account():
    """Returns (ok, message) for the settings button."""
    if not auth_header():
        return False, "missing"
    auth = auth_header()
    try:
        response = requests.get(
            SEARCH_URL, params=dict(BASE_PARAMS, gps="test", pby=1), headers={"Authorization": auth}, timeout=15
        )
    except requests.exceptions.RequestException:
        return False, "network"
    if response.status_code == 401:
        return False, "login"
    return response.ok, "ok" if response.ok else "network"


class sources:  # noqa: N801 - name required by ClearStream's provider loader
    def movie(self, title, year, imdb=None, simple_info=None, info=None):
        simple_info = simple_info or {}
        titles = [title] + list(simple_info.get("aliases", []))
        try:
            y = int(year)
            markers = [str(y), str(y - 1), str(y + 1)]
        except (TypeError, ValueError):
            return []
        query = re.sub(r"[^A-Za-z0-9\s.-]+", "", title.replace("&", "and"))
        return self._go(query, titles, markers)

    def episode(self, simple_info, info):
        show = simple_info.get("show_title", "")
        try:
            marker = "S%02dE%02d" % (int(simple_info["season_number"]), int(simple_info["episode_number"]))
        except (KeyError, TypeError, ValueError):
            return []
        titles = [show] + list(simple_info.get("show_aliases", []))
        query = "%s %s" % (re.sub(r"[^A-Za-z0-9\s.-]+", "", show.replace("&", "and")), marker)
        return self._go(query, titles, [marker])

    def _go(self, query, titles, markers):
        safe = str(g.get_setting("clear.easynews.safe") or "true").lower() == "true"
        results, auth = search(query, safe=safe)
        if not results or not auth:
            return []
        return parse_results(results, titles, markers, auth)
