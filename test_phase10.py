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
