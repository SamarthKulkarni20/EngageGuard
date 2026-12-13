"""One managed LiveKit room. Private events go only to the parent pipe."""
import asyncio
import contextlib
import datetime as dt
import json
import os
import secrets
import sys
import threading
import time
from urllib.parse import urlsplit

from aiohttp import web
from livekit import api, rtc

import livekit_analyzer as engine
from .host_support import LOCAL_BASE, load_profile, validate_settings
from .preferences import validate
from src.dashboard import archive

ASSETS = {"/": "index.html", "/index.html": "index.html", "/meet.js": "meet.js",
          "/ready.js": "ready.js", "/meet.css": "meet.css"}
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def emit(state, **fields):
    try:
        print("EG:" + json.dumps(dict(state=state, **fields)), flush=True)
    except (BrokenPipeError, OSError):
        pass  # The parent exiting must not prevent cleanup.


def signed(profile, room, identity, observer=False, display_name=""):
    grant = api.VideoGrants(room=room, room_join=True, room_admin=False,
        room_record=False, can_publish=not observer, can_subscribe=True,
        can_publish_data=False, can_update_own_metadata=not observer,
        can_publish_sources=None if observer else (["camera", "microphone", "screen_share"] if identity=="instructor" else ["camera", "microphone"]))
    token = (api.AccessToken(profile["key"], profile["secret"])
             .with_identity(identity).with_grants(grant)
             .with_ttl(dt.timedelta(seconds=180 if observer else 90)))
    if display_name:
        token.with_name(display_name)
    if not observer:
        token.with_attributes({engine.FLAG: "denied"})
    return token.to_jwt()


class Lobby:
    """One shared student code and private single-use recovery/presenter codes."""
    def __init__(self, profile, name, count):
        self.profile, self.name = profile, name
        self.origins = {LOCAL_BASE.rstrip("/"), profile["base"].rstrip("/")}
        self.codes = {f"P{i+1:02}": self.generate() for i in range(count)}
        self.codes["instructor"] = self.generate()
        self.codes["shared"] = self.generate()
        self.issued = set()
        self.shared_issued_at = {}
        self.analyzer = None
        self.deadline = 0

    @staticmethod
    def generate():
        return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4))

    def active(self):
        return (self.analyzer is not None and not self.analyzer.stopped
                and time.monotonic() < self.deadline)

    def publish(self):
        emit("live", room=self.name, codes=self.codes, issued=sorted(self.issued),
             recovery_after={s: time.time()+max(0, t-time.monotonic())
                             for s,t in self.shared_issued_at.items()},
             expires=time.time()+max(0, self.deadline-time.monotonic()))

    def replace(self, seat):
        if not self.active() or seat == "shared":
            return
        if seat in self.codes and not self.analyzer.current(seat):
            # Shared admissions reserve a seat even while the browser is connecting.
            # Do not reissue its identity while the original join token may be valid.
            if time.monotonic() < self.shared_issued_at.get(seat, 0):
                return
            self.codes[seat] = self.generate()
            self.publish()

    def shared_invite(self, enabled):
        if self.active():
            self.codes["shared"] = self.generate() if enabled else None
            self.publish()

    async def asset(self, request):
        return web.FileResponse(engine.ROOT / "meet" / ASSETS[request.path])

    async def redeem(self, request):
        if (request.headers.get("Origin") not in self.origins or request.content_type != "application/json"
                or request.headers.get("Content-Encoding")):
            raise web.HTTPForbidden()
        try:
            data = await asyncio.wait_for(request.json(), 5)
        except (ValueError, TimeoutError):
            raise web.HTTPBadRequest() from None
        if not isinstance(data, dict) or not isinstance(data.get("code"), str):
            raise web.HTTPBadRequest()
        if not self.active():
            raise web.HTTPGone()
        code = data["code"].upper().replace("-", "").replace(" ", "")
        if len(code) != 16 or not code.isascii():
            raise web.HTTPForbidden()
        display_name = data.get("name", "")
        if not isinstance(display_name, str) or len(display_name)>48 or any(ord(c)<32 for c in display_name):
            raise web.HTTPBadRequest()
        # No await between allocation, signing and reservation. Each new student
        # gets a distinct existing analyzer seat; never silently recycle an identity.
        shared = self.codes.get("shared")
        if shared and secrets.compare_digest(shared.replace("-", ""), code):
            seat = next((s for s in self.codes if s.startswith("P")
                         and s not in self.issued and not self.analyzer.current(s)), None)
            if seat is None:
                raise web.HTTPConflict(text="No unassigned student seats")
            token = signed(self.profile, self.name, seat, display_name=display_name.strip())
            self.codes[seat] = None
            self.issued.add(seat)
            self.shared_issued_at[seat] = time.monotonic() + 95
            self.publish()
            return web.json_response({"url": self.profile["url"], "token": token})
        for seat, stored in self.codes.items():
            if seat == "shared":
                continue
            if stored and secrets.compare_digest(stored.replace("-", ""), code):
                if self.analyzer.current(seat):
                    raise web.HTTPConflict()
                token = signed(self.profile, self.name, seat, display_name=display_name.strip())
                self.codes[seat] = None
                self.issued.add(seat)
                if seat in self.shared_issued_at:
                    self.shared_issued_at[seat] = time.monotonic() + 95
                self.publish()
                return web.json_response({"url": self.profile["url"], "token": token})
        raise web.HTTPForbidden()

    def application(self):
        app = web.Application(client_max_size=512)
        for route in ASSETS:
            app.router.add_get(route, self.asset)
        app.router.add_post("/join", self.redeem)
        app.on_response_prepare.append(headers)
        return app


