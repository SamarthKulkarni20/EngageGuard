"""DPAPI-encrypted tunnel configuration, separate from LiveKit credentials."""
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from .host_support import LOCAL_BASE, _dpapi

PROVIDERS = ("ngrok", "cloudflare_named", "cloudflare_quick", "local")
PROVIDER_LABELS = {
    "ngrok": "ngrok (persistent free domain — recommended)",
    "cloudflare_named": "Cloudflare Named Tunnel (own domain)",
    "cloudflare_quick": "Cloudflare Quick Tunnel (temporary fallback)",
    "local": "Local-only (this computer only)",
}
DEFAULT_CONFIG = {
    "provider": "local",
    "domain": "",
    "tunnel_name": "",
    "executable": "",
    "authtoken": "",
    "cf_token": "",
}
SECRET_FIELDS = ("authtoken", "cf_token")


def config_path():
    if os.name != "nt":
        raise OSError("Credential storage requires Windows.")
    return Path(os.environ["LOCALAPPDATA"]) / "EngageGuard" / "tunnel_profile.dpapi"


def normalize_public_origin(value, *, require_ngrok=False, require_trycloudflare=False):
    """Validate and normalize a public HTTPS origin (no path, query, fragment, or userinfo)."""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("Enter a public HTTPS domain or origin.")
    if any(c.isspace() for c in raw):
        raise ValueError("Public domain must not contain spaces.")
    candidate = raw if "://" in raw else "https://" + raw
    parsed = urlsplit(candidate)
    if parsed.scheme != "https":
        raise ValueError("Public URL must use HTTPS.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use a bare HTTPS origin without credentials, query, or fragment.")
    if parsed.path not in ("", "/"):
        raise ValueError("Use a dedicated HTTPS origin without a path prefix.")
    host = (parsed.hostname or "").lower()
    if not host or "." not in host or host in ("localhost", "127.0.0.1") or host.startswith(".") or host.endswith("."):
        raise ValueError("Enter a valid public domain name.")
    if not all(part and len(part) <= 63 and all(ch.isalnum() or ch == "-" for ch in part) and not part.startswith("-") and not part.endswith("-") for part in host.split(".")):
        raise ValueError("Enter a valid DNS hostname.")
    if require_trycloudflare and not host.endswith(".trycloudflare.com"):
        raise ValueError("Quick Tunnel URL must be a trycloudflare.com subdomain.")
    if require_ngrok and not (host.endswith(".ngrok-free.dev") or host.endswith(".ngrok-free.app") or host.endswith(".ngrok.app") or host.endswith(".ngrok.dev") or host.endswith(".ngrok.io") or "." in host):
        raise ValueError("Enter a valid ngrok domain.")
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid port number.") from None
    if port == 0:
        raise ValueError("Invalid port number.")
    netloc = f"{host}:{port}" if port is not None and port != 443 else host
    return f"https://{netloc}/"


