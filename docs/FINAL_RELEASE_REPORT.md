# EngageGuard — Final Release Report

26 December 2026 · Final engineering closure · Windows CPU host · [Release inventory](RELEASE_CHECKLIST.md) · [Research handover](FINAL_RESEARCH_HANDOVER.md) · [Demo & phone check](DEMO_INSTRUCTIONS.md)

**Verdict: Ready for final manual physical acceptance and academic mini-project handover. Hold `main` merge/push/tag until owner completes the manual acceptance checklist and approves publication.** No Git staging, commits, merges, tags, resets, or pushes were performed.

---

## 1. Phase 1 — Root cause and resolution of `insufficient_data` personal references

Read-only inspection of the latest physical 10-minute phone meeting archive (26 Dec 2026, 30 s interval, 10 s window, 16 completed windows) and the complete pipeline (`src/models/live_score_worker.py` → `outputs/live_meetings/*.json` → `src/dashboard/live_records.py` → `src/anomaly/robust_baseline.py` → `pages/Live_Meeting.py`) established:

| Question | Evidence-based finding |
| --- | --- |
| Valid descriptor measurements available? | **Yes** in the latest 10-minute session: **15/16 windows scored** (one `31/32`, fourteen `32/32` valid single-face samples; `0` no-face, `0` multi-face, `0` geometry errors). All 15 contain finite `jawOpen` (`0.00141–0.00616`), `browInnerUp` (`0.07121–0.33414`), `eyeBlinkLeft` (`0.02386–0.12142`), and `eyeBlinkRight` (`0.00840–0.07310`). Window 0 had `21/32` valid samples (`behavior={}`, correctly excluded). Earlier sessions had only `0–5` scored windows. |
| Why did it display `0 approved references`, `insufficient_history`, and `insufficient_data`? | **No reference was ever approved** (`outputs/live_references/` does not exist). The UI disables approval after a meeting ends (`not active`) to prevent retroactive baseline selection, so opening the tab after a 10-minute call left all windows at `insufficient_data` with no explanation. |
| Are minimum requirements achievable in ordinary sessions? | **Barely.** At the default 60 s interval, 10 scored windows require **≥10+ minutes** (plus 3 more windows for persistence = ≥13+ minutes). Even at 30 s, 10 scored windows took ~6.8 min of the 10-minute call. On patchy connections (e.g., preceding 20 s session: 4/17 scored), 10 windows were never reached. |
| Does participant identity/archive handling block persistence? | No blocking defect in `archive.approve()`: the latest session maintained a single `participant_instance` (`P01-01`) across all 16 windows. Reconnects intentionally create new instances to preserve isolation. |
| Hypothetical read-only check (not saved) | Using the first 10 scored windows as a read-only reference gives nonzero scaled MAD for both displayed descriptors (`jawOpen`: median `0.00389`, scale `0.00226`; `browInnerUp`: median `0.20491`, scale `0.14009`) and `no_threshold_crossing` on the remaining 5 windows (`|z| ≤ 0.95`). |
| Scientifically useful in its current form? | **No — experimental / limited practical value.** Phase 31 student-relative experiment (`experiments/results/student_relative_behavior_20261209_155125_595349/evaluation.json`) scored mean AP **0.1248 vs 0.1525** absolute control and **failed all 6 advancement gates** (unverified chronology). |

**Changes made (preserving all scientific thresholds, manual approval, and non-retrospective rules):**
1. **Fixed hidden-feature mismatch (`src/dashboard/live_records.py`):** `summarize_room()` now evaluates `RELATIVE_FEATURES = ('jawOpen', 'browInnerUp')` matching the descriptors displayed in Live Meeting, preventing missing or constant hidden `eyeBlink*` values from forcing `insufficient_data` or triggering blank-descriptor alerts. `final_records.FEATURES` remains untouched for `live_score_worker.py` and offline compatibility.
2. **Fixed stale session-state cache (`pages/Live_Meeting.py`):** Replaced `live_approved.update(...)` with per-room replacement so externally deleted/changed references never stay cached in Streamlit memory.
3. **Relocated & clarified UX (`pages/Live_Meeting.py`, `app_final.py`):** Moved Personal references out of top-level tabs (`Review queue`, `All observations`, `Diagnostics`) into a **collapsed** `Advanced analysis (experimental): Personal references` expander. Added explicit experimental disclosure, prerequisite counts, exact status messages explaining ended/insufficient/unpermitted/ready states, and window time-range preview for eligible live approval. Clarified prerequisite status in `app_final.py`'s Behaviour tab (preserving `len(app.tabs) == 5`).

