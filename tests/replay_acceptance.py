"""Controlled blank-video run through the real decoder, geometry worker and model."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import numpy as np
from src.models.dense_runtime import DATA, configuration, load_predictor, observe, score_sequence, summarize

def check_camera(path):
    """Replace only the capture source and clock. Do not open a physical device."""
    script = """
import sys, time, cv2
from types import SimpleNamespace
from unittest.mock import patch
from src.models import dense_worker as worker
cap = cv2.VideoCapture(sys.argv[1])
count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
assert cap.isOpened() and count >= 32
clock = SimpleNamespace(monotonic=lambda: cap.get(cv2.CAP_PROP_POS_FRAMES)*10/count,
                        perf_counter=time.perf_counter, sleep=time.sleep)
with patch.object(cv2,'VideoCapture',return_value=cap) as open_camera, patch.object(worker,'time',clock):
    worker.main()
    open_camera.assert_called_once_with(0,cv2.CAP_DSHOW)
assert not cap.isOpened()
"""
    cfg=dict(configuration(),source="camera",camera=0,windows=1,interval=15,mode="periodic")
    result=subprocess.run([ROOT/".venv-geometry/Scripts/python.exe","-c",script,path],
                          input=json.dumps(cfg),text=True,capture_output=True,timeout=65,check=True,cwd=ROOT)
    window,=json.loads(result.stdout)["windows"]
    row=score_sequence(load_predictor(),window["sequence"],cfg["names"])
    assert window["received_samples"]==row["valid_samples"]==32 and row["risk_score"] is not None
    assert window["head_motion_pairs"]>0 and window["sampled_blink_events"] is None
    print("Simulated webcam scored 32/32, head pairs",window["head_motion_pairs"],"capture released.")


if __name__=="__main__":
    # Exercise the scored branch with generated coefficients, independent of face detection.
    sequence = np.linspace(.01, .51, 32 * 52, dtype=np.float32).reshape(32, 52)
    model = load_predictor()
    row = score_sequence(model, sequence, configuration()["names"])
    features, count = summarize(sequence)
    expected = float(model.predict_proba(features.reshape(1, -1))[0, 0])
    assert row["status"] == "scored" and row["valid_samples"] == count == 32
    assert row["risk_score"] == expected
    print("Generated coefficient sequence matched the frozen predictor.")
    if "--fixture" in sys.argv:
        train = DATA/"daisee/DAiSEE/DataSet/Train"
        path = sorted(sorted(train.iterdir())[0].rglob("*.avi"))[0]
        good, = observe(source="video", path=path, mode="clip", windows=1)["records"]
        assert good["received_samples"] == good["single_face_samples"] == good["geometry_samples"] == 32
        assert good["valid_samples"] == 32 and good["risk_score"] is not None
        assert good["head_motion_pairs"] > 0 and good["sampled_blink_events"] is None
        print("Authorised replay scored 32/32, head pairs",good["head_motion_pairs"])
        check_camera(path)
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/"generated.avi"
        generate = """import cv2, numpy as np, sys
w=cv2.VideoWriter(sys.argv[1],cv2.VideoWriter_fourcc(*'MJPG'),15,(320,240))
assert w.isOpened()
for i in range(150):w.write(np.full((240,320,3),100+i%40,dtype=np.uint8))
w.release()
"""
        subprocess.run([ROOT/".venv-geometry/Scripts/python.exe","-c",generate,path],check=True,timeout=30)
        batch=observe(source="video",path=path,mode="clip",windows=1,interval=10)
        row,=batch["records"]
        assert row["risk_score"] is None and row["status"]=="insufficient_observation"
        assert all(row[key] is None for key in ("sampled_blink_events","yaw_deg","mean_head_angle_change_deg"))
        assert "24 required" in row["reason"]
        assert row['no_face_samples'] == 32 and row['multiple_face_samples'] == 0
        assert "aperture" not in row
        print("Real replay completed with",row["valid_samples"],"valid facial samples and a null score.")
