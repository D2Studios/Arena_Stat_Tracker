"""The replay viewer: one HTML page that plays any replay saved by ``replays.py``.

``replay.html#<match id>-<game>`` loads ``replays/<match id>-<game>.js`` from beside it. Card pictures
come from Scryfall, asked for by card name and set when a replay is opened. Without a connection
cards are drawn as plain tiles with their name and cost.
"""

from __future__ import annotations

import html

from . import FAN_NOTICE

CSS = """
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:#0d121b;color:#e6ebf2;font:14px/1.4 Inter,"Segoe UI",system-ui,sans-serif;display:grid;
grid-template-columns:minmax(0,1fr) 320px;grid-template-rows:auto minmax(0,1fr) auto;height:100vh;overflow:hidden}
a{color:#7fb0ff}button,select{font:inherit}
header{grid-column:1/3;display:flex;gap:16px;align-items:baseline;padding:10px 18px;border-bottom:1px solid #1e2736}
header h1{font-size:16px;margin:0;color:#fff;font-weight:600}header .res{color:#aab4c3}
#board{--h:calc((100vh - 235px)/5.3);--w:calc(var(--h)*.716);display:flex;flex-direction:column;min-width:0;min-height:0;padding:0 18px;background:#111824}
.bar{display:flex;align-items:center;gap:16px;height:44px;flex:none;color:#aab4c3;font-size:13px;white-space:nowrap}
.bar .life{font-size:24px;font-weight:700;color:#fff;min-width:44px;text-align:center;background:#1d2a3f;border-radius:8px;padding:1px 9px}
.bar .life.down{background:#6d2a26}.bar .life.up{background:#1f5a40}
.bar .nm{font-weight:600;color:#e6ebf2;overflow:hidden;text-overflow:ellipsis}.bar.on .nm{color:#ffd479}
.bar button{all:unset;cursor:pointer;color:#7fb0ff}.bar button:focus-visible{outline:2px solid #7fb0ff}
.row{display:flex;justify-content:center;align-items:center;height:calc(var(--h) + 6px);flex:none;min-width:0}
.row.back{height:calc(var(--h)*.42);overflow:hidden;align-items:flex-end}
.mid{height:1px;background:#2d3a50;flex:none;margin:3px 0}
.slot{flex:none;display:flex;align-items:center;justify-content:center;width:calc(var(--w) + 6px);height:var(--h);position:relative}
.slot.tapped{width:calc(var(--h) + 6px)}.slot.tapped>.card{transform:rotate(90deg)}
.slot.new>.card{box-shadow:0 0 0 3px #ffd479}
.slot.att>.card{box-shadow:0 0 0 3px #ff8a7a}.slot.blk>.card{box-shadow:0 0 0 3px #7fb0ff}
.slot .under{position:absolute;top:0;z-index:-1}.slot{z-index:0}
.card{width:var(--w);height:var(--h);border-radius:5%/3.6%;background:#26324a;position:relative;overflow:hidden;flex:none;
display:flex;flex-direction:column;justify-content:space-between;padding:6px;font-size:11px;line-height:1.2;color:#e6ebf2;border:1px solid #3a4a66}
.card img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.card.hid{background:repeating-linear-gradient(45deg,#4a2f1c 0 6px,#3b2415 6px 12px);border-color:#6b4528}
.tagline{position:absolute;right:3px;bottom:3px;background:#0d121bee;border-radius:5px;padding:1px 6px;font-weight:700;font-size:13px;color:#fff}
.slot .tagline{right:6px}.slot .cnt{left:6px}.slot.tapped .tagline,.slot.tapped .cnt{bottom:calc((var(--h) - var(--w))/2 + 3px)}
.cnt{position:absolute;left:3px;bottom:3px;background:#0d121bee;border-radius:5px;padding:1px 5px;font-size:11px;color:#ffd479}
aside{border-left:1px solid #1e2736;display:flex;flex-direction:column;min-height:0}
aside h2{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#8d98aa;margin:0;padding:10px 14px 4px;font-weight:500}
#stack{--h:104px;--w:75px;flex:none;height:152px;border-bottom:1px solid #1e2736}
#stack .in{display:flex;gap:8px;padding:0 14px;align-items:flex-start;overflow:hidden}
#stack .it{width:75px;font-size:11px;color:#aab4c3;text-align:center;flex:none}
#log{overflow-y:auto;flex:1;padding:0 6px 10px;margin:0;list-style:none}
#log li{padding:3px 8px;border-radius:6px;cursor:pointer;color:#8d98aa;border-left:3px solid transparent}
#log li.mine{border-left-color:#4c8dff}#log li.their{border-left-color:#ff8a7a}
#log li.done{color:#dfe5ee}#log li.now{background:#1d2a3f;color:#fff}
#log li.turn{color:#ffd479;font-weight:600;border:none;padding-top:10px}
footer{grid-column:1/3;border-top:1px solid #1e2736;padding:10px 18px;display:flex;gap:10px;align-items:center}
footer button,footer select{background:#1d2a3f;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:7px 12px;cursor:pointer}
footer button:focus-visible,footer select:focus-visible,#seek:focus-visible{outline:2px solid #7fb0ff}
#play{background:#4c8dff;color:#0d121b;font-weight:600;min-width:74px}
#seek{flex:1;min-width:80px;accent-color:#4c8dff}#pos{color:#aab4c3;min-width:180px;font-variant-numeric:tabular-nums}
#zoom{position:fixed;z-index:20;width:300px;border-radius:14px;pointer-events:none;box-shadow:0 12px 40px #000c}
#pile{position:fixed;inset:0;background:#0d121bdd;z-index:10;display:flex;flex-direction:column;align-items:center;padding:40px;gap:16px;overflow:auto}
#pile .in{--h:210px;--w:150px;display:flex;flex-wrap:wrap;gap:10px;justify-content:center}
#msg{grid-column:1/3;padding:60px;text-align:center;color:#aab4c3}
.fan{color:#8d98aa;font-size:11px;padding:6px 14px;border-top:1px solid #1e2736}
[hidden]{display:none!important}
"""

