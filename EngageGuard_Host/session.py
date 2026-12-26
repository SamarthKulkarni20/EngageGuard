"""One managed LiveKit room. Private events go only to the parent pipe."""
import asyncio
import contextlib
import datetime as dt
import json
import os
import re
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
from .tunnel_config import load_config as load_tunnel_config
from .tunnels import TunnelProcess, redact
from src.dashboard import archive

ASSETS = {"/": "index.html", "/index.html": "index.html", "/meet.js": "meet.js",
          "/ready.js": "ready.js", "/meet.css": "meet.css"}
GUARD_KINDS = ("keyboard_count", "sustained_sound", "page_visibility")
VISIBILITY_REASONS = {
    "hidden": "Meeting page hidden",
    "returned": "Meeting page visible again",
    "sustained_absence": "Meeting page hidden for at least the configured interval",
}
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
    def __init__(self, profile, name, count, public_base=None):
        self.profile, self.name = profile, name
        self.public_base = (public_base or profile["base"]).rstrip("/") + "/"
        self.origins = {LOCAL_BASE.rstrip("/"), self.public_base.rstrip("/"), profile["base"].rstrip("/")}
        self.tunnel_info = {"provider": "local", "state": "local", "url": self.public_base,
                            "error": None, "detail": "", "restarts": 0, "running": False}
        self.codes = {f"P{i+1:02}": self.generate() for i in range(count)}
        self.codes["instructor"] = self.generate()
        self.codes["shared"] = self.generate()
        self.guard_keys = {}
        self.last_guard = {}
        self.guard_bindings = {}
        self.monitoring = {}
        self.acknowledged = {}
        self.open_absences = {}
        self.visibility_rates = {}
        self.issued = set()
        self.shared_issued_at = {}
        self.analyzer = None
        self.deadline = 0

    def set_public_origin(self, origin):
        normalized = origin.rstrip("/") + "/"
        self.public_base = normalized
        self.origins.add(normalized.rstrip("/"))

    @staticmethod
    def generate():
        return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4))

    def active(self):
        return (self.analyzer is not None and not self.analyzer.stopped
                and time.monotonic() < self.deadline)

    def publish(self):
        emit("live", room=self.name, codes=self.codes, issued=sorted(self.issued),
             base=self.public_base, tunnel=dict(self.tunnel_info),
             recovery_after={s: time.time()+max(0, t-time.monotonic())
                             for s,t in self.shared_issued_at.items()},
             expires=time.time()+max(0, self.deadline-time.monotonic()))

    def replace(self, seat):
        if not self.active() or getattr(self.analyzer, 'recovering', False) is True or seat == "shared":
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

    async def health(self, request):
        return web.json_response({"service": "engageguard-meet", "status": "ok"})

    async def redeem(self, request):
        if (request.headers.get("Origin") not in self.origins or request.content_type != "application/json"
                or request.headers.get("Content-Encoding")):
            raise web.HTTPForbidden()
        if not self.active():
            raise web.HTTPGone()
        try:
            data = await asyncio.wait_for(request.json(), 5)
        except (ValueError, TimeoutError):
            raise web.HTTPBadRequest() from None
        if not self.active():
            raise web.HTTPGone()
        if getattr(self.analyzer, 'recovering', False) is True:
            raise web.HTTPServiceUnavailable()
        if not isinstance(data, dict) or not isinstance(data.get("code"), str):
            raise web.HTTPBadRequest()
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
            return self.admission(seat, token)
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
                return self.admission(seat, token)
        raise web.HTTPForbidden()

    def admission(self, seat, token):
        response = web.json_response({"url": self.profile["url"], "token": token})
        if seat.startswith("P"):
            self.guard_keys[seat] = secrets.token_urlsafe(32)
            self.guard_bindings.pop(seat, None)
            self.open_absences.pop(seat, None)
            self.visibility_rates.pop(seat, None)
            for kind in GUARD_KINDS:
                self.monitoring.pop((seat, kind), None)
                self.last_guard.pop((seat, kind), None)
            response.headers["X-Guard-Session"] = self.guard_keys[seat]
        return response

    async def guard(self, request):
        if request.headers.get("Origin") not in self.origins or request.content_type != "application/json" or request.headers.get("Content-Encoding"):
            raise web.HTTPForbidden()
        supplied = request.headers.get("X-Guard-Session", "")
        if not supplied or not supplied.isascii() or not self.active():
            raise web.HTTPForbidden()
        seat = next((s for s,k in self.guard_keys.items() if secrets.compare_digest(k,supplied)), None)
        participant = self.analyzer.current(seat) if seat else None
        if not engine.consent(participant):
            raise web.HTTPForbidden()
        sid = participant.sid
        grant = participant.attributes.get(engine.GUARD_GRANT)
        try:
            data = await asyncio.wait_for(request.json(), 3)
        except (ValueError, TimeoutError):
            raise web.HTTPBadRequest() from None
        # The participant, permission and seat key can all change during the body read.
        current = self.analyzer.current(seat)
        if (not self.active() or not engine.consent(current) or current.sid != sid
                or self.guard_bindings.get(seat, sid) != sid or supplied != self.guard_keys.get(seat)
                or not isinstance(grant, str) or not re.fullmatch("[a-f0-9]{32}", grant)
                or current.attributes.get(engine.GUARD_GRANT) != grant
                or not isinstance(data, dict) or data.get("grant") != grant):
            raise web.HTTPForbidden()
        instance = self.analyzer.instances.get((seat, sid))
        if not instance:
            raise web.HTTPConflict()
        self.guard_bindings[seat] = sid
        kind = data.get("kind")
        revision = data.get("revision")
        if kind not in GUARD_KINDS or type(revision) is not int or not 1 <= revision <= 10**8:
            raise web.HTTPBadRequest()
        now = time.monotonic()
        key = seat, kind
        previous = self.monitoring.get(key)
        if previous and previous[0] != grant:
            previous = None
        if set(data) == {"kind", "state", "revision", "grant"}:
            state = data["state"]
            if state not in ("disabled", "awaiting_permission", "active", "temporarily_unavailable",
                             "unsupported", "delivery_failed", "disconnected"):
                raise web.HTTPBadRequest()
            if previous and (revision < previous[1] or (revision == previous[1] and state != previous[2])):
                raise web.HTTPConflict()
            # Heartbeats update freshness without creating activity or forcing disk writes.
            self.monitoring[key] = grant, revision, state, now
            status = self.analyzer.guard_status.setdefault(instance, {}).setdefault(kind, {})
            if kind == "page_visibility" and (not previous or previous[1] != revision):
                self.open_absences.pop(seat, None)
                status.pop("page_state", None)
            status.update(state=state, at=engine.utc())
            if state == "active":
                status["last_active_at"] = status["at"]
            return web.Response(status=204, headers={"X-Guard-Revision": str(revision)})
        if kind == "page_visibility":
            return self.visibility_event(data, previous, seat, instance, grant, revision, now)
        fields = {"kind", "value", "threshold", "grant", "revision", "id"}
        # Older clients only send a total. A split must be part of the same
        # atomic, rate-limited report, never a second event for the interval.
        if kind == "keyboard_count" and "edit_count" in data:
            fields.add("edit_count")
        if set(data) != fields:
            raise web.HTTPBadRequest()
        value, threshold, event_id = data["value"], data["threshold"], data["id"]
        if (type(value) is not int or type(threshold) is not int or not isinstance(event_id, str)
                or not re.fullmatch("[0-9a-f]{32}", event_id)):
            raise web.HTTPBadRequest()
        edits = data.get("edit_count")
        if "edit_count" in fields and (type(edits) is not int or not 0 <= edits <= value):
            raise web.HTTPBadRequest()
        if not ((kind=="keyboard_count" and 0<value<=1000 and threshold==0) or
                (kind=="sustained_sound" and -80<=threshold<=-5 and threshold<=value<=0)):
            raise web.HTTPBadRequest()
        if (not previous or previous[1] != revision or previous[2] not in ("active", "delivery_failed")
                or now-previous[3] > 35):
            raise web.HTTPForbidden()
        # Duplicate acknowledgements bypass throttling, never live consent or payload validation.
        fingerprint = (instance, grant, revision, kind, value, threshold, edits)
        ack = {"X-Guard-Ack": event_id}
        if event_id in self.acknowledged:
            if self.acknowledged[event_id] != fingerprint:
                raise web.HTTPConflict()
            return web.Response(status=204, headers=ack)
        if now-self.last_guard.get(key, -100) < 4:
            raise web.HTTPTooManyRequests()
        event = dict(id=event_id, at=engine.utc(), participant=seat, instance=instance, participant_instance=instance,
                     session_id=self.name, kind=kind, value=value, threshold=threshold, review_status="Awaiting review",
                     reason="Meeting-page keyboard activity in the reporting interval" if kind=="keyboard_count"
                     else "Microphone level at or above threshold for five seconds")
        if edits is not None:
            event.update(edit_count=edits, keydown_count=value-edits)
        self.persist_event(event, fingerprint)
        self.last_guard[key] = now
        return web.Response(status=204, headers=ack)

    def visibility_event(self, data, previous, seat, instance, grant, revision, now):
        if set(data) != {"kind", "action", "id", "absence_id", "duration_ms", "observed_ms",
                        "threshold", "revision", "grant"}:
            raise web.HTTPBadRequest()
        action, event_id, span = data["action"], data["id"], data["absence_id"]
        duration, observed, limit = data["duration_ms"], data["observed_ms"], data["threshold"]
        if (not isinstance(action, str) or action not in VISIBILITY_REASONS or
                not all(isinstance(i, str) and re.fullmatch("[0-9a-f]{32}", i) for i in (event_id, span)) or
                type(observed) is not int or not 0 < observed < 10**13 or
                type(limit) is not int or not 1 <= limit <= 3600 or
                (duration is not None and (type(duration) is not int or not 0 <= duration <= 86400000)) or
                (action == "hidden" and (event_id != span or duration is not None)) or
                (action == "sustained_absence" and (duration is None or duration < 1000*limit))):
            raise web.HTTPBadRequest()
        if not previous or previous[1:3] != (revision, "active") or now-previous[3] > 35:
            raise web.HTTPForbidden()
        fingerprint = (instance, grant, revision, "page_visibility", action, span, observed, duration, limit)
        ack = {"X-Guard-Ack": event_id}
        if event_id in self.acknowledged:
            if self.acknowledged[event_id] != fingerprint:
                raise web.HTTPConflict()
            return web.Response(status=204, headers=ack)
        # A quick hide/return is two real changes. Use a bounded burst limit
        # instead of applying the periodic sensors' four-second spacing.
        recent = [stamp for stamp in self.visibility_rates.get(seat, ()) if now-stamp < 10]
        if len(recent) >= 30:
            raise web.HTTPTooManyRequests()
        active = self.open_absences.get(seat)
        scope = (instance, grant, revision, span, limit)
        if action == "hidden":
            if active:
                raise web.HTTPConflict()
            updated = (scope, observed, None)
        else:
            if not active or active[0] != scope:
                raise web.HTTPConflict()
            _, start, warned = active
            if duration is not None and (abs(observed-start-duration) > 1100 or
                                         (warned is not None and duration < warned)):
                raise web.HTTPBadRequest()
            if action == "sustained_absence" and warned is not None:
                raise web.HTTPConflict()
            updated = None if action == "returned" else (scope, start, duration)
        event = dict(id=event_id, at=engine.utc(), participant=seat, instance=instance,
                     participant_instance=instance, session_id=self.name, kind="page_visibility",
                     action=action, absence_id=span, observed_ms=observed, duration_ms=duration,
                     threshold=limit, reason=VISIBILITY_REASONS[action], review_status="Awaiting review")
        self.persist_event(event, fingerprint)
        self.visibility_rates[seat] = recent + [now]
        if updated:
            self.open_absences[seat] = updated
        else:
            self.open_absences.pop(seat, None)
        status = self.analyzer.guard_status[instance]["page_visibility"]
        status.update(page_state="hidden" if updated else "visible", at=event["at"])
        return web.Response(status=204, headers=ack)

    def persist_event(self, event, fingerprint):
        if len(self.analyzer.guard_events) >= 4000:
            raise web.HTTPServiceUnavailable()
        self.analyzer.guard_events.append(event)
        try:
            if self.analyzer.save() is False:
                raise OSError("Snapshot replace failed")
        except OSError:
            self.analyzer.guard_events.pop()
            raise web.HTTPServiceUnavailable() from None
        self.acknowledged[event["id"]] = fingerprint

    def application(self):
        app = web.Application(client_max_size=512)
        for route in ASSETS:
            app.router.add_get(route, self.asset)
        app.router.add_get("/health", self.health)
        app.router.add_post("/join", self.redeem)
        app.router.add_post("/guard", self.guard)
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


