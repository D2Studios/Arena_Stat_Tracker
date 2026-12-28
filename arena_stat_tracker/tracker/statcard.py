"""The shareable stat card: one picture of your week, season or year, made on the dashboard.

Python works out the numbers; the page draws them on a canvas and saves a PNG. Nothing is uploaded.
The card is made to be posted in public, so its data holds only your own numbers: never an
opponent's name or deck, a match id or the time of a match. Your own name is on it only if you type
it, and your deck's name can be left off.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from typing import Optional

from . import FAN_NOTICE
from ..shuffle import stats as fair
from ..shuffle.analyze import tally
from .stats import _day, _deck_label, _wl, damage_totals, even_odds_p, luck_pct, rank_value

MIN_DECK_MATCHES = 5        # a "best deck" needs this many
MIN_LUCK = 10               # matches for the streak and coin-flip lines
MIN_JUDGED = 20             # games before a flood or screw count says anything (as in the shuffle checks)
MIN_EXPECTED = 5            # ... and a fair shuffle has to give about this many
MIN_DAMAGE_COVER = 0.9      # share of the games with damage saved before a total is worth posting
MIN_DRAWS = 5               # draws before one game's lands can be the oddest


def periods(today: dt.date) -> list[dict]:
    """The spans a card can cover. A season is a calendar month, as on Arena's ladder."""
    week = today - dt.timedelta(days=today.weekday())
    month = today.replace(day=1)
    last_month = (month - dt.timedelta(days=1)).replace(day=1)

    def span(a: dt.date, b: dt.date) -> str:
        left = f"{a:%b} {a.day}" + (f", {a.year}" if a.year != b.year else "")
        return f"{left} - {b:%b} {b.day}, {b.year}"
    last_week = week - dt.timedelta(days=7)
    return [
        {"key": "week", "label": "This week", "title": "week", "start": week, "end": today,
         "dates": span(week, today) if week != today else f"{today:%b} {today.day}, {today.year}"},
        {"key": "lastweek", "label": "Last week", "title": "week", "start": last_week,
         "end": week - dt.timedelta(days=1), "dates": span(last_week, week - dt.timedelta(days=1))},
        {"key": "season", "label": f"This season ({month:%B})", "title": "season", "start": month, "end": today,
         "dates": f"{month:%B %Y} season"},
        {"key": "lastseason", "label": f"Last season ({last_month:%B})", "title": "season", "start": last_month,
         "end": month - dt.timedelta(days=1), "dates": f"{last_month:%B %Y} season"},
        {"key": "year", "label": f"This year ({today.year})", "title": "year", "start": dt.date(today.year, 1, 1),
         "end": today, "dates": str(today.year)},
        {"key": "lastyear", "label": f"Last year ({today.year - 1})", "title": "year",
         "start": dt.date(today.year - 1, 1, 1), "end": dt.date(today.year - 1, 12, 31), "dates": str(today.year - 1)},
    ]


def _low_end(wins: int, n: int) -> float:
    """Low end of the 95% range of a win rate, so 60% over 100 matches beats a lucky 4-1."""
    p, z = wins / n, 1.96
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def best_deck(rows: list[dict]) -> Optional[dict]:
    """The deck with the best record, or the most played one if none has enough matches."""
    decks: dict[str, list[dict]] = {}
    for r in rows:
        decks.setdefault(_deck_label(r), []).append(r)
    all_ = [{"name": k, **_wl(v)} for k, v in decks.items()]
    if not all_:
        return None
    enough = [d for d in all_ if d["matches"] >= MIN_DECK_MATCHES]
    if enough:
        d = max(enough, key=lambda d: (_low_end(d["wins"], d["matches"]), d["matches"], d["name"]))
        return {**d, "label": "Best deck" if len(all_) > 1 else "My deck"}
    d = max(all_, key=lambda d: (d["matches"], d["wins"], d["name"]))
    return {**d, "label": "Most played deck" if len(all_) > 1 else "My deck"}


def longest_streak(results: str, which: str) -> int:
    best = run = 0
    for x in results:
        run = run + 1 if x == which else 0
        best = max(best, run)
    return best


def streak_p(k: int, n: int) -> float:
    """How often n 50/50 matches have at least k losses in a row somewhere (exact)."""
    if k <= 0:
        return 1.0
    state = [1.0] + [0.0] * (k - 1)         # chance of being on a run of 0..k-1 with no k-run yet
    for _ in range(n):
        state = [sum(state) / 2] + [x / 2 for x in state[:-1]]
    return max(0.0, 1 - sum(state))


