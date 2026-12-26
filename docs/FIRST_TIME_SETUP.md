# EngageGuard First-Time Setup (Windows)

Complete these steps **once**. Afterward, everyday meetings start with a single double-click on **Start EngageGuard.cmd**.

The demonstration laptop already has the saved LiveKit profile and permanent ngrok configuration. Leave both in place and use [everyday startup](DEMO_INSTRUCTIONS.md). For another machine first restore the [three environments and local research assets](FINAL_SYSTEM_VERIFICATION.md) and configure credentials under that Windows account.

---

## 1. Prerequisites already present on this workstation
- Three Python 3.11.9 environments: `.venv`, `.venv-livekit`, `.venv-geometry`
- Frozen model checkpoint under `experiments/results/` and MediaPipe asset under `D:\EngageGuardData` (or `ENGAGEGUARD_DATA_ROOT`)
- Saved LiveKit profile (if previously configured): `%LOCALAPPDATA%\EngageGuard\host_profile.dpapi`

---

## Recreating the local runtime on another Windows computer

Use a trusted checkout and Python 3.11 with Tk. Keep the three environments separate. The following commands describe the key installed versions on the demonstration laptop. Transitive packages are not locked. A clean installation on a second PC remains unverified. Skip these commands on the configured laptop.

```powershell
py -3.11 -m venv .venv
py -3.11 -m venv .venv-geometry
py -3.11 -m venv .venv-livekit
.\.venv\Scripts\python.exe -m pip install streamlit==1.66.0 numpy==1.26.4 pandas==2.2.3 scikit-learn==1.5.2 scipy==1.17.1 joblib==1.6.0 Pillow==10.4.0
.\.venv-geometry\Scripts\python.exe -m pip install mediapipe==0.10.21 opencv-contrib-python==4.10.0.84 numpy==1.26.4 protobuf==4.25.9
.\.venv-livekit\Scripts\python.exe -m pip install livekit==1.3.0 livekit-api==2.0.1 livekit-protocol==2.0.1 aiohttp==3.14.5 numpy==2.4.6 PyJWT==2.15.1 protobuf==7.37.0
```

The root requirements file describes the earlier prototype. Obtain these authorised, matching assets separately from the project owner. Preserve the names and folder structure.

| Base directory | Required files |
| --- | --- |
| Repository | `experiments/results/dense_behavioral_full_20261209_130603_175567/candidate.joblib` and `evaluation.json` in the same folder |
| `D:\EngageGuardData` or the directory named by `ENGAGEGUARD_DATA_ROOT` | `pretrained/face_landmarker_v1.task` and `cache/blendshapes_dense32_full_train_v1/complete.json` |

Verify the marker, versions and frozen predictor before using the application. Keep the checksum checks enabled. A dataset is needed only for the authorised fixture tests.

```powershell
.\.venv\Scripts\python.exe -c "from src.models.dense_runtime import configuration,load_predictor; print(configuration()['protocol'],load_predictor().n_features_in_)"
.\.venv\Scripts\python.exe tests/replay_acceptance.py
```

Expect 156 features, a matched prediction and an insufficient result for the generated blank clip. Launch **Start EngageGuard.cmd**. Use **Local analysis** to test an authorised file or the experimental webcam. A complete window requires at least 24 usable samples out of 32 for a score. Configure LiveKit and the guest tunnel for meetings. Keep the existing Windows profile on its original machine. On a new machine enter credentials locally and leave real session archives out of the checkout.

## 2. Choose one public connectivity option

> **Security rule:** Every tunnel option exposes **only** `http://127.0.0.1:8765` (the guest meeting page). Never forward port `8541` (Instructor Studio).

