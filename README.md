# EngageGuard

EngageGuard is a Windows instructor workspace for a controlled adult-volunteer demonstration. It combines a frozen engagement predictor, sampled visual measurements and optional Guard reports on in-meeting input, sustained sound levels and page visibility. All observations require human interpretation. They cannot establish attention, intent or misconduct.

## Start on the configured laptop

```powershell
Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
& '.\Start EngageGuard.cmd'
```

Leave the launcher open. It opens **Meetings** in the private workspace at loopback port 8541 using a single-use ticket. Students use the guest invitation. Only the guest gateway on 8765 is forwarded by the saved tunnel. End the meeting for everyone before closing the launcher.

- [Final release report and test evidence](docs/FINAL_RELEASE_REPORT.md) · [File inventory for approval](docs/RELEASE_CHECKLIST.md)
- [Design and local screenshot index](docs/UI_REDESIGN.md) · [Earlier frontend verification](docs/FRONTEND_VERIFICATION.md)
- [Demo and phone check](docs/DEMO_INSTRUCTIONS.md) · [First-time setup](docs/FIRST_TIME_SETUP.md) · [Application guide](docs/APPLICATION.md)
- [Earlier system verification and environment versions](docs/FINAL_SYSTEM_VERIFICATION.md)
- [Final research handover for the paper, report and viva](docs/FINAL_RESEARCH_HANDOVER.md)
- [Behavioural analysis](docs/BEHAVIOURAL_ANALYSIS.md) · [Guard verification](docs/GUARD_VERIFICATION.md) · [Known limitations](docs/KNOWN_LIMITATIONS.md)

Each ten-second observation has 32 slots. At least 24 must yield usable single-face coefficients for a score. The charts show lower risk, elevated risk and insufficient observations. Missing scores break the trend line. Head movement uses a separate sampling clock targeting 10 Hz. Separate blink statistics are disabled.

Students join with observation, camera and microphone off. In **Observation off**, read the disclosure and choose **Allow observation** once. This enables all available measurements. It leaves camera and microphone controls unchanged. A disabled device makes its measurements unavailable. **Withdraw** stops monitoring and turns off the camera.

A five-second keyboard report combines **edits on the activity pad** and **keydown events on meeting controls**. The focused pad keeps native editing context. A suggestion may count once and a composed word may produce several edits. Leaving the field or hiding the page clears it. The application reads neither typed text nor clipboard content. The local keyboard check stays on the device. With an enabled microphone, five seconds at or above the chosen level can trigger a sound warning. Ordinary call audio still travels through LiveKit.

The Page Visibility API reports when this meeting page hides and returns. The default sustained-absence threshold is 30 seconds. A student can adjust it in the observation panel. Completed intervals give observed time away and longest absence. Missing endpoints and uncertain clocks stay incomplete. The application cannot see the destination. A hidden page cannot establish cheating or disengagement.

If **Reconnecting…** appears, stay on the page. A resumed session keeps its valid permission. Withdrawal clears local monitoring immediately. A new admission needs fresh permission.

Use **Live analytics** to acknowledge and review reports. **Session history** provides observation CSV, Guard CSV when available and combined JSON. Withdrawal stops new observation and clears pending measurements. Confirmed history remains on the host.

The application uses three Python 3.11 environments, local frozen assets, LiveKit Cloud and the configured guest tunnel. The root requirements file belongs to the earlier research setup. Restore the versions and assets in the verification guide before using a new machine. Keep credentials, media, history, weights and research data out of release staging.

## How the application fits together

The launcher opens a private Streamlit instructor session with a single-use ticket. A separate guest service on port 8765 exchanges a shared invitation for a distinct student seat. LiveKit carries the call. The local observer subscribes only to authorised camera tracks. Persistent geometry and scoring workers use bounded queues on the host CPU. The browser sends permission-scoped Guard events to the guest service. Guard reports stay separate from the frozen score. Local derived records and review decisions persist in session history.

For a remote meeting, use **Meetings → Connection settings** to configure LiveKit and the permanent ngrok guest domain under the host Windows account. Forward only guest port 8765. Share only the student invitation. **Enter as instructor** opens the presenter controls. See [setup](docs/FIRST_TIME_SETUP.md) and the [walkthrough](docs/DEMO_INSTRUCTIONS.md).

## Studio navigation

| Page | Main actions |
| --- | --- |
| Meetings | Start a meeting, share an invitation, enter as instructor or open Connection settings. |
| Live analytics | Check permissions, inspect a participant, review Guard reports and (collapsed) experimental personal references. |
| Session history | Filter saved meetings and analyses, review activity, export or delete a finalised session. |
| Local analysis | Upload an authorised video, provide a local path, use the experimental webcam or explore the synthetic sample. |

In the room, open **Observation off** for informed consent. Guard options and camera replay become available after permission is confirmed. **Withdraw** stays in the call controls while permission is active. Presentations automatically take focus in the Auto view.

## Research status

The deployed model is L2-regularised logistic regression (`C=0.01`) on 156 summaries of 32 × 52 MediaPipe facial blendshape coefficients (`candidate.joblib`). Earlier MobileNetV2/Bi-GRU networks and appearance-based fusion were experiments and are not deployed. The dense candidate passed the training-fold comparison and missed both validation advancement checks. The original test decoding audit failed (19/1,784 clips missing one frame). Report the later 1,784-clip results only as a secondary diagnostic. The [final research handover](docs/FINAL_RESEARCH_HANDOVER.md) consolidates all evidence, equations, comparisons, negative experiments and uncertainty intervals.

## Verification & release status

The final closure pass passed **217 automated tests** (`162` pytest + `21` managed-service + `34` JavaScript), replay/visual parity (`score delta = 0.0`, `24/32` boundary), local 390 × 844 Chrome Guard checks, and isolated Studio upload/report checks. Physical-device behaviour and publication to `main` (`v3.0.0`) remain pending the owner's final manual acceptance checklist. See the [final release report](docs/FINAL_RELEASE_REPORT.md).

## Reproducing this release

Follow [first-time setup](docs/FIRST_TIME_SETUP.md) for the three environments and separately supplied model assets. A Git checkout alone cannot run inference. The active entry point is `app_final.py` through the launcher. The older `app.py`, root requirements, training histories and image-classifier checkpoints belong to the original prototype. The [release report](docs/FINAL_RELEASE_REPORT.md) identifies the tested paths and outstanding physical checks.
