"""Single-use instructor tickets issued by the local desktop launcher."""
import hashlib
import os
from pathlib import Path
import secrets
import time

from .host_support import _dpapi


def ticket_file(ticket):
    if len(ticket) != 43 or not ticket.isascii():
        raise ValueError("Invalid ticket")
    digest = hashlib.sha256(ticket.encode()).hexdigest()
    return Path(os.environ["LOCALAPPDATA"]) / "EngageGuard" / ("entry-" + digest)


def issue():
    ticket = secrets.token_urlsafe(32)
    path = ticket_file(ticket)
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob("entry-*"):
        try:
            if time.time()-old.stat().st_mtime > 180:
                old.unlink(missing_ok=True)
        except OSError:
            pass
    path.write_bytes(_dpapi(ticket.encode()))
    return ticket


def consume(ticket):
    try:
        path = ticket_file(ticket)
        claim = path.with_suffix(".claimed")
        path.rename(claim)
        try:
            return (-0.05 <= time.time()-claim.stat().st_mtime < 120 and
                    secrets.compare_digest(_dpapi(claim.read_bytes(), True), ticket.encode()))
        finally:
            claim.unlink(missing_ok=True)
    except (ValueError, OSError):
        return False


def require_instructor():
    import streamlit as st
    if "entry" in st.query_params:
        candidate = st.query_params.pop("entry")
        if consume(candidate):
            st.session_state["_instructor"] = True
    if st.get_option("server.address") not in ("127.0.0.1","localhost","::1") or not st.session_state.get("_instructor"):
        st.title("Instructor workspace")
        st.info("Open Start EngageGuard.cmd on the instructor’s computer to unlock this workspace. Participants can open their personal meeting invitation.")
        st.stop()
