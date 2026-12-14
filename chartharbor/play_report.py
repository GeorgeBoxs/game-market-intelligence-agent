"""A self-contained manual playtest desk. Files stay local, and markup never contains raw input."""

import json
from html import escape

from . import play_db, play_session
from .report import _digest


def render(conn, plan_id=None, horizon=600, *, demo=False):
    windows = list(dict.fromkeys((horizon, 60, 180, 600)))
    results = {s: play_session.compare(conn, plan_id, s) for s in windows}
    ids = (
        [plan_id]
        if plan_id
        else [r[0] for r in conn.execute("SELECT id FROM play_plans ORDER BY id DESC LIMIT 50")]
    )
    plans = []
    for ref in ids:
        plan = play_db.get_plan(conn, ref)
        plan["template"] = play_session.template(plan)
        plan["results"] = {
            s: [r for r in rows if r["plan_id"] == ref] for s, rows in results.items()
        }
        plans.append(plan)
    payload = escape(json.dumps(dict(plans=plans, horizon=horizon, demo=demo), ensure_ascii=False))
    policy = (
        "default-src 'none'; base-uri 'none'; form-action 'none'; media-src blob:; "
        f"style-src 'sha256-{_digest(_CSS)}'; script-src 'sha256-{_digest(_JS)}'"
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Playtest desk · ChartHarbor</title><style>{_CSS}</style></head>
<body><header><nav><strong>ChartHarbor</strong><span>03 &nbsp; / &nbsp; Gameplay Intelligence</span>
<small>{"FICTIONAL DEMO" if demo else "LOCAL ONLY"}</small></nav></header>
<main><div class="top"><div><h1>Playtest desk</h1><p id="count"></p></div>
<label id="pick">Research plan<select id="plans"></select></label></div>
<div id="empty" hidden>Create a plan with <code>play plan</code> and rebuild this report.</div>
<div id="desk" hidden>
<section class="hero"><small id="meta"></small><h2 id="target"></h2><p id="claim"></p></section>
<div id="timing" class="row"><label>Comparison window<select id="window"></select></label>
<p>First means the preceding time was reviewed without gaps.</p></div><div id="results"></div>
<div class="columns"><div>
<section><div class="row"><h2>Field guide</h2><span id="n"></span></div>
<p class="intro">Start at the first app frame. Record each result, even if a different path opens. Stop before a purchase.</p>
<div id="tasks"></div></section>
<section><details><summary>Sources &amp; assumptions</summary><div id="sources"></div></details></section>
</div>
<section class="editor"><h2>New session</h2>
<p>Mark events live or review a local recording. Switching plans retains your draft in this tab.</p>
<label class="upload">Choose a local MP4 or MOV<input id="file" type="file" accept=".mp4,.mov"></label>
<video hidden controls playsinline preload="metadata" id="video"></video>
<div class="row" id="videoTools" hidden><button type="button" id="stamp">Use playhead</button>
<button type="button" class="ghost" id="detach">Detach</button></div>
<form id="mark">
<div class="grid">
<label>Event<select id="code">
<option value="action">Target action</option><option value="input">Gameplay input</option>
<option value="choice">Choice</option><option value="cycle">Completed cycle</option>
<option value="repeat">Repeat</option><option value="source">Resource gain</option>
<option value="sink">Resource cost</option><option value="block">Block</option>
<option value="offer">Offer</option><option value="switch">Task switch</option></select></label>
<label>Control<select id="agency"><option value="unknown">Unknown</option><option value="shown">Shown</option>
<option value="guided">Guided</option><option value="free">Free</option></select></label>
<label>Time (s)<input id="at" type="number" step=".001" min="0" max="7200" required></label>
<label id="untilBox" hidden>Block end (s)<input type="number" id="until" min="0" step=".001" max="7200"></label>
<label id="loopBox" hidden>Cycle label<input id="loop" value="main" maxlength="80" pattern="[A-Za-z0-9_\\-]+"></label>
<label id="flagBox" hidden><span id="flagName">Required?</span><select id="flag"><option>Unknown</option>
<option>Yes</option><option>No</option></select></label>
</div>
<label id="altBox" hidden>Available alternative<input id="alt" maxlength="400"></label>
<label>Observed outcome<textarea id="note" rows="2" required maxlength="800" placeholder="What changed on screen?"></textarea></label>
<details id="economy"><summary>Resource &amp; balance</summary><div class="grid">
<label>Resource / unit<input id="resource" maxlength="80"></label>
<label>Before<input id="before" type="number" min="0"></label>
<label>After<input id="after" type="number" min="0"></label>
<label>Price shown<input id="price" type="number" min="0"></label></div></details>
<button>Add event</button></form>
<div id="events"></div>
<form id="save">
<h3>Observation window</h3>
<p>Use seconds from the first app frame. Leave coverage blank when continuity or review is uncertain.</p>
<div class="grid">
<label>Duration (s)<input id="observed_ms" type="number" min=".001" max="7200" step=".001" required></label>
<label>Continuous to (s)<input id="continuous_until_ms" type="number" min="0" step=".001" max="7200"></label>
<label>Reviewed to (s)<input id="reviewed_until_ms" type="number" min="0" step=".001" max="7200"></label>
<label>Video start (s)<input id="video_offset_ms" type="number" min="0" step=".001" max="7200" required></label>
<label>Account<select id="entry_state"><option>unknown</option><option>fresh</option><option>returning</option></select></label>
<label>Launch<select id="entry_route"><option>unknown</option><option>icon</option><option>link</option></select></label>
<label>Country<input id="country" required maxlength="2" pattern="[A-Z]{{2}}"></label>
<label>Language<input id="locale" required maxlength="32"></label>
<label>Game version<input id="build" required maxlength="80"></label>
</div>
<label>Session start in UTC<input type="datetime-local" id="observed_at" step="1" required></label>
<label>Reason for stopping<input id="end_reason" required maxlength="400" placeholder="End of test, interrupted, blocked…"></label>
<p class="warning">Only add confirmed events. Omit account details, links and credentials. Download before closing the tab.</p>
<button>Download session JSON</button>
<p id="saved" role="status"></p><code id="command"></code>
</form>
</section>
</div></div></main>
<footer>ChartHarbor &nbsp; · &nbsp; Manual observations only &nbsp; · &nbsp; Up to 50 plans and 100 recent sessions</footer>
<div id="data" hidden>{payload}</div><script>{_JS}</script></body></html>"""


_CSS = """
*{box-sizing:border-box}body{margin:0;background:#f2f5f3;color:#193038;font:15px/1.5 system-ui,sans-serif}
header{background:#102e36;color:white}nav,main,footer{max-width:1260px;padding:0 32px;margin:auto}
nav, .top, .row, .event{display:flex;align-items:center;gap:14px}nav{height:62px}nav span{color:#abccc8;border-left:1px solid #477077;padding-left:16px;font-size:13px}
nav strong{font-size:19px;letter-spacing:-.7px}small{font-size:11px;letter-spacing:.11em;font-weight:700}
nav small{margin-left:auto;color:#9be0cd}h1,h2,h3,p{margin:0}h1{font-size:34px;letter-spacing:-1.6px}
h2{font-size:21px;letter-spacing:-.6px}h3{margin:20px 0 6px;font-size:17px}
p,footer{color:#526770;font-size:14px;overflow-wrap:anywhere}footer{margin:24px auto;text-align:center}
.top,.row{justify-content:space-between}.top{margin:24px 0}.top label{width:min(380px,45%)}
section,#empty{background:white;border:1px solid #d5e0dc;padding:22px;border-radius:15px;margin-bottom:16px;min-width:0;overflow-wrap:anywhere}
.hero{background:#124a4e;color:white;border:0;padding:24px 28px}.hero h2{max-width:970px;font-size:23px;margin:6px 0}
.hero small{color:#a7e4c9}.hero p{color:#d0e6e5}.columns{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.columns>div{min-width:0}.row span,#n{font-size:12px;color:#527068;font-weight:650}.intro{margin:6px 0 14px}
label{display:block;color:#35515a;font-size:13px;font-weight:600;min-width:0}
input,select,textarea,button{font:inherit;border:1px solid #c9d6d3;border-radius:8px;padding:9px 10px;background:white;color:#193038;width:100%;margin:4px 0 10px}
input,select,textarea{font-weight:450;min-height:42px;font-size:15px}textarea{resize:vertical}
:focus-visible{outline:3px solid #40af96;outline-offset:2px}
button,.upload{width:auto;cursor:pointer;background:#096c62;color:white;border:0;font-weight:650}
button:hover,.upload:hover{background:#08524b;color:white}.upload{margin:16px 0;padding:10px;text-align:center;border-radius:8px}
.upload,.upload:hover{display:block;text-align:left;background:#edf7f4;border:1px dashed #7ea89e;color:#155549}
.upload input{display:block;background:transparent;color:#193038;border:0;padding:0;margin:6px 0 0;min-height:auto;max-width:100%;font-size:13px}
.upload input::file-selector-button{background:#166a60;color:white;border:0;border-radius:6px;padding:7px 12px;margin-right:10px;cursor:pointer}
video{width:100%;max-height:430px;background:#102e36;border-radius:9px}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));column-gap:9px}
details{border-top:1px solid #e1e9e7;padding:12px 0}details:first-child{border-top:0;padding-top:0}
details:last-child{padding-bottom:0}summary{cursor:pointer;font-size:15px;font-weight:650;color:#124a4e}
details p{margin:8px 0}details small{color:#286b65}details b{color:#223f46}
.event{padding:9px 0;border-top:1px solid #e1e9e7;font-size:14px}.event p{flex:1}
.ghost,.seek{font-size:13px;background:#e8f4ef;color:#155549;margin:0;padding:7px}
.seek{font-variant-numeric:tabular-nums}.warning{margin:6px 0 10px}
code{display:block;font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere}
.metrics{display:grid;grid-template-columns:repeat(5,1fr);margin:14px 0;gap:10px}
.metrics div{background:#eef6f2;border-radius:10px;padding:12px}.metrics b{display:block;font-size:20px;font-variant-numeric:tabular-nums}
[hidden]{display:none!important}
@media(max-width:800px){nav,main{padding:0 14px}nav span{display:none}.columns{display:block}.top{display:block;margin:16px 0}
.top label{width:100%;margin-top:12px}.hero,section{padding:17px}h1{font-size:29px}.hero h2{font-size:19px}.grid,.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}
label input,label select,textarea{font-size:16px}.row{flex-wrap:wrap;gap:5px}.event{gap:7px}.event button{padding:6px}footer{font-size:11px}}
@media print{.editor,header,#pick,footer{display:none}.columns{display:block}.hero{background:white}.hero *{color:black!important}details{break-inside:avoid}details>*{display:block}}
"""

_JS = r"""
'use strict';
const $=id=>document.getElementById(id);
const {plans,horizon,demo}=JSON.parse($('data').textContent);
const player=$('video');
const fields=['country','locale','entry_state','entry_route','build','observed_at','end_reason',
              'observed_ms','continuous_until_ms','reviewed_until_ms','video_offset_ms'];
const results={within:'Free action within the window',later:'Free action after the window',
  seen_first_unknown:'Free action seen, first time uncertain',not_seen_in_window:'No free action observed in this window',
  insufficient:'Insufficient coverage',different_context:'Different starting context',unverified_ad:'Ad comparison pending'};
const text=(tag,content,parent)=>{const node=document.createElement(tag);node.textContent=content;parent.append(node);return node};
const time=t=>t==null?'—':String(Math.floor(t/60000)).padStart(2,'0')+':'+String(Math.floor(t/1000)%60).padStart(2,'0')+
  (t%1000?'.'+String(t%1000).padStart(3,'0'):'');
const millis=id=>$(id).value===''?null:Math.round(Number($(id).value)*1000);
const warn=msg=>window.alert(msg);
let plan, draft, media=null, dirty=false;
function detach(){
  player.pause(); player.removeAttribute('src');player.load();
  if(media)URL.revokeObjectURL(media);media=null;
  $('file').value='';player.hidden=$('videoTools').hidden=true;
}
for(const s of new Set([horizon,60,180,600]))$('window').add(new Option(s+' seconds',s));
$('window').onchange=showResults;
function showResults(){
  const root=$('results');root.replaceChildren();
  const seconds=$('window').value;
  $('timing').hidden=!plan.results[seconds].length;
  for(const row of plan.results[seconds]){
    const sec=text('section','',root);
    text('small','SESSION '+row.session_id+'  /  '+row.country+'  /  '+row.entry_state+'  /  '+seconds+'s',sec);
    text('h2',results[row.target_result],sec);
    const grid=text('div','',sec);grid.className='metrics';
    const a=row.observed_actions_ms;
    for(const [label,value] of [['Shown',a.shown],['Guided',a.guided],['Free observed',a.free],
        ['First free',row.first_free_ms],['Reviewed from start',row.through_ms]]){
      const metric=text('div','',grid);text('p',label,metric);text('b',time(value),metric);
    }
    text('p','Ad check · '+results[row.ad_result]+'   /   Actions include observations beyond the window.',sec);
    const m=row.observed_in_window_ms;
    text('p','In window · Input '+time(m.input)+' · Choice '+time(m.choice)+' · Cycle '+time(m.cycle)+
      ' · Repeat '+time(m.repeat)+(row.repeat_prompted?' (prompted)':'')+' · Offer '+time(m.offer)+
      ' · Blocked '+time(row.known_blocked_ms)+(row.block_coverage_complete?'':' (partial)'),sec);
    for(const e of row.economy)text('p',time(e.elapsed_ms)+' · '+e.resource+' · Net change '+(e.net_change??'—')+
        ' · Displayed price '+(e.displayed_price??'—'),sec);
  }
}
function drawEvents(){
  const container=$('events');container.replaceChildren();
  for(const [i,e] of draft.events.entries()){
    const item=text('div','',container);item.className='event';
    const seek=text('button',time(e.elapsed_ms),item);seek.className='seek';seek.type='button';
    seek.onclick=()=>{$('at').value=e.elapsed_ms/1000;if(media){player.pause();player.currentTime=(e.elapsed_ms+millis('video_offset_ms'))/1000}};
    text('p',e.code+' / '+e.agency+' · '+e.note+(e.resource?' · '+e.resource+' '+(e.before??'?')+' → '+(e.after??'?'):'')+
      (e.price!=null?' · price '+e.price:'')+(e.end_ms!=null?' · until '+time(e.end_ms):'')+
      (e.alternative?' · alternative '+e.alternative:'')+(e.cycle?' · '+e.cycle:'')+
      (e.prompted!=null?' · prompted '+e.prompted:'')+(e.mandatory!=null?' · mandatory '+e.mandatory:''),item);
    const remove=text('button','Remove',item);remove.className='ghost';remove.type='button';
    remove.onclick=()=>{draft.events.splice(i,1);dirty=true;drawEvents()};
  }
}
function configure(){
  const code=$('code').value;
  $('loopBox').hidden=!['cycle','repeat'].includes(code);$('loop').required=!$('loopBox').hidden;
  $('altBox').hidden=code!=='choice';$('alt').required=code==='choice';
  $('untilBox').hidden=code!=='block';
  $('flagBox').hidden=!['switch','offer','repeat'].includes(code);
  $('flagName').textContent=code==='repeat'?'Prompted?':'Required?';
  if(code==='choice')$('agency').value='free';
  $('economy').open=['sink','source','offer'].includes(code);
}
function selectPlan(){
  if(plan){
    plan.fields=Object.fromEntries(fields.map(k=>[k,$(k).value]));
    plan.pending=Array.from($('mark').elements).map(el=>el.value);
  }
  detach();plan=plans[$('plans').selectedIndex];draft=plan.template;
  if(!plan.fields){
    draft.session_key=crypto.randomUUID();
    draft.observed_at=new Date().toISOString().slice(0,19);
  }
  $('mark').reset();
  if(plan.pending)Array.from($('mark').elements).forEach((el,i)=>{if(el.tagName!=='BUTTON')el.value=plan.pending[i]});
  configure();
  for(const k of fields){
    $(k).value=plan.fields?plan.fields[k]:(k.endsWith('_ms')?(draft[k]?draft[k]/1000:k==='video_offset_ms'?0:''):draft[k]);
  }
  $('saved').textContent=$('command').textContent='';
  $('meta').textContent=[plan.name,plan.store,plan.country,'Plan '+plan.plan_id,plan.planner].join('   /   ').toUpperCase();
  $('target').textContent=plan.target;
  const ad=plan.ad;
  $('claim').textContent=ad?ad.provider+' #'+ad.creative_ref+' · Run '+ad.run_id+' · '+
    (ad.surface?ad.surface+' reviewed at '+time(ad.ad_at_ms):'Linked listing only. Review the ad before comparing.'):
    'Research hypothesis · No verified ad attached';
  $('tasks').replaceChildren();$('sources').replaceChildren();$('n').textContent=plan.tasks.length+' checks';
  plan.tasks.forEach((task,i)=>{
    const d=text('details','',$('tasks'));d.open=i===0;
    text('summary',String(i+1).padStart(2,'0')+'   /   '+task.category.toUpperCase()+'   ·   '+task.hypothesis,d);
    for(const [label,key] of [['Try','instruction'],['Look for','expected'],['Alternative','alternative'],['If blocked','fallback']]){
      const p=text('p','',d);text('b',label+' · ',p);p.append(task[key]);
    }
    text('small',task.evidence_ids.join('  /  '),d);
  });
  for(const s of plan.sources)text('p','#'+s.id+' · '+s.provider+' · '+(s.version??'unknown version')+' · '+s.coverage+
    (s.identity_verified?'':' · identity unverified')+' · '+s.sdk_count+' SDK references'+(s.excluded?' · omitted, '+s.excluded:''),$('sources'));
  for(const e of plan.evidence)text('p',e.id+' · '+e.kind+(e.source_id?' #'+e.source_id:'')+' · '+e.value,$('sources'));
  drawEvents();showResults();
}
$('count').textContent=plans.length+(plans.length===1?' plan':' plans')+' in view  ·  '+horizon+' second protocol';
$('empty').hidden=!!plans.length;$('pick').hidden=!plans.length;$('desk').hidden=!plans.length;
for(const p of plans)$('plans').add(new Option(p.name+' · '+p.country+' / #'+p.plan_id,p.plan_id));
$('plans').onchange=selectPlan;
$('file').onchange=()=>{
  const f=$('file').files[0];if(!f)return;
  if(media)URL.revokeObjectURL(media);
  media=URL.createObjectURL(f);player.src=media;
  player.hidden=$('videoTools').hidden=false;
};
player.onerror=()=>{if(media)warn('Cannot play this recording. Try an MP4 supported by this browser.')};
$('detach').onclick=detach;
$('stamp').onclick=()=>{
  player.pause();const t=Math.round(player.currentTime*1000)-millis('video_offset_ms');
  if(t<0)return warn('The playhead is before the first app frame.');
  $('at').value=t/1000;
};
$('code').onchange=configure;
$('mark').onsubmit=event=>{
  event.preventDefault();
  const code=$('code').value;
  const e={code,agency:$('agency').value,elapsed_ms:millis('at'),note:$('note').value.trim()};
  if(!e.note)return warn('Describe the observed outcome.');
  if(code==='choice'){
    if(e.agency!=='free'||!$('alt').value.trim())return warn('A choice requires free control and an available alternative.');
    e.alternative=$('alt').value.trim();
  }
  if(code==='block'&&$('until').value){
    e.end_ms=millis('until');if(e.end_ms<=e.elapsed_ms)return warn('The block must end after it starts.');
  }
  if(!$('loopBox').hidden)e.cycle=$('loop').value;
  if(!$('flagBox').hidden&&$('flag').value!=='Unknown')e[code==='repeat'?'prompted':'mandatory']=$('flag').value==='Yes';
  if($('resource').value.trim())e.resource=$('resource').value.trim();
  for(const k of ['before','after','price'])if($(k).value!==''){
    e[k]=Number($(k).value);if(!e.resource||!Number.isSafeInteger(e[k]))return warn('Choose a resource and whole units.');
  }
  if(('before' in e)!==('after' in e))return warn('Add both balances or leave both blank.');
  draft.events.push(e);draft.events.sort((a,b)=>a.elapsed_ms-b.elapsed_ms);
  $('mark').reset();configure();drawEvents();dirty=true;
};
$('save').onsubmit=event=>{
  event.preventDefault();
  if($('note').value.trim())return warn('Add the pending event first.');
  const d={...draft};
  if(d.events.length>1000)return warn('This session exceeds the 1,000 event limit.');
  for(const key of fields)d[key]=key.endsWith('_ms')?millis(key):$(key).value.trim();
  d.observed_at+='Z';
  if(!d.end_reason||!d.build||!d.locale)return warn('Complete the session details.');
  if([d.continuous_until_ms,d.reviewed_until_ms,...d.events.map(e=>e.end_ms??e.elapsed_ms)].some(t=>t>d.observed_ms))
    return warn('All marks and review boundaries must fit the session duration.');
  if(media&&d.observed_ms+d.video_offset_ms>Math.round(player.duration*1000))return warn('Session exceeds recording duration.');
  if(!d.events.length&&!confirm('Save a session without any marked events?'))return;
  const link=document.createElement('a');
  const blob=new Blob([JSON.stringify(d,null,2)],{type:'application/json'});
  if(blob.size>2097152)return warn('Reduce the notes to fit a 2 MiB session.');
  link.href=URL.createObjectURL(blob);
  link.download='play-'+d.plan_id+'-'+d.session_key.slice(0,8)+'.json';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  $('saved').textContent='Import the downloaded file once, then rebuild this report. For a revision, use play export.';
  $('command').textContent='python3 -m chartharbor '+(demo?'--demo ':'')+'play import ~/Downloads/'+link.download+
    (media||d.video_offset_ms?' --video /path/to/recording.mp4':'');
  plan.saved=true;dirty=plans.some(p=>!p.saved&&(p.template.events.length||p.fields?.end_reason));
};
for(const id of ['mark','save'])$(id).oninput=()=>{plan.saved=false;dirty=true};
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=''}};
if(plans.length)selectPlan();
"""
