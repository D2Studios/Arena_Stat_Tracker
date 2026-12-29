"""What-if: swap cards in a deck and see how its land, color and curve odds change.

The odds are exact card-drawing math (no simulation, no win rate): how often the deck finds its
lands on time, and how often each spell can be cast on the turn it costs. The page works them out in
the browser, so a swap shows at once. Every card Arena knows can be added; their names, costs and the
colors lands make come from Arena's own card file (``tracker\\whatif-cards.js``, next to the page).
"""

from __future__ import annotations

import html
import json
import os
import re
import sqlite3
from typing import Optional

from .. import paths
from ..cards import Card, CardDB
from .stats import _deck_label, _g1_hashes

MAX_DECKS = 40
CARDS_FILE = "whatif-cards.js"
BASICS = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}

E = html.escape


def land_colors(card: Card, text: str) -> str:
    """The colors of mana a land can make ("WU"), from its basic land types and rules text.

    A land that fetches a basic counts as every color. Entering tapped and conditions aren't looked at.
    """
    got = {BASICS[s] for s in card.subtypes if s in BASICS}
    if card.name in BASICS:
        got.add(BASICS[card.name])
    for add in re.findall(r"\bAdd ([^.]*)", text):
        if re.search(r"any (one )?(color|type)|chosen color|that color|in any combination of colors", add):
            return "WUBRG"
        for sym in re.findall(r"\{([^}]*)\}", add):
            got |= set(sym) & set("WUBRG")
    if re.search(r"[Ss]earch your library for (a|up to \w+) basic", text):
        return "WUBRG"
    return "".join(c for c in "WUBRG" if c in got)


def _entry(card: Card, cards: CardDB) -> list:
    """[name, cost] for a spell, [name, "", colors] for a land."""
    if card.is_land:
        return [card.name, "", land_colors(card, cards.rules_text(card.grp_id))]
    return [card.name, card.mana_cost]


def deck_data(conn: sqlite3.Connection, rows: list[dict], cards: Optional[CardDB] = None) -> dict:
    """Each deck's latest main deck, most recently played first: [{deck, cards: [[copies, name, cost(, colors)]]}]."""
    if cards is None:
        try:
            cards = CardDB.auto(use_scryfall=False)
        except Exception:
            cards = None
    if cards is None or not cards.arena_db_path:
        return {"decks": [], "missing": True}
    g1 = _g1_hashes(conn)
    latest: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: -(r["started_ms"] or 0)):
        dh = g1.get(r["match_id"]) or r["deck_hash"]
        if dh:
            latest.setdefault(_deck_label(r), dh)
    out = []
    for deck, dh in list(latest.items())[:MAX_DECKS]:
        row = conn.execute("SELECT cards_json FROM decks WHERE deck_hash = ?", (dh,)).fetchone()
        lst: dict[str, list] = {}
        unknown = 0
        for grp, n in (json.loads(row[0]) if row and row[0] else {}).items():
            try:
                c = cards.get(int(grp))
            except Exception:           # Arena is updating its card file
                c = None
            if not c:
                unknown += n
                continue
            if c.name in lst:           # another printing of the same card
                lst[c.name][0] += n
            else:
                lst[c.name] = [n] + _entry(c, cards)
        if lst:
            out.append({"deck": deck, "cards": sorted(lst.values(), key=lambda x: x[1]), "unknown": unknown})
    return {"decks": out, "missing": False}


def write_cards(folder: str, cards: Optional[CardDB] = None) -> bool:
    """Write every card the page can add, unless it's already there for this Arena card file."""
    try:
        cards = cards or CardDB.auto(use_scryfall=False)
        if not cards.arena_db_path:
            return False
        path = os.path.join(folder, CARDS_FILE)
        stamp = f"// {os.path.basename(cards.arena_db_path)} {int(os.path.getmtime(cards.arena_db_path))} v1\n"
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                if fh.readline() == stamp:
                    return True
        rows = sorted(_entry(c, cards) for c in cards.playable())
        if not rows:
            return False
        with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as fh:
            fh.write(stamp + "window.ARENA_CARDS=" + json.dumps(rows, separators=(",", ":"), ensure_ascii=False) + ";\n")
        paths.replace_file(path + ".tmp", path)
        return True
    except (OSError, sqlite3.Error):        # Arena is updating its card file; the next build tries again
        return False


