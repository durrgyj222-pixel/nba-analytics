"""NBA Analytics Lab Phase 2. Season collection and chronological scoring evaluation.
Place beside nba_phase1.py. Python 3.10+, standard library. No wagering features.
ESPN unofficial public-facing endpoints; no guarantees of access or completeness.
"""
import argparse
import json
import math
import time
from collections import defaultdict, Counter
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from pathlib import Path
import nba_phase1 as p1

OUT = p1.OUT
PHASE = OUT / 'phase2'
SCORES = PHASE / 'scoreboards'


def retry(fn):
    try:
        return fn()
    except Exception:
        time.sleep(2)
        return fn()


def scoreboard(day, refresh=False):
    path = SCORES / f'{day}.json'
    if path.exists() and not refresh:
        obj = json.loads(path.read_text(encoding='utf-8'))
        if obj.get('day') != str(day) or not isinstance(obj.get('events'), list):
            raise ValueError('Invalid cached scoreboard')
        return obj['events'], True
    data = retry(lambda: p1.get('scoreboard', dates=day.strftime('%Y%m%d'), limit=100))
    events = data['events']
    if not isinstance(events, list) or len(events) >= 100:
        raise ValueError('Invalid or possibly truncated scoreboard')
    # Cache only settled nonempty days older than two days. Empty or unsettled
    # days are rechecked on each run, rather than permanently losing games.
    if events and day < date.today()-timedelta(days=2) and all(
        e['competitions'][0].get('status', e.get('status', {})).get('type', {}).get('completed') is True for e in events):
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps({'day':str(day),'events':events}),encoding='utf-8')
        tmp.replace(path)
    time.sleep(.35)
    return events, False


def classify(event, game):
    # Do not guess season category when the source does not report it.
    if str(game['season_type']) != '2':
        return 'other_or_unknown_season_type'
    c = event['competitions'][0]
    notes = ' '.join(str(n.get('headline','')) for n in c.get('notes',[]) if isinstance(n,dict)).lower()
    # NBA Cup title game is not a regular-season standings game.
    if ('cup' in notes or 'in-season tournament' in notes) and ('championship' in notes or ' final' in notes) and 'semifinal' not in notes and 'quarterfinal' not in notes:
        return 'explicit_cup_final'
    return 'regular_source_type_2'


def validate_rows(rows, game):
    seen=set(); players=set(); counts=Counter()
    for r in rows:
        if r['game_id'] != game['game_id'] or r['game_date'] != game['game_date'] or r['tipoff_utc'] != game['tipoff_utc']:
            raise ValueError('Cached row game/date/tipoff mismatch')
        tid = r['team_id']; pid = r['player_id']
        if not pid or pid in players or tid not in (game['home_id'],game['away_id']):
            raise ValueError('Invalid or duplicate player/team identity')
        players.add(pid)
        if r['opponent_id'] != (game['away_id'] if tid==game['home_id'] else game['home_id']):
            raise ValueError('Opponent mismatch')
        if (tid,pid) in seen: raise ValueError('Duplicate box-score row')
        seen.add((tid,pid))
        if r['did_not_play'] not in (0,1): raise ValueError('Unknown participation flag')
        if not r['did_not_play']:
            if any(not math.isfinite(float(r[k])) or float(r[k])<0 for k in ('minutes','pts')):
                raise ValueError('Invalid played stats')
            counts[tid]+=1
    if any(counts[t]<5 for t in (game['home_id'],game['away_id'])):
        raise ValueError('Incomplete teams')


