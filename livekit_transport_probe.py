"""Synthetic-only LiveKit Cloud transport smoke test. No camera, microphone, files or model inference."""
import asyncio
import datetime as dt
import getpass
import importlib.metadata as md
import json
import os
import secrets
import argparse
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit


class SafeProbeError(Exception):
    """Messages in this class must never contain credentials."""


def parse_env_block(text):
    names = ('LIVEKIT_URL', 'LIVEKIT_API_KEY', 'LIVEKIT_API_SECRET')
    values = {}
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(?:export\s+|\$env:)?(LIVEKIT_URL|LIVEKIT_API_KEY|LIVEKIT_API_SECRET)\s*=\s*(.*?)\s*", line)
        if not match:
            continue
        name, value = match.groups()
        if name in values:
            raise SafeProbeError('Duplicate credential variable in copied block: ' + name)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    missing = [name for name in names if not values.get(name)]
    if missing:
        raise SafeProbeError('Copied block is missing: ' + ', '.join(missing) + '. Copy the entire Environment variables section.')
    return tuple(values[name] for name in names)


def credentials(stdin_env=False):
    if stdin_env:
        if sys.stdin.isatty():
            raise SafeProbeError('Use the PowerShell Get-Clipboard pipeline with --stdin-env.')
        url, key, secret = parse_env_block(sys.stdin.read())
    else:
        url = os.getenv('LIVEKIT_URL') or input('LiveKit project WebSocket URL: ')
        key = os.getenv('LIVEKIT_API_KEY') or input('LiveKit API key (visible): ')
        secret = os.getenv('LIVEKIT_API_SECRET') or getpass.getpass('LiveKit API secret (hidden): ')
    url, key, secret = (v.strip() for v in (url, key, secret))
    try:
        parsed = urlsplit(url)
        valid_url = (parsed.scheme == 'wss' and parsed.hostname and not parsed.username
                     and not parsed.password and not parsed.query and not parsed.fragment
                     and parsed.hostname.endswith('.livekit.cloud') and parsed.path in ('', '/'))
    except ValueError:
        valid_url = False
    if not valid_url:
        raise SafeProbeError('Invalid project URL. Use the WebSocket URL from LiveKit Cloud (wss://...livekit.cloud).')
    if not key or not secret:
        raise SafeProbeError('API key or secret is empty.')
    if any(c.isspace() for v in (key, secret) for c in v):
        raise SafeProbeError('Key or secret contains whitespace. Copy the original values again.')
    print('Credential fields present; URL format valid. Values are not displayed.', flush=True)
    return url, key, secret


def color_check(data, expected):
    # RGBA sample: tolerate codec conversion, require strong color dominance.
    if len(data) < 4:
        return False
    r,g,b = data[:3]
    return (r > 100 and r > g+40 and r > b+40) if expected == 'red' else (b > 100 and b > r+40 and b > g+40)


