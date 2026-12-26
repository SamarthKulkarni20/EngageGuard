# EngageGuard final system verification

20 December 2026 · Windows, Intel Core i5-1135G7, eight logical processors, CPU inference

This report preserves the engineering and performance measurements before the interface redesign. See [frontend verification](FRONTEND_VERIFICATION.md) for current navigation, browser checks and regression counts. The former Observed sessions page is now **Session history**.

## Demonstration scope

The local instructor workspace, the shared guest gateway, the real Cloud transport and the saved ngrok configuration completed isolated integration checks. Automated tests used synthetic media, authorised training fixtures and disposable records. This verifies engineering behaviour. It does not estimate student engagement accuracy, blink sensitivity or intent. No training, recalibration or checkpoint replacement took place. See [behavioural analysis](BEHAVIOURAL_ANALYSIS.md), [Guard verification](GUARD_VERIFICATION.md), [demo instructions](DEMO_INSTRUCTIONS.md) and [limitations](KNOWN_LIMITATIONS.md).

The supplied phone session had 32/32 model frames in all three windows and 28, 1 and 32 usable facial samples. The original middle window correctly abstained. Its single facial sample could not establish a blink sequence. The earlier zero blink counts and empty Guard array cannot establish whether any blinks occurred or either optional Guard control was used. No previous session was rewritten.

| Earlier 360 × 640 phone window | Usable / received | Score | Legacy mean movement per pair | Processing seconds |
| --- | ---: | ---: | ---: | ---: |
| First | 28 / 32 | 0.58866 | 6.30° | 0.614 |
| Middle | 1 / 32 | Unavailable | Unavailable | 0.215 |
| Last | 32 / 32 | 0.25457 | 4.74° | 0.570 |

Both scored windows crossed the frozen review threshold. The older movement method used Euler differences at the original cadence. These values cannot validate the updated rotation or blink methods. See the [research handover](FINAL_RESEARCH_HANDOVER.md) for the model selection evidence, failed validation gates and secondary test results.

## Architecture and operating boundaries

| Component | Current responsibility |
| --- | --- |
| Windows launcher and Instructor Studio | `Start EngageGuard.cmd` verifies the local environments, then starts Streamlit on loopback 8541. A Windows account-bound, single-use entry ticket unlocks the workspace. Meetings manages the room. Live analytics and Observed sessions provide human review. |
| Managed service | `EngageGuard_Host/session.py` creates a fresh room and scoped LiveKit tokens. The aiohttp guest gateway on loopback 8765 serves the four Meet assets, health, code redemption and Guard. Only this gateway is forwarded. The saved host and tunnel profiles remain Windows DPAPI-protected. |
| Media and observation | LiveKit transports meeting media. The observer subscribes selectively to consenting student cameras. The browser keeps optional keyboard and microphone measurements local until an aggregate qualifies. The instructor's presentation and media are excluded from observation. |
| CPU workers | The live analyzer normalises RGBA input, preserves rotation metadata, streams selected frames to one persistent MediaPipe IMAGE worker and sends the original 32 numeric model rows to a persistent scikit-learn worker. Local replay and experimental camera batches use the geometry environment directly. |
| History | The host atomically writes derived snapshots under `outputs/live_meetings`, stages under `meeting_status`, reviews under `guard_reviews` and approved references under `live_references`. Local batches use `local_sessions`. Single-session JSON merges current reviews. Observation and Guard CSVs are separate. |
| Shutdown | Stop invalidates capture, clears queued work, closes workers and guest service, stops the tunnel, requests token revocation and room deletion and records the result. The new tunnel cancellation latch blocks a late start or retry from re-opening the public endpoint during shutdown. |

## Defects and changes

