"""Same-team scoring model. All training features are computed before each slate."""
from collections import defaultdict
from datetime import date
from statistics import mean
import numpy as np
import nba_phase8 as rotation
import nba_phase2 as p2
import nba_phase3a as p3

def rest(team,day):
    return min(5,(date.fromisoformat(day)-date.fromisoformat(team[-1][0])).days-1) if team else 1

def features(hist,team,opp,home,day):
    baseline=p2.features(hist)
    if not baseline or not team or hist[-1]['game_date']<team[-5:][0][0]:
        return None
    m=mean(float(r['minutes']) for r in hist)
    rate=baseline['season_points_per_minute']
    season=baseline['season_ppg']
    days=rest(team,day)
    other=rest(opp,day)
    # Shot attempts, FT trips and turnovers per 48 minutes proxy tempo.
    # Offensive rebounds are unavailable, so this is not possession pace.
    volume=[v for t in (team,opp) for _,_,v in t[-10:] if v is not None]
    tempo=mean(volume) if volume else 110
    defense=mean([s for _,s,_ in opp[-15:]]+[113]*5)
    x=[season,m,rate,home,days,other,int(days==0),int(other==0),
       tempo,defense,season*(tempo-110),season*(defense-113),
       min(10,(date.fromisoformat(day)-date.fromisoformat(hist[-1]['game_date'])).days)]
    for n in (3,10):
        recent=hist[-n:]
        minutes=mean(float(r['minutes']) for r in recent)
        points=mean(float(r['pts']) for r in recent)
        x.extend([points-season,minutes-m,(minutes-m)*rate])
    return x+rotation.role(hist)

def game_info(group):
    minutes=sum(float(r['minutes']) for r in group)
    scale=240/max(1,minutes)
    score=sum(float(r['pts']) for r in group)*scale
    try:
        volume=sum(float(r['fga'])+.44*float(r['fta'])+float(r['tov']) for r in group)*scale
    except (KeyError,TypeError,ValueError):
        volume=None
    return score,volume

def training(rows,target):
    teams=defaultdict(list); players=defaultdict(list); days=defaultdict(list)
    for r in rows:
        if r['game_date']>=str(target): raise ValueError('Future history')
        if p3.status(r)=='played': days[r['game_date']].append(r)
    samples=[]
    for day,group in sorted(days.items()):
        boxes=defaultdict(list)
        for r in group:
            tid=r['team_id']; hist=players[tid,r['player_id']]
            x=features(hist,teams[tid],teams[r['opponent_id']],int(r['home']),day)
            if x:
                f=p2.features(hist)
                samples.append((day,x,float(r['pts']),float(r['minutes']),
                    f['recent_ppg'],f['minutes_rate_prediction']))
            boxes[r['game_id'],tid].append(r)
        # Delay every update until all forecasts for this day have been built.
        stats={k:game_info(rs) for k,rs in boxes.items()}
        for (gid,t),rs in boxes.items():
            allowed,other=stats[gid,rs[0]['opponent_id']]
            volume=stats[gid,t][1]
            teams[t].append((day,allowed,(volume+other)/2 if volume and other else None))
            for r in rs: players[t,r['player_id']].append(r)
    return samples,teams,players

def fit(samples):
    x=np.array([s[1][:19] for s in samples],float)
    residual=np.array([s[2:4] for s in samples])-x[:,:2]
    center=x.mean(0); scale=x.std(0); scale[scale<1e-8]=1
    z=(x-center)/scale
    beta=np.linalg.solve(z.T@z+150*np.eye(z.shape[1]),z.T@residual)
    intercept=residual.mean(0)
    def predict(features):
        a=np.asarray(features,float)[:,:19]
        y=a[:,:2]+(a-center)/scale@beta+intercept
        if not np.isfinite(y).all(): raise ValueError('Invalid model output')
        return y.clip(0,[100,48])
    return predict

def evaluate(samples):
    dates=sorted(set(s[0] for s in samples))
    if len(dates)<22: return {'use_model':False,'reason':'Need 22 eligible dates'}
    cutoff=dates[-14]
    train=[s for s in samples if s[0]<cutoff]; test=[s for s in samples if s[0]>=cutoff]
    if min(len(train),len(test))<300: return {'use_model':False,'reason':'Need 300 training and validation rows each'}
    estimated=fit(train)([s[1] for s in test])
    actual=np.array([s[2] for s in test])
    forecasts=np.array([[s[1][0],s[4],s[5]] for s in test])
    errors=abs(np.column_stack((forecasts,estimated[:,0]))-actual[:,None])
    scores=errors.mean(0)
    return dict(start=cutoff,end=dates[-1],n=len(test),train=len(train),
        mae=dict(zip(('Season','Recent','Minutes × rate','Ridge'),scores.round(4).tolist())),
        use_model=bool(scores[3]+.02<min(scores[:3])))

def enrich(rows,games,target,preds,injuries):
    samples,teams,players=training(rows,target)
    report=evaluate(samples)
    rotation.validate(samples,report,fit)
    enhanced=rotation.fit(samples) if len(samples)>=300 else None
    predict=fit(samples) if len(samples)>=300 else None
    schedule={g['game_id']:g for g in games}
    unavailable=defaultdict(set)
    for i in injuries:
        if i['status'].lower() in ('out','suspension','suspended') and i['identity_check']=='SAME_TEAM_HISTORY_MATCH':
            unavailable[i['team_id']].add(i['player_id'])
    statuses={(a['team_id'],a['player_id'],a['game_id']):p3.status(a) for a in rows}
    for r in preds:
        t,p=r['team_id'],r['player_id']; g=schedule[r['game_id']]
        home=t==g['home_id']; opp=g['away_id' if home else 'home_id']
        hist=players[t,p]
        x=features(hist,teams[t],teams[opp],int(home),str(target))
        pts,mins=predict([x])[0] if predict else (x[0],x[1])
        new_points,new_minutes=enhanced([x])[0] if enhanced else (pts,mins)
        if report['rotation_minutes']: mins=new_minutes
        # Show a separate, conditional scenario. Pregame reports cannot be
        # reconstructed from final DNP flags, so never use them for validation.
        outs=unavailable[t]-{p}
        missing=sum(mean([float(a['minutes']) for a in players[t,q][-10:]])
                    for q in outs if players[t,q] and players[t,q][-1]['game_date']>=teams[t][-5:][0][0])
        # Only compare games with a recorded DNP to positive-minute games.
        # Missing box-score rows are unknown. Do not stack overlapping effects.
        scenario=None
        teammates=[(mean(float(a['minutes']) for a in players[t,q][-10:]),q)
                   for q in outs if players[t,q] and players[t,q][-1]['game_date']>=teams[t][-5:][0][0]]
        for minutes,q in sorted(teammates,reverse=True):
            if minutes<20: break
            on,off=([a for a in hist if statuses.get((t,q,a['game_id']))==status]
                    for status in ('played','dnp'))
            if len(off)>=3 and len(on)>=5:

                scenario=dict(teammate=players[t,q][-1]['player'],off=len(off),on=len(on),
                              **rotation.scenario(on,off))
                break
        final={'Rotation':new_points,'Season':x[0],'Ridge':pts}[report['method']]
        r.update(rotation_points=round(float(new_points),3),point_range=rotation.interval(final,report['widths']))
        r.update(absence_scenario=scenario,projected_points=round(float(final),3),ridge_points=round(float(pts),3) if predict else None,
                 projected_minutes=round(float(mins),2),rest_days=x[4],opponent_allowed=round(x[9],1),
                 unavailable=p in unavailable[t],missing_minutes=round(missing,1))
    return report
