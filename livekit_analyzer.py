"""Consenting adult volunteer demonstration; no raw frame persistence or training."""
import argparse
import asyncio
import datetime as dt
import http.server
import json
import os
from pathlib import Path
import re
import threading
import time

from meet_invites import make_invites, validate
ROOT=Path(__file__).resolve().parent
FLAG='eg_observation_consent_v2'
N=32
WINDOW=10.
MAX_PIXELS=640*480
CHECKPOINT='7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a'


def utc(): return dt.datetime.now(dt.timezone.utc).isoformat()
def pseudonym(identity): return re.fullmatch(r'P0[1-4]',identity) is not None

def slot_for(elapsed):
    """One new received frame per slot, at/after midpoint, never fill earlier slots."""
    if not 0<=elapsed<WINDOW: return None
    i=int(elapsed*N/WINDOW)
    return i if elapsed>=(i+.5)*WINDOW/N else None


def pack_slots(slots):
    if len(slots)!=N: raise ValueError('Expected 32 slots')
    shapes=[]; parts=[]
    for f in slots:
        if f is None: shapes.append(None); continue
        w,h,b=f
        if min(w,h)<1 or w*h>MAX_PIXELS or len(b)!=w*h*4: raise ValueError('Invalid frame')
        shapes.append([w,h]);parts.append(b)
    return json.dumps(shapes).encode()+b'\n'+b''.join(parts)


def blank(reason):
    return dict(valid_samples=0,coverage=0.,risk_score=None,threshold_alert=None,status='insufficient_observation',behavior={},reason=reason,processing_seconds=0.,worker_peak_rss_mib=None)


def consent(p):
    return p is not None and pseudonym(p.identity) and p.attributes.get(FLAG)=='granted'


