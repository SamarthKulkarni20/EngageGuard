"""Managed public HTTPS tunnels exposing exclusively 127.0.0.1:8765 (guest service)."""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from .host_support import LOCAL_BASE
from .tunnel_config import normalize_public_origin, validate_config

GUEST_HOST = "127.0.0.1"
GUEST_PORT = urlsplit(LOCAL_BASE).port or 8765
GUEST_TARGET = f"http://{GUEST_HOST}:{GUEST_PORT}"
FORBIDDEN_PORTS = (8541, 8501)

TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com", re.I)
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
SECRET_KV_RE = re.compile(r"(?i)((?:authtoken|tunnel[_-]?token|api[_-]?secret|api[_-]?key|token|authorization|bearer)[\s:=]+)[\"']?[^\s\"',}]+")
PAT_RE = re.compile(r"ngrok_pat_[A-Za-z0-9_]+")
NGROK_CODE_RE = re.compile(r"ERR_NGROK_\d+")


def redact(text, secrets_to_mask=()):
    """Strip any authentication tokens, JWTs, or secret strings from logs/errors."""
    out = str(text or "")
    for secret in secrets_to_mask:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED]")
    out = JWT_RE.sub("[REDACTED_JWT]", out)
    out = PAT_RE.sub("[REDACTED_TOKEN]", out)
    out = SECRET_KV_RE.sub(r"\1[REDACTED]", out)
    return out.strip()[:300]


def candidate_paths(binary_name):
    """Standard installation locations only. Explicitly excludes the Downloads folder."""
    exe_name = binary_name + (".exe" if os.name == "nt" else "")
    dirs = []
    local = os.environ.get("LOCALAPPDATA")
    pf = os.environ.get("ProgramFiles")
    pf86 = os.environ.get("ProgramFiles(x86)")
    if local:
        dirs.extend([
            Path(local) / "EngageGuard" / "bin",
            Path(local) / "Microsoft" / "WinGet" / "Links",
            Path(local) / binary_name,
            Path(local) / "Programs" / binary_name,
        ])
        # WinGet packages may live in versioned subdirectories under Packages.
        winget_pkgs = Path(local) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.is_dir():
            prefix = "ngrok." if binary_name == "ngrok" else "Cloudflare.cloudflared"
            try:
                for match in sorted(winget_pkgs.glob(f"{prefix}*/{exe_name}")):
                    if match.is_file():
                        return [match] + [d / exe_name for d in dirs]
            except OSError:
                pass
    if pf:
        dirs.append(Path(pf) / binary_name)
    if pf86:
        dirs.append(Path(pf86) / binary_name)
    return [d / exe_name for d in dirs]


def find_executable(provider, override=""):
    """Locate ngrok or cloudflared without relying on the Downloads folder."""
    if provider == "local":
        return None
    binary = "ngrok" if provider == "ngrok" else "cloudflared"
    if override:
        p = Path(override).expanduser()
        if "downloads" in [part.lower() for part in p.parts]:
            raise ValueError("Move the tunnel executable out of the Downloads folder (for example to %LOCALAPPDATA%\\EngageGuard\\bin\\).")
        if p.is_file():
            return str(p)
        raise FileNotFoundError(f"Configured {binary} executable was not found.")
    found = shutil.which(binary)
    if found:
        return found
    for path in candidate_paths(binary):
        if path.is_file():
            return str(path)
    return None


def _clean_env(extra):
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith(("LIVEKIT_", "NGROK_", "TUNNEL_TOKEN"))
    }
    env.update(extra)
    return env


def build_command(cfg, executable):
    """Build (argv, env, expected_origin) exposing ONLY http://127.0.0.1:8765."""
    clean = validate_config(cfg)
    provider = clean["provider"]
    if provider == "local":
        raise ValueError("No tunnel command needed for local-only mode.")
    if not executable:
        raise FileNotFoundError("Tunnel executable not installed.")
    if provider == "ngrok":
        origin = clean["domain"]
        host = urlsplit(origin).netloc
        extra = {"NGROK_AUTHTOKEN": clean["authtoken"]} if clean["authtoken"] else {}
        argv = [
            str(executable), "http",
            f"--url=https://{host}",
            "--log=stdout",
            "--log-format=json",
            GUEST_TARGET,
        ]
        return argv, _clean_env(extra), origin
    if provider == "cloudflare_named":
        origin = clean["domain"]
        if clean["cf_token"]:
            argv = [str(executable), "tunnel", "--no-autoupdate", "--output", "json", "run"]
            extra = {"TUNNEL_TOKEN": clean["cf_token"]}
            return argv, _clean_env(extra), origin
        if clean["tunnel_name"]:
            argv = [str(executable), "tunnel", "--no-autoupdate", "--output", "json", "run", clean["tunnel_name"]]
            return argv, _clean_env({}), origin
        raise ValueError("Configure a Cloudflare Tunnel token or named tunnel before starting.")
    if provider == "cloudflare_quick":
        argv = [str(executable), "tunnel", "--no-autoupdate", "--output", "json", "--url", GUEST_TARGET]
        return argv, _clean_env({}), None
    raise ValueError("Unsupported tunnel provider.")


