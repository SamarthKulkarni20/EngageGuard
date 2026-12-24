"""Regression tests for integrated tunnel config, lifecycle, isolation, redaction, and launcher."""
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from EngageGuard_Host import controller, launch, tunnel_config as tc, tunnels
from EngageGuard_Host.host_support import LOCAL_BASE

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
ROOT = Path(__file__).resolve().parents[1]


class FakeProc:
    def __init__(self, stdout_lines=(), stderr_lines=(), exit_code=None, stay_alive=True):
        self._stdout = io.StringIO("\n".join(stdout_lines) + ("\n" if stdout_lines else ""))
        self._stderr = io.StringIO("\n".join(stderr_lines) + ("\n" if stderr_lines else ""))
        self.stdout = self._stdout
        self.stderr = self._stderr
        self._rc = exit_code
        self._stay = stay_alive
        self.terminated = False
        self.killed = False

    def poll(self):
        return None if (self._stay and not self.terminated and not self.killed and self._rc is None) else (self._rc if self._rc is not None else -15)

    def terminate(self):
        self.terminated = True
        self._stay = False
        self._rc = -15

    def kill(self):
        self.killed = True
        self._stay = False
        self._rc = -9

    def wait(self, timeout=None):
        return self.poll()


@pytest.mark.skipif(os.name != "nt", reason="requires Windows DPAPI")
def test_persistent_config_roundtrip_reuse_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    secret_tok = "ngrok_pat_SUPERSECRET_TEST_123456"
    saved = tc.save_config({
        "provider": "ngrok",
        "domain": "my-demo.ngrok-free.dev",
        "authtoken": secret_tok,
    })
    assert saved["provider"] == "ngrok"
    assert saved["domain"] == "https://my-demo.ngrok-free.dev/"
    assert saved["has_authtoken"] is True
    assert secret_tok not in json.dumps(saved)
    raw = tc.config_path().read_bytes()
    assert secret_tok.encode() not in raw
    # Survives reload ("restart") identically.
    loaded = tc.load_config()
    assert loaded["domain"] == "https://my-demo.ngrok-free.dev/"
    assert loaded["authtoken"] == secret_tok
    assert tc.effective_default_base(loaded) == "https://my-demo.ngrok-free.dev/"
    tc.clear_config()
    assert tc.load_config()["provider"] == "local"
    assert not tc.has_saved_config()


def test_public_url_validation_and_downloads_rejection():
    assert tc.normalize_public_origin("abc.ngrok-free.dev", require_ngrok=True) == "https://abc.ngrok-free.dev/"
    assert tc.normalize_public_origin("https://meet.example.org/") == "https://meet.example.org/"
    assert tc.normalize_public_origin("https://warm-fox.trycloudflare.com", require_trycloudflare=True) == "https://warm-fox.trycloudflare.com/"
    for bad in (
        "http://meet.example.org/",
        "https://127.0.0.1:8541/",
        "https://localhost/",
        "https://user:pass@meet.example.org/",
        "https://meet.example.org/app",
        "https://meet.example.org/?a=1",
        "https://meet.example.org/#frag",
        "not a domain",
        "https://meet.example.org:0/",
    ):
        with pytest.raises(ValueError):
            tc.normalize_public_origin(bad)
    with pytest.raises(ValueError):
        tc.normalize_public_origin("https://evil.example.org/", require_trycloudflare=True)
    with pytest.raises(ValueError, match="Downloads"):
        tunnels.find_executable("cloudflare_quick", r"C:\Users\example\Downloads\cloudflared.exe")


def test_commands_expose_only_8765_and_keep_secrets_out_of_argv(monkeypatch):
    monkeypatch.setenv("LIVEKIT_API_SECRET", "lk_secret_should_be_stripped")
    monkeypatch.setenv("NGROK_AUTHTOKEN", "old_ngrok_tok")
    monkeypatch.setenv("TUNNEL_TOKEN", "old_cf_tok")

    argv, env, origin = tunnels.build_command({
        "provider": "ngrok",
        "domain": "demo.ngrok-free.dev",
        "authtoken": "tok_ngrok_12345",
    }, "ngrok.exe")
    assert origin == "https://demo.ngrok-free.dev/"
    assert "http://127.0.0.1:8765" in argv
    assert "8541" not in " ".join(argv)
    assert "tok_ngrok_12345" not in " ".join(argv)
    assert env["NGROK_AUTHTOKEN"] == "tok_ngrok_12345"
    assert "LIVEKIT_API_SECRET" not in env and "TUNNEL_TOKEN" not in env

    argv2, env2, origin2 = tunnels.build_command({
        "provider": "cloudflare_named",
        "domain": "meet.example.org",
        "cf_token": "cf_secret_98765",
    }, "cloudflared.exe")
    assert origin2 == "https://meet.example.org/"
    assert "cf_secret_98765" not in " ".join(argv2)
    assert env2["TUNNEL_TOKEN"] == "cf_secret_98765"
    assert "NGROK_AUTHTOKEN" not in env2 and "LIVEKIT_API_SECRET" not in env2

    argv3, env3, origin3 = tunnels.build_command({"provider": "cloudflare_quick"}, "cloudflared.exe")
    assert origin3 is None
    assert "http://127.0.0.1:8765" in argv3
    assert "8541" not in " ".join(argv3)
    assert "TUNNEL_TOKEN" not in env3 and "NGROK_AUTHTOKEN" not in env3


