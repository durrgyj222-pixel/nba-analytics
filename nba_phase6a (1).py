"""Prospective NBA scoring research. No odds, wagering, or app deployment.
Capture a fixed pregame snapshot, then grade against settled box scores.
Standard library; uses existing Phase 1/2/3A/4A and repair scripts.
"""
import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean
import nba_phase1 as p1
import nba_phase2 as p2
import nba_phase3a as p3
import nba_phase4a as p4
import nba_phase2_repair as repair

OUT=p1.OUT/'phase6a'
START='2026-10-01'
MODELS=('season_mean_prediction','recent_mean_prediction','minutes_rate_prediction')

def utc(s):
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('Timestamp lacks timezone')
    return d.astimezone(timezone.utc)

def now(): return datetime.now(timezone.utc)

def load_history(target):
    # Pick only a completed historical export ending strictly before target day.
    candidates=[]
    for p in p2.PHASE.glob(f'player_logs_{START}_to_*.csv'):
        try: end=date.fromisoformat(p.stem[-10:])
        except ValueError: continue
        if end<target and end<date.today(): candidates.append(end)
    if not candidates: raise ValueError('No prior-date current-season Phase 2 export found')
    end=max(candidates)
    if (target-end).days>3: raise ValueError('Historical export too old; refresh Phase 2 first')
    rows,hashes,unsettled,ng=p3.load(date.fromisoformat(START),end)
    return rows,hashes,unsettled,ng,end

def get_slate(target):
    source=p2.retry(lambda:p1.get('scoreboard',dates=target.strftime('%Y%m%d'),limit=100))
    events=source['events']
    if not isinstance(events,list): raise ValueError('Invalid schedule')
    games={}; skipped=Counter()
    for e in events:
        g=p1.event_info(e,target); category=p2.classify(e,g)
        if category!='regular_source_type_2': skipped[category]+=1;continue
        if g['game_id'] in games: raise ValueError('Duplicate schedule ID')
        games[g['game_id']]=(g,e)
    return games,dict(skipped)

def make_rows(rows,games,target,injuries):
    history=defaultdict(list); latest=defaultdict(dict); team_dates=defaultdict(set)
    for r in rows:
        if r['game_date']>=str(target): raise ValueError('Target-date or later history forbidden')
        tid,pid=r['team_id'],r['player_id']
        team_dates[tid].add(r['game_date'])
        if p3.status(r)!='played': continue
        history[pid,tid].append(r)
        latest[pid][tid]=max(latest[pid].get(tid,''),r['game_date'])
    injury={(r['player_id'],r['team_id']):r['status'] for r in injuries}
    result=[]
    for g in games:
        for side,other in [('home','away'),('away','home')]:
            tid=g[side+'_id']; recent_dates=set(sorted(team_dates[tid])[-5:])
            for (pid,team),hist in sorted(history.items()):
                if team!=tid: continue
                h=sorted(hist,key=lambda r:(r['game_date'],r['tipoff_utc'],r['game_id']))
                last=h[-1]
                # Most recent observed team only; ambiguous ties not included.
                last_date=max(latest[pid].values())
                if last['game_date']!=last_date or sum(v==last_date for v in latest[pid].values())!=1: continue
                if last_date not in recent_dates: continue
                f=p2.features(h)
                if not f: continue
                result.append(dict(game_id=g['game_id'],game_date=str(target),tipoff_utc=g['tipoff_utc'],player_id=pid,player=last['player'],team_id=tid,team=g[side+'_team'],opponent=g[other+'_team'],last_played=last_date,reported_status=injury.get((pid,tid),'NO_MATCHING_REPORT'),**f))
    return sorted(result,key=lambda r:(r['game_id'],r['team'],r['player'].casefold()))

def pregame(games,stamp):
    if not games: raise ValueError('No eligible regular-season games found')
    for g in games:
        if g['state']!='pre' or g['completed'] or utc(g['tipoff_utc'])<=stamp:
            raise ValueError('Slate contains started/non-pregame event: '+g['game_id'])

def capture(target):
    OUT.mkdir(parents=True,exist_ok=True); path=OUT/f'forecast_{target}.json'
    if path.exists(): raise ValueError('Snapshot already exists; keep original for honest tracking: '+str(path))
    rows,hashes,unsettled,ng,end=load_history(target)
    schedule,skipped=get_slate(target); games=[g for g,e in schedule.values()]
    pregame(games,now())
    injuries,istamp,note=p4.load_injuries()
    preds=make_rows(rows,games,target,injuries)
    if not preds: raise ValueError('No eligible historical candidate players')
    if set(r['game_id'] for r in preds)!=set(g['game_id'] for g in games): raise ValueError('At least one game has no historical candidates')
    stamp=now(); pregame(games,stamp)
    if istamp and utc(istamp)>stamp: raise ValueError('Future injury snapshot')
    payload=dict(version='6a-v1',target=str(target),captured_utc=stamp.isoformat(),history_end=str(end),history_games=ng,unsettled_history=unsettled,input_hashes=hashes,injury_capture_utc=istamp,excluded_event_types=skipped,games=games,forecasts=preds)
    # Exclusive create: never overwrite an existing pregame record.
    with path.open('x',encoding='utf-8') as f: json.dump(payload,f,ensure_ascii=False,indent=2,allow_nan=False)
    print('NBA PHASE 6A CAPTURE RESULTS')
    print('Captured UTC:',stamp.isoformat());print('Target date:',target);print('History through:',end)
    print('Historical games:',ng,'| Unsettled historical events excluded:',unsettled)
    print('Upcoming games:',len(games),'| Historical candidate player-games:',len(preds));print('Excluded event types:',skipped)
    print('Reported status counts:',dict(Counter(r['reported_status'] for r in preds)))
    print('Injury snapshot UTC:',istamp);print('Snapshot:',path)
    print('SHA-256:',hashlib.sha256(path.read_bytes()).hexdigest())
    for g in games: print(g['away_team'],'@',g['home_team'],g['tipoff_utc'], '| candidates:',sum(r['game_id']==g['game_id'] for r in preds))
    print('Conditional on playing. Historical team candidates, not verified current rosters. No injury adjustment; no matching report does not mean healthy. No odds or dashboard changes. Local timestamp is not independently attested.')

