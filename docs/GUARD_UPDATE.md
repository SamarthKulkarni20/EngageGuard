# Guard update archive

This document preserves the earlier 3.2 Hz implementation and test record. For the current algorithms, monitoring states, instructor timeline and phone check, see [behavioural analysis](BEHAVIOURAL_ANALYSIS.md), [Guard verification](GUARD_VERIFICATION.md) and [demo instructions](DEMO_INSTRUCTIONS.md).

Start the application from Windows PowerShell.

```powershell
Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
& '.\Start EngageGuard.cmd'
```

The live analyzer previously discarded every camera frame arriving during the first half of each sampling slot, even when the second half had no frame. It now keeps the actual received frame nearest that slot's midpoint. Empty slots remain empty. The analyzer also checks for a late camera subscription during the scheduled window. Previously, an unavailable camera at the instant the window opened caused the entire window to be discarded. The existing model needs 24 valid single-face samples from 32 scheduled slots. The dashboard reports insufficient transport coverage, oversized frames, or low single-face coverage. Geometry detection can fail under occlusion, poor lighting or multiple faces. Detection alone cannot identify the cause of an occlusion.

The live geometry worker computes bilateral open–closed–open blink observations and camera-relative yaw, pitch and roll from the same detections used by the frozen feature pipeline. Angular movement is the mean difference between adjacent valid pose samples. Missing detections break event sequences. Camera changes, angle conventions and the coarse 3.2 Hz sampling rate limit interpretation. Brief blinks can be missed. The local replay and experimental webcam workers use the same visual summary. Saved reports retain the derived measurements.

The existing research workflow keeps derived observations on the instructor computer. A student who grants observation permission can separately record up to 30 seconds of their own enabled camera for local playback. The clip contains video only and clears on withdrawal or leaving. The instructor archive stores derived results. Meeting-wide video recording is outside the documented workflow.

Students can separately enable counts of non-repeated key presses received by the meeting page and sustained sound warnings from their enabled microphone. The participant chooses the threshold in dBFS. Five seconds of consecutive above-threshold samples produces a warning. Browser suspension breaks the sustained interval. Each received event carries the participant, timestamp, reason and review status. Review it under **Live analytics → Connection log** or **Observed sessions**. Mark it reviewed in history. Activity is self-reported context for a conversation and cannot establish cheating or disengagement.

## Two-student acceptance checklist

1. Launch Studio, start a room for two students and open the shared invitation in two separate browser profiles. Confirm distinct seats with observation off. Keep the second student opted out.
2. On the first student, enable the camera, grant observation, choose **Record my camera**, stop and play the resulting clip. Cover the camera for a full window. Compare the received/usable sample counts and reasons in Live analytics.
3. Uncover the camera. With physical devices and permission, blink slowly and turn the head during a window. Inspect sampled blink events, orientation and movement in the instructor view. Compare a stationary period. Note missing windows and differences in camera placement.
4. Enable key counts for the first student. Press a few keys on the meeting page, then switch to another application. Only the meeting-page activity should appear. Enable the meeting microphone and opt into sound warnings. Compare a brief sound with a steady sound above the selected threshold for five seconds.
5. Withdraw observation permission. Confirm local replay clears, collection stops and the second student has no Guard records. End the meeting. Close and reopen Studio, inspect the same room in Observed sessions, mark an event reviewed, reopen history and export JSON.

## Verification on 18 December 2026

- 56 Python application and research tests, 11 managed-service tests and 7 JavaScript meeting tests passed.
- Real Chromium recorded and played a synthetic camera stream. It sent one key count and a sustained sound warning from generated audio, then stopped reporting on withdrawal. This isolated test used a simulated room and HTTP receiver.
- A real managed Cloud room admitted an instructor and two student browsers. Only the consenting student generated Guard records. The instructor archive retained one counted key press and two sustained sound warnings. A fresh Studio process reopened the room and its isolated events. The final two-student browser run also downloaded the finalized room JSON and verified the room identity and both event types. One room closed with an explicit warning that individual token revocation could not be confirmed.
- An independent Cloud SDK run verified participant admission, replacement-code rejoin, observation, withdrawal and finalization. The analyzer received 29 sampled frames. No face was present, yielding zero valid samples, a null score and an explicit reason.
- Local replay ran the real decoder and geometry extractor on a generated blank clip. The frozen predictor also matched its direct output on generated coefficients. Synthetic feature tests cover a bilateral closure sequence, missing detections, adjacent movement and final pose values.
- The browser and SDK runs used controlled sources. Physical camera and microphone performance, blink sensitivity, head-angle accuracy and cross-browser recording formats require the device checklist above. A transient observer connection error occurred on the first Cloud attempt. The saved credentials authenticated on the API probe and subsequent room startup succeeded.