async def verify_observer(profile, analyzer):
    """Resolve a stale SDK roster after reconnect. Only the RTC participant
    objects can authorise camera and Guard processing, never the REST result."""
    previous = analyzer.room
    await asyncio.sleep(1)  # allow participant events from the resume to settle
    if analyzer.stopped or not analyzer.recovering:
        return
    for attempt in range(2):
        try:
            async with api.LiveKitAPI(profile["url"], profile["key"], profile["secret"]) as cloud:
                roster = await asyncio.wait_for(cloud.room.list_participants(
                    api.ListParticipantsRequest(room=analyzer.name)), 6)
            def members(participants):
                # Compare transiently. Never copy REST attributes into RTC state or archives.
                return {(p.identity, p.sid, p.attributes.get(engine.FLAG), p.attributes.get(engine.GUARD_GRANT))
                        for p in participants if engine.pseudonym(p.identity)}
            if members(roster.participants) == members(previous.remote_participants.values()):
                return
            break
        except (OSError, TimeoutError, api.TwirpError) as exc:
            if isinstance(exc, api.TwirpError) and exc.code == "not_found":
                analyzer.stop()
                return
            if attempt == 0:
                await asyncio.sleep(1)
            else:
                # Unavailability alone never authorises a replacement room.
                # The SDK still checks the current connection and consent.
                analyzer.event("observer", "roster_check_unavailable")
                return
    if analyzer.stopped or not analyzer.recovering or analyzer.room is not previous:
        return
    analyzer.event("observer", "refreshing_roster")
    # A fresh observer connection has no publishing privileges. No guest
    # token is reissued and neither the seat nor Guard bindings are modified.
    fresh = rtc.Room()
    analyzer.room = fresh
    analyzer.register()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(previous.disconnect(), 5)
    if analyzer.stopped or not analyzer.recovering:
        return
    token = signed(profile, analyzer.name, "engageguard-observer", observer=True)
    await asyncio.wait_for(fresh.connect(profile["url"], token,
                           options=rtc.RoomOptions(auto_subscribe=False)), 30)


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


