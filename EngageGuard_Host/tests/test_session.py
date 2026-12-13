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
        self.an.current.return_value = None
        self.lobby.analyzer = self.an
        self.lobby.deadline = time.monotonic()+60
        self.client = TestClient(TestServer(self.lobby.application()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def redeem(self, code, origin=store.LOCAL_BASE[:-1]):
        return await self.client.post("/join", headers={"Origin":origin}, json={"code":code})

    async def test_lobby_and_single_use(self):
        for path in service.ASSETS:
            response = await self.client.get(path)
            self.assertEqual(response.status, 200)
            self.assertNotIn(self.profile["secret"], await response.text())
        for path in ("/.gitignore", "/outputs/", "/api/settings", "/app_final.py"):
            self.assertEqual((await self.client.get(path)).status, 404)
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
                        self.assertIn(b"Join the meeting",page.read())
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