def classify_error(line, provider):
    low = line.lower()
    if provider == "ngrok":
        m = NGROK_CODE_RE.search(line)
        code = m.group(0) if m else ""
        if any(k in low for k in ("authtoken", "err_ngrok_105", "err_ngrok_107", "err_ngrok_108", "err_ngrok_4018", "authentication failed", "invalid authtoken")):
            return "auth_failed", "ngrok authentication failed. Verify your authtoken." + (f" ({code})" if code else "")
        if any(k in low for k in ("err_ngrok_334", "already online", "endpoint is already")):
            return "domain_conflict", "Your ngrok domain is already active in another session." + (f" ({code})" if code else "")
        if any(k in low for k in ("err_ngrok_109", "err_ngrok_112", "err_ngrok_324", "err_ngrok_725", "quota", "limit", "too many")):
            return "usage_limit", "ngrok account limit reached." + (f" ({code})" if code else "")
        if any(k in low for k in ("no such host", "lookup ", "dns")):
            return "dns_error", "DNS lookup failed while connecting to ngrok."
        if any(k in low for k in ("failed to connect", "connection refused", "network is unreachable", "dial tcp")):
            return "network_error", "Could not reach ngrok. Check your internet connection."
        if code:
            return "tunnel_error", f"ngrok reported {code}."
    else:
        if any(k in low for k in ("unauthorized", "invalid token", "provided tunnel token is not valid", "failed to decode", "cannot authenticate")):
            return "auth_failed", "Cloudflare Tunnel authentication failed. Verify your tunnel token."
        if any(k in low for k in ("rate limit", "429", "too many requests")):
            return "usage_limit", "Cloudflare Tunnel rate limit reached. Wait briefly and retry."
        if any(k in low for k in ("no such host", "lookup ", "dns")):
            return "dns_error", "DNS lookup failed while connecting to Cloudflare."
        if any(k in low for k in ("network is unreachable", "connection refused", "dial tcp", "failed to dial")):
            return "network_error", "Could not reach Cloudflare. Check your internet connection."
    return None, None


def parse_ngrok_line(line):
    """Return (url_or_None, ready_bool, error_tuple_or_None)."""
    stripped = line.strip()
    if not stripped:
        return None, False, None
    try:
        obj = json.loads(stripped)
    except ValueError:
        err = classify_error(stripped, "ngrok")
        return None, False, err if err[0] else None
    if not isinstance(obj, dict):
        return None, False, None
    msg = str(obj.get("msg", ""))
    lvl = str(obj.get("lvl", "")).lower()
    if msg == "started tunnel" and isinstance(obj.get("url"), str):
        raw_url = obj["url"].strip()
        if raw_url.startswith("https://"):
            try:
                return normalize_public_origin(raw_url, require_ngrok=True), True, None
            except ValueError:
                return None, False, ("invalid_url", "ngrok returned an invalid public URL.")
    if lvl in ("eror", "error", "crit") or obj.get("err"):
        combined = f"{msg} {obj.get('err', '')}"
        code, detail = classify_error(combined, "ngrok")
        if code:
            return None, False, (code, detail)
        if lvl in ("eror", "crit"):
            return None, False, ("tunnel_error", "ngrok reported a startup error.")
    return None, False, None


def parse_cloudflared_line(line, provider):
    """Return (url_or_None, ready_bool, error_tuple_or_None)."""
    stripped = line.strip()
    if not stripped:
        return None, False, None
    text = stripped
    level = ""
    try:
        obj = json.loads(stripped)
        if isinstance(obj, dict):
            text = str(obj.get("message") or obj.get("msg") or obj.get("error") or stripped)
            level = str(obj.get("level", "")).lower()
    except ValueError:
        pass
    if provider == "cloudflare_quick":
        m = TRYCLOUDFLARE_RE.search(text) or TRYCLOUDFLARE_RE.search(stripped)
        if m:
            try:
                return normalize_public_origin(m.group(0), require_trycloudflare=True), True, None
            except ValueError:
                return None, False, ("invalid_url", "Quick Tunnel returned an invalid URL.")
    if provider == "cloudflare_named":
        if "registered tunnel connection" in text.lower():
            return None, True, None
    if level in ("error", "fatal") or "ERR " in stripped or "FTL " in stripped:
        code, detail = classify_error(text, provider)
        if code:
            return None, False, (code, detail)
    return None, False, None