---

## 2. Material defects discovered and corrected

### This closure pass (26 December 2026)

| File | Defect | Fix |
| --- | --- | --- |
| `src/dashboard/live_records.py` | Hidden `eyeBlinkLeft`/`eyeBlinkRight` passed to `analyze_deviations()` despite being hidden in Live Meeting UI. | Evaluated `RELATIVE_FEATURES = ('jawOpen', 'browInnerUp')`; added regression test. |
| `pages/Live_Meeting.py` | Stale `st.session_state.live_approved` retained removed room entries; top-level experimental tab silently disabled approval without explanation. | Per-room cache replacement; relocated into collapsed experimental expander with clear prerequisite diagnostics and median/scale display. |
| `app_final.py` | Behaviour tab lacked explicit experimental disclaimer and `N/10` prerequisite readout. | Added concise experimental note and prerequisite count (keeping 5 tabs). |
| `src/models/dense_runtime.py` | Local `observe()` subprocess env did not strip `LIVEKIT_*`, `NGROK_*`, `TUNNEL_TOKEN` prefixes (unlike `livekit_analyzer.py` and `controller.py`). | Stripped credential-prefixed env vars before spawning `dense_worker`. |
| `src/models/live_geometry_worker.py` | Direct `cfg["_peak"]` lookup could raise `KeyError` on hypothetical negative `perf_counter()`. | Changed to `cfg.get("_peak")`. |
| `tests/test_video_and_guard_regressions.py` | No coverage for hidden `eyeBlink*` isolation, collapsed experimental expander, stale cache eviction, or ended-session explanation. | Added 2 unit tests (`160 → 162` pytest tests). |

### Earlier defects retained from the development branch (verified intact)

Mobile native-pad IME/letter editing (`meet/meet.js`), unified observation consent with withdrawal priority, bounded 75 s LiveKit reconnect recovery + observer REST roster cross-check (`livekit_analyzer.py`, `EngageGuard_Host/session.py`), epoch-based camera queue purging, Page Visibility API pairing & monotonic-vs-wall clock checks, callback-persisted Guard review actions (`engageguard_ready/monitoring.py`), dual-clock 10 Hz visual sampling, SVD principal-angle head motion, and Windows DPAPI + strict port-8765-only tunnel isolation.

---

## 3. Complete verification results (26 December 2026)

### Reconciliation of previous 204 vs 143 counts

No tests were lost. The earlier release pass reported **204** across the full suites (`158` pytest + `19` `test_session` + `27` JS). The subsequent focused phone follow-up ran **143** tests because it executed only an **88-test pytest subset** of affected files alongside the expanded service (`21`) and JS (`34`) suites. Adding 2 new Phase 1 regression tests yields **217 total automated tests** today.

### A. Automated regression results (run in this pass)

| Suite | Environment / command | Result | Elapsed |
| --- | --- | --- | ---: |
| Python application, analysis & host | `.venv` — `pytest tests EngageGuard_Host/tests/test_host.py -o addopts= -q --tb=short` | **162 passed**, 0 failed | 34.70 s |
| Managed service | `.venv-livekit` — `python -m unittest EngageGuard_Host.tests.test_session -q` | **21 passed**, 0 failed | 11.03 s |
| JavaScript meeting client | `node --test --test-timeout=10000 tests/meeting_client.test.js` | **34 passed**, 0 failed, 0 skipped | 9.54 s |
| **Total automated unit/regression** | — | **217 passed**, 0 failed | — |

### B. Replay, model parity & 24/32 boundary results (run in this pass)

