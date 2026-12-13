"""One local engineering replay; no fitting, test labels, or uploads.
Temporary 50-second fixture: repeated training clip plus a blank interval.
Synthetic timeline is not a longitudinal student record.
"""
import argparse
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import tempfile
import numpy as np
from src.models import dense_runtime as rt
from src.dashboard.final_records import attach_review, FEATURES


def make_fixture(source, destination):
    import cv2
    cap = cv2.VideoCapture(str(source))
    try:
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if not cap.isOpened() or count < 100 or min(width, height) < 2:
            raise ValueError('Fixture source must have at least 100 frames')
    finally:
        cap.release()
    # 10 fps, 100 samples per 10-second fixture window. No source frames retained in memory beyond a single frame.
    want = set(np.floor((np.arange(100) + .5) * count / 100).astype(int).tolist())
    writer = cv2.VideoWriter(str(destination), cv2.VideoWriter_fourcc(*'MJPG'), 10.0, (width, height))
    if not writer.isOpened():
        writer.release()
        raise RuntimeError('Cannot create local temporary MJPG fixture')
    try:
        for w in range(5):
            if w == 2:
                blank = np.zeros((height,width,3), dtype=np.uint8)
                for _ in range(100): writer.write(blank)
                continue
            cap = cv2.VideoCapture(str(source))
            n = 0
            try:
                for i in range(max(want)+1):
                    if not cap.grab(): raise RuntimeError('Fixture source decode failed')
                    if i not in want: continue
                    ok, frame = cap.retrieve()
                    if not ok or frame is None or frame.shape[:2] != (height,width):
                        raise RuntimeError('Fixture source frame unavailable')
                    writer.write(frame); n += 1
                if n != 100: raise ValueError('Incomplete fixture window')
            finally: cap.release()
    finally: writer.release()
    check = cv2.VideoCapture(str(destination))
    try:
        if not check.isOpened() or int(check.get(cv2.CAP_PROP_FRAME_COUNT)) != 500 or not math.isclose(check.get(cv2.CAP_PROP_FPS),10.0):
            raise ValueError('Fixture verification failed')
    finally: check.release()


def verify_replay(out):
    rows, queue, baseline = attach_review(out['records'], student='engineering-fixture', session='replay-01')
    starts = [r['window_start_sec'] for r in rows]
    scored = [r for r in rows if r['risk_score'] is not None]
    expected_order = sorted(scored,key=lambda r:(-r['risk_score'],r['clip_id']))
    checks = {
        'five_scheduled_windows': starts == [0,10,20,30,40] and all(r['window_end_sec']==r['window_start_sec']+10 for r in rows),
        'four_face_windows_scored': len(rows)==5 and all(rows[i]['status']=='scored' for i in (0,1,3,4)),
        'blank_window_abstained': len(rows)==5 and rows[2]['valid_samples']==0 and rows[2]['risk_score'] is None and rows[2]['threshold_alert'] is None,
        'recovery_after_blank': len(rows)==5 and rows[3]['status']=='scored' and rows[4]['status']=='scored',
        'capacity_and_order': queue['capacity']==1 and len(queue['selected'])==1 and bool(expected_order) and queue['selected'][0]['clip_id']==expected_order[0]['clip_id'],
        'missing_window_reported': len(rows)==5 and rows[2]['clip_id'] in queue['unavailable_clip_ids'],
        'no_unapproved_baseline': all(v['status']=='insufficient_history' for v in baseline.values()),
        'json_export_serializable': bool(json.dumps(dict(records=rows,queue=queue,baseline=baseline),allow_nan=False)),
    }
    # Exercise the same CSV serialization route used by app_final, not the browser download action.
    import pandas as pd
    columns=['student_id','session_id','clip_id','window_start_sec','window_end_sec','valid_samples','risk_score','threshold_alert','review_rank','deviation_status']
    csv_text=pd.DataFrame(rows)[columns].to_csv(index=False)
    checks['csv_export_serializable']=len(list(csv.DictReader(csv_text.splitlines())))==len(rows)
    return rows, queue, checks


def verify_deviation():
    # Numeric fixtures only. No fabricated real history and no clinical/engagement interpretation.
    history=[dict(student_id='fixture',session_id='approved-reference',behavior={f:.10+i*.005 for f in FEATURES}) for i in range(10)]
    ordinary={f:.1225 for f in FEATURES}; changed={f:.85 for f in FEATURES}
    obs=[dict(risk_score=.2,behavior=b) for b in [ordinary,changed,changed,{},changed,changed,changed]]
    rows,_,_=attach_review(obs,student='fixture',session='synthetic-query',history=history)
    statuses=[r['deviation_status'] for r in rows]
    expected=['no_threshold_crossing','isolated_deviation','isolated_deviation','insufficient_data','isolated_deviation','isolated_deviation','sustained_deviation']
    return {'statuses':statuses,'expected':expected,'pass':statuses==expected,'scope':'synthetic numeric reference and query; verifies persistence/reset only'}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--make-fixture',nargs=2,metavar=('SOURCE','DESTINATION'))
    args=ap.parse_args()
    if args.make_fixture:
        make_fixture(*args.make_fixture); return
    rt.configuration(); rt.load_predictor()
    with (rt.DATA/'processed/daisee/train/manifest.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    selected=[r for r in rows if r['clip_id']=='1100011002.avi']
    if len(rows)!=5358 or len(selected)!=1: raise ValueError('Unexpected training manifest')
    source=Path(selected[0]['video_path']).resolve(strict=True)
    # Local temporary derived video only; removed when this scope exits, including ordinary Python exceptions.
    with tempfile.TemporaryDirectory(prefix='eg_replay_fixture_',dir=rt.DATA) as tmp:
        fixture=Path(tmp)/'replay.avi'
        print('Creating local temporary engineering fixture (4 repeated face windows, 1 blank window)',flush=True)
        subprocess.run([str(rt.geometry_python()),'-m','src.models.dense_system_benchmark','--make-fixture',str(source),str(fixture)],cwd=rt.PROJECT,check=True,timeout=120)
        out=rt.observe(source='video',path=fixture,mode='periodic',interval=10,windows=5)
        records, queue, checks=verify_replay(out)
    dev=verify_deviation()
    report={'scope':'engineered replay of one training clip repeated four times and a synthetic black interval; 10-second stride; not natural longitudinal or live validation',
            'source_clip_id':selected[0]['clip_id'],'checkpoint_sha256':out['checkpoint_sha256'],
            'records':[{k:r.get(k) for k in ('clip_id','window_start_sec','window_end_sec','valid_samples','risk_score','threshold_alert','review_rank','status','processing_seconds')} for r in records],
            'queue':queue,'wall_seconds':out['wall_seconds'],'worker_peak_rss_mib':out['worker_peak_rss_mib'],
            'checks':checks,'synthetic_deviation_check':dev,'pass':all(checks.values()) and dev['pass'],
            'temporary_fixture_removed':not fixture.exists(),'training_performed':False,'test_accessed':False,'uploaded':False}
    dest=rt.PROJECT/'outputs'/('dense_system_benchmark_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')
    dest.parent.mkdir(exist_ok=True); dest.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps(report,indent=2,allow_nan=False)); print('Saved:',dest)
    if not report['pass']: raise SystemExit(2)

if __name__=='__main__': main()
