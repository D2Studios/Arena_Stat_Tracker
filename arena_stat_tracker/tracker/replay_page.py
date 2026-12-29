"""The replay viewer: one HTML page that plays any replay saved by ``replays.py``.

``replay.html#<match id>-<game>`` loads ``replays/<match id>-<game>.js`` from beside it. Card pictures
come from Scryfall, asked for by card name and set when a replay is opened. Without a connection
cards are drawn as plain tiles with their name and cost.
"""

from __future__ import annotations

import html

from . import FAN_NOTICE
from .settings_page import SAVED_JS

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
.slot .tagline{right:6px}.slot .cnt{left:6px}.slot.tapped{--up:calc((var(--h) - var(--w))/2)}.slot .tagline,.slot .cnt{bottom:calc(var(--up,0px) + 3px)}
.slot .tagline+.cnt{bottom:calc(var(--up,0px) + 26px)}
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
#vid{position:fixed;inset:0;background:#0d121bcc;z-index:15;display:flex;align-items:center;justify-content:center}
#vid .panel{background:#151c28;border:1px solid #2d3a50;border-radius:12px;padding:22px 24px;width:440px;display:flex;flex-direction:column;gap:12px}
#vid h1{font-size:18px;margin:0;color:#fff}#vid p{margin:0;color:#aab4c3}#vid label{display:flex;justify-content:space-between;align-items:center;gap:12px}
#vid select,#vid input:not([type=checkbox]),#vid button{background:#1d2a3f;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:7px 10px;font:inherit;width:230px}
#vid .chk{justify-content:flex-start}#vid .btns{display:flex;gap:10px}#vid .btns button{width:auto;cursor:pointer;padding:8px 16px}
#vid #vmake{background:#4c8dff;color:#0d121b;font-weight:600}#vid #vmake:disabled{opacity:.5}#vlen,#vstatus{color:#aab4c3;font-size:13px}
#msg{grid-column:1/3;padding:60px;text-align:center;color:#aab4c3}
.fan{color:#8d98aa;font-size:11px;padding:6px 14px;border-top:1px solid #1e2736}
[hidden]{display:none!important}
"""

JS = r"""
const $=id=>document.getElementById(id),T={tap:1,sick:2,att:4,blk:8,tok:16,cre:32,land:64};
const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e};
let R=null,ready=null,frames=[],at=0,timer=null,pics={},entries=[];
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
  const id=location.hash.slice(1).split('&')[0];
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
  $('seek').max=frames.length-1;buildLog();go(frames[1]&&!frames[0].mh.length&&frames[1].mh.length?1:0);ready=pictures();
  // A highlight's link says where to start, and for Save video also where to stop.
  const q=new URLSearchParams(location.hash.split('&').slice(1).join('&'));
  if(q.has('from'))go(Math.max(0,turnStart(+q.get('from'))));
  if(q.has('to')){openVideo();$('vfrom').value=q.get('from');$('vto').value=q.get('to');$('vspeed').value=q.get('speed')||'1300';
    for(const [id,back] of [['vfrom',0],['vto',$('vto').options.length-1],['vspeed',1]])if($(id).selectedIndex<0)$(id).selectedIndex=back;
    $('vtext').value=(q.get('title')||'').slice(0,40);vinfo()}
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
    if(url){const im=el('img');im.crossOrigin='anonymous';im.src=url;im.alt=c[0];im.onerror=()=>im.remove();d.append(im);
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
function split(cards){ // lands, everything else, and what is attached to each card
  const on=new Set(cards.map(c=>c[0])),kids={};
  cards.forEach(c=>{if(c[5]&&on.has(c[5]))(kids[c[5]]=kids[c[5]]||[]).push(c)});
  const top=cards.filter(c=>!(c[5]&&on.has(c[5]))),isLand=c=>(c[4]&T.land)&&!(c[4]&T.cre);
  return {kids,lands:top.filter(isLand).sort((a,b)=>a[1]-b[1]),others:top.filter(c=>!isLand(c))};
}
function side(cards,prev,lands,others){
  const before=prev&&new Set(prev.map(c=>c[0])),g=split(cards),draw=c=>slot(c,before,g.kids[c[0]]);
  fill(lands,g.lands.map(draw));fill(others,g.others.map(draw));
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

// ---- save as a video ----
// The board is drawn on a canvas and turned into a video by the browser. Nothing is uploaded.
// Browsers with a video encoder (WebCodecs) make it faster than it plays; the rest record it in real time.
const SHAPES={wide:[1920,1080],tall:[1080,1920]},HOLD=2500,INTRO=2000,FPS=30;
let rec=null;
const turnStart=t=>frames.findIndex(f=>f.t===t),turnEnd=t=>frames.map(f=>f.t).lastIndexOf(t);
function clip(){
  const a=turnStart(+$('vfrom').value),b=turnEnd(+$('vto').value);
  return {from:Math.min(a,b),to:Math.max(a,b),ms:+$('vspeed').value,shape:$('vshape').value,
    title:$('vtext').value.trim(),me:$('vme').value.trim()||'Me',opp:$('vopp').checked&&R.opp?R.opp.split('#')[0]:'Opponent'};
}
const mmss=ms=>{const s=Math.round(ms/1000);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
const lengthOf=c=>(c.title?INTRO:0)+(c.to-c.from+1)*c.ms+HOLD;
const encoding=(W,H)=>({codec:'avc1.640028',width:W,height:H,bitrate:5e6,framerate:FPS,avc:{format:'avc'}});
async function canEncode(W,H){try{return !!window.VideoEncoder&&(await VideoEncoder.isConfigSupported(encoding(W,H))).supported}catch(e){return false}}
async function vinfo(){
  const c=clip(),t='Length: '+mmss(lengthOf(c))+'.';$('vlen').textContent=t;
  if(!await canEncode(...SHAPES[c.shape])&&!$('vid').hidden)$('vlen').textContent=t+' In this browser, making it takes as long as watching it.';
}
function openVideo(){
  pause();
  if(!$('vfrom').options.length){
    [...new Set(frames.map(f=>f.t))].forEach(t=>['vfrom','vto'].forEach(id=>{const o=el('option','',t?'Turn '+t:'Opening hands');o.value=t;$(id).append(o)}));
    $('vto').selectedIndex=$('vto').options.length-1;$('vme').value=R.me?R.me.split('#')[0]:'';
  }
  $('vstatus').textContent='';$('vid').hidden=false;vinfo();$('vfrom').focus();
}
function say(text,c){ // the play-by-play as someone else would read it
  return text.replace(/^You (play|cast|draw|create|gain|lose|discard|mill|sacrifice) /,(_,v)=>c.me+' '+v+'s ')
    .replace(/^Opponent (?=(play|cast|draw|create|gain|lose|discard|mill|sacrifice)s )/,()=>c.opp+' ')
    .replace(/ damage to you$/,()=>' damage to '+c.me).replace(/ damage to opponent$/,()=>' damage to '+c.opp);
}
async function loadPictures(c){
  const urls=new Set();
  for(let i=c.from;i<=c.to;i++)for(const k of ['mb','ob','mh','st'])for(const x of frames[i][k])if(pics[key(x[1])])urls.add(pics[key(x[1])]);
  const out={};
  await Promise.all([...urls].map(u=>new Promise(done=>{const im=new Image();im.crossOrigin='anonymous';
    im.onload=()=>{out[u]=im;done()};im.onerror=done;im.src=u})));
  return out;
}
function paint(x,W,H,i,c,imgs){
  const f=frames[i],p=i>c.from?frames[i-1]:null,tall=H>W,font=(px,b)=>x.font=(b?'700 ':'400 ')+px+'px "Segoe UI",Inter,system-ui,sans-serif';
  const text=(t,X,Y,px,color,b,max)=>{font(px,b);x.fillStyle=color;x.textBaseline='middle';
    if(max&&x.measureText(t).width>max){while(t&&x.measureText(t+'\u2026').width>max)t=t.slice(0,-1);t+='\u2026'}x.fillText(t,X,Y);return x.measureText(t).width};
  const box=(X,Y,w,h,r,color)=>{x.beginPath();x.roundRect(X,Y,w,h,r);x.fillStyle=color;x.fill()};
  x.fillStyle='#111824';x.fillRect(0,0,W,H);
  const BW=tall?W:W-440,head=tall?84:62,barH=tall?66:52,foot=tall?330:34,h=Math.floor((H-head-foot-2*barH-44)/5),w=Math.round(h*.716),h0=h,w0=w;
  // one card, centred on X,Y
  const face=(grp,X,Y,o,ring,q=1)=>{
    const cd=R.cards[grp],im=imgs[pics[key(grp)]];
    x.save();x.translate(X,Y);x.scale(q,q);if(o&&(o[4]&T.tap))x.rotate(Math.PI/2);
    if(ring)box(-w/2-5,-h/2-5,w+10,h+10,w*.07,ring);
    x.beginPath();x.roundRect(-w/2,-h/2,w,h,w*.05);x.save();x.clip();
    if(im)x.drawImage(im,-w/2,-h/2,w,h);else{x.fillStyle='#26324a';x.fillRect(-w/2,-h/2,w,h);text(cd?cd[0]:'Face-down card',-w/2+8,-h/2+20,15,'#e6ebf2',true,w-16)}
    x.restore();x.restore();
  };
  // a full row first gets smaller cards, then overlaps them with the numbers on the side that still shows
  const row=(cards,Y,kids,before)=>{
    const room=BW-40,full=cards.reduce((a,o)=>a+((o[4]||0)&T.tap?h0:w0)+10+(kids[o[0]]||[]).length*20,0),q=Math.max(.65,Math.min(1,room/full)),w=w0*q,h=h0*q;
    const wide=o=>((o[4]||0)&T.tap?h:w)+10+(kids[o[0]]||[]).length*20,total=cards.reduce((a,o)=>a+wide(o),0);
    const cut=total>room&&cards.length>1?(total-room)/(cards.length-1):0;
    let X=(BW-Math.min(total,room))/2;
    for(const o of cards){
      const fl=o[4]||0,tapped=fl&T.tap,cw=tapped?h:w,k=kids[o[0]]||[],cx=X+5+cw/2,low=(tapped?w:h)/2;
      k.slice().reverse().forEach((a,n)=>face(a[1],X+5+cw-w/2+20*(k.length-n),Y,null,'',q));
      face(o[1],cx,Y,o,fl&T.att?'#ff8a7a':fl&T.blk?'#7fb0ff':before&&!before.has(o[0])?'#ffd479':'',q);
      const tag=(t,right,color,up=0)=>{font(tall?26:20,true);const tw=x.measureText(t).width+14,th=tall?34:27;
        const tx=right?cx+cw/2-tw-3:cx-cw/2+3,ty=Y+low-(th+3)*(up+1);box(tx,ty,tw,th,6,'#0d121bee');text(t,tx+7,ty+th/2+1,tall?26:20,color,true)};
      const pt=(fl&T.cre)&&o[2]!=null;
      if(o[6])tag(Object.entries(o[6]).map(([n,v])=>n==='Loyalty'?'\u2726 '+v:v+'\u00d7 '+n).join(', '),false,'#ffd479',pt&&(cut||cw<190)?1:0);
      if(pt)tag(o[2]+'/'+(o[3]??0),!cut,'#fff');
      X+=wide(o)-cut;
    }
  };
  // header
  const turn=f.t?'Turn '+f.t:'Opening hands';
  text(c.me+' vs '+c.opp,24,head/2,tall?38:30,'#fff',true,BW-(tall?320:360));
  font(tall?32:26,true);text(turn,BW-24-x.measureText(turn).width,head/2,tall?32:26,'#ffd479',true);
  const bar=(name,i2,Y,on)=>{
    const px=tall?30:24,down=p&&f.l[i2]<p.l[i2],up=p&&f.l[i2]>p.l[i2];font(tall?44:36,true);
    const lw=Math.max(tall?92:74,x.measureText(f.l[i2]).width+28);box(24,Y+4,lw,barH-8,10,down?'#8f342d':up?'#23704e':'#1d2a3f');
    const tw=x.measureText(f.l[i2]).width;text(f.l[i2],24+(lw-tw)/2,Y+barH/2+1,tall?44:36,'#fff',true);
    const nw=text(name,24+lw+18,Y+barH/2,px,on?'#ffd479':'#e6ebf2',true,BW*.4);
    text('Hand '+(i2?f.oh:f.mh).length+'   Library '+f.n[i2]+'   Graveyard '+(i2?f.og:f.mg).length,24+lw+18+nw+28,Y+barH/2,px*.85,'#aab4c3');
  };
  const ids=a=>a&&new Set(a.map(o=>o[0])),them=split(f.ob),us=split(f.mb);let Y=head;
  bar(c.opp,1,Y,f.t&&!f.a);Y+=barH+6;
  row(them.lands,Y+h/2,them.kids,ids(p&&p.ob));Y+=h+6;row(them.others,Y+h/2,them.kids,ids(p&&p.ob));Y+=h+7;
  x.fillStyle='#2d3a50';x.fillRect(24,Y,BW-48,2);Y+=9;
  row(us.others,Y+h/2,us.kids,ids(p&&p.mb));Y+=h+6;row(us.lands,Y+h/2,us.kids,ids(p&&p.mb));Y+=h+4;
  bar(c.me,0,Y,f.t&&f.a);Y+=barH+6;
  row(f.mh.map(o=>[o[0],o[1]]),Y+h/2,{},ids(p&&p.mh));Y+=h;
  // what happened, newest last
  const said=[];for(let n=i;n>=c.from&&said.length<30;n--)(frames[n].e||[]).slice().reverse().forEach(e=>said.push([n===i,e[0],say(e[1],c)]));
  const px=tall?34:22,lh=tall?50:36,LX=tall?24:BW+20,LW=W-LX-20,top=tall?H-foot+12:300,n=tall?5:Math.floor((H-top-50)/lh);
  if(!tall){x.fillStyle='#0d121b';x.fillRect(BW,0,W-BW,H);text('Stack'+(f.st.length?' ('+f.st.length+')':''),LX,30,20,'#8d98aa')}
  if(!tall)f.st.slice(0,3).forEach((s,k)=>{x.save();const q=.82*180/h;x.translate(LX+70+k*135,150);x.scale(q,q);face(s[1],0,0,null);x.restore()});
  const wrap=(t,b)=>{font(px,b);const out=[''];for(const w of t.split(' ')){const s=(out.at(-1)+' '+w).trim();
    if(out.at(-1)&&x.measureText(s).width>LW-20)out.push(w);else out[out.length-1]=s}return out};
  const show=[];let used=0;
  for(const [now,mine,t] of said){const ls=wrap(t,now);if(used+ls.length>n)break;used+=ls.length;show.unshift([now,mine,ls])}
  let y=top;
  for(const [now,mine,ls] of show){const bh=lh*ls.length;if(now)box(LX-6,y+2,LW+12,bh-4,8,'#1d2a3f');
    x.fillStyle=mine?'#4c8dff':'#ff8a7a';x.fillRect(LX,y+8,4,bh-16);ls.forEach((t,k)=>text(t,LX+14,y+lh*k+lh/2,px,now?'#fff':'#aab4c3',now,LW-20));y+=bh}
  text('Arena Stat Tracker. Unofficial Fan Content, \u00a9Wizards of the Coast.',tall?24:24,H-(tall?28:18),tall?22:16,'#8d98aa',false,BW-48);
}
function ending(x,W,H){
  const t={win:'WIN',loss:'LOSS',draw:'DRAW'}[R.result];if(!t)return;
  x.fillStyle='#0d121bb0';x.fillRect(0,0,W,H);x.textAlign='center';x.textBaseline='middle';x.font='700 '+Math.round(W/8)+'px "Segoe UI",Inter,system-ui,sans-serif';
  x.fillStyle=R.result==='win'?'#5fd39a':R.result==='loss'?'#ff8a7a':'#fff';x.fillText(t,W/2,H/2);x.textAlign='start';
}
function opening(x,W,H,title){
  x.fillStyle='#0d121bc8';x.fillRect(0,0,W,H);x.textAlign='center';x.textBaseline='middle';
  let px=Math.round(W/11),lines;
  do{x.font='700 '+px+'px "Segoe UI",Inter,system-ui,sans-serif';lines=[''];
    for(const w of title.split(/\s+/)){const s=(lines.at(-1)+' '+w).trim();if(lines.at(-1)&&x.measureText(s).width>W*.86)lines.push(w);else lines[lines.length-1]=s}
    px-=6}while(px>30&&(lines.length>3||lines.some(l=>x.measureText(l).width>W*.86)));
  x.fillStyle='#ffd479';lines.forEach((l,k)=>x.fillText(l,W/2,H/2+(k-(lines.length-1)/2)*(px+6)*1.2));x.textAlign='start';
}
// Wraps encoded H.264 frames in an MP4 file: one video track, one chunk, index first so it can start playing at once.
function mp4(samples,config,W,H){
  const u8=(...a)=>a,u16=n=>[n>>8&255,n&255],u32=n=>[n>>>24,n>>>16&255,n>>>8&255,n&255],str=t=>[...t].map(c=>c.charCodeAt(0)),zero=n=>Array(n).fill(0);
  const box=(type,...parts)=>{const b=parts.flat();return [...u32(b.length+8),...str(type),...b]},full=(type,flags,...parts)=>box(type,u32(flags),...parts);
  const n=samples.length,tick=512,scale=FPS*tick,length=n*tick,matrix=[1,0,0,0,1,0,0,0,0x4000].flatMap((v,k)=>u32(k===8?0x40000000:v*65536));
  const list=(items,f)=>[u32(items.length),items.flatMap(f)],keys=samples.flatMap((s,k)=>s.key?[k+1]:[]),shift=samples.map((s,k)=>s.at-k);
  const moov=at=>box('moov',
    full('mvhd',0,zero(8),u32(scale),u32(length),u32(65536),u16(256),zero(10),matrix,zero(24),u32(2)),
    box('trak',full('tkhd',3,zero(8),u32(1),zero(4),u32(length),zero(16),matrix,u32(W*65536),u32(H*65536)),
      box('mdia',full('mdhd',0,zero(8),u32(scale),u32(length),u16(0x55c4),u16(0)),
        full('hdlr',0,zero(4),str('vide'),zero(12),str('Video'),u8(0)),
        box('minf',full('vmhd',1,zero(8)),box('dinf',full('dref',0,u32(1),full('url ',1))),
          box('stbl',full('stsd',0,u32(1),box('avc1',zero(6),u16(1),zero(16),u16(W),u16(H),u32(0x480000),u32(0x480000),zero(4),u16(1),zero(32),u16(24),u16(65535),
              box('avcC',[...config]))),
            full('stts',0,u32(1),u32(n),u32(tick)),
            shift.some(Boolean)?full('ctts',1<<24,...list(shift,d=>[...u32(1),...u32(d*tick)])):[],
            full('stss',0,...list(keys,u32)),full('stsc',0,u32(1),u32(1),u32(n),u32(1)),
            full('stsz',0,u32(0),...list(samples,s=>u32(s.data.length))),full('stco',0,u32(1),u32(at)))))));
  const top=box('ftyp',str('isom'),u32(512),str('isomiso2avc1mp41')),head=top.length+moov(0).length+8,size=samples.reduce((a,s)=>a+s.data.length,0);
  return new Blob([new Uint8Array([...top,...moov(head),...u32(size+8),...str('mdat')]),...samples.map(s=>s.data)],{type:'video/mp4'});
}
// Both take draw(ms), which paints the canvas as it looks at that moment, and give back the file (null if stopped).
async function encodeVideo(canvas,draw,total,job){
  const W=canvas.width,H=canvas.height,frames=Math.ceil(total*FPS/1000),samples=[];let config=null,failed=null,wake=null;
  const enc=new VideoEncoder({error:e=>{failed=e;if(wake)wake()},output:(chunk,meta)=>{
    if(meta&&meta.decoderConfig&&meta.decoderConfig.description&&!config){const d=meta.decoderConfig.description;config=ArrayBuffer.isView(d)?new Uint8Array(d.buffer,d.byteOffset,d.byteLength).slice():new Uint8Array(d).slice()}
    const data=new Uint8Array(chunk.byteLength);chunk.copyTo(data);samples.push({data,key:chunk.type==='key',at:Math.round(chunk.timestamp*FPS/1e6)})}});
  enc.ondequeue=()=>{if(wake)wake()};
  try{
    enc.configure(encoding(W,H));
    for(let k=0;k<frames;k++){
      while(enc.encodeQueueSize>7&&!failed)await new Promise(done=>{wake=done});
      if(failed)throw failed;
      if(job.stop)return null;
      draw(k*1000/FPS);
      const f=new VideoFrame(canvas,{timestamp:Math.round(k*1e6/FPS),duration:Math.round(1e6/FPS)});
      enc.encode(f,{keyFrame:k%(FPS*5)===0});f.close();
      if(k%15===0)$('vstatus').textContent='Making the video: '+Math.round(k/frames*100)+'%';
    }
    await enc.flush();
    if(failed||!config)throw failed||new Error('no video came back');
    return job.stop?null:mp4(samples,config,W,H);
  }finally{if(enc.state!=='closed')enc.close()}
}
async function recordVideo(canvas,draw,total,job){
  const type=['video/mp4;codecs=avc1.640028','video/mp4','video/webm;codecs=vp9','video/webm'].find(t=>window.MediaRecorder&&MediaRecorder.isTypeSupported(t));
  if(!type)throw new Error('this browser can\'t make videos. Open this page in Chrome or Edge.');
  const r=new MediaRecorder(canvas.captureStream(FPS),{mimeType:type,videoBitsPerSecond:5e6}),chunks=[];
  r.ondataavailable=e=>e.data.size&&chunks.push(e.data);
  draw(0);r.start(1000);const t0=performance.now();
  await new Promise(done=>{const timer=setInterval(()=>{const ms=performance.now()-t0;
    if(job.stop||ms>=total){clearInterval(timer);return done()}
    draw(ms);$('vstatus').textContent='Making the video: '+mmss(ms)+' of '+mmss(total)+'. Keep this tab open and in front.'},33)});
  await new Promise(done=>{r.onstop=done;r.stop()});
  return job.stop?null:new Blob(chunks,{type});
}
async function makeVideo(){
  const c=clip(),[W,H]=SHAPES[c.shape],job=rec={stop:false};
  $('vmake').disabled=true;$('vstatus').textContent='Loading card pictures...';
  try{
    await ready;
    const imgs=await loadPictures(c),canvas=el('canvas'),still=el('canvas');canvas.width=still.width=W;canvas.height=still.height=H;
    const x=canvas.getContext('2d'),sx=still.getContext('2d'),total=lengthOf(c),intro=c.title?INTRO:0;
    sx.imageSmoothingQuality='high';
    let shown=-1;
    const draw=ms=>{
      const at=ms-intro,n=Math.max(0,Math.min(c.to-c.from,Math.floor(at/c.ms))),end=at>=(c.to-c.from+1)*c.ms&&c.to===frames.length-1,k=at<0?-3:end?-2:n;
      if(k!==shown){shown=k;paint(sx,W,H,c.from+n,c,imgs);if(at<0)opening(sx,W,H,c.title);else if(end)ending(sx,W,H)}
      x.drawImage(still,0,0);x.fillStyle='#4c8dff';x.fillRect(0,H-6,W*Math.min(1,ms/total),6); // a recorder needs something moving
    };
    let blob;
    if(await canEncode(W,H)){
      try{blob=await encodeVideo(canvas,draw,total,job)}
      catch(e){console.warn('Encoding failed, recording instead',e);shown=-1;blob=await recordVideo(canvas,draw,total,job)}
    }else blob=await recordVideo(canvas,draw,total,job);
    if(!blob){$('vstatus').textContent='Stopped. Nothing was saved.';return}
    const a=el('a'),url=URL.createObjectURL(blob);
    a.href=url;a.download='arena-replay-'+new Date(R.ms||Date.now()).toISOString().slice(0,10)+(c.shape==='tall'?'-tall':'')+(blob.type.includes('mp4')?'.mp4':'.webm');
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
    $('vstatus').textContent=savedText(a.download,' ('+(blob.size/1e6).toFixed(1)+' MB)');
  }catch(e){$('vstatus').textContent='The video could not be made: '+e.message}
  finally{$('vmake').disabled=false;rec=null}
}
function closeVideo(){if(rec)rec.stop=true;$('vid').hidden=true}
const step=d=>{pause();go(at+d)};
$('prev').onclick=()=>step(-1);$('next').onclick=()=>step(1);$('play').onclick=toggle;
$('seek').oninput=e=>{pause();go(+e.target.value)};$('turns').onchange=e=>{pause();go(+e.target.value)};
$('video').onclick=openVideo;$('vmake').onclick=makeVideo;$('vclose').onclick=closeVideo;
['vfrom','vto','vspeed','vshape'].forEach(id=>$(id).onchange=vinfo);$('vtext').oninput=vinfo;
$('pclose').onclick=()=>$('pile').hidden=true;
addEventListener('keydown',e=>{
  if(e.key==='Escape'){$('pile').hidden=true;closeVideo()}
  if(!$('vid').hidden)return;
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
<select id="speed" aria-label="Speed"><option value="2400">Slow</option><option value="1300" selected>Normal</option><option value="600">Fast</option></select>
<button id="video">Save video</button></footer>
<div id="vid" role="dialog" aria-labelledby="vtitle" hidden><div class="panel"><h1 id="vtitle">Save as a video</h1>
<p>Makes a video file you can post anywhere. It is made on your PC and nothing is uploaded.</p>
<label>From <select id="vfrom"></select></label><label>To <select id="vto"></select></label>
<label>Shape <select id="vshape"><option value="wide">Wide (YouTube, Discord)</option><option value="tall">Tall (Shorts, TikTok, Reels)</option></select></label>
<label>Speed <select id="vspeed"><option value="2400">Slow</option><option value="1300" selected>Normal</option><option value="600">Fast</option><option value="300">Very fast</option></select></label>
<label>Opening title <input id="vtext" maxlength="40" placeholder="None"></label>
<label>Your name in the video <input id="vme" maxlength="30"></label>
<label class="chk"><input type="checkbox" id="vopp"> Show the opponent's name</label>
<div id="vlen"></div><div class="btns"><button id="vmake">Make video</button><button id="vclose">Close</button></div><div id="vstatus" role="status"></div></div></div>
<img id="zoom" alt="" crossorigin="anonymous" hidden><div id="pile" role="dialog" aria-labelledby="ptitle" hidden><h1 id="ptitle"></h1><button id="pclose">Close</button><div class="in" id="pcards"></div></div>
"""


def render() -> str:
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>Replay</title><style>{CSS}</style></head>\n'
            f'<body>{BODY % html.escape(FAN_NOTICE)}<script>{SAVED_JS}{JS}</script></body></html>\n')
