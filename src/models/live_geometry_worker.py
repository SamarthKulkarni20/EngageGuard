"""One in-memory window. Binary RGBA input on stdin, numeric coefficients on stdout.

Supports default one-shot mode and persistent `--serve` mode (4-byte big-endian length framing).
"""
import io
import json
import struct
import sys
import time
import numpy as np

from src.models.visual_signals import head_rotation, visual_summary
from src.models.dense_runtime import configuration, PROTOCOL
from src.models.dense_worker import detected_coefficients, peak_rss_mib

MAX_PIXELS = 640 * 480
MAX_PACKET_BYTES = 40 * 1024 * 1024


def detect_frame(detector, cv2, mp, cfg, stream, shape):
    w, h = shape
    if type(w) is not int or type(h) is not int or min(w, h) < 1 or w * h > MAX_PIXELS:
        raise ValueError("Unexpected frame dimensions")
    raw = stream.read(w * h * 4)
    if len(raw) != w * h * 4:
        raise EOFError("Truncated frame")
    rgb = cv2.cvtColor(np.frombuffer(raw, np.uint8).reshape(h, w, 4), cv2.COLOR_RGBA2RGB)
    result = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    values = detected_coefficients(result, cfg["names"])
    return dict(values=values, faces=len(result.face_landmarks),
                pose=head_rotation(result) if values is not None else None)


def process_packet(detector, cv2, mp, cfg, stream):
    slots = json.loads(stream.readline())
    start = time.perf_counter()
    if isinstance(slots, dict) and set(slots) == {"frame"}:
        result = detect_frame(detector, cv2, mp, cfg, stream, slots["frame"])
        if stream.read(1):
            raise ValueError("Unexpected trailing frame bytes")
        # Poll Windows working-set counters periodically, not on every frame.
        if start - cfg.get("_last_rss", -1.) >= 1.:
            cfg.update(_last_rss=start, _peak=peak_rss_mib())
        return dict(result, names=cfg["names"], protocol=PROTOCOL,
                    processing_seconds=time.perf_counter()-start, worker_peak_rss_mib=cfg.get("_peak"))
    if not isinstance(slots, list) or len(slots) != 32:
        raise ValueError("Expected 32 scheduled slots")
    seq = [[None] * 52 for _ in range(32)]
    poses = [None] * 32
    no_face = multiple_faces = 0
    for i, shape in enumerate(slots):
        if shape is None:
            continue
        result = detect_frame(detector, cv2, mp, cfg, stream, shape)
        no_face += int(result["faces"] == 0)
        multiple_faces += int(result["faces"] > 1)
        poses[i] = result["pose"]
        if result["values"] is not None:
            seq[i] = result["values"]
    if stream.read(1):
        raise ValueError("Unexpected trailing frame bytes")
    return {
        "visual": dict(
            visual_summary(seq, cfg["names"], poses, track_eyes=False),
            single_face_samples=sum(slot is not None for slot in slots)-no_face-multiple_faces,
            geometry_samples=sum(row[0] is not None for row in seq),
            no_face_samples=no_face,
            multiple_face_samples=multiple_faces,
        ),
        "sequence": seq,
        "protocol": PROTOCOL,
        "names": cfg["names"],
        "processing_seconds": time.perf_counter() - start,
        "worker_peak_rss_mib": peak_rss_mib(),
    }


def _read_exact(stream, n):
    chunks = []
    remaining = n
    while remaining > 0:
        part = stream.read(remaining)
        if not part:
            return None
        chunks.append(part)
        remaining -= len(part)
    return b"".join(chunks)


def _serve(detector, cv2, mp, cfg):
    inp = sys.stdin.buffer
    out = sys.stdout.buffer
    while True:
        hdr = _read_exact(inp, 4)
        if hdr is None:
            break
        (length,) = struct.unpack(">I", hdr)
        if length == 0:
            break
        if length > MAX_PACKET_BYTES:
            raise ValueError("Packet exceeds safety limit")
        payload = _read_exact(inp, length)
        if payload is None:
            break
        if payload == b'{"metrics":true}':
            result = {"cpu": time.process_time(), "peak": peak_rss_mib()}
        else:
            result = process_packet(detector, cv2, mp, cfg, io.BytesIO(payload))
        del payload
        encoded = json.dumps(result, allow_nan=False).encode("utf-8")
        out.write(struct.pack(">I", len(encoded)))
        out.write(encoded)
        out.flush()


def main():
    import cv2
    import mediapipe as mp

    serve = "--serve" in sys.argv[1:]
    cfg = configuration()
    if mp.__version__ != cfg["mp_version"] or cv2.__version__ != cfg["cv_version"]:
        raise RuntimeError("Geometry environment differs from frozen pipeline")
    cv2.setNumThreads(1)
    v = mp.tasks.vision
    opts = v.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=cfg["model"]),
        running_mode=v.RunningMode.IMAGE,
        num_faces=2,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
    )
    with v.FaceLandmarker.create_from_options(opts) as detector:
        if serve:
            _serve(detector, cv2, mp, cfg)
        else:
            result = process_packet(detector, cv2, mp, cfg, sys.stdin.buffer)
            print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