| Finding | Correction and evidence |
| --- | --- |
| A 312.5 ms model interval can miss a short closure | A separate 10 Hz visual grid shares detections with the frozen grid. Timed bilateral hysteresis resets across invalid samples and orientation changes. Coverage and valid eye time qualify every count. |
| Euler subtraction overstates movement near a singularity | Validated rotation matrices and a relative principal angle now drive movement. Euler angles remain display values. Known rotations, malformed inputs and a real upright video were checked. |
| The old four-window queue could retain 150 MiB of normalised frames | The live score queue receives only numbers. At most 16 pending frame jobs correspond to 18.75 MiB of RGBA payload at the pixel cap. This excludes current candidates, transport, transient copies and process memory. |
| Late first frames could cause a complete 15-second cycle to be skipped | The scheduler defers one due attempt until that capture finishes, then schedules from the delayed start. It never starts overlapping captures for a seat. |
| Mobile input, private fields, microphone suspension and failed delivery were opaque | Empty edit pads, field exclusions, local counters, RMS meter, threshold and duration feedback, opt-in-specific status and explicit receipt feedback were added. |
| Guard could accept a stale request or acknowledge an unconfirmed write | Permission generation, admission and instance validation, revision/heartbeat checks, stable IDs, transactional acknowledgement, rollback and bounded retries now protect the path. |
| Reports were buried in the connection log | A live participant summary, persistent sound warning and timeline expose acknowledgement and review. Archived exports include the review overlay. |
| A tunnel reader could accumulate logs after startup and a retry thread could outlive meeting shutdown | Each attempt now has a bounded startup log queue. Background readers drain and discard subsequent lines. The reconnect task and pending attempts stop on shutdown. |

## Performance measurements

The benchmark uses the same short loop of 12 authorised training frames for all simulated seats. Each seat emits 640 × 480 RGBA memory views at a nominal 15 fps. The test runs real normalisation, frame selection, worker pipes, MediaPipe and scoring with temporary storage. It excludes browser rendering, Cloud transit and physical capture. Each row is one fresh process with warmed persistent workers and one ten-second window per seat. The 3.2 Hz control uses the retained batch protocol. These are single-run engineering measurements subject to machine load.

- CPU is the summed change in process CPU seconds for the benchmark driver and both workers, divided by elapsed wall time and eight logical processors. It excludes other programs and warm-up. Windows process accounting and scheduling can give variable readings. It is not total system utilisation.
- Peak MiB is the Windows peak working set of **driver / geometry / scoring** separately, including warm-up. These peaks need not coincide. The driver includes the fixture loop and OpenCV. The queued frame ceiling above is a separate bound.
- Geometry seconds are mean internal detection work per participant window, including the extra grid. For the batch control this includes batch summary work. Dispatch ms measures mean time from releasing a behavioural winner for detection until its reply, including worker queueing. The control has no separate per-frame dispatch. Tail seconds measure the last completed inference beyond the ten-second capture, including scoring and queueing.
- Queue peaks are **pending frame jobs / queued score windows**. Drops count skipped optional samples per participant on average. Effective Hz counts actual behavioural results per ten seconds, including no-face detections. The model path still received 32 frames and 32 valid samples per seat in every row.

| Target Hz | Seats | CPU % | Peak MiB | Geometry s | Dispatch ms | Tail s | Queue peaks | Effective Hz | Drops |
| ---: | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: |
| 3.2 | 1 | 0.22 | 180.1 / 172.3 / 139.7 | 0.547 | — | 0.672 | 0 / 1 | 3.2 | 0 |
| 3.2 | 2 | 0.40 | 217.1 / 172.4 / 139.6 | 0.566 | — | 1.312 | 0 / 2 | 3.2 | 0 |
| 3.2 | 4 | 0.96 | 292.3 / 172.1 / 140.2 | 0.607 | — | 2.859 | 0 / 4 | 3.2 | 0 |
| 6.4 | 1 | 0.75 | 80.9 / 135.5 / 140.0 | 2.129 | 40.81 | 0.109 | 2 / 1 | 6.4 | 0 |
| 6.4 | 2 | 1.35 | 80.2 / 136.3 / 140.2 | 1.847 | 51.75 | 0.125 | 4 / 1 | 6.4 | 0 |
| 6.4 | 4 | 2.79 | 93.7 / 135.6 / 139.8 | 2.135 | 205.75 | 0.360 | 13 / 1 | 5.95 | 4.5 |
| **10** | **1** | **2.02** | **80.1 / 135.5 / 139.8** | **2.742** | **37.25** | **0.140** | **2 / 1** | **10.0** | **0** |
| **10** | **2** | **3.61** | **88.2 / 135.9 / 140.1** | **3.583** | **148.80** | **0.125** | **12 / 1** | **9.85** | **1.5** |
| **10** | **4** | **2.71** | **95.6 / 136.4 / 139.7** | **2.119** | **226.21** | **0.390** | **15 / 1** | **8.4** | **16** |
| 15 | 1 | 0.74 | 81.0 / 136.1 / 140.3 | 2.536 | 28.29 | 0.093 | 2 / 1 | 12.4 | 0 |
| 15 | 2 | 1.26 | 80.1 / 135.7 / 140.2 | 2.151 | 45.76 | 0.110 | 5 / 1 | 9.95 | 0 |
| 15 | 4 | 3.12 | 95.6 / 136.2 / 140.0 | 2.132 | 205.25 | 0.282 | 14 / 1 | 10.0 | 18 |

