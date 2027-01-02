"""Durable prospective scoring research archive. No odds or wagering features.
Run after cloud refresh, in a checkout with a separate history branch checkout.
The first saved snapshot for each date is reused. Grading is conditional on playing.
"""
import argparse
import hashlib
import html
import json
import os
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo
import nba_phase1 as p1
import nba_phase2 as p2
import nba_phase2_repair as repair
import nba_phase3a as p3
import nba_phase4a as p4
import nba_phase6a as p6
import nba_phase6b as p6b
import nba_phase6c as p6c


from nba_phase7b import enrich

def open_games(schedule, stamp):
    return [g for g, _ in schedule.values()
            if g['state']=='pre' and not g['completed'] and p6.utc(g['tipoff_utc'])>stamp]


def any_open(target):
    schedule,_=p6.get_slate(target)
    return bool(open_games(schedule,p6.now()))


def check_schedule(snap, current):
    # Older snapshots covered the full schedule. New ones may omit closed games.
    included={g['game_id'] for g in snap['games']}
    skipped=set(snap.get('skipped_game_ids',[]))
    if included & skipped or set(current)!=included | skipped:
        raise ValueError('Slate changed')
    for g in snap['games']:
        if any(current[g['game_id']][k]!=g[k] for k in ('home_id','away_id','tipoff_utc')):
            raise ValueError('Schedule changed')


def capture(target):
    p6.OUT.mkdir(parents=True,exist_ok=True); path=p6.OUT/f'forecast_{target}.json'
    if path.exists(): raise ValueError('Snapshot already exists; keep original for honest tracking: '+str(path))
    rows,hashes,unsettled,ng,end=p6.load_history(target)
    schedule,skipped=p6.get_slate(target)
    start=p6.now(); games=open_games(schedule,start)
    p6.pregame(games,start)
    injuries,istamp,note=p4.load_injuries()
    preds=p6.make_rows(rows,games,target,injuries)
    if not preds: raise ValueError('No eligible historical candidate players')
    if set(r['game_id'] for r in preds)!=set(g['game_id'] for g in games): raise ValueError('At least one game has no historical candidates')
    model=enrich(rows,games,target,preds,injuries)
    print("PHASE 8 VALIDATION",json.dumps(model,ensure_ascii=True))
    # Training can cross a tipoff. Keep only games still open at capture.
    stamp=p6.now()
    games=[g for g in games if p6.utc(g['tipoff_utc'])>stamp]
    p6.pregame(games,stamp)
    included={g['game_id'] for g in games}
    preds=[r for r in preds if r['game_id'] in included]
    omitted=sorted(set(schedule)-included)
    if omitted: print('Skipped closed games:',omitted)
    if istamp and p6.utc(istamp)>stamp: raise ValueError('Future injury snapshot')
    payload=dict(model=model,version='6a-v1',target=str(target),captured_utc=stamp.isoformat(),history_end=str(end),history_games=ng,unsettled_history=unsettled,input_hashes=hashes,injury_capture_utc=istamp,excluded_event_types=skipped,skipped_game_ids=omitted,games=games,forecasts=preds)
    # Exclusive create: never overwrite an existing p6.pregame record.
    with path.open('x',encoding='utf-8') as f: json.dump(payload,f,ensure_ascii=False,indent=2,allow_nan=False)


def digest(raw): return hashlib.sha256(raw).hexdigest()


