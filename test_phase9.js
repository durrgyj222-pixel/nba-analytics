const assert=require('node:assert/strict'),s=require('./phase9_stats.js');
const r={player:'A',game_id:'1',team_id:'2',player_id:'3',tipoff_utc:'2026-01-02T10:00Z',projected_points:20,season_ppg:15};
const fs={captured_utc:'2026-01-02T08:00Z',model:{method:'Test',widths:[4,6,8,10]}};
const now=Date.parse('2026-01-02T09:00Z');
const rec=(line,o=-110,u=120,time=now)=>s.record(r,line,o,u,'test',fs,'h',time);
const result=(line,n)=>s.grade(rec(line),{'1/2/3':n});
assert.deepEqual([16,17,18,19,20,24].map(l=>rec(l).tier),['High','Medium','Medium','Low','Tie','High']);
assert.equal(result(16,16).outcome,'Push');
assert.equal(result(16,null).outcome,'Excluded');
assert.equal(result(16,undefined).outcome,'Pending');
assert.equal(result(24,0).net,1.2);
assert.equal(result(16,20).net,100/110);
assert.equal(result(24,28).net,-1);
assert.equal(s.grade(rec(16),{'1/2/3':12},true).outcome,'Win');
assert.equal(s.grade(rec(16,'',''),{'1/2/3':17}).net,null);
assert.throws(()=>rec(16,-90,-110));
assert.throws(()=>rec(16,-110,''));
assert.throws(()=>rec(1.3));
assert.throws(()=>rec(16,-110,-110,Date.parse(r.tipoff_utc)));
const stats=s.summary([result(24,10),result(24,35),result(24,24),result(16,null),result(20,19)]);
assert.equal(stats.n,2);assert.equal(stats.rate,.5);assert.ok(Math.abs(stats.roi-.1)<1e-9);
assert.ok(stats.lo<.53&&stats.hi>.53);assert.equal(s.summary([]).rate,null);
console.log('Line grading, pregame window, price, confidence and return tests passed');

// Run the comparison renderer with one legacy record and one matched triple.
const table={};
const triple={...rec(18),shadow:{projection:16,side:-1,under:-110},market:{projection:18.3,side:1,over:-110}};
const data={forecast_snapshot:fs,automatic:{records:[triple,{...rec(19),id:'legacy'}]},line_scores:{[triple.id]:21}};
require('node:vm').runInNewContext(require('node:fs').readFileSync(__dirname+'/phase10_ui.js','utf8'),{
 d:data,lineStudy:s,metric:()=>{},$:id=>table[id]??={rows:[],replaceChildren(){}},row:(t,v)=>t.rows.push(v)
});
assert.deepEqual(table.modelResults.rows.map(x=>x[1]),['1–0','0–1','1–0']);
assert.equal(table.modelPicks.rows.length,1);
assert.equal(table.modelResults.rows[2][3],'2.70');
console.log('Matched comparison and legacy isolation passed');
