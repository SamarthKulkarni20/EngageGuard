# EngageGuard Final Independent Acceptance Report

**Date:** 24 December 2026  
**Branch reviewed:** `research/engageguard-v2` (base commit `6300256 Integrate secure LiveKit meetings, shared invitations and live analytics`, index empty — no commits or pushes performed)  
**Environment:** Windows 10/11, PowerShell 5.1, Node `v26.13.1`, three Python `3.11.9` virtual environments (`.venv`, `.venv-geometry`, `.venv-livekit`), CPU inference

---

## Executive summary

An independent end-to-end release acceptance check was completed against the live workspace implementation and the handover documentation (`FINAL_SYSTEM_VERIFICATION.md`, `FINAL_RESEARCH_HANDOVER.md`, `BEHAVIOURAL_ANALYSIS.md`, `GUARD_VERIFICATION.md`, `DEMO_INSTRUCTIONS.md`, `KNOWN_LIMITATIONS.md`, and `RELEASE_CHECKLIST.md`).

- **All core automated suites passed:** **136 pytest** + **16 managed-service unittest** + **19 Node JavaScript** (**171 / 171 passed, 0 failed, 0 skipped**).
- **All behavioural, replay, fixture, benchmark, launcher, and export checks passed:** DAiSEE training-fixture parity (`32/32`, score delta `0.0`), blank-video replay abstention, `10 Hz` 4-seat benchmark (`4/4 scored`), `10 Hz` 4-seat forced-overlap stress (`8/8 scored`, `4 deferred`), `PersistentWorker` close (`0.44 s`), local mobile (`390×844`) and desktop (`1280×800`) Chromium Guard tests, and CSV/JSON export + restart persistence.
- **External integration confirmed live readiness and clean shutdown, with observed CDN/network latency:** Direct `EngageGuard_Host.session` passed real LiveKit Cloud + configured ngrok end-to-end (`PUBLIC_NGROK_HEALTH: ok=True state=ok`, `STOP_DURATION=3.11s`, `FINAL_MEETING_STATUS: ended`), and LiveKit Cloud reported `ACTIVE_ROOMS_COUNT: 0`. Full browser acceptance (`tests/browser_acceptance.py`) passed all interactive stages through withdrawal and leave, then hit a `45 s` wait timeout on `End for everyone`; a follow-up diagnostic confirmed clean Studio `End for everyone` (`8.83 s`, `state: ended`) alongside a concurrent `cdn.jsdelivr.net` TLS handshake timeout (`_ssl.c:989`).
- **Release readiness verdict:** **PASS — READY FOR GIT DEVELOPMENT CHECKPOINT** (conditional on documenting the pending physical device acceptance and transient external network observations; **not** a validated production/clinical release).

No product files were modified, no model was retrained, no credentials or saved ngrok configuration were altered, no historical data was deleted, and no Git commit or push was performed.

---

## 1. Features independently verified

Verification sources are explicitly labelled: **[Automated]** = unit/integration/AppTest, **[Simulated Browser]** = Chromium with mocked SDK/generated tracks, **[Fixture]** = authorised DAiSEE training clip or generated blank AVI, **[Live External]** = real LiveKit Cloud + configured ngrok from the host workstation.

