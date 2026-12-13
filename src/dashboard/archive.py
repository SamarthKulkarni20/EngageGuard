"""Private derived history. Existing analyzer snapshots remain authoritative."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
from threading import Lock

REFERENCE_LOCK = Lock()

ROOT = Path(__file__).resolve().parents[2] / "outputs"
ID = re.compile(r"(?:eg-meet-[0-9a-f]{12}|local-[0-9a-f]{32})\Z")


def write(folder, key, data, *, exclusive=False):
    if not ID.fullmatch(key):
        raise ValueError("Invalid session ID")
    folder.mkdir(exist_ok=True, parents=True)
    dest = folder / (key+".json")
    temp = dest.with_suffix("."+uuid.uuid4().hex+".tmp")
    try:
        temp.write_text(json.dumps(data, allow_nan=False),encoding="utf-8")
        if exclusive:
            os.link(temp,dest)
        else:
            os.replace(temp,dest)
    finally:
        temp.unlink(missing_ok=True)


def record_stage(key, state, started):
    write(ROOT/"meeting_status",key,dict(state=state,started_at=started,updated_at=now()))


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def local_key(student, session):
    identity=json.dumps([student,session],ensure_ascii=True).encode()
    return "local-"+hashlib.sha256(identity).hexdigest()[:32]


def save_local(batch):
    first=batch["records"][0]
    key = local_key(first["student_id"], first["session_id"])
    write(ROOT/"local_sessions",key,dict(batch,archive_id=key,started_at=now()),exclusive=True)
    return key


def entries():
    keys=set()
    for folder in ("local_sessions","live_meetings","meeting_status"):
        keys.update(p.stem for p in (ROOT/folder).glob("*.json") if ID.fullmatch(p.stem))
    return sorted(keys)


def load(key):
    if not ID.fullmatch(key):
        raise ValueError("Invalid session ID")
    def read(folder):
        try:
            item=json.loads((ROOT/folder/(key+".json")).read_text(encoding="utf-8"))
            if not isinstance(item,dict) or not isinstance(item.get("records",[]),list):
                raise ValueError("Invalid history file")
            if any(not isinstance(row,dict) for row in item.get("records",[])):
                raise ValueError("Invalid record")
            return item
        except FileNotFoundError:
            return {}
    if key.startswith("local-"):
        doc=read("local_sessions")
        if not doc: raise FileNotFoundError(key)
        return ("Video replay" if doc["source"]=="video" else "Webcam","Completed",doc)
    doc,meta=read("live_meetings"),read("meeting_status")
    if not doc and not meta: raise FileNotFoundError(key)
    if doc and doc.get("room") != key: raise ValueError("Snapshot identity mismatch")
    state=meta.get("state","")
    if state in ("","starting","running"):
        stamp = doc.get("updated_at",meta.get("updated_at"))
        age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(stamp)).total_seconds()
        if doc.get("active") and 0<=age<8: state="Active"
        elif doc.get("active"): state="Interrupted or stale"
        elif not doc and state=="starting" and 0<=age<240: state="Starting"
        elif doc and not meta: state="Stopped · legacy snapshot"
        else: state="Interrupted or unfinalized"
    return "Live meeting",state,dict(doc, lifecycle=meta,room=key,started_at=doc.get("started_at",meta.get("started_at")))


def delete(key):
    kind,state,doc=load(key)
    if state in ("Active","Starting","Interrupted or stale","Interrupted or unfinalized"):
        raise ValueError("Deletion requires a finalized session.")
    for folder in ("local_sessions","live_meetings","meeting_status","live_references"):
        (ROOT/folder/(key+".json")).unlink(missing_ok=True)


def approved(room):
    if not ID.fullmatch(room): raise ValueError("Invalid room")
    try:
        records=json.loads((ROOT/"live_references"/(room+".json")).read_text(encoding="utf-8"))
    except FileNotFoundError:
        records={}
    return {(room,instance):value for instance,value in records.items()}


def approve(room, instance, reference):
    with REFERENCE_LOCK:
        items={key[1]:value for key,value in approved(room).items()}
        if instance in items: raise ValueError("This reference has already been approved")
        items[instance]=reference
        write(ROOT/"live_references",room,items)
