# -*- coding: utf-8 -*-
"""Channel names and stations.

Providers list the same station several times ("UK ▎SKY SPORTS NEWS FHD ◉ rec",
"UK ▎SKY SPORTS NEWS HD", "... SD"). Here those become one station with a
neat name ("Sky Sports News"), a list of copies best-first, and keys for
matching the TV guide.
"""
import re
import unicodedata

QUALITY_LABELS = {4: "4K", 3: "FHD", 2: "HD", 1: "SD"}
_QUALITY_PATTERNS = [
    (4, re.compile(r"(?<![A-Za-z0-9])(?:4K|UHD|2160P?)(?![A-Za-z0-9])", re.I)),
    (3, re.compile(r"(?<![A-Za-z0-9])(?:FHD|FULL\s*HD|1080[PI]?)(?![A-Za-z0-9])", re.I)),
    (2, re.compile(r"(?<![A-Za-z0-9])(?:HD|720P?)(?![A-Za-z0-9])", re.I)),
    (1, re.compile(r"(?<![A-Za-z0-9])(?:SD|576[PI]?|480[PI]?|LQ)(?![A-Za-z0-9])", re.I)),
]
_SUPERSCRIPTS = re.compile(r"[\u1d2c-\u1d6a\u2070-\u209f\u00b9\u00b2\u00b3]+")
_SYMBOLS = re.compile(r"[\u25a0-\u25ff\u2580-\u259f\u2600-\u27bf\u2b00-\u2bff\u2190-\u21ff\U0001F000-\U0001FAFF\u2022\u00b7\u2502\u2503\u2551|]+")
_JUNK_WORDS = re.compile(
    r"(?<![A-Za-z0-9])(?:rec|raw|vip|backup|bkp|alt|hevc|h\.?265|h\.?264|x265|fps|50fps|60fps|multi|"
    r"\(?b\)?|test|new|live)(?![A-Za-z0-9])",
    re.I,
)
_PREFIX = re.compile(
    r"^\s*(?:[\[\(|]\s*)?([A-Za-z]{2,3})(?:\s*[\]\)|])?\s*(?:[\u2580-\u259f\u2502\u2503|:\-\u2013\u2014\u00b7\u2022]+|\s{1})\s*"
)
_KEEP_UPPER = {
    "BBC", "ITV", "ITVX", "TNT", "BT", "ESPN", "CNN", "MTV", "UK", "US", "USA", "TV", "TLC", "AMC", "CBS",
    "ABC", "NBC", "RTE", "STV", "S4C", "UFC", "WWE", "NBA", "NFL", "NHL", "MLB", "PGA", "EFL", "SPL", "F1",
    "BEIN", "MUTV", "LFC", "PL", "GB", "HBO", "CBBC", "CNBC", "MSNBC", "BET", "QVC", "HGTV", "DAZN", "TG4", "RT",
    "LBC", "TCM", "FX", "SYFY", "E4", "ID", "DMAX", "BBC1", "BBC2", "BBC3", "BBC4", "PBS", "ITV1", "ITV2",
    "ITV3", "ITV4", "CH4", "CH5", "C4", "S4C", "SKY", "UEFA", "FIFA", "LALIGA",
}
_TITLE_EXCEPTIONS = {"SKY": "Sky", "LALIGA": "LaLiga", "BEIN": "beIN", "DAZN": "DAZN"}
_SMALL = {"and", "of", "the", "on", "in", "a", "de"}
_COUNTRIES = {
    "UK", "GB", "US", "USA", "IE", "IRL", "CA", "AU", "NZ", "FR", "DE", "NL", "BE", "ES", "IT", "PT", "PL",
    "TR", "AR", "IN", "PK", "SE", "NO", "DK", "FI", "AL", "RO", "BG", "GR", "HR", "RS", "BA", "MK", "CZ",
    "SK", "HU", "SI", "RU", "UA", "IL", "EX", "AF", "AFR", "LAT", "MX", "BR", "CH", "AT", "EU", "INT",
}


def _clean_text(name):
    text = unicodedata.normalize("NFKC", name or "")
    text = _SUPERSCRIPTS.sub(" ", text)
    return text


