"""NBA analytics Phase 3B: live ESPN injury feed coverage audit only.
Standard library; no changes to baseline, no betting recommendations.
"""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent / 'nba_data'
OUT = ROOT / 'phase3b'
URL = 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries'
FIELDS = ['team_id','team','player_id','player','status','reported_date','description','identity_check','capture_utc']


def athlete_id(a):
    direct = str(a.get('id') or '')
    ids = set()
    for link in a.get('links', []) or []:
        if isinstance(link, dict):
            m = re.search(r'/id/(\d+)(?:/|$|\?)', str(link.get('href','')))
            if m: ids.add(m.group(1))
    if direct.isdigit(): ids.add(direct)
    return next(iter(ids)) if len(ids)==1 else ''


def parse(obj):
    if isinstance(obj, dict):
        groups = obj.get('injuries')
    else:
        groups = obj
    if not isinstance(groups, list) or not groups:
        raise ValueError('Empty or unrecognized team injury list; not evidence of zero injuries')
    rows=[]; teams=set(); seen=set(); issues=[]
    for g in groups:
        if not isinstance(g,dict) or not isinstance(g.get('injuries'),list):
            raise ValueError('Unknown group schema')
        t=g.get('team') or {}
        tid=str(t.get('id') or g.get('id') or '')
        team=t.get('abbreviation') or g.get('abbreviation') or t.get('displayName') or g.get('displayName') or ''
        if not tid.isdigit(): issues.append(f'Missing numeric team ID: {team}')
        if tid: teams.add(tid)
        for inj in g['injuries']:
            a=inj.get('athlete') or {}
            pid=athlete_id(a)
            name=a.get('displayName') or a.get('fullName') or ''
            status=inj.get('status') or ''
            if not isinstance(status,str): status=json.dumps(status,sort_keys=True)
            key=(tid,pid)
            if pid and key in seen: issues.append(f'Duplicate injury identity: {key}')
            if pid: seen.add(key)
            if not pid or not name or not status: issues.append(f'Incomplete injury row: {team} {name}')
            rows.append(dict(team_id=tid,team=team,player_id=pid,player=name,status=status,
                reported_date=inj.get('date',''),description=inj.get('shortComment') or inj.get('longComment') or ''))
    return rows,teams,issues


def history():
    p=ROOT/'phase2'/'player_logs_2026-10-01_to_2026-12-10.csv'
    lookup=defaultdict(set)
    with p.open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            lookup[r['player_id']].add(r['team_id'])
    return lookup


def classify(r,lookup):
    pid,tid=r['player_id'],r['team_id']
    if not pid or not tid.isdigit(): return 'UNRESOLVED_ID'
    if pid not in lookup: return 'NO_HISTORICAL_PLAYER_MATCH'
    if tid not in lookup[pid]: return 'TEAM_MISMATCH_REVIEW'
    return 'SAME_TEAM_HISTORY_MATCH'


def self_test():
    def row(a,s='Out'): return {'athlete':a,'status':s}
    g={'team':{'id':'1','abbreviation':'AAA'},'injuries':[row({'id':'10','displayName':'Test A'}),row({'displayName':'Test B','links':[{'href':'https://www.espn.com/nba/player/_/id/20/test'}]},'Day-To-Day'),row({'id':'30','displayName':'Test C','links':[{'href':'https://www.espn.com/nba/player/_/id/31/test'}]})]}
    for payload in ([g],{'injuries':[g]}):
        rows,teams,issues=parse(payload)
        assert teams=={'1'} and len(rows)==3 and len(issues)==1
        assert rows[1]['player_id']=='20' and not rows[2]['player_id']
        assert classify(rows[0],{'10':{'1'}})=='SAME_TEAM_HISTORY_MATCH'
        assert classify(rows[1],{'20':{'2'}})=='TEAM_MISMATCH_REVIEW'
        assert classify(rows[2],{})=='UNRESOLVED_ID'
    for bad in ({},[],{'injuries':[]}):
        try: parse(bad)
        except ValueError: pass
        else: raise AssertionError('Invalid response accepted')
    print('SELF-TEST PASS: list/object schemas, ESPN IDs, conflicting IDs, team matching, empty-feed rejection.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if a.self_test: self_test();return 0
    OUT.mkdir(parents=True,exist_ok=True)
    req=Request(URL,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json','Cache-Control':'no-cache'})
    try:
        with urlopen(req,timeout=30) as response:
            raw=response.read(10_000_001)
        if len(raw)>10_000_000: raise ValueError('Unexpected oversized response')
        captured=datetime.now(timezone.utc)
        stamp=captured.strftime('%Y%m%dT%H%M%S%fZ')
        digest=hashlib.sha256(raw).hexdigest()
        snapshot=OUT/f'{stamp}_{digest[:12]}_source.json'
        snapshot.write_bytes(raw)
        obj=json.loads(raw)
        rows,teams,issues=parse(obj)
        lookup=history()
        for r in rows:
            r['identity_check']=classify(r,lookup);r['capture_utc']=captured.isoformat()
        identities=Counter(r['identity_check'] for r in rows)
        statuses=Counter(r['status'] for r in rows)
        path=OUT/f'{stamp}_injury_audit.csv'
        with path.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader();w.writerows(rows)
        report='\n'.join(['NBA PHASE 3B RESULTS',f'Status: {"PARSED / REVIEW" if issues or not rows else "PARSED (coverage audit only)"}',f'Captured UTC: {captured.isoformat()}',f'Team IDs in response: {len(teams)}',f'Injury entries: {len(rows)}',f'Reported statuses: {dict(statuses)}',f'Historical identity matches: {dict(identities)}',f'Parser issues: {len(issues)}',*issues[:20],f'Raw source SHA-256: {digest}',f'Output folder: {OUT}', 'ESPN secondary reporting, not official NBA game-specific availability. No missing entry is classified as healthy. A same-team history match does not verify current roster membership. Capture time is not original publication time. No injury adjustment or baseline change.'])
        (OUT/f'{stamp}_quality.txt').write_text(report,encoding='utf-8');print(report)
        return 0 if rows and not issues else 1
    except Exception as exc:
        print(f'NBA PHASE 3B RESULTS\nStatus: REVIEW\nError: {type(exc).__name__}: {exc}\nOutput folder: {OUT}\nNo availability assumptions made.');return 1

if __name__=='__main__': raise SystemExit(main())
