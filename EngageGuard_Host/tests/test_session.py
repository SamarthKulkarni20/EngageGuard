"""Run with .venv-livekit. Local sockets, disposable signing keys, no cloud traffic."""
import asyncio
import json
import queue
import subprocess
import sys
import threading
from urllib import request
import os
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch, Mock

from aiohttp.test_utils import TestClient, TestServer
import jwt

from EngageGuard_Host import host_support as store
from EngageGuard_Host import session as service
from EngageGuard_Host.preferences import validate


def dummy():
    return dict(url="wss://demo.livekit.cloud", key=secrets.token_hex(8),
                secret=secrets.token_hex(32), base=store.LOCAL_BASE)


class SettingsTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "requires DPAPI")
    def test_persistent_profile(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, LOCALAPPDATA=td):
            p = dummy()
            store.save_profile(p)
            self.assertNotIn(p["secret"].encode(), store.profile_path().read_bytes())
            self.assertEqual(store.load_profile(), p)
            store.forget_profile()
            self.assertIsNone(store.load_profile())

    def test_origins(self):
        validate(dummy())
        validate(dict(dummy(), base="https://meet.example.org/"))
        for base in ("http://example.org/", "https://user@host/", "https://site/foo", "https://site/#invite"):
            with self.assertRaises(ValueError):
                validate(dict(dummy(), base=base))


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        patch.object(service.archive,"ROOT",Path(td.name)).start()
        self.events = patch.object(service, "emit").start()
        self.addCleanup(patch.stopall)
        self.profile = dummy()
        self.lobby = service.Lobby(self.profile, "eg-meet-0123456789ab", 2)
        self.an = Mock(stopped=False)
        self.an.guard_status = {}
        self.an.instances = {("P01", "instance"): "P01-01", ("P01", "s1"): "P01-02"}
        self.grant = "a"*32
        self.an.current.return_value = None
        self.lobby.analyzer = self.an
        self.lobby.deadline = time.monotonic()+60
        self.client = TestClient(TestServer(self.lobby.application()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def redeem(self, code, origin=store.LOCAL_BASE[:-1]):
        return await self.client.post("/join", headers={"Origin":origin}, json={"code":code})

    async def monitor(self, headers, kind="keyboard_count", state="active", revision=1):
        return await self.client.post("/guard", headers=headers, json={"grant": self.grant,
            "kind":kind, "state":state, "revision":revision})

    def report(self, kind="keyboard_count", value=3, threshold=0, event_id="b"*32):
        return dict(kind=kind, value=value, threshold=threshold, id=event_id, revision=1, grant=self.grant)

    async def test_guard_uses_issued_seat_and_current_permission(self):
        response = await self.redeem(self.lobby.codes["P01"])
        headers = {"Origin": store.LOCAL_BASE[:-1], "X-Guard-Session": response.headers["X-Guard-Session"]}
        data = self.report("sustained_sound", -20, -30)
        self.an.guard_events = []
        self.assertEqual((await self.client.post("/guard",headers=headers,json=data)).status,403)
        person = Mock(identity="P01",sid="instance",attributes={service.engine.FLAG:"granted",service.engine.GUARD_GRANT:self.grant})
        self.an.current.side_effect = lambda seat: person if seat=="P01" else None
        self.assertEqual((await self.client.post("/guard",headers=headers,json=dict(data,text="invalid"))).status,400)
        self.assertEqual((await self.client.post("/guard",headers=headers,json=data)).status,403)
        self.assertEqual((await self.monitor(headers, "sustained_sound")).status,204)
        self.assertEqual((await self.client.post("/guard",headers=headers,json=data)).status,204)
        self.assertEqual(self.an.guard_events[0]["participant"],"P01")
        self.assertEqual((await self.client.post("/guard",headers=headers,json=dict(data,id="d"*32))).status,429)
        person.attributes = {service.engine.FLAG:"denied"}
        self.assertEqual((await self.client.post("/guard",headers=headers,json=data)).status,403)

    async def test_guard_validation_auth_order_rollback_and_rotation(self):
        response = await self.redeem(self.lobby.codes["P01"])
        old_key = response.headers["X-Guard-Session"]
        headers = {"Origin": store.LOCAL_BASE[:-1], "X-Guard-Session": old_key}
        self.an.guard_events = []
        # Unauthenticated malformed JSON is rejected with 403 before body parsing.
        self.assertEqual((await self.client.post("/guard",
            headers={"Origin": store.LOCAL_BASE[:-1], "Content-Type": "application/json"},
            data="{broken")).status, 403)
        person = Mock(identity="P01", sid="s1", attributes={service.engine.FLAG: "granted", service.engine.GUARD_GRANT:self.grant})
        self.an.current.side_effect = lambda seat: person if seat == "P01" else None
        for bad in (
            {"kind": "keyboard_count", "value": 0, "threshold": 0},
            {"kind": "keyboard_count", "value": 1001, "threshold": 0},
            {"kind": "keyboard_count", "value": True, "threshold": 0},
            {"kind": "keyboard_count", "value": 2, "threshold": -10},
            {"kind": "sustained_sound", "value": -40, "threshold": -30},
            {"kind": "sustained_sound", "value": 1, "threshold": -30},
            {"kind": "sustained_sound", "value": -20, "threshold": -4},
            {"kind": "sustained_sound", "value": -20, "threshold": -81},
            {"kind": "other", "value": 1, "threshold": 0},
        ):
            self.assertEqual((await self.client.post("/guard", headers=headers, json=self.report(**bad))).status, 400)
        self.assertEqual((await self.monitor(headers)).status,204)
        # Hard save failure rolls back guard_events and returns 503.
        self.an.save.side_effect = OSError("disk full")
        self.assertEqual((await self.client.post("/guard", headers=headers,
            json=self.report())).status, 503)
        self.assertEqual(self.an.guard_events, [])
        self.an.save.side_effect = None
        # Valid event receives a unique id.
        self.assertEqual((await self.client.post("/guard", headers=headers,
            json=self.report())).status, 204)
        self.assertTrue(self.an.guard_events[0].get("id"))
        # Re-admission on the same seat rotates the Guard key.
        self.an.current.side_effect = None
        self.an.current.return_value = None
        self.lobby.replace("P01")
        fresh = await self.redeem(self.lobby.codes["P01"])
        self.assertNotEqual(fresh.headers["X-Guard-Session"], old_key)
        self.an.current.side_effect = lambda seat: person if seat == "P01" else None
        self.assertEqual((await self.client.post("/guard", headers=headers,
            json=self.report("sustained_sound",-20,-30,"c"*32))).status, 403)
        # Capacity cap rejects beyond 4000 events.
        self.an.guard_events = [{}] * 4000
        new_headers = {"Origin": store.LOCAL_BASE[:-1], "X-Guard-Session": fresh.headers["X-Guard-Session"]}
        self.assertEqual((await self.monitor(new_headers,"sustained_sound")).status,204)
        self.assertEqual((await self.client.post("/guard", headers=new_headers,
            json=self.report("sustained_sound",-20,-30,"c"*32))).status, 503)

    async def activate_student(self):
        response = await self.redeem(self.lobby.codes["P01"])
        headers = {"Origin": store.LOCAL_BASE[:-1], "X-Guard-Session": response.headers["X-Guard-Session"]}
        person = Mock(identity="P01", sid="s1", attributes={service.engine.FLAG:"granted", service.engine.GUARD_GRANT:self.grant})
        self.an.current.side_effect = lambda seat: person if seat=="P01" else None
        self.an.guard_events = []
        self.assertEqual((await self.monitor(headers)).status, 204)
        self.assertEqual(self.an.guard_events, [])
        return headers, person

    async def test_guard_ack_replay_and_payload_conflict(self):
        headers, person = await self.activate_student()
        for _ in range(2):
            r = await self.client.post("/guard", headers=headers, json=self.report())
            self.assertEqual(r.status, 204)
            self.assertEqual(r.headers["X-Guard-Ack"], self.report()["id"])
        self.assertEqual(len(self.an.guard_events), 1)
        event = self.an.guard_events[0]
        self.assertEqual(event["participant_instance"], "P01-02")
        self.assertEqual(event["session_id"], self.lobby.name)
        self.assertNotIn(self.grant, str(event))
        self.assertEqual((await self.client.post("/guard", headers=headers, json=self.report(value=4))).status,409)

    async def test_keyboard_split_is_validated_and_acknowledged_once(self):
        headers, _ = await self.activate_student()
        data = dict(self.report(), edit_count=2)

        async def post(body):
            return await self.client.post("/guard", headers=headers, json=body)

        for bad in (-1, 4, None, True, "1", 1.5):
            self.assertEqual((await post(dict(data, edit_count=bad))).status, 400)
        for bad in (dict(data, keydown_count=1), dict(data, text="invalid"),
                    dict(self.report("sustained_sound", -20, -30), edit_count=0)):
            self.assertEqual((await post(bad)).status, 400)
        for _ in range(2):
            response = await post(data)
            self.assertEqual(response.headers["X-Guard-Ack"], data["id"])
        event, = self.an.guard_events
        self.assertEqual((event["value"], event["edit_count"], event["keydown_count"]), (3, 2, 1))
        self.assertEqual((await post(dict(data, edit_count=1))).status, 409)
        self.assertEqual((await post(self.report())).status, 409)

    def page_event(self, action, when, event_id, duration=None, **kw):
        body = dict(kind="page_visibility", revision=1, grant=self.grant, action=action,
                    id=event_id*32, absence_id="1"*32, observed_ms=1700000000000+when,
                    duration_ms=duration, threshold=30)
        return dict(body, **kw)

    async def test_visibility_delivery_limits_deduplication_and_unknown_duration(self):
        headers, person = await self.activate_student()
        async def send(body):
            return await self.client.post("/guard", headers=headers, json=body)
        hidden = self.page_event("hidden", 0, "1")
        warn = self.page_event("sustained_absence", 30000, "b", 30000)
        back = self.page_event("returned", 32500, "c", 32500)
        self.assertEqual((await send(hidden)).status, 403)
        self.assertEqual((await self.monitor(headers,"page_visibility")).status,204)
        self.assertEqual((await send(back)).status,409)
        for invalid in [dict(hidden,url="private"),dict(hidden,threshold=0),dict(hidden,observed_ms=True),
                        dict(hidden,action=[]),dict(warn,duration_ms=29999),dict(back,duration_ms=False)]:
            self.assertEqual((await send(invalid)).status,400)
        self.an.save.side_effect = OSError()
        self.assertEqual((await send(hidden)).status,503)
        self.assertFalse(self.an.guard_events)
        self.assertFalse(self.lobby.open_absences)
        self.an.save.side_effect = None
        for item in (hidden, warn, back):
            for _ in range(2):
                self.assertEqual((await send(item)).headers["X-Guard-Ack"],item["id"])
            if item is warn:
                self.assertEqual((await send(dict(warn,id="d"*32))).status,409)
                self.assertEqual((await send(dict(back,duration_ms=45000))).status,400)
        self.assertEqual((await send(dict(back,duration_ms=None))).status,409)
        self.assertEqual([x["action"] for x in self.an.guard_events],["hidden","sustained_absence","returned"])
        self.assertEqual(self.an.guard_status["P01-02"]["page_visibility"]["page_state"],"visible")
        for data in (dict(hidden,id="d"*32,absence_id="d"*32),
                     dict(back,id="e"*32,absence_id="d"*32,duration_ms=None)):
            self.assertEqual((await send(data)).status,204)
        self.assertIsNone(self.an.guard_events[-1]["duration_ms"])
        self.assertNotIn(self.grant, str(self.an.guard_events))
        person.attributes={service.engine.FLAG:"denied"}
        self.assertEqual((await send(hidden)).status,403)

    async def test_visibility_interval_cannot_cross_grants_or_be_replayed_by_replacement(self):
        headers, person = await self.activate_student()
        await self.monitor(headers,"page_visibility")
        hidden = self.page_event("hidden",0,"1")
        self.assertEqual((await self.client.post("/guard",headers=headers,json=hidden)).status,204)
        person.attributes[service.engine.GUARD_GRANT] = self.grant = "f"*32
        await self.monitor(headers,"page_visibility")
        back = self.page_event("returned",3000,"c",3000)
        self.assertEqual((await self.client.post("/guard",headers=headers,json=back)).status,409)
        self.assertEqual((await self.client.post("/guard",headers=headers,json=hidden)).status,403)
        person.sid="new"
        self.an.instances["P01","new"]="P01-03"
        self.assertEqual((await self.client.post("/guard",headers=headers,json=back)).status,403)
        self.assertEqual(len(self.an.guard_events),1)

    async def test_guard_revocation_regrant_reordering_and_replacement(self):
        headers, person = await self.activate_student()
        self.assertEqual((await self.monitor(headers, state="disabled", revision=2)).status,204)
        self.assertEqual((await self.monitor(headers)).status,409)
        self.assertEqual((await self.client.post("/guard",headers=headers,json=self.report())).status,403)
        person.attributes[service.engine.GUARD_GRANT] = "f"*32
        self.assertEqual((await self.monitor(headers,revision=3)).status,403)
        self.grant = "f"*32
        person.sid = "new"
        self.an.instances["P01", "new"]="P01-03"
        self.assertEqual((await self.monitor(headers)).status,403)
        self.assertFalse(self.an.guard_events)

    async def test_guard_stale_heartbeat_and_snapshot_sharing_failure(self):
        headers, person = await self.activate_student()
        self.an.save.return_value = False
        self.assertEqual((await self.client.post("/guard",headers=headers,json=self.report())).status,503)
        self.assertFalse(self.lobby.acknowledged)
        self.assertFalse(self.an.guard_events)
        key = ("P01", "keyboard_count")
        self.lobby.monitoring[key] = self.grant, 1, "active", time.monotonic()-36
        self.assertEqual((await self.client.post("/guard",headers=headers,json=self.report())).status,403)

    async def test_lobby_and_single_use(self):
        for path in service.ASSETS:
            response = await self.client.get(path)
            self.assertEqual(response.status, 200)
            self.assertNotIn(self.profile["secret"], await response.text())
        for path in ("/.gitignore", "/outputs/", "/api/settings", "/app_final.py"):
            self.assertEqual((await self.client.get(path)).status, 404)
        health = await self.client.get("/health")
        self.assertEqual(health.status, 200)
        self.assertEqual(await health.json(), {"service": "engageguard-meet", "status": "ok"})
        code = self.lobby.codes["P01"]
        self.assertEqual((await self.redeem(code,"https://other.example")).status,403)
        responses = await asyncio.gather(self.redeem(code), self.redeem(code))
        self.assertEqual(sorted(r.status for r in responses), [200,403])
        response = next(r for r in responses if r.status==200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        body = await response.json()
        self.assertEqual(set(body), {"url","token"})
        claims = jwt.decode(body["token"], self.profile["secret"], algorithms=["HS256"])
        self.assertEqual(claims["sub"], "P01")
        self.assertEqual(claims["exp"]-claims["nbf"],90)
        self.assertEqual(claims["attributes"][service.engine.FLAG],"denied")
        grants = claims["video"]
        self.assertEqual(grants["room"], self.lobby.name)
        self.assertTrue(grants["roomJoin"] and grants["canUpdateOwnMetadata"])
        self.assertEqual(grants["canPublishSources"], ["camera","microphone"])
        for field in ("roomAdmin","roomRecord","canPublishData","roomCreate"):
            self.assertFalse(grants.get(field))
        self.lobby.replace("P01")
        self.assertNotEqual(self.lobby.codes["P01"],code)
        self.assertEqual((await self.redeem(code)).status,403)

    async def test_recovery_refreshes_only_a_mismatched_observer_roster(self):
        old = Mock(remote_participants={}, disconnect=AsyncMock())
        fresh = Mock(connect=AsyncMock(), remote_participants={})
        self.an.name = self.lobby.name
        self.an.room = old
        self.an.recovering = True
        participant = Mock(identity="P01", sid="seat-one", attributes={service.engine.FLAG:"granted"})
        roster = Mock(participants=[participant])
        cloud = Mock()
        cloud.room.list_participants = AsyncMock(return_value=roster)
        with (patch.object(service.api, "LiveKitAPI") as client,
              patch.object(service.rtc, "Room", return_value=fresh) as create,
              patch.object(service.asyncio,"sleep",new=AsyncMock())):
            client.return_value.__aenter__.return_value = cloud
            old.remote_participants["P01"] = participant
            await service.verify_observer(self.profile, self.an)
            create.assert_not_called()
            old.remote_participants["P01"] = Mock(identity="P01",sid="seat-one",attributes={service.engine.FLAG:"denied"})
            await service.verify_observer(self.profile, self.an)
            self.assertIs(self.an.room, fresh)
            self.an.register.assert_called_once()
            old.disconnect.assert_awaited_once()
            fresh.connect.assert_awaited_once()
            self.assertFalse(fresh.connect.await_args.kwargs["options"].auto_subscribe)
            self.assertFalse(self.lobby.issued)
            self.assertFalse(self.lobby.guard_bindings)
            cloud.room.list_participants.side_effect = TimeoutError()
            await service.verify_observer(self.profile, self.an)
            create.assert_called_once()

    async def test_observer_recovery_reserves_existing_seats_and_preserves_invitations(self):
        self.an.recovering = True
        initial = self.lobby.codes.copy()
        self.lobby.replace('P01')
        for kind in ('instructor', 'P01', 'shared'):
            self.assertEqual((await self.redeem(initial[kind])).status, 503)
        self.assertEqual(initial, self.lobby.codes)
        self.assertFalse(self.lobby.issued)
        self.an.recovering = False
        self.assertEqual((await self.redeem(initial['shared'])).status, 200)
        self.assertEqual(self.lobby.issued, {'P01'})

    async def test_shared_invite_capacity_and_distinct_tokens(self):
        code = self.lobby.codes["shared"]
        responses = await asyncio.gather(*(self.redeem(code) for _ in range(3)))
        self.assertEqual(sorted(r.status for r in responses), [200, 200, 409])
        claims = [jwt.decode((await r.json())["token"], self.profile["secret"], algorithms=["HS256"])
                  for r in responses if r.status == 200]
        self.assertEqual({c["sub"] for c in claims}, {"P01", "P02"})
        for c in claims:
            self.assertEqual(c["attributes"][service.engine.FLAG], "denied")
            self.assertEqual(c["video"]["room"], self.lobby.name)
            self.assertEqual(c["video"]["canPublishSources"], ["camera", "microphone"])
            self.assertFalse(c["video"].get("roomAdmin"))
        self.assertEqual(self.lobby.codes["shared"], code)
        self.assertIsNotNone(self.lobby.codes["instructor"])
        # A pending token must reserve the seat, even before the SDK sees it.
        self.lobby.replace("P01")
        self.assertIsNone(self.lobby.codes["P01"])
        self.lobby.shared_issued_at["P01"] = time.monotonic()-1
        self.lobby.replace("P01")
        private = self.lobby.codes["P01"]
        self.assertTrue(private)
        self.assertEqual((await self.redeem(code)).status,409)
        self.assertEqual((await self.redeem(private)).status,200)
        self.assertEqual((await self.redeem(private)).status,403)

    async def test_shared_revocation_origin_expiry_and_role(self):
        code = self.lobby.codes["shared"]
        self.assertEqual((await self.redeem(code,"https://other.example")).status,403)
        self.lobby.shared_invite(False)
        self.assertEqual((await self.redeem(code)).status,403)
        self.lobby.shared_invite(True)
        fresh = self.lobby.codes["shared"]
        self.assertNotEqual(fresh, code)
        self.assertEqual((await self.redeem(code)).status,403)
        self.assertEqual((await self.redeem(fresh)).status,200)
        teacher = await self.redeem(self.lobby.codes["instructor"])
        self.assertEqual(teacher.status,200)
        self.lobby.deadline = time.monotonic()-1
        self.assertEqual((await self.redeem(fresh)).status,410)

    async def test_signed_presenter_role(self):
        student=(await (await self.redeem(self.lobby.codes["P01"])).json())["token"]
        teacher=(await (await self.redeem(self.lobby.codes["instructor"])).json())["token"]
        for token,identity in ((student,"P01"),(teacher,"instructor")):
            claims=jwt.decode(token,self.profile["secret"],algorithms=["HS256"])
            self.assertEqual(claims["sub"],identity)
            self.assertEqual("screen_share" in claims["video"]["canPublishSources"],identity=="instructor")
            self.assertFalse(claims["video"]["roomAdmin"])

    async def test_expired_occupied_and_denied(self):
        code = self.lobby.codes["P02"]
        self.an.current.return_value = object()
        self.assertEqual((await self.redeem(code)).status,409)
        self.an.current.return_value = None
        self.an.stopped = True
        self.assertEqual((await self.redeem(code)).status,410)
        self.an.stopped = False
        self.lobby.deadline = time.monotonic()-1
        self.assertEqual((await self.redeem(code)).status,410)

    async def test_cloud_cleanup(self):
        with patch.object(service.api, "LiveKitAPI") as client:
            room = client.return_value.__aenter__.return_value.room
            room.remove_participant = AsyncMock(return_value=None)
            room.delete_room = AsyncMock()
            self.assertTrue(await service.close_cloud(self.profile, self.lobby.name, {"P01"}))
            req = room.remove_participant.await_args.args[0]
            self.assertEqual(req.identity, "P01")
            self.assertGreater(req.revoke_token_ts,0)
            self.assertEqual(room.delete_room.await_args.args[0].room, self.lobby.name)
            room.remove_participant.side_effect = TimeoutError()
            self.assertFalse(await service.close_cloud(self.profile, self.lobby.name, {"P01"}))
            self.assertEqual(room.delete_room.await_count, 2)

    async def test_managed_start_stop(self):
        room = Mock(disconnect=AsyncMock())
        self.an.records = []
        self.an.run = AsyncMock(side_effect=asyncio.CancelledError)
        with (patch.object(service,"load_profile",return_value=self.profile),
              patch.object(service,"load_tunnel_config",return_value={"provider":"local","domain":"","tunnel_name":"","executable":"","authtoken":"","cf_token":""}),
              patch.object(service,"listen"),
              patch.object(service.web,"TCPSite") as site,
              patch.object(service.engine,"worker",AsyncMock(return_value={"checkpoint_sha256":service.engine.CHECKPOINT})),
              patch.object(service.engine,"connect_observer",AsyncMock(return_value=(room,self.an))),
              patch.object(service,"close_cloud",AsyncMock(return_value=True)) as close):
            site.return_value.start = AsyncMock()
            await service.run(2,60,15)
            self.assertEqual([c.args[0] for c in self.events.call_args_list],
                             ["checkpoint","connection","live","closing","ended"])
            self.an.stop.assert_called_once()
            close.assert_awaited_once()
            room.disconnect.assert_awaited_once()
            self.assertNotIn(self.profile["secret"], str(self.events.call_args_list))

    async def test_session_with_dynamic_quick_tunnel_and_failure_cleanup(self):
        room = Mock(disconnect=AsyncMock())
        self.an.records = []
        self.an.run = AsyncMock(side_effect=asyncio.CancelledError)
        fake_tunnel = Mock()
        fake_tunnel.start.return_value = True
        fake_tunnel.status.return_value = {
            "provider": "cloudflare_quick", "state": "ready",
            "url": "https://dyn-test-123.trycloudflare.com/",
            "error": None, "detail": "", "restarts": 0, "running": True,
        }
        with (patch.object(service, "load_profile", return_value=self.profile),
              patch.object(service, "load_tunnel_config", return_value={"provider": "cloudflare_quick", "domain": "", "tunnel_name": "", "executable": "", "authtoken": "", "cf_token": ""}),
              patch.object(service, "TunnelProcess", return_value=fake_tunnel),
              patch.object(service, "listen"),
              patch.object(service.web, "TCPSite") as site,
              patch.object(service.engine, "worker", AsyncMock(return_value={"checkpoint_sha256": service.engine.CHECKPOINT})),
              patch.object(service.engine, "connect_observer", AsyncMock(return_value=(room, self.an))),
              patch.object(service, "close_cloud", AsyncMock(return_value=True))):
            site.return_value.start = AsyncMock()
            await service.run(2, 60, 15)
            states = [c.args[0] for c in self.events.call_args_list]
            self.assertEqual(states, ["checkpoint", "tunnel", "connection", "live", "closing", "ended"])
            live_call = next(c for c in self.events.call_args_list if c.args[0] == "live")
            self.assertEqual(live_call.kwargs["base"], "https://dyn-test-123.trycloudflare.com/")
            self.assertEqual(live_call.kwargs["tunnel"]["state"], "ready")
            fake_tunnel.stop.assert_called()

        # Failed tunnel must not emit live/invitations or connect observer.
        self.events.reset_mock()
        bad_tunnel = Mock()
        bad_tunnel.start.return_value = False
        bad_tunnel.status.return_value = {
            "provider": "ngrok", "state": "error", "url": None,
            "error": "auth_failed", "detail": "ngrok authentication failed. authtoken=SECRET12345",
            "restarts": 0, "running": False,
        }
        connect_mock = AsyncMock()
        with (patch.object(service, "load_profile", return_value=self.profile),
              patch.object(service, "load_tunnel_config", return_value={"provider": "ngrok", "domain": "https://demo.ngrok-free.dev/", "tunnel_name": "", "executable": "", "authtoken": "SECRET12345", "cf_token": ""}),
              patch.object(service, "TunnelProcess", return_value=bad_tunnel),
              patch.object(service, "listen"),
              patch.object(service.web, "TCPSite") as site,
              patch.object(service.engine, "worker", AsyncMock(return_value={"checkpoint_sha256": service.engine.CHECKPOINT})),
              patch.object(service.engine, "connect_observer", connect_mock)):
            site.return_value.start = AsyncMock()
            await service.run(2, 60, 15)
            states = [c.args[0] for c in self.events.call_args_list]
            self.assertEqual(states, ["checkpoint", "tunnel", "closing", "tunnel_error"])
            connect_mock.assert_not_awaited()
            bad_tunnel.stop.assert_called()
            self.assertNotIn("SECRET12345", str(self.events.call_args_list))


class ProcessTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "requires DPAPI and the Windows model runtime")
    def test_guest_service_across_processes(self):
        # Real parent pipes, local HTTP, DPAPI, signer, checkpoint check and
        # lifecycle code. Only the cloud observer and admin API are substituted.
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, LOCALAPPDATA=td):
            store.save_profile(dummy())
            with subprocess.Popen([sys.executable, "-u", "-m",
                    "EngageGuard_Host.tests.test_session", "--child"], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                    encoding="utf-8") as child:
                lines = queue.Queue()
                def read():
                    for line in child.stdout:
                        if line.startswith("EG:"):
                            lines.put(json.loads(line[3:]))
                    lines.put({"state":"EOF"})
                threading.Thread(target=read, daemon=True).start()
                def until(state):
                    while True:
                        msg = lines.get(timeout=85)
                        if msg["state"] == state:
                            return msg
                        self.assertNotIn(msg["state"], ("checkpoint_error","connection_error","setup_error","EOF"))
                try:
                    port = until("test_port")["port"]
                    base = f"http://127.0.0.1:{port}"
                    live = until("live")
                    with request.urlopen(base, timeout=3) as page:
                        lobby = page.read()
                        self.assertIn(b"<h1>Join meeting</h1>", lobby)
                        self.assertIn(b'id="adult" type="checkbox" required', lobby)
                    code = live["codes"]["P01"]
                    req = request.Request(base+"/join",data=json.dumps({"code":code}).encode(),
                        headers={"Content-Type":"application/json","Origin":store.LOCAL_BASE[:-1]})
                    with request.urlopen(req,timeout=3) as resp:
                        self.assertIn("token",json.load(resp))
                    self.assertIsNone(until("live")["codes"]["P01"])
                    child.stdin.write("STOP\n")
                    child.stdin.flush()
                    until("ended")
                    self.assertEqual(child.wait(timeout=10),0)
                    with self.assertRaises(OSError):
                        request.urlopen(base,timeout=1)
                finally:
                    if child.poll() is None:
                        child.stdin.close()
                        try: child.wait(timeout=8)
                        except subprocess.TimeoutExpired: child.kill()


def child():
    service.archive.ROOT = Path(os.environ["LOCALAPPDATA"])/"test-history"
    original = service.web.TCPSite
    class TestSite(original):
        def __init__(self, runner, host, port):
            super().__init__(runner, host, 0)
        async def start(self):
            await super().start()
            service.emit("test_port", port=self._server.sockets[0].getsockname()[1])
    class Observer:
        stopped=False
        records=[]
        def save(self): pass
        def current(self, seat): return None
        def stop(self): self.stopped=True
        async def run(self): await asyncio.Event().wait()
    room = Mock(disconnect=AsyncMock())
    with (patch.object(service.web,"TCPSite",TestSite),
          patch.object(service.engine,"connect_observer",AsyncMock(return_value=(room,Observer()))),
          patch.object(service,"close_cloud",AsyncMock(return_value=True))):
        asyncio.run(service.run(2,60,1))


if __name__ == "__main__" and "--child" in sys.argv:
    child()
elif __name__ == "__main__":
    unittest.main()