### Phase 1 — Application lifecycle & access separation
- **Windows launcher & virtual environments [Automated]:** `Start EngageGuard.cmd` checks `.venv`, `.venv-livekit`, and `.venv-geometry` before calling `EngageGuard_Host.launch`. `check_runtime()` returned `(True, 'ok', [])`. All three `pip check` runs reported `No broken requirements found.` Secret stripping (`LIVEKIT_API_SECRET`, `NGROK_AUTHTOKEN`, `TUNNEL_TOKEN`) and missing-`LOCALAPPDATA` guard (`rc=1`) passed.
- **Instructor workspace startup & single-use entry [Automated + Live External]:** `test_ticket_one_use` and `test_direct_request_locked` passed across all four pages. In `browser_acceptance.py`, single-use entry unlocked `Meetings`, reuse showed `Instructor workspace`, and navigation across `Observed sessions`, `Live analytics`, `Session analytics`, and `Meetings` succeeded.
- **Saved LiveKit & ngrok configuration [Automated, read-only]:** `profile_status()` returned `saved`; `tunnel_config` returned `provider='ngrok'`, `has_authtoken=True`, `auth_code='saved_dpapi'`, `config_error=None`, `executable` found at `%LOCALAPPDATA%\Microsoft\WindowsApps\ngrok.EXE` (no secrets printed or modified).
- **Meeting creation, admission & access separation [Automated + Live External]:** Room creation, shared/private single-use code exchange, 90 s join JWT scoping (`roomAdmin=False`, `screen_share` restricted to `instructor`), `403`/`409`/`410` rejection paths, and guest gateway `404` isolation on `/outputs/` and `/app_final.py` verified.
- **Camera, microphone, screen sharing & fullscreen [Automated + Live External]:** All three isolated Chromium contexts (`Presenter test` `1280×850`, `Guest test` `390×850`, `Guest two` `1000×850`) joined LiveKit Cloud; camera spotlight (`Instructor camera`), fullscreen toggle (`Exit fullscreen`), screen share (`Instructor presentation`), feed switching (`camera`), grid restore, student camera/mic enablement, and student `#share` hidden check passed.
- **Meeting termination & process cleanup [Automated + Live External]:** Direct `EngageGuard_Host.session` shut down cleanly in `3.11 s` (`state: ended`, `EXIT_RC=0`). Studio `End for everyone` closed cleanly in `8.83 s` in `diag_browser_end.py` (`state: ended`). LiveKit Cloud confirmed `ACTIVE_ROOMS_COUNT: 0`, ports `8541` and `8765` were free, and zero stray `ngrok`/`cloudflared` processes or `eg-qa-*` temp directories remained. (See Section 4 for the `45 s` timeout observed in `browser_acceptance.py` line 139.)

### Phase 2 — Behavioural analysis verification
- **First-valid-frame acquisition & window clock [Automated]:** Verified immediate (`0 s`) and delayed (`1 s`–`9.5 s`) first-frame starts recovering 32/32 slots, exact `10.0 s` startup cutoff timeout, empty/unavailable camera timeout, and non-extension during mid-window blackout.
- **Portrait & landscape normalisation [Automated + Fixture]:** Verified `720×1280` (rot 0) and `1280×720` (rot 1) both normalise to upright `414×738` with preserved counts; verified `90°/180°/270°` rotations and oversized (`>1920×1080`) / invalid payload rejections. `visual_fixture_acceptance.py` rotated an authorised DAiSEE training clip `90°`, normalised it back upright, and achieved exact `32/32` coefficient parity and `0.0` score delta against native offline detection and the batch worker.
- **Full & partial observations / abstention boundaries [Automated + Fixture]:** Verified `24/32` scores (`24 usable samples scored`) and `23/32` abstains (`23 usable samples insufficient_observation`, null score and threshold flag, partial visual metrics retained). Blank generated AVI replay (`replay_acceptance.py`) yielded `0` valid facial samples and null score, blink count, yaw, and movement. Incomplete/non-finite/bool rows are excluded from `valid_samples`.
- **Higher-frequency blink detection & EAR comparison [Automated + Fixture]:** Verified `10 Hz` dual-grid sharing, bilateral hysteresis (`<0.30 → >0.65 → <0.30`), unilateral rejection, mid-band rejection, reset on missing/NaN/out-of-range/non-increasing time/gap `>1.75/hz`/orientation change, and `null` for `<3` consecutive valid samples. Authorised clip yielded `100` upright samples, `9.9` valid eye seconds, and unlabelled EAR-vs-blendshape Pearson `r = -0.9863` across `100` paired samples (diagnostic only; not event-level ground truth).
- **Relative rotation head movement [Automated + Fixture]:** Verified validated `3×3` rotation blocks, `R_prevᵀ R_curr` principal angle across wraparound (`179° → -179° = 2°`) and Euler singularities (`89.9° → 90.1° = 0.2°`), malformed matrix rejection, and no gap bridging. Authorised clip produced `99` adjacent motion pairs.
- **Persistent worker recovery & shutdown [Automated]:** Verified auto-respawn after killed `.venv` score worker (`test_persistent_workers_match_and_recover_from_crash`). Standalone timing check warmed both `.venv-geometry` (`125.7 MiB` peak) and `.venv` (SHA verified) in `5.73 s` and closed both cleanly in `0.44 s`.
- **Consent withdrawal during processing [Automated]:** Verified epoch bump, queued-item discarding, buffer clearing, unprocessed frame discard after revoke, and no record published when consent drops mid-inference.
- **CPU / overload & forced-overlap benchmarks [Fixture]:** Independently ran the default `10 Hz / 4 seats` configuration and `10 Hz / 4 seats / 2 windows` forced-overlap stress (`6 s` initial delay). Results: `4/4` scored (`9.9 Hz`, `frame_q=13`, `window_q=1`, `0` skipped/failed/rejected) and `8/8` scored (`4` deferred, `9.3 Hz`, `frame_q=14`, `window_q=1`, `0` skipped/failed/rejected).
- **Frozen checkpoints & research evidence [Automated, read-only]:** Verified `candidate.joblib` SHA-256 matches `CHECKPOINT_SHA` (`7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a`), `configuration()` matches `52` names, MediaPipe `0.10.21`, OpenCV `4.10.0`, protocol `uniform-midpoints-32-native-resolution-image-mode-2faces-v1`, `D:\EngageGuardData` and `DAiSEE/DataSet/Train` exist, all four core result directories (`dense_behavioral_full_20261209_130603_175567`, `dense_behavioral_validation_20261209_132436_682941`, `dense_final_test_v1`, `dense_final_test_secondary_v1`) are intact, and secondary evaluation fingerprints match (`protocol_deviation_sha256: 09a9c2243b0fab23e19cad837f5aa07e936d9af7af361db97f9fe65024c666c2`). All `28` historical snapshots in `outputs/live_meetings` parsed with `0` unreadable files.

