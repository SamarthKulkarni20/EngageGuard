# EngageGuard Everyday Demo Instructions

After completing [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md) once, no terminals, manual tunnel commands, URL edits, or repeated credential entries are needed.

---

## Everyday startup (single click)

1. Double-click **Start EngageGuard.cmd** in `C:\Users\user\Desktop\EngageGuard` (or run from PowerShell):
   ```powershell
   Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
   & '.\Start EngageGuard.cmd'
   ```
2. Leave the single launcher window open while working. EngageGuard verifies environments, model assets, and ports, starts Instructor Studio on `http://127.0.0.1:8541`, and opens **Meetings** with a fresh single-use ticket.
   - If Studio is already running, double-clicking **Start EngageGuard.cmd** opens a fresh authenticated tab instead of starting a duplicate server.

---

## Hosting a demo meeting

1. Open **Meetings**. **Configured** means the profile is saved. Use **Connection settings → Test connection** to run a network check. Local access only limits invitations to this computer.
2. In **New meeting**, choose two to four student seats, the duration in minutes and the observation interval in seconds. Use 15 seconds for a quick demonstration.
3. Choose **Start meeting** and wait for the shared invitation. Keep Studio open.
4. Choose **Enter as instructor**. Keep this link private. Use the copy icon on **Shared student invitation** and share it only with invited adult volunteers. **Manage invitations** provides replacement and revocation controls.
5. Students open the link, optionally enter a display name, confirm the adult-volunteer agreement, and click **Join meeting**.
   - On a free ngrok dev domain, wait for ngrok's first-visit notice and click **Visit Site** if it appears. A 503 or timeout before the lobby opens indicates an access problem. Check the host connection and reopen the original invitation in a new tab.
   - Camera, microphone, and observation permission all start **OFF**.
   - Open **Observation off**, read the disclosure and choose **Allow observation**. Check keyboard and visibility status while keeping the camera and microphone off. They should be available in a supported browser. The two device-dependent measurements should show unavailable. Enabling a device later automatically makes its monitoring available. **Camera replay** is an optional local recording lasting up to 30 seconds.
   - A new screen share takes focus automatically. Select **Camera** to stay with the instructor’s camera. The people button opens the roster. Use **Withdraw** to stop observation and switch the camera off.

---

## Short phone acceptance

Use a private two-seat meeting at the **15-second** interval. Have one consenting adult use the phone and leave the second browser opted out. The laptop should show **Live analytics**.

1. Open the shared link on the phone. Join and select **Allow observation**. Enable the front camera using its usual control. Confirm the meeting has permission to use it. Keep the meeting visible, centre one face and angle bright light away from the glasses. During collection, turn slightly and return to centre.
2. Tap **On-screen keyboard activity**. Type letters continuously for ten seconds. Switch to digits and back, delete, then try a suggestion, autocorrection and a composed word if supported. Check that the caret and focus remain stable. Use disposable test input. Record only counts and whether the counter responded. A composition may count multiple edits while typing. Compare **Pad edits** and **Keydowns** with all delivered intervals after five seconds. The local keyboard check must leave those totals unchanged. On a laptop also test typing and deletion in the pad, then focus a meeting button and press Shift once. Only that last action should add a control keydown.
3. Enable the meeting microphone and choose a threshold above the quiet level. Use a comfortable, steady non-speech sound that keeps the meter above threshold for six seconds.
4. Check **Count delivered**, **Warning delivered** and the instructor timeline. Compare occupied camera slots with usable samples and check head movement. Repeat with the light to one side, keeping the device and connection steady. Record any video freezes or reflection changes.
5. Under **Observation on**, set the absence warning to 5 seconds. Hide the meeting page briefly, return, then hide it for about eight seconds. Return and check both pairs of transitions and a single sustained warning. Browser suspension may delay delivery. Only completed intervals count towards time away. Restore the default of 30 seconds. Use the activity as context only.
6. Switch to another application for 30–60 seconds and return. Keep the meeting page open. Check for a return event, reported time and continued permission. Test a short network change. Wait for **Reconnecting…** to clear and verify the same connection without another invitation. If the OS discarded the page or a session was replaced, use the private recovery invitation and grant again.
7. Withdraw observation during a brief interruption or while a measurement is pending. Confirm camera and Guard collection stop. Check that no further reports arrive and the opted-out connection has none. Acknowledge and review one report. End for everyone, reopen **Session history** and compare Guard CSV and session JSON for the same reviewed report, edit count, keydown count, visibility changes and durations. Compare the observation CSV with the timeline. Keep exports private.

If the counter stays at zero, try **Check keyboard locally**. If the microphone is unavailable, check the meeting microphone permission and tap **Resume monitoring**. Avoid raising sound volume to trigger a warning. Lower the threshold if appropriate and wait for a new five-second interval. A warning describes the measured signal only.

## Reviewing results and ending cleanly

Open **Live analytics** to compare the distribution and trend for all participants or one connection. Crosses mark unavailable windows. The score line breaks at missing observations. Check Guard reports separately. A dash in the score column means the observation was unavailable. Open **Participant details** and look at frame and face coverage before interpreting the result. The dashboard's **Review** cue is a prompt for a person to inspect context. Experimental **Personal references** are kept collapsed under **Advanced analysis (experimental): Personal references** and require at least 10 manually approved scored windows while a meeting is active (never fabricated or backdated for ended meetings).

Return to **Meetings** and choose **End meeting**, then **End for everyone**. Wait for shutdown confirmation. If remote cleanup is uncertain, check the room in the LiveKit dashboard. **Session history** provides the **Guard activity** tab, review controls, an observation CSV, a separate Guard CSV when available and the combined JSON. Close the launcher after the meeting ends.

For the release evidence and device limitations, see the [final report](FINAL_RELEASE_REPORT.md) and [known limitations](KNOWN_LIMITATIONS.md).
