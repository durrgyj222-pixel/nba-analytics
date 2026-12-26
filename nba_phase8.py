"""Rotation features, out-of-time point ranges and workload scenarios."""
import numpy as np
from statistics import mean
from math import ceil

def role(hist):
    last=hist[-10:]
    m=np.array([float(r['minutes']) for r in last])
    pts=np.array([float(r['pts']) for r in last])
    starter=np.array([int(str(r.get('starter')).lower() in ('true','1')) for r in last])
    attempts=np.array([float(r.get('fga') or 0)+.44*float(r.get('fta') or 0) for r in last])
    rate=sum(pts)/max(1,sum(m))
    w=.75**np.arange(len(m)-1,-1,-1)
    ew=float(np.average(m,weights=w))
    return [float(v) for v in (m[-1],np.median(m),m.std(),ew,starter[-1],starter.mean(),
        starter[-3:].mean()-starter.mean(),min(40,len(hist)),attempts.mean(),
        attempts[-3:].mean()-attempts.mean(),(ew-m.mean())*rate,
        starter[-1]*m.mean(),starter[-1]*pts.mean(),np.mean(m<12),pts.std(),
        np.median(pts),np.mean(m>=30),min(1,rate)*ew)]

def fit(samples):
    x=np.array([s[1] for s in samples],float)
    y=np.array([s[2:4] for s in samples])-x[:,:2]
    center=x.mean(0); scale=x.std(0); scale[scale<1e-8]=1
    z=np.column_stack((np.ones(len(x)),(x-center)/scale))
    penalty=np.eye(z.shape[1])*125
    penalty[0,0]=0
    coefs=[]
    for col,delta in enumerate((5,6)):
        weights=np.ones(len(z))
        for _ in range(5):
            weighted=z.T*weights
            b=np.linalg.solve(weighted@z+penalty,weighted@y[:,col])
            weights=delta/np.maximum(delta,np.abs(y[:,col]-z@b))
        coefs.append(b)
    def predict(values):
        a=np.asarray(values,float)
        pred=a[:,:2]+np.column_stack((np.ones(len(a)),(a-center)/scale))@np.array(coefs).T
        if not np.isfinite(pred).all(): raise ValueError('Invalid rotation estimate')
        return pred.clip(0,[100,48])
    return predict

def bands(estimated,actual):
    errors=np.abs(estimated-actual)
    result=[]
    for j in range(4):
        subset=errors[np.digitize(estimated,[8,15,22])==j]
        if len(subset)<60: subset=errors
        result.append(float(np.sort(subset)[min(len(subset),ceil(.8*(len(subset)+1)))-1]))
    return result

def interval(value,widths):
    if not widths: return None
    w=widths[int(np.digitize(value,[8,15,22]))]
    return [max(0,ceil(value-w)),int(np.floor(value+w))]

def validate(samples,report,old_fit):
    report.update(method='Ridge' if report['use_model'] else 'Season',rotation_minutes=False,widths=[])
    if 'start' not in report: return
    dates=sorted({s[0] for s in samples})
    if len(dates)<33: return
    train=[s for s in samples if s[0]<report['start']]
    test=[s for s in samples if s[0]>=report['start']]
    cal=[s for s in train if s[0]>=dates[-24]]
    early=[s for s in train if s[0]<dates[-24]]
    if min(len(early),len(cal))<300:return
    def estimates(train,test):
        xs=[s[1] for s in test]
        return dict(Season=np.array([x[:2] for x in xs]),Ridge=old_fit(train)(xs),Rotation=fit(train)(xs))
    val=estimates(train,test)
    actual=np.array([s[2:4] for s in test])
    errors={k:abs(v-actual).mean(0) for k,v in val.items()}
    baseline=min(report['mae'].values())
    report['mae']['Rotation']=round(float(errors['Rotation'][0]),4)
    if errors['Rotation'][0]+.02<baseline: report.update(method='Rotation',use_model=True)
    report['minutes_mae']={k:round(float(v[1]),4) for k,v in errors.items()}
    report['rotation_minutes']=bool(errors['Rotation'][1]<errors['Ridge'][1])
    name=report['method']
    earlier=estimates(early,cal)[name][:,0]
    widths=bands(earlier,np.array([s[2] for s in cal]))
    points=val[name][:,0]
    hits=[int(lo<=y<=hi) for (lo,hi),y in zip([interval(v,widths) for v in points],actual[:,0])]
    report.update(coverage=round(mean(hits),4),calibration_n=len(cal),
                  widths=bands(points,actual[:,0]),calibration_start=cal[0][0])

def scenario(on,off):
    # Separate the opportunity from increased minutes and shot volume per minute.
    def workload(group):
        minutes=sum(float(r['minutes']) for r in group)
        shots=sum(float(r.get('fga') or 0)+.44*float(r.get('fta') or 0) for r in group)
        return minutes/len(group),shots/max(1,minutes),shots
    m0,u0,s0=workload(on); m1,u1,s1=workload(off)
    w=len(off)/(len(off)+10)
    efficiency=sum(float(r['pts']) for r in on+off)/max(1,s0+s1)
    return dict(minute_shift=round((m1-m0)*w,2),attempt_shift=round((m1*u1-m0*u0)*w,2),
                shift=round((m1*u1-m0*u0)*w*efficiency,2))
