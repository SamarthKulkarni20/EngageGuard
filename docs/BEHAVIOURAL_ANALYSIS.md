# Behavioural analysis

25 December 2026 · Consenting adult demonstration

## What a window measures

The observer subscribes only to the permitted student camera. It waits for a subscribed track and allows up to ten seconds for startup. The first valid upright RGBA frame starts the ten-second clock. A blackout during capture does not extend the observation. Permission withdrawal, participant replacement, camera loss and shutdown invalidate in-flight results. Locally authorised video and experimental webcam batches use the separate geometry environment.

Student cameras request one 640 × 360 layer at 15 frames/s. The observer requests the high layer from supported simulcast sources and preloads the geometry worker with a data-free metrics request. Network and device limits can reduce actual resolution and cadence. Granting permission leaves camera activation under student control.

Two clocks select samples from the same window.

| Use | Selection | Result |
| --- | --- | --- |
| Frozen engagement inference | Nearest received frame to each of 32 live slot midpoints. Empty slots stay empty. Local files retain the original 32 uniform midpoint indices. | 32 × 52 blendshape values with missing rows explicitly marked |
| Live visual measurements | Nearest candidate in each of 100 slots, targeting 10 Hz. Actual time comes from monotonic frame arrival. | Last pose and mean adjacent angular displacement |
| Local video replay | Up to 100 distinct behavioural slots, limited by source frames, duration and nominal frame rate. The file clock uses frame index divided by FPS. | A long single clip has a lower effective rate. Periodic ten-second observations are preferable. |
| Experimental local webcam | First available frame in each 100 ms slot. Each model slot uses its nearest actual midpoint candidate. | Arrival times reflect actual camera reads. |

For a live frame shared by both grids, one MediaPipe detection supplies both outputs. Image-mode processing retains the same two-face detector and 52-name schema. A detection with zero or multiple faces cannot contribute coefficients. The Windows worker returns numbers over an anonymous pipe. The analyzer releases RGBA candidates after selection and processing. A shared ceiling of 16 pending frame jobs bounds work across participants. At 12 pending jobs the analyzer sheds extra behavioural work first. It keeps model candidates, waits for a slot when necessary and records missing behavioural measurements. The four-window score queue receives numeric data on the live path. The legacy 32-frame batch protocol remains available for parity testing.

The model computes 52 means, 52 standard deviations and 52 mean absolute differences across adjacent original valid slots. A checksum-verified scikit-learn predictor returns the class-0 probability as an uncalibrated score. The review condition is `1 − score < 0.8375002814657821`. Fewer than **24 valid single-face samples out of 32** produces a null score and null threshold flag. Independently valid visual measurements can remain. Guard activity and the faster visual summaries do not enter the model. A separate top-20% review queue and optional fixed personal reference use the existing dashboard rules.

## Physical observation audit

The [final release report](FINAL_RELEASE_REPORT.md) covers the later five-window run. The measurements below document the earlier issue that prompted the sampling change.

The initial seven-window phone check on 25 December contained seven permitted attempts, one prediction and six abstentions. The following aggregate counts omit identities and media.

| Stage | Evidence |
| --- | --- |
| Frame arrivals inspected by the observer | 331 across the seven attempts. These are decoded SDK arrivals, not a count of frames produced at the phone. |
| Selected model slots | 5, 1, 23, 27, 2, 0, 0 in acquisition order. The total was **58/224**. Multiple arrivals in one slot can supply at most one winner. |
| Rejections | No reported invalid or oversized candidates, rotation corrections or overload drops. Older counters did not check every discarded non-winner. |
| Single face, geometry and usable input | All 58 selected samples yielded valid feature rows. Zero reported no-face, multi-face or geometry failures on the five nonempty windows. Each valid row requires both single-face and coefficient success. |
| Completed prediction | **1/7**. The 27-slot window scored. Five nonempty windows were processed, and two attempts saw no frame during the entire ten-second startup budget. |

A window with 137 inspected frames covered only 23 distinct slots. The high arrival count cannot fill missing intervals. The active feed reported 360 × 640 and 180 × 320 portrait sizes. The preceding meeting also had a different failure mode. One camera-unavailable record was followed by 32 filled slots at 320 × 180 with 12 no-face results and 20 usable samples. Earlier 360 × 640 input varied from 1 to 32 usable samples with full slot coverage.

The dominant issue in the newest meeting was **delivery across time**. Raw video, sender frame counts, exposure, focus distance and network traces were unavailable. Reflections, focus, positioning and network conditions cannot be diagnosed from the older counters. Glasses may affect geometry even when a face is detected. Detection success does not measure feature accuracy.

## Corrective changes and measurements

Student capture now requests 15 frames/s at the existing size. LiveKit and device adaptation can change the actual rate. A subscribed camera delivering no frame for the entire startup budget gets one observer-side subscription refresh after recording the miss. The next subscription still needs current consent. A lost track no longer leaves a stale subscription request. The failed window stays failed. Acquisition never extends an active window or assigns a frame to another slot.