def features(hist):
    # Same-team played games strictly before the target date, minimum 5.
    if len(hist)<5: return None
    recent=hist[-10:]
    season=mean(float(r['pts']) for r in hist)
    last10=mean(float(r['pts']) for r in recent)
    mins=mean(float(r['minutes']) for r in recent)
    total_minutes=sum(float(r['minutes']) for r in hist)
    if total_minutes<=0: return None
    ppm=sum(float(r['pts']) for r in hist)/total_minutes
    return dict(history_games=len(hist),recent_games=len(recent),season_ppg=round(season,4),recent_ppg=round(last10,4),recent_minutes=round(mins,4),season_points_per_minute=round(ppm,5),
                season_mean_prediction=round(season,4),recent_mean_prediction=round(last10,4),minutes_rate_prediction=round(mins*ppm,4))


def evaluate(rows):
    by_day=defaultdict(list); history=defaultdict(list); predictions=[]
    for r in rows:
        if not r['did_not_play'] and float(r['minutes'])>0:
            by_day[r['game_date']].append(r)
    for day in sorted(by_day):
        current=sorted(by_day[day],key=lambda r:(r['tipoff_utc'],r['game_id'],r['player_id']))
        for r in current:
            f=features(history[(r['player_id'],r['team_id'])])
            if f is not None:
                predictions.append(dict(game_date=day,game_id=r['game_id'],player_id=r['player_id'],player=r['player'],team=r['team'],team_id=r['team_id'],opponent=r['opponent'],actual_points=r['pts'],**f))
        # All games on the target date are held out until predictions are made.
        for r in current: history[(r['player_id'],r['team_id'])].append(r)
    return predictions, history

PRED_FIELDS=['game_date','game_id','player_id','player','team','team_id','opponent','actual_points','history_games','recent_games','season_ppg','recent_ppg','recent_minutes','season_points_per_minute','season_mean_prediction','recent_mean_prediction','minutes_rate_prediction']
MODELS=['season_mean_prediction','recent_mean_prediction','minutes_rate_prediction']


def metrics(predictions):
    if not predictions: return []
    result=[]
    for name in MODELS:
        errors=[r[name]-float(r['actual_points']) for r in predictions]
        result.append(dict(model=name,n=len(errors),mae=round(mean(abs(e) for e in errors),4),rmse=round(math.sqrt(mean(e*e for e in errors)),4),bias=round(mean(errors),4)))
    return result


