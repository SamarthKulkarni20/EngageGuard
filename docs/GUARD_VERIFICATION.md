# Guard monitoring and verification

26 December 2026 · [Final verification](FINAL_RELEASE_REPORT.md) · [Phone check](DEMO_INSTRUCTIONS.md)

## Consent and scope

The student joins with devices and observation off. **Observation off** opens a disclosure describing the visual score, pose, movement, meeting-only input counts, microphone-level warnings and page visibility. **Allow observation** starts all available components together. The separate adult-volunteer join agreement never grants observation. Camera and microphone controls remain independent. Permission does not open either device. A missing or disabled device leaves its own measurements unavailable. A live replacement microphone is attached automatically while permission remains current. Browser audio restrictions may require **Resume monitoring**.

**Withdraw** is available on the call bar. It aborts Guard requests, clears unsent events, edit state, native pad buffers, the audio graph and replay, revokes permission and switches off the camera. The meeting microphone remains under the student's control. The host invalidates queued camera work and checks consent again before accepting in-flight results. Withdrawal leaves earlier accepted events, scores and reviews intact. A terminal disconnect and fresh admission require a new grant. Page visibility, sound and keyboard events are context only. None enter the frozen model, prove cheating or establish disengagement.

## Temporary interruptions

**Reconnecting…** means the existing LiveKit room is attempting recovery. Stay on the meeting page. The guest uses the SDK retry policy with at most 20 retry decisions and a 75-second recovery timer. No invitation is redeemed again. A matching room, participant identity, participant session ID and still-confirmed grant keep observation active. If the SDK replaces the participant session, the old Guard binding cannot transfer. Use the host’s recovery invitation and grant observation again.

Withdrawal during a signal interruption clears pending reports immediately and stops the local camera track. The client automatically confirms denial with the server after recovery. If denial cannot be confirmed the client disconnects. The host cannot receive an offline change instantly. Browser timer suspension can delay recovery. A temporary host observer interruption pauses analysis, invalidates pending windows and prevents new admissions until the authoritative participant list returns. The observer also has a 75-second recovery limit. The host checks the resumed roster against LiveKit and refreshes the observer connection if the seats, participant sessions or permission attributes disagree. Guest credentials stay unchanged. Only active SDK participant attributes can authorise observation.

## Delivery and attribution

1. Each managed student admission receives its own reporting header. Instructor and observer connections have no student reporting channel. Replacement rotates the admission. Every grant gets a fresh opaque identifier verified against the participant's LiveKit attributes.
2. The host validates origin, a JSON body limited to 512 bytes, admission, live seat, permission, connection instance, grant, revision, exact fields and numeric ranges. It repeats the consent and identity checks after reading the request. Channel heartbeats normally run every 15 seconds. An active lease expires after 35 seconds without renewal. Stale status never proves absence.
3. Each event has a random ID. An ambiguous delivery retries the same ID up to three attempts, each bounded at three seconds with 0.5 and 1 second backoffs. Reusing an ID with a different payload fails. The server acknowledges after replacing the local snapshot. A failed write rolls back the event. A status receipt confirms the channel revision in memory. The normal snapshot loop persists status.
4. Keyboard and sound each allow one new report per seat per four seconds. Visibility allows rapid pairs, with a maximum of 30 new reports per seat per ten seconds. The shared 4,000-event room cap still applies. A browser can lose an unacknowledged measurement during an extended outage. An accepted event may survive a lost receipt.

## Meeting keyboard

**Keyboard.** After unified permission, Guard counts two types of activity while the meeting is visible.

- A non-repeated, non-composing keydown on a meeting control is one keydown. The handler is attached to the meeting section. Text fields, both pads, the lobby, private and editable regions, select controls and numeric inputs are excluded. The browser cannot reliably identify physical hardware.
- A pad edit counts from a native input event. The preceding `beforeinput` can provide a missing operation type. A cancelled proposal adds nothing. Pad keydowns never add to control counts. Native editing keeps the caret and context for prediction, replacement, selection and deletion. During IME composition the client matches `compositionupdate` and `input` by order, counting the larger of the two cumulative counts. A long composition reports activity before it ends. The explicit `insertFromComposition` commit echo in the same event-loop task is suppressed. Immediately following ordinary text and replacements still count.

