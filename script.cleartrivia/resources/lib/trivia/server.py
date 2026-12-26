# -*- coding: utf-8 -*-
"""The page phones open from the QR code (after ClearKaraoke's). Only runs while the quiz is open on the TV.

Everything but the page itself needs the game code that is in the QR code. Host actions also need a token,
which the PIN shown on the TV gets. The right answer is never sent before the time is up."""
import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .game import LARGEST_PHOTO, MORE_TIME, GameError
from .questions import CATEGORIES

LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike
HOLD = 15  # seconds a phone's question is held until there is something new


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
    def __init__(self, game, page, icon, pictures, port, code="", hosts=()):
        self.game, self.page, self.icon, self.pictures = game, page, icon, pictures
        self.code = code or "".join(secrets.choice(LETTERS) for _ in range(5))
        self.hosts = set(hosts)
        self.code_tries, self.pin_tries = Tries(15, 200), Tries(5, 25)
        outer = self

        class Handler(_Handler):
            app = outer

        self.http = None
        # The standard web port first, so an address typed on a phone needs nothing after it (LibreELEC allows it)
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
        self.game.close()
        self.http.shutdown()
        self.http.server_close()

    # -- what phones see and do ------------------------------------------
    def state(self, device, host):
        g = self.game
        with g.lock:
            g.seen(device)
            me, places = g.player(device), g.places()
            out = {
                "v": g.version, "phase": g.phase, "paused": g.paused, "left": round(g.left(), 2), "host": host,
                "seconds": g.options["seconds"] + (MORE_TIME if g.kind() == "order" else 0), "teams": g.options["teams"], "scores": g.scores(),
                "kind": g.kind(),
                "round": {"n": g.round + 1, "of": len(g.plan), "name": g.round_name(), "subject": g.subject(),
                          "q": min(g.number + 1, g.count()), "each": g.count(),
                          "value": g.value() if g.kind() == "final" else 0} if g.plan else None,
                "players": [{"id": p["id"], "name": p["name"], "face": p["face"], "team": p["team"], "level": p["level"],
                             "points": p["points"], "place": places[p["id"]], "in": p["id"] in g.answers}
                            for p in g.ranking()],
                "me": None, "question": None, "who": None,
            }
            if g.phase == "bomb":
                out["left"] = 0  # nobody is told when it goes off
            named = {k: g.players[i]["name"] for k, i in (
                ("thief", g.thief), ("victim", g.victim), ("holder", g.bomb and g.bomb["holder"]),
                ("first", g.winner() if g.phase == "reveal" and g.kind() == "first" else None)) if i in g.players}
            if named:
                out["who"] = dict(named, took=g.took, thief_id=g.thief, holder_id=g.bomb["holder"] if g.bomb else None,
                                  victim_id=g.victim)
            if me and g.phase == "steal" and me["id"] == g.thief:
                out["victims"] = [p["id"] for p in g.victims()]
            if me:
                out["me"] = {k: me[k] for k in ("id", "name", "face", "team", "level", "points", "right")}
                out["me"].update(place=places[me["id"]], photo=bool(me["photo"]))
                q = g._asked(me) if g.phase in ("question", "lock", "reveal", "bomb") else None
                if q:
                    mine = g.answers.get(me["id"])
                    out["question"] = {"id": q["id"], "ask": q["ask"], "options": q["options"], "picture": bool(q["picture"]),
                                       "choice": mine["choice"] if mine else -1}
                    if "order" in q:
                        out["question"]["sort"] = True
                    if g.bomb and g.bomb["last"] is not None:
                        out["question"].update(choice=g.bomb["last"], stuck=True)
                    if g.kind() == "final":
                        gone = me.get("gone") or [""]
                        out["question"].update(half=bool(me.get("half")), gone=gone[1:] if gone[0] == q["id"] else [])
                    if g.phase == "reveal":
                        out["question"].update(right=q["right"], points=mine["points"] if mine else 0,
                                               ok=bool(mine and mine["right"]))
                        if "order" in q:
                            out["question"].update(order=q["order"], notes=q["notes"])
            if host:
                out["options"] = dict(g.options)
            return out

    def picture(self, question_id):
        with self.game.lock:
            q = next((q for q in self.game.now.values() if q["id"] == question_id and q["picture"]), None)
        if not q:
            raise GameError("That picture has gone.")
        with open(os.path.join(self.pictures, *q["picture"].split("/")), "rb") as f:
            return f.read()

    def host_do(self, body):
        g, action = self.game, body.get("do")
        if action == "option":
            g.set_option(str(body.get("name")), body.get("value"))
        elif action == "send_away":
            g.send_away(str(body.get("id")))
        elif action == "shuffle":
            g.shuffle_teams()
        elif action in ("start", "pause", "skip", "finish", "lobby"):
            getattr(g, action)()
        else:
            raise GameError("Unknown action.")


