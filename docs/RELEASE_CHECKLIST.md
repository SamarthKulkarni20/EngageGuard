# Final release inventory for approval

26 December 2026 · [Final release report and verification](FINAL_RELEASE_REPORT.md) · [Research handover](FINAL_RESEARCH_HANDOVER.md)

The working branch is `feature/ui-redesign` at `9d55524`. Nothing is staged. This manifest includes all pending application, analysis, test and documentation work since `checkpoint/pre-ui-redesign` (including the 26 Dec final audit, Phase 1 experimental-reference UX update, and research handover). It excludes 112 generated layout captures retained locally in `docs/ui_redesign/` (indexed in [UI_REDESIGN.md](UI_REDESIGN.md)), local backups/zips, `.qa/`, private audits, DPAPI profiles, datasets, model binaries, and session archives.

## Scope

| Comparison | Added | Modified | Deleted | Total paths |
| --- | ---: | ---: | ---: | ---: |
| Working tree against current `HEAD` (`9d55524`) | 7 | 45 | 3 | 55 |
| Proposed merged tree against local `main` (`738ee39`) | 137 | 5 | 0 | 142 |

The three deletions remove superseded styles and their package introduced after `main` (`engageguard_ui/` and `meet/ready.css`). These files never existed on `main`. Of the remaining 52 pending paths, `.gitignore`, `.streamlit/config.toml`, and `README.md` modify existing `main` files, and the other 49 are additions relative to `main`. The last section lists the 90 other paths already committed on `feature/ui-redesign` relative to `main`.

## Before approval

Run read-only checks from `C:\Users\user\Desktop\EngageGuard` in PowerShell. Verify no credentials, invitations, DPAPI files, participant records, session exports, recordings, model weights, datasets, virtual environments, caches, backups, or generated screenshots enter staging. The two legacy model binaries and training histories already on `main` remain unchanged.

```powershell
git status --short --branch --untracked-files=all
git diff --cached --name-status
git diff --check
git diff --name-status main HEAD
git log --oneline main..HEAD
```

## Exact pending paths (55)

**Only after owner approval of the inventory and report**, use this explicit manifest (`A` = untracked add, `M` = tracked edit, `D` = tracked deletion). The release script in [FINAL_RELEASE_REPORT.md](FINAL_RELEASE_REPORT.md) parses this exact block and aborts on any mismatch.

```powershell
$files = @(
    '.gitignore'  # M
    '.streamlit/config.toml'  # M
    'EngageGuard_Host/preferences.py'  # M
    'EngageGuard_Host/session.py'  # M
    'EngageGuard_Host/tests/test_session.py'  # M
    'README.md'  # M
    'app_final.py'  # M
    'docs/APPLICATION.md'  # M
    'docs/BEHAVIOURAL_ANALYSIS.md'  # M
    'docs/DEMO_INSTRUCTIONS.md'  # M
    'docs/FINAL_RELEASE_REPORT.md'  # A
    'docs/FINAL_RESEARCH_HANDOVER.md'  # M
    'docs/FINAL_SYSTEM_VERIFICATION.md'  # M
    'docs/FIRST_TIME_SETUP.md'  # M
    'docs/FRONTEND_VERIFICATION.md'  # A
    'docs/GUARD_VERIFICATION.md'  # M
    'docs/KNOWN_LIMITATIONS.md'  # M
    'docs/RELEASE_CHECKLIST.md'  # M
    'docs/UI_REDESIGN.md'  # A
    'engageguard_ready/__init__.py'  # M
    'engageguard_ready/analytics.py'  # A
    'engageguard_ready/history.py'  # M
    'engageguard_ready/monitoring.py'  # M
    'engageguard_ready/ready.css'  # M
    'engageguard_ui/__init__.py'  # D
    'engageguard_ui/refined.css'  # D
    'livekit_analyzer.py'  # M
    'meet/index.html'  # M
    'meet/meet.css'  # M
    'meet/meet.js'  # M
    'meet/ready.css'  # D
    'meet/ready.js'  # M
    'pages/Live_Meeting.py'  # M
    'pages/Meetings.py'  # M
    'pages/Observed_Sessions.py'  # M
    'src/dashboard/archive.py'  # M
    'src/dashboard/live_records.py'  # M
    'src/models/dense_runtime.py'  # M
    'src/models/dense_worker.py'  # M
    'src/models/live_geometry_worker.py'  # M
    'src/models/live_sampling.py'  # M
    'src/models/visual_signals.py'  # M
    'tests/browser_acceptance.py'  # M
    'tests/browser_guard_local.py'  # M
    'tests/guard_history_acceptance.py'  # M
    'tests/meeting_client.test.js'  # M
    'tests/observation_quality.py'  # A
    'tests/replay_acceptance.py'  # M
    'tests/test_monitoring.py'  # M
    'tests/test_observation_analytics.py'  # A
    'tests/test_stream_sampling.py'  # M
    'tests/test_studio_frontend.py'  # M
    'tests/test_video_and_guard_regressions.py'  # M
    'tests/ui_capture.py'  # A
    'tests/visual_fixture_acceptance.py'  # M
)
git add -- $files
git diff --cached --check
git diff --cached --name-status
git diff --cached --name-status main
git status --short --branch
```

