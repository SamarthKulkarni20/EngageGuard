"""Read-only DAiSEE training fixture. Compare independent grids, EAR and frozen scoring."""
import asyncio
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace as S

import cv2
import mediapipe as mp
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from livekit_analyzer import PersistentWorker, pack_slots, normalize_frame
from src.models.dense_runtime import DATA, configuration, indices
from src.models.dense_worker import detected_coefficients
from src.models.live_sampling import SamplingWindow
from src.models.visual_signals import eye_ratios, head_rotation, visual_summary


async def run():
    cfg = configuration()
    cv2.setNumThreads(1)
    train = DATA / "daisee/DAiSEE/DataSet/Train"
    path = sorted(sorted(train.iterdir())[0].rglob("*.avi"))[0]
    vision = mp.tasks.vision
    opts = vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=cfg["model"]),
        running_mode=vision.RunningMode.IMAGE, num_faces=2,
        output_face_blendshapes=True, output_facial_transformation_matrixes=True)
    worker = PersistentWorker(".venv-geometry", "src.models.live_geometry_worker")
    scorer = PersistentWorker(".venv", "src.models.live_score_worker")
    owner = S(geometry_worker=worker, pending_frames=set(), peak_pending_frames=0)
    window = SamplingWindow(owner, lambda: True, 10.)
    async def score(data):
        return await scorer.call(json.dumps(data, allow_nan=False).encode())

    cap = cv2.VideoCapture(str(path))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    model = set(indices(n))
    samples = set(np.floor((np.arange(100)+.5)*n/100).astype(int))
    selected, coefficients, pairs, eye_rows, ratios = [], [], [], [], []
    try:
        with vision.FaceLandmarker.create_from_options(opts) as detect:
            for i in range(n):
                ok, frame = cap.read()
                assert ok
                h, w = frame.shape[:2]
                if i in samples or i in model:
                    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
                    r = detect.detect(image)
                    values = detected_coefficients(r,cfg["names"])
                    if i in samples and values:
                        ears = eye_ratios(r.face_landmarks[0],w,h)
                        if ears:
                            blinks = [values[cfg["names"].index("eyeBlink"+side)] for side in ("Left","Right")]
                            pairs.append([np.mean(ears), np.mean(blinks)])
                            eye_rows.append(values)
                            ratios.append(ears)
                    if i in model:
                        assert head_rotation(r) is not None
                        selected.append((w,h,cv2.cvtColor(frame,cv2.COLOR_BGR2RGBA).tobytes()))
                        coefficients.append(values)
                # Positive epsilon resolves exact ties in the same direction as floor(midpoint).
                t = (i+.5-1e-6)*10/n
                await window.flush(t)
                if window.tasks:
                    await asyncio.gather(*window.tasks)
                targets = window.targets(t)
                if targets:
                    rotated = np.ascontiguousarray(np.rot90(cv2.cvtColor(frame,cv2.COLOR_BGR2RGBA)))
                    upright, _ = normalize_frame(h,w,rotated.tobytes(),rotation=1)
                    window.accept(t,1,upright,targets)
        live = await window.finish()
        reference = await worker.call(pack_slots(selected))
        np.testing.assert_array_equal(live["sequence"],coefficients)
        np.testing.assert_array_equal(live["sequence"],reference["sequence"])
        a, b = await score(live), await score(reference)
        assert a["risk_score"] == b["risk_score"] and a["valid_samples"] == 32
        visual=live["visual"]
        assert visual["head_motion_pairs"] > 0
        assert len(eye_rows) == visual["behaviour_samples"] == 100
        assert visual["sampled_blink_events"] is None and visual["eye_valid_samples"] is None
        assert reference["visual"]["sampled_blink_events"] is None
        assert visual["single_face_samples"] == visual["geometry_samples"] == 32
        # Retain the former detector only for offline comparisons.
        research = visual_summary(eye_rows, cfg["names"], [None]*100, apertures=ratios,
                                  timestamps=[i/10 for i in range(100)], hz=10)
        assert research["aperture_confirmed_events"] >= 1
        assert "aperture" not in visual and "aperture" not in a
        print("Model parity 32/32, score delta", abs(a["risk_score"]-b["risk_score"]),
              "upright samples", visual["behaviour_samples"], "motion pairs", visual["head_motion_pairs"],
              "production eye processing off")
        corr=np.corrcoef(np.array(pairs).T)[0,1]
        assert math.isfinite(corr)
        print("Unlabelled EAR and blink coefficient means, paired samples",len(pairs),
              "Pearson r", round(float(corr),4))
        for valid in (24,23):
            blank=(w,h,bytes(w*h*4))
            geom=await worker.call(pack_slots(selected[:valid]+[blank]*(32-valid)))
            row=await score(geom)
            assert row["valid_samples"] == valid and (row["risk_score"] is None)==(valid<24)
            print(valid,"usable samples",row["status"])
    finally:
        cap.release()
        window.discard()
        await asyncio.gather(worker.close(),scorer.close())


if __name__=="__main__":
    asyncio.run(asyncio.wait_for(run(),120))