def port_in_use(port, host=GUEST_HOST):
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def check_dns(hostname, timeout=3):
    try:
        with socket.create_connection((hostname, 443), timeout=timeout):
            return True, "ok"
    except socket.gaierror:
        return False, "dns_error"
    except OSError:
        return False, "unreachable"


def check_guest_local(base=LOCAL_BASE, timeout=2):
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(base.rstrip("/") + "/health", timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read(512).decode("utf-8", errors="replace"))
                if isinstance(data, dict) and data.get("service") == "engageguard-meet":
                    return True, "ok"
        return False, "unexpected_service"
    except OSError:
        return False, "offline"
    except ValueError:
        return False, "unexpected_service"


def check_public_url(origin, *, timeout=6, attempts=3):
    """Verify the public HTTPS URL forwards exclusively to the EngageGuard guest gateway."""
    try:
        canonical = normalize_public_origin(origin)
    except ValueError:
        return False, "invalid_url"
    parsed = urlsplit(canonical)
    if parsed.hostname in ("127.0.0.1", "localhost"):
        return False, "invalid_url"
    opener = build_opener(ProxyHandler({}))
    health_url = canonical + "health"
    last_err = "unreachable"
    for attempt in range(attempts):
        try:
            req = Request(
                health_url,
                headers={
                    "User-Agent": "EngageGuard-HealthCheck/1.0",
                    # Skip ngrok's one-time free HTML browser warning during our own JSON health probe only.
                    "ngrok-skip-browser-warning": "1",
                    "Cache-Control": "no-cache",
                },
            )
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(1024).decode("utf-8", errors="replace")
                if resp.status == 200:
                    data = json.loads(raw)
                    if isinstance(data, dict) and data.get("service") == "engageguard-meet":
                        return True, "ok"
                    return False, "wrong_target"
                last_err = f"http_{resp.status}"
        except ValueError:
            last_err = "unexpected_response"
        except Exception as exc:
            msg = str(exc).lower()
            if "getaddrinfo" in msg or "name or service not known" in msg:
                last_err = "dns_error"
            elif "timed out" in msg:
                last_err = "timeout"
            elif "ssl" in msg or "certificate" in msg:
                last_err = "tls_error"
            elif "404" in msg:
                last_err = "http_404"
            else:
                last_err = "unreachable"
        if attempt + 1 < attempts:
            time.sleep(min(4.0, 1.0 * (2 ** attempt)))
    return False, last_err


def check_livekit_host(url, timeout=4):
    """Non-destructive DNS/TCP reachability check for the LiveKit Cloud host (never sends secrets)."""
    if not url:
        return False, "missing"
    parsed = urlsplit(url)
    host = parsed.hostname
    if not host or parsed.scheme != "wss" or not host.endswith(".livekit.cloud"):
        return False, "invalid_url"
    try:
        with socket.create_connection((host, parsed.port or 443), timeout=timeout):
            return True, "reachable"
    except socket.gaierror:
        return False, "dns_error"
    except OSError:
        return False, "unreachable"


def check_internet(timeout=3):
    """Lightweight TCP reachability check without external tracking or accounts."""
    for host in ("dns.google", "one.one.one.one"):
        try:
            with socket.create_connection((host, 443), timeout=timeout):
                return True
        except OSError:
            continue
    return False


