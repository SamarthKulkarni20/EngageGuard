"""Derived measurements only. No images or landmark coordinates in summaries."""
from collections import deque
import math
from statistics import median
import numpy as np


def head_rotation(result):
    """Validate the 3x3 rotation block. Remove harmless floating point drift."""
    faces = getattr(result, "face_landmarks", None)
    matrices = getattr(result, "facial_transformation_matrixes", None)
    if not faces or len(faces) != 1 or not len(faces[0]) or matrices is None or len(matrices) != 1:
        return None
    try:
        m = np.asarray(matrices[0], dtype=float)
    except (TypeError, ValueError):
        return None
    if m.shape not in ((3, 3), (4, 4)) or not np.isfinite(m).all():
        return None
    r = m[:3, :3]
    if np.max(np.abs(r)) > 1.01 or not np.allclose(r.T @ r, np.eye(3), atol=.01) or np.linalg.det(r) <= 0:
        return None
    u, _, vt = np.linalg.svd(r)
    return (u @ vt).tolist()


def angles(r):
    """Display only. ZYX convention, choosing zero roll at gimbal lock."""
    r = np.asarray(r, dtype=float)
    c = math.hypot(r[0, 0], r[1, 0])
    yaw = math.atan2(-r[2, 0], c)
    if c < 1e-7:
        pitch, roll = math.atan2(-r[1, 2], r[1, 1]), 0.
    else:
        pitch = math.atan2(r[2, 1], r[2, 2])
        roll = math.atan2(r[1, 0], r[0, 0])
    return np.degrees([yaw, pitch, roll]).tolist()


def head_angles(result):
    rotation = head_rotation(result)
    return angles(rotation) if rotation is not None else None


def _pose(pose):
    if pose is None:
        return None
    a = np.asarray(pose, dtype=float)
    if not np.isfinite(a).all():
        return None
    if a.shape == (3, 3):
        if np.max(np.abs(a)) > 1.01 or not np.allclose(a.T @ a, np.eye(3), atol=1e-5) or np.linalg.det(a) <= 0:
            return None
        return a, angles(a)
    if a.shape != (3,):
        return None
    # Compatibility with callers supplying legacy display angles.
    y, p, r = np.radians(a)
    cy, cp, cr = np.cos([y, p, r])
    sy, sp, sr = np.sin([y, p, r])
    return (np.array([[cr*cy, cr*sy*sp-sr*cp, cr*sy*cp+sr*sp],
                      [sr*cy, sr*sy*sp+cr*cp, sr*sy*cp-cr*sp],
                      [-sy, cy*sp, cy*cp]]), a.tolist())


def displacement(a, b):
    """Principal angle of the relative rotation, stable near zero and 180 degrees."""
    r = a.T @ b
    sine = math.hypot(r[2, 1]-r[1, 2], r[0, 2]-r[2, 0], r[1, 0]-r[0, 1])
    return math.degrees(math.atan2(sine, np.trace(r)-1))


def eye_ratios(points, width, height):
    """Pixel-corrected eye aspect ratios (EAR), retained only within a window."""
    if points is None or len(points) <= 387 or min(width, height) <= 0:
        return None
    ratios = []
    for indices in ((33, 160, 158, 133, 153, 144), (362, 385, 387, 263, 373, 380)):
        eye = np.array([(points[i].x, points[i].y) for i in indices]) * [width, height]
        if not np.isfinite(eye).all():
            return None
        span = np.linalg.norm(eye[0]-eye[3])
        if span <= 1e-6:
            return None
        ratios.append(float((np.linalg.norm(eye[1]-eye[5])+np.linalg.norm(eye[2]-eye[4]))/(2*span)))
    return ratios


def _bilateral_drop(ratios, history):
    """Confirm a borderline coefficient with a simultaneous halving in both eye apertures."""
    return (ratios is not None and len(history) >= 3 and
            all(current <= .5 * median(baseline)
                for current, baseline in zip(ratios, zip(*history))))


def visual_summary(sequence, names, poses, *, timestamps=None, orientations=None, apertures=None, hz=3.2, track_eyes=True):
    """Use adjacent valid samples only. A gap, bad time or camera turn breaks continuity."""
    n = len(sequence)
    if any(len(data) != n for data in (poses, timestamps, orientations, apertures) if data is not None):
        raise ValueError("Sequence and pose lengths must match")
    if not math.isfinite(hz) or hz <= 0:
        raise ValueError("Invalid sample rate")
    if track_eyes:
        left, right = [names.index(name) for name in ("eyeBlinkLeft", "eyeBlinkRight")]
    timed = timestamps is not None
    if not timed:
        timestamps = [i/hz for i in range(n)]
    phase = last_time = last_pose = last_orientation = None
    display = [None]*3
    blinks = valid = run = longest = 0
    open_eyes = deque(maxlen=10)
    assisted = 0
    duration = 0.
    changes = []
    for i, (row, pose, stamp) in enumerate(zip(sequence, poses, timestamps)):
        orientation = orientations[i] if orientations is not None else 0
        if stamp is None or not math.isfinite(stamp) or (last_time is not None and stamp <= last_time):
            phase = last_time = last_pose = None
            run = 0
            continue
        if last_time is None or stamp-last_time > 1.75/hz or orientation != last_orientation:
            phase = last_pose = None
            run = 0
        if track_eyes:
            if not run:
                open_eyes.clear()
            ratios = apertures[i] if apertures is not None and timed else None
            if ratios is not None and (len(ratios) != 2 or
                    not all(isinstance(x, (int, float, np.floating)) and not isinstance(x, bool)
                            and 0 < x < 1 for x in ratios)):
                ratios = None
            if ratios is None:
                open_eyes.clear()
                if phase == "confirmed":
                    phase = None
            eyes = (row[left], row[right]) if row is not None and len(row) > max(left, right) else (None, None)
            if all(isinstance(x, (float, int, np.floating)) and not isinstance(x, bool) and 0 <= x <= 1 for x in eyes):
                if run:
                    duration += stamp-last_time
                valid += 1
                run += 1
                longest = max(longest, run)
                if max(eyes) < .30:
                    # The secondary path also needs both eyelids to reopen.
                    if phase == "confirmed" and all(
                            x >= .75 * median(b) for x, b in zip(ratios, zip(*open_eyes))):
                        assisted += 1
                        blinks += 1
                    elif phase == "closed":
                        blinks += 1
                    phase = "open"
                    if ratios is not None:
                        open_eyes.append(ratios)
                elif min(eyes) > .65 and phase in ("open", "confirmed"):
                    phase = "closed"
                elif (phase == "open" and min(eyes) > .30 and max(eyes) > .65
                      and _bilateral_drop(ratios, open_eyes)):
                    phase = "confirmed"
            else:
                phase = None
                run = 0
        current = _pose(pose)
        if current is not None:
            rotation, display = current
            if last_pose is not None:
                changes.append(displacement(last_pose, rotation))
            last_pose = rotation
        else:
            last_pose = None
        last_time, last_orientation = stamp, orientation
    measured = track_eyes and longest >= (3 if timed else 2)
    return dict(sampled_blink_events=blinks if measured else None,
                aperture_confirmed_events=assisted if measured and apertures is not None else None,
                eye_valid_samples=valid if track_eyes else None,
                eye_valid_seconds=round(duration, 4) if track_eyes else None,
                eye_coverage=round(valid/n, 4) if track_eyes and n else None,
                head_motion_pairs=len(changes),
                mean_head_angle_change_deg=float(np.mean(changes)) if changes else None,
                yaw_deg=display[0], pitch_deg=display[1], roll_deg=display[2])