def validate_config(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("Invalid tunnel configuration.")
    provider = cfg.get("provider", "local")
    if provider not in PROVIDERS:
        raise ValueError("Unsupported tunnel provider.")
    domain = str(cfg.get("domain", "") or "").strip()
    tunnel_name = str(cfg.get("tunnel_name", "") or "").strip()
    executable = str(cfg.get("executable", "") or "").strip()
    authtoken = str(cfg.get("authtoken", "") or "").strip()
    cf_token = str(cfg.get("cf_token", "") or "").strip()
    for secret_val in (authtoken, cf_token):
        if any(c.isspace() for c in secret_val):
            raise ValueError("Authentication tokens must not contain spaces.")
    if executable and (len(executable) > 512 or any(ord(c) < 32 for c in executable)):
        raise ValueError("Invalid executable path.")
    normalized_domain = ""
    if provider == "ngrok":
        normalized_domain = normalize_public_origin(domain, require_ngrok=True) if domain else ""
        if not normalized_domain:
            raise ValueError("Enter your persistent ngrok domain (for example, your-name.ngrok-free.dev).")
    elif provider == "cloudflare_named":
        normalized_domain = normalize_public_origin(domain) if domain else ""
        if not normalized_domain:
            raise ValueError("Enter your Cloudflare Tunnel HTTPS hostname (for example, meet.example.org).")
        if tunnel_name and (len(tunnel_name) > 128 or any(c.isspace() or ord(c) < 32 for c in tunnel_name)):
            raise ValueError("Invalid Cloudflare tunnel name.")
    elif domain:
        normalized_domain = ""
    return {
        "provider": provider,
        "domain": normalized_domain,
        "tunnel_name": tunnel_name if provider == "cloudflare_named" else "",
        "executable": executable,
        "authtoken": authtoken if provider == "ngrok" else "",
        "cf_token": cf_token if provider == "cloudflare_named" else "",
    }


def save_config(cfg):
    clean = validate_config(cfg)
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    encrypted = _dpapi(json.dumps(clean).encode("utf-8"))
    temp = p.with_suffix(".tmp")
    try:
        temp.write_bytes(base64.b64encode(encrypted))
        os.replace(temp, p)
    finally:
        temp.unlink(missing_ok=True)
    return public_summary(clean)


def load_config():
    """Load DPAPI tunnel config, defaulting safely to local-only when unset."""
    if os.name != "nt":
        return dict(DEFAULT_CONFIG)
    p = config_path()
    if not p.exists():
        return dict(DEFAULT_CONFIG)
    raw = json.loads(_dpapi(base64.b64decode(p.read_bytes(), validate=True), True))
    if not isinstance(raw, dict):
        raise ValueError("Invalid saved tunnel profile.")
    merged = dict(DEFAULT_CONFIG)
    for k in DEFAULT_CONFIG:
        if isinstance(raw.get(k), str):
            merged[k] = raw[k]
    return validate_config(merged)


def clear_config():
    if os.name != "nt":
        return
    config_path().unlink(missing_ok=True)


def has_saved_config():
    try:
        return os.name == "nt" and config_path().exists()
    except (OSError, KeyError):
        return False


def public_summary(cfg):
    """Return non-secret settings safe to display in the Instructor Studio UI."""
    return {
        "provider": cfg.get("provider", "local"),
        "domain": cfg.get("domain", ""),
        "tunnel_name": cfg.get("tunnel_name", ""),
        "executable": cfg.get("executable", ""),
        "has_authtoken": bool(cfg.get("authtoken")),
        "has_cf_token": bool(cfg.get("cf_token")),
    }


def detect_ngrok_agent_config():
    """Check whether standard ngrok agent configuration already exists (read-only boolean)."""
    candidates = []
    local = os.environ.get("LOCALAPPDATA")
    home = os.environ.get("USERPROFILE") or str(Path.home())
    if local:
        candidates.append(Path(local) / "ngrok" / "ngrok.yml")
    if home:
        candidates.append(Path(home) / ".config" / "ngrok" / "ngrok.yml")
        candidates.append(Path(home) / ".ngrok2" / "ngrok.yml")
    for p in candidates:
        try:
            if p.is_file() and p.stat().st_size > 0:
                return True
        except OSError:
            pass
    return False


def detect_cloudflared_credentials():
    """Check whether standard ~/.cloudflared directory contains tunnel credentials/config."""
    home = os.environ.get("USERPROFILE") or str(Path.home())
    base = Path(home) / ".cloudflared"
    try:
        return base.is_dir() and (any(base.glob("*.yml")) or any(base.glob("*.yaml")))
    except OSError:
        return False


def auth_status(cfg):
    provider = cfg.get("provider", "local")
    if provider == "local":
        return "not_required", "No tunnel authentication required for local-only mode."
    if provider == "cloudflare_quick":
        return "not_required", "No account or token required for Quick Tunnel fallback."
    if provider == "ngrok":
        if cfg.get("authtoken"):
            return "saved_dpapi", "ngrok authtoken saved with Windows DPAPI."
        if detect_ngrok_agent_config():
            return "agent_config", "Existing ngrok agent configuration detected."
        return "missing", "Add an ngrok authtoken in settings or run 'ngrok config add-authtoken' once."
    if provider == "cloudflare_named":
        if cfg.get("cf_token"):
            return "saved_dpapi", "Cloudflare Tunnel token saved with Windows DPAPI."
        if cfg.get("tunnel_name") and detect_cloudflared_credentials():
            return "agent_config", "Existing cloudflared configuration detected."
        return "missing", "Enter a Cloudflare Tunnel token (recommended) or configure a named tunnel."
    return "missing", "Unknown provider."


def effective_default_base(cfg, livekit_base=LOCAL_BASE):
    """Return the configured guest origin before a temporary tunnel is established."""
    provider = cfg.get("provider", "local")
    if provider in ("ngrok", "cloudflare_named") and cfg.get("domain"):
        return cfg["domain"]
    if provider == "local":
        return livekit_base if livekit_base else LOCAL_BASE
    return LOCAL_BASE
