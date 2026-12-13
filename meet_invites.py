"""Create short-lived private room invitations. Credentials read from environment only."""
import argparse
import datetime as dt
import os
import secrets
from urllib.parse import urlencode, urlsplit


def validate(url, base):
    u = urlsplit(url)
    if not (u.scheme == 'wss' and u.hostname and u.hostname.endswith('.livekit.cloud') and not u.username and not u.password and not u.query and not u.fragment and u.path in ('', '/')):
        raise ValueError('Invalid LiveKit project WebSocket URL.')
    b = urlsplit(base)
    if not (b.hostname and not b.username and not b.password and not b.query and not b.fragment and (b.scheme == 'https' or (b.scheme == 'http' and b.hostname in ('127.0.0.1', 'localhost')))):
        raise ValueError('Meeting page must use HTTPS, or HTTP on localhost for testing.')


def make_invites(url, base, key, secret, count):
    from livekit import api
    validate(url, base)
    if not key or not secret or any(c.isspace() for v in (key, secret) for c in v):
        raise ValueError('Missing or malformed API credentials.')
    room = 'eg-meet-' + secrets.token_hex(6)
    invites = []
    for i in range(count):
        identity = f'P{i+1:02d}'
        grant = api.VideoGrants(room_join=True, room=room, room_admin=False, room_record=False,
            can_publish=True, can_subscribe=True, can_publish_data=False,
            can_publish_sources=['camera', 'microphone'], can_update_own_metadata=True)
        token = (api.AccessToken(key, secret).with_identity(identity)
                 .with_ttl(dt.timedelta(minutes=30)).with_grants(grant)
                 .with_attributes({'eg_observation_consent_v2':'denied'}).to_jwt())
        invites.append((identity, base + '#' + urlencode({'url':url, 'token':token})))
    return room, invites


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',default='http://127.0.0.1:8765/')
    p.add_argument('--participants',type=int,choices=(2,3,4),default=2)
    args=p.parse_args()
    try:
        room, invites=make_invites(os.getenv('LIVEKIT_URL','').strip(), args.base,
            os.getenv('LIVEKIT_API_KEY','').strip(), os.getenv('LIVEKIT_API_SECRET','').strip(), args.participants)
    except ValueError as e:
        # Avoid displaying exceptions containing arbitrary user credentials.
        print('Invalid input or SDK token settings. Check project URL, page URL, and credentials.')
        return 1
    except Exception as e:
        print('Invitation generation failed:', type(e).__name__)
        return 1
    print('Room:', room)
    print('PRIVATE LINKS — each is a bearer credential; never paste into chat or GitHub.')
    for identity, invite in invites: print(f'{identity}: {invite}')
    print('Join within 30 minutes; expiry is a join limit, not automatic meeting termination.')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
