"""Deterministic fixture for the production forecast, grade and HTML pipeline."""
from datetime import date,timedelta
import nba_phase7a as app
import nba_phase7b as model
import nba_phase6a as base
import nba_phase6b as view

def fixture():
    start=date(2019,10,1)
    target=start+timedelta(days=45)
    rows=[]
    for j in range(45):
        for t,o in [('1','2'),('2','1')]:
            home=int((j+int(t))%2)
            for k in range(12):
                rows.append(dict(game_id=str(j),game_date=str(start+timedelta(days=j)),team_id=t,
                    player_id=t+str(k),player='Test '+t+str(k),home=home,opponent_id=o,
                    tipoff_utc='20:00',did_not_play=0,pts=k+home*6,minutes=20,fga=8,fta=2,tov=1))
    g=dict(game_id='G',tipoff_utc=str(target)+'T22:00Z',home_id='1',away_id='2',
           home_team='AAA',away_team='BBB',state='pre',completed=False)
    injuries=[dict(team_id='1',player_id='10',status='Out',identity_check='SAME_TEAM_HISTORY_MATCH')]
    preds=base.make_rows(rows,[g],target,injuries)
    report=model.enrich(rows,[g],target,preds,injuries)
    assert report['use_model'] and report['n']==336 and report['train']==624
    assert not report['widths']
    expanded=model.training(rows,target)[0]*2
    tested=model.evaluate(expanded)
    import nba_phase8 as v8
    v8.validate(expanded,tested,model.fit)
    assert tested['calibration_n']==480 and 0<=tested['coverage']<=1
    assert preds[0]['unavailable'] and preds[1]['missing_minutes']==20
    assert preds[-1]['missing_minutes']==0
    conditional=[dict(r,did_not_play=1,pts='',minutes='') if r['player_id']=='10' and int(r['game_id'])<4 else r for r in rows]
    alternative=base.make_rows(conditional,[g],target,injuries)
    model.enrich(conditional,[g],target,alternative,injuries)
    scenario=alternative[1]['absence_scenario']
    assert scenario['off']==4 and scenario['on']==41 and scenario['teammate']=='Test 10'
    assert model.evaluate([])['use_model'] is False
    trials=model.training(rows,target)[0]
    assert not model.evaluate([(d,x,x[0],m,b,c) for d,x,y,m,b,c in trials])['use_model']
    rows[-1]['pts']=500
    assert model.training(rows,target)[0][-1][1]==trials[-1][1]
    try: model.training(rows,target-timedelta(days=1))
    except ValueError: pass
    else: raise AssertionError('Target day leaked')
    snap=dict(version='6a-v1',model=report,target=str(target),captured_utc=str(target)+'T10:00Z',
              history_end=str(target-timedelta(days=1)),injury_capture_utc=None,games=[g],forecasts=preds)
    view.validate_snapshot(snap,target)
    result=app.make_grade(snap,{('G','1','11'):dict(did_not_play=0,minutes=24,pts=9)})
    assert result['graded']==1 and len(result['metrics'])==7
    data=dict(injuries=injuries,metrics=[],profiles=[],built=snap['captured_utc'])
    return app.decorate(app.render_history(view.render(data,snap,'test'),[result],[]),snap)

if __name__=='__main__':
    import nba_phase8 as v8
    import numpy as np
    y=np.arange(400)%30
    widths=v8.bands(y,y+3)
    assert v8.interval(2,widths)==[0,5] and v8.interval(20,widths)==[17,23]
    assert 'Daily scoring forecasts' in fixture()
    print('Phase 7 model, validation, grading and dashboard tests passed')
