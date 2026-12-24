import numpy as np
import pytest
from src.models import dense_runtime as r
from src.models.dense_worker import video_windows
from src.dashboard.final_records import attach_review, FEATURES

class FakeModel:
    def predict_proba(self,x):
        assert x.shape==(1,156)
        return np.array([[.3,.7]])


def test_indices():
    assert len(set(r.indices(300)))==32
    assert np.array_equal(r.indices(32),np.arange(32))
    with pytest.raises(ValueError): r.indices(31)


def test_summary_missing_gap():
    x=np.zeros((32,52),np.float32); x[1]=np.nan; x[2:]=1
    a,n=r.summarize(x)
    assert n==31 and np.allclose(a[:52],30/31)
    assert np.all(a[104:]==0)  # do not bridge a missing time slot
    x[0,0]=np.nan
    with pytest.raises(ValueError): r.summarize(x)


def test_score_and_abstain():
    x=np.ones((32,52),np.float32)*.1
    names=[str(i) for i in range(52)]
    out=r.score_sequence(FakeModel(),x,names)
    assert out['threshold_alert'] is True and out['risk_score']==.3
    x[:9]=np.nan
    out=r.score_sequence(FakeModel(),x,names)
    assert out['risk_score'] is None and out['threshold_alert'] is None and out['behavior']=={}


def test_queue_and_persistence():
    history=[dict(student_id='s',session_id='old',behavior={f:i*.01 for f in FEATURES}) for i in range(10)]
    observations=[dict(risk_score=.1*i,behavior={f:.9 for f in FEATURES}) for i in range(5)]
    rows,queue,_=attach_review(observations,student='s',session='new',history=history)
    assert rows[0]['deviation_status']=='isolated_deviation'
    assert rows[2]['deviation_status']=='sustained_deviation'
    assert queue['capacity']==1 and rows[-1]['review_rank']==1
    with pytest.raises(ValueError): attach_review(observations,student='other',session='new',history=history)
    with pytest.raises(ValueError): attach_review(observations,student='s',session='old',history=history)


def test_missing_resets_streak():
    h=[dict(student_id='s',session_id='old',behavior={f:i*.01 for f in FEATURES}) for i in range(10)]
    obs=[dict(risk_score=None,behavior=b) for b in [{f:.9 for f in FEATURES}]*2+[{}]+[{f:.9 for f in FEATURES}]*2]
    rows,q,_=attach_review(obs,student='s',session='new',history=h)
    assert all(x['deviation_status']!='sustained_deviation' for x in rows)
    assert q['selected_count']==0 and len(q['unavailable_clip_ids'])==5

class CV:
    CAP_PROP_FPS=1; CAP_PROP_FRAME_COUNT=2
class Cap:
    def __init__(self,count=1000,stop=1000): self.count=count; self.stop=stop; self.i=-1
    def get(self,p): return 10 if p==1 else self.count
    def isOpened(self): return True
    def grab(self): self.i+=1; return self.i<self.stop
    def retrieve(self): return True,self.i


def test_replay_periodic():
    cfg=dict(mode='periodic',windows=3,interval=60)
    rows=list(video_windows(Cap(),CV,lambda i:[i/1000]*52,cfg))
    assert len(rows)==2 and rows[1]['window_start_sec']==60
    assert np.isclose(rows[1]['sequence'][0][0],.601)
    assert rows[1]['missing_decode_slots']==[]


def test_replay_failure_preserves_slots():
    cfg=dict(mode='periodic',windows=3,interval=60)
    rows=list(video_windows(Cap(stop=50),CV,lambda i:[.1]*52,cfg))
    assert len(rows)==2 and rows[0]['missing_decode_slots']==list(range(16,32))
    assert rows[1]['missing_decode_slots']==list(range(32))


def test_replay_shares_detections_and_bounds_long_clip():
    for size in (100, 1000):
        calls=[]
        def detect(i):
            calls.append(i)
            return [i/size]*52
        window, = video_windows(Cap(count=size),CV,detect,dict(mode="clip"))
        assert len(window["sequence"])==32 and len(window["_times"])==100
        assert len(calls)==len(set(calls))<=132
        assert all(row[0]==int((i+.5)*size/32)/size for i,row in enumerate(window["sequence"]))


def test_camera_incremental_grid_reuses_frames(monkeypatch):
    import src.models.dense_worker as dense
    from types import SimpleNamespace
    ticks=iter([0]+[i/20 for i in range(201)])
    monkeypatch.setattr(dense,"time",SimpleNamespace(monotonic=lambda:next(ticks),perf_counter=lambda:0))
    camera=SimpleNamespace(read=lambda:(True,object()),isOpened=lambda:True)
    calls=[]
    def detect(frame):
        calls.append(frame)
        return [0.0]*52
    row,=dense.camera_windows(camera,detect,dict(interval=10,windows=1))
    assert len(row["sequence"])==32 and all(row["_visual"])
    assert len(calls)==len(set(calls))<=132
