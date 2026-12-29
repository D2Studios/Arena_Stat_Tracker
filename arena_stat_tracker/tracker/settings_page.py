"""The Settings and Stream overlay pages inside the app's window (appwindow.py).

They're part of the stats page, but a browser never shows them: a browser can't reach the app, so the
buttons would do nothing there. In the app, the page's ``app`` class shows everything marked
``inapp`` and hides everything marked ``inweb``.
"""

from __future__ import annotations

import html

from . import share
from .stats import STYLE_LABELS
from .stream import LAYOUTS, SCOPES
from .update import store_package

E = html.escape

CSS = """
html:not(.app) .inapp,html.app .inweb{display:none!important}
.navfoot{position:sticky;bottom:-18px;margin:auto -14px -18px;padding:10px 14px 14px;background:#0d121b;border-top:1px solid #1e2736}
.navfoot button{width:100%;box-sizing:border-box}
.navstate{padding:8px 14px 0;font-size:12px;color:#8d98aa}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#8d98aa;margin-right:7px}.dot.on{background:#5fd39a}.dot.off{background:#ff8a7a}
.alert{border-color:#ff8a7a}
.checks{display:grid;grid-template-columns:max-content 1fr;gap:8px 20px;margin:0}.checks dt{color:#aab4c3}.checks dd{margin:0;overflow-wrap:anywhere}
.setrow{display:flex;flex-wrap:wrap;gap:10px;align-items:center}.setrow .btn{font:inherit;cursor:pointer}.setrow .btn:disabled{opacity:.5;cursor:default}
.setrow label{display:flex;gap:8px;align-items:center;color:#aab4c3}
.setrow select,.pathbox{background:#0d121b;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:8px 10px;font:inherit}
.pathbox{flex:1 1 320px;min-width:0}.setrow select:focus-visible,.pathbox:focus-visible{outline:2px solid #7fb0ff}
.consent{white-space:pre-line}
#appsay{position:fixed;right:24px;bottom:24px;z-index:9;max-width:440px;background:#1d2a3f;border:1px solid #2d3a50;border-radius:10px;padding:12px 16px;color:#fff}
#appsay:empty{display:none}
@media (max-width:820px){.navfoot{position:static;margin:0;padding:0;border:0;display:flex;align-items:center}.navfoot button{width:auto}.navstate{padding:0 14px}}
"""

STREAM_NAV = '<button data-s="stream" class="inapp">Stream overlay <span class="tag" id="streamon" hidden>On</span></button>'
# Stays at the bottom of the menu, however short the window is.
NAV = ('<div class="navfoot inapp"><button data-s="settings">Settings</button>'
       '<div class="navstate"><span class="dot" id="watchdot"></span><span id="watchtext">Starting...</span></div></div>')
ALERT = '<div class="card alert inapp" id="appalert" role="alert" hidden><h2></h2><div class="sub"></div></div>'


def meta_old(where: str) -> str:
    """A reminder that shows once the meta list is a week old. On the Overview it can be put off."""
    later = _button("Not now", "id=metalater") if where == "overview" else ""
    return (f'<div class="card inapp metaold" data-where="{where}" hidden><div class="setrow"><span class="sub"></span>'
            f'{_button("Update meta", "data-do=update_meta")}{later}</div></div>')


def _options(items: dict) -> str:
    return "".join(f'<option value="{E(k)}">{E(v)}</option>' for k, v in items.items())


def _button(text: str, attrs: str, main: bool = False) -> str:
    return f'<button class="btn{" main" if main else ""}" {attrs}>{E(text)}</button>'


