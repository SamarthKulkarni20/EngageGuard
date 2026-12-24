# EngageGuard Infrastructure & Lifecycle Update

This is the earlier infrastructure checkpoint. The [final system verification](FINAL_SYSTEM_VERIFICATION.md) supersedes the test counts and external-service status below. The configured laptop now has saved ngrok settings and passed public readiness and LiveKit Cloud checks. The updated remote phone workflow still needs [physical acceptance](DEMO_INSTRUCTIONS.md).

**Date:** 20 December 2026

This update replaces the manual Cloudflare Quick Tunnel and multi-terminal workflow with integrated, single-click startup, DPAPI-protected one-time tunnel configuration, bounded connection management, and automatic invitation origin resolution.

---

## What changed

### 1. Integrated public tunnel management (`EngageGuard_Host/tunnels.py`, `EngageGuard_Host/tunnel_config.py`)
Supports four explicit modes — all exposing **exclusively `http://127.0.0.1:8765`** (the guest meeting gateway), never Studio port `8541`, credentials, archives, model files, or administrative routes:

| Provider | Cost / Account | URL stability | How EngageGuard manages it |
| --- | --- | --- | --- |
| **ngrok** (`ngrok`) — **recommended primary** | Free ngrok account (1 free static dev domain) | Persistent (`https://<your-domain>.ngrok-free.dev/`) | Runs `ngrok http --url=https://<domain> --log=stdout --log-format=json http://127.0.0.1:8765`, passes `NGROK_AUTHTOKEN` only via child env var (or uses existing `ngrok.yml`), verifies JSON `started tunnel` URL matches configured domain, probes `<origin>/health`. |
| **Cloudflare Named Tunnel** (`cloudflare_named`) | Cloudflare account + own domain | Persistent (`https://meet.example.org/`) | Runs `cloudflared tunnel --no-autoupdate --output json run` with `TUNNEL_TOKEN` in child env var (or named tunnel config), waits for `Registered tunnel connection`, probes `<origin>/health`. |
| **Cloudflare Quick Tunnel** (`cloudflare_quick`) | None (zero-account fallback) | Temporary per start (`https://<random>.trycloudflare.com/`) | Runs `cloudflared tunnel --no-autoupdate --output json --url http://127.0.0.1:8765`, auto-parses the assigned `*.trycloudflare.com` URL, validates strict HTTPS origin, probes `<origin>/health`, and updates `lobby.origins` and invitations automatically before publishing. |
| **Local-only** (`local`) | None | `http://127.0.0.1:8765/` | No external tunnel spawned; same-computer testing only (LiveKit Cloud still transports media). |

Key lifecycle guarantees:
- **Never switches providers silently** during an active meeting.
- **No secrets in argv, URLs, logs, or UI**: `NGROK_AUTHTOKEN` and `TUNNEL_TOKEN` are passed strictly in the tunnel subprocess environment (with `LIVEKIT_*` and unrelated provider env vars stripped). All error/status strings pass through `redact()`.
- **Bounded retries with exponential backoff**: Startup retries at most twice (`1.5s`, `3s`); non-retryable failures (`missing_executable`, `auth_failed`, `domain_conflict`, `usage_limit`, `invalid_url`, `url_mismatch`) stop immediately without loops. Public `/health` probe retries up to 3 times (`1s`, `2s` backoff).
- **Non-blocking failure**: A failed tunnel emits `tunnel_error`, cleans up the tunnel and guest server, emits no invitations, and leaves Studio, local replay/webcam analysis, history, and settings fully accessible.
- **Clean shutdown**: Stopping a meeting cancels the tunnel monitor, stops `TunnelProcess` (`terminate()` → 5s wait → `kill()`), closes the guest server, stops the analyzer, revokes/deletes the LiveKit room, and persists lifecycle status. If Studio's child host ever hangs on shutdown, `controller.py` uses Windows `taskkill /T /F /PID` strictly on its own spawned PID.
- **Mid-meeting recovery**: If a tunnel crashes while a meeting is active, `monitor_tunnel()` updates status to `disconnected` and exposes the **Reconnect** button (same provider only, 5s cooldown).

### 2. One-time encrypted configuration (`pages/Meetings.py`, `EngageGuard_Host/tunnel_config.py`)
- Saved separately at `%LOCALAPPDATA%\EngageGuard\tunnel_profile.dpapi` (Windows user-scoped DPAPI), preserving existing `%LOCALAPPDATA%\EngageGuard\host_profile.dpapi` untouched.
- LiveKit credentials remain strictly in the native Windows Tkinter dialog (never in browser DOM).
- Tunnel token inputs are **write-only** (`type="password"`, cleared on rerun, never echoed back). Existing `ngrok config add-authtoken` (`ngrok.yml`) and `~/.cloudflared/*.yml` setups are detected automatically without re-entry.
- Includes provider installation status, auth status, **Test connection**, **Reconnect**, **Use local-only mode**, and **Clear tunnel configuration** (requires explicit confirmation checkbox; preserves LiveKit credentials and saved `outputs/`).

### 3. Single-click startup (`Start EngageGuard.cmd`, `EngageGuard_Host/launch.py`)
- Resolves project root independently of working directory.
- Validates `.venv`, `.venv-livekit`, and `.venv-geometry` exist, checks frozen checkpoint and face landmarker availability (warns without blocking history/settings if missing).
- Strips `LIVEKIT_*`, `NGROK_*`, and `TUNNEL_TOKEN*` from parent env before spawning Streamlit.
- Detects an existing healthy Studio instance (`studio.lock` + `/_stcore/health`) and opens a fresh single-use ticketed tab instead of failing.
- Detects genuine port `8541` conflicts without killing unrelated processes.
- Warns if guest port `8765` is busy without blocking local Studio access.
- Single console window; prints `[1/5]`–`[5/5]` progress.