def _one_in(p: float) -> str:
    n = 1 / max(p, 1e-9)
    if n < 10:
        return f"{100 * p:.0f}% of games"
    step = 10 ** max(0, int(math.log10(n)) - 1)
    return f"about 1 in {round(n / step) * step:,} games"


def _oddest_game(recs: list) -> Optional[dict]:
    """The one game whose first draws had the least likely number of lands."""
    best, judged = None, 0
    for r in recs:
        run = []
        for d in r.draws:
            if not d.fair or d.is_land is None or d.lib_lands < 0 or d.lib_size <= 0:
                break
            run.append(d)
        if len(run) < MIN_DRAWS:
            continue
        judged += 1
        dist = fair.hypergeom_dist(run[0].lib_size, run[0].lib_lands, len(run))
        x = sum(d.is_land for d in run)
        low, high = sum(dist[:x + 1]), sum(dist[x:])
        if best is None or min(low, high) < best[0]:
            best = (min(low, high), x, len(run), high < low, fair.mean_var(dist)[0])
    if best is None or best[0] <= 0:
        return None
    p, x, n, many, mean = best
    return {"big": f"{x if x else 'No'} land{'' if x == 1 else 's'} in my first {n} draws of a game",
            "sub": f"A fair shuffle gives about {mean:.1f}. Luck gives this {'many' if many else 'few'} in {_one_in(p)}.",
            # one game this odd among all of them, either way
            "p": 1 - (1 - min(1.0, 2 * p)) ** judged}


def luck_lines(rows: list[dict], recs: list) -> list[dict]:
    """Things luck decides, least likely first: {"big", "sub", "p"}. ``rows`` oldest first."""
    out = []
    results = "".join("W" if r["result"] == "win" else "L" for r in rows)
    n = len(results)
    if n >= MIN_LUCK:
        for which, name in (("L", "losses"), ("W", "wins")):
            k = longest_streak(results, which)
            if k >= 3:
                p = streak_p(k, n)
                out.append({"big": f"{k} {name} in a row", "p": p,
                            "sub": f"A 50/50 player gets a run that long {luck_pct(p)} of the time over {n} matches."})
    known = [r["on_play_g1"] for r in rows if r["on_play_g1"] is not None]
    if len(known) >= MIN_LUCK:
        first = sum(known)
        p = even_odds_p(first, len(known) - first)
        out.append({"big": f"Went first in {first} of {len(known)} matches", "p": p,
                    "sub": f"A fair coin flip is at least this uneven {luck_pct(p)} of the time."})
    game = _oddest_game(recs)
    if game:
        out.append(game)
    t = tally(recs)
    for key, name in (("screw", "Short on lands"), ("flood", "Flooded with lands")):
        c = t[key]
        if c["judged"] >= MIN_JUDGED and c["expected"] >= MIN_EXPECTED:
            out.append({"big": f"{name} in {c['count']} of {c['judged']} games", "p": c["p"],
                        "sub": f"A fair shuffle gives about {c['expected']:.0f}. Luck alone is this far off "
                               f"{luck_pct(c['p'])} of the time."})
    out.sort(key=lambda d: d["p"])
    return out


def card(rows: list[dict], recs: list) -> Optional[dict]:
    """One card's numbers from finished matches (``match_rows``) and those matches' games."""
    rows = sorted((r for r in rows if r["result"] in ("win", "loss")), key=lambda r: r["started_ms"] or 0)
    if not rows:
        return None
    rec = _wl(rows)
    results = "".join("W" if r["result"] == "win" else "L" for r in rows)
    ranks = [r["rank"] for r in rows if r["ranked"] and rank_value(r["rank"]) is not None]
    deck, dmg = best_deck(rows), damage_totals(rows)
    return {"wins": rec["wins"], "losses": rec["losses"], "results": results,
            "deck": {k: deck[k] for k in ("label", "name", "wins", "losses")},
            "rank": max(ranks, key=rank_value) if ranks else "",
            "streak": longest_streak(results, "W"),
            "damage": dmg["done"] if dmg["games"] and dmg["games"] >= MIN_DAMAGE_COVER * dmg["of"] else None,
            "luck": [{"big": x["big"], "sub": x["sub"]} for x in luck_lines(rows, recs)]}