| Check | Result | Elapsed |
| --- | --- | ---: |
| `tests/replay_acceptance.py --fixture` (`.venv`) | **PASS (exit 0):** generated coefficients matched frozen predictor; authorised DAiSEE fixture scored `32/32`, `99` head pairs; simulated webcam scored `32/32`, `99` head pairs, capture released; real blank AVI gave `0` valid faces and null score. | 14.96 s |
| `tests/visual_fixture_acceptance.py` (`.venv-geometry`) | **PASS (exit 0):** model parity `32/32`, **score delta `0.0`**, `100` upright samples, `99` motion pairs, eye processing off; unlabelled EAR Pearson `r = -0.9863` (100 paired averages); **`24` usable scored, `23` usable `insufficient_observation`**. | 13.11 s |

### C. Simulated browser results (run in this pass, isolated temp dirs, no external rooms)

| Check | Result | Elapsed |
| --- | --- | ---: |
| `tests/browser_guard_local.py` (390×844 Chrome) | **PASS (exit 0):** camera replay, sound warning, `49` pad edits + `1` control keydown, simulated visibility, withdrawal. | 24.45 s |
| `tests/ui_capture.py check studio upload` | **PASS (exit 0):** uploaded generated blank AVI decoded, abstained, exported CSV & JSON. | 16.62 s |
| `tests/ui_capture.py check studio reports` | **PASS (exit 0):** reviewed keyboard split, Guard CSV, Observation CSV, session JSON, and isolated fresh Studio reopen passed. | 23.28 s |

### D. Previous real connected integration results (NOT re-run in this pass)

Historical runs documented prior to this closure pass (using saved LiveKit Cloud / ngrok configuration and generated test media):
- **600.1 s LiveKit Cloud run:** Sustained 3 Chrome clients, 42 s hidden return, two signalling interruptions with 4 s offline, offline withdrawal persisting through 600 s, host snapshot retaining 6 pad edits, 2 visibility transitions and 1 sustained warning. Automation timed out clicking final instructor confirmation (subsequent timeout raised to 20 s).
- **96.1 s connected termination & export run (loopback guest port, no tunnel):** Both recoveries, offline withdrawal, voluntary departure, **End for everyone**, `ended` lifecycle, and JSON export passed.
- **Public ngrok route:** Worked once (guest joined, media/Guard/withdrawal reached JSON), but intermittent socket/503/timeout failures occurred on other attempts.
- **Earlier loopback + Cloud run:** Second window filled only `16/32` slots and reported `revocation_error` (room deleted, individual seat revocation unconfirmed).

*No new LiveKit Cloud room or ngrok tunnel was opened during this closure pass.*

### E. Actual physical-device results (read-only archive inspection, aggregate counts only)

| Session (local date, interval) | Scored / completed | Valid samples | Frame / visual quality | Guard events observed |
| --- | ---: | --- | --- | --- |
| Latest 10-min phone (26 Dec, 30 s) | **15 / 16** | `21`, `31`, `32×14` | `0` no-face/multi-face/geom errors; `9.1–10.0 Hz` (`13/16` strictly marked `reduced` for `<100/100` slots); `head_motion_pairs` `58–99` | `0` |
| Preceding 8-min phone (26 Dec, 20 s) | **4 / 17** | `0–32` (6 startup timeouts) | `6` camera refreshes; portrait `180×320`–`360×640`; `1` withdrawal | `3` `keyboard_count` (`edit_count`: `14`, `15`, `17`; `keydown`: `0`); `3` `page_visibility` (hidden → 30.1 s warn → 33.3 s return) |
| Earlier 11-min phone (26 Dec, 60 s) | **4 / 7** | `0`, `4`, `23`, `30`, `32×3` | `1` camera refresh; `360×640` | `5` `keyboard_count` (`edit_count`: `1`, `2`, `87`, `65`, `10`); `4` `page_visibility` (hidden → 14.1 s return; hidden → 30.2 s warn) |
| 25 Dec 5-window phone (30 s) | **5 / 5** | `32×5` | `80–97` motion pairs | `0` |
| 25 Dec 7-window phone | **1 / 7** | `0–27` (2 startup timeouts) | Prompted 15 fps + startup refresh fix | `2` (legacy pre-split) |

*Physical-device behaviour is NOT verified by simulation.* Post-fix mobile keyboard input (`edit_count` letters/digits) and page visibility events **did** arrive on real phones on 26 Dec, and the latest 10-minute session achieved **15/16 scored windows**—but frame delivery remains sensitive to connection stability and interval, and no ground-truth event labels exist.

