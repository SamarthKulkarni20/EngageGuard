# EngageGuard Meet — Phase 42B

**Current application:** Double-click **Start EngageGuard.cmd** in the project root for Meetings, Session analytics and Live analytics. See the [application guide](docs/APPLICATION.md) for setup, guest invitations and remote deployment. The material below documents the earlier standalone workflow.

Transport-only meeting prototype. Extract the archive at the EngageGuard root. Existing app and model are not changed. The browser loads the pinned LiveKit JavaScript 2.26.2 SDK via jsDelivr. Internet access is required. The Python token helper uses the installed livekit-api package (2.0.1 in the verified probe). No API credentials are embedded in the browser assets.

## Local two-profile test
Run `powershell -NoProfile -ExecutionPolicy Bypass -File .\start_meet.ps1` from the project root. The bypass applies only to this script invocation. Enter rotated project credentials at the prompts. Copy the generated P01 and P02 invitation links privately, open one in a normal browser window and the other in an InPrivate window. Confirm adult-volunteer agreement, then join. Camera and microphone default off. Enable the camera in one profile at a time if the webcam cannot be shared. Use headphones or keep microphones muted to avoid feedback. The observation permission is optional and initially denied; toggling it changes a participant attribute, not an actual analysis process. Withdrawing disables the camera, and failures cause a disconnect. Disconnecting or refreshing requires a new join action. The page strips token fragments from the address bar after loading; invitations must still be kept private. Do not send terminal lines containing links or credentials.

## Remote devices (after local verification)
Deploy only the three files in `meet/` to a trusted static HTTPS host (e.g. GitHub Pages). Do not upload the project root, credential files, invitation URLs, or research data. Then run `powershell -NoProfile -ExecutionPolicy Bypass -File .\start_meet.ps1 -Base 'https://YOUR-HOST/YOUR-PAGE/' -Participants 2`. Send each adult volunteer a distinct private link. No local HTTP server is needed for a hosted page. The local test link cannot be used on another device. This is not a native Zoom client; media routes through LiveKit Cloud. No recording or analysis is implemented by this phase. Actual network/browser and consent-state behavior must be tested in a live room before the analyzer is connected.

## Acceptance checklist
Two distinct identities; video visible in the other profile; mic toggle; optional observation permission visible in both rosters; withdrawal camera off and permission denied; leave removes tile. Report pass/fail only, not tokens. Do not use any non-consenting participant or DAiSEE video in the meeting.

## Next integration contract
Future analyzer must use participant identity and camera track SID; only process after explicit permission and live camera state, and cancel/purge active windows on withdrawal, mute, disconnect, or identity/track change. Missing/invalid permissions default to deny. Never infer consent from camera state alone. Attribute events alone are not evidence that the later analyzer has enforced withdrawal. The current interface does not claim active analysis, and no raw video or derived observations are saved by this page.