def body() -> str:
    updates = ("Updates come from the Microsoft Store." if store_package() else "The app looks for a new version once a day.")
    cards = [
        '<div class="card"><h2>Status</h2><dl class="checks"><dt>Arena log</dt><dd id="s-log"></dd><dt>Detailed Logs</dt><dd id="s-detailed"></dd>'
        '<dt>Watching Arena</dt><dd id="s-watch"></dd><dt>Games tracked</dt><dd id="s-games"></dd>'
        f'<dt>Version</dt><dd><span id="s-version"></span> {E(updates)}</dd></dl>'
        f'<div class="setrow" id="s-update" hidden>{_button("Update now", "data-do=install_update", True)}<span class="sub"></span></div></div>',

        '<div class="card"><h2>Games and meta</h2><div class="sub">New games are saved by themselves while the app is running. Read past games adds the ones '
        'still in Arena\'s logs. Update meta downloads the current Standard decks from a public deck website.</div>'
        f'<div class="setrow">{_button("Read past games", "data-do=read_games", True)}{_button("Update meta", "data-do=update_meta")}</div></div>',

        '<div class="card"><h2>Starting and closing</h2>'
        '<div class="setrow"><label><input type="checkbox" id="s-keep"> Keep saving games when I close the window. The app moves to an icon by the clock.</label></div>'
        '<div class="setrow" id="s-startrow"><label><input type="checkbox" id="s-start"> Start with Windows</label></div>'
        f'<div class="setrow">{_button("Quit the app", "id=s-quit")}</div></div>',

        '<div class="card"><h2>Deck styles</h2><div class="sub">Match history shows your win rate against each style of deck. The style is guessed from the deck\'s '
        'name. If a guess is wrong, pick the deck and the right style.</div>'
        '<div class="setrow" id="s-styles"><select id="s-deck" aria-label="Opponent deck"></select>'
        f'<select id="s-style" aria-label="Style"><option value=""></option>{_options(STYLE_LABELS)}</select></div>'
        '<div class="muted" id="s-nodecks">No opponent decks with a known name yet. Play a few Standard matches first.</div></div>',
    ]
    title, _, consent = share.CONSENT_TEXT.partition("\n\n")
    cards += [
        f'<div class="card"><h2>{E(title)}</h2><div class="sub" id="s-sharestate"></div><div class="sub consent">{E(consent)}</div><div class="setrow">'
        f'{_button("Share my games", "id=s-share")}{_button("Turn off", "id=s-unshare")}{_button("Turn off and delete", "id=s-delete")}'
        f'{_button("Show me an example", "data-do=sharing_example")}</div></div>',

        '<div class="card"><h2>Your data</h2><div class="sub">Your games and settings are kept in a folder on this PC. '
        + ("<b>Uninstalling the app deletes them</b>, so make a backup first. " if store_package() else "")
        + 'A backup is one file with your games, decks, replays and settings. Restoring it adds the games that are missing here and removes nothing.</div>'
        f'<div class="setrow">{_button("Back up my stats", "data-do=make_backup", True)}{_button("Restore a backup", "data-do=restore_backup")}</div>'
        f'<div class="setrow">{_button("Data folder", "data-do=open_folder")}{_button("Privacy note", "data-do=open_privacy")}'
        f'{_button("Open my stats in the browser", "data-do=open_browser")}</div></div>',
    ]
    return "".join(cards)


def stream_body() -> str:
    """The Stream overlay page: the switch, what it shows, then how to add it to OBS."""
    return ('<div class="card"><div class="setrow">' + _button("Turn on", "id=s-stream", True) + '<span id="s-streamstate" class="sub" role="status"></span></div>'
            '<div class="sub">Only your own results are shown, never the opponent. Keep the app running while you stream.</div></div>'
            '<div class="card"><h2>What it shows</h2>'
            f'<div class="setrow"><label>Record <select id="s-scope">{_options(SCOPES)}</select></label><label>Shape <select id="s-layout">{_options(LAYOUTS)}</select></label>'
            '<label><input type="checkbox" id="s-ranked"> Count ranked matches only</label></div>'
            f'<div class="setrow">{_button("Preview", "id=s-preview data-do=open_overlay")}{_button("Reset record", "id=s-reset")}</div></div>'
            '<div class="card"><h2>Add it to OBS</h2><div class="sub" id="s-how"></div><div class="setrow">'
            f'<input class="pathbox" id="s-path" readonly aria-label="Path of the overlay page">{_button("Copy path", "id=s-copy")}</div>'
            '<div class="muted">You only do this once. After that, the switch above shows and hides it on your stream.</div></div>')


# At the top of the page, before anything is drawn. chrome.webview only exists inside WebView2.
HEAD_JS = "if(window.chrome&&chrome.webview)document.documentElement.classList.add('app');"

