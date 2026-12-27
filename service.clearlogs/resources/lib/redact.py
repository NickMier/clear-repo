# -*- coding: utf-8 -*-
"""Takes logins, passwords and keys out of log text. No Kodi in here."""
import re
from urllib.parse import quote, quote_plus

GONE = "[removed]"
_S = r"(?:/|%2F|%252F)"            # a slash, also inside an encoded address
_V = r"(?:(?!%2F|%252F|%3F|%253F|%26|%2526|%7C|%257C)[^/\s\"'<>|?&#])+"
_NAMES = (r"(?:user(?:name)?|pass(?:word|wd)?|pwd|pin|token|access_token|refresh_token|auth(?:_token|key)?|"
          r"api_?key|apikey|client_secret|client_id|secret|device_code|session(?:_?id)?|sid|sig(?:nature)?)")

_RULES = [
    # smb://user:password@nas, http://user:password@host
    (re.compile(r"((?::|%3A|%253A)" + _S + _S + r")[^/@\s\"'<>]+?(@|%40)", re.I), r"\1" + GONE + r"\2"),
    # Xtream: /live/user/password/123.ts, also movie, series, timeshift
    (re.compile(r"(" + _S + r"(?:live|movie|series|timeshift)" + _S + r")" + _V + _S + _V + r"(?=" + _S + r")", re.I),
     r"\1" + GONE + "/" + GONE),
    # Xtream's short form: http://host:8080/user/password/123
    (re.compile(r"(https?(?::|%3A|%253A)" + _S + _S + r"(?:(?!%2F|%252F)[^/\s\"'<>])+" + _S + r")"
                r"(?!live|movie|series|timeshift|hls|\[removed)" + _V + _S + _V + r"(" + _S + r"\d+(?:\.\w+)?)(?![\w/%.-])", re.I),
     r"\1" + GONE + "/" + GONE + r"\2"),
    # name=value, name%3Dvalue
    (re.compile(r"(\b|_|%26|%3F|%2526|%253F)(" + _NAMES + r")(=|%3D|%253D)"
                r"(?:(?!%26|%2526)[^&\s\"'<>|,;)])+", re.I), r"\1\2\3" + GONE),
    # "name": "value"
    (re.compile(r"([\"'][\w.-]*" + _NAMES + r"[\"']\s*:\s*)([\"'])(?:(?!\2).)+\2", re.I), r"\1\2" + GONE + r"\2"),
    (re.compile(r"((?:authorization|x-api-key|cookie|set-cookie|trakt-api-key)[\"']?\s*[:=]\s*[\"']?)[^\"'\r\n]+", re.I),
     r"\1" + GONE),
    (re.compile(r"(\bbearer\s+)[\w.~+/=-]{8,}", re.I), r"\1" + GONE),
]

_SECRET_ID = re.compile(
    r"pass(word|wd)?\b|pass(word|wd)?$|pwd|token|secret|api_?key|apikey|auth|user(name)?$|login|refresh|device_?code|"
    r"client_?id|xtream_(user|pass)|\bpin\b|_pin$|\.pin$", re.I)
_PLAIN = {"true", "false", "none", "null", "admin", "kodi", "default", "username", "password", "guest", "root", "disabled",
          "enabled", "libreelec"}


def secrets_from_settings(xml_text):
    """Values of settings that look like a login, so they can be found anywhere."""
    found = set()
    for sid, body in re.findall(r"<setting\b[^>]*?\bid=\"([^\"]+)\"[^>]*?>([^<]+)</setting>", xml_text):
        if _SECRET_ID.search(sid):
            found.add(body)
    for tag in re.findall(r"<setting\b[^>]*?/>", xml_text):   # the old layout: value="..."
        i, v = re.search(r"\bid=\"([^\"]+)\"", tag), re.search(r"\bvalue=\"([^\"]+)\"", tag)
        if i and v and _SECRET_ID.search(i.group(1)):
            found.add(v.group(1))
    out = set()
    for v in found:
        for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
            v = v.replace(a, b)
        v = v.strip()
        if len(v) >= 5 and v.lower() not in _PLAIN and not re.fullmatch(r"\d{1,5}|\d+\.\d+", v) and "://" not in v:
            out.add(v)
    return out


_USER = re.compile(r"\buser(?:name)?=([^&\s\"'<>|,;%\[\]]{5,})", re.I)


class Redactor:
    def __init__(self, secrets=()):
        self._secrets = set(secrets)
        self._known = self._pattern(self._secrets)

    @staticmethod
    def _pattern(secrets):
        forms = set()
        for s in secrets:
            forms.update((s, quote(s, safe=""), quote_plus(s), quote(quote(s, safe=""), safe="")))
        forms = sorted(forms, key=len, reverse=True)
        return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(map(re.escape, forms)) + r")(?![A-Za-z0-9])") if forms else None

    def __call__(self, text):
        # A user name in a web address can turn up bare elsewhere (file names)
        extra = {u for u in _USER.findall(text) if u.lower() not in _PLAIN} - self._secrets
        known = self._pattern(self._secrets | extra) if extra else self._known
        if known:
            text = known.sub(GONE, text)
        for rule, new in _RULES:
            text = rule.sub(new, text)
        return text
