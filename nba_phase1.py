"""NBA Analytics Lab: phase 1 data collection, no wagering features.
Python 3.10+, standard library only. ESPN public-facing site endpoints are unofficial.
"""
import argparse
import csv
import json
import math
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'nba_data'
BASE = 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/'
FIELDS = ['game_id','game_date','tipoff_utc','team_id','team','opponent_id','opponent','home','player_id','player','position','starter','did_not_play','dnp_reason','minutes','pts','fga','fgm','fg3a','fg3m','fta','ftm','reb','ast','tov','source']


def get(resource, **params):
    url = BASE + resource + '?' + urlencode(params)
    req = Request(url, headers={'User-Agent':'NBAAnalyticsLab/1.0','Accept':'application/json'})
    with urlopen(req, timeout=20) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError('Unexpected response type')
    return result


def numeric(x):
    if x is None or str(x).strip() in ('','--','-','DNP'):
        return ''
    value = float(x)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f'Unexpected numeric stat: {x}')
    return value


def minutes(x):
    if ':' in str(x):
        m,s = str(x).split(':')
        return numeric(m) + numeric(s)/60
    return numeric(x)


def shots(x):
    if not x or x in ('--','-'):
        return '', ''
    a,b = str(x).split('-')
    made, attempted = numeric(a), numeric(b)
    if made > attempted:
        raise ValueError('Made shots exceed attempts')
    return made, attempted


def event_info(e, day):
    c = e['competitions'][0]
    teams = {x['homeAway']:x['team'] for x in c['competitors']}
    home, away = teams['home'], teams['away']
    status = c.get('status', e.get('status', {})).get('type', {})
    return {'game_id':str(e['id']), 'game_date':day.isoformat(),
            'tipoff_utc':e['date'], 'home_id':str(home['id']), 'home_team':home['abbreviation'],
            'away_id':str(away['id']), 'away_team':away['abbreviation'],
            'state':status.get('state','unknown'), 'completed':status.get('completed') is True,
            'season_type':e.get('season',{}).get('type',''),
            'neutral_site':c.get('neutralSite','')}


def parse_box(data, game):
    groups = data['boxscore']['players']
    rows=[]; seen=set(); found=set()
    for group in groups:
        tid = str(group['team']['id'])
        if tid not in (game['home_id'],game['away_id']):
            raise ValueError('Box score team mismatch')
        found.add(tid)
        home = tid == game['home_id']
        for table in group['statistics']:
            keys = table.get('keys') or table.get('labels') or []
            keys = [str(k).lower() for k in keys]
            # Match by field name, not column position across games.
            if not any(k in keys for k in ('pts','points')):
                continue
            for a in table.get('athletes',[]):
                athlete=a['athlete']; pid=str(athlete['id']); key=(tid,pid)
                if key in seen: raise ValueError(f'Duplicate player {key}')
                seen.add(key)
                dnp = a.get('didNotPlay') is True
                stats=a.get('stats') or []
                if not dnp and len(stats)!=len(keys):
                    raise ValueError(f'Mismatched stat columns for {pid}')
                values=dict(zip(keys,stats))
                def pick(*names):
                    return next((values[n] for n in names if n in values),'')
                row=dict(game_id=game['game_id'],game_date=game['game_date'],tipoff_utc=game['tipoff_utc'],
                    team_id=tid,team=game['home_team'] if home else game['away_team'],
                    opponent_id=game['away_id'] if home else game['home_id'],opponent=game['away_team'] if home else game['home_team'],
                    home=int(home),player_id=pid,player=athlete.get('displayName') or athlete.get('fullName',''),
                    position=athlete.get('position',{}).get('abbreviation',''),starter=a.get('starter',''),
                    did_not_play=int(dnp),dnp_reason=str(a.get('reason') or ''),source='ESPN site API')
                if not dnp:
                    row['minutes']=minutes(pick('min','minutes'))
                    row['pts']=numeric(pick('pts','points'))
                    if row['minutes']=='' or row['pts']=='': raise ValueError(f'Missing minutes or points: {pid}')
                    for out, aliases in [('reb',('reb','rebounds')),('ast',('ast','assists')),('tov',('to','tov','turnovers'))]:
                        row[out]=numeric(pick(*aliases))
                    for made,attempt,aliases in [('fgm','fga',('fg','fieldgoalsmade-fieldgoalsattempted')),('fg3m','fg3a',('3pt','threepointfieldgoalsmade-threepointfieldgoalsattempted')),('ftm','fta',('ft','freethrowsmade-freethrowsattempted'))]:
                        row[made],row[attempt]=shots(pick(*aliases))
                rows.append(row)
    if found!={game['home_id'],game['away_id']} or not rows:
        raise ValueError('Incomplete game: expected two teams and player rows')
    for tid in found:
        if sum(r['team_id']==tid and not r['did_not_play'] for r in rows)<5:
            raise ValueError('Fewer than five played rows for a team')
    return rows


def write_csv(path,rows,fields):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
    tmp.replace(path)


