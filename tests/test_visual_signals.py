"""Deterministic unit tests for eye blink, head pose, and visual summary geometry."""
import math
from types import SimpleNamespace as S

import numpy as np
import pytest

from src.models.dense_worker import detected_coefficients
from src.models.visual_signals import head_angles, visual_summary

NAMES = ["eyeBlinkLeft", "eyeBlinkRight"]


def _rx(rad):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=float)


def _ry(rad):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=float)


def _rz(rad):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=float)


def _pose_result(yaw=0.0, pitch=0.0, roll=0.0, faces=1):
    mat = np.eye(4, dtype=float)
    mat[:3, :3] = _rz(math.radians(roll)) @ _ry(math.radians(yaw)) @ _rx(math.radians(pitch))
    return S(face_landmarks=[[0]] * faces, facial_transformation_matrixes=[mat] if faces else [])


def test_blink_open_and_closed_only():
    open_seq = [[0.1, 0.1]] * 10
    assert visual_summary(open_seq, NAMES, [None] * 10)["sampled_blink_events"] == 0
    closed_seq = [[0.9, 0.9]] * 10
    assert visual_summary(closed_seq, NAMES, [None] * 10)["sampled_blink_events"] == 0


def test_blink_open_closed_open_and_hysteresis():
    seq = [[0.1, 0.1], [0.5, 0.5], [0.8, 0.75], [0.45, 0.55], [0.2, 0.2], [0.9, 0.9], [0.1, 0.1]]
    assert visual_summary(seq, NAMES, [None] * len(seq))["sampled_blink_events"] == 2


def test_blink_partial_and_incomplete_sequences():
    assert visual_summary([[0.1, 0.1], [0.8, 0.8]], NAMES, [None] * 2)["sampled_blink_events"] == 0
    assert visual_summary([[0.8, 0.8], [0.1, 0.1]], NAMES, [None] * 2)["sampled_blink_events"] == 0
    # Unilateral closure (one eye open) must not count as a bilateral blink.
    assert visual_summary([[0.1, 0.1], [0.9, 0.2], [0.1, 0.1]], NAMES, [None] * 3)["sampled_blink_events"] == 0
    # Mid-band dip without crossing > 0.65 must not count.
    assert visual_summary([[0.1, 0.1], [0.6, 0.6], [0.1, 0.1]], NAMES, [None] * 3)["sampled_blink_events"] == 0


def test_blink_missing_face_and_nan_break_sequence():
    seq_none = [[0.1, 0.1], [0.9, 0.9], [None, None], [0.1, 0.1]]
    assert visual_summary(seq_none, NAMES, [None] * 4)["sampled_blink_events"] == 0
    seq_nan = [[0.1, 0.1], [float("nan"), float("nan")], [0.9, 0.9], [0.1, 0.1]]
    assert visual_summary(seq_nan, NAMES, [None] * 4)["sampled_blink_events"] == 0
    assert visual_summary([[None, None]] * 3, NAMES, [None] * 3)["sampled_blink_events"] is None


def test_multiple_faces_rejected():
    res = _pose_result(15, 5, -3, faces=2)
    assert head_angles(res) is None
    assert detected_coefficients(S(face_landmarks=[[0], [0]], face_blendshapes=[[], []]), NAMES) is None


@pytest.mark.parametrize(
    "yaw,pitch,roll",
    [
        (0.0, 0.0, 0.0),
        (30.0, 0.0, 0.0),
        (-30.0, 0.0, 0.0),
        (0.0, 20.0, 0.0),
        (0.0, -20.0, 0.0),
        (0.0, 0.0, 15.0),
        (0.0, 0.0, -15.0),
        (25.0, -15.0, 10.0),
    ],
)
def test_head_angles_rotations(yaw, pitch, roll):
    out = head_angles(_pose_result(yaw, pitch, roll))
    assert out is not None
    assert np.allclose(out, [yaw, pitch, roll], atol=1e-9)


def test_head_angles_malformed_and_gimbal_lock():
    assert head_angles(S(face_landmarks=[[0]], facial_transformation_matrixes=[np.eye(2)])) is None
    nan_mat = np.eye(4)
    nan_mat[1, 1] = float("nan")
    assert head_angles(S(face_landmarks=[[0]], facial_transformation_matrixes=[nan_mat])) is None
    assert head_angles(S(face_landmarks=[[0]], facial_transformation_matrixes=[])) is None
    gimbal = head_angles(_pose_result(90.0, 20.0, 0.0))
    assert gimbal is not None and all(math.isfinite(v) for v in gimbal)


def test_pose_movement_stationary_missing_wraparound_and_noise():
    eyes = [[0.1, 0.1]] * 4
    stationary = visual_summary(eyes, NAMES, [[5.0, -2.0, 1.0]] * 4)
    assert stationary["mean_head_angle_change_deg"] == 0.0
    assert stationary["yaw_deg"] == 5.0

    # Non-adjacent valid poses produce None movement (no gap bridging).
    gapped = visual_summary(eyes, NAMES, [[0.0, 0.0, 0.0], None, [20.0, 0.0, 0.0], None])
    assert gapped["mean_head_angle_change_deg"] is None
    assert gapped["yaw_deg"] == 20.0

    # Wraparound 179 -> -179 is 2 degrees, not 358 degrees.
    wrapped = visual_summary([[0.1, 0.1]] * 2, NAMES, [[179.0, 0.0, 0.0], [-179.0, 0.0, 0.0]])
    assert math.isclose(wrapped["mean_head_angle_change_deg"], 2.0, abs_tol=1e-9)

    # Non-finite poses are ignored and never leak NaN.
    noisy_bad = visual_summary(eyes, NAMES, [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [float("nan"), 0.0, 0.0], [3.0, 0.0, 0.0]])
    assert math.isclose(noisy_bad["mean_head_angle_change_deg"], 1.0, abs_tol=1e-9)
    assert noisy_bad["yaw_deg"] == 3.0

    # Small measurement jitter produces finite positive movement.
    jitter = visual_summary(eyes, NAMES, [[0.0, 0.0, 0.0], [0.3, -0.4, 0.0], [0.0, 0.0, 0.0], [0.3, 0.4, 0.0]])
    expected = 2 * math.degrees(math.acos(math.cos(math.radians(.15))*math.cos(math.radians(.2))))
    assert math.isclose(jitter["mean_head_angle_change_deg"], expected, abs_tol=1e-9)


def test_visual_summary_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        visual_summary([[0.1, 0.1]], NAMES, [None, None])


def test_sampling_rate_misses_typical_brief_blink():
    """Demonstrates the documented 3.2 Hz (312.5 ms) Nyquist limitation on a 150 ms blink."""
    fps = 60
    # 10s clip at 60 fps = 600 frames; closed blink only from t=1.00s..1.15s (between slots 3@1.09375s? pick exact gap).
    # Slot 3 midpoint = 3.5*10/32 = 1.09375s, Slot 4 midpoint = 4.5*10/32 = 1.40625s -> 150ms blink centered at 1.25s.
    blink_frames = [
        [0.9, 0.9] if 1.175 <= i / fps <= 1.325 else [0.1, 0.1]
        for i in range(600)
    ]
    sample_idx = [int((k + 0.5) * 600 / 32) for k in range(32)]
    sampled = [blink_frames[i] for i in sample_idx]
    assert visual_summary(sampled, NAMES, [None] * 32)["sampled_blink_events"] == 0
