# EngageGuard on Windows

## Open the application

Double-click **Start EngageGuard.cmd** in the project folder. The launcher starts Instructor Studio on this computer and opens **Meetings** in your browser. If the browser does not open or asks you to unlock the workspace, double-click the launcher again. Each launch issues a fresh single-use entry ticket. Leave the launcher window open while working. Opening the launcher again brings up the same application.

**Local analysis** works without a LiveKit account. Explore the clearly labelled synthetic preview or run an authorised local observation. **Live analytics** reads the analyzer’s existing local snapshots. The launcher uses the existing Windows environments, frozen model and runtime assets. It does not install packages or train a model.

## Configure a host once

1. In **Meetings**, choose **Set up LiveKit** for first use. To change an existing profile, open **Connection settings → Edit LiveKit credentials**. The profile editor opens in a separate Windows window.
2. Enter the project WebSocket URL, API key and API secret from your own LiveKit Cloud project. Leave the guest address blank for managed ngrok or Cloudflare access. A custom address is for a separately managed HTTPS proxy. Leave the key and secret blank to retain saved values.
3. Choose **Save settings**. Future launches read the profile automatically. Saving validates its format. The first meeting startup verifies the model and tries the actual cloud connection.

The existing host utility’s encrypted Windows profile is reused at `%LOCALAPPDATA%\EngageGuard\host_profile.dpapi`. A legacy external address must now identify the root of the guest gateway, so update any profile pointing at a static HTML file. The Windows user who saved the profile can replace it or use **Forget profile**. This operation leaves existing observation records intact. Windows account protection does not defend against software already running under that account. Never share the profile, API credentials or a participant’s invitation publicly.

## Host, join and finish

1. Choose two to four participant seats, a duration and an observation interval. Student seats, the instructor and the observer use separate connections. After starting, choose **Enter as instructor** in the private workspace to present.
2. Choose **Start meeting**. EngageGuard opens its local guest service, verifies the frozen checkpoint, then connects the existing observer. Invitations appear only after the observer connects and a current room snapshot is available. Startup can take up to several minutes with a slow connection or model load. **Cancel setup** stops a pending start.
3. Copy the shared student invitation and send it only to invited adult volunteers. Each successful exchange reserves a distinct student seat for the meeting. The shared code can be revoked or regenerated without disconnecting existing participants. Keep the separate instructor invitation private. If a student disconnects, use the private recovery controls for their assigned seat after the 95-second join-token safety interval; do not recycle the seat for another student. Clipboard history or sync may retain copied invitations.
4. A guest opens the personal link or enters the code at the guest page, optionally enters a display name, confirms the adult-volunteer agreement and chooses **Join meeting**. No account or infrastructure settings are needed. Camera, microphone and observation permission start off. Camera/microphone controls and **Allow observation** are independent. **Withdraw** ends future analysis, cancels an in-progress observation under the existing analyzer checks and switches off the camera. Previously completed records remain.
5. **View live analytics** opens the current room’s snapshot. A missing or stale snapshot is labelled. A redeemed code is not evidence that its participant has joined. A reference still requires explicit approval. Scores remain uncalibrated and unsuitable for grading, discipline or conclusions about intent.
6. Choose **End meeting**, then **End for everyone**. The guest endpoint closes, unredeemed codes are discarded, and the observer stops. The host requests token revocation for redeemed seats and deletion of the LiveKit room. The same cleanup runs at the time or record limit, on terminal observer disconnection or after an unsuccessful 75-second observer recovery. A transient observer interruption suspends analysis and new admissions. If cloud cleanup cannot be confirmed, check the room in your LiveKit dashboard and ask guests to leave. Local shutdown alone cannot prove remote disconnection during a network outage.
7. After the meeting finishes, close the launcher to exit. Closing a Studio browser tab alone leaves the host process running. Reopen the launcher to return. Keep the laptop awake during a meeting. A power loss or forced process kill can interrupt cleanup.

The guest interface supports older direct-token links behind the legacy flow. The automatic application flow never asks a guest to generate or type a token. Single-use codes and management of cloud shutdown apply to meetings created by this integrated host.

## Optional Guard reporting

Choose **Observation off** and read the disclosure. **Allow observation** starts the available camera analysis, pose and movement measurements, keyboard activity, microphone-level monitoring and page visibility together. Devices remain under normal browser controls. A missing camera or microphone leaves the other components available. **Withdraw** clears in-flight monitoring, disables the camera and preserves already accepted records. If **Reconnecting…** appears, stay in the meeting. A resumed session retains a matching grant. A new admission requires fresh permission. Withdrawal takes effect locally even while the signal is interrupted.

The pad counts typing, deletions and supported replacements or compositions. Keydowns cover meeting controls only. A five-second sustained microphone level can generate a warning. Page visibility reports hidden and returned transitions, observed time away, longest completed absence and a warning after 30 seconds by default. Change the sound or absence thresholds in the observation panel. Guard never collects text, clipboard contents or what a participant views elsewhere. Neither visibility nor sound establishes intent. See [Guard verification](GUARD_VERIFICATION.md) and the [device check](DEMO_INSTRUCTIONS.md).

## Devices and deployment

| Use | What is needed |
| --- | --- |
| Instructor Studio, local replay, saved snapshots | Host computer and existing project environments. No public endpoint. |
| Same-computer conferencing | Valid LiveKit Cloud project and network access. Use separate browser profiles for separate seats. Even in this mode, media uses LiveKit Cloud. |
| Guests on another laptop or phone | A public or privately reachable HTTPS origin with a browser-trusted certificate, forwarding to the host’s guest service. Each guest also needs access to LiveKit Cloud and the pinned CDN browser SDK. |

