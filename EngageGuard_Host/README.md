# EngageGuard Meeting Host

**Current application:** Double-click **Start EngageGuard.cmd** in the project root for Meetings, Session analytics and Live analytics. See the [application guide](../docs/APPLICATION.md) for setup, guest invitations and remote deployment. The material below documents the earlier standalone workflow. To open the original Tk utility for legacy testing, run meeting_host.py directly with the LiveKit environment.

Additive local Windows launcher for the existing LiveKit analyzer. No Claude-generated frontend files are replaced.

## Install and run

1. Stop any existing analyzer or static server (port 8765). Extract this ZIP into the EngageGuard repository root, keeping the `EngageGuard_Host` directory intact.
2. Double-click `EngageGuard_Host\Start_Host.cmd`, or run it from PowerShell. The existing `.venv-livekit` Python must have Tkinter available (the standard Windows Python installation includes it). The existing `.venv` and `.venv-geometry` environments, checkpoint, model assets and analyzer must already work.
3. Enter the LiveKit project WebSocket URL, API key and API secret. Select **Remember credentials on this Windows account**, then **Save profile** (or start the meeting). Future launches load the saved profile. **Forget saved profile** removes it. The encrypted profile lives at `%LOCALAPPDATA%\EngageGuard\host_profile.dpapi`; Windows DPAPI protects it for the current account. This is not a defence against malicious code running as that user. No secrets are written into this repository or supplied in command-line arguments.
4. Choose 2–4 participants, observation interval and duration. Leave the meeting page at `http://127.0.0.1:8765/` for a same-computer demo. Select **Start live meeting**. The existing analyzer verifies the checkpoint and connects before the invitation buttons enable. If connection fails, the host displays only the exception type and safe troubleshooting advice.
5. Copy each participant's distinct invitation and send it privately. The existing Meet frontend reads the URL fragment and pre-fills the token and WebSocket URL; participants do not need the API key or secret. The host copies private bearer links to the clipboard, clearing the current clipboard after 60 seconds if unchanged. Clipboard history/sync may retain copies; disable those Windows features before using sensitive invites. Invitations are valid for joining for 30 minutes from token creation, not a guarantee that the meeting disconnects at expiration.
6. Participants open the invitation, accept the adult-volunteer joining agreement, and join. Camera, microphone and observation permission remain separate. Only participants who explicitly grant permission can be analyzed, under the existing analyzer rules.
7. Run the existing Studio as usual; **Open Studio (if running)** opens port 8501. The host displays counts from the current analyzer snapshot, not inferred engagement scores. **Stop analyzer** cancels the analyzer and its local hosting; it does not revoke previously sent tokens or force guests out of LiveKit. Ask guests to leave. Closing the host also requests graceful analyzer shutdown.

## Other devices

Localhost invitations work only on the host computer. To join from different laptops/phones, host the *current Claude-generated Meet frontend and its required public assets* at a trusted HTTPS URL. Enter that full deployed URL in Meeting page, then start a new meeting. The analyzer remains on your laptop; only the public frontend needs to be hosted. The URL-fragment invitation contract from `meet_invites.py` must still be supported. Never deploy private host utilities, keys, checkpoints, virtual environments, participant records or Studio. Cross-device hosting and any extra build steps required by Claude's frontend are not included in this ZIP.

## Compatibility

Built against the recovered `EngageGuard_Claude_Handover.zip`: `livekit_analyzer.main_async(args)`, its existing stdout room/invitation format, and `meet_invites.py`. The add-on does not alter those files, the permission logic, prediction pipeline, model or redesigned frontend. If Claude changed the analyzer's invocation/printing contract or the browser invite fragment handler, this may need an adaptation. No actual current Claude output was supplied. The earlier network `TimeoutError` is not fixed by a launcher.

## Verification

Seven local tests pass: validation, invite and room parsing, ignoring untrusted output, graceful cancellation, natural completion, and sanitized exceptions. One Windows DPAPI round-trip test is provided but skipped on Linux. Tkinter initial state and minimum-size controls tested using a virtual display. Python syntax checked. LiveKit connectivity, real Windows DPAPI, Windows launcher execution and the new Claude frontend remain unverified. Test with consenting volunteers before demonstration.

## Uninstall

Stop the analyzer and choose Forget saved profile. Delete `EngageGuard_Host` if no longer needed. No existing repository files were changed by this add-on.