def split_prefix(name):
    """('UK', 'SKY SPORTS NEWS FHD') from 'UK ▎SKY SPORTS NEWS FHD'."""
    text = _clean_text(name).strip()
    m = _PREFIX.match(text)
    if m and m.group(1).upper() in _COUNTRIES and len(text) > m.end():
        return m.group(1).upper(), text[m.end():]
    return "", text


def quality_of(name):
    """4 = 4K, 3 = FHD, 2 = HD, 1 = SD, 0 = not stated."""
    _, rest = split_prefix(name)
    for rank, pattern in _QUALITY_PATTERNS:
        if pattern.search(rest):
            return rank
    return 0


def _strip(rest):
    for _rank, pattern in _QUALITY_PATTERNS:
        rest = pattern.sub(" ", rest)
    rest = _SYMBOLS.sub(" ", rest)
    rest = _JUNK_WORDS.sub(" ", rest)
    rest = re.sub(r"[\[\]\(\){}]", " ", rest)
    rest = re.sub(r"\s*[-_:]+\s*$", "", rest)
    rest = re.sub(r"^\s*[-_:]+\s*", "", rest)
    return re.sub(r"\s+", " ", rest).strip()


def _title_word(word):
    up = word.upper()
    if up in _TITLE_EXCEPTIONS:
        return _TITLE_EXCEPTIONS[up]
    if up in _KEEP_UPPER or any(ch.isdigit() for ch in word) or not word.isalpha():
        return up if word.isalpha() or up in _KEEP_UPPER else word
    return word.capitalize()


def pretty_name(name):
    """'UK ▎SKY SPORTS NEWS FHD ◉ rec' -> 'Sky Sports News'."""
    _, rest = split_prefix(name)
    cleaned = _strip(rest) or (name or "").strip()
    letters = [c for c in cleaned if c.isalpha()]
    shouting = letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.7
    if not shouting:
        return cleaned
    words = cleaned.split(" ")
    out = []
    for i, w in enumerate(words):
        if i and w.lower() in _SMALL:
            out.append(w.lower())
        else:
            out.append(_title_word(w))
    return " ".join(out)


def _compact(text):
    text = _clean_text(text).lower().replace("&", "and").replace("+", "plus")
    text = re.sub(r"[^a-z0-9]+", "", text)
    text = re.sub(r"sport(?!s)", "sports", text)
    return text


def station_key(name):
    """Same for every copy of a station: country + tidy name."""
    country, rest = split_prefix(name)
    return f"{country.lower()}:{_compact(_strip(rest))}"


def guide_key(text):
    """Key for matching channel names to TV guide ids and names
    ('SkySportsNews.uk', 'Sky Sports News HD', 'UK ▎SKY SPORTS NEWS FHD')."""
    text = _clean_text(text or "").strip()
    text = re.sub(r"\.(?:[a-z]{2,3})$", "", text, flags=re.I)  # SkySportsNews.uk
    _country, rest = split_prefix(text)
    return _compact(_strip(rest))


def merge_streams(streams, name_of=lambda s: s.get("name", "")):
    """Groups provider streams into stations, keeping the order of each
    station's first appearance. Returns [{'key', 'name', 'variants': [(rank, stream), ...best first]}]."""
    stations, order = {}, []
    for s in streams:
        raw = name_of(s)
        key = station_key(raw)
        if not key.split(":", 1)[1]:
            key = f"raw:{raw}"
        if key not in stations:
            stations[key] = {"key": key, "name": pretty_name(raw), "variants": []}
            order.append(key)
        stations[key]["variants"].append((quality_of(raw), s))
    out = []
    for key in order:
        st = stations[key]
        # best first; a copy with no stated quality counts as HD
        st["variants"].sort(key=lambda v: -(v[0] or 2))
        out.append(st)
    return out


def pick_variant(variants, preferred=0):
    """Index of the copy to play. preferred 0 = best available; otherwise the
    highest copy not above it (or the lowest there is)."""
    if not variants:
        return 0
    if not preferred:
        return 0
    for i, (rank, _s) in enumerate(variants):
        if (rank or 2) <= preferred:
            return i
    return len(variants) - 1


def quality_label(rank):
    return QUALITY_LABELS.get(rank or 0, "")