def card_data(views: dict, recs: list, today: dt.date) -> dict:
    """Every card the page can draw. ``views``: the dashboard's views (one per game type)."""
    by_match: dict[str, list] = {}
    for r in recs:
        by_match.setdefault(r.match_id, []).append(r)
    spans = periods(today)
    types = []
    for v in views.values():
        cards = {}
        for p in spans:
            rows = [r for r in v["history"] if r["started_ms"] and p["start"] <= _day(r["started_ms"]) <= p["end"]]
            c = card(rows, [g for r in rows for g in by_match.get(r["match_id"], [])])
            if c:
                cards[p["key"]] = c
        types.append({"label": v["label"], "cards": cards})
    return {"periods": [{k: p[k] for k in ("key", "label", "title", "dates")} for p in spans], "types": types,
            "notice": FAN_NOTICE}


CSS = """
.cardform{display:flex;flex-wrap:wrap;gap:12px 18px;align-items:center}
.cardform label{display:flex;gap:8px;align-items:center;color:#aab4c3}
.cardform select,.cardform input[type=text]{background:#0d121b;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:9px 10px;font:inherit;max-width:320px}
.cardform :focus-visible{outline:2px solid #7fb0ff}
.cbtn{background:transparent;color:#aab4c3;border:1px solid #2d3a50;border-radius:8px;padding:10px 14px;font:inherit;cursor:pointer}
.cbtn.main{background:#4c8dff;border-color:#4c8dff;color:#0d121b;font-weight:600}
#cardpic{display:block;max-width:100%;max-height:78vh;align-self:flex-start;border-radius:12px;border:1px solid #263041}
"""