### 4. Guest service readiness & temporary workaround cleanup
- Added read-only `GET /health` to `EngageGuard_Host/session.py` returning `{"service": "engageguard-meet", "status": "ok"}` (no room IDs, participant info, or secrets) so local and public readiness probes verify the tunnel forwards specifically to the EngageGuard guest gateway.
- Executable discovery explicitly **excludes the `Downloads` folder** (`find_executable` rejects any override pointing inside `Downloads`). It checks `PATH`, `%LOCALAPPDATA%\EngageGuard\bin\`, WinGet links/packages, `%LOCALAPPDATA%\ngrok\`, `%LOCALAPPDATA%\Programs\`, and `%ProgramFiles%`.
- Fixed stale port reference in legacy `EngageGuard_Host/meeting_host.py` (`127.0.0.1:8501/` → `127.0.0.1:8541/`).
- No research experiments, frozen checkpoints, historical outputs, or unrelated user files were modified or deleted.

---

## Files modified / added

**Added:**
- `EngageGuard_Host/tunnel_config.py`
- `EngageGuard_Host/tunnels.py`
- `tests/test_infrastructure_tunnels.py`
- `docs/INFRASTRUCTURE_UPDATE.md`
- `docs/FIRST_TIME_SETUP.md`
- `docs/DEMO_INSTRUCTIONS.md`

**Modified:**
- `EngageGuard_Host/session.py` (`GET /health`, `TunnelProcess` integration, dynamic origins, `RECONNECT_TUNNEL`, `monitor_tunnel`, guaranteed tunnel cleanup)
- `EngageGuard_Host/controller.py` (`tunnel` status tracking, `reconnect_tunnel()`, `run_diagnostics()`, Windows process-tree fallback kill on own PID)
- `EngageGuard_Host/launch.py` (5-step startup checks, secret env stripping, healthy-instance reopen, guest port warning)
- `EngageGuard_Host/meeting_host.py` (legacy Studio link updated from `8501` to `8541`)
- `Start EngageGuard.cmd` (checks all 3 virtual environments)
- `pages/Meetings.py` (compact 5-metric connection status strip, **Test connection**, **Reconnect**, collapsed **Connection settings** panel with write-only DPAPI tunnel settings)
- `EngageGuard_Host/tests/test_session.py` (`/health` check, dynamic Quick Tunnel session & failure cleanup tests)
- `README.md`, `docs/APPLICATION.md`

---

## Verification results (20 December 2026)

| Suite / Check | Result | Scope |
| --- | --- | --- |
| `.\.venv\Scripts\python.exe -m pytest tests EngageGuard_Host/tests/test_host.py -o addopts= -q` | **91 passed** (52.03s) | Includes new `tests/test_infrastructure_tunnels.py` (DPAPI roundtrip/reuse/clear, URL validation, Downloads rejection, command secret/port isolation, redaction, ngrok/cloudflared parsers, start/discover/mismatch/retry/timeout/crash/probe, launcher checks, Meetings UI AppTest). |
| `.\.venv-livekit\Scripts\python.exe -m unittest EngageGuard_Host.tests.test_session -v` | **13 passed** (7.890s) | Includes `GET /health`, dynamic Quick Tunnel origin update, failed tunnel cleanup without emitting invites, Guard auth/rollback/rotation. |
| `node --test tests/meeting_client.test.js` | **11 passed** (179.68ms) | Guest consent, roles, Guard keyboard/sound, async resume race. |
| `.\.venv\Scripts\python.exe tests/replay_acceptance.py` | **EXIT 0** | Frozen predictor + real blank AVI replay. |
| `.\.venv\Scripts\python.exe tests/browser_guard_local.py` | **EXIT 0** | Real Chromium camera replay, keyboard count, sound warning, withdrawal. |
| Isolated E2E (`e2e_isolated.py` stages 2 & 3) | **PASS** | Ephemeral Streamlit `:53645` (health, lock, single-use ticket, 4 pages clean, 0 app/page errors, 4 benign `/Meetings/_stcore/*` probes) + real aiohttp `Lobby` + 3 Chromium contexts (404 host isolation, role/fullscreen, brief vs sustained sound, keyboard count, withdrawal, archive persistence). |

---

## External dependencies at the earlier checkpoint

- The initial infrastructure tests preceded ngrok installation and permanent domain configuration.
  - `cloudflared.exe` (`2026.12.0`) currently exists only in `C:\Users\user\Downloads\cloudflared.exe`, which EngageGuard deliberately ignores. Move it to `%LOCALAPPDATA%\EngageGuard\bin\` or install via `winget install Cloudflare.cloudflared` to use Cloudflare tunnels.
  - Cloudflare Named Tunnel requires a Cloudflare account, owned domain, and Zero Trust ingress rule pointing to `http://127.0.0.1:8765`.
- The later Cloud run created and ended a real room. The interactive double-click check of `Start EngageGuard.cmd` remains for manual confirmation.
- On free **ngrok** dev domains, a student's browser shows a one-time ngrok warning page (`Visit Site`) on first visit; subsequent API calls pass normally.
