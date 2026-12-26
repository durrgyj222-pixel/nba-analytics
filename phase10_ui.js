(()=>{
 const auto=d.automatic;
 if(!auto)return;
 const S=lineStudy,all=auto.records.map(r=>S.grade(r,d.line_scores)),high=all.filter(r=>r.tier==='High');
 const pct=v=>v==null?'—':(v*100).toFixed(1)+'%';
 const a=S.summary(high);
 $('autoState').textContent=auto.note+' '+auto.covered+' of '+auto.games+' games on '+d.forecast_snapshot.target+' · '+all.length+' observations across all dates.';
 $('autoStats').replaceChildren(metric('High win rate',pct(a.rate)),metric('Wins – losses',a.w+' – '+a.l),metric('Priced return',pct(a.roi)),metric('High pending',a.pending));
 const dates=new Set(high.filter(r=>r.net!=null).map(r=>r.date));
 $('autoEvidence').textContent=a.n?'High group · '+a.n+' decisions in '+a.games+' games on '+dates.size+' dates. Approximate 95% Wilson interval: '+pct(a.lo)+' to '+pct(a.hi)+'. '+(a.lo>.53?'Above 53% under the independence assumption.':a.hi<.53?'Below 53% under the independence assumption.':'53% is within that interval.'):'No high-confidence decisions have settled. The 53% target is untested.';
 for(const [k,rows] of [['High',high],['High · over',high.filter(x=>x.side===1)],['High · under',high.filter(x=>x.side===-1)],['Medium',all.filter(x=>x.tier==='Medium')],['Low',all.filter(x=>x.tier==='Low')],['All',all],['Season on high',high.map(r=>S.grade({...r,over:null,under:null},d.line_scores,true))]]){
   const v=S.summary(rows);
   row($('autoGroups'),[k,v.w+'–'+v.l,pct(v.rate),pct(v.roi),v.pending,v.push,v.excluded+v.ties]);
 }
 for(const r of all.slice().sort((a,b)=>b.saved.localeCompare(a.saved)||a.player.localeCompare(b.player)).slice(0,300)){
   row($('autoLedger'),[r.date+' · '+r.player,r.tier,r.projection.toFixed(2),r.line,r.side>0?'Over':r.side<0?'Under':'—',r.price??'—',r.actual??'—',r.outcome,new Date(r.saved).toLocaleString('en-US',{timeZone:'America/New_York'})]);
 }
})();