# Plain string, not an f-string. Text only reaches the canvas or textContent, never HTML.
JS = r"""
(()=>{
const D=JSON.parse(document.getElementById('carddata').textContent),$=id=>document.getElementById(id);
const SHAPES={wide:[1920,1080],tall:[1080,1920]},FONT='Inter,"Segoe UI",system-ui,sans-serif';
const C={bg:'#0d121b',panel:'#151c28',line:'#263041',text:'#fff',soft:'#aab4c3',blue:'#7fb0ff',green:'#5fd39a',red:'#ff8a7a'};
const FIELDS=['ctype','cspan','cluck','cshape','cname','cdeck'];
let kept={};try{kept=JSON.parse(localStorage.getItem('statcard')||'{}')}catch(e){}
const keep=()=>{FIELDS.forEach(f=>kept[f]=$(f).type==='checkbox'?$(f).checked:$(f).value);
  try{localStorage.setItem('statcard',JSON.stringify(kept))}catch(e){}};
const fill=(id,opts,want)=>{const s=$(id);s.replaceChildren(...opts.map(([v,t])=>{const o=document.createElement('option');o.value=v;o.textContent=t;return o}));
  if(opts.some(o=>o[0]===want))s.value=want};
const type=()=>D.types.find(t=>t.label===$('ctype').value),now=()=>type().cards[$('cspan').value];
const pct=(w,l)=>Math.round(100*w/(w+l))+'%';
function spans(){
  const have=D.periods.filter(p=>type().cards[p.key]),big=have.find(p=>type().cards[p.key].results.length>=5)||have[0];
  fill('cspan',have.map(p=>[p.key,p.label]),have.some(p=>p.key===kept.cspan)?kept.cspan:big.key);lucks()}
function lucks(){fill('cluck',now().luck.map(l=>[l.big,l.big]).concat([['none','Leave it off']]),kept.cluck)}

function draw(cv){
  const c=now(),p=D.periods.find(x=>x.key===$('cspan').value),tall=$('cshape').value==='tall',[W,H]=SHAPES[$('cshape').value];
  cv.width=W;cv.height=H;const x=cv.getContext('2d');x.textBaseline='alphabetic';
  const font=(s,b)=>{x.font=(b||400)+' '+s+'px '+FONT};
  const clip=(t,w)=>{if(x.measureText(t).width<=w)return t;while(t&&x.measureText(t+'…').width>w)t=t.slice(0,-1);return t.trimEnd()+'…'};
  const wrap=(t,w)=>{const out=[];let l='';for(const word of t.split(' ')){const n=l?l+' '+word:word;if(l&&x.measureText(n).width>w){out.push(l);l=word}else l=n}return out.concat(l)};
  // Largest size that fits the lines allowed; returns the baseline of the last line.
  const text=(t,X,Y,w,o)=>{let s=o.size,ls;for(;;s-=2){font(s,o.bold);ls=wrap(t,w);if((ls.length<=(o.lines||1)&&ls.every(l=>x.measureText(l).width<=w))||s<=(o.min||o.size*.6))break}
    ls=ls.slice(0,o.lines||1);x.fillStyle=o.color||C.text;ls.forEach((l,i)=>x.fillText(clip(l,w),X,Y+s*.8+i*s*1.25));return Y+s*.8+(ls.length-1)*s*1.25};
  const box=(X,Y,w,h)=>{x.beginPath();x.roundRect(X,Y,w,h,24);x.fillStyle=C.panel;x.fill();x.strokeStyle=C.line;x.lineWidth=2;x.stroke()};
  const panel=(X,Y,w,h,lines,label,big,sub,color)=>{box(X,Y,w,h);let y=text(label,X+36,Y+34,w-72,{size:28,color:C.soft});
    y=text(big,X+36,y+26,w-72,{size:50,bold:700,lines,min:36,color});if(sub)text(sub,X+36,y+26,w-72,{size:30,min:24,lines:2,color:C.soft})};
  // One square per match in order: filled = won, outline = lost. Newest matches if they don't all fit.
  const squares=(X,Y,w,h)=>{let s=44,g,cols,rows;for(;s>=12;s-=2){g=Math.max(3,Math.round(s*.2));cols=Math.floor((w+g)/(s+g));rows=Math.floor((h+g)/(s+g));if(cols*rows>=c.results.length)break}
    if(s<12)s=12;const r=c.results.slice(-cols*rows);[...r].forEach((m,i)=>{const a=X+(i%cols)*(s+g),b=Y+Math.floor(i/cols)*(s+g);x.beginPath();
      if(m==='W'){x.roundRect(a,b,s,s,s*.2);x.fillStyle=C.green;x.fill()}else{x.roundRect(a+1.5,b+1.5,s-3,s-3,s*.2);x.strokeStyle=C.red;x.lineWidth=3;x.stroke()}});return r.length};
  x.fillStyle=C.bg;x.fillRect(0,0,W,H);x.fillStyle=C.blue;x.fillRect(0,0,W,12);
  const M=tall?80:90,IW=W-2*M,G=28,top=tall?150:80,who=$('cname').value.trim();
  text((who?who+"'s ":'My ')+p.title+' in MTG Arena',M,top,IW,{size:tall?68:72,bold:700,min:40});
  text(p.dates+(type()===D.types[0]?'':'  ·  '+type().label),M,top+(tall?92:96),IW,{size:34,color:C.soft});
  const n=c.wins+c.losses,LW=tall?IW:820,y0=top+(tall?190:180);
  font(tall?230:210,800);x.fillStyle=C.text;const rec=c.wins+'-'+c.losses;
  text(rec,M,y0,LW,{size:tall?230:210,bold:800,min:90});
  text(pct(c.wins,c.losses)+' of '+n+' match'+(n===1?'':'es')+' won',M,y0+(tall?215:195),LW,{size:46,bold:600,color:C.blue});
  const sq=y0+(tall?300:275),sh=tall?170:190,shown=squares(M,sq,LW,sh);
  text((shown<n?'Last '+shown+' matches. ':'')+'Filled = win, outline = loss',M,sq+sh+16,LW,{size:24,color:C.soft});
  const d=c.deck,wl=d.wins+'-'+d.losses,luck=c.luck.find(l=>l.big===$('cluck').value),panels=[];
  panels.push($('cdeck').checked?[d.label,d.name,wl+', '+pct(d.wins,d.losses)+' won']:[d.label,pct(d.wins,d.losses)+' won',wl]);
  if(luck)panels.push([luck===c.luck[0]?'Oddest luck':'Luck',luck.big,luck.sub,C.blue]);
  const tiles=[];if(c.rank)tiles.push(['Highest rank',c.rank]);tiles.push(['Best win streak',String(c.streak)]);
  if(c.damage!==null)tiles.push(['Damage dealt',c.damage.toLocaleString('en-US')]);
  const PX=tall?M:M+LW+60,PW=tall?IW:IW-LW-60,PH=tall?[215,300]:[205,296];let py=tall?sq+sh+80:y0-20;
  panels.forEach((q,i)=>{panel(PX,py,PW,PH[i],i+1,...q);py+=PH[i]+G});
  const ty=tall?py:sq+sh+72,TH=150,tw=(IW-G*(tiles.length-1))/tiles.length;
  tiles.forEach(([a,b],i)=>{const X=M+i*(tw+G);box(X,ty,tw,TH);text(a,X+30,ty+28,tw-60,{size:26,color:C.soft});text(b,X+30,ty+72,tw-60,{size:48,bold:700,min:26})});
  const fy=ty+TH+(tall?44:30);
  text('Made with Arena Stat Tracker, free on the Microsoft Store',M,fy,IW,{size:tall?32:30,bold:600,min:24});
  text(D.notice,M,fy+(tall?50:46),IW,{size:18,min:16,lines:tall?3:2,color:C.soft});
  cv.setAttribute('aria-label',(who?who+"'s ":'My ')+p.title+': '+rec+', '+pct(c.wins,c.losses)+' won. '+panels.map(q=>q[0]+': '+q[1]).join('. '));
}
const redraw=()=>{keep();draw($('cardpic'));$('cstatus').textContent=''};
const png=()=>new Promise((ok,no)=>$('cardpic').toBlob(b=>b?ok(b):no(new Error('no picture')),'image/png'));
async function save(){try{const b=await png(),a=document.createElement('a'),u=URL.createObjectURL(b);
  a.href=u;a.download='arena-stats-'+$('cspan').value+($('cshape').value==='tall'?'-tall':'')+'.png';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),60000);
  $('cstatus').textContent='Saved to your Downloads folder as '+a.download+'.'}catch(e){$('cstatus').textContent='The picture could not be made: '+e.message}}
async function copy(){try{await navigator.clipboard.write([new ClipboardItem({'image/png':png()})]);$('cstatus').textContent='Copied. Paste it into your post.'}
  catch(e){$('cstatus').textContent='This browser would not copy it. Use Save picture instead.'}}
const names=D.types.filter(t=>Object.keys(t.cards).length).map(t=>[t.label,t.label]);
if(!names.length)return;
fill('ctype',names,kept.ctype);$('ctype').parentElement.hidden=names.length<2;
$('cshape').value=kept.cshape in SHAPES?kept.cshape:'wide';$('cname').value=kept.cname||'';$('cdeck').checked=kept.cdeck!==false;
spans();
$('ctype').addEventListener('change',()=>{spans();redraw()});$('cspan').addEventListener('change',()=>{lucks();redraw()});
['cluck','cshape','cdeck'].forEach(f=>$(f).addEventListener('change',redraw));$('cname').addEventListener('input',redraw);
$('csave').addEventListener('click',save);
if(navigator.clipboard&&window.ClipboardItem)$('ccopy').addEventListener('click',copy);else $('ccopy').hidden=true;
draw($('cardpic'));
})();
"""

