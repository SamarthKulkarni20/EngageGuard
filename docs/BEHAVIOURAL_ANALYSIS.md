# Behavioural analysis

20 December 2026 · Consenting adult demonstration

## What a window measures

The observer subscribes only to the permitted student camera. It waits for a subscribed track and allows up to ten seconds for startup. The first valid upright RGBA frame starts the ten-second clock. A blackout during capture does not extend the observation. Permission withdrawal, participant replacement, camera loss and shutdown invalidate in-flight results. Locally authorised video and experimental webcam batches use the separate geometry environment.

Two clocks select samples from the same window.

| Use | Selection | Result |
| --- | --- | --- |
| Frozen engagement inference | Nearest received frame to each of 32 live slot midpoints. Empty slots stay empty. Local files retain the original 32 uniform midpoint indices. | 32 × 52 blendshape values with missing rows explicitly marked |
| Live visual measurements | Nearest candidate in each of 100 slots, targeting 10 Hz. Actual time comes from monotonic frame arrival. | Sampled bilateral closure sequences, eye coverage, last pose and mean adjacent angular displacement |
| Local video replay | Up to 100 distinct behavioural slots, limited by source frames, duration and nominal frame rate. The file clock uses frame index divided by FPS. | A long single clip has a lower effective rate. Periodic ten-second observations are preferable. |
| Experimental local webcam | First available frame in each 100 ms slot. The original model still uses its own midpoint gate. | Arrival times reflect actual camera reads. |

For a live frame shared by both grids, one MediaPipe detection supplies both outputs. Image-mode processing retains the same two-face detector and 52-name schema. A detection with zero or multiple faces cannot contribute coefficients. The Windows worker returns numbers over an anonymous pipe. The analyzer releases RGBA candidates after selection and processing. A shared ceiling of 16 pending frame jobs bounds work across participants. At 12 pending jobs the analyzer sheds extra behavioural work first. It keeps model candidates, waits for a slot when necessary and records missing behavioural measurements. The four-window score queue receives numeric data on the live path. The legacy 32-frame batch protocol remains available for parity testing.

The model computes 52 means, 52 standard deviations and 52 mean absolute differences across adjacent original valid slots. A checksum-verified scikit-learn predictor returns the class-0 probability as an uncalibrated score. The review condition is `1 − score < 0.8375002814657821`. Fewer than **24 valid single-face samples out of 32** produces a null score and null threshold flag. Independently valid visual measurements can remain. Guard activity and the faster visual summaries do not enter the model. A separate top-20% review queue and optional fixed personal reference use the existing dashboard rules.

## Eyes

The original bilateral blink-coefficient thresholds are retained. A sample with both coefficients below 0.30 arms the detector. Both must exceed 0.65 to enter the closed state. The next bilateral open sample completes one event. Intermediate values leave the state unchanged. Holding a closure across several samples can produce at most one completed event. A unilateral closure alone cannot trigger it. A blink spanning a window boundary is deliberately incomplete.

The timed path resets on a missing slot, invalid or out-of-range eye value, non-increasing or invalid timestamp, camera orientation change or a separation over 1.75 nominal periods. At 10 Hz the last guard is 175 ms. This timing tolerance accommodates arrival jitter and is an engineering choice. It has no clinical interpretation. No interpolation, blink-rate extrapolation or substitution of missing values is applied.

| Field | Meaning |
| --- | --- |
| `sampled_blink_events` | Completed sequences. Null without three consecutive valid samples in the timed path. Zero means no completed event was observed in the usable sample runs. |
| `eye_valid_seconds` | Sum of time spans between adjacent valid eye samples in uninterrupted runs. A full uniform 100-sample window spans 9.9 s between first and last observations. |
| `eye_valid_samples`, `eye_coverage` | Valid bilateral samples and fraction of planned behavioural slots |
| `behaviour_samples`, `behaviour_effective_hz`, `behaviour_coverage` | Completed behavioural detections, including no-face results, their count per window second and fraction of planned slots |
| `behaviour_quality`, `behaviour_overload_drops`, `geometry_errors` | Reduced or full sampling, deliberate extra-frame drops and live worker failures. Full sampling can still yield poor face coverage. |
| `camera_coverage`, `face_detection_coverage` | Model frames received divided by 32, and usable model detections divided by received frames. Face coverage is unavailable when nothing arrived. |

### Eye aspect ratio comparison

The independent fixture diagnostic uses six points per eye. It converts normalised coordinates to pixels before dividing the sum of two lid separations by twice the eye width. It rejects missing points, non-finite coordinates and zero span. The MediaPipe index groups used here are `33,160,158,133,153,144` and `362,385,387,263,373,380`. This diagnostic does not modify the production blink decision.

On **one unlabelled authorised DAiSEE training clip**, the paired means of left/right EAR and left/right blink coefficients had Pearson **r = −0.9863 across 100 samples**. An inverse relationship is consistent with opening versus closure. Both values come from the same detector. This is neither independent ground truth nor evidence of improved event detection by fusion. No EAR threshold or combined classifier was selected. The diagnostic also has synthetic aspect-ratio, jitter, partial-landmark and non-finite tests. Glasses, occlusion, lighting and deliberate human blinks need labelled device tests.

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
- [Soukupová and Čech, Real-Time Eye Blink Detection using Facial Landmarks, CVWW 2016](https://sdrv.si/files/2019/03/CVWW2016_Booklet.pdf#page=16) motivates the EAR comparison. The production state machine is specific to this application.
- [SciPy Rotation.magnitude](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.transform.Rotation.magnitude.html) documents the principal rotation angle and range. The live worker uses the NumPy matrix calculation above.
