"""One in-memory window. Binary RGBA input on stdin, numeric coefficients on stdout."""
import json
import sys
import time
import numpy as np
from src.models.dense_runtime import configuration, PROTOCOL
from src.models.dense_worker import coefficient_row, peak_rss_mib


def main():
    import cv2, mediapipe as mp
    cfg = configuration()
    if mp.__version__ != cfg['mp_version'] or cv2.__version__ != cfg['cv_version']:
        raise RuntimeError('Geometry environment differs from frozen pipeline')
    f = sys.stdin.buffer
    slots = json.loads(f.readline())
    if not isinstance(slots, list) or len(slots) != 32:
        raise ValueError('Expected 32 scheduled slots')
    seq = [[None]*52 for _ in range(32)]
    cv2.setNumThreads(1)
    v = mp.tasks.vision
    opts = v.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=cfg['model']),running_mode=v.RunningMode.IMAGE,num_faces=2,output_face_blendshapes=True)
    start = time.perf_counter()
    with v.FaceLandmarker.create_from_options(opts) as detector:
        for i, shape in enumerate(slots):
            if shape is None: continue
            w,h = shape
            if type(w) is not int or type(h) is not int or min(w,h)<1 or w*h>640*480:
                raise ValueError('Unexpected frame dimensions')
            raw=f.read(w*h*4)
            if len(raw)!=w*h*4: raise EOFError('Truncated frame')
            bgr=cv2.cvtColor(np.frombuffer(raw,np.uint8).reshape(h,w,4),cv2.COLOR_RGBA2BGR)
            values=coefficient_row(detector,mp,cv2,bgr,cfg['names'])
            if values is not None: seq[i]=values
            del raw,bgr
    if f.read(1): raise ValueError('Unexpected trailing frame bytes')
    print(json.dumps({'sequence':seq,'protocol':PROTOCOL,'names':cfg['names'],'processing_seconds':time.perf_counter()-start,'worker_peak_rss_mib':peak_rss_mib()},allow_nan=False))

if __name__=='__main__': main()
