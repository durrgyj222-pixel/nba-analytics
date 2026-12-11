"""Historical NBA teammate-absence research (retrospective scenario, NOT pregame backtest).
Uses only existing Phase 2 CSVs. Standard library. No network, odds, or live recommendations.
"""
import argparse
import csv
import hashlib
import math
from collections import Counter, defaultdict
from datetime import date
from statistics import mean
from pathlib import Path
import nba_phase1 as p1
import nba_phase2 as p2

OUT = p1.OUT / 'phase3a'
MIN_HISTORY = 5
MIN_ABSENT = 3
MIN_PRESENT = 5
SHRINK = 8.0  # fixed research assumption, not fitted
TOP = 3


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def load(start, end):
    label = f'{start}_to_{end}'
    lp = p2.PHASE / f'player_logs_{label}.csv'
    sp = p2.PHASE / f'schedule_{label}.csv'
    qp = p2.PHASE / f'quality_{label}.txt'
    paths = (lp, sp, qp)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    quality = qp.read_text(encoding='utf-8')
    if 'Errors: 0\n' not in quality:
        raise ValueError('Phase 2 has collection errors; repair them first.')
    rows = read_csv(lp)
    schedule = read_csv(sp)
    eligible = {}
    unsettled = 0
    for s in schedule:
        if s['category'] != 'regular_source_type_2':
            continue
        if s['completed'] != 'True' or s['state'] != 'post':
            unsettled += 1
            continue
        if s['game_id'] in eligible:
            raise ValueError('Duplicate eligible schedule game')
        eligible[s['game_id']] = s
    grouped = defaultdict(list)
    for r in rows:
        r['did_not_play'] = int(r['did_not_play'])
        if r['did_not_play'] == 0:
            r['minutes'] = float(r['minutes'])
            r['pts'] = float(r['pts'])
        if not str(start) <= r['game_date'] <= str(end):
            raise ValueError('Date outside requested range')
        grouped[r['game_id']].append(r)
    if not grouped or set(grouped) != set(eligible):
        raise ValueError('Player log and eligible schedule game IDs differ')
    for gid, rs in grouped.items():
        p2.validate_rows(rs, eligible[gid])
    return rows, hashes, unsettled, len(eligible)


def status(row):
    if row is None:
        return 'unknown'
    if row['did_not_play'] == 1:
        return 'dnp'
    if row['did_not_play'] == 0 and float(row['minutes']) > 0:
        return 'played'
    return 'unknown'


def evaluate(rows):
    games = defaultdict(dict)
    days = defaultdict(list)
    histories = defaultdict(list)
    team_histories = defaultdict(dict)
    for r in rows:
        key = (r['game_id'], r['team_id'])
        if r['player_id'] in games[key]:
            raise ValueError('Duplicate game-team-player row')
        games[key][r['player_id']] = r
        if status(r) == 'played':
            days[r['game_date']].append(r)
    out = []
    counts = Counter()
    for day in sorted(days):
        current = sorted(days[day], key=lambda r:(r['tipoff_utc'], r['game_id'], r['player_id']))
        for r in current:
            pid, tid = r['player_id'], r['team_id']
            hist = histories[(pid, tid)]
            f = p2.features(hist)
            if f is None:
                continue
            base = f['season_mean_prediction']
            item = dict(game_date=day, game_id=r['game_id'], player_id=pid, player=r['player'],
                        team_id=tid, team=r['team'], actual_points=r['pts'], baseline=base,
                        scenario_prediction=base, applied=0, context='', absent_id='', absent_name='',
                        dnp_reason='', prior_absent_n='', prior_present_n='', prior_absent_ppg='',
                        prior_present_ppg='', prior_absent_minutes='', prior_present_minutes='',
                        prior_absent_ppm='', prior_present_ppm='', adjustment='')
            # Rank teammates using only earlier same-team played games.
            candidates = [(other, mean(float(x['minutes']) for x in h))
                          for other,h in team_histories[tid].items()
                          if other != pid and len(h) >= MIN_HISTORY]
            top = [x[0] for x in sorted(candidates, key=lambda x:(-x[1],x[0]))[:TOP]]
            now = games[(r['game_id'],tid)]
            states = {other:status(now.get(other)) for other in top}
            absent = [other for other,s in states.items() if s=='dnp']
            if len(top) != TOP:
                item['context']='insufficient_teammate_history'
            elif 'unknown' in states.values():
                item['context']='unknown_teammate_status'
            elif len(absent) != 1:
                item['context']='multiple_dnp' if absent else 'all_top_teammates_played'
            else:
                a = absent[0]
                others = [x for x in top if x != a]
                item.update(absent_id=a, absent_name=now[a]['player'], dnp_reason=now[a].get('dnp_reason',''))
                # Match past games on the same three teammates; require the other two played.
                off, on = [], []
                for old in hist:
                    past = games[(old['game_id'],tid)]
                    if any(status(past.get(x))!='played' for x in others):
                        continue
                    s = status(past.get(a))
                    if s=='dnp': off.append(old)
                    elif s=='played': on.append(old)
                item.update(prior_absent_n=len(off), prior_present_n=len(on))
                if len(off)<MIN_ABSENT or len(on)<MIN_PRESENT:
                    item['context']='insufficient_matched_samples'
                else:
                    off_ppg=mean(x['pts'] for x in off)
                    on_ppg=mean(x['pts'] for x in on)
                    w=len(off)/(len(off)+SHRINK)
                    # Shrink the absence-condition mean toward unconditional history.
                    # Do not add the full on/off difference: baseline may include absences already.
                    prediction=round(base+w*(off_ppg-base),4)
                    item.update(context='single_explicit_dnp_matched',applied=1,
                                scenario_prediction=prediction, adjustment=round(prediction-base,4),
                                prior_absent_ppg=round(off_ppg,4),prior_present_ppg=round(on_ppg,4),
                                prior_absent_minutes=round(mean(x['minutes'] for x in off),4),
                                prior_present_minutes=round(mean(x['minutes'] for x in on),4),
                                prior_absent_ppm=round(sum(x['pts'] for x in off)/sum(x['minutes'] for x in off),5),
                                prior_present_ppm=round(sum(x['pts'] for x in on)/sum(x['minutes'] for x in on),5))
            counts[item['context']]+=1
            out.append(item)
        # Same-date games cannot contribute history to one another.
        for r in current:
            key=(r['player_id'],r['team_id'])
            histories[key].append(r)
            team_histories[r['team_id']][r['player_id']]=histories[key]
    return out, counts


