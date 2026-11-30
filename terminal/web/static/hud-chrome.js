/* degenOS HUD chrome (DESIGN.md proposals 1, 2, 4): the mono system footer, the Solana mint check
   used by the landing search, and the small CSV / download helpers the chart and receipt exports use.
   Public extract: served at /cockpit/static/hud-chrome.js by terminal/server.py.

   Honesty rules:
   - the footer shows only real values. Latency is this page's own measured round trip to the status
     endpoint; last graded is the feed's own timestamp. Anything unknown reads "n/a" in grey, never a
     made-up number, and the feed dot is never green without a real, fresh feed timestamp. */
(function(){
  'use strict';
  var DOS = window.DOS = window.DOS || {};
  var B58 = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
  var STALE_S = 75;   /* 60s price TTL + 15s grace */

  /* A Solana mint is a base58 public key: 32 to 44 characters, no 0 O I l. Whitespace around a pasted
     value is forgiven; anything else is rejected with a reason the page can show. */
  DOS.checkMint = function(raw){
    var s = String(raw == null ? '' : raw).trim();
    if (!s) return {ok: false, mint: '', why: 'Paste a Solana mint address first.'};
    if (/^0x[0-9a-fA-F]+$/.test(s)) return {ok: false, mint: s, why: 'That looks like an EVM address. This box takes a Solana mint.'};
    if (/[^1-9A-HJ-NP-Za-km-z]/.test(s)) return {ok: false, mint: s, why: 'A Solana mint only uses base58 letters and numbers (no 0, O, I or l, no spaces).'};
    if (s.length < 32 || s.length > 44) return {ok: false, mint: s, why: 'A Solana mint is 32 to 44 characters. This one is ' + s.length + '.'};
    return {ok: true, mint: s, why: ''};
  };
  DOS.isSolMint = function(s){ return B58.test(String(s == null ? '' : s)); };

  function num(v){ var n = Number(v); return (v === null || v === undefined || v === '' || typeof v === 'boolean' || !isFinite(n)) ? null : n; }
  function ago(s){ s = Math.max(0, Math.round(s)); if (s < 120) return s + 's'; if (s < 7200) return Math.round(s / 60) + 'm'; if (s < 172800) return (s / 3600).toFixed(1) + 'h'; return Math.round(s / 86400) + 'd'; }
  DOS.ago = ago;

  /* Clock time in the reader's market zone label: ET. Falls back to UTC when Intl has no zone data. */
  DOS.fmtET = function(tsSec){
    var t = num(tsSec); if (t === null) return null;
    try {
      return new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit'}).format(new Date(t * 1000)) + ' ET';
    } catch(e){ return new Date(t * 1000).toISOString().slice(11, 16) + ' UTC'; }
  };

  /* Footer model: payload from /api/status (or /cockpit/api/status), latency in ms from this page's
     own timing (null when the request failed), elapsed = seconds since that payload arrived.
     -> {state, items:[{k, v, tone}]}; tone '' (real), 'live', 'stale' or 'na' (grey). */
  DOS.footerModel = function(p, latencyMs, elapsed){
    p = (p && typeof p === 'object') ? p : {};
    elapsed = num(elapsed) || 0;
    var feed = (p.feed === 'live' || p.feed === 'stale' || p.feed === 'down') ? p.feed : null;
    var age = num(p.age_s), last = num(p.last_graded);
    if (age !== null) age += elapsed;
    if (feed && feed !== 'down' && (age === null || last === null)) feed = 'down';   /* no timestamp -> no live claim */
    if (feed === 'live' && age !== null && age >= STALE_S) feed = 'stale';           /* ages while the page sits open */
    var items = [];
    if (p.feed === 'fixture') items.push({k: 'feed', v: 'Fixture data (offline demo)', tone: 'stale'});
    else if (feed === 'live') items.push({k: 'feed', v: 'Live · ' + ago(age), tone: 'live'});
    else if (feed === 'stale') items.push({k: 'feed', v: 'Stale · ' + ago(age), tone: 'stale'});
    else items.push({k: 'feed', v: 'No data', tone: 'na'});
    var lat = num(latencyMs);
    items.push(lat === null || lat < 0 ? {k: 'latency', v: 'n/a', tone: 'na'} : {k: 'latency', v: Math.round(lat) + 'ms', tone: ''});
    items.push(feed && feed !== 'down' && age !== null ? {k: 'last graded', v: ago(age) + ' ago', tone: ''} : {k: 'last graded', v: 'n/a', tone: 'na'});
    var model = typeof p.model === 'string' && /^[a-z0-9.\-]{3,40}$/i.test(p.model) ? p.model : null;
    items.push(model ? {k: 'model', v: model, tone: ''} : {k: 'model', v: 'n/a', tone: 'na'});
    var build = typeof p.build === 'string' && /^[0-9a-f]{7,40}$/.test(p.build) ? p.build.slice(0, 7) : null;
    items.push(build ? {k: 'build', v: build, tone: ''} : {k: 'build', v: 'n/a', tone: 'na'});
    return {state: p.feed === 'fixture' ? 'stale' : (feed || 'down'), items: items};
  };

  function esc(x){ return String(x == null ? '' : x).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  DOS.footerHtml = function(m){
    return '<span class="sf-dot" data-state="' + esc(m.state) + '" aria-hidden="true"></span>'
      + m.items.map(function(it){
        return '<span class="sf-item"><span class="sf-k">' + esc(it.k) + '</span> <span class="sf-v' + (it.tone ? ' sf-' + it.tone : '') + '">' + esc(it.v) + '</span></span>';
      }).join('<span class="sf-sep" aria-hidden="true">·</span>');
  };

  /* ---------- CSV + download (chart and receipt exports) ---------- */
  function cell(v){
    if (v === null || v === undefined) return '';
    var s = String(v);
    if (/^[=+\-@\t\r]/.test(s) && !/^-?\d+(\.\d+)?(e-?\d+)?$/i.test(s)) s = "'" + s;   /* no formula injection */
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  DOS.csv = function(header, rows, notes){
    var out = (notes || []).map(function(n){ return '# ' + String(n).replace(/[\r\n]+/g, ' '); });
    out.push(header.map(cell).join(','));
    (rows || []).forEach(function(r){ out.push(r.map(cell).join(',')); });
    return out.join('\r\n') + '\r\n';
  };
  DOS.download = function(name, blob){
    try {
      var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name;
      document.body.appendChild(a); a.click();
      setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 1500);
      return true;
    } catch(e){ return false; }
  };
  DOS.slug = function(s){ return String(s == null ? '' : s).replace(/[^A-Za-z0-9_-]+/g, '').slice(0, 24) || 'token'; };

  /* ---------- footer boot ---------- */
  function boot(){
    /* a page that carries the bottom tab bar reserves room for it (pages without a <body> tag too) */
    try { if (document.querySelector('#btabs') && document.body) document.body.classList.add('has-btabs'); } catch(e){}
    var el = document.querySelector('[data-dos-footer]');
    if (!el) return;
    var url = el.getAttribute('data-status-url') || '/api/status';
    var host = el.querySelector('.sf-line') || el;
    var last = null, lat = null, at = 0, iv = null;
    function paint(){ host.innerHTML = DOS.footerHtml(DOS.footerModel(last, lat, at ? (Date.now() - at) / 1000 : 0)); }
    function load(){
      var t0 = (window.performance && performance.now) ? performance.now() : Date.now();
      fetch(url, {cache: 'no-store', headers: {accept: 'application/json'}}).then(function(r){
        var t1 = (window.performance && performance.now) ? performance.now() : Date.now();
        if (!r.ok) throw new Error('status ' + r.status);
        return r.json().then(function(d){ lat = t1 - t0; last = d; at = Date.now(); });
      }).catch(function(){ last = null; lat = null; at = 0; }).then(paint);
    }
    paint(); load();
    iv = setInterval(load, 20000);
    setInterval(paint, 1000);
    document.addEventListener('visibilitychange', function(){
      if (document.hidden){ clearInterval(iv); iv = null; } else if (!iv){ load(); iv = setInterval(load, 20000); }
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