async def headers(request, response):
    response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
        "Permissions-Policy": "camera=(self), microphone=(self), geolocation=()",
        "Content-Security-Policy": "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
        "connect-src 'self' wss://*.livekit.cloud https://*.livekit.cloud; "
        "media-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"})


async def close_cloud(profile, room, issued):
    """Invalidate tokens for redeemed seats, then disconnect the whole room."""
    async with api.LiveKitAPI(profile["url"], profile["key"], profile["secret"]) as cloud:
        async def remove(identity):
            await asyncio.wait_for(cloud.room.remove_participant(
                api.RoomParticipantIdentity(room=room, identity=identity,
                                            revoke_token_ts=int(time.time())+1)), 6)

        results = await asyncio.gather(*(remove(i) for i in issued), return_exceptions=True)
        try:
            await asyncio.wait_for(cloud.room.delete_room(api.DeleteRoomRequest(room=room)), 8)
        except api.TwirpError as exc:
            if exc.code != "not_found":
                raise
        return all(r is None for r in results)


def listen(loop, task, lobby):
    # EOF is also a stop request when Studio closes or its process exits.
    try:
        # Use an unbuffered handle so a blocked daemon reader cannot hold
        # Python's stdin lock during normal timed shutdown.
        for line in os.fdopen(os.dup(0), "rb", buffering=0):
            line = line.decode("ascii", errors="ignore")
            if line.strip() == "STOP":
                break
            if line.startswith("REPLACE "):
                loop.call_soon_threadsafe(lobby.replace, line[8:].strip())
            if line.strip() == "ROTATE_SHARED":
                loop.call_soon_threadsafe(lobby.shared_invite, True)
            if line.strip() == "REVOKE_SHARED":
                loop.call_soon_threadsafe(lobby.shared_invite, False)
    finally:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(task.cancel)


async def run(count, interval, minutes):
    profile = load_profile()
    validate(profile)
    validate_settings(profile["url"], profile["key"], profile["secret"],
                      profile["base"], count, interval, minutes)
    name = "eg-meet-" + secrets.token_hex(6)
    started = archive.now()
    archive.record_stage(name,"starting",started)
    lobby = Lobby(profile, name, count)
    server = web.AppRunner(lobby.application(), access_log=None)
    room = analyzer = None
    stage = "lobby"
    result = "ended"

    async def observe():
        nonlocal stage, room, analyzer
        await server.setup()
        await web.TCPSite(server, "127.0.0.1", urlsplit(LOCAL_BASE).port).start()
        stage = "checkpoint"
        emit(stage)
        report = await engine.worker(".venv", "src.models.live_score_worker",
                                     b'{"verify_only":true}', timeout=60)
        if report.get("checkpoint_sha256") != engine.CHECKPOINT:
            raise ValueError()
        stage = "connection"
        emit(stage, room=name)
        token = signed(profile, name, "engageguard-observer", observer=True)
        room, analyzer = await engine.connect_observer(rtc, profile["url"], token, name,
                                                      interval, minutes*60)
        stage = "analysis"
        analyzer.start, analyzer.started_at = time.monotonic(), engine.utc()
        lobby.deadline = analyzer.start + minutes*60
        lobby.analyzer = analyzer
        analyzer.save()
        archive.record_stage(name,"running",started)
        lobby.publish()
        await analyzer.run()
        if time.monotonic() < lobby.deadline and len(analyzer.records) < 120:
            return "interrupted"
        return "completed"

    task = asyncio.create_task(observe())
    threading.Thread(target=listen, args=(asyncio.get_running_loop(), task, lobby),
                     daemon=True).start()
    try:
        result = await task
    except asyncio.CancelledError:
        result = "ended" if room else "cancelled"
    except Exception:
        result = stage + "_error"
    finally:
        lobby.deadline = 0
        lobby.codes.clear()
        emit("closing")
        if analyzer is not None:
            analyzer.stop()
            try:
                analyzer.save()
            except OSError:
                result = "snapshot_error"
        with contextlib.suppress(Exception):
            await asyncio.wait_for(server.cleanup(), 3)
        if room is not None:
            try:
                if not await close_cloud(profile, name, lobby.issued):
                    result = "revocation_error"
            except Exception:
                result = "cleanup_error"
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.disconnect(), 5)
        archive.record_stage(name,result,started)
        emit(result)


if __name__ == "__main__":
    try:
        asyncio.run(run(*map(int, sys.argv[1:])))
    except Exception:
        emit("setup_error")
        sys.exit(1)
