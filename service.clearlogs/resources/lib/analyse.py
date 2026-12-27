# -*- coding: utf-8 -*-
"""Works out from a log and a crash report what happened. No Kodi in here."""
import re

_STAMP = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)")
_FRAME = re.compile(r"^#(\d+)\s+(?:0x[0-9a-f]+ in )?(.+)$")
_DULL = re.compile(r"^(\?\?|raise|abort|gsignal|__|_start|clone|start_thread|std::|operator|pthread|kill|poll|select|nanosleep|"
                   r"syscall|futex|<signal|malloc|free\b|cfree|_int_|mem(cpy|move|set)|str(len|cmp))")


def stamps(text):
    """(first, last) time in the log as 'YYYY-MM-DD HH:MM:SS', or ('', '')."""
    lines = text.splitlines()
    first = next((m for m in map(_STAMP.match, lines) if m), None)
    last = next((m for m in map(_STAMP.match, reversed(lines)) if m), None)
    return (" ".join(first.groups()) if first else "", " ".join(last.groups()) if last else "")


def closed_cleanly(text):
    tail = text[-20000:].lower()
    return "exiting the application" in tail or "application stopped" in tail or "stopping the application" in tail


def player_never_finished(text):
    """True if the last video was closed but its player thread never logged its
    own end. Kodi then still draws from a player that is gone and crashes
    (github.com/xbmc/xbmc/issues/31334)."""
    start = text.rfind("VideoPlayer::OpenFile")
    if start < 0:
        return False
    rest = text[start:]
    return "CVideoPlayer::CloseFile()" in rest and "CVideoPlayer::OnExit()" not in rest


def player_used(text):
    """The player add-on the last video went through, if any."""
    rest = text[max(text.rfind("VideoPlayer::OpenFile"), 0):]
    for aid, name in (("inputstream.ffmpegdirect", "FFmpeg Direct"), ("inputstream.adaptive", "InputStream Adaptive")):
        if aid in rest:
            return name
    return ""


def crash_frames(report, most=6):
    """Named functions at the top of the thread that crashed."""
    at = report.find("Program terminated with signal")
    report = report[at if at >= 0 else 0:]
    # LibreELEC's report lists every thread, the one that crashed often last
    current = re.search(r"^\[Current thread is (\d+)\b", report, re.M)
    if current:
        own = re.search(r"^Thread %s \(.*?(?=^Thread \d+ \(|^#{5,}|\Z)" % current.group(1), report, re.M | re.S)
        if own:
            report = own.group(0)
    lines = report.splitlines()
    frames, begun, top = [], False, ""
    for line in lines:
        m = _FRAME.match(line.strip())
        if m:
            f = m.group(2)
            if begun and m.group(1) == "0":
                if f == top:
                    continue        # gdb shows the top line twice
                if frames:
                    break           # the next thread
            if m.group(1) == "0":
                begun, top = True, f
            if not _DULL.match(f):
                frames.append(re.sub(r"\s*\(.*$", "", f) + (" [" + f.rsplit("/", 1)[-1] + "]" if " from " in f else ""))
                if len(frames) >= most:
                    break
    return frames


def crash_signal(report):
    m = re.search(r"terminated with signal (\w+)", report)
    return m.group(1) if m else ""


def reason(frames, report, never_finished):
    joined = " ".join(frames)
    if frames and frames[0].startswith(("av_log", "av_vlog")):
        return "a player add-on that Kodi had already unloaded, most likely FFmpeg Direct (ClearIPTV 1.4.4 prevents this)"
    if "DriveRenderLoop" in joined:
        if never_finished:
            return "Kodi was still drawing from a video player that had broken off (Kodi bug 31334)"
        return "Kodi's screen drawing"
    if re.search(r"ffmpegdirect|TimeshiftStream|TimeshiftBuffer|FFmpegStream|FFmpegCatchup", joined):
        return "FFmpeg Direct, the player for pausing live TV"
    if "inputstream.adaptive" in joined:
        return "InputStream Adaptive"
    if re.search(r"pvr\.|PVR", joined):
        return "Kodi's live TV section"
    if re.search(r"libpython|_Py|PyEval|PyObject|PyThread", joined):
        return "Python, which runs the add-ons"
    if re.search(r"dri|GBM|EGL|mesa|gallium|WinSystem", joined):
        return "Kodi's graphics"
    if frames:
        return frames[0]
    return "not named in the report"


def session(log, report=""):
    first, last = stamps(log)
    never = player_never_finished(log)
    frames = crash_frames(report) if report else []
    if report:
        kind = "crash"
    elif closed_cleanly(log):
        kind = "ok"
    else:
        kind = "cut"        # power cut, or a crash with no report
    out = {"kind": kind, "started": first, "ended": last, "player_never_finished": never,
           "player": player_used(log)}
    if report:
        out.update(signal=crash_signal(report), frames=frames, reason=reason(frames, report, never))
    return out


def shorten(text, head=1_000_000, tail=4_000_000):
    if len(text) <= head + tail:
        return text
    return text[:head] + "\n\n... ClearLogs left out %d characters here ...\n\n" % (len(text) - head - tail) + text[-tail:]


def wrong_players(addons, kodi_major):
    """Player add-ons made for another Kodi: [(id, version)]."""
    bad = []
    for aid, ver in sorted(addons.items()):
        m = re.match(r"(\d+)\.", ver or "")
        if m and re.match(r"(inputstream\.(adaptive|ffmpegdirect|rtmp)|pvr\.)", aid) and int(m.group(1)) != kodi_major:
            bad.append((aid, ver))
    return bad