The integration provides the guest server at **127.0.0.1:8765** while a meeting is running, plus built-in tunnel management for **ngrok** (recommended free persistent dev domain), **Cloudflare Named Tunnel**, **Cloudflare Quick Tunnel** (temporary fallback), and **local-only** mode. Configure once under **Meetings → Connection settings** (see [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md) and [INFRASTRUCTURE_UPDATE.md](INFRASTRUCTURE_UPDATE.md)). Every tunnel option forwards exclusively to `http://127.0.0.1:8765` (including **POST /join**, **POST /guard**, and **GET /health**). Do not forward Studio port **8541**, serve the repository, or expose the profile directory. A localhost link opened on a phone points to that phone.

The guest service exposes only the explicit Meet assets, the lobby, `GET /health`, `POST /join`, and `POST /guard`. Publishing the static files alone cannot redeem managed codes.

## Analyse a recording

In **Local analysis**, choose **Recording** and either upload an authorised video or provide its local path. Uploads pass through Streamlit on this computer and use a temporary file for the decoder. The temporary directory closes after analysis. A forced termination can interrupt cleanup. A local path avoids the extra copy. **Webcam** uses the host camera and remains experimental. **Sample** contains synthetic observations and cannot be exported or approved as a reference.

Use a pseudonym and a new session ID. Select periodic windows or, for a short recording, a single clip. Confirm permission, then choose **Run observations**. Open **Observations** to inspect missing results and **Behaviour changes** to manage fixed references. Use **Session history** for previously saved results.

## Runtime and troubleshooting

| Symptom | Action |
| --- | --- |
| Studio does not start | Restore the existing `.venv` and check that host port 8541 is available. |
| Connection settings fails to open | Restore `.venv-livekit` with Tkinter and use the local Windows desktop. |
| Guest port unavailable | End the other meeting or old static server using 8765, then try again. |
| Model check fails | Restore the original runtime assets and environments. Do not bypass checkpoint verification. |
| Observer cannot connect | Check project status, matching credentials, internet access and local network restrictions. The managed observer connected during the final Cloud acceptance run. |
| Invalid or revoked invitation / all seats assigned | Ask the host for the current shared link if not yet assigned, or a private recovery code for your own absent seat after the safety interval. A failed connection after a successful exchange still reserves that seat. |
| Guest room closes or remote cleanup warning appears | Check LiveKit Cloud directly if termination could not be confirmed. Use a new meeting for subsequent sessions. |
| No observations | Check explicit permission, a usable camera, elapsed observation windows and snapshot freshness. Do not interpret missing scores as zero. |

The guest JWT is created only after a valid code exchange. It names one room and one participant, has a 90-second join lifetime, permits student camera and microphone publication and has no recording or room administration grant. The project key identifier is the token issuer. The signing secret remains on the host. Observation starts denied. Expiry alone does not end an established call. See [LiveKit token lifecycle and revocation](https://docs.livekit.io/frontends/reference/tokens-grants/). Issued codes and seat tokens are never written to observation snapshots by this integration. Derived research records stay in the existing `outputs/live_meetings` folder.

## Verification

From the repository root, the following commands are for development checks only.

```powershell
.\.venv\Scripts\python.exe -m pytest tests EngageGuard_Host/tests/test_host.py -o addopts=
.\.venv-livekit\Scripts\python.exe -m unittest EngageGuard_Host.tests.test_session -v
node --test tests/meeting_client.test.js
```

The tests exercise the original decision support and analyzer rules, the new Studio page, Windows DPAPI save/load/forget in a temporary profile, a real local HTTP code exchange with signed test JWTs, expiry and reuse, and room startup and shutdown with SDK doubles. Guest-handler tests exercise joining, camera independence, explicit permission grant, withdrawal and disconnection without accessing real devices. The frozen checkpoint was also verified in the existing scoring environment.

See [frontend verification](FRONTEND_VERIFICATION.md) for the redesigned interface, [final release report](FINAL_RELEASE_REPORT.md) for the closure checks and [known limitations](KNOWN_LIMITATIONS.md) for outstanding checks.

## Presentation and history

In the meeting, the signed instructor can choose **Share screen**. Students can choose **Focus on instructor**, select the camera or automatic presentation feed, enter fullscreen, and return to the grid. A new screen share automatically takes focus in Auto view. Use the people button for the roster and audio playback. **Observation off** opens the privacy panel. **Withdraw** stays beside the media controls when permission is active.

Open **Session history** in the sidebar to filter saved meetings, video replays and webcam batches. Select a session to inspect the rows and export CSV or JSON. New lifecycle records include failed starts and final outcomes. Older stopped snapshots have an unknown stop reason. Explicit in-room reference approvals persist per room and connection instance. Clearing the current workspace resets in-memory capture data. Deleting a finalized session in history requires explicit confirmation.

The launcher trusts the instructor’s Windows login. Anyone able to run programs as that Windows user can launch Studio. Give students a separate login when sharing the computer. A fresh browser tab opened directly on a Studio URL requires a launcher-issued ticket. The guest service exposes only its own routes.

From the project root in PowerShell, launch using either command:

    & ".\Start EngageGuard.cmd"
    .\.venv\Scripts\python.exe -m EngageGuard_Host.launch

End the meeting for everyone before closing the launcher window.

For local camera replay, visual measurements, sound warnings and activity review, see [behavioural analysis](BEHAVIOURAL_ANALYSIS.md), [Guard verification](GUARD_VERIFICATION.md) and the [phone checklist](DEMO_INSTRUCTIONS.md).
