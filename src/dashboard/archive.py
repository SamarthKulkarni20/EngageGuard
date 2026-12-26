"""Private derived history. Existing analyzer snapshots remain authoritative."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid
from threading import Lock

REFERENCE_LOCK = Lock()

def output_root(project):
    """Acceptance runs may redirect their own snapshots to a dedicated temp directory."""
    isolated = os.environ.get("ENGAGEGUARD_TEST_OUTPUT")
    if not isolated:
        return project / "outputs"
    path = Path(isolated).resolve(strict=True)
    if path.parent != Path(tempfile.gettempdir()).resolve() or not path.name.startswith("eg-qa-"):
        raise ValueError("Invalid isolated output directory")
    return path


ROOT = output_root(Path(__file__).resolve().parents[2])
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
            if "guard_events" in item and (not isinstance(item["guard_events"],list) or any(not isinstance(ev,dict) for ev in item["guard_events"])):
                raise ValueError("Invalid guard event list")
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
    for folder in ("local_sessions","live_meetings","meeting_status","live_references","guard_reviews"):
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


def _guard_entries(doc):
    """Return (review_key, event) pairs with deterministic collision-free keys."""
    counts = {}
    entries = []
    for event in doc.get("guard_events", []):
        if isinstance(event.get("id"), str) and event["id"].strip():
            key = "id:" + event["id"].strip()
        else:
            base = f"{event['at']}|{event.get('participant','')}|{event.get('kind','')}|{event.get('value','')}"
            occ = counts.get(base, 0)
            counts[base] = occ + 1
            key = base if occ == 0 else f"{base}#{occ}"
        entries.append((key, event))
    return entries


def _load_guard_reviews(room):
    if not ID.fullmatch(room):
        raise ValueError("Invalid room")
    try:
        reviews = json.loads((ROOT/"guard_reviews"/(room+".json")).read_text(encoding="utf-8"))
        return reviews if isinstance(reviews, dict) else {}
    except FileNotFoundError:
        return {}


def guard_rows(doc):
    reviews = _load_guard_reviews(doc["room"])
    return [dict(event, review_status=reviews.get(key, reviews.get(event["at"], event["review_status"])))
            for key, event in _guard_entries(doc)]


def guard_pending(doc):
    """Return [(review_key, label)] for unreviewed Guard activity events."""
    reviews = _load_guard_reviews(doc["room"])
    items = []
    for key, event in _guard_entries(doc):
        status = reviews.get(key, reviews.get(event["at"], event["review_status"]))
        if status != "Reviewed":
            stamp = str(event.get("at", ""))[:19].replace("T", " ")
            kind = "Sound warning" if event.get("kind") == "sustained_sound" else "Keyboard activity"
            if event.get("kind") == "page_visibility":
                kind = {"hidden": "Page hidden", "returned": "Page visible",
                        "sustained_absence": "Absence warning"}.get(event.get("action"), "Visibility")
            who = event.get("participant_instance") or event.get("participant", "?")
            value = f" · {event['value']}" if event.get("value") is not None else ""
            label = f"{stamp} UTC · {who} · {kind}{value} · {status}"
            items.append((key, label))
    return items


def review_guard(room, identifier, *, acknowledge=False):
    with REFERENCE_LOCK:
        _, _, doc = load(room)
        reviews = _load_guard_reviews(room)
        entries = _guard_entries(doc)
        matched = [key for key, _ in entries if key == identifier]
        if not matched:
            by_time = [key for key, event in entries if event.get("at") == identifier]
            if len(by_time) > 1:
                raise ValueError("Ambiguous activity event timestamp; specify event key.")
            matched = by_time
        if not matched:
            raise ValueError("Unknown activity event")
        target = matched[0]
        updated = dict(reviews)
        if acknowledge and reviews.get(target) == "Reviewed":
            raise ValueError("This report has already been reviewed")
        updated[target] = "Acknowledged" if acknowledge else "Reviewed"
        write(ROOT/"guard_reviews", room, updated)
