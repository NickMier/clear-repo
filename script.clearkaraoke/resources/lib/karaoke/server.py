# -*- coding: utf-8 -*-
"""The page phones open from the QR code. Only runs while karaoke is open on the TV.

Everything but the page itself needs the party code that is in the QR code. Host actions also need a token,
which the PIN shown on the TV gets."""
import hmac
import json
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .fun import LARGEST_PHOTO
from .party import PartyError
from .youtube import SearchError

LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike


class Tries:
    """Slows down guessing: so many wrong goes per phone, and in all, in five minutes."""

    def __init__(self, each, total):
        self.each, self.total, self.wrong, self.lock = each, total, [], threading.Lock()

    def blocked(self, who):
        with self.lock:
            self.wrong = [w for w in self.wrong if time.time() - w[0] < 300]
            return len(self.wrong) >= self.total or sum(1 for w in self.wrong if w[1] == who) >= self.each

    def failed(self, who):
        with self.lock:
            self.wrong.append((time.time(), who))


def same(a, b):
    return hmac.compare_digest(str(a or "").encode(), str(b or "").encode())


def local_ip():
    """This box's address on the home network (no packet is sent)."""
    for target in ("192.168.0.1", "10.0.0.1", "8.8.8.8"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((target, 9))
            ip = s.getsockname()[0]
            if ip and not ip.startswith(("127.", "0.")):
                return ip
        except OSError:
            pass
        finally:
            s.close()
    return ""


class Server:
    def __init__(self, party, youtube, control, songs, page, port, icon=b"", code="", hosts=()):
        self.party, self.youtube, self.control, self.songs, self.page = party, youtube, control, songs, page
        self.icon = icon
        self.code = code or "".join(secrets.choice(LETTERS) for _ in range(5))
        self.hosts = set(hosts)
        self.code_tries, self.pin_tries = Tries(15, 200), Tries(5, 25)
        outer = self

        class Handler(_Handler):
            app = outer

        self.http = None
        # The standard web port first, so a name typed on a phone needs nothing after it (LibreELEC allows it)
        for candidate in [80] + list(range(port, port + 10)):
            try:
                self.http = _Http(("0.0.0.0", candidate), Handler)
                break
            except OSError:
                continue
        if not self.http:
            raise OSError("no free port")
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True).start()

    def address(self, name):
        return name if self.port == 80 else "%s:%d" % (name, self.port)

    def close(self):
        self.http.shutdown()
        self.http.server_close()

    # -- what phones see and do ------------------------------------------
    def state(self, device, host):
        p = self.party
        with p.lock:
            me = p.player(device)

            def show(e):
                singing = bool(me) and (me["id"] in e.get("singers", ()) or bool(e.get("all")))
                return {"own": bool(device) and e["owner"] == device, "challenge": e.get("challenge", ""),
                        "asking": [p.players[i]["name"] for i in e.get("asking", ()) if i in p.players],
                        "id": e["id"], "dare": bool(e.get("dare")), "v": e["v"], "title": e["title"], "singer": e["singer"],
                        "mine": singing, "all": bool(e.get("all"))}

            random = None
            if p.filler:
                random = dict(show(p.filler), random=True, guess=p.secret(), year=p.filler.get("year", ""),
                              find=("%s %s" % (p.filler["song"], p.filler["artist"])).strip())
                if random["guess"]:  # not even in what is sent to the phones
                    random.update(v="", title="", find="", year="")
            out = {
                "now": show(p.current) if p.current else random,
                "paused": self.control.paused(), "counting": self.control.counting(), "held": p.held,
                "queue": [show(e) for e in p.queue],
                "pending": [show(e) for e in p.pending if host or e["owner"] == device],
                "favourites": [f["v"] for f in p.favourites],
                "locked": p.options["locked"], "host": host,
                "reactions": p.options["reactions"] and self.control.playing and not p.over,
                "me": dict({k: me[k] for k in ("id", "name", "face", "team")}, buzzers=p.buzzers_left(me),
                           buzzed=p.buzzed(me)) if me else None,
                "players": [dict({k: q[k] for k in ("id", "name", "face", "team")}, phone=bool(q["device"]))
                            for q in p.players.values()],
                "invites": [{"id": e["id"], "title": e["title"], "by": e["by"]} for e in p.queue + p.pending + ([p.current] if p.current else [])
                            if me and me["id"] in e["asking"]],
                "scores": p.scores(), "teams": p.options["teams"],
                "meter": p.options["meter"] and self.control.playing and bool(p.current),
                "buzzer": p.options["buzzer"] and self.control.playing and bool(p.current),
                "shouts": p.options["shouts"] and self.control.playing, "selfies": p.options["selfies"] and not p.over,
                "last": {"at": p.last_clock(), "left": p.minutes_left(), "full": p.full_up() and not host,
                         "done": p.final == "done"} if p.last else None,
                "effects": p.options["effects"] and not p.over, "ballot": None,
                "vote": None, "over": p.over, "sung": len(p.night["songs"]),
            }
            out["pending"] = out["pending"][:50]
            on = p.vote_on
            if on and p.options["votes"]:
                out["vote"] = {"id": on["id"], "singer": on["singer"], "title": on["title"],
                               "mine": me["id"] in on["singers"] if me else False,
                               "yours": p.votes.get(on["id"], {}).get(device, 0)}
            b = p.ballot
            if b and b["winner"] is None:
                out["ballot"] = {"id": b["id"], "songs": b["songs"], "yours": b["votes"].get(device, -1),
                                 "final": b["final"]}
            if host:
                out["options"], out["check"] = dict(p.options), p.to_check()
                out["banned"] = [{"v": v, "title": t} for v, t in list(p.banned.items())[-40:]]
                out["photos"] = [{"id": q["id"], "name": q["name"]} for q in p.photos if q["ok"]]
            return out

    def song(self, video_id):
        song = self.youtube.songs.get(video_id) or self.party.known_song(video_id)
        if not song:
            raise PartyError("Search for the song again, then add it.")
        if video_id in self.party.banned:
            raise PartyError("The host has crossed that video off. Pick another version.")
        return song

    def host_do(self, body):
        p, action, entry = self.party, body.get("do"), str(body.get("id") or "")
        if action in ("up", "down", "top"):
            p.move(entry, action)
        elif action == "remove":
            p.remove(entry, host=True)
        elif action == "approve":
            p.approve(entry)
        elif action == "clear":
            p.clear()
        elif action == "option":
            p.set_option(str(body.get("name")), body.get("value") or 0)
        elif action == "rename":
            p.rename(entry, body.get("name"))
        elif action == "send_away":
            p.send_away(entry)
        elif action == "shuffle":
            p.shuffle_teams()
        elif action == "wheel":
            p.wheel_next = True
        elif action == "allow":
            p.decide(entry, body.get("yes") is True)
        elif action == "never":
            return self.control.never(entry)
        elif action == "unban":
            p.unban(entry)
        elif action == "last":
            p.set_last(str(body.get("at") or ""))
        elif action == "vote":
            self.control.crowd_vote()
        elif action == "dare":
            self.control.dare()
        elif action in ("skip", "pause", "restart", "carry_on", "louder", "quieter"):
            getattr(self.control, action)()
        else:
            raise PartyError("Unknown action.")
        return None


