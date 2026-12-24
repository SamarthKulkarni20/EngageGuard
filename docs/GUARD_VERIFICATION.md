# Guard verification

20 December 2026 · Instructor Studio and the managed meeting page

## What the phone archive establishes

A read-only check of the supplied session confirmed permission grant, three completed camera windows, withdrawal and an empty Guard array. The earlier client had independent checkboxes for keyboard counts and microphone warnings. The archive recorded only accepted qualifying reports. It lacks checkbox states, microphone readiness, browser capabilities, attempted deliveries and acknowledgement failures. **The cause of the empty array cannot be recovered.** No historical record was changed. Observation permission alone does not activate either option.

The earlier keyboard handler listened only for keydown and did not filter editable inputs. Guard lacked a live sound meter. Reports had no client identifier or retry acknowledgement. The receiver checked permission before awaiting the body but did not repeat the check afterwards. An exhausted Windows snapshot sharing retry could return normally, allowing a receipt without a confirmed write. Event association used the transport SID while observations used the connection instance. Review was inside history and reports were easy to miss among connection logs.

## Current path

1. A managed `POST /join` returns a private per-admission `X-Guard-Session` header only for a student. A replacement admission rotates the key. The private instructor and observer have no reporting channel. Observation starts denied.
2. Granting permission creates an opaque random generation identifier alongside the LiveKit consent attribute. It identifies the permission interval and contains no measurement or opt-in state. Each optional control starts disabled. The page reports status separately from activity. Heartbeats refresh each channel every 15 seconds while permission remains valid. A status older than 35 seconds loses its active lease. No synthetic keyboard or sound entries are created.
3. `POST /guard` requires an allowed origin, JSON within 512 bytes, a valid admission header, a live room and a current consenting seat. The host checks the admission, instance, generation and permission again after reading the body. The first valid request binds the admission to the current participant SID. Channel revisions reject reordered status updates and previous opt-ins. An activity request must match a current active or delivery-failed reporting channel.
4. The receiver validates an exact field set and integer measurement ranges, limits each seat and category to one new report per four seconds, and caps the room at 4,000 reports. A random 128-bit event ID is reused for up to three attempts. Requests time out after three seconds with 0.5 and 1 second retry delays. The application does not keep an offline backlog. Replaying an identical accepted ID returns the original acknowledgement. A changed payload with that ID is rejected.
5. The host adds a UTC receipt time, room, seat, pseudonymous connection instance, category, aggregate value, threshold, explanation and initial review status. The client requires the matching `X-Guard-Ack` response. The host acknowledges an activity only after atomic snapshot replacement. A write failure rolls back the in-memory append, returns HTTP 503 and permits retry. Status acknowledgements confirm the in-memory revision. The normal snapshot loop persists status separately.
6. Withdrawal aborts retries and clears queued counts, the analyser, local playback and the two opt-ins. The observer invalidates camera work. Leaving, a track replacement or a permission change cannot silently reactivate an old reporting channel. On connection interruption the meeting page leaves and requires a valid invitation and fresh permission. A confirmed report from before withdrawal remains in history. A request accepted before a stop reaches the host cannot be recalled.

## Student controls and privacy

**Keyboard.** The page counts non-repeated keydowns while visible. It excludes text inputs, passwords, names, invitation fields, numeric controls, text areas, selects, private fields and editable regions. It does not read a key, code, string, clipboard or operating-system keyboard stream. A dedicated empty pad counts supported insertion and deletion edits for touch keyboards. Its keydown is excluded. Cancelable `beforeinput` is prevented, and the `input` fallback clears the field without reading it. Paste, drop, cut, composition and repeat activity are excluded. The separate local check never contributes to a report. Keyboard controls count actions received by this page only. A reported interval is five seconds under normal scheduling and is capped at 1,000. The counter shows local activity since enabling. A count can be lost during withdrawal or an extended outage.

**Microphone.** Enable meeting audio input first, then explicitly opt into warnings. Guard connects the existing live microphone track to a Web Audio analyser on a user gesture. It does not seek separate microphone access, send PCM, attach a recorder or subscribe the observer to audio. The meeting itself still transports enabled audio through LiveKit. Student replay uses only the local video track and is limited to 30 seconds.

