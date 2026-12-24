# Controlled demonstration release checklist

The reviewed branch is `research/engageguard-v2`. The working tree combines earlier uncommitted changes and the final engineering pass. At closure the index was empty. These commands are recommendations for the repository owner. No release or publication has been performed.

## Inspect before staging

Run in PowerShell. Stop if the branch, staged changes or file inventory differs from the reviewed state. The current list has 56 paths across four groups. Review the new files individually because ordinary Git diff omits untracked files.

```powershell
Set-Location -LiteralPath 'C:\Users\user\Desktop\EngageGuard'
git status --short --branch
git diff --cached --name-status
git diff --check
git diff --stat
git ls-files --others --exclude-standard
```

Keep both local audit reports with historical session identifiers private. The accidental redirected Git output, stale snapshot temporary file, recordings, backups, test dependencies, DPAPI files, data, model assets and derived sessions stay local. Two legacy weight files already tracked by Git remain unchanged. Ignore rules do not remove tracked content from history. Review existing history separately before any change in repository visibility. Do not publish a copy of the working directory.

## Recommended commit groups

Use one block at a time. Review the staged diff and complete each approved local commit before moving to the next group if separate commits are desired. The headings are suggested subjects. The application group keeps interdependent imports, session checks and browser protocol changes together. The test group includes opt-in external acceptance scripts.

### 1. Exclude local credentials, recordings and private session audits

```powershell
$files = @(
    '.gitignore'
)
git add -- $files
git diff --cached --name-status
git diff --cached --check
git diff --cached
```

### 2. Stabilise meeting lifecycle, observation workers, Guard and instructor review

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
git diff --cached
```

### 3. Cover sampling, consent, reporting, startup and isolated acceptance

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
git diff --cached
```

### 4. Document deployment, research evidence, benchmarks and remaining checks

```powershell
$files = @(
    'README.md'
    'docs/APPLICATION.md'
    'docs/BEHAVIOURAL_ANALYSIS.md'
    'docs/DEMO_INSTRUCTIONS.md'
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
git diff --cached
```

## Release decision

Recheck `git status --short --branch` and review all four groups for private data and local artefacts. Use the [verification commands](FINAL_SYSTEM_VERIFICATION.md) if source changes. Keep evidence of the [short device check](DEMO_INSTRUCTIONS.md) separate from the software results. Before distribution, verify a clean checkout with authorised, separately supplied runtime assets and account-specific profiles. A Git checkout alone lacks the three environments, frozen joblib and detector. Keep external publication and any merge subject to owner review. Describe this as an academic demonstration and include [limitations](KNOWN_LIMITATIONS.md) and [the test protocol deviation](FINAL_RESEARCH_HANDOVER.md).
