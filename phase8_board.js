(()=>{
const fs=d.forecast_snapshot, model=fs.model, games=new Map(fs.games.map(g=>[g.game_id,g]));
const market=new Map((d.automatic?.latest||d.automatic?.records||[]).filter(x=>x.date===fs.target).map(x=>[x.id,x]));
const lookup=r=>market.get([r.game_id,r.team_id,r.player_id].join('/'));
const tierOf=r=>lookup(r)?.tier||'No line';
const tiers=['All','High','Medium','Low','Tie','No line'];
const initial=new URLSearchParams(location.search).get('confidence');
let active=tiers.includes(initial)?initial:'All';
const controls=new Map();
for(const name of tiers){
 const n=name==='All'?fs.forecasts.length:fs.forecasts.filter(r=>tierOf(r)===name).length;
 if(name==='Tie'&&!n)continue;
 const btn=el('button',name+' · '+n);
 btn.dataset.tier=name;btn.onclick=()=>{
  active=name;renderBoard();
  if(location.protocol==='https:'||location.protocol==='http:'){
   const url=new URL(location.href);
   if(active==='All')url.searchParams.delete('confidence');else url.searchParams.set('confidence',active);
   history.replaceState(null,'',url);
  }
 };
 controls.set(name,btn);add($('tiers'),btn);
}
if(!controls.has(active))active='All';
const closed=g=>(d.closed_games||[]).includes(g.game_id)||Date.parse(g.tipoff_utc)<=Date.now();
const stamp=s=>new Date(s).toLocaleString('en-US',{timeZone:'America/New_York',month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
const f=v=>v==null?'—':v.toFixed(1), signed=v=>(v>0?'+':'')+f(v);
const flagged=r=>r.reported_status!=='NO_MATCHING_REPORT';
const gameLabel=g=>g.away_team+' @ '+g.home_team;
$('boardday').textContent=fs.target+' · '+games.size+' games'+(fs.games.some(closed)?' · Pregame archive':'');
$('capture').textContent='Model captured '+stamp(fs.captured_utc)+' ET · '+model.method+' points estimate · Assumes the player plays. Availability is unconfirmed.';
$('digest').textContent='Archive SHA-256 · '+d.forecast_sha256;
for(const g of [...games.values()].sort((a,b)=>a.tipoff_utc.localeCompare(b.tipoff_utc))){
 const o=el('option',gameLabel(g));o.value=g.game_id;add($('fgame'),o)
}
const columns=[['player','Player'],['projected_points','Pts'],['range','Range'],['projected_minutes','Min'],['recent_ppg','Last 10'],['reported_status','Report']];
let key='projected_points',dir=-1;
for(const [field,title] of columns){
 const h=el('th');h.scope='col';
 if(field==='range'){h.textContent=title;h.title='Target 80% prediction range'}else{
 const b=el('button',title);b.onclick=()=>{dir=key===field?-dir:field==='player'||field==='reported_status'?1:-1;key=field;renderBoard()};add(h,b)}
 add($('cols'),h)
}
function expand(r,box){
 const g=games.get(r.game_id), z=r.absence_scenario;
 const match=lookup(r);
 if(match){
  const diff=match.projection-match.line;
  add(box,el('p',match.tier+' · Model '+match.projection.toFixed(2)+' pts · Saved line '+match.line+' · Gap '+(diff>0?'+':'')+diff.toFixed(2)+' pts','tag'),
   el('small','DraftKings via The Odds API · Captured '+stamp(match.saved)+' ET'));
 }else add(box,el('p','No matched automatic points line for this player.','muted'));
 add(box,el('strong',gameLabel(g)+' · '+stamp(g.tipoff_utc)+' ET'+(closed(g)?' · Archived before tipoff':'')),
 el('p','Season '+f(r.season_ppg)+' · Last 10 '+f(r.recent_ppg)+' · Minutes × rate '+f(r.minutes_rate_prediction)),
 el('p','Ridge '+f(r.ridge_points)+' · Rotation '+f(r.rotation_points)+' · Recent minutes '+f(r.recent_minutes)),
 el('p',r.rest_days+(r.rest_days===5?'+':'')+' team rest days · Opponent allows '+f(r.opponent_allowed)+' adjusted points per 48 min · Last played '+r.last_played,'muted'),
 el('p',flagged(r)?'Report at capture · '+r.reported_status:'No matching report. Availability unknown.','status'));
 if(z&&!r.unavailable)add(box,el('p','If '+z.teammate+' sits: '+f(Math.max(0,r.projected_points+z.shift))+' pts ('+signed(z.shift)+'), '+signed(z.minute_shift)+' min and '+signed(z.attempt_shift)+' weighted shot attempts. Based on '+z.off+' DNPs and '+z.on+' games together. Exploratory only.','warning'))
}
function renderBoard(){
 const q=$('fsearch').value.toLowerCase().trim(),gid=$('fgame').value,filter=$('availability').value;
 for(const [name,btn] of controls)btn.setAttribute('aria-pressed',String(active===name));
 const rows=fs.forecasts.filter(r=>(active==='All'||tierOf(r)===active)&&(!gid||gid===r.game_id)&&(r.player+' '+r.team).toLowerCase().includes(q)&&
 (filter==='all'||filter==='in'&&!r.unavailable||filter==='flag'&&flagged(r)||filter==='scenario'&&r.absence_scenario&&!r.unavailable));
 rows.sort((a,b)=>Number(a.unavailable)-Number(b.unavailable)||dir*(typeof a[key]==='string'?a[key].localeCompare(b[key]):a[key]-b[key])||a.player.localeCompare(b.player));
 columns.forEach(([k],i)=>$('cols').children[i].setAttribute('aria-sort',k===key?(dir>0?'ascending':'descending'):'none'));
 $('fcount').textContent=rows.length+' of '+fs.forecasts.length+' players · '+rows.filter(r=>r.unavailable).length+' reported out';
 $('empty').hidden=!!rows.length;
 const body=$('boardrows');body.replaceChildren();body.parentElement.parentElement.scrollTop=0;
 for(const r of rows){
 const tr=el('tr'),name=el('td'),button=el('button',r.player),out=r.unavailable;
 const flag=flagged(r)?r.reported_status:'Unknown';
 add(button,el('small',r.team+(games.get(r.game_id).home_id===r.team_id?' vs ':' @ ')+r.opponent+(flagged(r)?' · '+flag:''),flagged(r)?'status':''));
 const match=lookup(r);
 if(match)add(button,el('span',match.tier+' · Line '+match.line+' · '+stamp(match.saved).split(', ').pop()+' ET','level '+match.tier));
 button.setAttribute('aria-expanded','false');add(name,button);
 add(tr,name,el('td',out?'Out':f(r.projected_points),out?'status':'num'),el('td',out||!r.point_range?'—':r.point_range.join('–')),
 el('td',out?'—':f(r.projected_minutes)),el('td',f(r.recent_ppg)),el('td',flag,flagged(r)?'status':'muted'));
 let extra=null;
 button.onclick=()=>{if(extra){extra.remove();extra=null}else{extra=el('tr',undefined,'more');const cell=el('td');cell.colSpan=6;expand(r,cell);add(extra,cell);tr.after(extra)}
 button.setAttribute('aria-expanded',String(!!extra));tr.classList.toggle('open',!!extra)};
 add(body,tr)
 }
}
$('fsearch').oninput=renderBoard;$('fgame').onchange=renderBoard;$('availability').onchange=renderBoard;
$('rangeinfo').textContent=model.coverage!=null?'Ranges target 80% of individual scores. They covered '+(model.coverage*100).toFixed(1)+'% of '+model.n+' validation player-games with positive minutes.':'Ranges need more historical games.';
const report=$('report');
if(model.mae){
 add(report,el('p',model.start+' through '+model.end+' · '+model.train+' training rows · '+model.n+' validation rows'));
 for(const [title,scores] of [['Points',model.mae],['Minutes',model.minutes_mae]])if(scores)add(report,el('p',title+' mean absolute error · '+Object.entries(scores).map(([k,v])=>k+' '+v.toFixed(3)).join(' · ')));
 add(report,el('p','A new points model must improve on the benchmarks by over 0.02 points. Model selection uses these validation games. See Accuracy for results recorded before tipoff.'));
 if(model.coverage!=null)add(report,el('p','Ranges use the 80th percentile of earlier absolute misses in similar scoring groups. Validation used '+model.calibration_n+' earlier examples. The displayed ranges use the latest validation errors. Individual results can fall outside the range.'));
}else add(report,el('p',model.reason));
add(report,el('p','Candidate lists use historical team records. Injury scenarios use changes in minutes and shot volume when a teammate sat out, reduced for small samples. They do not change the main projection.'));
renderBoard();document.querySelector('button[data-tab="forecasts"]').click()
})();