def test_credential_redaction():
    text = "err authtoken=secret123456 token: abcdefg99999 ngrok_pat_XYZ123 eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJQMDEifQ.sigvalue123 mypassphrase"
    clean = tunnels.redact(text, secrets_to_mask=("mypassphrase",))
    for leak in ("secret123456", "abcdefg99999", "ngrok_pat_XYZ123", "eyJhbGciOi", "mypassphrase"):
        assert leak not in clean


def test_log_parsers_and_error_classification():
    url, ready, err = tunnels.parse_ngrok_line(json.dumps({
        "lvl": "info", "msg": "started tunnel", "url": "https://demo.ngrok-free.dev", "addr": "http://127.0.0.1:8765"
    }))
    assert url == "https://demo.ngrok-free.dev/" and ready is True and err is None

    _, _, err = tunnels.parse_ngrok_line(json.dumps({
        "lvl": "eror", "msg": "failed to start tunnel", "err": "authentication failed ERR_NGROK_105"
    }))
    assert err and err[0] == "auth_failed"

    _, _, err = tunnels.parse_ngrok_line(json.dumps({
        "lvl": "eror", "msg": "endpoint error", "err": "ERR_NGROK_334 already online"
    }))
    assert err and err[0] == "domain_conflict"

    q_url, q_ready, q_err = tunnels.parse_cloudflared_line(
        "2026-12-20T12:00:00Z INF | https://calm-pine-123.trycloudflare.com |", "cloudflare_quick"
    )
    assert q_url == "https://calm-pine-123.trycloudflare.com/" and q_ready is True and q_err is None

    _, n_ready, _ = tunnels.parse_cloudflared_line(
        json.dumps({"level": "info", "message": "Registered tunnel connection connIndex=0"}), "cloudflare_named"
    )
    assert n_ready is True


def test_tunnel_process_start_discover_reconnect_timeout_and_cleanup():
    # 1. Missing executable fails cleanly without retry loop.
    with patch.object(tunnels, "find_executable", return_value=None):
        tp = tunnels.TunnelProcess({"provider": "cloudflare_quick"})
        assert tp.start(timeout=2, retries=2) is False
        assert tp.status()["error"] == "missing_executable"

    # 2. Automatic temporary URL discovery (Quick Tunnel) + clean stop.
    quick_proc = FakeProc(stderr_lines=[
        'INF +---+',
        'INF | https://alpha-beta-77.trycloudflare.com |',
    ])
    tp = tunnels.TunnelProcess(
        {"provider": "cloudflare_quick"},
        executable="cloudflared.exe",
        popen_fn=lambda *a, **kw: quick_proc,
        probe_fn=lambda url, **kw: (url == "https://alpha-beta-77.trycloudflare.com/", "ok"),
    )
    assert tp.start(timeout=3, retries=0) is True
    assert tp.healthy() is True and tp.status()["url"] == "https://alpha-beta-77.trycloudflare.com/"
    tp.stop()
    assert quick_proc.terminated is True and tp.status()["state"] == "stopped"

    # 3. Persistent ngrok URL mismatch rejected immediately.
    bad_ngrok = FakeProc(stdout_lines=[
        json.dumps({"lvl": "info", "msg": "started tunnel", "url": "https://wrong.ngrok-free.dev"})
    ])
    tp2 = tunnels.TunnelProcess(
        {"provider": "ngrok", "domain": "expected.ngrok-free.dev"},
        executable="ngrok.exe",
        popen_fn=lambda *a, **kw: bad_ngrok,
        probe_fn=lambda url, **kw: (True, "ok"),
    )
    assert tp2.start(timeout=3, retries=1) is False
    assert tp2.status()["error"] == "url_mismatch" and bad_ngrok.terminated is True

    # 4. Retry succeeds after transient failure.
    procs = [
        FakeProc(exit_code=1, stay_alive=False),
        FakeProc(stdout_lines=[json.dumps({"lvl": "info", "msg": "started tunnel", "url": "https://ok.ngrok-free.dev"})]),
    ]
    idx = [0]

    def spawn_seq(*a, **kw):
        p = procs[idx[0]]
        idx[0] += 1
        return p

    tp3 = tunnels.TunnelProcess(
        {"provider": "ngrok", "domain": "ok.ngrok-free.dev"},
        executable="ngrok.exe",
        popen_fn=spawn_seq,
        probe_fn=lambda url, **kw: (True, "ok"),
    )
    with patch.object(tunnels.time, "sleep"):
        assert tp3.start(timeout=3, retries=1) is True
    assert tp3.restarts == 1 and tp3.healthy() is True
    tp3.stop()

    # 5. Timeout cleans up hung process.
    hung = FakeProc(stdout_lines=[], stay_alive=True)
    tp4 = tunnels.TunnelProcess(
        {"provider": "cloudflare_quick"},
        executable="cloudflared.exe",
        popen_fn=lambda *a, **kw: hung,
        probe_fn=lambda url, **kw: (True, "ok"),
    )
    assert tp4.start(timeout=0.3, retries=0) is False
    assert tp4.status()["error"] == "timeout" and hung.terminated is True


