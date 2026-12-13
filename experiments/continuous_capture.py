import os
import sys
import time
import json
import base64
import subprocess
from pathlib import Path
from datetime import datetime
import argparse

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ.setdefault(
    "HF_HOME", r"D:\EngageGuardData\pretrained"
)

import cv2
import torch
import numpy as np
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

from experiments.video_replay_benchmark import (
    get_model, MODEL_ID, REVISION
)

def capture_window(camera, duration=10, count=8):
    cap = cv2.VideoCapture(camera, cv2.CAP_DSHOW)
    frames = []

    try:
        if not cap.isOpened():
            return []

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        # Allow webcam exposure and focus to stabilise.
        warmup_end = time.monotonic() + 2.0

        while time.monotonic() < warmup_end:
            ok, _ = cap.read()
            if not ok:
                return []

        start = time.monotonic()
        spacing = duration / count

        while len(frames) < count:
            ok, frame = cap.read()
            elapsed = time.monotonic() - start

            if not ok or frame is None:
                return []

            target = (len(frames) + 0.5) * spacing

            if elapsed > target + spacing / 2:
                return []

            if elapsed >= target:
                frames.append(frame.copy())

        return frames

    finally:
        cap.release()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--windows", type=int, default=2)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--consent", action="store_true")
    args = parser.parse_args()

    if not args.consent:
        parser.error("Explicit local capture consent required.")

    if args.interval < 15 or args.windows < 1:
        parser.error("Invalid capture schedule.")

    torch.set_num_threads(args.threads)
    cv2.setNumThreads(1)

    clf = get_model()

    processor = AutoImageProcessor.from_pretrained(
        MODEL_ID,
        revision=REVISION,
        local_files_only=True,
        use_fast=False
    )

    model = AutoModel.from_pretrained(
        MODEL_ID,
        revision=REVISION,
        local_files_only=True,
        use_safetensors=True
    ).eval()

    geometry_python = Path(
        ".venv-geometry/Scripts/python.exe"
    ).resolve()

    worker = subprocess.Popen(
        [
            str(geometry_python), "-u",
            "-m", "experiments.video_replay_benchmark",
            "--worker"
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1
    )

    results = []

    try:
        if worker.stdout.readline().strip() != "READY":
            raise RuntimeError("Geometry worker failed.")

        print("SESSION STARTED", flush=True)
        origin = time.monotonic()

        for i in range(args.windows):
            due = origin + i * args.interval

            time.sleep(max(0, due - time.monotonic()))

            if time.monotonic() - due > 2:
                results.append({
                    "window": i + 1,
                    "status": "schedule_missed"
                })
                continue

            print(
                f"Window {i+1}: capturing...",
                flush=True
            )

            frames = capture_window(args.camera)

            if len(frames) != 8:
                results.append({
                    "window": i + 1,
                    "status": "insufficient_data"
                })
                print("Incomplete observation.")
                continue

            start = time.perf_counter()

            embeddings = []

            with torch.inference_mode():
                for j in range(0, 8, 4):
                    images = [
                        Image.fromarray(
                            cv2.cvtColor(f, cv2.COLOR_BGR2RGB)
                        )
                        for f in frames[j:j+4]
                    ]

                    inputs = processor(
                        images=images,
                        do_resize=True,
                        size={"height":224,"width":224},
                        do_center_crop=False,
                        return_tensors="pt"
                    )

                    embeddings.append(
                        model(**inputs)
                        .last_hidden_state[:,0,:]
                        .cpu().numpy()
                    )

            d = (
                np.concatenate(embeddings)
                .astype(np.float16)
                .astype(np.float32)
                .mean(axis=0)
            )

            blobs = []

            for frame in frames:
                ok, encoded = cv2.imencode(".png", frame)

                if not ok:
                    raise RuntimeError("Encoding failed.")

                blobs.append(
                    base64.b64encode(
                        encoded.tobytes()
                    ).decode("ascii")
                )

            worker.stdin.write(json.dumps(blobs) + "\n")
            worker.stdin.flush()

            response = json.loads(worker.stdout.readline())

            if "error" in response:
                raise RuntimeError(response["error"])

            coverage = float(response["coverage"])

            g = np.array([
                np.nan if v is None else v
                for v in response["features"]
            ], dtype=np.float32)

            usable = (
                coverage >= 0.75
                and d.shape == (384,)
                and g.shape == (24,)
                and np.isfinite(d).all()
                and np.isfinite(g).all()
            )

            if usable:
                prediction = clf.predict_proba(
                    np.r_[d, g][None, :]
                )

                if not np.isfinite(prediction).all():
                    raise RuntimeError("Invalid prediction.")

                del prediction

            record = {
                "window": i + 1,
                "status": (
                    "processed" if usable
                    else "insufficient_data"
                ),
                "frames": len(frames),
                "coverage": coverage,
                "inference_seconds": (
                    time.perf_counter() - start
                )
            }

            results.append(record)
            print(json.dumps(record), flush=True)

            del frames, blobs, embeddings

    except KeyboardInterrupt:
        print("Session stopped by user.")

    finally:
        worker.stdin.close()

        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait()

    report = {
        "scope": "consented local engineering test",
        "interval_seconds": args.interval,
        "window_seconds": 10,
        "requested_windows": args.windows,
        "processed_windows": sum(
            r["status"] == "processed"
            for r in results
        ),
        "observations": results,
        "raw_images_retained": False,
        "prediction_scores_retained": False
    }

    output = Path("experiments/results") / (
        "continuous_capture_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + ".json"
    )

    output.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print(json.dumps(report, indent=2))
    print("Saved:", output)

if __name__ == "__main__":
    main()