class _Http(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        pass  # a phone going to sleep mid-request isn't worth a log entry


class _Handler(BaseHTTPRequestHandler):
    app = None
    timeout = 30
    server_version, sys_version = "ClearTrivia", ""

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
        who = self.client_address[0]
        try:
            if self.app.code_tries.blocked(who):
                return self._send(429, {"error": "Too many wrong codes. Wait five minutes, then scan again."})
            if not same((self.headers.get("X-Party") or "").upper(), self.app.code):
                if self.headers.get("X-Party"):
                    self.app.code_tries.failed(who)
                return self._send(403, {"error": "code"})
            answer = handle()
        except GameError as exc:
            return self._send(400, {"error": str(exc)})
        except (ValueError, KeyError, TypeError, OSError):
            return self._send(400, {"error": "That didn't work. Try again."})
        return self._send(200, answer, "image/png" if isinstance(answer, bytes) else "application/json")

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
        if url.path == "/api/state":
            def state():
                device = self._device()
                app.game.seen(device)
                if args.get("v", "").isdigit():
                    app.game.wait(int(args["v"]), HOLD)
                if app.game.closed:
                    raise GameError("The quiz has closed on the TV.")
                return app.state(device, self._host())
            return self._answer(state)
        if url.path == "/api/picture":
            return self._answer(lambda: app.picture(args.get("id", "")))
        if url.path == "/api/categories":
            return self._answer(lambda: CATEGORIES)
        return self._send(404, {"error": "Not found"})

    def do_POST(self):  # noqa: N802
        size = self.headers.get("Content-Length") or "0"
        length = int(size) if size.isdigit() else 10 ** 9
        path = urlsplit(self.path).path
        big = path == "/api/selfie" and same((self.headers.get("X-Party") or "").upper(), self.app.code)
        if length > (LARGEST_PHOTO if big else 4096):
            self.close_connection = True
            return self._send(413, {"error": "Too long"})
        raw = self.rfile.read(length)
        return self._answer(lambda: self._post(path, raw))

    def _post(self, path, raw):
        app, device = self.app, self._device()
        if path == "/api/selfie":
            app.game.add_photo(device, raw)
            return app.state(device, self._host())
        body = json.loads(raw or b"{}")
        if not isinstance(body, dict):
            raise ValueError
        if path == "/api/join":
            if not device:
                raise ValueError
            app.game.join(device, body.get("name"), str(body.get("face")), str(body.get("level")), str(body.get("team")))
        elif path == "/api/answer":
            app.game.answer(device, str(body.get("id")), body.get("choice"))
        elif path == "/api/half":
            app.game.half(device)
        elif path == "/api/steal":
            app.game.choose(device, str(body.get("id")))
        elif path == "/api/host/login":
            who = self.client_address[0]
            if app.pin_tries.blocked(who):
                raise GameError("Too many wrong PINs. Wait five minutes.")
            if not same(body.get("pin"), app.game.pin):
                app.pin_tries.failed(who)
                raise GameError("That's not the PIN. It's on the TV under Host PIN.")
            token = secrets.token_urlsafe(24)
            app.hosts.add(token)
            return {"token": token}
        elif path == "/api/host/do":
            if not self._host():
                raise GameError("Enter the host PIN first.")
            app.host_do(body)
        else:
            raise GameError("Unknown action.")
        return app.state(device, self._host())
