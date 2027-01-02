from tempfile import TemporaryDirectory
from pathlib import Path
from copy import deepcopy
from nba_phase10 import collect,extract,utc
import json
now=utc('2026-12-26T12:00:00Z')
g=dict(game_id='1',home_team='DEN',away_team='UTAH',tipoff_utc='2026-12-26T19:00:00Z')
p=dict(game_id='1',team_id='7',player_id='4',player='J. Téšt',unavailable=False,projected_points=23,season_ppg=17)
snap=dict(target='2026-12-26',captured_utc='2026-12-26T11:00:00Z',games=[g],forecasts=[p],model=dict(widths=[4,6,8,10],method='Rotation'))
outcomes=[dict(name=side,description='J Test',point=18,price=price) for side,price in [('Over',-110),('Under',105)]]
market=dict(key='player_points',last_update='2026-12-26T11:58:00Z',outcomes=outcomes)
e=dict(id='abc',home_team='Denver Nuggets',away_team='Utah Jazz',commence_time=g['tipoff_utc'],bookmakers=[dict(key='draftkings',markets=[market])])
assert extract(e,g,snap,now)[0]['tier']=='High'
assert extract(e,g,snap,now)[0]['over']==-110
assert not extract(e,g,dict(snap,forecasts=[p,p]),now)
assert not extract(e,g,dict(snap,forecasts=[dict(p,unavailable=True)]),now)
assert not extract(e,g,snap,utc(g['tipoff_utc']))
assert not extract(dict(e,home_team='Boston Celtics'),g,snap,now)
assert not extract(dict(e,commence_time='2026-12-26T20:00:00Z'),g,snap,now)
for invalid in [dict(market,outcomes=[outcomes[0]]),dict(market,outcomes=[outcomes[0],dict(outcomes[1],point=20)]),
                dict(market,key='player_points_q1'),dict(market,last_update='2026-12-26T10:00:00Z')]:
    assert not extract(dict(e,bookmakers=[dict(key='draftkings',markets=[invalid])]),g,snap,now)
with TemporaryDirectory() as root:
    calls=[]
    def fake(key,suffix=''):
        calls.append(suffix)
        return (deepcopy(e) if suffix else [deepcopy(e)]),40
    def trial(key='fixture',f=fake):
        return collect(snap,'sha',root,key,f,lambda:now)
    assert not trial('')['records'] and not calls
    assert not trial(f=lambda k:([e],0))['records']
    def offline(*args):raise OSError('do not print credentials')
    assert not trial(f=offline)['records']
    first=trial()
    assert calls==['','/abc/odds'] and first['covered']==1
    assert trial()['records']==first['records'] and len(calls)==2
    for item in outcomes:item['point']=22.5
    refreshed=collect(snap,'sha',root,'fixture',fake,lambda:utc('2026-12-26T12:03:00Z'),refresh=True)
    assert refreshed['records']==first['records'] and refreshed['latest'][0]['line']==22.5
    assert trial()['latest']==refreshed['latest']
    assert len(calls)==4
    assert 'fixture' not in next(Path(root).glob('*/*.json')).read_text()
print('Phase 10 pregame, matching, price, archive and outage checks passed')

from nba_phase10 import clean_key, provider_category, HTTPError
from io import BytesIO
assert clean_key(' ODDS_API_KEY = "testtoken" ')=='testtoken'
assert clean_key('apiKey=testtoken')=='testtoken'
for code,expected in [('INVALID_KEY','INVALID_KEY'),('DEACTIVATED_KEY','DEACTIVATED_KEY'),('secret','UNKNOWN')]:
    body=json.dumps(dict(error_code=code,message='private')).encode()
    assert provider_category(HTTPError('url',401,'error',{},BytesIO(body)))==expected

# A delayed first capture or an in-progress game must not discard later games.
from nba_phase7a import open_games,check_schedule
import nba_market
late=dict(g,home_id='7',away_id='8',state='pre',completed=False)
early=dict(late,game_id='2',tipoff_utc=now.isoformat())
schedule={'1':(late,None),'2':(early,None)}
assert open_games(schedule,now)==[late]
assert open_games({'2':(dict(early,state='in'),None)},now)==[]
check_schedule(dict(games=[late],skipped_game_ids=['2']),{'1':late,'2':early})
try: check_schedule(dict(games=[late]),{'1':late,'2':early})
except ValueError: pass
else: raise AssertionError('Unexplained schedule change accepted')

with TemporaryDirectory() as root:
    old=dict(id='old',date='2026-12-25',saved='2026-12-25T12:00Z',projection=19,season=18,line=18)
    future=dict(old,id='today',date=snap['target'])
    scores={'old':0,'today':100}
    records=[dict(old,saved='2026-12-25T13:00Z',line=21),old,future]
    model=nba_market.fit(records,scores,snap['target'])
    assert model==nba_market.fit([old],scores,snap['target']) and model['n']==1
    folder=Path(root)/old['date']
    folder.mkdir()
    (folder/'test.json').write_text(json.dumps(dict(date=old['date'],rows=records[:2])))
    trial_snap=dict(snap,forecasts=[dict(p,minutes_rate_prediction=24)],games=[early,late])
    calls.clear()
    study=collect(trial_snap,'sha',root,'fixture',fake,lambda:now,scores=scores)
    assert calls==['','/abc/odds']
    saved=study['records'][-1]
    assert saved['market']['side']==-1 and saved['market']['under']==105
    assert saved['side']==saved['shadow']['side']==1
    assert saved['market']['through']==old['date']
    assert collect(trial_snap,'sha',root,'',clock=lambda:now)['records']==study['records']
print('Partial schedule, locked triples and historical cutoff checks passed')