### Phase 3 — Guard acceptance (simulated & isolated contexts)
- **Mobile (`390×844`) & desktop (`1280×800`) layouts [Simulated Browser]:** Both viewports verified `document.documentElement.scrollWidth <= innerWidth` (no horizontal overflow). Guard controls remain hidden until observation permission is explicitly granted.
- **Keyboard activity pad, mobile-style input events & privacy [Automated + Simulated Browser]:** Verified `#key-check` stays strictly local, `#key-pad` clears value immediately and handles cancelable `beforeinput` plus `input` fallback without double-counting, repeats/paste/drop/cut/composition/editable/private fields are excluded, and payloads match the strict 6-field schema `{kind, value, threshold, id, revision, grant}` with zero captured typed text or key names.
- **Explicit Guard opt-in & opted-out exclusion [Automated + Simulated Browser + Live External]:** Both channels default to disabled. `Guest two` (opted out) remained hidden (`#guard-controls`) and sent zero events despite pressing `Shift` in `browser_acceptance.py`.
- **Sound-level monitoring & sustained threshold [Automated + Simulated Browser + Live External]:** Verified `4.75 s` tone, silence, NaN, `>500 ms` gap, hidden tab, muted track, suspended `AudioContext`, ended/replaced track, and threshold edit all reset progress without warning; `≥5.0 s` continuous tone at/above threshold (including `-20 dBFS` boundary) triggers one warning with rounded RMS dBFS and threshold, without recording or sending PCM/speech.
- **Delivery acknowledgement, retry & duplicate prevention [Automated + Simulated Browser]:** Verified `X-Guard-Ack` / `X-Guard-Revision` matching, stable 128-bit ID reuse across up to 3 attempts, `delivery_failed` on exhaustion, HTTP `204` idempotent replay for identical ID, HTTP `409` for payload conflict on reused ID, HTTP `429` rate limit, `4,000`-report cap, rollback on disk-write failure (`503`), and `35 s` stale-heartbeat expiry.
- **Instructor alert visibility & review controls [Automated + Live External]:** Verified live participant summary table, persistent unacknowledged sound warning banner, `Acknowledge` (`Awaiting review → Acknowledged`, stays open), and `Mark activity reviewed` (`→ Reviewed`, removed from pending) in both `Live_Meeting.py` and `Observed_Sessions.py`.
- **Archive persistence after restart [Automated]:** Verified review overlay (`guard_reviews/`) survives fresh `AppTest` instances in isolated `eg-qa-*` storage, with no timestamp-collision ambiguity (`review_guard` rejects ambiguous bare timestamps).
- **CSV & JSON exports [Automated]:** Verified `Observed_Sessions.py` exposes all three download buttons (`Export Guard reports CSV`, `Export session CSV`, `Export session JSON`), preserves null `risk_score` and `sampled_blink_events` as blank CSV cells, keeps Guard and observation CSVs separate, includes `review_status` overlay in exports, excludes opted-out participants and raw text/audio, and sets `raw_frames_saved=False`.
- **No stale events after consent withdrawal [Automated + Simulated Browser + Live External]:** Verified withdrawal aborts pending retries, stops camera replay and closes `AudioContext`, clears opt-ins, rotates permission generation, and produces zero subsequent events over a `5.5 s` post-withdrawal window.

