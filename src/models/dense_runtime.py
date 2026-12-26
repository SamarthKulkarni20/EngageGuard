"""Frozen local predictor. No training, calibration, uploads or research-cache writes."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('ENGAGEGUARD_DATA_ROOT', r'D:\EngageGuardData'))
RUN = PROJECT / 'experiments/results/dense_behavioral_full_20261209_130603_175567'
CHECKPOINT_SHA = '7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a'
THRESHOLD = 0.8375002814657821
PROTOCOL = 'uniform-midpoints-32-native-resolution-image-mode-2faces-v1'
MIN_VALID = 24
N = 32


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def indices(count):
    if count < N:
        raise ValueError('At least 32 distinct source frames required')
    return np.floor((np.arange(N) + .5) * count / N).astype(np.int64)


def summarize(seq):
    """Exact Phase 19/24 summary, including adjacent *original* slots."""
    a = np.asarray(seq, dtype=np.float32)
    if a.shape != (32, 52) or np.isinf(a).any():
        raise ValueError('Expected 32 x 52 finite-or-NaN sequence')
    valid = np.isfinite(a).all(1)
    if np.any(np.isfinite(a).any(1) != valid) or np.any((a[valid] < 0) | (a[valid] > 1)):
        raise ValueError('Invalid coefficient rows')
    z = a[valid]
    out = np.full(156, np.nan, np.float32)
    if len(z): out[:52] = z.mean(0)
    if len(z) >= 2: out[52:104] = z.std(0)
    pairs = valid[1:] & valid[:-1]
    if pairs.any(): out[104:] = np.abs(np.diff(a, axis=0)[pairs]).mean(0)
    return out, int(valid.sum())


def configuration():
    marker = json.loads((DATA/'cache/blendshapes_dense32_full_train_v1/complete.json').read_text(encoding='utf-8-sig'))
    report = json.loads((RUN/'evaluation.json').read_text(encoding='utf-8-sig'))
    model = DATA/'pretrained/face_landmarker_v1.task'
    if (report['selected'] != 'dense_behavior' or report['candidate_input'] != 'blendshapes'
        or not math.isclose(report['candidate_engaged_threshold'], THRESHOLD, rel_tol=0, abs_tol=1e-12)
        or marker['signature'] != report['cache_signature']):
        raise ValueError('Frozen model metadata mismatch')
    names = marker['names']
    digest, mpver, cvver, protocol = marker['signature'].split(':')
    if len(names)!=52 or sorted(set(names))!=names or protocol!=PROTOCOL or mpver!='0.10.21' or sha(model)!=digest:
        raise ValueError('Frozen feature extractor mismatch')
    return {'model': str(model), 'sha256': digest, 'names': names, 'mp_version': mpver, 'cv_version': cvver, 'protocol': protocol}


def load_predictor():
    import joblib, sklearn
    if sklearn.__version__ != '1.5.2': raise RuntimeError('Use original .venv (scikit-learn 1.5.2)')
    p = RUN/'candidate.joblib'
    if sha(p) != CHECKPOINT_SHA: raise ValueError('Frozen checkpoint checksum mismatch')
    model = joblib.load(p) # trusted exact hash only
    if model.n_features_in_ != 156 or not np.array_equal(model.classes_, [0,1]):
        raise ValueError('Unexpected frozen classifier schema')
    return model


def score_sequence(model, seq, names):
    x, valid = summarize(seq)
    result = {'valid_samples': valid, 'coverage': valid/N, 'risk_score': None,
              'threshold_alert': None, 'status': 'insufficient_observation', 'behavior': {}}
    if valid < MIN_VALID: return result
    p = float(model.predict_proba(x[None,:])[0,0])
    if not math.isfinite(p) or not 0 <= p <= 1: raise ValueError('Invalid model score')
    result.update(risk_score=p, threshold_alert=bool(1-p < THRESHOLD), status='scored',
                  behavior={name: float(x[i]) for i,name in enumerate(names) if np.isfinite(x[i])})
    return result


def geometry_python():
    return Path(os.environ.get('ENGAGEGUARD_GEOMETRY_PYTHON', str(PROJECT/'.venv-geometry/Scripts/python.exe')))


def observe(*, source='video', path=None, mode='periodic', interval=60, windows=5, camera=0):
    """Call geometry environment once per batch, return only numeric records."""
    if source not in ('video','camera') or mode not in ('clip','periodic'):
        raise ValueError('Unknown observation mode')
    if not isinstance(windows,int) or not 1<=windows<=30 or not isinstance(interval,int) or not 10<=interval<=300:
        raise ValueError('Require 1–30 windows and 10–300 second interval')
    if source=='video':
        path=Path(path).expanduser().resolve(strict=True)
        if not path.is_file(): raise ValueError('Select a local video file')
    elif mode!='periodic': raise ValueError('Camera supports periodic mode only')
    config=configuration(); model=load_predictor(); exe=geometry_python()
    if not exe.is_file(): raise FileNotFoundError(exe)
    payload=dict(config,source=source,path=str(path) if path else None, mode=mode,interval=interval,windows=windows,camera=int(camera))
    tick=time.perf_counter()
    worker_env = {k: v for k, v in os.environ.items() if not k.startswith(('LIVEKIT_', 'NGROK_', 'TUNNEL_TOKEN'))}
    worker_env.update(OMP_NUM_THREADS='4', MKL_NUM_THREADS='4')
    worker=subprocess.run([str(exe),'-m','src.models.dense_worker'],cwd=PROJECT,input=json.dumps(payload),
                          text=True,capture_output=True,timeout=max(120,windows*interval+120),check=False,
                          env=worker_env)
    if worker.returncode: raise RuntimeError('Geometry worker failed: '+worker.stderr[-2000:])
    raw=json.loads(worker.stdout)
    if raw['names']!=config['names'] or raw['protocol']!=PROTOCOL: raise ValueError('Worker schema mismatch')
    rows=[]
    for r in raw['windows']:
        seq=np.asarray(r['sequence'],dtype=np.float32)
        score=score_sequence(model,seq,config['names'])
        if score['status']=='insufficient_observation':
            lost=len(r.get('missing_decode_slots', []))
            score['reason']=f"Only {score['valid_samples']} usable single-face samples (24 required)."
            if lost: score['reason']+=f" {lost} scheduled samples could not be decoded."
        rows.append({k:v for k,v in r.items() if k!='sequence'} | score)
    return {'records':rows,'wall_seconds':time.perf_counter()-tick,'checkpoint_sha256':CHECKPOINT_SHA,
            'threshold_engaged':THRESHOLD,'score_is_calibrated':False,'source':source,'mode':mode,
            'protocol':PROTOCOL,'worker_peak_rss_mib':raw.get('peak_rss_mib')}
