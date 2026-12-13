# EngageGuard application verification

**13 December 2026 · Windows instructor workstation**

The managed application was tested against the configured LiveKit Cloud project. Separate instructor and student browser contexts joined a real room, switched between camera and presentation, used fullscreen, changed observation permission and ended the meeting. The host then downloaded the finalized history report. Its room ID and lifecycle matched the room just closed. Generated media exercised the observation pipeline without collecting a person's video.

## Repairs and evidence

| Reported symptom | Cause found in the application | Implemented repair |
| --- | --- | --- |
| Observed Sessions appeared empty after meetings | Studio populated this view from the current Streamlit session's local capture batches. The analyzer had already written room snapshots to disk. The view did not enumerate them. | A common archive reader opens existing snapshots directly and combines them with new lifecycle records. Both the sidebar page and Studio can open the archive. A fresh session defaults to recorded history when available. |
| Completed or interrupted rooms were hard to distinguish | A snapshot described analyzer activity. It did not reliably describe the host's final outcome. Rooms without scored windows could be overlooked. | The host writes a separate lifecycle record at setup, connection and termination. History includes zero-window rooms, failed starts, stale snapshots and legacy rooms with unknown stop reasons. Final snapshot replacement retries brief Windows sharing failures. Persistent final-write failure produces a host error. |
| Management and guest workflows overlapped | The host dashboard offered guest entry alongside management. Being on loopback alone did not identify an instructor browser session. | A launcher-issued, single-use ticket unlocks the private server-side Studio session. The guest gateway serves the meeting assets and code exchange from a separate port. Guest entry and management now have separate entry points. |
| Students could not reliably enlarge the instructor or a presentation | The grid had no distinct signed presenter seat or presentation selection. | The host issues its own instructor invitation. The client follows this signed identity, can prefer its screen share or select its camera, fits the complete feed in the available area, and restores the grid. |
| Session and reference state could disappear between visits | Local batches and approved in-room references relied on browser session memory. | Derived local batches have unique on-disk identities. Explicit in-room reference IDs and cutoffs are saved by room and connection instance. A local capture's saved report includes its computed baseline and review results. Local approvals for future capture batches still belong to the current Studio session. |
| Navigation and diagnostic text could mislead the instructor | A history link led to the live monitor. Older launch notes still described direct Streamlit and an earlier failed connection attempt. | The history link opens the archive, withdrawal has an explicit event, unreadable archives produce feedback, and the active launch and verification instructions identify the current workflow. |

## Feature verification matrix

PASS identifies the scope actually exercised in the evidence column. PARTIALLY VERIFIED identifies an implemented workflow with a significant unexercised path. NOT TESTED identifies configurations or hardware outside these runs.