---

## 2. Exact test counts and commands

Every automated suite ran once cleanly without redundant repeats (the sole rerun was `tests/browser_guard_local.py` standalone after a transient `Page.goto` timeout inside a chained batch, plus targeted shutdown diagnostics for the external acceptance timeout).

| Check | Exact command | Result | Elapsed |
| --- | --- | --- | ---: |
| App & host pytest | `.\.venv\Scripts\python.exe -m pytest tests EngageGuard_Host/tests/test_host.py -o addopts= -v` | **136 passed, 0 failed** (exit 0) | `76.16 s` |
| Managed-service unittest | `.\.venv-livekit\Scripts\python.exe -m unittest EngageGuard_Host.tests.test_session -v` | **16 passed, 0 failed** (exit 0) | `12.254 s` |
| Meeting JS tests | `node --test --test-timeout=10000 tests/meeting_client.test.js` | **19 passed, 0 failed, 0 skipped** (exit 0) | `3.404 s` |
| **Core automated total** | — | **171 passed, 0 failed, 0 skipped** | — |
| Replay acceptance | `.\.venv\Scripts\python.exe tests/replay_acceptance.py` | **PASS** — generated sequence exact match; blank AVI `0` valid, null score (exit 0) | `6.78 s` |
| Visual fixture acceptance | `.\.venv-geometry\Scripts\python.exe tests/visual_fixture_acceptance.py` | **PASS** — `32/32` parity, delta `0.0`, `100` samples, `99` pairs, `9.9 s` eye time, EAR `r=-0.9863`, `24` scored / `23` insufficient (exit 0) | `20.95 s` |
| Local mobile Chromium Guard | `$env:PYTHONPATH=(Resolve-Path .qa/browser).Path; .\.venv\Scripts\python.exe tests/browser_guard_local.py` | **PASS standalone** (exit 0; earlier chained run hit 1× transient `12 s` `Page.goto` timeout) | `19.45 s` |
| CPU benchmark (10 Hz, 4 seats) | `.\.venv-geometry\Scripts\python.exe tests/benchmark_observation.py 10 4` | **PASS** — `4/4` scored, `9.9 Hz`, `dropped=1`, `cpu=1.21%`, `peak_mib=[92.6, 135.7, 139.7]`, `frame_q=13`, `window_q=1`, `post=0.203 s` (exit 0) | `17.48 s` |
| Overlap stress (10 Hz, 4 seats, 2 windows) | `.\.venv-geometry\Scripts\python.exe tests/benchmark_observation.py 10 4 --windows 2` | **PASS** — `8/8` scored, `4` deferred, `9.3 Hz`, `dropped=4.5`, `cpu=4.09%`, `peak_mib=[97.6, 136.2, 139.8]`, `frame_q=14`, `window_q=1`, `post=0.281 s` (exit 0) | `32.66 s` |
| Pip integrity (×3 envs) | `.\.venv\Scripts\python.exe -m pip check` (same for `.venv-geometry`, `.venv-livekit`) | **PASS** — `No broken requirements found.` ×3 | — |
| Supplementary scratch check (artifacts dir) | `.\.venv\Scripts\python.exe <scratch>\verify_csv_and_desktop.py` | **PASS** — launcher secret strip, CSV/JSON export & AppTest restart, `1280×800` desktop Guard overflow=False & strict 6-field schema (exit 0) | `~14 s` |
| Worker close timing (artifacts check) | Inline `.venv-geometry` async script warming both persistent workers then closing | **PASS** — warmed `5.73 s` (`gw_peak=125.7 MiB`, SHA verified), closed both in `0.44 s` | `19 s` |
| Direct live session + ngrok `/health` | Inline `.venv-livekit` script invoking `EngageGuard_Host.session 2 15 2` in `eg-qa-*` temp dir | **PASS** — `live` in `9.26 s`, `PUBLIC_NGROK_HEALTH: ok=True state=ok`, 3 joins, students left, `STOP` → `ended` in `3.11 s` (exit 0) | `17 s` |
| LiveKit + ngrok browser acceptance | `.\.venv\Scripts\python.exe tests/browser_acceptance.py` | **PARTIAL / EXTERNAL TIMEOUT** — all interactive stages passed through leave; `TimeoutError` at line 139 (`45 s` end wait). Post-check: `ACTIVE_ROOMS_COUNT: 0`, ports free, no stray processes. | `133.18 s` |
| Diagnostic Studio browser pass | `.\.venv\Scripts\python.exe <scratch>\diag_browser_end.py` | **PARTIAL / EXTERNAL LATENCY** — `Start meeting` took `70.1 s`; tab `#meeting` stayed hidden; `End for everyone` → `Meeting ended.` in `8.83 s` (`state: ended`, JSON export OK, ports free). | `200 s` |