---

## 4. Model accuracy and scientific summary

Deployed model: frozen L2-regularised logistic regression (`C=0.01`, `class_weight=None`, `SimpleImputer(median)` + `StandardScaler`) over 156 summaries of 32 × 52 MediaPipe blendshapes (`candidate.joblib` SHA-256 `7800f7114569f1b838136eae2ca7a715b57902a6fe5593ea9ab9efc303cbed5a`; **not** legacy MobileNetV2/Bi-GRU `.pt` weights).

- **Validation (1,429 clips, 166 lower — FAILED advancement):** AP `0.2316` vs `0.2447` historical fusion; R@20 `0.4096` vs `0.4217`; BA `0.6020` vs `0.6281` (ROC-AUC `0.7186` vs `0.6879`).
- **Secondary test diagnostic (1,784 clips, 88 lower, 21 subjects — original 1% decode gate FAILED with 19/1,784 missing 1 frame):** AP `0.2027` (95% CI `[0.1027, 0.2729]`), ROC-AUC `0.7950`, BA `0.6354`, Macro-F1 `0.6354`, Recall `0.3068`, Precision `0.3068`, R@20 **`0.6023`** (53/88 in top 356 clips), P@20 `0.1489`. Met **1 of 6** original targets (R@20 ≥ 60% only). Difference CIs vs historical fusion cross zero for AP, Recall, and R@20.
- **Academic publication readiness:** Ready as a **course mini-project / technical report** with exemplary transparency; **not yet ready for peer-reviewed publication** (modest predictive metrics, failed validation & decode gates, no prospective labelled cohort, unvalidated sensor accuracy).

See [FINAL_RESEARCH_HANDOVER.md](FINAL_RESEARCH_HANDOVER.md) for full tables, equations, ablations, negative experiments, and artifact inventory.

---

## 5. Repository cleanup inventory

**Safely removed (untracked, ignored, unambiguously garbage):**
- Accidental shell-redirected filename matching `ace*git grep --cached*` (4,325 B).
- Empty leftover `engageguard_ui/` directory (`__pycache__` only) from the already-deleted legacy UI package.