def listen(loop, task, lobby, reconnect_cb=None):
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
            if line.strip() == "RECONNECT_TUNNEL" and reconnect_cb is not None:
                loop.call_soon_threadsafe(reconnect_cb)
    finally:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(task.cancel)


async def run(count, interval, minutes):
    profile = load_profile()
    validate(profile)
    validate_settings(profile["url"], profile["key"], profile["secret"],
                      profile["base"], count, interval, minutes)
    tcfg = load_tunnel_config()
    name = "eg-meet-" + secrets.token_hex(6)
    started = archive.now()
    archive.record_stage(name, "starting", started)
    initial_base = (tcfg["domain"] if tcfg["provider"] in ("ngrok", "cloudflare_named") and tcfg["domain"]
                    else profile["base"])
    lobby = Lobby(profile, name, count, public_base=initial_base)
    server = web.AppRunner(lobby.application(), access_log=None)
    room = analyzer = tunnel = monitor_task = None
    reconnect_lock = asyncio.Lock()
    reconnect_task = None
    last_reconnect = [0.0]
    stage = "lobby"
    result = "ended"
    error_code = None
    error_detail = ""
    secrets_mask = (profile["key"], profile["secret"], tcfg.get("authtoken", ""), tcfg.get("cf_token", ""))

    async def do_reconnect():
        if tunnel is None or tcfg["provider"] == "local" or not lobby.active():
            return
        if reconnect_lock.locked() or time.monotonic() - last_reconnect[0] < 5:
            return
        async with reconnect_lock:
            last_reconnect[0] = time.monotonic()
            lobby.tunnel_info = dict(lobby.tunnel_info, state="connecting", error=None, detail="Reconnecting tunnel…")
            lobby.publish()
            await asyncio.to_thread(tunnel.stop)
            if not lobby.active():
                return
            ok = await asyncio.to_thread(tunnel.start, timeout=35, retries=2)
            if not lobby.active():
                return
            st = tunnel.status()
            if ok and st.get("url"):
                lobby.set_public_origin(st["url"])
            lobby.tunnel_info = st
            lobby.publish()

    def schedule_reconnect():
        nonlocal reconnect_task
        if (lobby.active() and tcfg["provider"] != "local"
                and (reconnect_task is None or reconnect_task.done())):
            reconnect_task = asyncio.create_task(do_reconnect())

    async def monitor_tunnel():
        last_state = lobby.tunnel_info.get("state")
        while lobby.active() and tunnel is not None:
            await asyncio.sleep(2)
            st = tunnel.status()
            if st.get("state") != last_state:
                last_state = st.get("state")
                lobby.tunnel_info = st
                lobby.publish()

    async def observe():
        nonlocal stage, room, analyzer, tunnel, monitor_task, error_code, error_detail
        await server.setup()
        await web.TCPSite(server, "127.0.0.1", urlsplit(LOCAL_BASE).port).start()
        stage = "checkpoint"
        emit(stage)
        report = await engine.worker(".venv", "src.models.live_score_worker",
                                     b'{"verify_only":true}', timeout=60)
        if report.get("checkpoint_sha256") != engine.CHECKPOINT:
            raise ValueError()
        if tcfg["provider"] != "local":
            stage = "tunnel"
            emit("tunnel", tunnel={"provider": tcfg["provider"], "state": "connecting", "url": tcfg.get("domain") or None})
            tunnel = TunnelProcess(tcfg)
            ok = await asyncio.to_thread(tunnel.start, timeout=35, retries=2)
            st = tunnel.status()
            if not ok or not st.get("url"):
                error_code = st.get("error") or "tunnel_error"
                error_detail = redact(st.get("detail") or "Could not establish public tunnel.", secrets_mask)
                raise RuntimeError("tunnel_failed")
            lobby.set_public_origin(st["url"])
            lobby.tunnel_info = st
        stage = "connection"
        emit(stage, room=name)
        token = signed(profile, name, "engageguard-observer", observer=True)
        room, analyzer = await engine.connect_observer(rtc, profile["url"], token, name,
                                                       interval, minutes*60)
        stage = "analysis"
        async def refresh_observer():
            nonlocal room
            try:
                await verify_observer(profile, analyzer)
            finally:
                room = analyzer.room

        analyzer.verify_recovery = refresh_observer
        analyzer.start, analyzer.started_at = time.monotonic(), engine.utc()
        lobby.deadline = analyzer.start + minutes*60
        lobby.analyzer = analyzer
        analyzer.save()
        archive.record_stage(name, "running", started)
        lobby.publish()
        if tunnel is not None:
            monitor_task = asyncio.create_task(monitor_tunnel())
        await analyzer.run()
        if time.monotonic() < lobby.deadline and len(analyzer.records) < 120:
            return "interrupted"
        return "completed"

    task = asyncio.create_task(observe())
    threading.Thread(target=listen, args=(asyncio.get_running_loop(), task, lobby, schedule_reconnect),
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
        lobby.guard_keys.clear()
        emit("closing")
        if tunnel is not None:
            tunnel.cancel_pending()
        if reconnect_task is not None:
            reconnect_task.cancel()
            await asyncio.gather(reconnect_task, return_exceptions=True)
        if monitor_task is not None:
            monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await monitor_task
        if tunnel is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(tunnel.stop)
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
        archive.record_stage(name, result, started)
        extra = {}
        if error_code:
            extra["error_code"] = error_code
        if error_detail:
            extra["error_detail"] = redact(error_detail, secrets_mask)
        emit(result, **extra)


if __name__ == "__main__":
    try:
        asyncio.run(run(*map(int, sys.argv[1:])))
    except Exception:
        emit("setup_error")
        sys.exit(1)
