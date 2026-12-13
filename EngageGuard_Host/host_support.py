"""Local host utilities. No network operations or plaintext credential files."""
import base64
import ctypes
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

LOCAL_BASE = 'http://127.0.0.1:8765/'
CREDENTIAL_NAMES = ('LIVEKIT_URL', 'LIVEKIT_API_KEY', 'LIVEKIT_API_SECRET')
ROOM_RE = re.compile(r'eg-meet-[0-9a-f]{12}\Z')
INVITE_RE = re.compile(r'(P0[1-4]): (https?://\S+)\Z')


def validate_settings(url, key, secret, base, participants, interval, minutes):
    from urllib.parse import urlsplit
    u = urlsplit(url)
    if not (u.scheme == 'wss' and u.hostname and u.hostname.endswith('.livekit.cloud')
            and not u.username and not u.password and not u.query and not u.fragment
            and u.path in ('', '/')):
        raise ValueError('Enter the LiveKit Cloud project WebSocket URL (wss://...).')
    if not key or not secret or any(c.isspace() for v in (key, secret) for c in v):
        raise ValueError('Enter the API key and API secret without spaces.')
    b = urlsplit(base)
    if base != LOCAL_BASE and not (b.scheme == 'https' and b.hostname and not b.username
                                  and not b.password and not b.query and not b.fragment
                                  and not any(c.isspace() for c in base)):
        raise ValueError('Use the default local meeting page or a deployed HTTPS page.')
    if participants not in (2, 3, 4) or not 15 <= interval <= 300 or not 1 <= minutes <= 30:
        raise ValueError('Choose 2–4 participants, a 15–300s interval, and 1–30 minutes.')


def profile_path():
    if os.name != 'nt':
        raise OSError('Credential storage requires Windows.')
    return Path(os.environ['LOCALAPPDATA']) / 'EngageGuard' / 'host_profile.dpapi'


def _dpapi(data, decrypt=False):
    if os.name != 'nt':
        raise OSError('Windows DPAPI is unavailable on this system.')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    dst = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    # Both have seven parameters; description is optional and omitted.
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    # UI forbidden; no LOCAL_MACHINE flag, so bound to the current Windows user.
    try:
        if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.memset(buf, 0, len(data))
        if dst.pbData:
            ctypes.memset(dst.pbData, 0, dst.cbData)
            kernel.LocalFree(ctypes.cast(dst.pbData, ctypes.c_void_p))


def save_profile(profile):
    p = profile_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    encrypted = _dpapi(json.dumps(profile).encode('utf-8'))
    temp = p.with_suffix('.tmp')
    try:
        temp.write_bytes(base64.b64encode(encrypted))
        os.replace(temp, p)
    finally:
        temp.unlink(missing_ok=True)


def load_profile():
    p = profile_path()
    if not p.exists():
        return None
    profile = json.loads(_dpapi(base64.b64decode(p.read_bytes(), validate=True), True))
    if not isinstance(profile, dict) or not all(isinstance(profile.get(k), str) for k in ('url', 'key', 'secret', 'base')):
        raise ValueError('Invalid saved profile.')
    return profile


def forget_profile():
    profile_path().unlink(missing_ok=True)


def parse_analyzer_line(line, base, url):
    """Whitelist only expected events. Never display arbitrary child stdout/stderr."""
    line = line.strip()
    if line.startswith('Room: '):
        room = line[6:].strip()
        if ROOM_RE.fullmatch(room):
            return 'room', room
    m = INVITE_RE.fullmatch(line)
    if m:
        identity, link = m.groups()
        try:
            b, fragment = link.split('#', 1)
            fields = parse_qs(fragment, strict_parsing=True)
            if b == base and fields.get('url') == [url] and set(fields) == {'url', 'token'}:
                tokens = fields['token']
                if len(tokens) == 1 and re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', tokens[0]):
                    return 'invite', (identity, link)
        except ValueError:
            pass
    if line.startswith('Observer connected.'):
        return 'connected', None
    m = re.fullmatch(r'HOST_ERROR: ([A-Za-z_][A-Za-z0-9_]{0,80})', line)
    if m:
        return 'error', m.group(1)
    return None
