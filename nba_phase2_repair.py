"""Targeted repair of ESPN inactive placeholders. No betting features.
Keep beside nba_phase1.py and nba_phase2.py. Standard library only.
Excluded placeholder rows are preserved in raw snapshots and separate audit JSON.
"""
import argparse
import copy
import json
from datetime import date, datetime, timezone
import nba_phase1 as p1
import nba_phase2 as p2

TARGETS = {'2026-10-23':'401909095','2026-11-25':'401909324',
           '2026-11-29':'401910058','2026-11-30':'401910067',
           '2026-12-10':'401937117'}
MIN_KEYS = {'min','minutes'}
POINT_KEYS = {'pts','points'}
ZERO_KEYS = {'pts','points','reb','rebounds','ast','assists','to','tov','turnovers',
             'stl','steals','blk','blocks','oreb','offensiverebounds','dreb','defensiverebounds',
             'pf','fouls','plusminus','+/-'}
SHOT_KEYS = {'fg','3pt','ft','fieldgoalsmade-fieldgoalsattempted',
             'threepointfieldgoalsmade-threepointfieldgoalsattempted','freethrowsmade-freethrowsattempted'}


def placeholder(a, keys):
    # Only the exact audited pattern, not arbitrary missing values or injury flags.
    if not all(a.get(k) is False for k in ('active','starter','didNotPlay','ejected')):
        return False
    if str(a.get('reason') or '').strip().upper() not in ('', "COACH'S DECISION"):
        return False
    stats=a.get('stats') or []
    if len(stats)!=len(keys) or len(set(keys))!=len(keys): return False
    if len(MIN_KEYS.intersection(keys))!=1 or len(POINT_KEYS.intersection(keys))!=1: return False
    for k,v in zip(keys,stats):
        if k in MIN_KEYS:
            if str(v).strip()!='--': return False
        elif k in SHOT_KEYS:
            if str(v).strip()!='0-0': return False
        elif k in ZERO_KEYS:
            try:
                if float(v)!=0: return False
            except (ValueError,TypeError): return False
        else: return False
    return True


def parse_repaired(data, game):
    cleaned=copy.deepcopy(data); excluded=[]; seen=set()
    for group in cleaned['boxscore']['players']:
        tid=str(group['team']['id'])
        for table in group['statistics']:
            keys=[str(k).lower() for k in (table.get('keys') or table.get('labels') or [])]
            if not POINT_KEYS.intersection(keys): continue
            keep=[]
            for a in table.get('athletes',[]):
                pid=str(a['athlete']['id'])
                if pid in seen: raise ValueError('Duplicate player in raw box score: '+pid)
                seen.add(pid)
                if placeholder(a,keys):
                    excluded.append({'game_id':game['game_id'],'game_date':game['game_date'],
                                     'team_id':tid,'player_id':pid,'player':a['athlete'].get('displayName',''),
                                     'classification':'INACTIVE_PLACEHOLDER_UNVERIFIED_PARTICIPATION',
                                     'keys':keys,'raw_athlete':a})
                else: keep.append(a)
            table['athletes']=keep
    rows=p1.parse_box(cleaned,game)
    p2.validate_rows(rows,game)
    for tid in (game['home_id'],game['away_id']):
        if sum(r['team_id']==tid and not r['did_not_play'] and float(r['minutes'])>0 for r in rows)<5:
            raise ValueError('Fewer than five positive-minute players')
    return rows,excluded


def check_totals(event, rows):
    teams=event['competitions'][0]['competitors']
    for t in teams:
        tid=str(t['team']['id']); score=float(t['score'])
        total=sum(float(r['pts']) for r in rows if r['team_id']==tid and not r['did_not_play'])
        if total!=score: raise ValueError(f'Team score mismatch {tid}: box={total} scoreboard={score}')