### Option A — ngrok persistent free dev domain (Recommended primary)
1. Create a free account at https://dashboard.ngrok.com/ and claim your assigned **free static dev domain** (for example, `your-name.ngrok-free.dev`).
2. Copy your **authtoken** from **Your Authtoken** in the ngrok dashboard.
3. Install the ngrok CLI (in Windows PowerShell):
   ```powershell
   winget install --id ngrok.ngrok -e
   ```
   *(Alternatively, place `ngrok.exe` in `%LOCALAPPDATA%\EngageGuard\bin\`.)*
4. Double-click **Start EngageGuard.cmd** → open **Meetings** → expand **Connection settings**:
   - **Tunnel provider:** `ngrok (persistent free domain — recommended)`
   - **Persistent public domain:** `your-name.ngrok-free.dev`
   - **ngrok authtoken:** paste once in the masked field. EngageGuard uses Windows DPAPI and can also detect an existing CLI configuration.
   - Click **Save tunnel settings**.
5. Click **Test connection** to check the configured services. During an active meeting, confirm the public invitation works from a separate device using the [demo check](DEMO_INSTRUCTIONS.md). A successful health check alone cannot establish that a remote browser will join.

*Free-plan note:* On a free ngrok domain, students see a one-time ngrok notice page on first visit and click **Visit Site** to enter EngageGuard Meet.

### Option B — Cloudflare Named Tunnel (If you own a domain)
1. Add your domain to Cloudflare and open **Zero Trust → Networks → Tunnels → Create a tunnel** (Cloudflared).
2. Add a **Public Hostname** route pointing to service **`HTTP://127.0.0.1:8765`** (for example, `meet.example.org → http://127.0.0.1:8765`).
3. Copy the tunnel token shown on the connector setup screen.
4. Install `cloudflared` (never leave it in `Downloads`):
   ```powershell
   winget install --id Cloudflare.cloudflared -e
   ```
   *(If you already downloaded `cloudflared.exe` into `Downloads`, move it to `$env:LOCALAPPDATA\EngageGuard\bin\cloudflared.exe` — PowerShell:)*
   ```powershell
   New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\EngageGuard\bin" | Out-Null
   Move-Item "$env:USERPROFILE\Downloads\cloudflared.exe" "$env:LOCALAPPDATA\EngageGuard\bin\cloudflared.exe"
   ```
5. In **Meetings → Connection settings**:
   - **Tunnel provider:** `Cloudflare Named Tunnel (own domain)`
   - **Persistent public domain:** `meet.example.org`
   - **Cloudflare Tunnel token:** paste once (encrypted via Windows DPAPI).
   - Click **Save tunnel settings**.

### Option C — Cloudflare Quick Tunnel (Temporary fallback, no account)
1. Install `cloudflared` (or move your existing `cloudflared.exe` to `%LOCALAPPDATA%\EngageGuard\bin\` as shown in Option B step 4).
2. In **Meetings → Connection settings**, select **Cloudflare Quick Tunnel (temporary fallback)** and click **Save tunnel settings**.
3. Each meeting automatically requests a fresh `https://*.trycloudflare.com/` URL, verifies `/health`, and places the real URL in the invitation box.

*Note:* Quick Tunnel URLs change every meeting and are subject to Cloudflare rate limits.

### Option D — Local-only mode (Same computer)
Choose **Local-only (this computer only)** under **Meetings → Connection settings → Tunnel provider**, then save. Leave the custom guest address blank. LiveKit Cloud still transports meeting media. Switching providers can replace the saved tunnel credentials.

---

## 3. Configure LiveKit once (skip if already saved)
If **Connection settings** shows **LiveKit · Credentials saved**, keep the existing Windows profile.

Otherwise:
1. Create a free LiveKit Cloud project at https://cloud.livekit.io/.
2. Click **Set up LiveKit** (or **Edit LiveKit credentials**) in **Meetings**.
3. Enter your `wss://<project>.livekit.cloud` URL, API key, and API secret in the native Windows dialog, then click **Save settings**.

---

## 4. Troubleshooting quick reference

For missing keyboard reports, choose **Allow observation** once and tap the activity pad. Check the edit counter first, then wait for **Count delivered**. The local test pad never reports. Check microphone and camera availability independently. The browser must allow device access. Page visibility needs a supported browser and can report late after suspension. See the [Guard evidence](GUARD_VERIFICATION.md) and [release report](FINAL_RELEASE_REPORT.md).

| Symptom | Action |
| --- | --- |
| `CLI missing` / `missing_executable` | Install via `winget` or move the `.exe` into `%LOCALAPPDATA%\EngageGuard\bin\`. Do not leave executables inside `Downloads`. |
| `auth_failed` | Re-enter your ngrok authtoken or Cloudflare Tunnel token in **Connection settings**, or verify `ngrok config add-authtoken`. |
| `domain_conflict` (`ERR_NGROK_334`) | Another ngrok session is already using your static domain. Close it and start again. |
| `usage_limit` | Provider quota/rate limit reached. Wait before retrying or switch provider in **Connection settings** (never mid-meeting). |
| `Port 8541 is in use` | Another program owns port `8541`. Close that program (EngageGuard never kills unrelated processes). |
| `Port busy` on `8765` | End the previous meeting or close the unrelated server holding port `8765`. Studio remains usable for local analysis and history. |
| `Public URL check failed (wrong_target)` | Ensure your tunnel/ingress points to **`http://127.0.0.1:8765`**, not `8541` or another service. |
| Tunnel drops during a meeting | Click **Reconnect** beside the access warning in **Meetings**. If it cannot recover, click **End meeting → End for everyone** and check settings. |
| LiveKit `revocation_error` on end | Confirm the room is gone in the LiveKit Cloud dashboard and ask guests to close their tabs. |
| Reset tunnel settings only | Check **Confirm clearing saved tunnel settings and switching to local access** and click **Clear tunnel configuration** (LiveKit credentials and saved observations remain intact). |
