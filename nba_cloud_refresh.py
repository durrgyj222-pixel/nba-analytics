"""Cloud refresh for historical NBA analytics. No betting features or forecasts.
Uses existing validated parsers; fails closed before publishing on errors.
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import nba_phase1 as p1
import nba_phase2 as p2
import nba_phase2_repair as repair
import nba_phase3a as p3a
import nba_phase3b as p3b
import nba_phase4a as p4a

START = date(2026,10,1)


def run_main(module, args):
    original = sys.argv
    try:
        sys.argv = [module.__name__, *args]
        result = module.main()
        if result != 0:
            raise RuntimeError(f'{module.__name__} failed: {result}; dashboard not published')
    finally:
        sys.argv = original


def history_lookup(path):
    lookup = defaultdict(set)
    with path.open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            lookup[r['player_id']].add(r['team_id'])
    if not lookup: raise ValueError('Empty historical lookup')
    return lookup


def install_collector():
    events = {}
    original_scoreboard = p2.scoreboard
    def scoreboard(day, refresh=False):
        items, cached = original_scoreboard(day, refresh)
        for e in items:
            events[str(e['id'])] = e
        return items, cached
    def cache_game(game, refresh=False):
        gid = game['game_id']
        event = events[gid]
        path = p1.OUT/'games'/f'{gid}.json'
        if path.exists() and not refresh:
            obj = json.loads(path.read_text(encoding='utf-8'))
            if obj['game_id'] != gid: raise ValueError('Cache ID mismatch')
            rows = obj['rows']
            p2.validate_rows(rows,game)
            repair.check_totals(event,rows)
            return rows, True
        raw = p1.get('summary',event=gid)
        rows, excluded = repair.parse_repaired(raw,game)
        repair.check_totals(event,rows)
        if excluded:
            folder = p2.PHASE/'repair'; folder.mkdir(parents=True,exist_ok=True)
            repair.save_json(folder/f'{gid}_cloud_excluded.json',excluded)
        repair.save_json(path,dict(game_id=gid,captured_utc=datetime.now(timezone.utc).isoformat(),rows=rows))
        return rows, False
    p2.scoreboard = scoreboard
    p1.cache_game = cache_game


def validate_dashboard(end):
    page = (p4a.SITE/'index.html').read_text(encoding='utf-8')
    data = json.loads(page.split('type="application/json">',1)[1].split('</script>',1)[0])
    if data['end'] != str(end) or data['unsettled'] != 0 or not data['profiles'] or not data['metrics'] or not data['injuries']:
        raise ValueError('Dashboard coverage or injury validation failed')
    stamp = datetime.fromisoformat(data['injury_stamp'])
    age = datetime.now(timezone.utc)-stamp
    if not timedelta(0) <= age <= timedelta(hours=1): raise ValueError('Injury snapshot not fresh')
    if data['games'] < 354: raise ValueError('History unexpectedly smaller than the validated 354-game sample')
    print('CLOUD REFRESH PASS:', data['games'], 'games;', data['players'], 'players;', len(data['injuries']), 'reported injury entries; history through', end)


def self_test():
    for module in (p1,p2,repair,p3a,p3b,p4a): module.self_test()
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as td:
        f = Path(td)/'history.csv';f.write_text('player_id,team_id\n1,2\n1,3\n',encoding='utf-8')
        assert history_lookup(f)=={'1':{'2','3'}}
    print('CLOUD SELF-TEST PASS (offline component tests; live cloud access not tested).')


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--self-test',action='store_true');args=a.parse_args()
    if args.self_test: self_test();return
    end=datetime.now(ZoneInfo('America/New_York')).date()-timedelta(days=1)
    if not START<=end or (end-START).days>200:
        raise ValueError('Season date range outside supported window; review season configuration')
    install_collector()
    opts=['--start',str(START),'--end',str(end)]
    run_main(p2,opts)
    p3b.history=lambda: history_lookup(p2.PHASE/f'player_logs_{START}_to_{end}.csv')
    run_main(p3b,[])
    run_main(p4a,opts)
    validate_dashboard(end)

if __name__=='__main__': main()
