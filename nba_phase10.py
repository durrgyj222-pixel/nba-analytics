"""Optional daily research sample. Never store the API key or provider response."""
from collections import defaultdict
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
import json,os,re,unicodedata
from nba_phase6a import utc
import nba_market

BOOK='draftkings'
TEAM_NAMES="""ATL Atlanta Hawks
BOS Boston Celtics
BKN Brooklyn Nets
CHA Charlotte Hornets
CHI Chicago Bulls
CLE Cleveland Cavaliers
DAL Dallas Mavericks
DEN Denver Nuggets
DET Detroit Pistons
GS Golden State Warriors
HOU Houston Rockets
IND Indiana Pacers
LAC Los Angeles Clippers
LAL Los Angeles Lakers
MEM Memphis Grizzlies
MIA Miami Heat
MIL Milwaukee Bucks
MIN Minnesota Timberwolves
NO New Orleans Pelicans
NY New York Knicks
OKC Oklahoma City Thunder
ORL Orlando Magic
PHI Philadelphia 76ers
PHX Phoenix Suns
POR Portland Trail Blazers
SAC Sacramento Kings
SA San Antonio Spurs
TOR Toronto Raptors
UTAH Utah Jazz
WSH Washington Wizards"""
TEAMS={name:abbr for abbr,name in (s.split(' ',1) for s in TEAM_NAMES.splitlines())}
TEAMS.update({'LA Clippers':'LAC','LA Lakers':'LAL'})

def normalized(name):
    return re.sub('[^a-z0-9]','',unicodedata.normalize('NFKD',name).casefold())

def matches(event,game):
    return (TEAMS.get(event.get('home_team'))==game['home_team'] and
            TEAMS.get(event.get('away_team'))==game['away_team'] and
            abs(utc(event['commence_time'])-utc(game['tipoff_utc']))<=timedelta(minutes=15))

def classify_points(p, line, widths):
    width = widths[sum(p >= k for k in (8, 15, 22))]
    if width <= 0:
        return None
    gap = p - line
    ratio = abs(gap) / width
    tier = 'Tie' if not gap else 'High' if ratio >= .5 else 'Medium' if ratio >= .25 else 'Low'
    return (gap > 0) - (gap < 0), tier


def minutes_blend(row, line, widths, prices):
    # Prospective paper comparison only. Never overwrite the locked primary pick.
    rate = row.get('minutes_rate_prediction')
    if type(rate) not in (int, float) or not 0 <= rate <= 100:
        return None
    projection = round((row['projected_points'] + rate) / 2, 3)
    result = classify_points(projection, line, widths)
    if result is None:
        return None
    side, tier = result
    return dict(method='minutes_blend_v1', projection=projection, side=side, tier=tier,
                over=prices['Over'] if side > 0 else None,
                under=prices['Under'] if side < 0 else None)


def extract(event,game,snap,now,market_model=None):
    if not matches(event,game) or not utc(snap['captured_utc'])<=now<min(utc(game['tipoff_utc']),utc(event['commence_time'])):
        return []
    players=defaultdict(list)
    for r in snap['forecasts']:
        if r['game_id']==game['game_id']: players[normalized(r['player'])].append(r)
    markets=[m for b in event['bookmakers'] if b['key']==BOOK for m in b['markets'] if m['key']=='player_points']
    if len(markets)!=1:return []
    market=markets[0];updated=utc(market['last_update'])
    if not now-timedelta(minutes=60)<=updated<=now:return []
    grouped=defaultdict(list)
    for o in market['outcomes']:
        grouped[normalized(o['description'])].append(o)
    result=[]
    for name,pair in grouped.items():
        if not name or len(players[name])!=1 or len(pair)!=2:continue
        r=players[name][0]
        if r['unavailable'] or {o['name'] for o in pair}!={'Over','Under'}:continue
        line=pair[0]['point']
        if type(line) not in (int,float) or not 0<line<=100 or line*2%1 or line!=pair[1]['point']:continue
        prices={o['name']:o['price'] for o in pair}
        if not all(type(v) in (int,float) and 100<=abs(v)<=10000 for v in prices.values()):continue
        p=r['projected_points']
        widths=snap['model']['widths']
        primary=classify_points(p,line,widths)
        if primary is None:continue
        side,tier=primary
        price=prices['Over' if side>0 else 'Under'] if side else None
        result.append(dict(id='/'.join([r['game_id'],r['team_id'],r['player_id']]),game=r['game_id'],
            player=r['player'],date=snap['target'],projection=p,season=r['season_ppg'],line=line,side=side,
            over=price if side>0 else None,under=price if side<0 else None,tier=tier,
            saved=now.isoformat(),updated=updated.isoformat(),method=snap['model']['method']))
        shadow=minutes_blend(r,line,widths,prices)
        if shadow is not None:
            result[-1]['shadow']=shadow
        if market_model is not None:
            result[-1]['market']=nba_market.predict(market_model,result[-1],prices)
    return result

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def clean_key(value):
    # Accept a copied assignment or quoted token, never a user-supplied endpoint.
    value=value.strip().strip(chr(65279)+chr(8203)).strip()
    value=re.sub(r'(?i)^(?:odds_api_key|api[_ ]?key)\s*[:=]\s*','',value)
    return value.strip().strip(chr(34)+chr(39)+chr(96)).strip()