class _Http(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass  # a phone going to sleep mid-request isn't worth a log entry


class _Handler(BaseHTTPRequestHandler):
    app = None
    timeout = 20
    server_version, sys_version = "ClearKaraoke", ""

    def log_message(self, *args):
        pass

    def _send(self, status, data, kind="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + ("" if kind.startswith("image/") else "; charset=utf-8"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _answer(self, handle):
        try:
            who = self.client_address[0]
            if self.app.code_tries.blocked(who):
                return self._send(429, {"error": "Too many wrong codes. Wait five minutes, then scan again."})
            if not same((self.headers.get("X-Party") or "").upper(), self.app.code):
                if self.headers.get("X-Party"):
                    self.app.code_tries.failed(who)
                return self._send(403, {"error": "code"})
            answer = handle()
            if isinstance(answer, bytes):
                return self._send(200, answer, "image/jpeg")
            self._send(200, answer)
        except (PartyError, SearchError) as exc:
            self._send(400, {"error": str(exc)})
        except (ValueError, KeyError, TypeError):
            self._send(400, {"error": "That didn't work. Try again."})
        return None

    def _host(self):
        token = self.headers.get("X-Host") or ""
        return any(same(token, h) for h in list(self.app.hosts))

    def _device(self):
        device = self.headers.get("X-Device") or ""
        return device if re.fullmatch(r"[\w-]{16,64}", device) else ""

    def do_GET(self):  # noqa: N802
        url = urlsplit(self.path)
        args = {k: v[0] for k, v in parse_qs(url.query).items()}
        app = self.app
        if url.path == "/":
            return self._send(200, app.page, "text/html")
        if url.path == "/icon.png":
            return self._send(200, app.icon, "image/png")
        routes = {
            "/api/state": lambda: app.state(self._device(), self._host()),
            "/api/search": lambda: {"songs": app.youtube.search(args.get("q", ""), args.get("duet") == "1")},
            "/api/duet": lambda: {"song": app.youtube.duet_of(app.song(args.get("v", "")))},
            "/api/suggest": lambda: {"names": app.youtube.suggest(args.get("q", "")[:80])},
            "/api/browse": lambda: {"lists": app.songs},
            "/api/tonight": app.party.tonight,
            "/api/ours": lambda: {"favourites": app.party.favourites, "sung": app.party.allowed(app.party.sung)[:100]},
        }
        if url.path == "/api/photo":
            return self._answer(self._photo(args.get("id", "")))
        if url.path not in routes:
            return self._send(404, {"error": "Not found"})
        return self._answer(routes[url.path])

    def _photo(self, photo_id):
        def read():
            try:
                with open(self.app.party.picture(photo_id, self._device(), self._host()), "rb") as f:
                    return f.read()
            except OSError:
                raise PartyError("That picture has gone.")
        return read

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0) if (
            self.headers.get("Content-Length") or "0").isdigit() else 99999
        path = urlsplit(self.path).path
        big = path == "/api/selfie" and same((self.headers.get("X-Party") or "").upper(), self.app.code)
        if length > (LARGEST_PHOTO if big else 4096):
            self.close_connection = True
            return self._send(413, {"error": "Too long"})
        raw = self.rfile.read(length)
        return self._answer(lambda: self._selfie(raw) if path == "/api/selfie" else self._post(path, raw))

    def _selfie(self, raw):
        if not self.app.party.player(self._device()):
            raise PartyError("Join the party first.")
        return {"shown": self.app.party.add_photo(self._device(), raw, self._host())}

    def _post(self, path, raw):
        app, body = self.app, json.loads(raw or b"{}")
        if not isinstance(body, dict):
            raise ValueError
        device = self._device()
        if path == "/api/join":
            if not device:
                raise ValueError
            app.party.join(device, body.get("name"), str(body.get("face")), str(body.get("team")))
            return app.state(device, self._host())
        if path in ("/api/add", "/api/react", "/api/vote", "/api/answer", "/api/noise", "/api/buzz", "/api/shout",
                    "/api/sound", "/api/choose"):
            if not app.party.player(device):
                raise PartyError("Join the party first.")
        if path == "/api/add":
            song, people, guests = app.song(str(body.get("v"))), body.get("people"), body.get("guests") or []
            if not isinstance(people, list) or not isinstance(guests, list) or len(people) + len(guests) > 20:
                raise ValueError
            if app.party.options["locked"] and not self._host():
                raise PartyError("The host isn't taking any more songs just now.")
            people = [str(p) for p in people] + [app.party.person(g) for g in guests]
            return {"how": app.party.add(song, None, device, self._host(), people=people)}
        if path == "/api/react":
            if app.control.playing:
                app.party.react(str(body.get("r")), device)
            return {}
        if path == "/api/vote":
            app.party.vote(str(body.get("id")), device, body.get("stars"))
            return {}
        if path == "/api/answer":
            app.party.answer(str(body.get("id")), device, body.get("yes") is True)
            return {}
        if path == "/api/noise":
            return {"level": app.party.noise(device, body.get("taps") or 0) if app.control.playing else 0}
        if path == "/api/shout":
            if not app.control.playing:
                raise PartyError("Shout-outs show while a song is on. Wait for the next one.")
            return {"shown": app.party.shout(device, body.get("text"), self._host())}
        if path == "/api/sound":
            app.party.play_effect(device, str(body.get("name")), self._host())
            return {}
        if path == "/api/choose":
            app.party.choose(str(body.get("id")), device, body.get("place"))
            return {}
        if path == "/api/buzz":
            app.party.buzz(device)
            return {}
        if path == "/api/remove":
            app.party.remove(str(body.get("id")), self._device(), self._host())
            return {}
        if path == "/api/favourite":
            app.party.favourite(app.song(str(body.get("v"))), bool(body.get("on")))
            return {}
        if path == "/api/host/login":
            who = self.client_address[0]
            if app.pin_tries.blocked(who):
                raise PartyError("Too many wrong PINs. Wait five minutes.")
            if not same(body.get("pin"), app.party.pin):
                app.pin_tries.failed(who)
                raise PartyError("That's not the PIN. It's on the TV under Host controls, Host PIN.")
            token = secrets.token_urlsafe(24)
            app.hosts.add(token)
            return {"token": token}
        if path == "/api/host/do":
            if not self._host():
                raise PartyError("Enter the host PIN first.")
            said = app.host_do(body)
            return dict(app.state(self._device(), True), **({"said": said} if said else {}))
        raise PartyError("Unknown action.")