The student sees dBFS, the chosen threshold, monitoring state, progress toward five seconds and delivery confirmation. Each 250 ms tick samples the analyser buffer, computes `10 log10(mean(x²))` and clears that buffer. This is equivalent to `20 log10(RMS)` relative to unit amplitude. Silence or a non-finite sample breaks the run. The default threshold is −30 dBFS. An integer from −80 through −5 is allowed. Equality qualifies. Five seconds of consecutive qualifying readings triggers one warning containing the rounded current RMS level in dBFS and the threshold. Continuous sound can generate another warning after five more seconds. This is sampled loudness, not a calibrated room measurement. The analyser does not classify speech or sound sources.

A threshold edit, timer gap over 500 ms, hidden page, muted input or suspended context resets progress. A blocked context offers **Resume monitoring**. An ended, disabled or replaced meeting track closes the graph and requires re-enabling. Source nodes and track listeners are released on reset. Browser audio processing and mobile power policies can alter readings.

| State | Meaning and response |
| --- | --- |
| Disabled | The channel is off. Grant observation and choose that specific measurement if desired. |
| Awaiting permission | Enable the microphone or complete the browser prompt and resume. |
| Active | The student client is monitoring. Check delivery separately. |
| Temporarily unavailable | Return to the tab, check the track and threshold, then resume or opt in again. |
| Unsupported | The required browser capability is absent. Use the local edit check for keyboard compatibility. |
| Delivery failed | Receipt is unconfirmed. Check connectivity. A later confirmed report can clear the warning. |
| Disconnected | The participant left or the status lease expired. Rejoin if necessary. |

Unknown indicates missing status, including old archives. During a total network outage the instructor cannot receive a failure message. A stale heartbeat then indicates loss of contact. Monitoring is self-reported and cannot independently verify a participant's actions.

## Instructor review and verification

**Live analytics** shows the newest observation per connection, delivered keyboard total, sound warning count, last warning UTC and current Guard state. The newest eight reports appear above the tabs. An unacknowledged sound warning remains visible even when newer keyboard counts arrive. Choose a pending report and **Acknowledge** or **Mark activity reviewed**. Acknowledgement keeps the item open. Review closes it. **Observed sessions** provides the complete timeline, status history summary, report CSV, observation CSV and combined JSON. The review overlay is written by event ID separately from the analyzer snapshot. Legacy events keep their deterministic review keys. Historical records without instance mapping are not assigned to a new occupant.

| Evidence | Outcome |
| --- | --- |
| Browser-handler tests | Consent, rejoin, sensitive fields, input fallback, repeat suppression, acknowledgement loss, bounded retries, unsupported states, generated RMS boundaries, mute, replacement, suspension and cleanup passed. |
| Local mobile-sized Chromium | 390 × 844 viewport. One hardware-style keydown and one pad edit produced a count of two. The local check was excluded. A brief generated tone reset without warning. A sustained tone produced one acknowledged warning. Withdrawal removed video replay and stopped reports. |
| Managed service | Origin and admission checks, strict schema, re-grant and seat replacement, stale lease, duplicate IDs, rate limit, capacity, disk failure and lifecycle tests passed. |
| Real LiveKit Cloud and configured ngrok | The public readiness probe succeeded. Browsers used the managed loopback invitation and real Cloud media with generated sources. Three reports across both categories came from the consenting connection only. The live review, downloaded JSON, final state and independent Studio reopen were verified. |
| Physical phone | The supplied earlier session is the only physical evidence in this pass. Separate Guard activation, deliberate blinking, mobile microphone behaviour and the updated remote workflow await the [phone check](DEMO_INSTRUCTIONS.md). |

The browser mechanisms follow the [W3C Input Events specification](https://www.w3.org/TR/input-events-2/) and [Web Audio specification](https://www.w3.org/TR/webaudio-1.0/). See also [MDN on cancelable and missing beforeinput events](https://developer.mozilla.org/en-US/docs/Web/API/Element/beforeinput_event) and [MDN on time-domain samples](https://developer.mozilla.org/en-US/docs/Web/API/AnalyserNode/getFloatTimeDomainData). The cadence, thresholds and state machine are application choices.
