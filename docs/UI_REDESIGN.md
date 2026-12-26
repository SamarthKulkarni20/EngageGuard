# EngageGuard interface redesign

25 December 2026 · Instructor Studio and Meet · [Verification record](FRONTEND_VERIFICATION.md)

## What changed

A review of the four working Studio routes and the guest client identified three places where an ordinary task took more effort than necessary. At 1280 × 720, setup diagnostics pushed **Start meeting** off screen. Several tables put the latest result, raw sampling data and activity in one wide row. On a phone, the permission explanation and video competed for space, and the old landscape presentation lost the bottom of the slide. These findings came from a browser walkthrough. No user interviews or measured task-time study took place.

The redesign keeps the local Streamlit host, Windows credential editor and small HTML guest client. This preserves the existing admission and media boundaries and avoids adding another web service, build tool or runtime package.

## Navigation and tasks

| Destination | What appears first | What opens on demand |
| --- | --- | --- |
| Meetings | Capacity, duration, observation interval and one start action | Connection settings, network test, provider details and advanced options |
| Active meeting | Remaining time, seats, permission count, observations, presenter entry, analytics and end action | Invitation rotation, revocation, seat recovery and connection diagnostics |
| Live analytics | Presence, permissions, scored windows, distribution, trend, head movement and Guard activity | Participant details, trends, all observations, ranked review, fixed references and diagnostic records |
| Session history | Source and dated session selectors, duration or last observed endpoint, participants, scored count, open reports and exports | Guard review, detailed records, reference inspection and confirmed deletion |
| Local analysis | Recording, Webcam and Sample modes | File upload or local path, capture settings, results, references, evidence and in-memory data controls |

**Meeting lifecycle.** Saved settings yield a single configuration indicator. A network test is explicit. Startup checks still run when creating a meeting. While connecting, the host can cancel. A stale snapshot withholds invitations. Loss of remote access exposes reconnect, and an interrupted meeting provides recovery guidance. Closing requires confirmation. The last meeting remains accessible after shutdown.

**Review.** Current state and the last completed score have separate columns. An earlier score cannot override missing permission or camera status. The participant view shows coverage, review items, movement, reported activity and the observed score sequence. A dash means unavailable. Scores are uncalibrated review cues. The fixed threshold, ranked 20% review queue and Guard review decisions have distinct meanings. Separate notices count sound and page absence warnings awaiting acknowledgement. Each event row identifies its participant, category, timestamp, measurement and review state. Acknowledgement leaves a report open. Review closes it. The combined JSON includes the saved decisions.

**Local media.** Uploaded recordings use a temporary file for the existing decoder. A path on the host avoids copying. Permission must be confirmed for the selected participant, source and input. A synthetic sample remains separate from user records and cannot be exported or approved. A model score requires 24 of 32 valid single-face samples. Independently observed visual measurements may still be available when the score is missing.

**Meet.** The entry screen states that devices start off. A link fills the invitation without leaving the code in the visible form. Manual entry and changing a code remain available. The adult-volunteer confirmation is mandatory. The roster and observation controls open separately. Students can join without granting observation. **Allow observation** enables every available component without changing device switches. The student can adjust the sound and absence settings or use local camera replay. The withdrawal action remains on the call bar and turns off the camera. A new signed instructor screen share takes focus in Auto view. The user can return to the grid or pin the camera. Fullscreen uses the browser API with a viewport fallback.

## Observation feedback

The session preview recomputes timing, gaps, duration and seats as settings change. A ring represents the scheduled fraction of each interval spent sampling. Live and saved observations mark the 24-sample minimum on a coverage bar. The new observation example shows a missed-face explanation alongside partial head movement. See [the measurement rules](BEHAVIOURAL_ANALYSIS.md).

### Analytics after physical testing

Live analytics, completed reports, saved sessions and local results share the same distribution and threshold chart. Choose the overall view or an individual connection when several are available. Each permitted completed window counts once. Missing scores break a line and appear below the axis. Opt-outs do not create observations. The blank recording example demonstrates the fully insufficient case.

The participant summary separates the last camera status, completed assessments, elevated windows, ranked queue and Guard reports. Historic eye fields remain in saved records and exports. Standard views omit individual eye statistics. New production runs skip separate blink processing. The original predictor still uses all 52 coefficients.

## Design system

- Violet and teal headers, a smiling camera and a speech bubble give the entry screens a shared visual identity. Lavender, mint, blue and peach cards separate live totals. Subtle entrance transitions respect reduced-motion preferences. The call view keeps the dark presentation surface and highlights a speaking microphone using meeting state.

- The open-book symbol, indigo primary action, navy stage and teal status cues connect Studio and Meet. Slate text uses a pale neutral background. Amber conveys review and access warnings. Text accompanies the colour cues.
- Segoe UI and system fallbacks keep text local. Section headings, 14–16 px body text, modest corner radii and a small spacing scale separate actions from supporting copy. A bounded Studio width avoids stretching forms across large displays.
- Studio uses native Streamlit controls, Material symbols and shared rendering helpers in `engageguard_ready/`. The private settings dialog uses Tk. Previously saved keys and secrets stay out of editable values. Blank secret fields retain the saved credentials.
- Meet uses local SVG paths, native checkboxes and buttons, visible focus styling, labelled controls and Escape handling for drawers. Its video stage fits the dynamic viewport between call controls. Presentation video uses `object-fit: contain` and can have margins when aspect ratios differ. Secondary panels scroll independently.
- The former separate refined Studio package and unused Meet stylesheet had no active references. The active styles live in `.streamlit/config.toml`, `engageguard_ready/ready.css` and `meet/meet.css`. The existing `meet/ready.js` handles the icon set, panels, compatibility checks and fullscreen. The original meeting and sensor handlers remain in `meet/meet.js`.

## Local visual evidence

The earlier visual comparison remains available on the demonstration laptop in `docs/ui_redesign/before/` (51 captures) and `docs/ui_redesign/after/` (61 captures). These generated files stay outside the proposed source release. They show synthetic data and predate the keyboard correction. The [frontend checks](FRONTEND_VERIFICATION.md) explain the setup.

Use matching filenames in the two folders to compare `home-1280x720.png`, `live-1366x768.png`, `analytics-1366x768.png`, `history-1366x768.png`, `analysis-1366x768.png`, `join-390x844.png`, `room-360x800.png`, `fullscreen-844x390.png` and `permission-390x844.png`. In the after folder, `observations-1366x768.png`, `report-1366x768.png`, `history-768x1024.png`, `sample-1366x768.png` and `unavailable-1366x768.png` cover observation quality and distributions.