CSS = """
.wi{display:flex;flex-wrap:wrap;gap:18px;align-items:flex-start}.wi>.card{flex:1 1 330px}.wi>.wiout{flex:2 1 460px;display:flex;flex-direction:column;gap:18px;min-width:0}
.wibar{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.wibar select,.wiadd input{background:#0d121b;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:9px 10px;font:inherit;max-width:100%}
.wiadd{position:relative}.wiadd input{width:100%}.wi :focus-visible,.wibar :focus-visible{outline:2px solid #7fb0ff}
.wihits{position:absolute;z-index:2;left:0;right:0;top:100%;background:#1d2636;border:1px solid #2d3a50;border-radius:8px;margin-top:4px;overflow:hidden}
.wihits button{all:unset;box-sizing:border-box;display:flex;justify-content:space-between;gap:10px;width:100%;padding:9px 12px;cursor:pointer}
.wihits button:hover,.wihits button:focus{background:#2d3a50}
.wilist h3{margin:12px 0 4px;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#8d98aa;font-weight:500}
.wic{display:flex;align-items:center;gap:8px;padding:3px 0}.wic .n{flex:1;min-width:0;overflow-wrap:anywhere}.wic .q{width:22px;text-align:center;font-weight:600}
.wic button{background:#1d2a3f;color:#e6ebf2;border:1px solid #2d3a50;border-radius:6px;width:28px;height:28px;font:inherit;cursor:pointer}
.wic.up .q{color:#5fd39a}.wic.down .q{color:#ff8a7a}
.wiout td b{color:#fff}.wiout th{white-space:normal}
"""

# The math alone, so it can be tested without a page. Plain strings, not f-strings.
MATH = r"""
const WI=(()=>{
const LF=[0];const lf=n=>{for(let i=LF.length;i<=n;i++)LF.push(LF[i-1]+Math.log(i));return LF[n]};
const ch=(n,k)=>k<0||k>n?0:Math.exp(lf(n)-lf(k)-lf(n-k));
// Chance that `seen` cards of N hold at least lo and at most hi of the K wanted ones.
const between=(N,K,seen,lo,hi)=>{seen=Math.min(seen,N);let p=0;for(let k=Math.max(0,lo);k<=Math.min(hi,K,seen);k++)p+=ch(K,k)*ch(N-K,seen-k);return Math.min(1,p/ch(N,seen))};
const COL='WUBRG',mask=s=>[...s].reduce((m,c)=>COL.includes(c)?m|1<<COL.indexOf(c):m,0);
// {2}{W}{U/B} -> mana value and one color mask per colored symbol. A symbol that can be paid
// without its color ({2/W}, {W/P}) asks for no color.
const cost=t=>{let mv=0;const pips=[];for(const [,s] of (t||'').matchAll(/\{([^}]*)\}/g)){
  if(/^\d+$/.test(s))mv+=+s;else if(/^[XYZ]$/.test(s))continue;else{mv+=/^2\//.test(s)?2:1;const m=mask(s);if(m&&!/[2P]/.test(s))pips.push(m)}}return{mv,pips}};
// lands: [[color mask, copies]]. Chance that `seen` cards of N include `need` lands that pay every pip
// (Hall's theorem: for each set of pips, enough lands make one of their colors).
const castable=(N,lands,pips,need,seen)=>{
  seen=Math.min(seen,N);const all=pips.reduce((a,b)=>a|b,0);
  let sets=new Set();for(const p of pips){for(const s of [...sets])sets.add(s|p);sets.add(p)}
  sets=[...sets].map(s=>[s,pips.filter(p=>(p&~s)===0).length]);
  const groups=new Map();let L=0;for(const [m,n] of lands){groups.set(m&all,(groups.get(m&all)||0)+n);L+=n}
  let st=new Map([[Array(sets.length+1).fill(0).join(),1]]);
  for(const [m,n] of groups){const nx=new Map();for(const [key,w] of st){const v=key.split(',').map(Number);
    for(let k=0;k<=n&&v[0]+k<=seen;k++){const u=[v[0]+k,...sets.map(([s,q],i)=>Math.min(q,v[i+1]+(m&s?k:0)))].join();nx.set(u,(nx.get(u)||0)+w*ch(n,k))}}st=nx}
  let p=0;for(const [key,w] of st){const v=key.split(',').map(Number);if(v[0]>=need&&sets.every(([,q],i)=>v[i+1]>=q))p+=w*ch(N-L,seen-v[0])}
  return Math.min(1,p/ch(N,seen))};
// Cards seen by a turn, half on the play and half on the draw.
const byTurn=(t,f)=>(f(6+t)+f(7+t))/2;
// deck: [[copies, name, cost, colors]]; the 4th entry is only there for lands.
const isLand=c=>c.length>3;
const numbers=deck=>{
  const N=deck.reduce((a,c)=>a+c[0],0),ls=deck.filter(isLand),L=ls.reduce((a,c)=>a+c[0],0),lands=ls.map(c=>[mask(c[3]),c[0]]);
  const spells=deck.filter(c=>!isLand(c)&&c[0]>0),curve=[0,0,0,0,0,0];let mv=0,sn=0;const cards={};
  for(const c of spells){const k=cost(c[2]);curve[Math.min(5,Math.max(0,k.mv-1))]+=c[0];mv+=k.mv*c[0];sn+=c[0];const t=Math.max(1,k.mv);
    // You hold the spell, so it is one of the cards seen.
    const cast=byTurn(t,s=>castable(N-1,lands,k.pips,k.mv,s-1)),have=byTurn(t,s=>between(N-1,L,s-1,k.mv,99));
    cards[c[1]]={mv:k.mv,cast,color:k.pips.length&&have>0?cast/have:null}}
  return{N,L,curve,avg:sn?mv/sn:0,cards,open:between(N,L,7,2,4),avgOpen:N?7*L/N:0,
    drops:[3,4,5].map(t=>byTurn(t,s=>between(N,L,s,t,99))),stuck:byTurn(4,s=>between(N,L,s,0,2)),flood:between(N,L,10,6,10)}};
const see=(N,n,t)=>t?byTurn(t,s=>between(N,n,s,1,99)):between(N,n,7,1,99);
return{between,castable,cost,mask,numbers,see,isLand};
})();
"""

