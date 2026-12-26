# Frontend verification

25 December 2026 · Windows · Branch `feature/ui-redesign` · Baseline `9d55524`

## Decision

The corrected analysis is verified on fixtures and simulated records. The later phone results and keyboard correction are recorded in the [release report](FINAL_RELEASE_REPORT.md). See the [seven-window audit](BEHAVIOURAL_ANALYSIS.md) and [phone check](DEMO_INSTRUCTIONS.md). The UI walkthrough exercised actual Streamlit pages and the shipped guest HTML, CSS and JavaScript in headless Chrome. Separate integration checks used LiveKit Cloud and the saved ngrok configuration. No private invitation, actual session or device capture was used for the [local screenshots](UI_REDESIGN.md).

## Final regression record

| Check | Final result |
| --- | --- |
| Application and host pytest | 157 passed in 39.13 s |
| Managed service unittest | 16 passed in 28.630 s |
| Node meeting client | 21 passed in 9.39 s, zero failures or skips |
| **Total** | **194 passed** across the three suites |
| Replay acceptance | Generated coefficients matched the frozen predictor. Blank AVI gave zero usable detections and null score, pose, motion and blink fields. |
| Authorised visual fixture | 32/32 rows matched, score delta 0.0, 100 visual samples, 99 motion pairs. Independent eye fields were null. Authorised local replay scored 32/32 with 99 motion pairs. 24 usable samples scored and 23 abstained. |
| Earlier local browser Guard | Synthetic camera playback advanced. Two qualifying key actions were delivered. The local check was excluded. Brief sound reset without a report. Sustained sound generated one warning. Withdrawal cleared replay and stopped reporting. |
| Isolated upload | Chrome uploaded a generated blank AVI, selected single-clip analysis, granted permission and used the actual geometry and scoring processes. Result had zero usable samples and a null score. Both JSON and CSV downloaded. |
| Studio walkthrough | Empty states, setup, connection, live, end confirmation, closing, interruption, completion, details, review and all three history downloads passed with temporary data. |
| Earlier real managed room | Instructor, consenting student and opted-out student joined in separate browser contexts. Camera spotlight, fullscreen, generated screen share, feed selection, keyboard pad, microphone, replay, withdrawal, leave and shutdown passed. Four reports in two categories came only from the consenting connection. The reviewed JSON and a fresh Studio process agreed. Room deletion completed. The service reported `revocation_error` because individual token revocation was not confirmed for every test seat. |

New cases cover the unrounded threshold, invalid and missing inputs, cancelled and opted-out records, separate participant series, gaps, historic records, frozen input timing, a consent-checked silent track refresh and head movement without eye processing. A targeted test exposed a missing end-time column in an older CSV schema. Export now includes only available columns. Integration checks are separate from the 194 automated cases.

An isolated live fragment advanced from three to six windows without a reload. The six-window fixture showed four lower-risk, one elevated and one insufficient observation, with 66.7%, 16.7% and 16.7% respectively after independent rounding. Selecting the opted-out connection showed no observations. The session history view retained the same distribution. An actual blank AVI upload produced one insufficient window, no risk label and working JSON and CSV downloads. Screenshots use synthetic data. No additional Cloud room or physical phone test was run for this correction.

**Earlier 20 fps camera test.** The initial run ended without a completed record. Another attempt timed out joining. The browser harness now waits for a completed camera window before withdrawal. The completed run received 31/32 model frames from a generated 640 × 360 Chrome camera. The visual worker delivered 7.8 Hz with zero overload drops. The faceless feed correctly yielded a null score and null blink count. This checks video transport and abstention. Real eye activity still requires a consenting volunteer and a physical device. The earlier room test ended cleanly. The latest shutdown warning remains a limitation.

The real browser acceptance used private loopback guest links, the configured meeting service, Cloud transport and generated tracks. The generated screen was a canvas. No physical desktop was shared. The gateway rejected requests for Studio code and stored outputs. The instructor entry ticket could only be used once.

## Visual inspection

The local folder `docs/ui_redesign/before/` contains 51 screenshots of the original application. The local folder `docs/ui_redesign/after/` contains 61 screenshots. Visual comparisons use disposable host state, synthetic seat IDs, a stub meeting SDK and aggregate reports. The test profile uses local guest access and a deliberately unusable invitation. The comparison demonstrates layout and interactions. It cannot establish sensor accuracy or real-world student outcomes.

