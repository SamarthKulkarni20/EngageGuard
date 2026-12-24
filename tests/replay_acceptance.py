"""Controlled blank-video run through the real decoder, geometry worker and model."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import numpy as np
from src.models.dense_runtime import configuration, load_predictor, observe, score_sequence, summarize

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
        print("Real replay completed with",row["valid_samples"],"valid facial samples and a null score.")