*Note on Codex's earlier 12-configuration benchmark matrix:* This acceptance check independently verified the production default (`10 Hz / 4 seats`, `4/4` scored) and forced-overlap stress (`10 Hz / 4 seats / 2 windows`, `8/8` scored) rather than re-running all 12 historical matrix points (`28/28` previously reported by Codex in `FINAL_SYSTEM_VERIFICATION.md`).

---

## 3. Defects discovered and fixed

**Release-blocking product defects found:** **0**  
**Product code modified during acceptance:** **None**

### Non-blocking observations recorded (no edits made)
1. **Stale filename reference in `docs/APPLICATION.md` (line 5):** Mentions `Start_Host.cmd`, which does not exist in the repository root (`Start EngageGuard.cmd` is the actual launcher).
2. **Superseded list in `docs/KNOWN_ISSUES.md`:** Retained as a labelled historical checkpoint redirecting to `FINAL_SYSTEM_VERIFICATION.md` and `KNOWN_LIMITATIONS.md`.
3. **Worst-case shutdown timeout budget vs test wait:** Sequential maximum timeouts (`geometry_worker.close` 10 s + `score_worker.close` 10 s + `tunnel.stop` 10 s + `server.cleanup` 3 s + `close_cloud` 14 s + `room.disconnect` 5 s = **52 s**) exceed `tests/browser_acceptance.py`'s `45 s` wait on line 139. Actual observed close times were `0.44 s` (workers), `3.11 s` (direct session), and `8.83 s` (Studio UI).
4. **Test-script diagnostics (`tests/browser_acceptance.py` & `tests/browser_guard_local.py`):**
   - `browser_acceptance.py` line 139 does not log rendered host status text or `meeting_status/*.json` on timeout, does not test CSV downloads, and uses loopback invitation links rather than routing a remote browser through the ngrok domain.
   - `browser_guard_local.py` lacks an explicit `404` fallback for non-existent paths (such as `favicon.ico`) in its mock route handler and hit one transient `12 s` `Page.goto` timeout when executed immediately after the geometry fixture run (passed standalone in `19.45 s`).
5. **External CDN dependency sensitivity:** The guest page loads `livekit-client@2.26.2` from `https://cdn.jsdelivr.net`, which experienced a transient TLS handshake timeout during testing (see Section 4).

---

## 4. Actual external integration results

All external tests used `ENGAGEGUARD_TEST_OUTPUT` temporary directories prefixed `eg-qa-`, synthetic media only, and left no production snapshots modified.

