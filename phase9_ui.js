(()=>{
 const fs=d.forecast_snapshot,S=lineStudy,storeKey='nba.analytics.lines.v1',scores=d.line_scores||{};
 const pct=p=>p==null?'—':(100*p).toFixed(1)+'%';
 const roster=fs.forecasts.filter(r=>!r.unavailable).sort((a,b)=>a.player.localeCompare(b.player));
 const message=text=>$('receipt').textContent=text;
 const read=()=>{const log=JSON.parse(localStorage.getItem(storeKey)||'[]');if(!Array.isArray(log))throw Error('Saved log is unreadable.');return log};
 $('lineDate').textContent=fs.target+' · Enter an observed line before the scheduled tipoff. Results update when the dashboard publishes final scores.';
 const blank=el('option','Select a player');blank.value='';add($('linePlayer'),blank);
 for(const r of roster){
   const o=el('option',r.player+' · '+r.team+' vs '+r.opponent);o.value=S.key(r);
   o.disabled=(d.closed_games||[]).includes(r.game_id)||Date.parse(r.tipoff_utc)<=Date.now();add($('linePlayer'),o);
 }
 function renderLog(){
   const log=read(),rows=log.map(r=>S.grade(r,scores)),high=rows.filter(r=>r.tier==='High'),a=S.summary(high);
   $('highstats').replaceChildren(metric('Win rate',pct(a.rate)),metric('Wins – losses',a.w+' – '+a.l),
     metric('Priced return',pct(a.roi)),metric('Pending',a.pending));
   $('evidence').textContent=a.n?'Approximate 95% interval: '+pct(a.lo)+' to '+pct(a.hi)+' across '+a.games+' games. '+
    (a.lo>.53?'The interval is above 53%. Check game dependence and sample selection.':a.hi<.53?'The interval is below 53%.':'The data do not yet distinguish this rate from 53%.')+
    ' Return covers '+a.priced+' priced decisions.':'No settled high-confidence decisions yet. The 53% benchmark is untested.';
   $('buckets').replaceChildren();
   for(const [name,subset] of [['High',high],['Medium',rows.filter(r=>r.tier==='Medium')],['Low',rows.filter(r=>r.tier==='Low')],['All',rows],['Season on high',high.map(r=>S.grade(r,scores,true))]]){
     const s=S.summary(subset);
     row($('buckets'),[name,s.w+'–'+s.l,pct(s.rate),s.push,s.pending,s.excluded+s.ties,s.priced,pct(s.roi)]);
   }
   $('ledger').replaceChildren();
   for(const r of rows.reverse()){
     if($('logFilter').value!=='All'&&r.tier!==$('logFilter').value)continue;
     row($('ledger'),[r.date+' · '+r.player,r.tier,r.projection.toFixed(2),r.line,r.side>0?'Over':r.side<0?'Under':'—',r.price??'—',r.actual??'—',r.outcome,r.source]);
   }
   $('backup').disabled=!log.length;
 }
 function save(inputs){
   const log=read(),keys=new Set(log.map(r=>r.id)),now=Date.now();
   if(!inputs.length)throw Error('Enter at least one row.');
   for(const [r,line,over,under] of inputs){
     if(!r)throw Error('Select a matching player.');
     if((d.closed_games||[]).includes(r.game_id))throw Error('Game closed for new lines.');
     if(keys.has(S.key(r)))throw Error(r.player+' already has a line for this game.');
     const item=S.record(r,line,over,under,$('sourceName').value,fs,d.forecast_sha256,now);
     keys.add(item.id);log.push(item);
   }
   localStorage.setItem(storeKey,JSON.stringify(log));
   renderLog();message('Saved '+inputs.length+' pregame '+(inputs.length===1?'line.':'lines.'));
 }
 $('lineForm').onsubmit=e=>{
   e.preventDefault();
   try{
     save([[roster.find(r=>S.key(r)===$('linePlayer').value),$('lineValue').value,$('overPrice').value,$('underPrice').value]]);
     for(const id of ['linePlayer','lineValue','overPrice','underPrice'])$(id).value='';
   }catch(err){message(err.message)}
 };
 $('batch').onclick=()=>{
   try{
     const inputs=$('bulk').value.split(/\r?\n/).filter(s=>s.trim()).map((line,i)=>{
       const fields=line.split(line.includes('\t')?'\t':',').map(x=>x.trim());
       const matched=roster.filter(r=>r.player.toLowerCase()===fields[0].toLowerCase());
       if(![2,4].includes(fields.length)||matched.length!==1)throw Error('Check name and fields on row '+(i+1)+'. No rows saved.');
       return [matched[0],...fields.slice(1)];
     });
     save(inputs);$('bulk').value='';
   }catch(err){message(err.message)}
 };
 $('logFilter').onchange=renderLog;
 $('backup').onclick=()=>{
   const link=el('a');link.href=URL.createObjectURL(new Blob([JSON.stringify(read().map(r=>S.grade(r,scores)),null,2)],{type:'application/json'}));
   link.download='nba-lines-'+fs.target+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
 };
 window.addEventListener('storage',e=>{if(e.key===storeKey)renderLog()});
 try{renderLog()}catch(err){message('Browser storage unavailable. '+err.message)}
})();