| User-facing feature | Status | Evidence and limits |
| --- | --- | --- |
| Windows launcher and private page entry | PASS | Launched the real Studio. Direct unauthenticated entry was locked. Four maintained pages were also checked independently through Streamlit AppTest. Launcher tickets reject reuse. |
| Sidebar navigation and room selection | PASS | Real browser navigated Meetings, Session analytics, Live analytics and Observed sessions. The archived JSON download matched the selected meeting. |
| Concurrent launches, busy port and cancellation | PARTIALLY VERIFIED | The launcher uses a Windows file lock and checks the Studio port. The host serializes start and stop. Service tests cover shutdown, natural exit and sanitized failures. A hostile port owner, repeated simultaneous double-clicks and killing the workstation mid-write were not exercised. |
| Connection settings, saved credentials, updates and forget | PARTIALLY VERIFIED | Independent processes reused the existing Windows DPAPI profile for actual meetings. Temporary-profile tests covered save, load, forget and invalid inputs. The operator's profile was preserved. The real native settings dialog was not used to replace live credentials. |
| Student seat count, duration, observation interval, start and readiness | PASS | Real Start meeting action checked the checkpoint, established the observer and exposed invitations. Form and service tests cover the available controls and validation. |
| Private invitations, code entry, replacement, optional name and adult agreement | PASS | Independent clients exchanged personal codes, and browser clients joined under test names. A departed student rejoined the Cloud room with a replacement code. HTTP and JS tests cover invalid, expired, consumed and occupied seats, wrong origins and agreement gating. |
| Guest isolation and signed role | PASS | Guest-route tests reject host files and management paths. Verified signed room, subject, publication sources, lack of room administration and default denied observation. Browser student had no share control. |
| Multiple participants, roster and independent permissions | PASS | Three distinct Cloud connections joined the same room alongside the observer. The SDK check asserted denied permission at entry for every seat. Only the consenting test student produced a derived window. |
| Guest camera, microphone, join, leave and roster updates | PASS | Browser exercised media controls and leave with Chromium test devices. Cloud clients connected independently. |
| Remote audio playback and autoplay recovery | PARTIALLY VERIFIED | Meeting client provides the playback control. Audio quality, speakers and browser-specific autoplay recovery were not evaluated by listening. |
| Instructor camera, sharing, focus, feed selection, fullscreen and grid | PASS | Real Chromium instructor and student shared media via Cloud. Student selected instructor focus, entered and exited fullscreen, received a presentation, selected camera and returned to the grid. |
| Mobile layout, unsupported fullscreen and device pickers | PARTIALLY VERIFIED | Exercised the guest UI at 390 CSS pixels and presenter at 1280. Desktop host at 1400. The CSS fallback and camera/share lifecycle handlers are present. Native iOS/Android fullscreen, OS picker cancellation and accessibility with a screen reader remain untested. |
| Explicit observation, withdrawal, mute and disconnect handling | PASS | Real Cloud grant led to a saved window. Withdrawal reached the analyzer. Browser exercised grant and withdrawal. Bridge tests check cancellation, selective camera subscription, no audio subscription and disconnect handling. |
| Live snapshots, participant readiness, refresh and event log | PASS | Real analyzer produced derived snapshots and permission events. Browser opened Live analytics. The monitor uses room identity, checkpoint and freshness checks. |
| Sample preview, capture permission, IDs and duplicate protection | PASS | Streamlit AppTest exercised preview, disabled capture, successful authorized batch and duplicate rejection. Sample reports are excluded from exports and approvals. |
| Owned local video replay, periodic windows and abstention | PASS | Generated a temporary blank video and ran the actual decoder and geometry pipeline. A missing usable face yielded zero valid samples and a null score. Unit tests cover periodic boundaries and missing slots. |
| Experimental physical webcam | NOT TESTED | Streamlit exposes camera selection and permission. No physical camera was opened. Browser test cameras exercise conferencing only. |
| Frozen scoring, review ranking and behavioural deviation | PASS | Runtime validates artifact identity and feature schema. Python tests cover scored and abstained input, capacity and ties, missing samples, reference isolation, fixed cutoffs and persistence of same-direction crossings. Generated inputs provide engineering evidence only. |
| Approve local/in-room references and inspect a real scored timeline | PARTIALLY VERIFIED | Synthetic records exercise review and deviation logic. The controls retain the explicit eligibility gates. The Cloud run used generated media without a usable face and did not reach ten scored reference windows or exercise live approval in a browser. |
| Observed Sessions, source filter, zero results and old files | PASS | Archive loads local files independently of browser state, groups sources and recognizes existing snapshots. Zero-result and failed-start lifecycle tests passed. Completed Cloud room appeared in the actual history view. |
| History deletion, in-memory clearing and exports | PARTIALLY VERIFIED | AppTest confirmed deletion of a temporary saved batch and the two download controls. Actual browser downloaded and validated finalized room JSON. Local reference clearing and all CSV variants were not exercised as native browser downloads. |
| End for everyone, service cleanup and archive finalization | PASS | Actual browser ended its room. A separate SDK run confirmed the host recorded ended. Service tests exercise cloud cleanup requests, token revocation and error reporting. |
| Duration/record limits, network loss and power interruption | PARTIALLY VERIFIED | Limits and stale/unfinalized states are implemented. Simulated mute/disconnect/cancellation and cleanup failure paths were tested. The full record ceiling, forced power loss and prolonged Cloud outage were not reproduced. |
| Research-evidence panel and legacy utilities | PARTIALLY VERIFIED | Studio renders the supplied metrics and existing research views. Schema and decision-support regressions ran. The historical command-line hosting flows and every archived tool were not rerun as production entry points. |
| Public HTTPS deployment and separate physical devices | NOT TESTED | The actual guest gateway ran on loopback. A publicly reachable domain, trusted certificate and forwarding infrastructure are deployment prerequisites. |

## Security and data handling

The Windows account is the instructor trust boundary. The Studio launcher binds to loopback on port 8541. A browser needs a launcher-issued ticket to read instructor pages. The ticket expires after two minutes, is consumed atomically and is removed from the page query. Anyone able to run applications as the instructor's Windows user can launch Studio. Use separate Windows logins on a shared machine.

During a meeting the student gateway binds to loopback on port 8765. Its explicit asset allowlist and room-specific code exchange provide the guest interface. A successful exchange returns the Cloud URL and a signed 90-second join token. Each student token names one room and one seat. The instructor token adds screen sharing. The LiveKit JWT identifies its issuer, so the project key identifier can be read from a participant's token. The **signing secret** stays on the host. The settings and profile are unavailable through the guest service. The saved key and secret had no literal matches in the 184 source-text files scanned in this workspace.

Observation defaults off for each student. Media publication and observation permission are separate. The analyzer accepts only eligible student identities, checks permission while capturing and before accepting results, and cancels outstanding work when permission changes. The archive stores derived records and lifecycle information. The display name is used in the room. Durable student records use seat IDs or locally supplied pseudonyms. Controlled verification rooms remain visible in local history. They can be removed with the confirmed deletion control.

## Verification runs

