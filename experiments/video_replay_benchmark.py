"""Offline engineering benchmark, not engagement validation or a live meeting connector.
Uses previously authorised local TRAIN clips; retains aggregate timings only.
References: Oquab et al. (2024) DINOv2; Kartynnik et al. (2019) face geometry;
Soukupova and Cech (2016) eye aperture. No new learning or test access.
"""
import argparse, base64, csv, hashlib, json, math, os, random, subprocess, sys, time
from pathlib import Path
from datetime import datetime, timezone
import numpy as np

ROOT = Path(r'D:\EngageGuardData\processed\daisee')
LOCK = Path('experiments/results/locked_fusion_evaluation_v1/protocol.json')
MODEL = Path('experiments/results/fusion_nested_20261209_042035_105670/selected_model.joblib')
MODEL_ID = 'facebook/dinov2-small'
REVISION = 'ed25f3a31f01632728cabb09d1542f84ab7b0056'


def sample_indices(fps, start, duration=10, count=8):
    if not math.isfinite(fps) or fps <= 0 or start < 0 or duration <= 0 or count < 1:
        raise ValueError('Invalid sampling parameters')
    ix = [int((start+(i+.5)*duration/count)*fps) for i in range(count)]
    if len(set(ix)) != count:
        raise ValueError('Insufficient source frame rate')
    return ix


def windows(path, interval=60, duration=10, limit=1):
    """Nominal constant-FPS file replay. Each observation retains only 8 frames."""
    import cv2
    if not (0 < duration <= interval) or limit < 1:
        raise ValueError('Invalid observation schedule')
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError('Unable to open video')
        fps = cap.get(cv2.CAP_PROP_FPS)
        index = -1
        for w in range(limit):
            targets = sample_indices(fps,w*interval,duration)
            frames = []
            for target in targets:
                while index < target:
                    if not cap.grab():
                        return  # incomplete window never scored
                    index += 1
                ok, frame = cap.retrieve()
                if not ok or frame is None or frame.size == 0:
                    return
                frames.append(frame)
            yield w*interval, frames
    finally:
        cap.release()


def worker():
    import cv2, mediapipe as mp
    from experiments.geometry_experiments import geom, summarize
    if mp.__version__ != '0.10.21':
        raise RuntimeError('Unexpected MediaPipe version')
    cv2.setNumThreads(1)
    with mp.solutions.face_mesh.FaceMesh(static_image_mode=True,max_num_faces=2,
            refine_landmarks=False,min_detection_confidence=.5) as mesh:
        print('READY',flush=True)
        for line in sys.stdin:
            try:
                items=json.loads(line); measurements=[]
                for item in items:
                    im=cv2.imdecode(np.frombuffer(base64.b64decode(item),dtype=np.uint8),cv2.IMREAD_COLOR)
                    if im is None: raise ValueError('Invalid frame')
                    h,w=im.shape[:2]
                    result=mesh.process(cv2.cvtColor(im,cv2.COLOR_BGR2RGB))
                    if not result.multi_face_landmarks or len(result.multi_face_landmarks)!=1:
                        measurements.append(None); continue
                    p=np.array([(l.x,l.y) for l in result.multi_face_landmarks[0].landmark])
                    measurements.append(geom(p,w,h))
                x,coverage=summarize(measurements)
                print(json.dumps(dict(features=[float(v) if np.isfinite(v) else None for v in x],coverage=coverage)),flush=True)
            except Exception as exc:
                print(json.dumps({'error':type(exc).__name__+': '+str(exc)}),flush=True)


def get_model():
    import joblib, sklearn
    if sklearn.__version__!='1.5.2': raise RuntimeError('Expected scikit-learn 1.5.2')
    # Check the frozen checkpoint only; do not revisit test manifests or predictions.
    protocol=json.loads(LOCK.read_text(encoding='utf-8'))
    expected=[v for k,v in protocol['files'].items() if Path(k).resolve()==MODEL.resolve()]
    with MODEL.open('rb') as f: actual=hashlib.file_digest(f,'sha256').hexdigest()
    if expected!=[actual]: raise RuntimeError('Frozen classifier hash mismatch')
    model=joblib.load(MODEL) # locally created trusted checkpoint only
    if list(model.classes_)!=[0,1] or model.n_features_in_!=408:
        raise RuntimeError('Unexpected classifier interface')
    return model


