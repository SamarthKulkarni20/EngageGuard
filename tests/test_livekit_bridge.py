import asyncio
import json
from types import SimpleNamespace as S
from livekit_analyzer import Analyzer,FLAG,slot_for,pack_slots,blank,consent


def test_slots_and_packet():
    assert slot_for(0) == 0 and slot_for(10) is None
    assert [slot_for((i+.1)*10/32) for i in range(32)]==list(range(32))
    assert [slot_for((i+.5)*10/32) for i in range(32)]==list(range(32))
    a=[None]*32;a[0]=(1,1,b'abcd');a[-1]=(1,2,b'12345678')
    hdr,raw=pack_slots(a).split(b'\n',1)
    assert json.loads(hdr)[0]==[1,1] and json.loads(hdr)[1] is None and raw==b'abcd12345678'


def test_permission_defaults_and_abstention():
    assert not consent(None) and not consent(S(identity='P01',attributes={}))
    assert not consent(S(identity='P01',attributes={'eg_observation_consent':'granted'}))
    assert not consent(S(identity='uninvited',attributes={FLAG:'granted'}))
    assert blank('test')['risk_score'] is None


class Pub:
    def __init__(self,sid,source='cam',kind='video'):
        self.sid=sid;self.source=source;self.kind=kind;self.muted=False;self.subscribed=False;self.track=None;self.calls=[]
    def set_subscribed(self,v):self.calls.append(v);self.subscribed=v;self.track=object() if v else None


def test_selective_subscription_and_revocation(tmp_path,monkeypatch):
    import livekit_analyzer as mod
    monkeypatch.setattr(mod,'ROOT',tmp_path)
    async def run():
        rtc=S(TrackSource=S(SOURCE_CAMERA='cam'),TrackKind=S(KIND_VIDEO='video'))
        a,b,audio=Pub('a'),Pub('b'),Pub('mic','mic','audio')
        p=S(identity='P01',sid='p1',attributes={FLAG:'denied'},track_publications={'a':a,'mic':audio})
        q=S(identity='P02',sid='p2',attributes={FLAG:'granted'},track_publications={'b':b})
        room=S(remote_participants={'P01':p,'P02':q})
        an=Analyzer(rtc,room,'test',60,60)
        an.reconcile();assert a.calls==[] and b.calls==[True] and audio.calls==[]
        assert not an.allowed('P01','p1','a') and an.allowed('P02','p2','b')
        p.attributes[FLAG]='granted';an.on_attrs({FLAG:'granted'},p);assert a.calls==[True]
        task=asyncio.create_task(asyncio.sleep(60));an.jobs['P01']=task
        p.attributes[FLAG]='denied';an.on_attrs({FLAG:'denied'},p)
        await asyncio.gather(task,return_exceptions=True)
        assert task.cancelled() and a.calls==[True,False] and an.allowed('P02','p2','b')
        assert 'P01' not in an.next_due
        an.save();d=json.loads(an.out.read_text());assert not d['raw_frames_saved'] and not d['records']
    asyncio.run(run())


def test_mute_and_disconnect_cancel(tmp_path,monkeypatch):
    import livekit_analyzer as mod
    monkeypatch.setattr(mod,'ROOT',tmp_path)
    async def run():
        rtc=S(TrackSource=S(SOURCE_CAMERA='cam'),TrackKind=S(KIND_VIDEO='video'))
        a=Pub('a');p=S(identity='P01',sid='p1',attributes={FLAG:'granted'},track_publications={'a':a})
        room=S(remote_participants={'P01':p});an=Analyzer(rtc,room,'test',60,60);an.reconcile()
        task=asyncio.create_task(asyncio.sleep(60));an.jobs['P01']=task
        a.muted=True;an.on_mute(p,a);await asyncio.gather(task,return_exceptions=True)
        assert task.cancelled() and not an.allowed('P01','p1','a')
        task=asyncio.create_task(asyncio.sleep(60));an.jobs['P01']=task
        room.remote_participants.clear();an.on_leave(p);await asyncio.gather(task,return_exceptions=True)
        assert task.cancelled() and not an.next_due
    asyncio.run(run())


def test_live_review_isolation_and_persistence():
    from src.dashboard.live_records import summarize_room
    from src.dashboard.final_records import FEATURES
    def row(i,instance,value,epoch=0):
        return dict(clip_id=f'{instance}:{i}',participant_instance=instance,window_start_sec=i*60,capture_epoch=epoch,status='scored',risk_score=min(.99,value),behavior={f:value for f in FEATURES})
    a=[row(i,'P01-01',.10+.01*(i%4)) for i in range(10)]
    a += [row(10,'P01-01',.8),row(11,'P01-01',.8),row(12,'P01-01',.8,1),row(13,'P01-01',.8,1),row(14,'P01-01',.8,1)]
    b=[row(i,'P02-01',.9) for i in range(10,15)]
    c=[row(i,'P01-02',.9) for i in range(10,15)]
    doc=dict(room='demo',interval_seconds=60,records=a+b+c)
    refs={('demo','P01-01'):dict(ids=[r['clip_id'] for r in a[:10]],cutoff=540)}
    rows,q,s=summarize_room(doc,refs)
    assert q['capacity']==5 and s['P01-01']['reference_count']==10 and s['P02-01']['reference_count']==0 and s['P01-02']['reference_count']==0
    assert rows[11]['deviation_status']=='isolated_deviation' and rows[12]['deviation_status']=='isolated_deviation' and rows[14]['deviation_status']=='sustained_deviation'
    assert all(r['deviation_status']=='insufficient_data' for r in rows[15:])

def test_final_snapshot_retries_windows_sharing_error(tmp_path, monkeypatch):
    import livekit_analyzer as mod
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    analyzer = Analyzer(None, None, "fixture", 60, 60)
    analyzer.stop()
    original_replace = mod.os.replace
    calls = []
    def replace(src, dest):
        calls.append(dest)
        if len(calls) == 1:
            raise PermissionError("sharing violation")
        original_replace(src, dest)
    monkeypatch.setattr(mod.os, "replace", replace)
    analyzer.save()
    assert len(calls) == 2
    assert json.loads(analyzer.out.read_text())["active"] is False


def test_visual_measurements_break_at_missing_samples():
    from src.models.live_geometry_worker import visual_summary
    names = ["eyeBlinkLeft", "eyeBlinkRight"]
    eyes = [[0,0],[1,1],[0,0],[None,None],[1,1],[0,0]]
    poses = [[0,0,0],[3,4,0],None,[30,0,0],None,None]
    result = visual_summary(eyes,names,poses)
    assert result["sampled_blink_events"] == 1
    # Relative rotation for Ry(3) Rx(4), including the cross term.
    import math
    expected = 2 * math.degrees(math.acos(math.cos(math.radians(1.5))*math.cos(math.radians(2))))
    assert math.isclose(result["mean_head_angle_change_deg"], expected)
    assert result["yaw_deg"] == 30
    assert visual_summary([[None,None]],names,[None])["sampled_blink_events"] is None