def save_json(path,obj):
    tmp=path.with_suffix('.repair.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(path)


def run():
    out=p2.PHASE/'repair';out.mkdir(parents=True,exist_ok=True)
    p2.SCORES.mkdir(parents=True,exist_ok=True);(p1.OUT/'games').mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    resolved=0;errors=[];excluded_count=0
    for day,gid in TARGETS.items():
        try:
            dayobj=date.fromisoformat(day)
            events,_=p2.scoreboard(dayobj,refresh=True)
            matches=[e for e in events if str(e['id'])==gid]
            if len(matches)!=1: raise ValueError('Expected exactly one matching schedule event')
            event=matches[0];g=p1.event_info(event,dayobj)
            if p2.classify(event,g)!='regular_source_type_2': raise ValueError('Unexpected event type')
            if not g['completed'] or g['state']!='post': raise ValueError('Not final according to ESPN: '+g['state'])
            data=p2.retry(lambda:p1.get('summary',event=gid))
            raw=out/f'{gid}_{stamp}_raw.json';save_json(raw,data)
            rows,excluded=parse_repaired(data,g);check_totals(event,rows)
            side=out/f'{gid}_{stamp}_excluded.json';save_json(side,excluded)
            cache=p1.OUT/'games'/f'{gid}.json'
            if cache.exists():
                old=json.loads(cache.read_text(encoding='utf-8'))
                p2.validate_rows(old['rows'],g);check_totals(event,old['rows'])
                print(f'{day} {gid}: existing cache validated; unchanged',flush=True)
            else:
                save_json(cache,{'game_id':gid,'captured_utc':datetime.now(timezone.utc).isoformat(),
                    'rows':rows,'repair_policy':'inactive placeholders excluded, not classified DNP or injury',
                    'excluded_count':len(excluded),'raw_snapshot':str(raw),'excluded_audit':str(side)})
                print(f'{day} {gid}: PASS | {len(rows)} valid rows | {len(excluded)} placeholders excluded | scores reconciled',flush=True)
            for item in excluded: print('  Preserved separately: '+item['player'],flush=True)
            resolved+=1;excluded_count+=len(excluded)
        except Exception as exc:
            msg=f'{day} {gid}: REVIEW: {exc}';errors.append(msg);print(msg,flush=True)
    report='\n'.join(['NBA PHASE 2 REPAIR RESULTS',f'Resolved target games: {resolved}/{len(TARGETS)}',
        f'Observed inactive placeholders preserved separately: {excluded_count}',f'Unresolved: {len(errors)}',
        f'Audit folder: {out}','No missing stats imputed. No injury or explicit DNP inferred. Existing valid cache files unchanged.',
        'Run original phase2 again to rebuild the baseline from validated cache files.',*errors])
    (out/f'repair_{stamp}.txt').write_text(report,encoding='utf-8');print('\n'+report)
    return int(bool(errors))


def self_test():
    g=dict(game_id='fake',game_date='2026-10-01',tipoff_utc='2026-10-01T20:00Z',home_id='1',home_team='AAA',away_id='2',away_team='BBB')
    keys=['min','pts','fg','3pt','ft','reb','ast','to']
    bad=dict(athlete=dict(id='placeholder',displayName='Fictional'),active=False,starter=False,didNotPlay=False,ejected=False,reason="COACH'S DECISION",stats=['--','0','0-0','0-0','0-0','0','0','0'])
    groups=[]
    for tid in ('1','2'):
        athletes=[dict(athlete=dict(id=tid+str(i),displayName='Fictional'),stats=['30','12','5-10','1-3','1-2','4','3','2']) for i in range(5)]
        if tid=='1': athletes.append(bad)
        groups.append(dict(team=dict(id=tid),statistics=[dict(keys=keys,athletes=athletes)]))
    data={'boxscore':{'players':groups}}
    rows,excluded=parse_repaired(data,g)
    assert len(rows)==10 and len(excluded)==1 and len(groups[0]['statistics'][0]['athletes'])==6
    event={'competitions':[{'competitors':[{'team':{'id':t},'score':'60'} for t in ('1','2')]}]}
    check_totals(event,rows)
    for changes in (dict(active=True),dict(stats=['--','1','0-0','0-0','0-0','0','0','0']),dict(reason='INJURY'),dict(ejected=True)):
        assert not placeholder(dict(bad,**changes),keys)
    event['competitions'][0]['competitors'][0]['score']='61'
    try: check_totals(event,rows)
    except ValueError: pass
    else: raise AssertionError('Score mismatch not rejected')
    print('SELF-TEST PASS: exact placeholder pattern, preserved raw row, rejection of ambiguous records, team scoring reconciliation.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if a.self_test: self_test()
    else: raise SystemExit(run())