class TunnelProcess:
    """Explicit lifecycle owner for one application-managed tunnel subprocess."""

    def __init__(self, cfg, *, executable=None, popen_fn=subprocess.Popen, probe_fn=check_public_url):
        self.cfg = validate_config(cfg)
        self.provider = self.cfg["provider"]
        self._override_exe = executable
        self._popen = popen_fn
        self._probe = probe_fn
        self._secrets = tuple(v for v in (self.cfg.get("authtoken", ""), self.cfg.get("cf_token", "")) if v)
        self.proc = None
        self.state = "local" if self.provider == "local" else "stopped"
        self.url = LOCAL_BASE if self.provider == "local" else None
        self.error = None
        self.detail = ""
        self.restarts = 0
        self._lock = threading.RLock()
        self._closing = threading.Event()

    def cancel_pending(self):
        """Latch meeting shutdown even if a worker thread is probing or backing off."""
        self._closing.set()

    def status(self):
        with self._lock:
            alive = self.proc is not None and self.proc.poll() is None
            if self.state == "ready" and self.provider != "local" and not alive:
                self.state = "disconnected"
                self.error = self.error or "process_exited"
                self.detail = self.detail or "Tunnel process stopped unexpectedly."
            return {
                "provider": self.provider,
                "state": self.state,
                "url": self.url,
                "error": self.error,
                "detail": self.detail,
                "restarts": self.restarts,
                "running": alive,
            }

    def healthy(self):
        st = self.status()
        return st["provider"] == "local" or (st["state"] == "ready" and st["running"])

    def _spawn_once(self, timeout):
        exe = self._override_exe or find_executable(self.provider, self.cfg.get("executable", ""))
        if not exe:
            return False, "missing_executable", f"{'ngrok' if self.provider == 'ngrok' else 'cloudflared'} is not installed."
        argv, env, expected_origin = build_command(self.cfg, exe)
        # One bounded startup queue per attempt. A previous pump can never
        # make the next tunnel ready, and steady-state logs are only drained.
        lines = queue.Queue(maxsize=128)
        startup = threading.Event()
        startup.set()
        with self._lock:
            if self._closing.is_set():
                return False, "cancelled", "Meeting is closing."
            self.state = "connecting"
            self.error = None
            self.detail = ""
            self.proc = self._popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            proc = self.proc

        def pump(stream):
            try:
                for line in stream:
                    if startup.is_set():
                        try:
                            lines.put_nowait(line[:8192])
                        except queue.Full:
                            pass
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        for s in (proc.stdout, proc.stderr):
            if s is not None:
                threading.Thread(target=pump, args=(s,), daemon=True).start()

        deadline = time.monotonic() + timeout
        discovered = expected_origin
        ready_signal = False
        last_err = None
        while not self._closing.is_set() and time.monotonic() < deadline:
            remaining = max(0.05, min(0.5, deadline - time.monotonic()))
            try:
                line = lines.get(timeout=remaining)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if self.provider == "ngrok":
                url, ready, err = parse_ngrok_line(line)
            else:
                url, ready, err = parse_cloudflared_line(line, self.provider)
            if url:
                discovered = url
            if err:
                last_err = err
                if err[0] in ("auth_failed", "domain_conflict", "usage_limit", "invalid_url"):
                    self.stop()
                    return False, err[0], err[1]
            if ready:
                ready_signal = True
                if discovered:
                    break
            if proc.poll() is not None and lines.empty():
                break

        startup.clear()
        if self._closing.is_set():
            return False, "cancelled", "Meeting is closing."
        if not ready_signal or not discovered:
            exited = proc.poll() is not None
            self.stop()
            if last_err:
                return False, last_err[0], last_err[1]
            if exited:
                return False, "process_exited", "Tunnel exited before reporting readiness."
            return False, "timeout", "Tunnel did not report a public URL before timing out."

        if expected_origin and discovered.rstrip("/") != expected_origin.rstrip("/"):
            self.stop()
            return False, "url_mismatch", "Tunnel returned a different URL than the configured persistent domain."

        with self._lock:
            self.state = "verifying"
            self.url = discovered
        ok, probe_err = self._probe(discovered, timeout=6, attempts=3)
        if not ok:
            self.stop()
            return False, probe_err, f"Public URL check failed ({probe_err}). Ensure the tunnel routes to 127.0.0.1:{GUEST_PORT}."
        with self._lock:
            if self._closing.is_set() or self.proc is not proc or proc.poll() is not None:
                return False, "process_exited", "Tunnel stopped while verifying the public URL."
            self.state = "ready"
            self.url = discovered
            self.error = None
            self.detail = ""
        return True, None, discovered

    def start(self, *, timeout=35, retries=2):
        if self.provider == "local":
            with self._lock:
                self.state = "local"
                self.url = LOCAL_BASE
                self.error = None
                self.detail = ""
            return True
        max_attempts = max(1, int(retries) + 1)
        non_retryable = {"missing_executable", "auth_failed", "domain_conflict", "usage_limit", "invalid_url", "url_mismatch"}
        for attempt in range(max_attempts):
            if self._closing.is_set():
                return False
            try:
                ok, code, detail = self._spawn_once(timeout)
            except (ValueError, FileNotFoundError, OSError) as exc:
                self.stop()
                code = "missing_executable" if isinstance(exc, FileNotFoundError) else "config_error" if isinstance(exc, ValueError) else "spawn_error"
                detail = redact(str(exc), self._secrets)
                ok = False
            if self._closing.is_set():
                return False
            if ok:
                return True
            with self._lock:
                self.state = "error"
                self.error = code
                self.detail = redact(detail, self._secrets)
            if code in non_retryable or attempt + 1 >= max_attempts:
                return False
            self.restarts += 1
            if self._closing.wait(min(6.0, 1.5 * (2 ** attempt))):
                return False
        return False

    def stop(self):
        with self._lock:
            proc = self.proc
            self.proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        if proc is not None:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
        with self._lock:
            if self.provider == "local":
                self.state = "local"
                self.url = LOCAL_BASE
            elif self.state != "error":
                self.state = "stopped"
