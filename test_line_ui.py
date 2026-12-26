"""Use a throwaway local page and browser profile. No test lines are published."""
from pathlib import Path
import subprocess,tempfile
import nba_phase7a as app
probe="""
const daily=(d.automatic.latest||d.automatic.records).filter(r=>r.date===d.forecast_snapshot.target);
const levels=new Map(daily.map(r=>[r.id,r.tier]));
for(const tier of ['High','Medium','Low','No line','All']){
 const btn=document.querySelector('#tiers button[data-tier="'+tier+'"]');
 btn.click();
 const wanted=d.forecast_snapshot.forecasts.filter(r=>tier==='All'||(levels.get(lineStudy.key(r))||'No line')===tier);
 if($('boardrows').children.length!==wanted.length)throw Error('Wrong tier count');
 if(tier==='High'&&wanted.length){
   const player=$('boardrows').querySelector('button');
   if(!player.innerText.includes('High · Line'))throw Error('Missing high badge');
   player.click();
   if(!$('boardrows').innerText.includes('Saved line'))throw Error('Missing comparison');
 }
}
document.querySelector('[data-tab="lines"]').click();
if(!$('autoLedger').textContent.includes('Synthetic probe')||!$('autoLedger').textContent.includes('Win')||!$('autoStats').textContent.includes('100.0%'))throw Error('Automatic grading failed');
const pick=document.querySelector('#linePlayer option:not([disabled]):not([value=""])');
if(!pick){
 if(d.forecast_snapshot.forecasts.some(r=>!r.unavailable&&!d.closed_games.includes(r.game_id)&&Date.parse(r.tipoff_utc)>Date.now()))throw Error('Missing pregame candidate');
}else{
$('linePlayer').value=pick.value;
$('lineValue').value='45.5';
$('sourceName').value='UI test';
$('overPrice').value='-110';
$('underPrice').value='-110';
$('lineForm').requestSubmit();
if($('ledger').children.length!==1||!$('ledger').textContent.includes('Pending'))throw Error('Line missing');
$('linePlayer').value=pick.value;
$('lineValue').value='46.5';
$('lineForm').requestSubmit();
if($('ledger').children.length!==1||!$('receipt').textContent.includes('already'))throw Error('Duplicate accepted');
d.line_scores[pick.value]=45;
$('logFilter').dispatchEvent(new Event('change'));
if(!$('ledger').textContent.match(/Win|Loss/))throw Error('Missing result');
}
document.documentElement.dataset.lineStudy='passed';
"""
sample=dict(game_id='1',team_id='2',player_id='3')
assert app.line_results({'forecasts':[sample]},dict(rows=[]))=={'1/2/3':None}
assert app.line_results({'forecasts':[sample]},dict(rows=[dict(sample,actual_points=0)]))=={'1/2/3':0}
with tempfile.TemporaryDirectory() as temp:
    path=Path(temp)/'check.html'
    page=Path('nba_site/index.html').read_text()
    # Isolate an automatic sample from the manual form and the published payload.
    page=page.replace('const auto=d.automatic;', '''
    d.line_scores['sample-only']=22;
    const auto={covered:1,games:1,records:[{game:'sample',id:'sample-only',tier:'High',side:1,over:-110,under:null,player:'Synthetic probe',line:19.5,projection:25,season:18,date:'2026-01-01',saved:'2026-01-01T12:00:00Z'}]};
    ''')
    path.write_text(page.replace('</body>', '<script>'+probe+'</script></body>'))
    dom=subprocess.check_output(['google-chrome','--headless','--disable-gpu','--disable-dev-shm-usage',
        '--user-data-dir='+temp+'/profile','--dump-dom',path.as_uri()],timeout=60,text=True)
    assert 'data-line-study="passed"' in dom
    print('Verified line save, duplicate rejection and settlement')
