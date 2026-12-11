"""Build the cloud forecast tab from a frozen research snapshot; no wagering features.
Run only AFTER nba_cloud_refresh.py succeeds. No changes to existing archived files.
"""
import argparse
import hashlib
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo
import nba_phase6a as p6
import nba_phase6b as p6b
import nba_phase4a as p4

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / 'nba_run_archive'
SEED_DATE = date(2026,12,12)
SEED_HASH = '21cd0b8e963ecf71d8e304b8b748274f9ae11f2152c06d949bf378dfd0740380'


def checked_seed(path, target):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if target != SEED_DATE or digest != SEED_HASH:
        raise ValueError('Original local seed hash mismatch; do not regenerate or edit it')
    snap = p6b.validate_snapshot(json.loads(raw), target)
    return raw, snap, digest


def select_target(today, requested, eligible):
    if requested is not None and requested not in (today, today+timedelta(days=1)):
        raise ValueError('Cloud target must be today or tomorrow Eastern time')
    for target in ([requested] if requested else [today,today+timedelta(days=1)]):
        if eligible(target): return target
    raise ValueError('No wholly pregame eligible slate today or tomorrow; existing website retained')


def eligible(target):
    schedule, excluded = p6.get_slate(target)
    games = [g for g,e in schedule.values()]
    if not games:
        print('No eligible games on',target,'excluded:',excluded); return False
    try: p6.pregame(games,p6.now())
    except ValueError as exc:
        print('Not a wholly pregame slate:',target,exc); return False
    return True


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--self-test',action='store_true')
    ap.add_argument('--date',type=date.fromisoformat)
    args=ap.parse_args()
    if args.self_test: self_test(); return
    today=datetime.now(ZoneInfo('America/New_York')).date()
    target=select_target(today,args.date,eligible)
    seed=ROOT/f'forecast_{target}.json'
    if target==SEED_DATE:
        if not seed.is_file(): raise ValueError('Upload the original December 12 forecast JSON before publishing')
        raw,snap,digest=checked_seed(seed,target)
        origin='original local capture (timestamp not independently attested)'
    else:
        # Exclusive snapshot creation in the existing Phase 6A directory.
        p6.capture(target)
        raw=(p6.OUT/f'forecast_{target}.json').read_bytes()
        snap=p6b.validate_snapshot(json.loads(raw),target)
        digest=hashlib.sha256(raw).hexdigest()
        origin='cloud capture'
    # Recheck current schedule identities/tipoff against frozen snapshot.
    schedule,_=p6.get_slate(target)
    current={gid:g for gid,(g,e) in schedule.items()}
    if set(current)!=set(g['game_id'] for g in snap['games']):
        raise ValueError('Schedule game set changed since capture; review required')
    for old in snap['games']:
        if any(current[old['game_id']][k]!=old[k] for k in ('home_id','away_id','tipoff_utc')):
            raise ValueError('Schedule identity or tipoff changed; review required')
    p6.pregame(list(current.values()),p6.now())
    path=p4.SITE/'index.html'
    data=p6b.read_dashboard(path)
    html=p6b.render(data,snap,digest).replace('Research dashboard / v0.2 preview','Research dashboard / v0.2')
    ARCHIVE.mkdir(exist_ok=True)
    with (ARCHIVE/f'forecast_{target}.json').open('xb') as f: f.write(raw)
    manifest=dict(target=str(target),sha256=digest,origin=origin,captured_utc=snap['captured_utc'],run_id=os.getenv('GITHUB_RUN_ID'),run_attempt=os.getenv('GITHUB_RUN_ATTEMPT'),source_commit=os.getenv('GITHUB_SHA'))
    with (ARCHIVE/'manifest.json').open('x',encoding='utf-8') as f: json.dump(manifest,f,indent=2)
    tmp=path.with_suffix('.tmp');tmp.write_text(html,encoding='utf-8');tmp.replace(path)
    print('NBA PHASE 6C PASS: target',target,'| games',len(snap['games']),'| candidates',len(snap['forecasts']))
    print('Origin:',origin,'| SHA-256:',digest)
    print('Conditional scoring research only. No injury adjustment. Archive artifacts expire under repository retention settings.')


def self_test():
    p6.self_test();p6b.self_test()
    today=date(2026,12,11);tomorrow=today+timedelta(days=1)
    assert select_target(today,None,lambda d:d==tomorrow)==tomorrow
    assert select_target(today,None,lambda d:True)==today
    assert select_target(today,tomorrow,lambda d:True)==tomorrow
    for requested,check in [(None,lambda d:False),(today-timedelta(days=1),lambda d:True)]:
        try: select_target(today,requested,check)
        except ValueError: pass
        else: raise AssertionError('Invalid slate not rejected')
    with TemporaryDirectory() as td:
        path=Path(td)/'seed.json';path.write_bytes(b'edited')
        try: checked_seed(path,SEED_DATE)
        except ValueError: pass
        else: raise AssertionError('Edited seed accepted')
    print('PHASE 6C SELF-TEST PASS: slate selection, invalid dates, original seed integrity and existing forecast tests.')

if __name__=='__main__': main()