Across the final matrix, **28/28 windows scored, zero windows skipped, zero processing failures and zero malformed or oversized frames rejected**. Some optional slots had no candidate due to pacing jitter even without load shedding. An earlier implementation released extra candidates in bursts and reached only 4 Hz at a 6.4 Hz target with four seats. Releasing each winner as soon as its required grid closed improved that case to 5.95 Hz.

**Rate decision.** 10 Hz gives 100 ms nominal spacing and reached 100%, 98.5% and 84% of the target across one, two and four seats. 6.4 Hz gave less temporal detail. At 15 Hz the measured rates were higher but no run reached the full target, with only about two thirds of planned slots filled at two and four seats. Four-seat CPU was higher than at 10 Hz and memory was similar. Some 15 Hz timings were faster and the grid can share more samples with the model. The data do not establish a universal optimum. The chosen default prioritises coverage at a useful cadence and explicitly reports degradation. More compute now occurs during capture, reducing the post-capture wait.

**Overlap stress.** A separate production scheduler test used four seats, two windows each, a 15-second interval and a deliberate six-second startup delay on the first window. All four second starts were deferred. **8/8 scored**, zero skips, zero processing failures, zero rejections. Mean effective sampling was 9.838 Hz, 1.625 extra drops per window, mean geometry 2.032 s, mean dispatch 128.88 ms and maximum tail 0.266 s. CPU was 2.02% by the definition above. Peak MiB was 96.0 / 136.1 / 140.0 and queue peaks were 13 / 1. This is a short stress check, not a long-session endurance measurement.

## Verification record

| Check | Result |
| --- | --- |
| Application and host pytest | **136 passed** in 57.74 s |
| Managed service unittest | **16 passed** in 17.589 s |
| Meeting JavaScript | **19 passed**, zero failed or skipped |
| Authorised training fixture | 32/32 coefficient rows equal after rotation correction, exact score delta 0.0, 100 behavioural samples, 99 adjacent motion pairs and 9.9 valid eye seconds. 24 usable samples scored and 23 abstained. |
| Replay acceptance | Generated numerical features matched direct prediction. Real decoding of generated blank video gave zero valid samples and null score, pose, movement and blink count. |
| Local Chromium | Synthetic camera, empty mobile pad, local-only check, silence, short and sustained tone, playback and withdrawal passed at a 390 × 844 viewport. |
| Real Cloud SDK and saved ngrok | Public readiness, managed room, instructor and two students, recovery-code rejoin, consent, blank video, faster measurements, withdrawal and final state **ended** passed. |
| Real Studio and Chrome with Cloud transport | Ephemeral private Studio, single-use ticket and reuse rejection, four pages, guest isolation, separate instructor and two student contexts, generated presentation and media, fullscreen, Guard, live review, downloaded JSON and fresh-process history passed. Three reports, two categories, one consenting connection, final state **ended**. |
| Environment | All three `pip check` runs reported no broken requirements. Launcher runtime preflight returned success without warnings. The application and tunnel ports were free after the checks. |

The **171 automated test cases** exclude the separate acceptance and performance runs. The earlier scratch-only three-stage E2E script was unavailable. The checked-in fixture, private Studio and actual three-context managed-room checks cover its stages. The integrated browser run used local invitation URLs with the real public health probe. It did not drive a remote handset through the guest domain. The actual Cloud runs preceded the final tunnel retry cancellation and narrow-screen styling refinements. The final automated suites and local Chromium check exercised those refinements.