# For the pages that save a file: a browser saves to Downloads by itself, the app's window asks where.
SAVED_JS = ("const savedText=(name,more)=>window.chrome&&chrome.webview?'Pick where to keep '+name+' in the window that opened.'"
            ":'Saved to your Downloads folder as '+name+(more||'')+'.';")

JS = r"""
(()=>{
if(!document.documentElement.classList.contains('app'))return;
const $=id=>document.getElementById(id),say=$('appsay');let S=null,stale=false,quiet=0;
let doing='';       // the longer job that's running: its message comes back after any other
const tell=(t,keep)=>{say.textContent=t||doing;clearTimeout(quiet);if(t&&!keep)quiet=setTimeout(()=>{say.textContent=doing},8000)};
const api=(name,...a)=>window.pywebview.api[name](...a);
const put=(id,text,cls)=>{$(id).textContent=text;$(id).className=cls||''};
const pick=(id,v)=>{if(document.activeElement!==$(id))$(id).value=v};
const style=()=>{const d=S.styles.find(x=>x.deck===$('s-deck').value);if(!d)return;
  const o=$('s-style').options;o[0].textContent='Guess from the name ('+[...o].find(x=>x.value===d.guess).textContent+')';$('s-style').value=d.set};
const draw=()=>{
  put('s-log',S.log_found?'Found':'Not found yet. Start Arena once and it shows up here. '+S.log_path,S.log_found?'green':'red');
  put('s-detailed',S.detailed?'On':S.detailed===false?'Off. '+S.arena_help:"Can't tell yet. "+S.arena_help,S.detailed?'green':S.detailed===false?'red':'');
  put('s-watch',S.watching?'Yes, new games are saved as they end':'No. Quit the app below and open it again.',S.watching?'green':'red');
  put('s-games',S.games.toLocaleString());put('s-version',S.version+'.');
  $('watchdot').className='dot '+(S.watching?'on':'off');$('watchtext').textContent=S.watching?'Watching Arena':'Not watching Arena';
  const bad=!S.log_found?['Arena\'s log wasn\'t found','Start Arena once on this PC. Your games can\'t be saved until then.']:
    S.detailed===false?['Detailed Logs is off in Arena','Your games can\'t be saved until it\'s on. '+S.arena_help]:null;
  $('appalert').hidden=!bad;if(bad){$('appalert').querySelector('h2').textContent=bad[0];$('appalert').querySelector('.sub').textContent=bad[1]}
  const old=S.meta_days!==null&&S.meta_days>=7,put_off=Date.now()-(+localStorage.getItem('metaLater')||0)<7*864e5;
  document.querySelectorAll('.metaold').forEach(m=>{m.hidden=!old||(m.dataset.where==='overview'&&put_off);
    m.querySelector('.sub').textContent='Your meta list is '+S.meta_days+' days old, so newer decks may be missing or named wrong.'});
  $('s-update').hidden=!S.update;if(S.update){$('s-update').querySelector('span').textContent='Version '+S.update.version+' is available.';
    $('s-update').querySelector('button').textContent=S.update.install?'Update now':"See what's new"}
  const deck=$('s-deck'),was=deck.value,names=S.styles.map(d=>d.deck);
  if([...deck.options].map(o=>o.value).join('\n')!==names.join('\n')){deck.textContent='';names.forEach(n=>deck.add(new Option(n,n)));if(names.includes(was))deck.value=was}
  $('s-styles').hidden=!names.length;$('s-nodecks').hidden=!!names.length;style();
  $('s-keep').checked=S.keep;$('s-startrow').hidden=!S.startup;$('s-start').checked=S.startup==='on';
  const v=S.stream;$('s-stream').textContent=v.on?'Turn off':'Turn on';$('s-stream').classList.toggle('main',!v.on);
  put('s-streamstate',v.on?'The overlay is on.':'The overlay is off.','sub');$('streamon').hidden=!v.on;pick('s-scope',v.scope);pick('s-layout',v.layout);$('s-ranked').checked=v.ranked_only;
  $('s-how').textContent=v.how;$('s-path').value=v.path;$('s-preview').disabled=!v.on;
  const h=S.sharing;put('s-sharestate',!h.available?"Sharing isn't available in this version.":h.on?'Sharing is on. '+h.sent.toLocaleString()+' games sent so far.':'Sharing is off.','sub');
  $('s-share').hidden=h.on||!h.available;$('s-unshare').hidden=!h.on;$('s-delete').hidden=!h.sent;
};
const load=async()=>{try{S=await api('state');draw()}catch(e){console.error('settings: '+e)}};
// One press: say what's happening, run it, say how it went. A job that changed the stats loads the page again.
const run=async(name,args,busy)=>{tell(busy,true);let r;try{r=await api(name,...args)}catch(e){r={ok:false,text:'Something went wrong: '+e}}
  tell(r.text);await load();return r.ok};
const JOBS={read_games:'Reading your Arena logs. This can take a minute.',update_meta:'Updating the meta. This takes two or three minutes.',install_update:'Downloading the update...',make_backup:'Backing up. Pick where to keep the file.',restore_backup:'Pick your backup file. Restoring can take a minute.'};
const CHANGES=['read_games','update_meta','restore_backup'];       // these make a new page
document.querySelectorAll('[data-do]').forEach(b=>b.addEventListener('click',async()=>{
  const name=b.dataset.do,job=JOBS[name],all=document.querySelectorAll(Object.keys(JOBS).map(n=>'[data-do="'+n+'"]').join());   // one job at a time
  if(job){doing=job;window.appBusy=true;all.forEach(x=>x.disabled=true)}
  const ok=await run(name,[],job||'');
  if(job){doing='';if(say.textContent===job)tell('');window.appBusy=false;all.forEach(x=>x.disabled=false);
    if(ok&&CHANGES.includes(name)){try{sessionStorage.setItem('appsay',say.textContent)}catch(e){}location.reload()}}
}));
$('s-keep').addEventListener('change',e=>run('set_keep',[e.target.checked],''));
$('s-start').addEventListener('change',e=>run('set_startup',[e.target.checked],''));
$('s-quit').addEventListener('click',()=>api('quit'));
$('metalater').addEventListener('click',()=>{localStorage.setItem('metaLater',Date.now());draw()});
$('s-deck').addEventListener('change',style);
$('s-style').addEventListener('change',async()=>{if(await run('set_style',[$('s-deck').value,$('s-style').value],'Saving...'))stale=true});
// The other pages were drawn before a style changed, so they're loaded again when one is opened.
document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>{if(stale&&!['settings','stream'].includes(b.dataset.s))location.reload()}));
const stream=c=>run('set_stream',[c],'');
$('s-stream').addEventListener('click',()=>stream({on:!S.stream.on}));
$('s-scope').addEventListener('change',e=>stream({scope:e.target.value}));$('s-layout').addEventListener('change',e=>stream({layout:e.target.value}));
$('s-ranked').addEventListener('change',e=>stream({ranked_only:e.target.checked}));
$('s-reset').addEventListener('click',async()=>{if(await stream({reset:true}))tell('The overlay counts from 0-0 again.')});
$('s-copy').addEventListener('click',async()=>tell(await copyText($('s-path').value)?'Copied.':'It could not be copied. Click the path, then press Ctrl+A and Ctrl+C.'));
$('s-share').addEventListener('click',()=>run('set_sharing',[true],''));$('s-unshare').addEventListener('click',()=>run('set_sharing',[false],''));
// Deleting can't be undone, so it takes a second press.
let sure=0;const del=$('s-delete'),calm=()=>{sure=0;del.textContent='Turn off and delete'};
del.addEventListener('click',()=>{if(!sure){sure=setTimeout(calm,8000);del.textContent='Press again to delete every game you sent';return}
  clearTimeout(sure);calm();run('delete_shared',[],'Asking the study to delete your games...')});
try{const t=sessionStorage.getItem('appsay');if(t){sessionStorage.removeItem('appsay');tell(t)}}catch(e){}
let up=false;const ready=()=>{if(up)return;up=true;load();setInterval(()=>{if(!window.appBusy)load()},25000)};      // not a divisor of the page's 60 s refresh: an answer that comes back mid-refresh fails
if(window.pywebview&&window.pywebview.api&&window.pywebview.api.state)ready();else addEventListener('pywebviewready',ready);
})();
"""
