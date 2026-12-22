# -*- coding: utf-8 -*-
"""Sports finder: every upcoming showing of a team (or anything else) across
the TV guide."""
import re


def term_pattern(term):
    words = [re.escape(w) for w in (term or "").strip().split() if w]
    if not words:
        return None
    return re.compile(r"(?<![A-Za-z0-9])" + r"\s+".join(words) + r"(?![A-Za-z0-9])", re.I)


def find(programs, term, now, parse_time, horizon_days=10, offset=0.0, playable=None, limit=200):
    """[(start, stop, guide_id, programme)] whose title mentions the term, from now (including what's on) to
    `horizon_days` ahead. Only guide channels in `playable` if given.
    Title matches come first on the same start time; repeats on several
    copies of a channel are left to the caller."""
    pattern = term_pattern(term)
    if not pattern:
        return []
    until = now + horizon_days * 86400
    hits = []
    for cid, progs in (programs or {}).items():
        if playable is not None and cid not in playable:
            continue
        for p in progs:
            title = p.get("title") or ""
            in_title = bool(pattern.search(title))
            if not in_title:
                continue  # descriptions mention teams in previews and news: too noisy
            start = parse_time(p.get("start", "")) + offset
            stop = parse_time(p.get("stop", "")) + offset
            if not start or stop <= now or start > until:
                continue
            hits.append((start, 0 if in_title else 1, stop, cid, p))
    hits.sort(key=lambda h: (h[0], h[1]))
    out, seen = [], set()
    for start, _rank, stop, cid, p in hits:
        key = (int(start), cid)
        if key in seen:
            continue
        seen.add(key)
        out.append((start, stop, cid, p))
        if len(out) >= limit:
            break
    return out


_VERSUS = re.compile(r"\s+(?:v|vs|versus|@)\.?\s+", re.I)


def suggestions(programs, now, parse_time, horizon_days=10):
    """Names to offer while typing: the teams in "Celtic v Rangers" titles that are coming up, then the titles."""
    until = now + horizon_days * 86400
    teams, titles = {}, {}
    for progs in (programs or {}).values():
        for p in progs:
            title = (p.get("title") or "").strip()
            if not title or title in titles:
                continue
            stop, start = parse_time(p.get("stop", "")), parse_time(p.get("start", ""))
            if not start or stop <= now or start > until:
                continue
            titles[title] = True
            sides = _VERSUS.split(title)
            if len(sides) == 2:
                # "Live: SPFL: Celtic v Rangers - Highlights" -> Celtic, Rangers
                for side in (re.split(r"[:|]\s+|\s[-\u2013]\s", sides[0])[-1], re.split(r"[:|,(]|\s[-\u2013]\s", sides[1])[0]):
                    side = side.strip(" .-")
                    if 1 < len(side) <= 30:
                        teams[side] = True
    return list(teams) + list(titles)