## Reproduction

Use Windows PowerShell in the project folder. The application already has three separate Python 3.11.9 environments. The root `requirements.txt` is historical and does not reproduce the full application.

| Environment | Key installed packages used in this check |
| --- | --- |
| `.venv` | Streamlit 1.66.0, scikit-learn 1.5.2, joblib 1.6.0, NumPy 1.26.4, pandas 2.2.3, SciPy 1.17.1, Pillow 10.4.0, pytest 8.3.3 |
| `.venv-geometry` | MediaPipe 0.10.21, opencv-contrib-python 4.10.0.84, NumPy 1.26.4, protobuf 4.25.9 |
| `.venv-livekit` | livekit 1.3.0, livekit-api 2.0.1, livekit-protocol 2.0.1, aiohttp 3.14.5, NumPy 2.4.6, PyJWT 2.15.1, protobuf 7.37.0 |
| Test tools | Node 26.13.1, Chrome, Playwright 1.66.0 and greenlet 3.5.6 in an ignored test folder. No production package was installed or changed. |

Preserve the original candidate and evaluation metadata under `experiments/results/dense_behavioral_full_20261209_130603_175567`. The default data root is `D:\EngageGuardData`, overridable through `ENGAGEGUARD_DATA_ROOT`. The runtime requires `pretrained/face_landmarker_v1.task` and `cache/blendshapes_dense32_full_train_v1/complete.json`. The fixture and benchmark additionally require the authorised `daisee/DAiSEE/DataSet/Train` tree. Checkpoint, extractor, feature schema and version checks remain enabled.

```powershell
.\.venv\Scripts\python.exe -m pytest tests EngageGuard_Host/tests/test_host.py -o addopts= -q
.\.venv-livekit\Scripts\python.exe -m unittest EngageGuard_Host.tests.test_session -q
node --test --test-timeout=10000 tests/meeting_client.test.js
.\.venv\Scripts\python.exe tests/replay_acceptance.py
.\.venv-geometry\Scripts\python.exe tests/visual_fixture_acceptance.py
$env:PYTHONPATH = (Resolve-Path .qa/browser).Path
.\.venv\Scripts\python.exe tests/browser_guard_local.py
```

On another workstation, supply Playwright in a separate test directory first, for example with `.\.venv\Scripts\python.exe -m pip install --target .qa/browser playwright==1.66.0`. Use a dedicated test shell. For a single CPU comparison, substitute one of 3.2, 6.4, 10 or 15 and a seat count of 1, 2 or 4.

```powershell
.\.venv-geometry\Scripts\python.exe tests/benchmark_observation.py 10 4
.\.venv-geometry\Scripts\python.exe tests/benchmark_observation.py 10 4 --windows 2
```

The next two opt-in checks create real external rooms and temporarily use the configured guest tunnel. Run only with authorisation, no active meeting and the guest port free. Their temporary history directories use the `eg-qa-` prefix under Windows TEMP. The browser check also runs the fresh-process archive assertion.

```powershell
.\.venv-livekit\Scripts\python.exe -m EngageGuard_Host.acceptance
.\.venv\Scripts\python.exe tests/browser_acceptance.py
```

## Release preparation

The working tree already contained the previous uncommitted engineering passes. No staging, commit, branch change, push or reset was performed. The root redirected Git-output file matching `ace*git grep --cached*` (4,325 bytes) and one stale 4,605-byte snapshot temporary file under `outputs/live_meetings` dated 13 December were identified and preserved. Both are ignored. Backup trees, archives, virtual environments, test dependencies, profiles, raw data and derived sessions stay excluded. Two previously tracked legacy weight files remain unchanged. Do not use blanket staging.

The closure check found both saved profiles readable under the host account, the configured ngrok executable and domain present, the launcher preflight successful and all 28 historical snapshots readable. All 18 file fingerprints recorded by the original test protocol matched. The candidate matched its runtime and secondary evaluation fingerprints and the 52-name schema remained intact. These were read-only checks. No new external meeting or model evaluation was needed for the documentation pass.

See the [release checklist](RELEASE_CHECKLIST.md) for the exact PowerShell staging list, suggested commit groups and publication checks. It excludes two local historical audits containing session identifiers.
