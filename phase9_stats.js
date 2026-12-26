// One pregame observation per player/game. No account or order handling.
const lineStudy=(()=>{
 const key=r=>[r.game_id,r.team_id,r.player_id].join('/');
 const parsePrice=x=>{
   if(x==null||!String(x).trim())return null;
   if(!/^[+-]?\d+$/.test(String(x).trim())||Math.abs(+x)<100||Math.abs(+x)>10000)throw Error('Use American prices like -110 or +105, or leave both blank.');
   return +x;
 };
 function record(r,line,over,under,source,fs,hash,now){
   if(r.unavailable)throw Error('Player listed out at capture.');
   if(!(Date.parse(fs.captured_utc)<=now&&now<Date.parse(r.tipoff_utc)))throw Error('Outside the pregame window.');
   if(!source.trim()||source.length>80)throw Error('Add the source of the line.');
   if(!String(line).trim()||!(+line>0&&+line<=100&&Number.isInteger(+line*2)))throw Error('Enter a positive whole or half-point line.');
   const o=parsePrice(over),u=parsePrice(under);
   if((o===null)!==(u===null))throw Error('Enter both prices or leave both blank.');
   const p=r.projected_points;
   const width=fs.model.widths?.[Number(p>=8)+Number(p>=15)+Number(p>=22)];
   if(!(width>0))throw Error('No calibrated scoring range available.');
   const gap=p-Number(line),size=Math.abs(gap)/width;
   return {id:key(r),date:fs.target,game:r.game_id,player:r.player,team:r.team,method:fs.model.method,
     saved:new Date(now).toISOString(),tip:r.tipoff_utc,hash,source:source.trim(),line:+line,over:o,under:u,
     projection:p,season:r.season_ppg,width,side:Math.sign(gap),tier:!gap?'Tie':size>=.5?'High':size>=.25?'Medium':'Low'};
 }
 function grade(r,scores,baseline=false){
   const side=baseline?Math.sign(r.season-r.line):r.side;
   const actual=scores[r.id],price=side>0?r.over:r.under;
   const outcome=!side?'Tie':actual===undefined?'Pending':actual===null?'Excluded':actual===r.line?'Push':side*(actual-r.line)>0?'Win':'Loss';
   const payout=price==null?null:price>0?price/100:100/-price;
   return {...r,side,actual,outcome,price,net:payout==null?null:outcome==='Win'?payout:outcome==='Loss'?-1:null};
 }
 function summary(rows){
   const count=s=>rows.filter(r=>r.outcome===s).length;
   const w=count('Win'),l=count('Loss'),n=w+l,priced=rows.filter(r=>r.net!=null);
   const rate=n?w/n:null;
   // Approximate Wilson interval. Correlation between players can widen uncertainty.
   const z=1.96,t=n?z*z/n:0,half=n?z*Math.sqrt((rate*(1-rate)+t/4)/n)/(1+t):0,center=(rate+t/2)/(1+t);
   return {w,l,n,rate,lo:n?center-half:null,hi:n?center+half:null,priced:priced.length,
      roi:priced.length?priced.reduce((v,r)=>v+r.net,0)/priced.length:null,push:count('Push'),
      pending:count('Pending'),excluded:count('Excluded'),ties:count('Tie'),
      games:new Set(rows.filter(r=>['Win','Loss'].includes(r.outcome)).map(r=>r.game)).size};
 }
 return {key,record,grade,summary};
})();
if(typeof module!=='undefined')module.exports=lineStudy;
