"""Opt-in real Cloud check. Uses generated blank video and an isolated test room."""
import asyncio
import contextlib
import json
import os
import tempfile
from pathlib import Path
import sys
import time
import aiohttp
from livekit import rtc
from .host_support import LOCAL_BASE
from livekit_analyzer import FLAG
from src.dashboard import archive


async def main():
    proc = await asyncio.create_subprocess_exec(sys.executable,"-u","-m","EngageGuard_Host.session","2","15","2",
        stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
    events=asyncio.Queue()
    async def read():
        while line:=await proc.stdout.readline():
            if line.startswith(b"EG:"):
                msg=json.loads(line[3:])
                print(msg["state"],msg.get("error_code",""),flush=True)
                await events.put(msg)
        await events.put({"state":"exit"})
    reader=asyncio.create_task(read())
    await_close=False
    clients=[]
    try:
        async with asyncio.timeout(210):
            while True:
                event=await events.get()
                if event["state"]=="live": break
                if event["state"]=="exit": raise RuntimeError("Startup failed")
            async with aiohttp.ClientSession() as http:
                for seat in ("instructor","P01","P02"):
                    async with http.post(LOCAL_BASE+"join",json={"code":event["codes"][seat],"name":"Test "+seat},
                                         headers={"Origin":LOCAL_BASE[:-1]}) as response:
                        response.raise_for_status()
                        access=await response.json()
                    client=rtc.Room()
                    clients.append(client)
                    await asyncio.wait_for(client.connect(access["url"],access["token"]),30)
                    assert client.local_participant.attributes[FLAG]=="denied"
                    print("joined",seat,flush=True)
                # Re-enter one departed seat using the host's actual replacement workflow.
                await clients[2].disconnect()
                path=archive.ROOT/"live_meetings"/(event["room"]+".json")
                for _ in range(30):
                    if "P02" not in json.loads(path.read_text())["participants"]:
                        break
                    await asyncio.sleep(.5)
                proc.stdin.write(b"REPLACE P02\n")
                await proc.stdin.drain()
                async with asyncio.timeout(20):
                    while True:
                        renewal=await events.get()
                        code=renewal.get("codes",{}).get("P02")
                        if code and code != event["codes"]["P02"]:
                            break
                async with http.post(LOCAL_BASE+"join",json={"code":code},
                                     headers={"Origin":LOCAL_BASE[:-1]}) as response:
                    response.raise_for_status()
                    renewed=await response.json()
                clients[2] = rtc.Room()
                await asyncio.wait_for(clients[2].connect(renewed["url"],renewed["token"]),30)
                assert clients[2].local_participant.attributes[FLAG]=="denied"
                print("Departed student rejoined with a replacement code",flush=True)
            source=rtc.VideoSource(64,64)
            track=rtc.LocalVideoTrack.create_video_track("generated test pattern",source)
            await clients[1].local_participant.publish_track(track,rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_CAMERA))
            async def frames():
                frame=rtc.VideoFrame(64,64,rtc.VideoBufferType.RGBA,bytes([122,122,122,255])*4096)
                while True:
                    source.capture_frame(frame)
                    await asyncio.sleep(.08)
            pump=asyncio.create_task(frames())
            try:
                await clients[1].local_participant.set_attributes({FLAG:"granted"})
                path=archive.ROOT/"live_meetings"/(event["room"]+".json")
                for _ in range(50):
                    await asyncio.sleep(1)
                    doc=json.loads(path.read_text())
                    if doc["records"]: break
                assert doc["records"] and all(r["student_id"]=="P01" for r in doc["records"])
                row=doc["records"][0]
                print("Generated frame window:",row["status"], row["received_samples"],
                      row.get("behaviour_effective_hz"),flush=True)
                assert row["received_samples"] >= 24 and row["valid_samples"] == 0
                assert row["risk_score"] is None and row["sampled_blink_events"] is None
                assert row["behaviour_samples"] > row["received_samples"]
                await clients[1].local_participant.set_attributes({FLAG:"denied"})
                for _ in range(10):
                    await asyncio.sleep(.5)
                    if json.loads(path.read_text())["participants"]["P01"]["permission"] is False: break
                else: raise RuntimeError("Withdrawal not confirmed")
                print("Withdrawal confirmed",flush=True)
                await_close=True
            finally:
                pump.cancel()
                await asyncio.gather(pump,return_exceptions=True)
    finally:
        if proc.returncode is None:
            with contextlib.suppress(BrokenPipeError,ConnectionResetError):
                proc.stdin.write(b"STOP\n")
                await proc.stdin.drain()
            await asyncio.wait_for(proc.wait(),45)
        await reader
        if await_close:
            outcome=json.loads((archive.ROOT/"meeting_status"/(event["room"]+".json")).read_text())
            assert outcome["state"]=="ended", outcome["state"]
        for c in clients:
            await asyncio.wait_for(c.disconnect(), 5)


if __name__=="__main__":
    try:
        with tempfile.TemporaryDirectory(prefix="eg-qa-") as directory:
            os.environ["ENGAGEGUARD_TEST_OUTPUT"]=directory
            archive.ROOT=Path(directory)
            asyncio.run(main())
    except Exception as exc:
        print("Acceptance did not complete:",type(exc).__name__)
        sys.exit(1)