async def worker(envname,module,payload,timeout=35):
    exe=ROOT/envname/'Scripts/python.exe'
    # The workers never receive conferencing credentials.
    env={k:v for k,v in os.environ.items() if not k.startswith('LIVEKIT_')}
    env.update(OMP_NUM_THREADS='4',MKL_NUM_THREADS='4')
    p=await asyncio.create_subprocess_exec(str(exe),'-m',module,cwd=str(ROOT),env=env,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    try:
        out,err=await asyncio.wait_for(p.communicate(payload),timeout)
        if p.returncode: raise RuntimeError(module+' failed (exit '+str(p.returncode)+')')
        return json.loads(out)
    finally:
        if p.returncode is None:
            try: p.kill()
            except ProcessLookupError: pass
            await p.wait()


class Analyzer:
    def __init__(self,rtc,room,name,interval,duration):
        self.rtc=rtc;self.room=room;self.name=name;self.interval=interval;self.duration=duration
        self.start=time.monotonic();self.started_at=utc();self.stopped=False
        self.jobs={};self.instances={};self.epochs={};self.next_due={};self.requested=set();self.records=[];self.events=[];self.state={};self.serial=asyncio.Lock();self.counter=0
        self.out=ROOT/'outputs'/'live_meetings'/f'{name}.json';self.out.parent.mkdir(parents=True,exist_ok=True)

    def event(self,identity,action):
        self.events.append(dict(at=utc(),participant=identity,event=action));self.events=self.events[-200:]
        print(f'{identity}: {action}',flush=True)

    def publication(self,p):
        if not consent(p):return None
        cams=[pub for pub in p.track_publications.values() if pub.source==self.rtc.TrackSource.SOURCE_CAMERA and pub.kind==self.rtc.TrackKind.KIND_VIDEO and not pub.muted]
        return cams[0] if len(cams)==1 else None

    def current(self,identity):
        return self.room.remote_participants.get(identity)

    def allowed(self,identity,participant_sid,track_sid):
        p=self.current(identity);pub=self.publication(p)
        return not self.stopped and consent(p) and p.sid==participant_sid and pub is not None and pub.sid==track_sid and pub.track is not None and pub.subscribed

    def cancel(self,identity,reason):
        task=self.jobs.get(identity)
        if task is not None and not task.done() and not task.cancelling():
            task.cancel();self.epochs[identity]=self.epochs.get(identity,0)+1;self.event(identity,'window_cancelled_'+reason)

    def on_change(self,*_):
        # Use current SDK state; explicit invalidation events below also cancel jobs.
        self.reconcile()

    def on_attrs(self,changed,p):
        if FLAG in changed:
            if self.state.get(p.identity,{}).get("permission") and not consent(p):
                self.event(p.identity,"permission_withdrawn")
            self.epochs[p.identity]=self.epochs.get(p.identity,0)+1
            self.cancel(p.identity,'permission_changed')
            if not consent(p):self.next_due.pop(p.identity,None)
        self.reconcile()

    def on_leave(self,p):
        self.cancel(p.identity,'disconnected');self.next_due.pop(p.identity,None)
        self.reconcile()

    def on_track_lost(self,track,pub,p):
        if pub.source==self.rtc.TrackSource.SOURCE_CAMERA:
            self.epochs[p.identity]=self.epochs.get(p.identity,0)+1;self.cancel(p.identity,'track_lost')
        self.reconcile()

    def on_mute(self,p,pub):
        if pub.source==self.rtc.TrackSource.SOURCE_CAMERA:
            self.epochs[p.identity]=self.epochs.get(p.identity,0)+1;self.cancel(p.identity,'camera_muted')
        self.reconcile()

    def on_unpublish(self,pub,p):
        if pub.source==self.rtc.TrackSource.SOURCE_CAMERA:
            self.epochs[p.identity]=self.epochs.get(p.identity,0)+1;self.cancel(p.identity,'camera_unpublished')
        self.reconcile()

    def stop(self,*_):
        self.stopped=True
        for i in list(self.jobs):self.cancel(i,'observer_stopped')

    def register(self):
        for event,callback in [('participant_connected',self.on_change),('participant_disconnected',self.on_leave),('participant_attributes_changed',self.on_attrs),('track_published',self.on_change),('track_unpublished',self.on_unpublish),('track_subscribed',self.on_change),('track_unsubscribed',self.on_track_lost),('track_muted',self.on_mute),('track_unmuted',self.on_change),('reconnecting',self.stop),('disconnected',self.stop)]:
            self.room.on(event,callback)

    def reconcile(self):
        if self.stopped:return
        state={}; seen=set(); now=time.monotonic()
        for identity,p in list(self.room.remote_participants.items()):
            if not pseudonym(identity):continue
            pub=self.publication(p); permitted=consent(p)
            for q in p.track_publications.values():
                k=(p.sid,q.sid);seen.add(k);want=pub is not None and q.sid==pub.sid
                if want and k not in self.requested:
                    q.set_subscribed(True);self.requested.add(k)
                elif not want and (k in self.requested or q.subscribed):
                    q.set_subscribed(False);self.requested.discard(k)
            ready=bool(pub is not None and pub.track is not None and pub.subscribed)
            key=(identity,p.sid)
            if key not in self.instances:self.instances[key]=f'{identity}-{1+sum(k[0]==identity for k in self.instances):02d}'
            state[identity]=dict(permission=permitted,camera_ready=ready,participant_instance=self.instances[key])
            if not permitted:
                self.cancel(identity,'permission_denied');self.next_due.pop(identity,None)
            elif identity not in self.next_due:
                self.next_due[identity]=now+1.5 # short subscription warm-up, not a new frame window
        self.requested.intersection_update(seen)
        for identity in set(self.state)-set(state):
            self.cancel(identity,'participant_absent');self.next_due.pop(identity,None)
        for identity,s in state.items():
            if self.state.get(identity)!=s:
                self.event(identity,'permission_'+('granted' if s['permission'] else 'denied')+'_camera_'+('ready' if s['camera_ready'] else 'unavailable'))
        self.state=state

    def save(self):
        doc=dict(scope='controlled consenting adult volunteer live engineering demonstration; uncalibrated scores; not accuracy validation',room=self.name,started_at=self.started_at,updated_at=utc(),active=not self.stopped,interval_seconds=self.interval,window_seconds=WINDOW,checkpoint_sha256=CHECKPOINT,participants=self.state,records=self.records,events=self.events,raw_frames_saved=False)
        temp=self.out.with_suffix('.tmp');temp.write_text(json.dumps(doc,indent=2,allow_nan=False),encoding='utf-8')
        # replace atomically; brief Windows sharing races should not stop capture.
        for attempt in range(5):
            try:
                os.replace(temp, self.out)
                return
            except PermissionError:
                if not self.stopped:
                    return  # The next periodic snapshot contains all completed rows.
                if attempt == 4:
                    raise
                time.sleep(.05)

    def add(self,identity,start,row,captured):
        self.counter+=1
        p=self.current(identity)
        instance=self.instances[(identity,p.sid)]
        self.records.append(dict(row,student_id=identity,participant_instance=instance,capture_epoch=self.epochs.get(identity,0),session_id=self.name,clip_id=f'{self.name}:{identity}:{self.counter:04}',window_start_sec=round(start-self.start,3),window_end_sec=round(start-self.start+WINDOW,3),received_samples=captured,completed_at=utc()))
        self.event(identity,'window_'+row['status']);self.save()

    async def capture(self,identity):
        start=time.monotonic();p=self.current(identity)
        if not consent(p):return
        sid=p.sid;pub=self.publication(p)
        if pub is None or pub.track is None or not pub.subscribed:
            await asyncio.sleep(WINDOW)
            p=self.current(identity)
            if not self.stopped and consent(p) and p.sid==sid:self.add(identity,start,blank('camera_unavailable_at_window_start'),0)
            return
        track_sid=pub.sid; slots=[None]*N
        stream=self.rtc.VideoStream(pub.track,capacity=2,format=self.rtc.VideoBufferType.RGBA)
        async def receive():
            async for event in stream:
                if not self.allowed(identity,sid,track_sid):return
                elapsed=time.monotonic()-start
                if elapsed>=WINDOW:return
                i=slot_for(elapsed)
                if i is None or slots[i] is not None:continue
                f=event.frame;w,h=f.width,f.height
                if min(w,h)<1 or w*h>MAX_PIXELS:continue
                b=bytes(f.data)
                if len(b)==w*h*4:slots[i]=(w,h,b)
        task=asyncio.create_task(receive())
        try:
            try:await asyncio.sleep(WINDOW)
            finally:
                task.cancel(); result=await asyncio.gather(task,return_exceptions=True)
                await stream.aclose()
            if result and isinstance(result[0],Exception):raise RuntimeError('Video reader failed')
            if not self.allowed(identity,sid,track_sid):return
            captured=sum(f is not None for f in slots)
            if captured<24:
                self.add(identity,start,blank('fewer_than_24_received_samples'),captured);return
            async with self.serial:
                if not self.allowed(identity,sid,track_sid):return
                payload=pack_slots(slots);slots.clear()
                try: geom=await worker('.venv-geometry','src.models.live_geometry_worker',payload)
                finally: del payload
                if not self.allowed(identity,sid,track_sid):return
                row=await worker('.venv','src.models.live_score_worker',json.dumps(geom).encode())
                del geom
                if not self.allowed(identity,sid,track_sid):return
                self.add(identity,start,row,captured)
        finally:slots.clear()

    async def run(self):
        self.event('observer','connected');self.save()
        try:
            while not self.stopped and time.monotonic()-self.start<self.duration and len(self.records)<120:
                self.reconcile();now=time.monotonic()
                for identity,task in list(self.jobs.items()):
                    if task.done():
                        self.jobs.pop(identity)
                        if not task.cancelled() and task.exception() is not None:self.event(identity,'window_error_'+type(task.exception()).__name__)
                for identity,due in list(self.next_due.items()):
                    if now>=due:
                        self.next_due[identity]=due+self.interval
                        if self.next_due[identity]<=now:self.next_due[identity]=now+self.interval
                        if identity not in self.jobs and consent(self.current(identity)):
                            self.jobs[identity]=asyncio.create_task(self.capture(identity));self.event(identity,'window_started')
                        elif identity in self.jobs:self.event(identity,'scheduled_window_skipped_busy')
                self.save();await asyncio.sleep(.5)
        finally:
            self.stop();await asyncio.gather(*self.jobs.values(),return_exceptions=True);self.jobs.clear();self.event('observer','stopped');self.save()


class StartupError(Exception):
    """Fixed stage labels and exception types only; never expose credentials."""


async def connect_observer(rtc, url, token, name, interval, duration,
                           timeout=45, attempts=2):
    for attempt in range(1, attempts+1):
        room=rtc.Room()
        an=Analyzer(rtc,room,name,interval,duration)
        an.register()
        print(f'[3/4] LiveKit connection: attempt {attempt}/{attempts} (timeout {timeout}s)',flush=True)
        try:
            await asyncio.wait_for(room.connect(url,token,options=rtc.RoomOptions(auto_subscribe=False)),timeout)
            if an.stopped:
                raise RuntimeError('Observer disconnected during startup')
            print('[3/4] LiveKit observer connected.',flush=True)
            return room,an
        except BaseException as exc:
            an.stop()
            try:await asyncio.wait_for(room.disconnect(),5)
            except Exception:pass
            if isinstance(exc,asyncio.CancelledError):raise
            if not isinstance(exc,Exception):raise
            if isinstance(exc,TimeoutError) and attempt<attempts:
                print('LiveKit connection timed out; retrying with a fresh room client.',flush=True)
                await asyncio.sleep(2)
                continue
            raise StartupError('LiveKit observer connection: '+type(exc).__name__+
                '. Check internet access, project status and matching credentials; do not share tokens.') from None
    raise StartupError('LiveKit observer connection exhausted retries.')


async def main_async(args):
    from livekit import rtc,api
    url,key,secret=(os.environ.get(k,'').strip() for k in ('LIVEKIT_URL','LIVEKIT_API_KEY','LIVEKIT_API_SECRET'))
    validate(url,args.base)
    if not key or not secret:raise ValueError('Credentials missing')
    print('[1/4] Verifying frozen checkpoint (timeout 60s)...',flush=True)
    try:
        verify=await worker('.venv','src.models.live_score_worker',b'{"verify_only":true}',timeout=60)
        if verify.get('checkpoint_sha256')!=CHECKPOINT:raise RuntimeError('Frozen checkpoint mismatch')
    except Exception as exc:
        raise StartupError('Frozen checkpoint verification: '+type(exc).__name__+
            '. Check .venv and the frozen model files.') from None
    print('[1/4] Frozen checkpoint verified.',flush=True)
    name,invites=make_invites(url,args.base,key,secret,args.participants)
    tok=(api.AccessToken(key,secret).with_identity('engageguard-observer').with_ttl(dt.timedelta(minutes=10)).with_grants(api.VideoGrants(room_join=True,room=name,can_publish=False,can_subscribe=True,can_publish_data=False,room_record=False)).to_jwt())
    room=None;an=None;server=None
    try:
        print('[2/4] Preparing meeting page...',flush=True)
        if args.base=='http://127.0.0.1:8765/':
            class Handler(http.server.SimpleHTTPRequestHandler):
                def __init__(self,*a,**kw):super().__init__(*a,directory=str(ROOT/'meet'),**kw)
                def log_message(self,*a):pass
            try:
                server=http.server.ThreadingHTTPServer(('127.0.0.1',8765),Handler)
                threading.Thread(target=server.serve_forever,daemon=True).start()
            except OSError:
                raise StartupError('Local meeting server: port 8765 could not be opened. Stop the previous meeting server.') from None
        print('[2/4] Meeting page ready.',flush=True)
        room,an=await connect_observer(rtc,url,tok,name,args.interval,args.minutes*60)
        print('[4/4] Session ready.',flush=True)
        an.start=time.monotonic();an.started_at=utc()
        print('Room:',name,'\nPRIVATE invitation links — do not share in chat or logs:',flush=True)
        for identity,link in invites:print(identity+':',link,flush=True)
        print('Local derived output:',an.out,'\nObserver connected. Grant permission in updated meeting page to begin. Ctrl+C stops.',flush=True)
        await an.run()
    finally:
        if an is not None:an.stop()
        if room is not None:
            try:await asyncio.wait_for(room.disconnect(),5)
            except Exception:pass
        if server:server.shutdown();server.server_close()


def main():
    p=argparse.ArgumentParser();p.add_argument('--participants',type=int,choices=(2,3,4),default=2);p.add_argument('--interval',type=int,default=60);p.add_argument('--minutes',type=int,default=15);p.add_argument('--base',default='http://127.0.0.1:8765/')
    a=p.parse_args()
    if not 15<=a.interval<=300 or not 1<=a.minutes<=30:p.error('interval 15–300, minutes 1–30')
    try:asyncio.run(main_async(a))
    except KeyboardInterrupt:print('Stopped by operator.')
    except StartupError as e:print('Analyzer failed:',str(e),flush=True);return 1
    except Exception as e:print('Analyzer failed:',type(e).__name__,'— verify port, credentials, SDK and frozen checkpoint.',flush=True);return 1
    return 0

if __name__=='__main__':raise SystemExit(main())