New records distinguish `inspected_frames`, rejected frames, occupied slots (`received_samples`), single-face detections, successful coefficient extractions (`geometry_samples`), finite model rows (`valid_samples`) and scores. The longest live interarrival or trailing gap excludes startup, which is measured separately. File inspection counts successful frame grabs within the window. Only requested frames are decoded, and missing model decode slots are reported separately. The webcam reports failed reads separately. Old records are not backfilled.

Run `tests/observation_quality.py` with the geometry environment. One authorised 300-frame training clip supplied the following sensitivity check. Every comparison used 32 distinct scheduled inputs and the installed two-face IMAGE detector. Glare was a synthetic highlight over the eye regions. Blur, exposure changes and cropping were synthetic too. No labelled glasses or reflection fixture was available.

| Input | Unmodified processing, usable / 32 | Luminance CLAHE, usable / 32 |
| --- | ---: | ---: |
| Landscape, portrait crop, corrected 90° rotation, half resolution | 32 each | 32 each |
| Dim, overexposed, simulated eye glare | 32 each | 32 each |
| Defocus blur | 30 | 32 |
| Face cropped out | 0 | 0 |

Under simulated uniform arrivals, 20 and 15 frames/s each gave 32 single faces, 32 usable rows and 32 poses. Nominal source pixel work for ten seconds fell from 46.08 to 34.56 megapixels, a 25% reduction. This calculation does not estimate network bitrate or physical reliability. Contrast enhancement improved only the blurred example and changed no scoring eligibility. Production keeps native pixels and the existing detector configuration. No lowering of face confidence or eye-specific recovery was justified.

For a synthetic webcam delivering a single early read in each slot, the old midpoint gate selected 0/32 and the corrected nearest-in-slot sampler selected 32/32. With only 23 or 24 real reads, it selected exactly 23 or 24. This is a deterministic timing test, not a repeat of the physical meeting. The authorised file replay scored with 32/32 and 99 valid movement pairs. Streamed and batch feature rows matched exactly with score delta 0.0. A blank AVI produced no score or head movement.

## Eye measurements

Standalone blink counting and eye aperture extraction are disabled in production for live meetings, file analysis and webcams. The original eye coefficients remain in the frozen inputs. Optional offline tests can still call the research comparison code. Its unlabelled evidence did not justify a displayed counter. New independent eye fields are null, and prior values remain in historical exports. Studio hides eye-specific statistics and retains camera-relative head movement.

## Engagement charts

The denominator is completed permitted participant windows, including insufficient observations. A later withdrawal does not erase previous permitted windows. Excluded or cancelled attempts do not count. Session event logs report cancellations separately where available. Reconnects use distinct series. The chart uses the exact threshold comparison above. Risk scores are uncalibrated. Slice percentages describe the share of observations, never the percentage of time engaged. The score line breaks at unavailable observations, known missed intervals and capture epoch changes. Participant coverage means scored windows divided by completed windows. Head Δ is the mean of available per-window movement means.

## Head movement

The geometry worker validates the finite 3 × 3 rotation block of each single-face pose, including approximate orthogonality and positive determinant. Singular, reflected, malformed or materially scaled blocks are rejected. A small singular-value projection removes floating-point drift. For adjacent valid rotations the relative rotation is `Q = R_previousᵀ R_current`. The principal angle is computed in degrees with

```text
atan2(norm([Q32 − Q23, Q13 − Q31, Q21 − Q12]), trace(Q) − 1)
```

The indices above are one-based. Both arguments include the same factor of two. This gives an angle in [0°, 180°] without subtracting Euler coordinates. A 179° to −179° change about one axis measures 2°. Crossing the Euler singularity by 0.2° also measures 0.2° in the synthetic test. Missing or invalid rotations and orientation changes break adjacency. A single valid pose supports display but contributes no displacement. Zero pairs gives a null mean.

The final valid display angles follow `Rz(roll) Ry(yaw) Rx(pitch)`. At gimbal lock the display chooses zero roll. The other angles are not uniquely identifiable there. `mean_head_angle_change_deg` averages principal angles over `head_motion_pairs`. This measures displacement per pair. It changes with sampling rate, jitter and camera movement. Comparing a historical 3.2 Hz value directly with a new 10 Hz value can be misleading.

## Reproduction and references

Run `tests/visual_fixture_acceptance.py` in the geometry environment. It compares streamed samples after a 90° buffer rotation and correction with native offline detections and the batch worker, then checks both sides of the scoring boundary. See [verification and CPU measurements](FINAL_SYSTEM_VERIFICATION.md) and [limitations](KNOWN_LIMITATIONS.md).

- [Google AI Edge Face Landmarker for Python](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker/python) describes the landmarks, optional blendshapes, transformation matrices and running modes.
- [Soukupová and Čech, Real-Time Eye Blink Detection using Facial Landmarks, CVWW 2016](https://sdrv.si/files/2019/03/CVWW2016_Booklet.pdf#page=16) motivates the EAR comparison. This remains an offline research comparison only.
- [SciPy Rotation.magnitude](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.transform.Rotation.magnitude.html) documents the principal rotation angle and range. The live worker uses the NumPy matrix calculation above.
