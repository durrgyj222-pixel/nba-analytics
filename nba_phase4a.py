"""Build a standalone, mobile-friendly NBA historical analytics dashboard.
No odds, bet selection, live projections or injury adjustments. No network calls.
Requires the existing Phase 1, 2, 3A files and completed Phase 2 CSVs.
"""
import argparse
import json
import math
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean
import nba_phase1 as p1
import nba_phase2 as p2
import nba_phase3a as p3

SITE = Path(__file__).resolve().parent / 'nba_site'


def player_summaries(rows):
    history = defaultdict(list)
    for r in rows:
        if r['did_not_play'] == 0 and float(r['minutes']) > 0:
            history[(r['player_id'], r['team_id'])].append(r)
    output = []
    for (pid, tid), h in history.items():
        h.sort(key=lambda r:(r['game_date'], r['tipoff_utc'], r['game_id']))
        last = h[-1]
        output.append(dict(id=pid, team_id=tid, name=last['player'], team=last['team'],
            games=len(h), ppg=round(mean(float(r['pts']) for r in h),1),
            recent=round(mean(float(r['pts']) for r in h[-10:]),1),
            mpg=round(mean(float(r['minutes']) for r in h),1),
            last=last['game_date'], history=[dict(date=r['game_date'],opponent=r['opponent'],
            pts=float(r['pts']),minutes=round(float(r['minutes']),1)) for r in h]))
    return sorted(output,key=lambda r:(r['team'],r['name'].casefold(),r['id']))


def load_injuries():
    files=sorted((p1.OUT/'phase3b').glob('*_injury_audit.csv'),reverse=True)
    if not files: return [],None,'No injury snapshot found.'
    rows=p3.read_csv(files[0]); quality=files[0].with_name(files[0].name.replace('_injury_audit.csv','_quality.txt'))
    if not quality.exists(): raise ValueError('Latest injury snapshot has no quality report')
    report=quality.read_text(encoding='utf-8')
    if not rows or 'Parser issues: 0\n' not in report or 'Status: PARSED (coverage audit only)' not in report:
        raise ValueError('Latest injury snapshot failed its audit')
    stamps={r['capture_utc'] for r in rows}
    if len(stamps)!=1: raise ValueError('Mixed injury capture timestamps')
    stamp=next(iter(stamps)); dt=datetime.fromisoformat(stamp)
    if dt.tzinfo is None or dt>datetime.now(timezone.utc): raise ValueError('Invalid injury capture time')
    keys=[(r['team_id'],r['player_id']) for r in rows]
    if len(keys)!=len(set(keys)): raise ValueError('Duplicate injury ID/team')
    data=[{k:r[k] for k in ('team_id','team','player_id','player','status','identity_check')} for r in rows]
    return sorted(data,key=lambda r:(r['team'],r['player'].casefold())),stamp,'ESPN secondary report; not official game-specific availability. No entry does not mean healthy.'


HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="theme-color" content="#121c2e"><meta name="apple-mobile-web-app-capable" content="yes"><title>NBA Analytics Lab</title><style>
:root{color-scheme:dark;--bg:#101827;--panel:#192437;--line:#32405a;--muted:#b4c2d6;--ink:#f1f5fc;--accent:#83d7c2}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,sans-serif}main{max-width:850px;margin:auto;padding:28px 16px 50px}h1{font-size:28px;letter-spacing:-1px;margin:0 0 4px}h2{font-size:19px;margin:0 0 12px}p{margin:8px 0}.eyebrow{color:var(--accent);font-size:12px;letter-spacing:1.6px;font-weight:700;text-transform:uppercase}.muted,small{color:var(--muted)}nav{display:flex;gap:6px;margin:22px 0 15px;flex-wrap:wrap}button,input,select{font:inherit;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--ink);padding:10px}button{cursor:pointer}button[aria-selected="true"]{background:var(--accent);color:#101827;font-weight:700;border-color:var(--accent)}.panel,.player,details{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px;margin:10px 0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.metric{font-size:24px;font-weight:700;font-variant-numeric:tabular-nums}.filters{display:flex;flex-wrap:wrap;gap:8px}.filters input{flex:1;min-width:160px}.filters select{max-width:100%}summary{cursor:pointer;font-weight:650;list-style-position:outside;margin-left:12px}.statrow{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin:10px 0}.statrow b{font-size:19px;display:block}.tag{color:var(--accent);font-size:12px}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px 4px;border-bottom:1px solid var(--line);font-size:13px}th{color:var(--muted)}.scroll{overflow:auto}.warning{border-left:3px solid #e5b979;padding-left:10px}footer{margin-top:24px;font-size:12px;color:var(--muted)}[hidden]{display:none!important}
</style></head><body><main><header><div class="eyebrow">Research dashboard / v0.1</div><h1>NBA Analytics Lab</h1><p class="muted" id="dates"></p></header><nav aria-label="Dashboard sections"><button data-tab="overview" aria-selected="true">Overview</button><button data-tab="players" aria-selected="false">Players</button><button data-tab="injuries" aria-selected="false">Injury reports</button><button data-tab="accuracy" aria-selected="false">Accuracy</button></nav>
<section id="overview"><div class="grid" id="counts"></div><div class="panel"><h2>Research status</h2><p>Historical box scores are available. Injury reports are displayed separately; no injury adjustment has been validated.</p><p class="warning" id="scope"></p></div></section>
<section id="players" hidden><h2>Historical player statistics</h2><p class="muted">Same-team games with positive minutes only. Last 10 means up to 10 games. Historical team association is not a verified current roster.</p><div class="filters"><input id="search" type="search" placeholder="Search player" aria-label="Search player"><select id="team" aria-label="Filter historical team"><option value="">All teams</option></select></div><p class="muted" id="found" aria-live="polite"></p><div id="playerlist"></div></section>
<section id="injuries" hidden><h2>Reported injury status</h2><p id="injurytime" class="muted"></p><p class="warning" id="injurynote"></p><div class="filters"><input id="injsearch" type="search" placeholder="Search name or team" aria-label="Search reported injuries"></div><div id="injlist"></div></section>
<section id="accuracy" hidden><h2>Historical baseline evaluation</h2><p class="muted">Predictions used earlier same-team games only, evaluated conditional on playing positive minutes and at least five previous games.</p><div class="panel scroll"><table><thead><tr><th>Method</th><th>MAE</th><th>RMSE</th><th>N</th></tr></thead><tbody id="metrics"></tbody></table></div><p class="warning">Retrospective source data may have revisions; this is not an independently validated prospective model. No injury adjustment or wagering features.</p></section>
<footer id="footer"></footer></main><script id="payload" type="application/json">__PAYLOAD__</script><script>
'use strict';const d=JSON.parse(document.getElementById('payload').textContent);const $=id=>document.getElementById(id);function el(tag,txt,cls){const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e;}function add(parent,...nodes){parent.append(...nodes)}function metric(label,val){const b=el('div',undefined,'panel');add(b,el('small',label),el('div',String(val),'metric'));return b;}function row(parent,vals){const tr=el('tr');for(const v of vals)add(tr,el('td',String(v)));add(parent,tr);}
$('dates').textContent='Historical data: '+d.start+' to '+d.end;$('scope').textContent=d.unsettled+' unsettled source event(s) excluded. Source schedule completeness is not independently verified.';$('footer').textContent='Built '+new Date(d.built).toLocaleString()+' · Source: ESPN public-facing data · Static snapshot, not live.';add($('counts'),metric('Completed games',d.games),metric('Unique played players',d.players),metric('Evaluated player-games',d.evaluated),metric('Reported injury entries',d.injuries.length));
for(const b of document.querySelectorAll('nav button'))b.addEventListener('click',()=>{for(const x of document.querySelectorAll('nav button')){x.setAttribute('aria-selected',String(x===b));$(x.dataset.tab).hidden=x!==b}});
for(const t of [...new Set(d.profiles.map(p=>p.team))].sort()){const o=el('option',t);o.value=t;add($('team'),o)}
function renderPlayers(){const q=$('search').value.trim().toLowerCase(),t=$('team').value;const found=d.profiles.filter(p=>(!t||t===p.team)&&p.name.toLowerCase().includes(q));$('found').textContent=found.length+' historical player-team records';const list=$('playerlist');list.replaceChildren();for(const p of found){const box=el('details');const s=el('summary',p.name+' · '+p.team);add(box,s,el('small',p.games+' played games · Last appearance '+p.last));const stats=el('div',undefined,'statrow');for(const [k,v] of [['Season PPG',p.ppg],['Recent PPG',p.recent],['Minutes/game',p.mpg]]){const n=el('div');add(n,el('b',v.toFixed(1)),el('small',k));add(stats,n)}add(box,stats);const table=el('table');const header=el('thead'),tr=el('tr');for(const h of ['Date','Opponent','PTS','MIN'])add(tr,el('th',h));add(header,tr);add(table,header);const body=el('tbody');for(const g of p.history.slice().reverse())row(body,[g.date,g.opponent,g.pts,g.minutes]);add(table,body);const wrap=el('div',undefined,'scroll');add(wrap,table);add(box,wrap);add(list,box)}}
$('search').addEventListener('input',renderPlayers);$('team').addEventListener('change',renderPlayers);renderPlayers();
function renderInjuries(){const q=$('injsearch').value.trim().toLowerCase();const list=$('injlist');list.replaceChildren();for(const r of d.injuries.filter(r=>(r.player+' '+r.team+' '+r.status).toLowerCase().includes(q))){const b=el('div',undefined,'player');add(b,el('strong',r.player+' · '+(r.team||'Team ID '+r.team_id)),el('p',r.status,'tag'),el('small',r.identity_check==='SAME_TEAM_HISTORY_MATCH'?'Same-team historical ID match; roster not verified':'Historical identity not confirmed: '+r.identity_check));add(list,b)}if(!list.children.length)add(list,el('p','No matching entries. This is not evidence of health.','muted'));}
$('injurytime').textContent=d.injury_stamp?'Snapshot captured '+new Date(d.injury_stamp).toLocaleString()+' (not live)':'No verified snapshot';$('injurynote').textContent=d.injury_note;$('injsearch').addEventListener('input',renderInjuries);renderInjuries();const names={season_mean_prediction:'Season average',recent_mean_prediction:'Recent average',minutes_rate_prediction:'Minutes × rate'};for(const m of d.metrics)row($('metrics'),[names[m.model]||m.model,m.mae.toFixed(4),m.rmse.toFixed(4),m.n]);
</script></body></html>'''


def render(data):
    # Escape HTML-significant characters before embedding JSON inside script.
    payload=json.dumps(data,ensure_ascii=True,allow_nan=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    return HTML.replace('__PAYLOAD__',payload)


def self_test():
    def row(day,pts,minutes=30,dnp=0,team='1'):
        return dict(player_id='123',team_id=team,team='AAA',player='Fake </script>',game_date=day,tipoff_utc=day+'T23:00Z',game_id=day+team,opponent='BBB',pts=pts,minutes=minutes,did_not_play=dnp)
    rows=[row('2026-10-20',10),row('2026-10-21',20),row('2026-10-22',0,0),row('2026-10-23',0,0,1),row('2026-10-24',40,30,0,'2')]
    p=player_summaries(rows)
    assert len(p)==2 and p[0]['games']==2 and p[0]['ppg']==15 and p[1]['ppg']==40
    page=render({'profiles':p}); embedded=page.split('type="application/json">',1)[1].split('</script>',1)[0]
    assert json.loads(embedded)['profiles'][0]['name']=='Fake </script>' and '<' not in embedded
    print('SELF-TEST PASS: historical team separation, DNP/zero-minute exclusions, safe embedded JSON.')


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--self-test',action='store_true');a.add_argument('--start',type=date.fromisoformat,default=date(2026,10,1));a.add_argument('--end',type=date.fromisoformat,default=date(2026,12,10));args=a.parse_args()
    if args.self_test: self_test();return 0
    rows,hashes,unsettled,games=p3.load(args.start,args.end)
    preds,_=p2.evaluate(rows);metrics=p2.metrics(preds);profiles=player_summaries(rows)
    if not profiles or not metrics: raise ValueError('Insufficient historical data')
    try: injuries,stamp,note=load_injuries()
    except Exception as e: injuries,stamp,note=[],None,'Injury snapshot withheld: '+str(e);print('INJURY REVIEW:',e)
    data=dict(start=str(args.start),end=str(args.end),built=datetime.now(timezone.utc).isoformat(),games=games,unsettled=unsettled,players=len({p['id'] for p in profiles}),evaluated=len(preds),profiles=profiles,metrics=metrics,injuries=injuries,injury_stamp=stamp,injury_note=note)
    SITE.mkdir(exist_ok=True);target=SITE/'index.html';tmp=SITE/'index.tmp';tmp.write_text(render(data),encoding='utf-8');tmp.replace(target)
    print('NBA PHASE 4A RESULTS');print('Historical games:',games);print('Unsettled events excluded:',unsettled);print('Historical player-team profiles:',len(profiles));print('Evaluated player-games:',len(preds));print('Injury report entries:',len(injuries));print('Injury snapshot UTC:',stamp or 'UNAVAILABLE');print('Dashboard:',target);print('Static snapshot; no live updates, current roster verification, or injury-based forecasts. Open index.html in your browser.');return 0

if __name__=='__main__': raise SystemExit(main())