_FORM = """<div class="card"><div class="cardform">
<label>Period <select id="cspan"></select></label>
<label>Games <select id="ctype"></select></label>
<label>Shape <select id="cshape"><option value="wide">Wide (X, Discord, YouTube)</option><option value="tall">Tall (Shorts, TikTok, stories)</option></select></label>
<label>Oddest luck <select id="cluck"></select></label>
<label>Your name <input type="text" id="cname" maxlength="30" placeholder="optional" autocomplete="off"></label>
<label><input type="checkbox" id="cdeck" checked> Show the deck's name</label></div>
<div class="cardform"><button class="cbtn main" id="csave">Save picture</button>
<button class="cbtn" id="ccopy">Copy picture</button><span class="sub" id="cstatus" role="status"></span></div>
<canvas id="cardpic" role="img"></canvas>
<div class="muted">Made on this PC; nothing is uploaded. The card never shows opponents' names or decks. Best deck =
the best record among decks with 5 or more matches, where more matches count for more. The luck list starts with the
least likely result; one of several usually looks odd by chance.</div></div>"""


def body(data: dict) -> str:
    """The Stat card page's HTML, with its data and script. Goes inside a dashboard section."""
    if not any(t["cards"] for t in data["types"]):
        return '<div class="card muted">No finished matches this year or last year yet. Play a match, then come back.</div>'
    js = json.dumps(data).replace("<", "\\u003c")
    return f'{_FORM}<script type="application/json" id="carddata">{js}</script><script>{JS}</script>'