JS = r"""
const $=id=>document.getElementById(id),T={tap:1,sick:2,att:4,blk:8,tok:16,cre:32,land:64};
const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e};
let R=null,frames=[],at=0,timer=null,pics={},entries=[];
const PHASE={Beginning:'Beginning',Main1:'Main phase 1',Combat:'Combat',Main2:'Main phase 2',Ending:'End of turn'};
const phase=p=>{const s=(p||'').split('/');return s[1]==='Upkeep'||s[1]==='Draw'?s[1]:PHASE[s[0]]||''};

window.REPLAY=async b64=>{
  try{
    const bytes=Uint8Array.from(atob(b64),c=>c.charCodeAt(0));
    const s=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    start(JSON.parse(await new Response(s).text()));
  }catch(e){fail('This replay could not be read.')}
};
function fail(t){$('msg').textContent=t;$('msg').hidden=false;document.querySelectorAll('.app').forEach(e=>e.hidden=true)}
function open_(){
  const id=location.hash.slice(1);
  if(!/^[\w-]+$/.test(id))return fail('Pick a game to watch from Match history on your stats page.');
  const s=el('script');s.src='replays/'+id+'.js';s.onerror=()=>fail('No replay is saved for this game.');document.head.append(s);
}
function start(r){
  R=r;let cur={};frames=r.frames.map(f=>(cur={...cur,e:undefined,...f}));
  const who=r.opp?r.opp.split('#')[0]:'opponent';
  $('title').textContent='You vs '+who+(r.best_of>1?', game '+r.game:'');
  $('res').textContent=[{win:'Win',loss:'Loss',draw:'Draw'}[r.result],{1:'on the play',0:'on the draw'}[r.play],
    r.ms?new Date(r.ms).toLocaleString([], {dateStyle:'medium',timeStyle:'short'}):''].filter(Boolean).join(' · ');
  document.title=$('title').textContent;
  $('seek').max=frames.length-1;buildLog();go(0);pictures();
}
function buildLog(){
  const log=$('log'),turns=$('turns');let last=-1;
  frames.forEach((f,i)=>{
    if(f.t!==last){last=f.t;const name=f.t?'Turn '+f.t+(f.a?' (you)':' (opponent)'):'Opening hands';
      const li=el('li','turn',name);li.onclick=()=>go(i);log.append(li);entries.push([i,li]);
      const o=el('option','',name);o.value=i;turns.append(o)}
    (f.e||[]).forEach(([mine,text])=>{const li=el('li',mine?'mine':'their',text);li.onclick=()=>go(i);log.append(li);entries.push([i,li])});
  });
}

// ---- card pictures ----
const key=grp=>{const c=R.cards[grp];return c?c[0]+'|'+(c[2]?'t':'')+c[1]:''};
// Arena and Scryfall can differ in accents and apostrophes (Arana / Ara\u00f1a).
const plain=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/\u2019/g,"'").toLowerCase();
function faceUrl(card,name){
  if(card.image_uris)return card.image_uris.normal;
  const fs=card.card_faces||[],f=fs.find(x=>plain(x.name)===plain(name))||fs[0];
  return f&&f.image_uris?f.image_uris.normal:'';
}
async function ask(list){
  const found={};
  for(let i=0;i<list.length;i+=75){
    if(i)await new Promise(r=>setTimeout(r,600));
    const res=await fetch('https://api.scryfall.com/cards/collection',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({identifiers:list.slice(i,i+75).map(x=>x.id)})});
    if(!res.ok)throw new Error(res.status);
    const cards=(await res.json()).data;
    for(const x of list.slice(i,i+75)){
      const c=cards.find(c=>(!x.id.set||c.set===x.id.set)&&plain(c.name).split(' // ').concat(plain(c.name)).includes(plain(x.name)));
      if(c&&faceUrl(c,x.name))found[x.key]=faceUrl(c,x.name);
    }
  }
  return found;
}
async function pictures(){
  try{pics=JSON.parse(localStorage.getItem('pics')||'{}')}catch(e){pics={}}
  const want={};
  for(const g in R.cards){const [name,set,tok]=R.cards[g],k=key(g);
    if(!pics[k]&&name)want[k]={key:k,name,id:set?{name,set:(tok?'t':'')+set}:{name}}}
  render();
  try{
    let list=Object.values(want);
    if(list.length){
      Object.assign(pics,await ask(list));
      // Not in that set on Scryfall: any printing will do.
      list=list.filter(x=>!pics[x.key]).map(x=>({...x,id:{name:x.name}}));
      if(list.length){await new Promise(r=>setTimeout(r,600));Object.assign(pics,await ask(list))}
      try{localStorage.setItem('pics',JSON.stringify(pics))}catch(e){}
    }
  }catch(e){$('net').hidden=false}
  render();
}

// ---- drawing ----
function card(grp){
  const c=grp&&R.cards[grp],d=el('div','card'+(grp?'':' hid'));
  if(grp){
    d.append(el('b','',c?c[0]:grp===3||grp===5?'Face-down card':'Card #'+grp),el('span','',c?c[3].replace(/[{}]/g,''):''));
    const url=pics[key(grp)];
    if(url){const im=el('img');im.src=url;im.alt=c[0];im.onerror=()=>im.remove();d.append(im);
      d.onmouseenter=e=>zoom(url,e);d.onmouseleave=()=>$('zoom').hidden=true}
    d.title=url?'':(c?c[0]:'');
  }
  return d;
}
function zoom(url,e){const z=$('zoom');z.src=url;z.hidden=false;
  z.style.left=(e.clientX>innerWidth/2?e.clientX-340:e.clientX+40)+'px';
  z.style.top=Math.max(10,Math.min(e.clientY-200,innerHeight-430))+'px'}
function slot(o,before,kids){
  const [id,grp,pw,tg,fl=0,,cn]=o,ex=[];
  if((fl&T.cre)&&pw!=null)ex.push(el('span','tagline',pw+'/'+(tg??0)));
  if(cn)ex.push(el('span','cnt',Object.entries(cn).map(([k,n])=>k==='Loyalty'?'Loyalty '+n:n+'× '+k).join(', ')));
  const s=el('div','slot'+(fl&T.tap?' tapped':'')+(fl&T.att?' att':fl&T.blk?' blk':'')+(before&&!before.has(id)?' new':''));
  (kids||[]).forEach((k,i)=>{const u=el('div','under');u.style.right=3-18*(i+1)+'px';u.append(card(k[1]));s.append(u)});
  if(kids)s.style.marginRight=18*kids.length+'px';
  s.append(card(grp),...ex);return s;
}
function fit(row){
  const n=row.children.length;if(n<2)return;
  const need=[...row.children].reduce((a,c)=>a+c.offsetWidth+(parseFloat(c.style.marginRight)||0),0),over=need-row.clientWidth;
  if(over>0)[...row.children].slice(1).forEach(c=>c.style.marginLeft=-over/(n-1)+'px');
}
function fill(id,nodes){const r=$(id);r.replaceChildren(...nodes);fit(r)}
function side(cards,prev,lands,others){
  const on=new Set(cards.map(c=>c[0])),before=prev&&new Set(prev.map(c=>c[0])),kids={};
  cards.forEach(c=>{if(c[5]&&on.has(c[5]))(kids[c[5]]=kids[c[5]]||[]).push(c)});
  const top=cards.filter(c=>!(c[5]&&on.has(c[5]))),isLand=c=>(c[4]&T.land)&&!(c[4]&T.cre);
  const draw=c=>slot(c,before,kids[c[0]]);
  fill(lands,top.filter(isLand).sort((a,b)=>a[1]-b[1]).map(draw));fill(others,top.filter(c=>!isLand(c)).map(draw));
}
function bar(id,name,f,i,prev,on){
  const b=$(id),life=el('span','life'+(prev&&f.l[i]<prev.l[i]?' down':prev&&f.l[i]>prev.l[i]?' up':''),f.l[i]);
  b.className='bar'+(on?' on':'');
  const gy=i?f.og:f.mg,ex=i?f.ox:f.mx,who=i?"Opponent's ":'Your ';
  const pile=(label,cards)=>{const x=el('button','',label+' '+cards.length);x.onclick=()=>showPile(who+label.toLowerCase(),cards);return x};
  b.replaceChildren(life,el('span','nm',name),el('span','','Hand '+(i?f.oh:f.mh).length),el('span','','Library '+f.n[i]),pile('Graveyard',gy),pile('Exile',ex));
}
function showPile(title,cards){
  pause();$('ptitle').textContent=title;$('pcards').replaceChildren(...(cards.length?cards.map(c=>card(c[1])):[el('span','','Empty')]));$('pile').hidden=false;$('pclose').focus()}
function render(){
  if(!R)return;const f=frames[at],p=at?frames[at-1]:null;
  bar('obar',R.opp?R.opp.split('#')[0]:'Opponent',f,1,p,f.t&&!f.a);bar('mbar','You',f,0,p,f.t&&f.a);
  fill('ohand',f.oh.map(g=>{const s=el('div','slot');s.append(card(g));return s}));
  side(f.ob,p&&p.ob,'olands','others');side(f.mb,p&&p.mb,'mlands','mothers');
  fill('mhand',f.mh.map(c=>slot([c[0],c[1]],p&&new Set(p.mh.map(x=>x[0])))));
  $('sitems').replaceChildren(...f.st.slice(0,3).map(([,g,ab,mine])=>{const d=el('div','it');d.append(card(g),el('div','',(mine?'Yours':'Theirs')+(ab?', ability':'')));return d}));
  $('sh').textContent=f.st.length?'Stack ('+f.st.length+')':'Stack (empty)';
  $('pos').textContent=(f.t?'Turn '+f.t+(phase(f.p)?', '+phase(f.p).toLowerCase():''):'Opening hands')+' · '+(at+1)+' of '+frames.length;
  $('seek').value=at;
  let now=null;entries.forEach(([i,li])=>{li.classList.toggle('done',i<=at);li.classList.toggle('now',i===at);if(i<=at)now=li});
  if(now)now.scrollIntoView({block:'nearest'});
  let t=0;for(const o of $('turns').options)if(+o.value<=at)t=o.index;$('turns').selectedIndex=t;
}
function go(i){at=Math.max(0,Math.min(frames.length-1,i));$('zoom').hidden=true;render()}
function pause(){clearTimeout(timer);timer=null;$('play').textContent='Play'}
function tick(){if(at>=frames.length-1)return pause();go(at+1);timer=setTimeout(tick,+$('speed').value)}
function toggle(){if(timer)return pause();if(at>=frames.length-1)go(0);$('play').textContent='Pause';timer=setTimeout(tick,400)}
const step=d=>{pause();go(at+d)};
$('prev').onclick=()=>step(-1);$('next').onclick=()=>step(1);$('play').onclick=toggle;
$('seek').oninput=e=>{pause();go(+e.target.value)};$('turns').onchange=e=>{pause();go(+e.target.value)};
$('pclose').onclick=()=>$('pile').hidden=true;
addEventListener('keydown',e=>{
  if(e.key==='Escape')$('pile').hidden=true;
  if(!R||/SELECT|INPUT|BUTTON/.test(e.target.tagName)&&(e.key===' '||e.target.tagName!=='BUTTON'))return;
  if(e.key==='ArrowRight')step(1);else if(e.key==='ArrowLeft')step(-1);else if(e.key===' '){e.preventDefault();toggle()}});
addEventListener('resize',render);addEventListener('hashchange',()=>location.reload());
open_();
"""

