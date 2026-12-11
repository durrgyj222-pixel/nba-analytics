"""Local dashboard preview of an existing prospective scoring research snapshot.
No network calls, no new forecasts, no odds or wagering features.
Does not modify nba_site, archive, GitHub or the cloud workflow.
"""
import argparse
import hashlib
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
import nba_phase4a as p4
import nba_phase6a as p6

PREVIEW=Path(__file__).resolve().parent/'nba_preview'


def read_dashboard(path):
    text=path.read_text(encoding='utf-8')
    return json.loads(text.split('id="payload" type="application/json">',1)[1].split('</script>',1)[0])


def validate_snapshot(snap,target):
    if snap['version']!='6a-v1' or snap['target']!=str(target):
        raise ValueError('Archive version/date mismatch')
    if date.fromisoformat(snap['history_end'])>=target:
        raise ValueError('History includes target day')
    stamp=p6.utc(snap['captured_utc'])
    if stamp>datetime.now(timezone.utc): raise ValueError('Capture timestamp is in the future')
    if snap['injury_capture_utc'] and p6.utc(snap['injury_capture_utc'])>stamp:
        raise ValueError('Injury report newer than forecast')
    p6.pregame(snap['games'],stamp)
    games={g['game_id']:g for g in snap['games']}
    if len(games)!=len(snap['games']): raise ValueError('Duplicate games')
    seen=set(); covered=set()
    for r in snap['forecasts']:
        g=games[r['game_id']]
        key=(r['game_id'],r['team_id'],r['player_id'])
        if key in seen: raise ValueError('Duplicate forecast identity')
        seen.add(key); covered.add(r['game_id'])
        if r['game_date']!=str(target) or r['tipoff_utc']!=g['tipoff_utc']:
            raise ValueError('Forecast date/tipoff mismatch')
        if r['team_id'] not in (g['home_id'],g['away_id']): raise ValueError('Team mismatch')
        if r['history_games']<5 or r['last_played']>=str(target): raise ValueError('Invalid prior history')
        for model in p6.MODELS:
            n=r[model]
            if not isinstance(n,(int,float)) or isinstance(n,bool) or not math.isfinite(n) or n<0:
                raise ValueError('Invalid projection value')
    if not seen or covered!=set(games): raise ValueError('Incomplete archived game coverage')
    return snap

TAB='<button data-tab="forecasts" aria-selected="false">Forecasts</button>'
SECTION='''<section id="forecasts" hidden><h2>Archived scoring forecasts</h2><p id="forecastmeta" class="muted"></p><p class="warning">Historical team candidates, not confirmed active rosters. Estimates are conditional on playing. No injury adjustments. Reported status is frozen at capture; no matching report does not establish health. These are research forecasts, not wagering recommendations.</p><div class="filters"><select id="fgame" aria-label="Filter game"><option value="">All archived games</option></select><input id="fsearch" type="search" placeholder="Search player or team" aria-label="Search forecasts"></div><p id="fcount" class="muted" aria-live="polite"></p><div id="flist"></div><p class="muted" id="fhash"></p></section>'''
JS=r'''
const fs=d.forecast_snapshot; const fg=new Map(fs.games.map(g=>[g.game_id,g]));
$('forecastmeta').textContent='Slate: '+fs.target+' · Captured '+new Date(fs.captured_utc).toLocaleString()+' · History through '+fs.history_end+' · Injury snapshot '+(fs.injury_capture_utc?new Date(fs.injury_capture_utc).toLocaleString():'unavailable');
$('fhash').textContent='Archive SHA-256: '+d.forecast_sha256;
for(const g of fs.games.slice().sort((a,b)=>a.tipoff_utc.localeCompare(b.tipoff_utc))){const o=el('option',g.away_team+' @ '+g.home_team);o.value=g.game_id;add($('fgame'),o)}
function renderForecasts(){const q=$('fsearch').value.trim().toLowerCase(),gid=$('fgame').value;const rows=fs.forecasts.filter(r=>(!gid||gid===r.game_id)&&(r.player+' '+r.team).toLowerCase().includes(q));$('fcount').textContent=rows.length+' historical player-game candidates';const list=$('flist');list.replaceChildren();for(const g of fs.games.slice().sort((a,b)=>a.tipoff_utc.localeCompare(b.tipoff_utc))){const group=rows.filter(r=>r.game_id===g.game_id).sort((a,b)=>a.team.localeCompare(b.team)||a.player.localeCompare(b.player));if(!group.length)continue;add(list,el('h2',g.away_team+' @ '+g.home_team),el('small',new Date(g.tipoff_utc).toLocaleString()+' · '+group.length+' candidates'));for(const r of group){const box=el('details');add(box,el('summary',r.player+' · '+r.team),el('p',r.reported_status==='NO_MATCHING_REPORT'?'No matching report — availability unknown':'Reported at capture: '+r.reported_status,'warning'));const stats=el('div',undefined,'statrow');for(const [k,v] of [['Season baseline',r.season_mean_prediction],['Recent average',r.recent_mean_prediction],['Minutes × rate',r.minutes_rate_prediction]]){const n=el('div');add(n,el('b',v.toFixed(1)),el('small',k));add(stats,n)}add(box,stats,el('small',r.history_games+' prior played games · Last appearance '+r.last_played+' · Recent minutes '+r.recent_minutes.toFixed(1)));if(r.reported_status==='Out'||r.reported_status==='Suspension')add(box,el('p','Reported unavailable at capture. Conditional figures are retained only for research auditing.','muted'));add(list,box)}}if(!rows.length)add(list,el('p','No matching candidates.','muted'));}
$('fgame').addEventListener('change',renderForecasts);$('fsearch').addEventListener('input',renderForecasts);renderForecasts();
'''


