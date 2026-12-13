"""Geometry-only worker, launched by the local runtime. Never stores images."""
import json
import math
import sys
import time
import numpy as np
from src.models.dense_runtime import indices, sha, PROTOCOL


def coefficient_row(detector, mp, cv2, frame, names):
    r=detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
    if len(r.face_landmarks)!=1 or len(r.face_blendshapes)!=1: return None
    cats=sorted(r.face_blendshapes[0],key=lambda c:c.category_name)
    values=np.asarray([c.score for c in cats],np.float32)
    if [c.category_name for c in cats]!=names or not np.isfinite(values).all() or np.any((values<0)|(values>1)):
        raise ValueError('Unexpected Face Landmarker output')
    return values.tolist()


def video_windows(cap, cv2, detect, cfg):
    fps=cap.get(cv2.CAP_PROP_FPS); count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if not cap.isOpened() or not math.isfinite(fps) or fps<=0 or count<32: raise ValueError('Invalid source video metadata')
    if cfg['mode']=='clip': bounds=[(0,count)]
    else:
        bounds=[]
        for i in range(cfg['windows']):
            a=round(i*cfg['interval']*fps); b=round((i*cfg['interval']+10)*fps)
            if b>count: break
            bounds.append((a,b))
    if not bounds: raise ValueError('No complete 10-second observation window')
    cursor=0; exhausted=False
    for a,b in bounds:
        tick=time.perf_counter(); seq=[None]*32; missing=[]
        wanted={int(a+v):i for i,v in enumerate(indices(b-a))} if b-a>=32 else {}
        if not wanted: missing=list(range(32))
        else:
            for j in range(cursor,max(wanted)+1):
                if exhausted or not cap.grab():
                    exhausted=True; missing.extend(i for f,i in wanted.items() if f>=j); break
                cursor=j+1
                if j not in wanted: continue
                ok,frame=cap.retrieve(); slot=wanted[j]
                if not ok or frame is None: missing.append(slot); continue
                seq[slot]=detect(frame)
        yield {'window_start_sec':a/fps,'window_end_sec':b/fps,'sequence':[v if v is not None else [None]*52 for v in seq],
               'missing_decode_slots':sorted(set(missing)),'processing_seconds':time.perf_counter()-tick}


def camera_windows(cap, detect, cfg):
    if not cap.isOpened(): raise RuntimeError('Camera unavailable')
    # Read continuously, without retaining frames, to avoid stale buffered observations.
    start=time.monotonic(); i=0
    while i<cfg['windows']:
        a=i*cfg['interval']; b=a+10; seq=[None]*32; slot=0; missing=[]; compute=0.
        while True:
            ok,frame=cap.read(); elapsed=time.monotonic()-start
            if elapsed>=b: break
            if not ok or frame is None:
                time.sleep(.01); continue
            while slot<32 and elapsed>=a+(slot+1)*10/32: slot+=1
            if slot<32 and elapsed>=a+(slot+.5)*10/32:
                tick=time.perf_counter(); seq[slot]=detect(frame); compute+=time.perf_counter()-tick; slot+=1
        missing=[j for j,v in enumerate(seq) if v is None]
        yield {'window_start_sec':a,'window_end_sec':b,'sequence':[v if v is not None else [None]*52 for v in seq],
               'missing_or_unusable_camera_slots':missing,'processing_seconds':compute}
        i+=1


def peak_rss_mib():
    """Worker peak resident/working-set memory, not combined application RAM."""
    try:
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            class Counters(ctypes.Structure):
                _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
            c=Counters(); c.cb=ctypes.sizeof(c)
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.GetCurrentProcess.restype=wintypes.HANDLE
            psapi=ctypes.WinDLL('psapi',use_last_error=True)
            fn=psapi.GetProcessMemoryInfo
            fn.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]; fn.restype=wintypes.BOOL
            if fn(kernel.GetCurrentProcess(),ctypes.byref(c),c.cb): return c.PeakWorkingSetSize/2**20
            return None
        import resource
        val=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return val/(2**20 if sys.platform=='darwin' else 1024)
    except Exception:
        return None


def main():
    import cv2, mediapipe as mp
    cfg=json.load(sys.stdin)
    if mp.__version__!=cfg['mp_version'] or cv2.__version__!=cfg['cv_version'] or sha(cfg['model'])!=cfg['sha256'] or cfg['protocol']!=PROTOCOL:
        raise RuntimeError('Geometry environment or asset differs from training')
    cv2.setNumThreads(1); v=mp.tasks.vision
    opts=v.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=cfg['model']),running_mode=v.RunningMode.IMAGE,num_faces=2,output_face_blendshapes=True)
    with v.FaceLandmarker.create_from_options(opts) as detector:
        detect=lambda frame: coefficient_row(detector,mp,cv2,frame,cfg['names'])
        cap=cv2.VideoCapture(cfg['path']) if cfg['source']=='video' else cv2.VideoCapture(cfg['camera'],cv2.CAP_DSHOW)
        try:
            rows=list(video_windows(cap,cv2,detect,cfg) if cfg['source']=='video' else camera_windows(cap,detect,cfg))
        finally: cap.release()
    print(json.dumps({'names':cfg['names'],'protocol':PROTOCOL,'windows':rows,'peak_rss_mib':peak_rss_mib()},allow_nan=False))

if __name__=='__main__': main()
