"""Bounded, offline sensitivity check on the authorised training fixture. No media saved."""
from pathlib import Path
import sys

import cv2
import mediapipe as mp
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from livekit_analyzer import normalize_frame
from src.models.dense_runtime import configuration, DATA, indices
from src.models.dense_worker import detected_coefficients
from src.models.visual_signals import head_rotation


def main():
    cfg = configuration()
    train = DATA / "daisee/DAiSEE/DataSet/Train"
    cap = cv2.VideoCapture(str(sorted(sorted(train.iterdir())[0].rglob("*.avi"))[0]))
    frames = []
    try:
        for _ in range(300):
            ok, bgr = cap.read()
            assert ok
            frames.append(cv2.resize(bgr, (640, 360), interpolation=cv2.INTER_AREA))
    finally:
        cap.release()
    cv2.setNumThreads(1)
    v = mp.tasks.vision
    opts = v.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=cfg["model"]),
        running_mode=v.RunningMode.IMAGE, num_faces=2, output_face_blendshapes=True,
        output_facial_transformation_matrixes=True)
    with v.FaceLandmarker.create_from_options(opts) as detector:
        def examine(batch):
            hits = usable = poses = 0
            for frame in batch:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
                hits += len(result.face_landmarks) == 1
                usable += detected_coefficients(result,cfg["names"]) is not None
                poses += head_rotation(result) is not None
            return hits, usable, poses

        for hz in (20, 15):
            # Resample distinct source frames, then choose the nearest frame to each
            # in-slot midpoint under uniform arrival, with the first frame at t=0.
            batch = [frames[int(i*30/hz)] for i in range(hz*10)]
            winners = [min((j for j in range(len(batch)) if int(j*32/len(batch))==k),
                           key=lambda j: abs(j/hz-(k+.5)*10/32)) for k in range(32)]
            assert len(set(winners)) == 32
            print("fps, raw input megapixels, (single, usable, pose)",hz,
                  len(batch)*640*360/1e6, examine([batch[i] for i in winners]))
        base = [frames[j] for j in indices(len(frames))]
        portrait = [cv2.resize(f[:,219:421], (360,640)) for f in base]
        upright = []
        for f in base:
            rotated = cv2.rotate(cv2.cvtColor(f, cv2.COLOR_BGR2RGBA), cv2.ROTATE_90_COUNTERCLOCKWISE)
            norm,_ = normalize_frame(360,640,rotated.tobytes(),rotation=1)
            assert np.array_equal(np.frombuffer(norm[2],np.uint8).reshape(360,640,4)[:,:,:3], f[:,:,::-1])
            upright.append(cv2.cvtColor(np.frombuffer(norm[2],np.uint8).reshape(360,640,4),cv2.COLOR_RGBA2BGR))
        # Synthetic perturbations only. The highlight uses the first face's eye locations.
        face = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
            data=cv2.cvtColor(base[0],cv2.COLOR_BGR2RGB))).face_landmarks[0]
        sheen = np.zeros_like(base[0])
        for index in (159,386):
            x,y = int(face[index].x*640),int(face[index].y*360)
            cv2.ellipse(sheen,(x,y),(19,6),-20,0,360,(245,245,245),-1)
        cases = {
            'landscape': base, 'portrait crop': portrait, 'upright restored': upright,
            'half size': [cv2.resize(f,(320,180),interpolation=cv2.INTER_AREA) for f in base],
            'dim': [cv2.convertScaleAbs(f,alpha=.16) for f in base],
            'overexposure': [cv2.convertScaleAbs(f,alpha=1.75,beta=60) for f in base],
            'eye glare': [cv2.add(f,sheen) for f in base],
            'defocus': [cv2.GaussianBlur(f,(31,31),8) for f in base],
            'off centre crop': [f[:,:275].copy() for f in base],
        }
        clahe = cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8))
        def equalize(f):
            lab = cv2.cvtColor(f,cv2.COLOR_BGR2LAB)
            lab[:,:,0] = clahe.apply(lab[:,:,0])
            return cv2.cvtColor(lab,cv2.COLOR_LAB2BGR)
        for name, batch in cases.items():
            before = examine(batch)
            after = examine([equalize(f) for f in batch])
            print(name, before, "CLAHE", after, flush=True)


if __name__ == '__main__':
    main()