def main():
    p=argparse.ArgumentParser(); p.add_argument('--worker',action='store_true'); p.add_argument('--clips',type=int,default=16)
    p.add_argument('--threads',type=int,default=4); p.add_argument('--geometry-python',type=Path,default=Path('.venv-geometry/Scripts/python.exe'))
    a=p.parse_args()
    if a.worker: worker(); return
    if not 1<=a.clips<=100: p.error('--clips must be between 1 and 100')
    os.environ['HF_HUB_OFFLINE']='1'; os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
    os.environ.setdefault('HF_HOME',r'D:\EngageGuardData\pretrained')
    import cv2, torch
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModel
    from threadpoolctl import threadpool_limits
    torch.set_num_threads(a.threads); cv2.setNumThreads(1)
    with (ROOT/'train'/'manifest.csv').open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    if len(rows)!=5358: raise ValueError('Unexpected training manifest size')
    sample=random.Random(42).sample(rows,a.clips)
    clf=get_model()
    processor=AutoImageProcessor.from_pretrained(MODEL_ID,revision=REVISION,local_files_only=True,use_fast=False)
    model=AutoModel.from_pretrained(MODEL_ID,revision=REVISION,local_files_only=True,use_safetensors=True).eval()
    if model.config.hidden_size!=384: raise RuntimeError('Unexpected embedding dimension')
    proc=subprocess.Popen([str(a.geometry_python.resolve()),'-u','-m','experiments.video_replay_benchmark','--worker'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
    timings=[]; skipped=0; warmup=False
    try:
        if proc.stdout.readline().strip()!='READY': raise RuntimeError('Geometry worker did not start')
        for i,r in enumerate(sample,1):
            start=time.perf_counter()
            window=next(windows(Path(r['video_path'])),None)
            if window is None:
                skipped+=1; print(f'Clip {i}/{a.clips}: incomplete or undecodable window',flush=True); continue
            _,frames=window; decoded=time.perf_counter()
            # Same resize/normalization as DINO cache. Raw decoded frames rather than JPEGs;
            # this engineering benchmark does not claim exact cache prediction parity.
            embeddings=[]
            with torch.inference_mode():
                for j in range(0,len(frames),4):
                    images=[Image.fromarray(cv2.cvtColor(x,cv2.COLOR_BGR2RGB)) for x in frames[j:j+4]]
                    inp=processor(images=images,do_resize=True,size={'height':224,'width':224},do_center_crop=False,return_tensors='pt')
                    embeddings.append(model(**inp).last_hidden_state[:,0,:].cpu().numpy())
            d=np.concatenate(embeddings).astype(np.float16).astype(np.float32).mean(axis=0); dino_done=time.perf_counter()
            blobs=[]
            for frame in frames:
                ok,b=cv2.imencode('.png',frame)
                if not ok: raise RuntimeError('Frame serialization failed')
                blobs.append(base64.b64encode(b.tobytes()).decode('ascii'))
            proc.stdin.write(json.dumps(blobs)+'\n'); proc.stdin.flush()
            result=json.loads(proc.stdout.readline())
            if 'error' in result: raise RuntimeError(result['error'])
            g=np.array([np.nan if x is None else x for x in result['features']],dtype=np.float32)
            geom_done=time.perf_counter(); coverage=float(result['coverage']); usable=False
            if d.shape!=(384,) or g.shape!=(24,) or not np.isfinite(d).all(): raise RuntimeError('Invalid feature shape/value')
            # Engineering quality gate, not validated engagement uncertainty estimation.
            if coverage>=.75 and np.isfinite(g).all():
                with threadpool_limits(limits=a.threads): score=float(clf.predict_proba(np.r_[d,g][None,:])[0,0])
                if not math.isfinite(score) or not 0<=score<=1: raise RuntimeError('Invalid classifier output')
                usable=True
            end=time.perf_counter()
            rec=dict(decode_seconds=decoded-start,dino_seconds=dino_done-decoded,geometry_ipc_seconds=geom_done-dino_done,total_seconds=end-start,coverage=coverage,scorable=usable)
            print(f'Clip {i}/{a.clips}: '+json.dumps(rec),flush=True)
            # First observation is retained as warmup; summary separates it.
            timings.append(rec)
    finally:
        if proc.stdin: proc.stdin.close()
        try: proc.wait(timeout=10)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait()
    if not timings: raise RuntimeError('No complete windows')
    steady=timings[1:] or timings
    summary=dict(scope='offline local training-video engineering benchmark; no accuracy claims',requested=a.clips,complete=len(timings),skipped=skipped,scorable=sum(x['scorable'] for x in timings),window_seconds=10,frames_per_window=8,schedule_interval_seconds=60,first_window_seconds=timings[0]['total_seconds'],steady_count=len(steady),median_seconds=float(np.median([x['total_seconds'] for x in steady])),p95_seconds=float(np.percentile([x['total_seconds'] for x in steady],95)),mean_geometry_coverage=float(np.mean([x['coverage'] for x in timings])),retained='aggregate technical timings only; no frames, IDs or individual model scores',model_revision=REVISION)
    out=Path('experiments/results')/('video_replay_'+datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json'); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(summary,indent=2),encoding='utf-8'); print(json.dumps(summary,indent=2)); print('Saved:',out)

if __name__=='__main__': main()