# Names only reach textContent, never HTML.
JS = r"""
(()=>{
const D=JSON.parse(document.getElementById('widata').textContent).decks,$=id=>document.getElementById(id),sel=$('wideck');
const el=(t,txt,cls)=>{const e=document.createElement(t);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e};
let kept={};try{kept=JSON.parse(localStorage.getItem('whatif')||'{}')||{}}catch(e){}
const pool=new Map();[['Plains','','W'],['Island','','U'],['Swamp','','B'],['Mountain','','R'],['Forest','','G']].forEach(c=>pool.set(c[0],c));
D.forEach(d=>d.cards.forEach(c=>pool.set(c[1],c.slice(1))));
D.forEach((d,i)=>{const o=el('option',d.deck);o.value=i;sel.append(o)});
const deck=()=>D[sel.value],sig=d=>d.cards.map(c=>c[0]+c[1]).join('|');
let now=[];       // the changed list, in the same form as a deck's cards; 0 copies = cut
const load=()=>{const d=deck(),k=(kept.decks||{})[d.deck];now=d.cards.map(c=>[...c]);
  if(k&&k.sig===sig(d))for(const c of k.cards){const h=now.find(x=>x[1]===c[1]);if(h)h[0]=c[0];else now.push(c)}};
const keep=()=>{const d=deck(),was=new Map(d.cards.map(c=>[c[1],c[0]])),ch=now.filter(c=>c[0]!==(was.get(c[1])||0));
  kept.deck=d.deck;kept.decks=kept.decks||{};if(ch.length)kept.decks[d.deck]={sig:sig(d),cards:ch};else delete kept.decks[d.deck];
  try{localStorage.setItem('whatif',JSON.stringify(kept))}catch(e){}};
const plain=t=>(t||'').replace(/\{([^}]*)\}/g,(_,s)=>s.length>1&&!/^\d+$/.test(s)?'('+s+')':s);
const pct=x=>x==null?'-':x>0&&x<.005?'under 1%':x<1&&x>=.995?'over 99%':Math.round(100*x)+'%',num=x=>x.toFixed(1);
const table=(head,rows)=>{const w=el('div',undefined,'scroll'),t=el('table'),h=el('thead'),b=el('tbody'),r=el('tr');
  head.forEach(x=>{const c=el('th',x);c.scope='col';r.append(c)});h.append(r);
  rows.forEach(cs=>{const tr=el('tr');cs.forEach((x,i)=>{const c=el(i?'td':'th');if(!i)c.scope='row';
    if(Array.isArray(x)){if(x[0]===x[1])c.textContent=x[0];else c.append(el('span',x[0]+' → ','muted'),el('b',x[1]))}else c.textContent=x;tr.append(c)});b.append(tr)});
  t.append(h,b);w.append(t);return w};
const card=(title,...kids)=>{const c=el('div',undefined,'card');c.append(el('h2',title),...kids);return c};
function list(){
  const was=new Map(deck().cards.map(c=>[c[1],c[0]])),out=[];
  const group=(title,cs)=>{if(!cs.length)return;out.push(el('h3',title+' ('+cs.reduce((a,c)=>a+c[0],0)+')'));
    cs.forEach(c=>{const old=was.get(c[1])||0,r=el('div',undefined,'wic'+(c[0]>old?' up':c[0]<old?' down':''));
      const b=(t,d,say)=>{const x=el('button',t);x.type='button';x.dataset.k=c[1]+d;x.setAttribute('aria-label',say+' '+c[1]);x.disabled=c[0]+d<0;
        x.addEventListener('click',()=>{c[0]+=d;if(!c[0]&&!old)now=now.filter(y=>y!==c);draw();
          const again=[...$('wilist').querySelectorAll('button')].find(y=>y.dataset.k===c[1]+d);if(again)again.focus()});return x};
      r.append(b('−',-1,'One fewer'),el('span',c[0],'q'),b('+',1,'One more'),el('span',c[1],'n'),el('span',(old!==c[0]?'was '+old+(c[2]?', ':''):'')+plain(c[2]),'muted'));out.push(r)})};
  const mv=c=>WI.cost(c[2]).mv,by=(a,b)=>mv(a)-mv(b)||a[1].localeCompare(b[1]);
  group('Spells',now.filter(c=>!WI.isLand(c)).sort(by));group('Lands',now.filter(WI.isLand).sort(by));$('wilist').replaceChildren(...out)}
function draw(){
  keep();list();const old=deck().cards,a=WI.numbers(old),b=WI.numbers(now),was=new Map(old.map(c=>[c[1],c[0]])),changed=now.filter(c=>c[0]!==(was.get(c[1])||0));
  const p=f=>[pct(f(a)),pct(f(b))],n=f=>[num(f(a)),num(f(b))],out=[];
  $('wireset').disabled=!changed.length;const u=deck().unknown;
  $('wisize').textContent=b.N+' cards, '+b.L+' lands.'+(b.N!==a.N?' Your deck has '+a.N+', so '+(b.N>a.N?'cut '+(b.N-a.N):'add '+(a.N-b.N))+' for a fair comparison.':'')+(u?' '+u+' cards could not be read and are left out.':'');
  if(b.N<20){$('wiout').replaceChildren(card('Too few cards',el('div','Add cards to see the odds.')));return}
  out.push(card('Lands',table(['','Chance'],[
    ['Opening 7 has 2 to 4 lands',p(x=>x.open)],['A land every turn through turn 3',p(x=>x.drops[0])],['A land every turn through turn 4',p(x=>x.drops[1])],
    ['A land every turn through turn 5',p(x=>x.drops[2])],['Stuck on 2 lands or fewer on turn 4',p(x=>x.stuck)],['6 or more lands in the first 10 cards',p(x=>x.flood)],
    ['Average lands in the opening 7',n(x=>x.avgOpen)]])));
  if(changed.length)out.push(card('Drawing the cards you changed',table(['Card','Copies','In the opening 7','By turn 4'],changed.map(c=>{const o=was.get(c[1])||0;
    return[c[1],[String(o),String(c[0])],[pct(WI.see(a.N,o,0)),pct(WI.see(b.N,c[0],0))],[pct(WI.see(a.N,o,4)),pct(WI.see(b.N,c[0],4))]]}))));
  const names=now.filter(c=>!WI.isLand(c)&&(c[0]||was.get(c[1]))).map(c=>c[1]).sort((x,y)=>(b.cards[x]||a.cards[x]).mv-(b.cards[y]||a.cards[y]).mv||x.localeCompare(y));
  const g=(s,x,k)=>s.cards[x]?pct(s.cards[x][k]):null,pair=(x,k)=>{const o=g(a,x,k),w=g(b,x,k);return o===null?w:w===null?o:[o,w]};
  out.push(card('Casting your spells on time',table(['Card','Mana value','Castable on that turn','Right colors, if you have enough lands'],names.map(x=>[x+(b.cards[x]?a.cards[x]?'':' (new)':' (cut)'),
    String((b.cards[x]||a.cards[x]).mv),pair(x,'cast'),pair(x,'color')])),el('div','For example, a 3-mana spell on turn 3. Below about 90% in the last column, the colors are what holds the card up.','muted')));
  out.push(card('Mana curve',table(['Mana value','0-1','2','3','4','5','6+','Average'],[['Spells',...a.curve.map((x,i)=>[String(x),String(b.curve[i])]),[a.avg.toFixed(2),b.avg.toFixed(2)]]])));
  $('wiout').replaceChildren(...out)}
const find=$('wifind'),hits=$('wihits');
const search=()=>{const q=find.value.trim().toLowerCase();hits.replaceChildren();hits.hidden=q.length<2;if(hits.hidden)return;
  const got=[...pool.values()].filter(c=>c[0].toLowerCase().includes(q)).sort((x,y)=>(y[0].toLowerCase().startsWith(q)-x[0].toLowerCase().startsWith(q))||x[0].localeCompare(y[0])).slice(0,8);
  if(!got.length)hits.append(el('div','No card with that name.','muted'));
  got.forEach(c=>{const b=el('button');b.type='button';b.append(el('span',c[0]),el('span',plain(c[1])||'Land','muted'));
    b.addEventListener('click',()=>{const h=now.find(x=>x[1]===c[0]);if(h)h[0]++;else now.push([1,...c]);find.value='';hits.hidden=true;draw();find.focus()});hits.append(b)})};
find.addEventListener('input',search);
find.addEventListener('keydown',e=>{if(e.key==='Enter'){const b=hits.querySelector('button');if(b&&!hits.hidden)b.click()}if(e.key==='Escape')hits.hidden=true});
document.addEventListener('click',e=>{if(!e.target.closest('.wiadd'))hits.hidden=true});
// Every card Arena knows, read only when this page is opened.
let asked=false;const more=()=>{if(asked||$('whatif').hidden)return;asked=true;const s=document.createElement('script');s.src='whatif-cards.js';
  s.onload=()=>{(window.ARENA_CARDS||[]).forEach(c=>{if(!pool.has(c[0]))pool.set(c[0],c)});if(find.value)search()};document.head.append(s)};
new MutationObserver(more).observe($('whatif'),{attributes:true,attributeFilter:['hidden']});more();
$('wireset').addEventListener('click',()=>{now=deck().cards.map(c=>[...c]);draw()});
$('wicopy').addEventListener('click',()=>copyText('Deck\n'+now.filter(c=>c[0]).map(c=>c[0]+' '+c[1]).join('\n')+'\n').then(ok=>{$('wistatus').textContent=ok?'Copied. In Arena, open Decks and press Import.':'This browser would not copy it.'}));
sel.addEventListener('change',()=>{load();draw();$('wistatus').textContent=''});
const i=D.findIndex(d=>d.deck===kept.deck);sel.value=i<0?0:i;load();draw();
})();
"""