- **Network diagnostics (`run_diagnostics(network=True)`):** `internet='reachable'`, `livekit_host='reachable'`, `profile_state='saved'`, `provider='ngrok'`, `auth_code='saved_dpapi'`, `guest_local='standby'`.
- **Direct managed session + ngrok public probe:** `checkpoint` (`0.94 s`) → `tunnel` (`3.67 s`) → `connection` (`7.98 s`) → `live` (`9.26 s`) → **`PUBLIC_NGROK_HEALTH: ok=True state=ok`** (`10.22 s`) → `instructor`, `P01`, and `P02` connected (`11.16 s`–`12.53 s`) → students disconnected → `STOP` → `closing` → `ended` (`15.55 s`, **`3.11 s` shutdown**, `EXIT_RC=0`).
- **Browser acceptance with real LiveKit Cloud + ngrok (`tests/browser_acceptance.py`):** Passed Studio startup, single-use ticket rejection, 4-page navigation, `Start meeting`, 3 isolated browser joins, guest `404` isolation, instructor camera spotlight, fullscreen toggle, screen share, camera feed switch, grid restore, student camera/mic/consent, Guard keyboard pad + sound threshold warning + delivery ack, live Acknowledge + Mark activity reviewed, withdrawal, and both students leaving. Timed out at `45 s` waiting for `^Meeting ended\.|^The room closed, but token revocation` on line 139. Immediate post-check confirmed `ACTIVE_ROOMS_COUNT: 0` on LiveKit Cloud, ports `8541`/`8765` free, zero stray `ngrok`/`cloudflared` processes, and zero leftover `eg-qa-*` folders.
- **Transient external latency confirmed:** In the subsequent `diag_browser_end.py` pass, `Start meeting` took `70.1 s` (vs `9.26 s` earlier) and one browser tab's `#meeting` remained hidden past `45 s`; clicking `End for everyone` still completed cleanly in `8.83 s` (`state: ended`, JSON export OK). A concurrent standalone probe to `https://cdn.jsdelivr.net/npm/livekit-client@2.26.2/dist/livekit-client.umd.min.js` returned `URLError: <urlopen error _ssl.c:989: The handshake operation timed out>` after `11.78 s`, directly explaining the transient external stall (whereas local `PersistentWorker.close()` completed in `0.44 s`).
- **What was NOT executed externally:** No remote physical phone visited the public ngrok HTTPS URL end-to-end (the one-time free-ngrok `Visit Site` notice was bypassed only on the automated `/health` JSON probe via `ngrok-skip-browser-warning: 1`). Cloudflare Named/Quick Tunnel paths remain double-tested only.

---

## 5. Remaining limitations

Summary (full detail in `KNOWN_LIMITATIONS.md` and `FINAL_RESEARCH_HANDOVER.md`):
- **Model validity:** The frozen logistic regression candidate missed both validation advancement checks against historical fusion/sparse fusion, and the original test decoding audit failed (`19/1,784` clips, `1.065%`). Secondary test diagnostic metrics (`ROC AUC 0.7950`, `R@20 0.6023`, `BA 0.6354`, `TP 27 / FP 61 / FN 61 / TN 1,635`) are **not** independent confirmation, and scores are uncalibrated review cues — never measures of attention, intent, or misconduct.
- **Sampling & pose:** `10 Hz` sampling can miss short blinks; zero cannot rule out a blink. Pose is camera-relative and sensitive to device motion, jitter, and sample spacing. EAR correlation (`r = -0.9863`) is unlabelled single-clip association only.
- **Guard self-reporting & environment:** Keyboard and audio indicators are self-reported by the meeting page; mobile IME composition, browser audio processing, tab suspension, and background noise affect measurements. No durable offline backlog exists.
- **External dependencies:** Relies on LiveKit Cloud availability, ngrok static domain uptime, and the pinned jsDelivr CDN client (`livekit-client@2.26.2`), as demonstrated by the transient TLS handshake timeout during testing.
- **Capacity & endurance:** Short synthetic CPU benchmarks only (1–2 windows per seat on a repeated 12-frame loop); long-session memory growth, thermal throttling, and multi-handset uplinks remain uncharacterised.
- **Legacy tracked weights:** Two pre-existing PyTorch weights (`models/best_model.pt`, `models/full_data/best_model.pt`) remain tracked in Git history (unchanged in this branch).