def provider_category(exc):
    # Never print raw HTTP errors, response messages, URLs, or secret values.
    try:
        code=json.loads(exc.read(16384)).get('error_code')
    except (ValueError,AttributeError,OSError):
        return 'UNKNOWN'
    allowed=('MISSING_KEY','INVALID_KEY','DEACTIVATED_KEY','OUT_OF_USAGE_CREDITS',
             'EXCEEDED_FREQ_LIMIT','INVALID_MARKET','INVALID_BOOKMAKERS','INVALID_REGION')
    return code if code in allowed else 'UNKNOWN'

def request(key,suffix=''):
    params={'apiKey':key}
    if suffix:params.update(bookmakers=BOOK,markets='player_points',oddsFormat='american')
    url='https://api.the-odds-api.com/v4/sports/basketball_nba/events'+suffix+'?'+urlencode(params)
    with build_opener(NoRedirect).open(url,timeout=8) as response:
        return json.load(response),int(response.headers.get('x-requests-remaining','0'))

def collect(snap,sha,archive,key,fetch=request,clock=lambda:datetime.now(timezone.utc),refresh=False,scores=None):
    archive=Path(archive)
    records=[];locked=set()
    for p in sorted(archive.glob('*/*.json')):
        saved=json.loads(p.read_text())
        if saved['date']==snap['target']:
            if saved['hash']!=sha:raise ValueError('Mismatched forecast version')
            locked.add(saved['game'])
        records.extend(saved['rows'])
    model=nba_market.fit(records,scores or {},snap["target"])
    pending=[g for g in snap['games'] if (refresh or g['game_id'] not in locked) and g['game_id'] not in snap.get('closed_games',[]) and clock()<utc(g['tipoff_utc'])]
    def status(note):
        first={};latest={}
        for r in sorted(records,key=lambda x:x['saved']):
            first.setdefault(r['id'],r)
            if r['date']==snap['target']:latest[r['id']]=r
        return dict(records=list(first.values()),latest=list(latest.values()),note=note,covered=len(locked),games=len(snap['games']),book=BOOK)
    if not pending:return status('All games sampled.' if len(locked)==len(snap['games']) else 'Showing saved lines. No open games remain to sample.')
    key=clean_key(key)
    if not key and locked:return status('Showing archived pregame lines. Missing markets are skipped.')
    if not key:return status('Waiting for a data key. Automatic collection is inactive.')
    if not snap['model'].get('widths'):return status('Waiting for calibration.')
    try:
        events,quota=fetch(key)
        for g in pending:
            if quota<=0:return status('Provider quota exhausted or unavailable.')
            matches_today=[e for e in events if matches(e,g)]
            if len(matches_today)!=1:continue
            event=matches_today[0];eid=event['id'];gid=g['game_id']
            if not re.fullmatch('[A-Za-z0-9_-]+',eid) or not gid.isdigit():continue
            if clock()>=min(utc(g['tipoff_utc']),utc(event['commence_time'])):continue
            payload,quota=fetch(key,'/'+eid+'/odds')
            if payload.get('id')!=eid:continue
            rows=extract(payload,g,snap,clock(),model)
            if not rows:continue
            saved=dict(date=snap['target'],game=gid,book=BOOK,hash=sha,rows=rows)
            folder=archive/snap['target'];folder.mkdir(exist_ok=True,parents=True)
            name=gid if gid not in locked else gid+'-'+str(int(utc(rows[0]['saved']).timestamp()*1000000))
            path=folder/(name+'.json')
            with path.open('x') as f:json.dump(saved,f,allow_nan=False)
            locked.add(gid);records.extend(rows)
    except HTTPError as exc:
        print('::warning::Line provider status',exc.code,provider_category(exc))
        return status('Provider HTTP '+str(exc.code)+'. No missing prices were inferred.')
    except (OSError,ValueError,TypeError,KeyError,IndexError):
        return status('Incomplete feed. Only verified matches are included.')
    return status('First matched line per player is locked for grading. Missing markets are skipped.')

if __name__=='__main__':
    import nba_phase6b as view
    path=Path('nba_site/index.html')
    data=view.read_dashboard(path)
    # Closed games stay visible with their original lines, but cannot get new lines.
    snapshot=dict(data['forecast_snapshot'],closed_games=data.get('closed_games',[]))
    sample=collect(snapshot,data['forecast_sha256'],'nba_history_store/history_lines',
                   os.environ.get('ODDS_API_KEY','').strip(),scores=data['line_scores'],refresh=os.getenv('REFRESH_OPEN')=='yes')
    print('Line study:',sample['note'],'Games:',sample['covered'],'of',sample['games'])
    page=path.read_text()
    marker='id="payload" type="application/json">'
    before,after=page.split(marker,1)
    data['automatic']=sample
    payload=json.dumps(data,ensure_ascii=True,allow_nan=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    path.write_text(before+marker+payload+'</script>'+after.split('</script>',1)[1])