- **Python application, research and host regressions** — 54 passed, including Windows final-snapshot retry, ticket expiry, archive filtering and durable reference isolation.
- **Managed service tests** — 8 passed. These include real local HTTP, signed test tokens, Windows protection and a separate service process. Cloud calls in the service unit tests use doubles.
- **JavaScript meeting-client tests** — 5 passed with an SDK/DOM test harness.
- **Actual browser** — Chromium against the running Studio, guest gateway and Cloud project, using independent contexts and generated devices. The saved JSON identified the finalized room. This run exercised working media transport, permissions and interaction. Physical capture and audio quality remain unverified.
- **Actual Cloud SDK** — the saved Windows profile started the managed observer. An instructor and two independent student connections joined. One student left and rejoined with a newly issued personal code and observation off. Generated video produced an authorized insufficient-observation record. The other student produced no records. Withdrawal reached the snapshot and teardown finalized the room.
- **Frozen runtime** — the local decoder and feature extractor were run on generated footage. A second check passed 32 generated coefficient rows through the scored branch and reproduced the frozen predictor’s direct output. The artifact verified against SHA-256 `7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a`. No data from a real participant was required.

## Source delivery

The implemented application is in the project root. `EngageGuard_Final_Application.zip` contains the application source, tests and guides for use with this existing project. To use the package on a second configured workstation, extract it at the EngageGuard project root. The runtime needs the three project environments, the original checkpoint and evaluation metadata under `experiments/results`, and the matching feature-extractor assets in `D:\EngageGuardData` or `ENGAGEGUARD_DATA_ROOT`. The ZIP excludes environments, participant records, credentials and research datasets.

## Run and shut down

1. In the project folder, double-click **Start EngageGuard.cmd**. Leave the launcher window open. Reopen the launcher for a new authenticated tab if needed.
2. In **Meetings**, choose the student seats, interval and duration. Select **Start meeting**. When invitations appear, choose **Enter as instructor**. Send each student only their own invitation.
3. The student opens the link or enters their personal code on the host's guest page, optionally enters a display name, reads and confirms the adult-volunteer agreement and chooses **Join meeting**. Microphone, camera and observation permission have independent controls.
4. To present, the instructor chooses **Share screen**. The student chooses **Focus on instructor** and **Fullscreen**. Use the feed selector to choose the camera or follow the presentation. Exit fullscreen and return to the grid at any time.
5. In the instructor workspace, choose **End meeting**, then **End for everyone**. Wait for the final outcome. Open **Observed sessions** to review or export. Close the launcher after ending the meeting. Closing a browser tab alone leaves the service running.

For remote students, configure a trusted HTTPS guest origin that forwards the guest assets and POST /join to port 8765. Keep Studio private. Both host and guests need network access to the configured LiveKit Cloud project. The guest browser also loads the pinned SDK. Port 8765 must be free before a managed meeting starts. Deployment details are in the [application guide](APPLICATION.md).

From the repository root in PowerShell, launch with

```powershell
& ".\Start EngageGuard.cmd"
```

Run the automated regressions and generated replay with

```powershell
.\.venv\Scripts\python.exe -m pytest tests EngageGuard_Host/tests/test_host.py -o addopts= -q
.\.venv-livekit\Scripts\python.exe -m unittest EngageGuard_Host.tests.test_session -v
node --test tests/meeting_client.test.js
.\.venv\Scripts\python.exe tests/replay_acceptance.py
```

To repeat the actual Cloud checks, leave other meetings ended and run the checks one at a time. They create real, short-lived rooms using the saved profile. Start Studio before the browser check. The browser test uses the installed Chrome and Python Playwright. On this workstation its isolated QA installation is in the temporary directory shown below.

```powershell
.\.venv-livekit\Scripts\python.exe -m EngageGuard_Host.acceptance
$env:PYTHONPATH = Join-Path $env:TEMP 'engageguard-browser-qa'
.\.venv\Scripts\python.exe tests/browser_acceptance.py
```

## Changed application files

| Area | Files |
| --- | --- |
| Private entry, signed roles and shutdown | `EngageGuard_Host/access.py`, `launch.py`, `session.py`, `controller.py` in that package |
| Studio and navigation | `app.py`, `app_final.py`, `engageguard_ready/__init__.py`, `pages/Meetings.py`, `pages/Live_Meeting.py`, `pages/Observed_Sessions.py` |
| Derived records and review | `src/dashboard/archive.py`, `engageguard_ready/history.py`, `livekit_analyzer.py` |
| Guest interface and presentation | `meet/index.html`, `meet/meet.css`, `meet/meet.js`, `meet/ready.js` |
| Verification | `tests/test_archive_access.py`, `tests/test_studio_frontend.py`, `tests/test_meeting_page.py`, `tests/test_livekit_bridge.py`, `tests/meeting_client.test.js`, `EngageGuard_Host/tests/test_session.py`, `EngageGuard_Host/acceptance.py`, `tests/browser_acceptance.py`, `tests/replay_acceptance.py` |
| Operator documentation | `README.md`, `FRONTEND.md`, `docs/APPLICATION.md`, `docs/FINAL_INTEGRATION.md`, `docs/FINAL_VERIFICATION.md` |

The existing research checkpoint, experimental results, extraction protocol, scoring threshold, review capacity and deviation rules remain the basis of the application. These runs verify application behaviour. Live-population model accuracy was outside the scope of the engineering tests.