## Other files already committed in the proposed merge (90)

No staging is needed for these paths. Historical research scripts, notes and the experiment registry are retained for academic traceability. Generated research results (`experiments/results/`) remain local and excluded.

```text
A EXPERIMENT_V3_DINO_NOTES.md
A EXPERIMENT_V3_GEOMETRY_NOTES.md
A EngageGuard_Host/README.md
A EngageGuard_Host/Start_Host.cmd
A EngageGuard_Host/acceptance.py
A EngageGuard_Host/access.py
A EngageGuard_Host/analyzer_bridge.py
A EngageGuard_Host/controller.py
A EngageGuard_Host/host_support.py
A EngageGuard_Host/launch.py
A EngageGuard_Host/meeting_host.py
A EngageGuard_Host/tests/test_host.py
A EngageGuard_Host/tunnel_config.py
A EngageGuard_Host/tunnels.py
A FRONTEND.md
A LIVE_MEET_SETUP.md
A MEET_SETUP.md
A Start EngageGuard.cmd
M app.py
A docs/FINAL_ACCEPTANCE_REPORT.md
A docs/FINAL_INTEGRATION.md
A docs/FINAL_VERIFICATION.md
A docs/GUARD_UPDATE.md
A docs/INFRASTRUCTURE_UPDATE.md
A docs/KNOWN_ISSUES.md
A docs/RESEARCH_WORKFLOW.md
A experiments/active/__init__.py
A experiments/active/behavioral_full_training.py
A experiments/active/behavioral_temporal_pilot.py
A experiments/active/behavioral_validation.py
A experiments/active/capra_final.py
A experiments/active/cmose_temporal_pretrain.py
A experiments/active/cmose_transfer_pilot.py
A experiments/active/dense_behavioral_full.py
A experiments/active/dense_behavioral_pilot.py
A experiments/active/dense_behavioral_validation.py
A experiments/active/dense_final_test.py
A experiments/active/dense_test_secondary.py
A experiments/active/engageguard_bottleneck_audit.py
A experiments/active/help_structured_learning.py
A experiments/active/openface_fast_benchmark.py
A experiments/active/student_relative_behavior.py
A experiments/anomaly_hybrid.py
A experiments/architecture_experiments.py
A experiments/auxiliary_spatial.py
A experiments/cmose_grouped.py
A experiments/continuous_capture.py
A experiments/dino_experiments.py
A experiments/evaluate_deviations.py
A experiments/feature_review_experiments.py
A experiments/feature_review_experiments_fixed.py
A experiments/fusion_locked_evaluation.py
A experiments/fusion_nested_selection.py
A experiments/fusion_reliability.py
A experiments/geometry_experiments.py
A experiments/mc3_local_adaptation.py
A experiments/multitask_experiment.py
A experiments/ordinal_experiments.py
A experiments/prepare_raw_frames.py
A experiments/raw_finetune.py
A experiments/registry.json
A experiments/residual_supcon_pilot.py
A experiments/spatial_baselines.py
A experiments/temporal_experiments.py
A experiments/video_encoder_pilot.py
A experiments/video_replay_benchmark.py
A experiments/videomae_local_pilot.py
A live_meeting_report.py
A livekit_transport_probe.py
A meet_invites.py
A src/anomaly/robust_baseline.py
A src/dashboard/final_records.py
A src/dashboard/review_queue.py
A src/models/dense_smoke.py
A src/models/dense_system_benchmark.py
A src/models/live_score_worker.py
A src/models/predict_temporal.py
A src/models/temporal_v2.py
M src/models/train_engagement.py
A src/models/train_temporal.py
A start_live_meet.ps1
A start_meet.ps1
A tests/benchmark_observation.py
A tests/test_archive_access.py
A tests/test_decision_support_v2.py
A tests/test_dense_runtime.py
A tests/test_infrastructure_tunnels.py
A tests/test_livekit_bridge.py
A tests/test_meeting_page.py
A tests/test_visual_signals.py
```

The base comparison uses local references (`main` at `738ee39`, `feature/ui-redesign` at `9d55524`). `git merge-tree --write-tree main feature/ui-redesign` exited `0` (zero conflicts). Refresh remote refs before committing or merging. Keep `research/engageguard-v2`, `feature/ui-redesign`, and checkpoint tags intact.
