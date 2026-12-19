# -*- coding: utf-8 -*-
"""Programme reminders.

Stored on this TV and, when a sync folder is set, merged with
cleariptv/reminders.json there so every TV knows them. Each TV asks its own
viewers when a programme starts.
"""
import json
import os
import time

LOCAL = "programme_reminders.json"
FIRED = "programme_reminders_fired.json"
SHARED = "reminders.json"
KEEP_DELETED = 7 * 86400


def make_id(station_key, start):
    return f"{station_key}|{int(start)}"


def merge(a, b, now=None):
    """Newest change per reminder wins; finished and old deletions drop out."""
    now = time.time() if now is None else now
    out = {}
    for src in (a or {}, b or {}):
        for rid, r in src.items():
            cur = out.get(rid)
            if cur is None or r.get("at", 0) > cur.get("at", 0):
                out[rid] = r
    for rid in list(out):
        r = out[rid]
        if r.get("deleted") and now - r.get("at", 0) > KEEP_DELETED:
            out.pop(rid)
        elif not r.get("deleted") and r.get("stop", 0) and r["stop"] < now - 3600:
            out.pop(rid)
    return out


def active(data):
    return {rid: r for rid, r in (data or {}).items() if not r.get("deleted")}


def due(data, fired, now=None, lead=60):
    """Reminders starting within `lead` seconds (or already on) not yet asked."""
    now = time.time() if now is None else now
    out = []
    for rid, r in active(data).items():
        if rid in fired:
            continue
        start, stop = r.get("start", 0), r.get("stop", 0) or r.get("start", 0) + 3600
        if start - lead <= now < stop:
            out.append((rid, r))
    return sorted(out, key=lambda x: x[1].get("start", 0))


class Store:
    """Local file + optional shared copy in the sync folder."""

    def __init__(self, profile_path, sync_dir="", vfs=None):
        self.local = os.path.join(profile_path, LOCAL)
        self.fired_path = os.path.join(profile_path, FIRED)
        self.sync_dir = sync_dir
        self.vfs = vfs

    def _read_local(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_local(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)

    def _read_shared(self):
        if not self.sync_dir or not self.vfs:
            return None
        path = self.sync_dir + SHARED
        try:
            if not self.vfs.exists(path):
                return {}
            f = self.vfs.File(path)
            try:
                return json.loads(f.read() or "{}")
            finally:
                f.close()
        except Exception:
            return None

    def _write_shared(self, data):
        if not self.sync_dir or not self.vfs:
            return
        try:
            f = self.vfs.File(self.sync_dir + SHARED, "w")
            try:
                f.write(json.dumps(data))
            finally:
                f.close()
        except Exception:
            pass

    def load(self, with_shared=True):
        data = self._read_local(self.local)
        if with_shared:
            shared = self._read_shared()
            if shared is not None:
                merged = merge(data, shared)
                if merged != data:
                    self._write_local(self.local, merged)
                return merged
        return merge(data, {})

    def change(self, rid, record):
        record = dict(record, at=time.time())
        data = merge(self.load(), {rid: record})
        self._write_local(self.local, data)
        shared = self._read_shared()
        if shared is not None:
            self._write_shared(merge(shared, data))
        return data

    def fired(self):
        return self._read_local(self.fired_path)

    def mark_fired(self, rid):
        data = {k: v for k, v in self.fired().items() if time.time() - v < 2 * 86400}
        data[rid] = time.time()
        self._write_local(self.fired_path, data)