**Preserved and recommended for archival/exclusion (NOT deleted — 1.08 MB local backups/zips + tracked legacy files):**
- *Local ignored backups/zips:* `dashboard.zip`, `dashboard_review.zip`, `EngageGuard_Final_Application.zip`, `EngageGuard_Frontend{,_v2,_v3}.zip`, `EngageGuard_Integrated_App.zip`, `app_final.py.backup`, `app_final_v2_backup.py`, `meet/*.code_backup`, `src/models/train_engagement.py.*backup`, `EngageGuard_Shared_Invite_Patch/`, `EngageGuard_UI_{Colour_v4,Ready_v3,Refined_v2}/`, `screen_share_backup_*/`, `shared_invite_backup_*/`, `ui_backup_*/`.
- *Local ignored QA / screenshot artifacts:* `.qa/` (required for local Playwright reproduction — keep `.qa/browser/` if re-running checks), `docs/ui_redesign/` (112 synthetic screenshots), stale `outputs/live_meetings/*.tmp` (4,605 B, 13 Dec).
- *Local ignored private audits:* `docs/FINAL_PROJECT_AUDIT.md`, `docs/OBSERVATION_RELIABILITY_AUDIT.md` (contain historical room IDs — never commit).
- *Tracked legacy / superseded files (kept to preserve history & avoid risky churn):* `app.py`, `README_dashboard_addition.md`, `baseline_demo.csv`, `models/best_model.pt`, `models/full_data/best_model.pt`, `start_meet.ps1`, `start_live_meet.ps1`, `live_meeting_report.py`, `livekit_transport_probe.py`, `meet_invites.py`, `FRONTEND.md`, `LIVE_MEET_SETUP.md`, `MEET_SETUP.md`, `EXPERIMENT_V3_*.md`, `docs/FINAL_ACCEPTANCE_REPORT.md`, `docs/FINAL_INTEGRATION.md`, `docs/FINAL_VERIFICATION.md`, `docs/GUARD_UPDATE.md`, `docs/INFRASTRUCTURE_UPDATE.md`, `docs/KNOWN_ISSUES.md`.
- *Preserved critical assets:* `experiments/`, `models/`, `D:\EngageGuardData`, `outputs/live_meetings/`, DPAPI profiles under `%LOCALAPPDATA%\EngageGuard\`, all Git branches and tags.

---

## 6. Security, privacy and preservation checks

- **Frozen model & extractor SHA-256 verified:** `candidate.joblib` (`7800f711...cbed5a`), `face_landmarker_v1.task` (`64184e22...0bc9ff`).
- **Release candidate scan (all modified, untracked, and committed-vs-`main` files):** **0 live API keys, 0 JWTs, 0 private keys, 0 DPAPI files, 0 `.pt`/`.joblib`/media/zip/PNG binaries, 0 real `outputs/live_meetings/` room IDs.** All 14 regex matches were verified to be synthetic test/doc placeholders (`demo.livekit.cloud`, `your-name.ngrok-free.dev`, `ngrok_pat_SUPERSECRET_TEST_123456`, synthetic `eg-meet-0123...` IDs).
- **Ports checked:** `8541`, `8765`, and `4040` are free after verification.
- **No dataset, credential, or participant history inclusion.** Fresh installations require the three Python 3.11 environments plus separately transferred frozen assets documented in [FIRST_TIME_SETUP.md](FIRST_TIME_SETUP.md).
- **Worktree note:** This audit session was opened in an auxiliary Git worktree checked out at `main` (`738ee39`); all inspection, targeted fixes, cleanup, verification, and documentation updates were performed directly in `C:\Users\user\Desktop\EngageGuard` on `feature/ui-redesign` (`9d55524` + working tree).

---

## 7. Git state and manual PowerShell release commands

**Do NOT ask an agent to execute these.** Run manually only after reviewing `docs/RELEASE_CHECKLIST.md` and completing final physical acceptance.

| Ref | Commit | Status |
| --- | --- | --- |
| `main`, `origin/main` | `738ee39785008de06ffb38b412eaff96e7acc8b8` | Clean ancestor of candidate; **0 merge conflicts** (`git merge-tree --write-tree main feature/ui-redesign` exited 0). |
| `origin/research/engageguard-v2`, `v2.3-dev` | `6300256b2485a60b016c9f283eb60ef12b1182c7` | 3 commits ahead of `main`. |
| `research/engageguard-v2` (local), `checkpoint/pre-ui-redesign`, `feature/ui-redesign` | `9d55524245dc633d7b14aed5331e9155c29025af` | 7 commits ahead of `main` (4 ahead of `origin/research/engageguard-v2`). |
| Proposed tag `v3.0.0` | Does not exist locally or on `origin` | Available. |

```powershell
Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
$ErrorActionPreference = 'Stop'
function Invoke-ReleaseGit {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw 'Git failed. Stop and inspect.' }
}
$feature = 'feature/ui-redesign'
$tip = '9d55524245dc633d7b14aed5331e9155c29025af'
$base = '738ee39785008de06ffb38b412eaff96e7acc8b8'
$release = 'v3.0.0'

# 1. Verify refs and manifest match docs/RELEASE_CHECKLIST.md
Invoke-ReleaseGit fetch origin --tags
if ((Invoke-ReleaseGit branch --show-current) -ne $feature) { throw 'Unexpected branch' }
if ((Invoke-ReleaseGit rev-parse HEAD) -ne $tip) { throw 'HEAD moved' }
if ((Invoke-ReleaseGit rev-parse main) -ne $base -or (Invoke-ReleaseGit rev-parse origin/main) -ne $base) { throw 'main moved' }
Invoke-ReleaseGit merge-base --is-ancestor main HEAD
Invoke-ReleaseGit merge-base --is-ancestor research/engageguard-v2 HEAD
if (Invoke-ReleaseGit tag --list $release checkpoint/pre-final-merge checkpoint/final-candidate) { throw 'Tag already exists' }
$entries = @(Get-Content -LiteralPath .\docs\RELEASE_CHECKLIST.md | ForEach-Object {
    if ($_ -match "^    '([^']+)'  # ([AMD])$") { [pscustomobject]@{ Path = $Matches[1]; Change = $Matches[2] } }
})
$files = @($entries.Path)
$expected = @($entries | ForEach-Object { if ($_.Change -eq 'A') { '?? ' + $_.Path } else { ' ' + $_.Change + ' ' + $_.Path } })
$pending = @(Invoke-ReleaseGit status --porcelain=v1 --untracked-files=all)
if (Compare-Object $expected $pending -CaseSensitive) { throw 'Working tree differs from checklist' }
Invoke-ReleaseGit diff --check