BODY = """
<header class="app"><a href="dashboard.html">Back to stats</a><h1 id="title">Replay</h1><span class="res" id="res"></span></header>
<div id="msg" hidden></div>
<main id="board" class="app"><div class="bar" id="obar"></div><div class="row back" id="ohand"></div><div class="row" id="olands"></div>
<div class="row" id="others"></div><div class="mid"></div><div class="row" id="mothers"></div><div class="row" id="mlands"></div>
<div class="bar" id="mbar"></div><div class="row" id="mhand"></div></main>
<aside class="app"><div id="stack"><h2 id="sh">Stack</h2><div class="in" id="sitems"></div></div><h2>Play by play</h2><ul id="log"></ul>
<div class="fan"><span id="net" hidden>Card pictures need an internet connection. </span>Card pictures from Scryfall. %s</div></aside>
<footer class="app"><button id="prev" aria-label="Back one step">Back</button><button id="play">Play</button>
<button id="next" aria-label="Forward one step">Next</button><select id="turns" aria-label="Jump to turn"></select>
<input type="range" id="seek" min="0" value="0" aria-label="Position in the game"><span id="pos"></span>
<select id="speed" aria-label="Speed"><option value="2400">Slow</option><option value="1300" selected>Normal</option><option value="600">Fast</option></select></footer>
<img id="zoom" alt="" hidden><div id="pile" role="dialog" aria-labelledby="ptitle" hidden><h1 id="ptitle"></h1><button id="pclose">Close</button><div class="in" id="pcards"></div></div>
"""


def render() -> str:
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>Replay</title><style>{CSS}</style></head>\n'
            f'<body>{BODY % html.escape(FAN_NOTICE)}<script>{JS}</script></body></html>\n')
