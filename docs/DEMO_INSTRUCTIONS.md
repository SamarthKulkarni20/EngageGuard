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

1. Check the compact status strip at the top of **Meetings** (optionally click **Test connection** before students join).
2. Under **Host a meeting**, choose:
   - **Student seats:** `2`, `3`, or `4`
   - **Duration (minutes):** e.g., `15`
   - **Observation interval (seconds):** e.g., `60` (or `15`–`30` for a quick live demo)
3. Click **Start meeting**. Wait while EngageGuard automatically:
   - Opens the guest gateway (`127.0.0.1:8765`),
   - Verifies the frozen model checkpoint,
   - Starts the configured public tunnel and verifies `<public-url>/health` (for Quick Tunnel, discovers the assigned URL automatically),
   - Connects the LiveKit observer.
4. Once **Observer connected** appears:
   - Click **Enter as instructor** (keep this private — only the instructor gets screen sharing).
   - Copy the **Shared student invitation** using the copy icon on the URL box and share it only with invited adult volunteers.
5. Students open the link, optionally enter a display name, confirm the adult-volunteer agreement, and click **Join meeting**.
   - On a free ngrok dev domain, first-time visitors click **Visit Site** once on ngrok's browser notice.
   - Camera, microphone, and observation permission all start **OFF**.
   - Observation, **Record my camera** (up to 30s local-only replay), meeting-page key counts, and 5-second sustained mic warnings are all independently opt-in.

---

## One-minute phone acceptance

Use a private two-seat meeting at the **15-second** interval. Have one consenting adult use the phone and leave the second browser opted out. The laptop should show **Live analytics**.

1. Open the shared link on the phone. Join, enable the front camera, grant observation and separately enable keyboard counts. Keep one face centred and well lit. During a capturing window blink slowly twice, turn slightly and return to centre.
2. Tap **On-screen keyboard activity** and make three edits. Compare the phone counter with the delivered count after five seconds. The separate local check is excluded. Enable the meeting microphone, opt into sound warnings and choose a threshold above the quiet level. Use a comfortable, steady non-speech sound that keeps the meter above threshold for six seconds.
3. Check **Count delivered**, **Warning delivered** and the instructor timeline. Note the received and usable frames, valid eye time, effective Hz, sampled blinks and movement. Record any misses. Two deliberate blinks are a comparison, never a required model result.
4. Withdraw observation. Confirm camera and Guard collection stop. Check that no further reports arrive and the opted-out connection has none. Acknowledge and review one report. End for everyone, reopen **Observed sessions** and verify the exported JSON contains the reviewed report.

If the counter stays at zero, try **Check keyboard locally**. If the microphone is unavailable, check the meeting microphone permission and tap **Resume monitoring**. Avoid raising sound volume to trigger a warning. Lower the threshold if appropriate and wait for a new five-second interval. A warning describes the measured signal only.

## Reviewing results and ending cleanly

Open **Live analytics** to see the latest window per connection and the recent Guard timeline. A blank score means the observation was unavailable. Look at the frame and face coverage before interpreting the result. The dashboard's **Review** cue is a prompt for a person to inspect context.

Choose **End meeting**, then **End for everyone**. Wait for shutdown confirmation. If remote cleanup is uncertain, check the room in the LiveKit dashboard. **Observed sessions** provides a complete timeline, review controls, an observation CSV, a separate Guard CSV when available and the combined JSON. Close the launcher after the meeting ends.

For the measured benchmark, current verification scope and technical limits, see [final verification](FINAL_SYSTEM_VERIFICATION.md) and [known limitations](KNOWN_LIMITATIONS.md).