_FORM = """<div class="card"><div class="wibar"><label>Deck <select id="wideck"></select></label>
<button class="cbtn" id="wireset">Undo all changes</button><button class="cbtn" id="wicopy">Copy this list for Arena</button>
<span class="sub" id="wistatus" role="status"></span></div><div class="sub" id="wisize" role="status"></div></div>
<div class="wi"><div class="card"><h2>The list</h2><div class="wiadd"><input id="wifind" type="text" placeholder="Add a card by name" aria-label="Add a card by name" autocomplete="off">
<div class="wihits" id="wihits" hidden></div></div><div class="wilist" id="wilist"></div></div><div class="wiout" id="wiout"></div></div>
<div class="card muted">Exact odds for a plain shuffle with no mulligans, half on the play and half on the draw. Where a number changes, the old
one comes first. They don't predict a win rate. Only lands count as mana: mana creatures, Treasures and cost reductions aren't included, a land that enters tapped or
has a condition counts as ready, and a land that fetches a basic counts as every color. In best-of-one Arena picks between hands, so openings with
very few or very many lands come up less often than this. The page doesn't check which cards are legal.</div>"""


def body(data: dict) -> str:
    """The What-if section, with its data and scripts. Needs the page's ``copyText``."""
    if not data["decks"]:
        return ('<div class="card muted">' + ("This page reads costs from Arena's own card file, which wasn't found on this PC."
                                              if data["missing"] else "No deck to change yet. Play a match, then come back.") + "</div>")
    js = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    return f'{_FORM}<script type="application/json" id="widata">{js}</script><script>{MATH}{JS}</script>'