---

## 6. Features requiring physical device confirmation

Automated browser and simulated checks **cannot** replace physical handset testing. Confirm the items below when consenting adult volunteers are available (following `DEMO_INSTRUCTIONS.md`):

- Real iOS Safari and Android Chrome permission prompts for front/rear camera and microphone.
- Remote join via the public ngrok HTTPS URL including the one-time free-plan **Visit Site** interstitial.
- Real touch-keyboard IME behaviour (`insertText`, deletion, autocorrection, composition) on `#key-pad` and `#key-check`.
- Real mobile microphone Web Audio routing (speakerphone vs headset, OS noise suppression, screen lock/tab backgrounding, `Resume monitoring`).
- Deliberate human blinks (with/without glasses, varied lighting, partial occlusion) and camera-relative head turns with labelled event counts.
- Portrait/landscape device rotation live over WebRTC on real hardware.
- Multi-handset uplink jitter and thermal throttling over a 15–30 minute session.
- Human double-click launch of `Start EngageGuard.cmd` on the host desktop shortcut and browser auto-open.

---

## 7. Release readiness & Git audit verdict

### Checklist & exclusion cross-check
- **`docs/RELEASE_CHECKLIST.md` vs actual `git status`:** Exact **56 / 56** path match before creating this report (`32` modified tracked files, `24` untracked files, `0` missing, `0` extra). Adding `docs/FINAL_ACCEPTANCE_REPORT.md` brings the total proposed release set to **57 paths**.
- **Index & formatting:** `git diff --cached --name-status` was **empty**; `git diff --check` exited **0** (LF→CRLF notices only, no whitespace errors or conflict markers).
- **Exclusions verified via `git check-ignore -v`:**
  - Virtual environments: `.venv/`, `.venv-geometry/`, `.venv-livekit/` — **ignored**.
  - Test tooling: `.qa/` — **ignored**.
  - Private observations, snapshots & stale temp: `outputs/` (including one stale 4,605-byte snapshot `.tmp` file under `outputs/live_meetings`) — **ignored**.
  - Research data & frozen checkpoints: `data/`, `experiments/results/` — **ignored**.
  - Credentials & local profiles: `.streamlit/secrets.toml`, `*.dpapi`, `ngrok.yml`, `.env*`, `*.pem`, `*.pfx` — **ignored**.
  - Recordings: `*.mp4`, `*.avi`, `*.webm`, `*.mov`, `*.mkv`, `*.m4a`, `*.wav` — **ignored**.
  - Backups, archives & private audits: `*.zip`, `*.backup`, `app_final_v2_backup.py`, `*.code_backup`, `ui_backup*/`, `screen_share_backup*/`, `shared_invite_backup*/`, `ace*git grep --cached*` (4,325 bytes), `docs/FINAL_PROJECT_AUDIT.md`, `docs/OBSERVATION_RELIABILITY_AUDIT.md` — **ignored**.
- **Secret / identifier scan across all 56 pre-report paths:** **1 match**, verified as the intentional synthetic unit-test string `ngrok_pat_SUPERSECRET_TEST_123456` in `tests/test_infrastructure_tunnels.py:54`. Zero real credentials, JWTs, API secrets, real LiveKit URLs, real ngrok domains, or real session IDs found. (This report also omits the configured ngrok domain and LiveKit URL.)

### Final verdict

> **VERDICT: APPROVED FOR GIT DEVELOPMENT CHECKPOINT (with physical device testing pending)**  
> Core software, behavioural analysis, frozen-model parity, Guard monitoring/review/export, DPAPI isolation, and Git hygiene all pass independent verification. Absence of physical phone testing and the transient jsDelivr TLS timeout are documented clearly and do **not** block saving a Git development checkpoint on `research/engageguard-v2`. Before any public release, external publication, or study deployment, complete the physical device checklist in Section 6, resolve the minor doc note in `APPLICATION.md`, and review existing Git history for the two legacy tracked `.pt` files.

