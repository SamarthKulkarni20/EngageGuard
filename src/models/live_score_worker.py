"""Reuse exact frozen score function; no fitting.

Supports default one-shot mode and persistent `--serve` mode (4-byte big-endian length framing).
"""
import json
import struct
import sys
import time
import numpy as np

from src.models.dense_runtime import configuration, load_predictor, score_sequence, CHECKPOINT_SHA, PROTOCOL
from src.dashboard.final_records import FEATURES

MAX_PACKET_BYTES = 8 * 1024 * 1024


def handle_request(data, cfg, model):
    if data.get("metrics"):
        from src.models.dense_worker import peak_rss_mib
        return {"cpu": time.process_time(), "peak": peak_rss_mib()}
    if data.get("verify_only"):
        return {"checkpoint_sha256": CHECKPOINT_SHA}
    if data["names"] != cfg["names"] or data["protocol"] != PROTOCOL:
        raise ValueError("Worker schema mismatch")
    row = score_sequence(model, np.asarray(data["sequence"], dtype=np.float32), cfg["names"])
    row["behavior"] = {k: v for k, v in row["behavior"].items() if k in FEATURES}
    row.update(
        processing_seconds=data["processing_seconds"],
        worker_peak_rss_mib=data["worker_peak_rss_mib"],
    )
    return row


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


def main():
    serve = "--serve" in sys.argv[1:]
    cfg = configuration()
    model = load_predictor()
    if serve:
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
            result = handle_request(json.loads(payload), cfg, model)
            encoded = json.dumps(result, allow_nan=False).encode("utf-8")
            out.write(struct.pack(">I", len(encoded)))
            out.write(encoded)
            out.flush()
    else:
        data = json.load(sys.stdin)
        print(json.dumps(handle_request(data, cfg, model), allow_nan=False))


if __name__ == "__main__":
    main()
