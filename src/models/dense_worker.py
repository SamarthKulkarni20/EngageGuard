"""Geometry-only worker, launched by the local runtime. Never stores images."""
import json
import math
import sys
import time
import numpy as np
from src.models.visual_signals import head_rotation, visual_summary
from src.models.dense_runtime import indices, sha, PROTOCOL


def coefficient_row(detector, mp, cv2, frame, names):
    r=detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
    return detected_coefficients(r, names)


def detected_coefficients(r, names):
    if len(r.face_landmarks)!=1 or not len(r.face_landmarks[0]) or len(r.face_blendshapes)!=1: return None
    cats=sorted(r.face_blendshapes[0],key=lambda c:c.category_name)
    values=np.asarray([c.score for c in cats],np.float32)
    if [c.category_name for c in cats]!=names or not np.isfinite(values).all() or np.any((values<0)|(values>1)):
        raise ValueError('Unexpected Face Landmarker output')
    return values.tolist()


def video_windows(cap, cv2, detect, cfg, *, detect_model=None):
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
        inspected = 0
        wanted={int(a+v):i for i,v in enumerate(indices(b-a))} if b-a>=32 else {}
        # Independent behavioural grid, at most 100 slots per local window.
        # Long single-clip replays stay bounded. Never duplicate a decoded frame.
        size=min(100,b-a,max(1,round((b-a)*10/fps)))
        extra={a+int((i+.5)*(b-a)/size):i for i in range(size)}
        visual=[None]*size
        times=[None]*size
        if not wanted:
            missing=list(range(32))
        for j in range(cursor,max(wanted.keys() | extra.keys())+1):
            if exhausted or not cap.grab():
                exhausted=True
                missing.extend(i for f,i in wanted.items() if f>=j)
                break
            cursor=j+1
            if j >= a:
                inspected += 1
            if j not in wanted and j not in extra:
                continue
            ok,frame=cap.retrieve()
            if not ok or frame is None:
                if j in wanted:
                    missing.append(wanted[j])
                continue
            values=detect_model(frame) if j in wanted and detect_model else detect(frame)
            if j in wanted:
                seq[wanted[j]]=values
            if j in extra:
                visual[extra[j]]=values
                times[extra[j]]=(j-a)/fps
        yield {'window_start_sec':a/fps,'window_end_sec':b/fps,'sequence':[v if v is not None else [None]*52 for v in seq],
               '_visual':visual,'_times':times,
               'inspected_frames':inspected, 'invalid_frames':len(set(missing)),
               'missing_decode_slots':sorted(set(missing)),'processing_seconds':time.perf_counter()-tick}


def camera_windows(cap, detect, cfg, *, detect_model=None):
    if not cap.isOpened():
        raise RuntimeError('Camera unavailable')
    start=time.monotonic()
    for i in range(cfg['windows']):
        a=i*cfg['interval']
        seq=[None]*32
        visual=[None]*100
        times=[None]*100
        # Keep one real candidate per current model slot. The original
        # half-slot gate could miss every frame from a slow, phase-locked device.
        candidate = None
        inspected = failed = 0
        compute = 0.

        def commit(sample):
            nonlocal compute
            if sample is None:
                return
            slot, _, frame, extra = sample
            tick = time.perf_counter()
            seq[slot] = (detect_model or detect)(frame)
            if extra is not None:
                visual[extra] = seq[slot]
            compute += time.perf_counter()-tick

        while True:
            ok,frame=cap.read()
            elapsed=time.monotonic()-start-a
            if elapsed>=10:
                commit(candidate)
                break
            if not ok or frame is None:
                failed += int(elapsed >= 0)
                time.sleep(.01)
                continue
            if elapsed<0:
                continue
            inspected += 1
            slot = min(31, int(elapsed*32/10))
            if candidate is not None and slot != candidate[0]:
                commit(candidate)
                candidate = None
            index=min(99,int(elapsed*10))
            extra = index if times[index] is None else None
            if extra is not None:
                times[index] = elapsed
            distance = abs(elapsed - (slot+.5)*10/32)
            if candidate is None or distance < candidate[1]:
                # A displaced winner may still be needed for head movement.
                previous = candidate
                candidate = (slot, distance, frame, extra)
                if previous is None:
                    continue
                _, _, frame, extra = previous
            if extra is not None:
                tick = time.perf_counter()
                visual[extra] = detect(frame)
                compute += time.perf_counter()-tick
        missing=[j for j,v in enumerate(seq) if v is None]
        yield {'window_start_sec':a,'window_end_sec':a+10,'sequence':[v if v is not None else [None]*52 for v in seq],
               '_visual':visual,'_times':times,
               'inspected_frames':inspected, 'failed_reads':failed,
               'missing_or_unusable_camera_slots':missing,'processing_seconds':compute}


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
    opts=v.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=cfg['model']),running_mode=v.RunningMode.IMAGE,num_faces=2,output_face_blendshapes=True,output_facial_transformation_matrixes=True)
    with v.FaceLandmarker.create_from_options(opts) as detector:
        pose_for_row = {}
        face_counts = []
        def detect(frame, *, model=False):
            result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)))
            if model:
                face_counts.append(len(result.face_landmarks))
            values = detected_coefficients(result,cfg['names'])
            if values is not None:
                pose_for_row[id(values)] = head_rotation(result)
            return values
        def detect_model(frame):
            return detect(frame, model=True)

        cap=cv2.VideoCapture(cfg['path']) if cfg['source']=='video' else cv2.VideoCapture(cfg['camera'],cv2.CAP_DSHOW)
        try:
            observations = (video_windows(cap, cv2, detect, cfg, detect_model=detect_model)
                            if cfg['source']=='video' else camera_windows(cap, detect, cfg, detect_model=detect_model))
            rows = []
            for window in observations:
                sequence = window.pop('_visual')
                times = window.pop('_times')
                poses = [pose_for_row.get(id(row)) for row in sequence]
                duration = window['window_end_sec'] - window['window_start_sec']
                hz = len(sequence) / duration
                count = sum(t is not None for t in times)
                window.update(visual_summary(sequence, cfg['names'], poses, hz=hz, timestamps=times,
                                             track_eyes=False))
                window.update(behaviour_target_hz=round(hz, 3), behaviour_samples=count,
                              behaviour_effective_hz=round(count/duration, 3),
                              behaviour_coverage=round(count/len(sequence), 4),
                              behaviour_quality='full sampling' if count == len(sequence) else 'reduced')
                window.update(received_samples=len(face_counts), single_face_samples=face_counts.count(1),
                              geometry_samples=sum(row[0] is not None for row in window['sequence']),
                              no_face_samples=face_counts.count(0),
                              multiple_face_samples=sum(n > 1 for n in face_counts))
                face_counts.clear()
                pose_for_row.clear()
                rows.append(window)
        finally: cap.release()
    print(json.dumps({'names':cfg['names'],'protocol':PROTOCOL,'windows':rows,'peak_rss_mib':peak_rss_mib()},allow_nan=False))

if __name__=='__main__': main()