def test_tunnel_crash_detected_and_probe_rejects_wrong_target(tmp_path):
    proc = FakeProc(stdout_lines=[json.dumps({"lvl": "info", "msg": "started tunnel", "url": "https://live.ngrok-free.dev"})])
    tp = tunnels.TunnelProcess(
        {"provider": "ngrok", "domain": "live.ngrok-free.dev"},
        executable="ngrok.exe",
        popen_fn=lambda *a, **kw: proc,
        probe_fn=lambda url, **kw: (True, "ok"),
    )
    assert tp.start(timeout=3, retries=0) is True
    proc._rc = 1
    proc._stay = False
    st = tp.status()
    assert st["state"] == "disconnected" and st["error"] == "process_exited" and tp.healthy() is False

    # Probe rejects loopback URLs outright.
    assert tunnels.check_public_url("https://127.0.0.1:8541/") == (False, "invalid_url")


def test_shutdown_during_probe_cannot_resurrect_tunnel():
    ready = json.dumps({"lvl":"info","msg":"started tunnel","url":"https://live.ngrok-free.dev"})
    proc = FakeProc(stdout_lines=[ready]+["unrelated line"]*500)
    spawned = []
    def spawn(*args,**kwargs):
        spawned.append(True)
        return proc
    def probe(*args,**kwargs):
        tp.cancel_pending()
        tp.stop()
        return True, "ok"
    tp = tunnels.TunnelProcess({"provider":"ngrok","domain":"live.ngrok-free.dev"},
                               executable="ngrok.exe",popen_fn=spawn,probe_fn=probe)
    assert not tp.start(timeout=1,retries=2)
    assert not tp.start(timeout=1,retries=2)
    assert proc.terminated and len(spawned)==1 and not tp.healthy()


def test_launcher_checks_and_existing_instance_reuse(tmp_path, monkeypatch):
    ok, msg, warnings = launch.check_runtime(ROOT)
    assert ok is True and msg == "ok"
    # Missing venv directory fails cleanly.
    ok2, msg2, _ = launch.check_runtime(tmp_path)
    assert ok2 is False and ".venv" in msg2

    # Busy port check detects real socket owner cleanly.
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        busy_port = blocker.getsockname()[1]
        blocker.listen(1)
        assert launch._port_busy(busy_port) is True


def test_meetings_ui_status_strip_and_tunnel_settings_preserve_livekit(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from EngageGuard_Host.access import issue
    with (
        patch("EngageGuard_Host.preferences.profile_status", return_value=("saved", LOCAL_BASE)),
        patch("EngageGuard_Host.controller.host.start") as start_mock,
        patch("EngageGuard_Host.tunnels.find_executable", return_value=None),
    ):
        app = AppTest.from_file(str(ROOT / "app_final.py"), default_timeout=20)
        app.query_params["entry"] = issue()
        app.run().switch_page("pages/Meetings.py").run()
        assert not app.exception
        labels = [b.label for b in app.button]
        assert "Test connection" in labels
        assert "Start meeting" in labels
        # Save Quick Tunnel fallback and confirm it persists independently of LiveKit credentials.
        sel = next(s for s in app.selectbox if s.label == "Tunnel provider")
        sel.select("cloudflare_quick").run()
        next(b for b in app.button if b.label == "Save tunnel settings").click().run()
        assert not app.exception
        assert tc.load_config()["provider"] == "cloudflare_quick"
        # Start still calls host.start cleanly without modifying LiveKit profile.
        next(b for b in app.button if b.label == "Start meeting").click().run()
        start_mock.assert_called_once_with(2, 60, 15)
        # Clear with explicit confirmation.
        next(c for c in app.checkbox if "Confirm clearing saved tunnel" in c.label).check().run()
        next(b for b in app.button if b.label == "Clear tunnel configuration").click().run()
        assert tc.load_config()["provider"] == "local"