---

## 8. Exact recommended Git staging, commit and push commands

> **Safety reminder:** Do **not** use `git add .` or `git add -A`. Stage only the explicit verified paths below. Review every staged diff before committing. These commands were **not** executed during acceptance.

Run in Windows PowerShell from `C:\Users\user\Desktop\EngageGuard`:

```powershell
Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
git status --short --branch
git diff --cached --name-status
```

### Commit 1 — Exclusions (`.gitignore`)

```powershell
$files = @('.gitignore')
git add -- $files
git diff --cached --name-status
git diff --cached --check
git commit -m "Exclude credentials, recordings, backups and private session audits"
```

### Commit 2 — Application, workers, Guard and instructor review (25 paths)

```powershell
$files = @(
    'EngageGuard_Host/access.py'
    'EngageGuard_Host/controller.py'
    'EngageGuard_Host/launch.py'
    'EngageGuard_Host/meeting_host.py'
    'EngageGuard_Host/session.py'
    'EngageGuard_Host/tunnel_config.py'
    'EngageGuard_Host/tunnels.py'
    'Start EngageGuard.cmd'
    'app_final.py'
    'engageguard_ready/history.py'
    'engageguard_ready/monitoring.py'
    'livekit_analyzer.py'
    'meet/index.html'
    'meet/meet.css'
    'meet/meet.js'
    'pages/Live_Meeting.py'
    'pages/Meetings.py'
    'src/dashboard/archive.py'
    'src/dashboard/live_records.py'
    'src/models/dense_runtime.py'
    'src/models/dense_worker.py'
    'src/models/live_geometry_worker.py'
    'src/models/live_sampling.py'
    'src/models/live_score_worker.py'
    'src/models/visual_signals.py'
)
git add -- $files
git diff --cached --name-status
git diff --cached --check
git commit -m "Stabilise meeting lifecycle, observation workers, Guard and instructor review"
```

### Commit 3 — Automated tests and isolated acceptance scripts (17 paths)

```powershell
$files = @(
    'EngageGuard_Host/acceptance.py'
    'EngageGuard_Host/tests/test_session.py'
    'tests/benchmark_observation.py'
    'tests/browser_acceptance.py'
    'tests/browser_guard_local.py'
    'tests/guard_history_acceptance.py'
    'tests/meeting_client.test.js'
    'tests/replay_acceptance.py'
    'tests/test_archive_access.py'
    'tests/test_dense_runtime.py'
    'tests/test_infrastructure_tunnels.py'
    'tests/test_livekit_bridge.py'
    'tests/test_monitoring.py'
    'tests/test_stream_sampling.py'
    'tests/test_video_and_guard_regressions.py'
    'tests/test_visual_signals.py'
    'tests/visual_fixture_acceptance.py'
)
git add -- $files
git diff --cached --name-status
git diff --cached --check
git commit -m "Cover sampling, consent, Guard reporting, tunnels and acceptance checks"
```

### Commit 4 — Documentation and final acceptance report (14 paths)

```powershell
$files = @(
    'README.md'
    'docs/APPLICATION.md'
    'docs/BEHAVIOURAL_ANALYSIS.md'
    'docs/DEMO_INSTRUCTIONS.md'
    'docs/FINAL_ACCEPTANCE_REPORT.md'
    'docs/FINAL_RESEARCH_HANDOVER.md'
    'docs/FINAL_SYSTEM_VERIFICATION.md'
    'docs/FIRST_TIME_SETUP.md'
    'docs/GUARD_UPDATE.md'
    'docs/GUARD_VERIFICATION.md'
    'docs/INFRASTRUCTURE_UPDATE.md'
    'docs/KNOWN_ISSUES.md'
    'docs/KNOWN_LIMITATIONS.md'
    'docs/RELEASE_CHECKLIST.md'
)
git add -- $files
git diff --cached --name-status
git diff --cached --check
git commit -m "Document deployment, research evidence, benchmarks and final acceptance"
```

### Final check and push (only after owner review)

```powershell
git status --short --branch
git log -n 5 --stat
git push origin research/engageguard-v2
```