def self_test():
    rows=[]
    for i in range(1,9):
        rows.append(dict(game_date=f'2026-10-{i:02}',tipoff_utc=f'2026-10-{i:02}T20:00Z',game_id=str(i),player_id='fake',player='Fictional',team='A',team_id='1',opponent='B',did_not_play=0,minutes=30,pts=i*2))
    rows.append(dict(rows[-1],game_id='9',team_id='3',team='C',pts=99))
    rows.append(dict(rows[-2],game_date='2026-10-09',did_not_play=1,pts='',minutes=''))
    preds,hist=evaluate(rows)
    assert len(preds)==3 and preds[0]['game_date']=='2026-10-06'
    assert preds[0]['season_mean_prediction']==6 and preds[0]['actual_points']==12
    assert preds[-1]['history_games']==7 and len(hist[('fake','1')])==8
    assert len(hist[('fake','3')])==1 and len(metrics(preds))==3
    print('SELF-TEST PASS: chronological holdout, minimum history, trade/team separation, DNP exclusion and error metrics.')


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--self-test',action='store_true')
    a.add_argument('--start',type=date.fromisoformat,default=date(2026,10,1))
    a.add_argument('--end',type=date.fromisoformat,default=date.today()-timedelta(days=1))
    a.add_argument('--refresh-schedule',action='store_true')
    args=a.parse_args()
    if args.self_test: self_test();return 0
    if not args.start<=args.end<date.today() or (args.end-args.start).days>200:
        a.error('Use a past date range of at most 201 days, ending before today.')
    SCORES.mkdir(parents=True,exist_ok=True);(OUT/'games').mkdir(parents=True,exist_ok=True)
    rows=[];schedule=[];seen=set();errors=[];skips=Counter();expected=success=cache_hits=0
    for i in range((args.end-args.start).days+1):
        day=args.start+timedelta(days=i)
        try: events,hit=scoreboard(day,args.refresh_schedule)
        except Exception as e:
            errors.append(f'{day} scoreboard: {e}');print(errors[-1],flush=True);continue
        done=0;cached=0
        for event in events:
            try:
                game=p1.event_info(event,day);kind=classify(event,game)
                gid=game['game_id']
                if gid in seen:
                    errors.append(f'Duplicate schedule game {gid} on {day}');continue
                seen.add(gid);schedule.append(dict(game,category=kind))
                if kind!='regular_source_type_2': skips[kind]+=1;continue
                if not game['completed'] or game['state']!='post':
                    skips['not_completed']+=1;continue
                expected+=1
                r,hit=retry(lambda:p1.cache_game(game,False))
                validate_rows(r,game)
                rows.extend(r);success+=1;done+=1;cached+=int(hit);cache_hits+=int(hit)
                if not hit:time.sleep(.35)
            except Exception as e:
                errors.append(f'{day} event {event.get("id","?")}: {e}');print(errors[-1],flush=True)
        print(f'{day}: {len(events)} events | {done} eligible completed games | {cached} cached',flush=True)
    label=f'{args.start}_to_{args.end}'
    p1.write_csv(PHASE/f'player_logs_{label}.csv',rows,p1.FIELDS)
    sf=['game_id','game_date','tipoff_utc','home_id','home_team','away_id','away_team','state','completed','season_type','neutral_site','category']
    p1.write_csv(PHASE/f'schedule_{label}.csv',schedule,sf)
    predictions,history=evaluate(rows)
    scores=metrics(predictions)
    p1.write_csv(PHASE/f'baseline_evaluation_{label}.csv',predictions,PRED_FIELDS)
    p1.write_csv(PHASE/f'baseline_metrics_{label}.csv',scores,['model','n','mae','rmse','bias'])
    ok=not errors and expected>0 and expected==success and bool(predictions) and not skips['not_completed']
    # Report unknown season types explicitly; they are never silently included.
    unknown=sum(str(g['season_type']) not in ('1','2','3','4','5') for g in schedule)
    if unknown: ok=False
    lines=['NBA PHASE 2 RESULTS',f'Status: {"PASS (source-scoped historical evaluation)" if ok else "INCOMPLETE / REVIEW"}',
           f'Date range: {args.start} to {args.end}',f'Schedule events: {len(schedule)}',f'Eligible completed games collected: {success}/{expected}',f'Cached games reused: {cache_hits}',f'Player rows: {len(rows)}',f'Explicit DNP rows: {sum(r["did_not_play"] for r in rows)}',f'Unique played players: {len({r["player_id"] for r in rows if not r["did_not_play"]})}',f'Excluded event counts: {dict(skips)}',f'Unknown season types: {unknown}',f'Evaluated player-games: {len(predictions)}',f'Errors: {len(errors)}', '', 'BASELINE RESULTS (points; lower MAE/RMSE is better)']
    lines += [f'{s["model"]}: MAE={s["mae"]:.4f}, RMSE={s["rmse"]:.4f}, bias={s["bias"]:+.4f}, N={s["n"]}' for s in scores]
    lines += ['',f'Output folder: {PHASE}', 'Scope: ESPN season type 2; explicitly labeled Cup final excluded. Source labels and schedule completeness are not independently verified.', 'Evaluation conditional on playing positive minutes, minimum 5 previous same-team games. Same-date games never inform each other. No live availability predictions.', 'Retrospective box scores may contain revisions. No archived pregame injury reports. DNP is not proof of injury.', 'No tuned weights, no wagering features, no phone deployment. Partial runs are not certified results.',*errors]
    report='\n'.join(lines);(PHASE/f'quality_{label}.txt').write_text(report,encoding='utf-8');print('\n'+report)
    return 0 if ok else 1

if __name__=='__main__': raise SystemExit(main())