def render(data,snap,digest):
    data=dict(data,forecast_snapshot=snap,forecast_sha256=digest)
    html=p4.render(data)
    for old,new in [('Research dashboard / v0.1','Research dashboard / v0.2 preview'),('</nav>',TAB+'</nav>'),('<footer id="footer">',SECTION+'<footer id="footer">'),('</script></body></html>',JS+'\n</script></body></html>')]:
        if html.count(old)!=1: raise ValueError('Unexpected dashboard template: '+old)
        html=html.replace(old,new,1)
    return html


def self_test():
    target=date(2026,12,12)
    g=dict(game_id='g',tipoff_utc='2026-12-12T22:00:00Z',home_id='1',away_id='2',home_team='A',away_team='B',state='pre',completed=False)
    r=dict(game_id='g',game_date=str(target),tipoff_utc=g['tipoff_utc'],player_id='p',player='Test </script>',team_id='1',team='A',opponent='B',history_games=5,last_played='2026-12-10',recent_minutes=25,reported_status='Out',**{k:12.5 for k in p6.MODELS})
    snap=dict(version='6a-v1',target=str(target),captured_utc='2026-12-11T07:00:00Z',history_end='2026-12-10',injury_capture_utc=None,games=[g],forecasts=[r])
    # Tests use a past capture relative to system clock or a fixed timestamp earlier than the runtime.
    if p6.utc(snap['captured_utc'])>datetime.now(timezone.utc):
        target=date(2020,12,12);g['tipoff_utc']='2020-12-12T22:00:00Z';r.update(game_date=str(target),tipoff_utc=g['tipoff_utc'],last_played='2020-12-10');snap.update(target=str(target),captured_utc='2020-12-11T07:00:00Z',history_end='2020-12-10')
    validate_snapshot(snap,target)
    h=render({},snap,'test');assert 'data-tab="forecasts"' in h and 'id="forecasts"' in h and 'renderForecasts()' in h
    payload=h.split('id="payload" type="application/json">',1)[1].split('</script>',1)[0]
    assert '<' not in payload and json.loads(payload)['forecast_snapshot']['forecasts'][0]['player']=='Test </script>'
    try: validate_snapshot(dict(snap,forecasts=[r,r]),target)
    except ValueError: pass
    else: raise AssertionError('Duplicate not rejected')
    try: validate_snapshot(dict(snap,captured_utc=g['tipoff_utc']),target)
    except ValueError: pass
    else: raise AssertionError('Post-tipoff archive not rejected')
    print('SELF-TEST PASS: archive identity, timestamp gate, duplicate rejection, safe JSON, dashboard tab integration.')


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--self-test',action='store_true');a.add_argument('--date',type=date.fromisoformat);args=a.parse_args()
    if args.self_test: self_test();return
    if not args.date: a.error('--date YYYY-MM-DD is required')
    path=p6.OUT/f'forecast_{args.date}.json'; raw=path.read_bytes();digest=hashlib.sha256(raw).hexdigest();snap=validate_snapshot(json.loads(raw),args.date)
    data=read_dashboard(p4.SITE/'index.html')
    page=render(data,snap,digest);PREVIEW.mkdir(exist_ok=True);tmp=PREVIEW/'index.tmp';tmp.write_text(page,encoding='utf-8');tmp.replace(PREVIEW/'index.html')
    print('NBA PHASE 6B RESULTS');print('Archived games:',len(snap['games']));print('Player-game candidates:',len(snap['forecasts']));print('Captured UTC:',snap['captured_utc']);print('Archive SHA-256:',digest);print('Preview:',PREVIEW/'index.html');print('Existing dashboard and archived forecast unchanged. Local preview only; not deployed or automatically refreshed.')

if __name__=='__main__':main()