async def probe(url, key, secret):
    from livekit import rtc, api
    room_name = 'eg-transport-probe-' + secrets.token_hex(8)
    expected = {'synthetic-p01':'red', 'synthetic-p02':'blue'}
    stats = {p:{'frames':0,'matching_color':0,'resolution':None,'track_sid':None} for p in expected}
    rooms = []
    readers = []
    streams = []
    errors = []
    observer = rtc.Room()
    rooms.append(observer)
    t0 = time.monotonic()
    def token(identity, publish):
        return (api.AccessToken(key, secret).with_identity(identity)
                .with_ttl(dt.timedelta(minutes=5))
                .with_grants(api.VideoGrants(room_join=True, room=room_name,
                       can_publish=publish, can_subscribe=not publish,
                       can_publish_data=False, room_record=False,
                       can_publish_sources=['camera'] if publish else None)).to_jwt())

    async def read(track, pub, identity):
        stream = rtc.VideoStream(track, capacity=2, format=rtc.VideoBufferType.RGBA)
        streams.append(stream)
        try:
            async for event in stream:
                frame = event.frame
                data = frame.data.cast('B') if hasattr(frame.data, 'cast') else memoryview(frame.data).cast('B')
                s = stats[identity]
                s['frames'] += 1
                s['matching_color'] += int(color_check(data, expected[identity]))
                s['resolution'] = [frame.width,frame.height]
                s['track_sid'] = pub.sid
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            errors.append(type(exc).__name__)

    @observer.on('track_subscribed')
    def subscribed(track, publication, participant):
        identity = participant.identity
        if identity in expected and track.kind == rtc.TrackKind.KIND_VIDEO:
            readers.append(asyncio.create_task(read(track, publication, identity)))

    async def connect(room, identity, publish):
        print('Connecting:', identity, flush=True)
        try:
            await asyncio.wait_for(room.connect(url, token(identity,publish), options=rtc.RoomOptions(auto_subscribe=not publish)), 20)
        except Exception as exc:
            raise SafeProbeError('Connection failed for ' + identity + ' (' + type(exc).__name__ + '). Check project URL, matching key/secret, and network.') from None
        print('Connected:', identity, flush=True)

    async def publish(identity, rgb):
        room=rtc.Room(); rooms.append(room)
        await connect(room, identity, True)
        source=rtc.VideoSource(160,120)
        track=rtc.LocalVideoTrack.create_video_track(identity,source)
        opts=rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_CAMERA)
        try:
            await asyncio.wait_for(room.local_participant.publish_track(track,opts),15)
        except Exception as exc:
            raise SafeProbeError('Synthetic track publication failed for ' + identity + ' (' + type(exc).__name__ + ').') from None
        print('Published:', identity, flush=True)
        pixel=bytes((*rgb,255)); frame=rtc.VideoFrame(160,120,rtc.VideoBufferType.RGBA,pixel*(160*120))
        return source,track,frame

    try:
        await connect(observer,'engageguard-probe',False)
        a,b=await asyncio.gather(publish('synthetic-p01',(220,20,20)),publish('synthetic-p02',(20,20,220)))
        for _ in range(80):
            for source,track,frame in (a,b):
                source.capture_frame(frame)
            await asyncio.sleep(.1)
        checks={p:bool(s['frames']>=10 and s['matching_color']/max(s['frames'],1)>=.9 and s['track_sid']) for p,s in stats.items()}
        distinct=bool(stats['synthetic-p01']['track_sid'] and stats['synthetic-p02']['track_sid'] and stats['synthetic-p01']['track_sid']!=stats['synthetic-p02']['track_sid'])
        return {'scope':'synthetic video transport only; no human observations or prediction',
                'room':room_name,'sdk_versions':{n:md.version(n) for n in ('livekit','livekit-api')},
                'participants':stats,'identity_color_checks':checks,'distinct_track_sids':distinct,
                'reader_errors':errors,'elapsed_seconds':round(time.monotonic()-t0,3),
                'pass':all(checks.values()) and distinct and not errors}
    finally:
        for task in readers: task.cancel()
        await asyncio.gather(*readers,return_exceptions=True)
        for stream in streams:
            try: await asyncio.wait_for(stream.aclose(),3)
            except Exception: pass
        for room in reversed(rooms):
            try: await asyncio.wait_for(room.disconnect(),5)
            except Exception: pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stdin-env', action='store_true', help='Read copied LiveKit environment variables from standard input.')
    args = parser.parse_args()
    try:
        url,key,secret=credentials(args.stdin_env)
        print('Starting synthetic transport test...', flush=True)
        report=asyncio.run(probe(url,key,secret))
    except SafeProbeError as exc:
        print('Transport probe failed:', str(exc))
        return 1
    except Exception as exc:
        # Avoid exception text which may include connection credentials.
        print('Transport probe failed:',type(exc).__name__)
        print('Check SDK installation, project URL, credentials and network. Do not share API secrets or tokens.')
        return 1
    out=Path('outputs'); out.mkdir(exist_ok=True)
    path=out/('livekit_transport_probe_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')
    path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2)); print('Saved:',path)
    return 0 if report['pass'] else 2

if __name__=='__main__':
    raise SystemExit(main())