The handler never inspects key identity, field contents, event text, clipboard contents or a selection. It blocks paste, copy, cut and drag transfers. Text is visible only in the native field while focused. The client clears it on blur, page hiding, withdrawal or final cleanup. It never stores, logs or transmits the text. **Check keyboard locally** follows the same edit logic and stays separate from reporting.

Each nonempty five-second interval sends one `keyboard_count` event with the total `value` and integer `edit_count` from zero through that total. The host validates the split, includes it in duplicate checks and derives `keydown_count`. The interval cap remains 1,000 actions. Older totals retain an unknown split. The client shows cumulative local counters since enabling. Acknowledgement applies to delivered intervals only.

Browsers can split a correction into separate deletion and insertion operations, combine a whole word, omit changes, or finish a cancelled composition after interim edits. A delayed commit can be indistinguishable from another edit. A composition can span several edits, including provisional changes later discarded by the keyboard. Use the totals as browser activity evidence only.

## Microphone level

An analyser samples the current meeting microphone track. Guard makes no separate microphone request, sends no audio and records no waveform. Enabled meeting audio still travels through LiveKit. Camera replay is a separate, optional, video-only local recording limited to 30 seconds.

The student sees dBFS, the chosen threshold, monitoring state, progress toward five seconds and delivery confirmation. Each 250 ms tick samples the analyser buffer, computes `10 log10(mean(x²))` and clears that buffer. This is equivalent to `20 log10(RMS)` relative to unit amplitude. Silence or a non-finite sample breaks the run. The default threshold is −30 dBFS. An integer from −80 through −5 is allowed. Equality qualifies. Five seconds of consecutive qualifying readings triggers one warning containing the rounded current RMS level in dBFS and the threshold. Continuous sound can generate another warning after five more seconds. This is sampled loudness, not a calibrated room measurement. The analyser does not classify speech or sound sources.

A threshold change, timer gap over 500 ms, hidden document, muted input or suspended audio context resets the run. An ended, disabled or replaced track releases the graph and clears the buffer. An unsupported sensor remains unavailable. Browser processing and device power policies affect readings. Use a comfortable level during testing.

## Page visibility

Guard listens to the Page Visibility API for this meeting document. It reads no other page, application, destination, history or messages. Hiding the page can mean a tab switch, lock screen or other browser or device behaviour.

- A `hidden` event starts an interval. A `returned` event refers to the same random absence ID on the same participant connection, grant and channel revision. These two actions each count as one transition. A repeated notification of the same state does not count again.
- The student can set a sustained-absence limit from 1 to 3,600 seconds. The default is 30. Each interval uses the setting at its start. A `sustained_absence` event is sent at most once, on a qualifying timer tick or when the document returns after timer suspension. This warning is separate from the transition count.
- `observed_ms` is the device timestamp in Unix milliseconds. `at` is the host's UTC receipt time. Elapsed time uses the browser monotonic clock. If it disagrees with wall time by more than one second, moves backwards or exceeds 24 hours, the duration is unknown. A missing endpoint, reset or new admission never supplies an inferred return. A warning preserves its own observed duration without extending or closing the interval.
- Visibility reports use a bounded, ordered, in-memory queue. Retries can resume at a heartbeat or a browser online notification during the same grant. The queue reserves space for a complete sequence before starting a new one. If full, the client indicates missed intervals. Suspension can delay delivery. Page termination can prevent delivery altogether.
- Time away and longest absence use only paired returns with a measured duration. Open or uncertain intervals are counted separately. A dash or null indicates missing evidence. Reports do not infer attention or work outside the page.

## Reading and reviewing reports

**Live analytics** shows permission, available channels, camera state and delivered totals per connection. It shows the latest eight Guard events and calls out outstanding sound or absence warnings. **Acknowledge** keeps a report open. **Mark activity reviewed** closes it. Review status is stored by event ID separately from the camera snapshot so an observer refresh cannot overwrite it.

**Session history → Guard activity** shows the timeline and per-connection totals. Guard CSV has one row per accepted event, plus repeated `connection_` summary columns. Use one summary per connection when aggregating the file. Session JSON includes `guard_events`, `guard_status` and derived `guard_summary` where available. Observation CSV remains a separate series of camera windows. Older combined keyboard counts stay readable without fabricated splits, timestamps or visibility data.

The supplied five-window archive predated the correction and recorded a previously active keyboard channel with no accepted keyboard events. The archive cannot identify which events a particular keyboard emitted. The [release report](FINAL_RELEASE_REPORT.md) distinguishes browser simulation, real network transport and outstanding handset checks.