# 2. Stage reviewed manifest only and inspect
Invoke-ReleaseGit add -- $files
Invoke-ReleaseGit diff --cached --check
Invoke-ReleaseGit diff --cached --name-status main
Invoke-ReleaseGit status --short --branch

# 3. Commit and create local checkpoints
Invoke-ReleaseGit commit -m 'Finalize EngageGuard audit, experimental reference UX, handover and release prep'
$candidate = Invoke-ReleaseGit rev-parse HEAD
Invoke-ReleaseGit tag -a checkpoint/pre-final-merge main -m 'Main before final EngageGuard release merge'
Invoke-ReleaseGit tag -a checkpoint/final-candidate $candidate -m 'Reviewed EngageGuard academic release candidate'

# 4. Push feature branch (recommended before merge / PR)
Invoke-ReleaseGit push -u origin $feature

# 5. Merge into main preserving history (direct merge; or open PR and use merge commit)
Invoke-ReleaseGit switch main
Invoke-ReleaseGit merge --no-ff $candidate -m 'Merge reviewed EngageGuard academic release v3.0.0'
Invoke-ReleaseGit diff --exit-code $candidate HEAD --

# 6. Tag v3.0.0 and push main + tag atomically
Invoke-ReleaseGit tag -a $release HEAD -m 'EngageGuard academic release v3.0.0'
Invoke-ReleaseGit push --atomic origin refs/heads/main "refs/tags/$release"
Invoke-ReleaseGit ls-remote origin refs/heads/main "refs/tags/$release^{}"
```

---

## 8. Final physical acceptance checklist (owner to run manually)

1. Double-click `Start EngageGuard.cmd`; confirm **Meetings** opens cleanly on `127.0.0.1:8541` with no port warnings.
2. Start a 2-seat meeting (15–30 s interval) via the saved ngrok domain; join from the target phone through the shared invitation (and confirm **Visit Site** works on first load).
3. Grant **Allow observation**; enable front camera; verify scored windows (`≥24/32`), head motion, and the collapsed **Advanced analysis (experimental): Personal references** expander (confirm clear status messaging).
4. Test typing letters, digits, autocorrection, and deletions in the pad (confirm `edit_count > 0`, text clears on blur), one laptop control `keydown`, a 6 s comfortable steady sound above threshold, and hiding/returning the phone tab (5 s absence limit → 1 warning + measured return duration).
5. Withdraw observation during a brief network blip; confirm camera stops and no further reports arrive; keep seat 2 opted out and confirm zero rows/reports for seat 2.
6. Acknowledge and review one report in **Live analytics**; click **End meeting → End for everyone**; verify `ended` status (no `revocation_error`) and inspect exported CSV/JSON in **Session history** after restarting Studio.

---

## 9. Release-readiness verdict

**HOLD `main` merge / `v3.0.0` push pending final manual acceptance.** All code fixes, Phase 1 root-cause resolution, 217 automated unit/regression tests, frozen model parity (`delta = 0.0`), 24/32 boundary verification, local Chrome/Studio checks, secret/PII scans, research handover, and conflict-free Git preparation are **complete**. Remaining release blockers are exclusively owner-performed checks:
1. Final physical-phone walkthrough over the permanent ngrok domain (confirming repeatable join, keyboard/visibility, sound, withdrawal, and clean `ended` shutdown).
2. Confirmation of full connected `browser_acceptance.py` / manual LiveKit dashboard cleanup (no lingering `revocation_error`).
3. Owner review of `docs/RELEASE_CHECKLIST.md` and manual execution of the Git commit/push/merge/tag sequence.