| Viewport | What was checked |
| --- | --- |
| 1920 × 1080, 1366 × 768, 1280 × 720 | Studio home, live analytics, history, invitation entry, room and presentation. At 1280 × 720 the start action and full landscape slide now fit. |
| 1366 × 768 | Additional Studio states included settings, empty history, live management, participant details, interruption, review persistence, file and webcam setup, synthetic preview and missing results. |
| 768 × 1024 | Studio overview screens, meeting entry, grid and presentation. The navigation rail collapses at narrow sizes. |
| 390 × 844, 360 × 800 | Linked entry, meeting controls, Guard drawer and presentation. Also checked the roster and consent panel at 390 and invalid-code feedback at 360. |
| 844 × 390 | Landscape entry, room, Guard drawer, presentation and fullscreen. Secondary content scrolls in its panel. |
| 1280 × 720 and 844 × 390 | Fullscreen retains presentation aspect ratio and access to call controls. |

**Observation and colour update.** The new schedule preview responded to interval changes between 30 s and 60 s. A synthetic limited window showed the missed face count and a break in the score trend. Chrome caught an overlapping welcome panel at 844 × 390. After adjusting its aspect ratio, the seven-size guest walkthrough passed with an explicit check for separation from the join form. The final colour changes were verified locally.

**Refinement pass 1.** Review of the first implemented screens exposed missing SVG charts in Studio and square guest icons. The logo and charts use trusted templates with escaped dynamic labels. The guest renders local SVG paths through its existing script, preserving the original content security policy. The host fields were aligned, the guide shortened and the instructor tile given priority in a three-person room.

**Refinement pass 2.** Review at phone and short laptop sizes led to spacing and contrast adjustments, a persistent disclosure after consent, a separate audio recovery action and a compact fullscreen toolbar. Detailed participant views now show camera availability. The Guard notice summarises pending warnings. The capture routine waits for Studio refreshes to finish, checks the sample charts and verifies viewport fit. An archive check also found that a reconnect could count a seat twice. History counts each seat once while observations remain isolated by connection.

The final walkthrough checked horizontal page bounds, visible header and call button sizes of at least 44 × 44 CSS pixels, icons, stage fit, slide containment and the position of the start action on Studio overview screens. Wider technical tables remain available behind details and may scroll within their container. Review [the comparisons](UI_REDESIGN.md) for the local image index.

## Reproduction

Use the installed environments and local assets listed in [system verification](FINAL_SYSTEM_VERIFICATION.md). Run from the repository root in PowerShell with Chrome and the isolated Playwright test package available. The session used bounded watchdogs of 200 s for pytest, 85 s for the service suite, 100 s for replay, 130 s for the fixture, 65 s for local Guard and up to 240 s per capture invocation. Node has its own per-test timeout. The commands below use the underlying scripts directly.

```powershell
.\.venv\Scripts\python.exe -m pytest tests EngageGuard_Host/tests/test_host.py -o addopts= -q --tb=short
.\.venv-livekit\Scripts\python.exe -m unittest EngageGuard_Host.tests.test_session -q
node --test --test-timeout=10000 tests/meeting_client.test.js
.\.venv\Scripts\python.exe tests/replay_acceptance.py --fixture
.\.venv-geometry\Scripts\python.exe tests/observation_quality.py
.\.venv-geometry\Scripts\python.exe tests/visual_fixture_acceptance.py
$env:PYTHONPATH = (Resolve-Path .qa/browser).Path
.\.venv\Scripts\python.exe tests/browser_guard_local.py
.\.venv\Scripts\python.exe tests/ui_capture.py check
.\.venv\Scripts\python.exe tests/ui_capture.py check studio reports
.\.venv\Scripts\python.exe tests/ui_capture.py check studio upload
```

The check target writes to the ignored `.qa/check/` directory. Use `after` in place of `check` only when deliberately updating documentation screenshots. The baseline belongs to the earlier UI. The harness creates its own temporary output root, temporary profile and private Studio port. It never needs a saved Cloud credential. The separate `tests/browser_acceptance.py` run uses the actual Cloud account and configured tunnel, needs the guest port free and creates a real external room. The bounded run used a 410 s ceiling.

## Remaining limits

Physical iOS and Android keyboards, device permission prompts, audio routing, handset rotation, camera performance, browser chrome and sustained remote use over the permanent public URL need human confirmation. The native settings form was tested with substitute widgets and storage. No saved credentials were edited. Interactive launcher double-click, end-to-end assistive technology testing and a formal user study remain outside these browser checks. See [known limitations](KNOWN_LIMITATIONS.md) and [the research handover](FINAL_RESEARCH_HANDOVER.md) before interpreting any model results.