def grade_rows(preds,actuals):
    matched=[]; counts=Counter()
    for r in preds:
        a=actuals.get((r['game_id'],r['team_id'],r['player_id']))
        if a is None: counts['missing_or_unsettled']+=1;continue
        if p3.status(a)!='played': counts['DNP_or_zero_minutes']+=1;continue
        matched.append(dict(r,actual_points=float(a['pts'])))
    return matched,counts

def grade(target):
    path=OUT/f'forecast_{target}.json'; snap=json.loads(path.read_text(encoding='utf-8'))
    if snap['target']!=str(target) or snap['version']!='6a-v1': raise ValueError('Snapshot identity mismatch')
    pregame(snap['games'],utc(snap['captured_utc']))
    schedule,_=get_slate(target); actuals={}; errors=[]; finals=0
    for old in snap['games']:
        gid=old['game_id']
        try:
            g,e=schedule[gid]
            if any(g[k]!=old[k] for k in ('home_id','away_id','tipoff_utc')): raise ValueError('Schedule changed; review required')
            if not g['completed'] or g['state']!='post': raise ValueError('Not final')
            raw=p2.retry(lambda:p1.get('summary',event=gid))
            rows,excluded=repair.parse_repaired(raw,g);repair.check_totals(e,rows)
            for r in rows: actuals[gid,r['team_id'],r['player_id']]=r
            finals+=1
        except Exception as exc: errors.append(f'{gid}: {exc}')
    matched,counts=grade_rows(snap['forecasts'],actuals)
    print('NBA PHASE 6A GRADING RESULTS');print('Final games validated:',finals,'/',len(snap['games']))
    print('Graded player-games:',len(matched),'/',len(snap['forecasts']));print('Ungraded:',dict(counts))
    for metric in p2.metrics(matched): print(metric)
    for error in errors: print('REVIEW:',error)
    if matched:
        p1.write_csv(OUT/f'graded_{target}.csv',matched,list(matched[0]))
    print('Partial until every archived game is validated. Evaluation conditional on positive minutes; ungraded records are not zero-point outcomes. Snapshot preserved.')

def self_test():
    target=date(2026,12,12);g=dict(game_id='g',game_date=str(target),tipoff_utc='2026-12-13T00:00:00Z',home_id='1',away_id='2',home_team='A',away_team='B',state='pre',completed=False)
    h=[dict(game_date=f'2026-12-{i:02}',tipoff_utc=f'2026-12-{i:02}T20:00Z',game_id=str(i),player_id='x',player='Fictional',team_id='1',did_not_play=0,minutes=30,pts=20) for i in range(1,11)]
    preds=make_rows(h,[g],target,[]);assert len(preds)==1 and preds[0]['season_mean_prediction']==20 and preds[0]['reported_status']=='NO_MATCHING_REPORT'
    pregame([g],utc('2026-12-12T22:00Z'))
    for fun in (lambda:pregame([g],utc(g['tipoff_utc'])),lambda:make_rows(h+[dict(h[0],game_date=str(target))],[g],target,[])):
        try:fun()
        except ValueError:pass
        else:raise AssertionError('Timing safeguard failed')
    assert make_rows(h+[dict(h[-1],team_id='2',game_date='2026-12-11')],[g],target,[])==[]
    matched,counts=grade_rows(preds,{('g','1','x'):dict(h[0],pts=23)})
    assert len(matched)==1 and p2.metrics(matched)[0]['mae']==3
    assert not grade_rows(preds,{})[0]
    assert not grade_rows(preds,{('g','1','x'):dict(h[0],did_not_play=1)})[0]
    print('SELF-TEST PASS: chronological history, pre-tipoff gate, latest-team filter, conditional scoring, missing/DNP exclusions.')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--self-test',action='store_true');ap.add_argument('--capture',type=date.fromisoformat);ap.add_argument('--grade',type=date.fromisoformat);a=ap.parse_args()
    if sum([a.self_test,a.capture is not None,a.grade is not None])!=1:ap.error('Choose exactly one of --self-test, --capture YYYY-MM-DD or --grade YYYY-MM-DD')
    if a.self_test:self_test()
    elif a.capture:capture(a.capture)
    else:grade(a.grade)