def cache_game(game, refresh):
    p=OUT/'games'/f"{game['game_id']}.json"
    if p.exists() and not refresh:
        obj=json.loads(p.read_text(encoding='utf-8'))
        if obj['game_id']!=game['game_id']: raise ValueError('Cache ID mismatch')
        return obj['rows'],True
    data=get('summary',event=game['game_id'])
    rows=parse_box(data,game)
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps({'game_id':game['game_id'],'captured_utc':datetime.now(timezone.utc).isoformat(),'rows':rows}),encoding='utf-8')
    tmp.replace(p)
    return rows,False


def self_test():
    game=dict(game_id='fictional',game_date='2026-01-01',tipoff_utc='2026-01-02T00:00Z',home_id='1',home_team='AAA',away_id='2',away_team='BBB')
    groups=[]
    for tid in ('1','2'):
        athletes=[dict(athlete=dict(id=tid+str(i),displayName='Fictional player'),stats=['30','12','5-10','1-3','1-2','4','3','2'],starter=True) for i in range(5)]
        athletes.append(dict(athlete=dict(id=tid+'9',displayName='Fictional DNP'),didNotPlay=True,reason='Test'))
        groups.append(dict(team=dict(id=tid),statistics=[dict(labels=['MIN','PTS','FG','3PT','FT','REB','AST','TO'],athletes=athletes)]))
    rows=parse_box({'boxscore':{'players':groups}},game)
    assert len(rows)==12 and sum(r['did_not_play'] for r in rows)==2
    assert rows[0]['pts']==12 and rows[0]['fga']==10 and rows[0]['home']==1
    assert 'pts' not in rows[5] and rows[-1]['home']==0
    try: parse_box({'boxscore':{'players':groups[:1]}},game)
    except ValueError: pass
    else: raise AssertionError('Incomplete games must be rejected')
    print('SELF-TEST PASS: fictional player stats, DNP handling, and incomplete-game rejection.')


def main():
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');p.add_argument('--days',type=int,default=5)
    p.add_argument('--date',type=date.fromisoformat,default=date.today(),help='Last scoreboard date (YYYY-MM-DD)');p.add_argument('--refresh',action='store_true')
    args=p.parse_args()
    if args.self_test: self_test();return 0
    if not 1<=args.days<=14: p.error('--days must be between 1 and 14')
    (OUT/'games').mkdir(parents=True,exist_ok=True)
    schedule=[]; rows=[]; errors=[]; seen=set(); cached=0; success=0; expected=0
    for i in reversed(range(args.days)):
        day=args.date-timedelta(days=i)
        try:
            data=get('scoreboard',dates=day.strftime('%Y%m%d'),limit=100)
            events=data['events']
            if not isinstance(events,list): raise ValueError('Invalid events list')
            print(f'{day}: {len(events)} scheduled events',flush=True)
        except Exception as e:
            errors.append(f'{day} scoreboard: {e}');print(errors[-1],flush=True);continue
        for event in events:
            try: game=event_info(event,day)
            except Exception as e:
                errors.append(f'{day} event parse: {e}');continue
            gid=game['game_id']
            if gid in seen: continue
            seen.add(gid);schedule.append(game)
            if not game['completed'] or game['state']!='post': continue
            expected+=1
            try:
                r,hit=cache_game(game,args.refresh);rows.extend(r);success+=1;cached+=int(hit)
                print(f"  {game['away_team']} @ {game['home_team']}: {len(r)} player rows {'(cached)' if hit else ''}",flush=True)
                if not hit:time.sleep(.35)
            except Exception as e:
                errors.append(f'{gid} box score: {e}');print(errors[-1],flush=True)
    label=f'{args.date.isoformat()}_{args.days}days'
    sf=['game_id','game_date','tipoff_utc','home_id','home_team','away_id','away_team','state','completed','season_type','neutral_site']
    write_csv(OUT/f'schedule_{label}.csv',schedule,sf)
    write_csv(OUT/f'player_logs_{label}.csv',rows,FIELDS)
    played=[r for r in rows if not r['did_not_play']]
    counts=Counter(r['player_id'] for r in played)
    status='PASS (sample only)' if not errors and expected>0 and success==expected and played else 'INCOMPLETE / REVIEW'
    lines=['NBA PHASE 1 RESULTS',f'Status: {status}',f'Schedule games: {len(schedule)}',f'Completed games collected: {success}/{expected}',f'Cached games: {cached}',f'Player rows: {len(rows)}',f'Played rows: {len(played)}',f'Explicit DNP rows: {len(rows)-len(played)}',f'Unique players with played rows: {len(counts)}',f'Errors: {len(errors)}',f'Output folder: {OUT}', 'No roster or injury verification yet. Missing player rows do not imply injury. Sample includes all event types returned; not a training dataset yet.',*errors]
    report='\n'.join(lines);(OUT/f'quality_{label}.txt').write_text(report,encoding='utf-8');print('\n'+report)
    return 0 if status.startswith('PASS') else 1

if __name__=='__main__': raise SystemExit(main())