def scores(rows):
    if not rows:
        return 'N=0 | insufficient sample'
    lines=[]
    for k in ('baseline','scenario_prediction'):
        e=[r[k]-float(r['actual_points']) for r in rows]
        lines.append(f'{k}: MAE={mean(abs(x) for x in e):.4f}, RMSE={math.sqrt(mean(x*x for x in e)):.4f}, bias={mean(e):+.4f}, N={len(e)}')
    return '\n'.join(lines)


def self_test():
    rows=[]
    for i in range(1,16):
        for pid in ('P','A','B','C'):
            dnp = pid=='A' and i in (7,8,9,13,14,15)
            if pid=='A' and i==15: continue # missing is unknown, not DNP
            pts=(30 if i in (7,8,9,13,14) else 10) if pid=='P' else 12
            rows.append(dict(game_date=f'2026-11-{i:02}',tipoff_utc=f'2026-11-{i:02}T20:00Z',game_id=str(i),team_id='1',team='AAA',player_id=pid,player=pid,minutes='' if dnp else 30,pts='' if dnp else pts,did_not_play=int(dnp),dnp_reason='TEST DNP' if dnp else ''))
    result,_=evaluate(rows)
    target=[r for r in result if r['player_id']=='P' and r['game_id']=='13'][0]
    assert target['applied']==1 and target['prior_absent_n']==3 and target['prior_present_n']==9
    assert target['baseline']==15 and target['prior_absent_ppg']==30
    assert abs(target['scenario_prediction']-(15+3/11*15))<.0001
    last=[r for r in result if r['player_id']=='P' and r['game_id']=='15'][0]
    assert last['context']=='unknown_teammate_status' and last['applied']==0
    # Explicitly compare all baseline forecasts to Phase 2 for identical sample.
    baseline,_=p2.evaluate([dict(r,opponent='BBB') for r in rows])
    key=lambda r:(r['game_id'],r['team_id'],r['player_id'])
    assert {key(r):r['baseline'] for r in result}=={key(r):r['season_mean_prediction'] for r in baseline}
    print('SELF-TEST PASS: matched samples, chronological holdout, missing vs DNP, shrinkage, baseline equivalence.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test',action='store_true')
    p.add_argument('--start',type=date.fromisoformat,default=date(2026,10,1))
    p.add_argument('--end',type=date.fromisoformat,default=date(2026,12,10))
    a=p.parse_args()
    if a.self_test:
        self_test();return
    rows,hashes,unsettled,games=load(a.start,a.end)
    out,counts=evaluate(rows)
    if not out: raise ValueError('No eligible player-games')
    baseline,_=p2.evaluate(rows)
    key=lambda r:(r['game_id'],r['team_id'],r['player_id'])
    if {key(r):r['baseline'] for r in out}!={key(r):r['season_mean_prediction'] for r in baseline}:
        raise ValueError('Baseline comparison mismatch')
    subset=[r for r in out if r['applied']]
    label=f'{a.start}_to_{a.end}'
    OUT.mkdir(parents=True,exist_ok=True)
    p1.write_csv(OUT/f'scenarios_{label}.csv',out,list(out[0]))
    lines=['NBA PHASE 3A RESULTS',f'Validated completed games: {games}',f'Unsettled regular-season events excluded: {unsettled}',f'Baseline eligible player-games: {len(out)}',f'Applied historical absence scenarios: {len(subset)} ({100*len(subset)/len(out):.2f}%)',f'Context counts: {dict(sorted(counts.items()))}', '', 'ALL ELIGIBLE ROWS (unchanged baseline elsewhere)',scores(out),'','MATCHED ABSENCE SUBSET (same rows for both methods)',scores(subset),'',f'Fixed research settings: top {TOP} prior minutes teammates, minimum {MIN_HISTORY} prior played games, min {MIN_ABSENT} absent and {MIN_PRESENT} present matched games; shrinkage {SHRINK:g}.', 'IMPORTANT: target-game DNP and participation are retrospective box-score facts, not verified pregame information. This is an oracle-context scenario experiment, NOT a deployable forecast or a clean pregame backtest. No injury status inferred. Missing and zero-minute rows are unknown. Prior teammate status is not proof of causal effects. No live recommendations or odds.', 'Source scope inherits Phase 2; schedules are not independently verified. No claims of model improvement without prospective testing.',f'Output folder: {OUT}', 'Input SHA-256:',*[f'{k}: {v}' for k,v in hashes.items()]]
    report='\n'.join(lines)
    (OUT/f'quality_{label}.txt').write_text(report,encoding='utf-8')
    print(report)

if __name__=='__main__': main()