def write_once(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=raw: raise ValueError('Archive collision: '+str(path))
        return
    with path.open('xb') as f: f.write(raw)


def json_bytes(obj): return (json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')


def store(root,raw,manifest):
    target=date.fromisoformat(manifest['target'])
    snap=p6b.validate_snapshot(json.loads(raw),target)
    if digest(raw)!=manifest['sha256'] or snap['captured_utc']!=manifest['captured_utc']:
        raise ValueError('Manifest does not match snapshot')
    if target==p6c.SEED_DATE and digest(raw)!=p6c.SEED_HASH: raise ValueError('Original seed mismatch')
    folder=root/str(target)
    write_once(folder/'forecast.json',raw)
    write_once(folder/'manifest.json',json_bytes(manifest))
    return snap


def load(folder):
    raw=(folder/'forecast.json').read_bytes(); manifest=json.loads((folder/'manifest.json').read_bytes())
    target=date.fromisoformat(folder.parent.name if folder.name=="phase8" else folder.name)
    snap=p6b.validate_snapshot(json.loads(raw),target)
    if manifest['target']!=str(target) or manifest['sha256']!=digest(raw) or manifest['captured_utc']!=snap['captured_utc']:
        raise ValueError('Stored archive integrity failure: '+str(folder))
    if target==p6c.SEED_DATE and digest(raw)!=p6c.SEED_HASH: raise ValueError('Original seed mismatch')
    return raw,snap,manifest


def grade_snapshot(snap, fetch_slate=p6.get_slate, fetch_box=None):
    target=date.fromisoformat(snap['target']); schedule,_=fetch_slate(target)
    if fetch_box is None: fetch_box=lambda gid:p2.retry(lambda:p1.get('summary',event=gid))
    actuals={}
    for old in snap['games']:
        gid=old['game_id']
        if gid not in schedule: raise ValueError('Archived game missing: '+gid)
        g,event=schedule[gid]
        if any(g[k]!=old[k] for k in ('home_id','away_id','tipoff_utc')): raise ValueError('Changed game identity or tipoff: '+gid)
        if not g['completed'] or g['state']!='post': raise ValueError('Not final: '+gid)
        rows,_=repair.parse_repaired(fetch_box(gid),g); repair.check_totals(event,rows)
        for r in rows:
            key=gid,r['team_id'],r['player_id']
            if key in actuals: raise ValueError('Duplicate box score identity')
            actuals[key]=r
    return make_grade(snap,actuals)


def scores(rows):
    metrics=p2.metrics(rows)
    for key,label in [('projected_points','Published'),('ridge_points','Ridge'),('rotation_points','Rotation'),('season_mean_prediction','Season on published rows')]:
        errors=[r[key]-r['actual_points'] for r in rows if r.get('projected_points') is not None and r.get(key) is not None]
        if errors:
            n=len(errors)
            metrics.append(dict(model=label,n=n,mae=sum(map(abs,errors))/n,rmse=(sum(e*e for e in errors)/n)**.5))
    return metrics


def make_grade(snap,actuals):
    from collections import Counter
    counts=Counter(); matched=[]
    for r in snap['forecasts']:
        key=r['game_id'],r['team_id'],r['player_id']; a=actuals.get(key)
        status=p3.status(a)
        counts[status]+=1
        if status=='played': matched.append(dict(r,actual_points=float(a['pts'])))
    return dict(target=snap['target'],graded_utc=p6.now().isoformat(),games=len(snap['games']),candidates=len(snap['forecasts']),graded=len(matched),participation_counts=dict(counts),metrics=scores(matched),rows=matched)


def render_history(page,results,pending):
    def esc(s): return html.escape(str(s))
    matched=[r for result in results for r in result['rows']]
    labels=dict(zip(p6.MODELS,('Season average','Recent average','Minutes × rate')))
    def table(metrics):
        if not metrics: return '<p class="muted">No graded player-games yet.</p>'
        return '<div class="panel scroll"><table><thead><tr><th>Method</th><th>MAE</th><th>RMSE</th><th>N</th></tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in (labels.get(m['model'],m['model']),f"{m['mae']:.4f}",f"{m['rmse']:.4f}",m['n']))+'</tr>' for m in metrics)+'</tbody></table></div>'
    block='<div class="panel"><h2>Forward accuracy — archived forecasts</h2><p class="muted">'+esc(len(results))+' settled slates · '+esc(len(matched))+' graded player-games · '+esc(len(pending))+' ungraded archived slates</p><p>Conditional on playing positive minutes. Missing or DNP records are not zero points. Original forecast files are preserved; box scores may later be revised.</p>'+table(scores(matched))
    ranged=[r for r in matched if r.get('point_range')]
    if ranged:
        hits=sum(r['point_range'][0]<=r['actual_points']<=r['point_range'][1] for r in ranged)
        block+=f'<p>80% range coverage · {hits}/{len(ranged)} scores inside the range ({100*hits/len(ranged):.1f}%)</p>'
    else: block+='<p>Forward range coverage will appear after the first Phase 8 slate settles.</p>'
    for result in sorted(results,key=lambda r:r['target'],reverse=True):
        block+='<details><summary>'+esc(result['target'])+' · '+esc(result['graded'])+'/'+esc(result['candidates'])+' graded</summary>'+table(result['metrics'])+'</details>'
    if pending: block+='<p class="muted">Ungraded: '+esc(', '.join(sorted(pending)))+'</p>'
    block+='</div>'
    marker='<section id="accuracy" hidden>'
    if page.count(marker)!=1: raise ValueError('Accuracy section missing')
    return page.replace(marker,marker+block,1)


def decorate(page,snap):
    if 'method' not in snap.get('model',{}): return page
    for old,file in [(p6b.SECTION,'phase8_board.html'),(p6b.JS,'phase8_board.js')]:
        if page.count(old)!=1: raise ValueError('Forecast template changed')
        page=page.replace(old,Path(__file__).with_name(file).read_text(encoding='utf-8'),1)
    def asset(file): return Path(__file__).with_name(file).read_text(encoding='utf-8')
    tab='<button data-tab="lines" aria-selected="false">Line study</button>'
    page=page.replace('</nav>',tab+'</nav>',1).replace('<footer id="footer">',asset('phase9.html')+'<footer id="footer">',1)
    scripts=asset('phase9_stats.js')+'\n'+asset('phase10_ui.js')+'\n'+asset('phase9_ui.js')
    page=page.replace('</script></body></html>',scripts+'\n</script></body></html>',1)
    return page.replace('Research dashboard / v0.3','Research dashboard / v0.6')


def line_results(snap,result):
    def key(r): return '/'.join(str(r[k]) for k in ('game_id','team_id','player_id'))
    outcomes={key(r):None for r in snap['forecasts']}
    for r in result['rows']:
        if key(r) not in outcomes: raise ValueError('Unexpected graded player')
        outcomes[key(r)]=r['actual_points']
    return outcomes


def display_date(root,today,requested,eligible):
    # A validated pregame snapshot remains viewable for its whole Eastern date.
    def available(day):
        return (root/str(day)/'forecast.json').is_file() or eligible(day)
    return p6c.select_target(today,requested,available)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--self-test',action='store_true');ap.add_argument('--history',type=Path);ap.add_argument('--date',type=date.fromisoformat);a=ap.parse_args()
    if a.self_test: self_test();return
    if a.history is None: ap.error('--history required')
    root=a.history;root.mkdir(parents=True,exist_ok=True)
    today=datetime.now(ZoneInfo('America/New_York')).date()
    # Always import original seed, including if the first history run is on a later day.
    seed=p6c.ROOT/f'forecast_{p6c.SEED_DATE}.json'
    if not (root/str(p6c.SEED_DATE)).exists():
        raw,snap,sha=p6c.checked_seed(seed,p6c.SEED_DATE)
        store(root,raw,dict(target=str(p6c.SEED_DATE),sha256=sha,captured_utc=snap['captured_utc'],origin='original local capture (timestamp not independently attested)'))
    target=display_date(root,today,a.date,any_open)
    folder=root/str(target)
    # Keep the original Phase 7 capture intact on migration day.
    legacy=folder.exists() and 'method' not in load(folder)[1].get('model',{})
    if legacy: folder=folder/'phase8'
    reused=folder.exists()
    if reused:
        raw,snap,manifest=load(folder)
        print('Reusing first archived snapshot:',target,manifest['sha256'])
    else:
        capture(target)
        raw=(p6.OUT/f'forecast_{target}.json').read_bytes();snap=p6b.validate_snapshot(json.loads(raw),target)
        manifest=dict(target=str(target),sha256=digest(raw),captured_utc=snap['captured_utc'],origin='cloud capture',run_id=os.getenv('GITHUB_RUN_ID'),run_attempt=os.getenv('GITHUB_RUN_ATTEMPT'),source_commit=os.getenv('GITHUB_SHA'))
        if legacy:
            write_once(folder/'forecast.json',raw)
            write_once(folder/'manifest.json',json_bytes(manifest))
        else: store(root,raw,manifest)
    # Check identity. Games closing after capture stay visible but cannot get lines.
    schedule,_=p6.get_slate(target);current={gid:g for gid,(g,e) in schedule.items()}
    check_schedule(snap,current)
    results=[];pending=[];line_scores={}
    for folder in sorted(root.iterdir()):
        if not folder.is_dir(): continue
        dt=date.fromisoformat(folder.name)
        if (folder/'phase8').is_dir(): folder=folder/'phase8'
        raw2,ss,mm=load(folder);gp=folder/'grade.json'
        if gp.exists():
            result=json.loads(gp.read_bytes())
            if result['target']!=str(dt) or result['forecast_sha256']!=mm['sha256'] or result['candidates']!=len(ss['forecasts']) or result['games']!=len(ss['games']): raise ValueError('Grade identity mismatch')
            line_scores.update(line_results(ss,result))
            results.append(result);continue
        if dt>=today: pending.append(str(dt));continue
        try: result=grade_snapshot(ss)
        except Exception as exc:
            print('GRADE REVIEW:',dt,exc);pending.append(str(dt));continue
        result['forecast_sha256']=mm['sha256'];write_once(gp,json_bytes(result));results.append(result)
        line_scores.update(line_results(ss,result))
        print('GRADED:',dt,result['graded'],'/',result['candidates'])
    path=p4.SITE/'index.html'; data=p6b.read_dashboard(path)
    data['closed_games']=[gid for gid,g in current.items()
        if g['completed'] or g['state']!='pre' or p6.utc(g['tipoff_utc'])<=p6.now()]
    data['line_scores']=line_scores
    page=p6b.render(data,snap,manifest['sha256']).replace('Research dashboard / v0.2 preview','Research dashboard / v0.3')
    page=decorate(render_history(page,results,pending),snap);tmp=path.with_suffix('.tmp');tmp.write_text(page,encoding='utf-8');tmp.replace(path)
    p6c.ARCHIVE.mkdir(exist_ok=True);write_once(p6c.ARCHIVE/f'forecast_{target}.json',raw);write_once(p6c.ARCHIVE/'manifest.json',json_bytes(manifest))
    print('NBA PHASE 8 PASS: target',target,'| settled slates',len(results),'| graded player-games',sum(r['graded'] for r in results),'| ungraded dates',pending)
    print('First saved snapshot per date; archive persists only when workflow commits history branch. Absences shown as context only. Rosters unverified.')


def self_test():
    p6c.self_test()
    with TemporaryDirectory() as temp:
        root=Path(temp); day=date(2026,12,26); tomorrow=date(2026,12,27)
        assert display_date(root,day,None,lambda d:d==tomorrow)==tomorrow
        (root/str(day)).mkdir()
        (root/str(day)/'forecast.json').touch()
        assert display_date(root,day,None,lambda d:d==tomorrow)==day
        assert display_date(root,day,tomorrow,lambda d:d==tomorrow)==tomorrow
    target=date(2020,12,12);g=dict(game_id='g',tipoff_utc='2020-12-12T22:00:00Z',home_id='1',away_id='2',home_team='A',away_team='B',state='pre',completed=False)
    r=dict(game_id='g',game_date=str(target),tipoff_utc=g['tipoff_utc'],player_id='p',player='Fictional',team_id='1',team='A',history_games=5,last_played='2020-12-10',recent_minutes=25,reported_status='NO_MATCHING_REPORT',**{k:12.5 for k in p6.MODELS})
    snap=dict(version='6a-v1',target=str(target),captured_utc='2020-12-11T07:00:00Z',history_end='2020-12-10',injury_capture_utc=None,games=[g],forecasts=[r])
    raw=json_bytes(snap);m=dict(target=str(target),captured_utc=snap['captured_utc'],sha256=digest(raw))
    with TemporaryDirectory() as td:
        root=Path(td);store(root,raw,m);store(root,raw,m);assert load(root/str(target))[0]==raw
        try:write_once(root/str(target)/'forecast.json',b'changed')
        except ValueError:pass
        else:raise AssertionError('Archive overwrite accepted')
    result=make_grade(snap,{('g','1','p'):dict(did_not_play=0,minutes=20,pts=15)})
    assert result['graded']==1 and result['metrics'][0]['mae']==2.5
    assert make_grade(snap,{})['graded']==0
    assert make_grade(snap,{('g','1','p'):dict(did_not_play=1,minutes='',pts='')})['graded']==0
    def not_final(t):return {'g':(g,{})},{}
    try:grade_snapshot(snap,not_final,lambda gid:None)
    except ValueError:pass
    else:raise AssertionError('Unsettled game accepted')
    page=render_history(p6b.render({},snap,digest(raw)),[result],['2020-12-13']);assert 'Forward accuracy' in page and '2.5000' in page
    print('PHASE 7A SELF-TEST PASS: immutable archive, hash verification, missing/DNP separation, nonfinal rejection, forward accuracy display.')

if __name__=='__main__':main()
