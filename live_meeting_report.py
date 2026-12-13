"""Print a shareable aggregate report; excludes credentials, raw media and scores."""
import json
from collections import Counter
from pathlib import Path

root=Path(__file__).resolve().parent/'outputs'/'live_meetings'
files=sorted(root.glob('eg-meet-*.json'),key=lambda p:p.stat().st_mtime,reverse=True)
if not files:raise SystemExit('No live meeting reports found.')
doc=json.loads(files[0].read_text(encoding='utf-8'));rows=doc['records'];events=doc['events']
counts={}
for r in rows:
    c=counts.setdefault(r['participant_instance'],dict(completed=0,scored=0,unavailable=0,received_samples=0,valid_samples=0))
    c['completed']+=1;c['scored']+=int(r['risk_score'] is not None);c['unavailable']+=int(r['risk_score'] is None);c['received_samples']+=r['received_samples'];c['valid_samples']+=r['valid_samples']
print(json.dumps(dict(scope='live engineering demonstration only',active=doc['active'],interval_seconds=doc['interval_seconds'],window_seconds=doc['window_seconds'],checkpoint_sha256=doc['checkpoint_sha256'],participants=counts,events=dict(Counter(e['event'] for e in events)),raw_frames_saved=doc['raw_frames_saved'],records=len(rows)),indent=2))
