/* degenOS Trading Terminal Shared Components (Direction A)
   Strict honesty: zero invented data, zero inline on*= handlers.
   Trade execution stays off. Devnet wallet connect lives in wallet-devnet.js. */
(function(){
  'use strict';

  var DOSC = window.DOSComponents = {};
  var WL_KEY = 'dos_watchlist';
  var MIN_LIQ_USD = 10000;
  var MIN_CHART_CANDLES = 24;
  DOSC.MIN_LIQ_USD = MIN_LIQ_USD;
  DOSC.MIN_CHART_CANDLES = MIN_CHART_CANDLES;

  /* Disabled non-custodial execution adapter interface (quote-only mode) */
  window.DOSExecutionAdapter = {
    enabled: false,
    provider: null,
    executeSwap: function(){
      return Promise.reject(new Error('Trading disabled: quote-only preview mode'));
    }
  };

  var CRUDE_STEMS = ['fuck','penis','pussy','cunt','nigg','faggot','retard','porn','hitler','nazi','rapist','whore','slut','dildo','horny','boob','titty','titties','jizz','semen','vagina','bitch','wank','cummies','cumshot','dickbutt'];
  var CRUDE_WORDS = {ass:1,cum:1,sex:1,tit:1,tits:1,fag:1,rape:1,anal:1,nude:1,nsfw:1,kkk:1,cock:1,cocks:1,dick:1,dicks:1,erect:1};
  function isCrude(s){
    var n = String(s||'').toLowerCase().replace(/0/g,'o').replace(/1/g,'i').replace(/3/g,'e').replace(/4/g,'a').replace(/5/g,'s').replace(/7/g,'t').replace(/@/g,'a').replace(/\$/g,'s');
    if (!n) return false;
    var sq = n.replace(/[^a-z]/g,'');
    for (var i=0;i<CRUDE_STEMS.length;i++) if (sq.indexOf(CRUDE_STEMS[i])!==-1) return true;
    var parts = n.split(/[^a-z]+/); parts.push(sq);
    for (var j=0;j<parts.length;j++) if (CRUDE_WORDS[parts[j]]) return true;
    return false;
  }
  function maskSym(sym, mint){
    var s = String(sym || '').trim();
    if (!s || isCrude(s)) return (mint ? String(mint).slice(0, 6) : 'TOKEN');
    return s;
  }
  DOSC.maskSym = maskSym;

  function esc(s){
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  DOSC.esc = esc;

  /* Inline SVG: Geist (and common fallbacks) do not include U+29C9, which rendered as an empty box. */
  function copyCaIcon(){
    return '<svg class="dos-copy-ico" width="12" height="12" viewBox="0 0 16 16" aria-hidden="true" focusable="false">'
      + '<rect x="5" y="1.5" width="9" height="9" rx="1.4" fill="none" stroke="currentColor" stroke-width="1.4"/>'
      + '<path d="M1.5 5.5h7.2c.8 0 1.4.6 1.4 1.4v7.2c0 .8-.6 1.4-1.4 1.4H1.5V5.5z" fill="var(--bg,#0B0E14)" stroke="currentColor" stroke-width="1.4"/>'
      + '</svg>';
  }
  DOSC.copyCaIcon = copyCaIcon;


  function num(v){
    var n = Number(v);
    return (v === null || v === undefined || v === '' || typeof v === 'boolean' || !isFinite(n)) ? null : n;
  }

  function fmtPx(v){
    var n = num(v);
    if (n === null || n <= 0) return 'n/a';
    if (n >= 1000) return '$' + n.toLocaleString('en-US', {maximumFractionDigits: 2});
    if (n >= 1) return '$' + n.toFixed(3);
    if (n >= 0.01) return '$' + n.toFixed(4);
    if (n >= 0.0001) return '$' + n.toFixed(6);
    return '$' + n.toPrecision(3);
  }
  DOSC.fmtPx = fmtPx;

  function fmtUsd(v){
    var n = num(v);
    if (n === null) return 'n/a';
    var a = Math.abs(n), s = n < 0 ? '-' : '';
    if (a >= 1e9) return s + '$' + (a / 1e9).toFixed(2) + 'B';
    if (a >= 1e6) return s + '$' + (a / 1e6).toFixed(2) + 'M';
    if (a >= 1e3) return s + '$' + (a / 1e3).toFixed(1) + 'K';
    return s + '$' + a.toFixed(0);
  }
  DOSC.fmtUsd = fmtUsd;

  function fmtPct(v){
    var n = num(v);
    if (n === null) return '—';
    return (n > 0 ? '+' : '') + n.toFixed(1) + '%';
  }
  DOSC.fmtPct = fmtPct;

  function fmtAgo(tsSec){
    var t = num(tsSec);
    if (!t) return 'n/a';
    var s = Math.max(0, Math.round(Date.now() / 1000 - t));
    if (s < 90) return s + 's ago';
    if (s < 5400) return Math.round(s / 60) + 'm ago';
    if (s < 172800) return (s / 3600).toFixed(1) + 'h ago';
    return Math.round(s / 86400) + 'd ago';
  }
  DOSC.fmtAgo = fmtAgo;

  function fmtAgeMin(m){
    var n = num(m);
    if (n === null) return 'n/a';
    if (n < 60) return Math.round(n) + 'm';
    if (n < 1440) return Math.round(n / 60) + 'h';
    return Math.round(n / 1440) + 'd';
  }

  function normMintKey(m){
    var s = String(m || '').trim();
    return /^0x/i.test(s) ? s.toLowerCase() : s;
  }

  function dedupeByMint(items){
    var out = [], idxByMint = {};
    (items || []).forEach(function(it){
      if (!it || !it.mint) return;
      var k = normMintKey(it.mint);
      if (idxByMint[k] === undefined){
        idxByMint[k] = out.length;
        out.push(it);
      } else {
        var prev = out[idxByMint[k]];
        if ((num(it.liq_usd) || 0) > (num(prev.liq_usd) || 0)) out[idxByMint[k]] = it;
      }
    });
    return out;
  }
  DOSC.dedupeByMint = dedupeByMint;

  function filterAndDedupeTokens(tokens, minLiq){
    var floor = minLiq == null ? MIN_LIQ_USD : Number(minLiq);
    return dedupeByMint(tokens).filter(function(t){
      var liq = num(t.liq_usd);
      return liq !== null && liq >= floor;
    });
  }
  DOSC.filterAndDedupeTokens = filterAndDedupeTokens;

  function pickMostLiquidMint(tokens){
    var list = dedupeByMint(tokens);
    if (!list.length) return '';
    var best = list[0];
    for (var i = 1; i < list.length; i++){
      if ((num(list[i].liq_usd) || 0) > (num(best.liq_usd) || 0)) best = list[i];
    }
    return best.mint || '';
  }
  DOSC.pickMostLiquidMint = pickMostLiquidMint;

  function pickDefaultMint(tokens, candleCounts, minCandles){
    var list = dedupeByMint(tokens || []);
    if (!list.length) return '';
    var minC = minCandles == null ? MIN_CHART_CANDLES : Number(minCandles);
    var counts = candleCounts || {};
    var qualified = list.filter(function(t){
      var n = counts[normMintKey(t.mint)];
      if (n == null) n = counts[t.mint];
      return n != null && n >= minC;
    });
    return pickMostLiquidMint(qualified.length ? qualified : list);
  }
  DOSC.pickDefaultMint = pickDefaultMint;

  function pickDefaultMintAsync(tokens, opts){
    opts = opts || {};
    var minC = opts.minCandles == null ? MIN_CHART_CANDLES : Number(opts.minCandles);
    var tf = opts.tf || 'hour';
    var agg = opts.agg || 1;
    var list = filterAndDedupeTokens(tokens);
    if (!list.length) return Promise.resolve('');
    list = list.slice().sort(function(a, b){ return (num(b.liq_usd) || 0) - (num(a.liq_usd) || 0); });
    var probe = list.slice(0, opts.probeLimit || 12);
    var getJSON = opts.getJSON || function(url){
      return fetch(url, {cache: 'no-store'}).then(function(r){ return r.json(); });
    };
    return Promise.all(probe.map(function(t){
      var net = t.chain ? String(t.chain).toLowerCase() : (/^0x/i.test(t.mint) ? '' : 'solana');
      var url = '/cockpit/api/chart/' + encodeURIComponent(t.mint)
        + '?tf=' + encodeURIComponent(tf) + '&agg=' + encodeURIComponent(agg)
        + '&limit=' + minC + (net ? '&network=' + encodeURIComponent(net) : '');
      return getJSON(url).then(function(d){
        return {mint: t.mint, n: (d && d.candles && d.candles.length) || 0};
      }).catch(function(){ return {mint: t.mint, n: 0}; });
    })).then(function(rows){
      var counts = {};
      rows.forEach(function(r){ counts[normMintKey(r.mint)] = r.n; counts[r.mint] = r.n; });
      return pickDefaultMint(list, counts, minC);
    });
  }
  DOSC.pickDefaultMintAsync = pickDefaultMintAsync;

  function impactTone(pct){
    var n = num(pct);
    if (n === null) return 'var(--text-3)';
    if (n > 5) return 'var(--red)';
    if (n > 1) return 'var(--amber)';
    return 'var(--text)';
  }
  DOSC.impactTone = impactTone;

  function checkLiquidityForQuote(sizeUsd, liqUsd){
    var liq = num(liqUsd);
    var usd = num(sizeUsd);
    if (liq === null || liq <= 0){
      return {ok: false, reason: 'Not enough liquidity to fill', detail: 'Pool liquidity is unknown'};
    }
    if (usd !== null && usd > liq * 0.02){
      return {ok: false, reason: 'Not enough liquidity to fill', detail: 'Trade size exceeds 2% of ' + fmtUsd(liq) + ' pool liquidity'};
    }
    return {ok: true, reason: null, detail: null};
  }
  DOSC.checkLiquidityForQuote = checkLiquidityForQuote;

  function avatarColor(sym){
    var palette = ['#F59E0B','#6366F1','#EC4899','#10B981','#3B82F6','#8B5CF6','#EF4444','#14B8A6'];
    var h = 0, s = String(sym || 'T');
    for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return palette[h % palette.length];
  }

  function avatarHtml(sym, imgUrl, size){
    size = size || 22;
    var ini = esc((String(sym || '?').replace(/^\$/,'')[0] || '?').toUpperCase());
    var bg = avatarColor(sym);
    if (imgUrl){
      return '<span class="dos-av" style="width:'+size+'px;height:'+size+'px;background:'+bg+';color:#0B0D10">'
        + '<span>'+ini+'</span><img src="'+esc(imgUrl)+'" alt="" loading="lazy"></span>';
    }
    return '<span class="dos-av" style="width:'+size+'px;height:'+size+'px;background:'+bg+';color:#0B0D10">'+ini+'</span>';
  }
  if (typeof document !== 'undefined'){
    document.addEventListener('error', function(ev){
      var t = ev && ev.target;
      if (t && t.tagName === 'IMG' && t.parentElement && t.parentElement.classList.contains('dos-av')){
        t.style.display = 'none';
      }
    }, true);
  }

  function pctPill(v, tfLabel){
    var n = num(v);
    var tip = (tfLabel || 'Change') + ' change: ' + (n === null ? 'n/a' : ((n > 0 ? '+' : '') + n.toFixed(1) + '%'));
    var prefix = tfLabel ? '<span class="dos-pill-tf">'+esc(tfLabel)+'</span>' : '';
    if (n === null) return '<span class="pill pill-grey mono" title="'+esc(tip)+'">'+prefix+'—</span>';
    var cls = n > 0 ? 'pill-green' : n < 0 ? 'pill-red' : 'pill-grey';
    return '<span class="pill '+cls+' mono" title="'+esc(tip)+'">'+prefix+(n > 0 ? '+' : '')+n.toFixed(1)+'%</span>';
  }

  function secondaryChgTf(tf){
    if (tf === '6h') return '6h';
    if (tf === '24h') return '24h';
    return '1h';
  }

  function chgForTf(t, tf){
    if (tf === '5m') return t.chg_5m;
    if (tf === '6h') return t.chg_6h;
    if (tf === '24h') return t.chg_24h;
    return t.chg_1h;
  }

  function tagPill(tag){
    var t = String(tag || 'Tracked');
    var cls = 'pill-grey';
    if (t === 'Smart') cls = 'pill-cyan';
    else if (t === 'KOL') cls = 'pill-violet';
    else if (t === 'Sniper') cls = 'pill-orange';
    else if (t === 'Dev') cls = 'pill-red';
    else if (t === 'Bundle') cls = 'pill-rose';
    return '<span class="pill '+cls+'">'+esc(t)+'</span>';
  }

  function downloadCsv(filename, header, rows, notes){
    var txt = (window.DOS && window.DOS.csv)
      ? window.DOS.csv(header, rows, notes)
      : [header].concat(rows).map(function(r){ return r.join(','); }).join('\r\n');
    var blob = new Blob([txt], {type: 'text/csv;charset=utf-8'});
    if (window.DOS && window.DOS.download) return window.DOS.download(filename, blob);
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
  }

  /* Watchlist (localStorage, no account needed) */
  DOSC.watchlist = {
    list: function(){
      try { var d = JSON.parse(localStorage.getItem(WL_KEY) || '[]'); return Array.isArray(d) ? d : []; }
      catch(e){ return []; }
    },
    has: function(mint){ return DOSC.watchlist.list().indexOf(mint) !== -1; },
    toggle: function(mint){
      var xs = DOSC.watchlist.list(), i = xs.indexOf(mint);
      if (i === -1) xs.push(mint); else xs.splice(i, 1);
      try { localStorage.setItem(WL_KEY, JSON.stringify(xs)); } catch(e){}
      return i === -1;
    }
  };

  /* 1) Top Price Ticker Tape */
  DOSC.renderTickerTape = function(el, payload, onSelect){
    if (!el) return;
    var items = dedupeByMint((payload && payload.items) || []);
    var age = num(payload && payload.age_s);
    var stale = !items.length || (age !== null && age >= 75);
    var fixture = !!(payload && payload.mode === 'fixture');   /* public extract: synthetic prices are never "live" */
    var dotCls = !items.length ? 'dos-tape-dot' : (stale || fixture) ? 'dos-tape-dot stale' : 'dos-tape-dot live';
    var lbl = !items.length ? 'No data' : fixture ? 'Fixture prices' : stale ? ('Stale · ' + Math.round((age || 0) / 60) + 'm') : 'Live prices';
    var html = '<div class="dos-tape-status"><span class="'+dotCls+'"></span><span>'+esc(lbl)+'</span></div>'
      + '<div class="dos-tape-track">'
      + (items.length ? items.map(function(it){
          var chg = num(it.chg_1h);
          var cCls = chg === null ? 'dos-tape-na' : chg > 0 ? 'dos-tape-up' : chg < 0 ? 'dos-tape-dn' : 'dos-tape-na';
          return '<div class="dos-tape-item" data-mint="'+esc(it.mint)+'">'
            + '<span class="dos-tape-sym">'+esc(it.symbol)+'</span>'
            + '<span class="dos-tape-px mono">'+esc(fmtPx(it.price_usd))+'</span>'
            + '<span class="'+cCls+' mono">'+esc(fmtPct(chg))+'</span></div>';
        }).join('') : '<span class="dos-tape-na">Feed offline — waiting for price snapshots</span>')
      + '</div>';
    el.innerHTML = html;
    Array.prototype.forEach.call(el.querySelectorAll('.dos-tape-item'), function(node){
      node.addEventListener('click', function(){
        var m = node.getAttribute('data-mint');
        if (m && onSelect) onSelect(m);
      });
    });
  };

  function fmtNum(v, digits){
    var n = num(v);
    if (n === null) return 'n/a';
    return n.toLocaleString('en-US', {maximumFractionDigits: digits == null ? 2 : digits});
  }
  function fmtFunding(v){
    var n = num(v);
    if (n === null) return 'n/a';
    return (n > 0 ? '+' : '') + (n * 100).toFixed(3) + '%';
  }
  function fmtProb(v){
    var n = num(v);
    if (n === null) return 'n/a';
    return (n * 100).toFixed(1) + '%';
  }
  function fmtRemain(s){
    var n = num(s);
    if (n === null) return 'n/a';
    if (n <= 0) return 'ended';
    var d = Math.floor(n / 86400), h = Math.floor((n % 86400) / 3600), m = Math.floor((n % 3600) / 60);
    if (d > 0) return d + 'd ' + h + 'h';
    if (h > 0) return h + 'h ' + m + 'm';
    return Math.max(1, m) + 'm';
  }
  function ageLabel(book){
    if (!book) return 'n/a';
    var age = num(book.age_s);
    var tail = age === null ? 'n/a' : (age + 's');
    if (book.feed === 'fixture') return 'fixture · ' + tail;
    if (book.feed === 'stale') return 'stale · ' + tail;
    if (book.feed === 'down' || book.ok === false) return 'n/a';
    if (book.feed === 'empty') return 'no markets · ' + tail;
    if (book.feed === 'fresh') return tail;
    return 'n/a';
  }
  function feedDot(book){
    var cls = 'dos-feed-dot';
    var real = book && book.ok !== false && book.feed === 'fresh' && book.source && book.source !== 'fixture';
    if (real) cls += ' fresh';
    else if (book && (book.feed === 'stale' || book.feed === 'fixture')) cls += ' stale';
    return '<span class="'+cls+'" aria-hidden="true"></span>';
  }
  function laneToggle(active){
    return '<div class="dos-lane-row" role="tablist" aria-label="Rail">'
      + '<button type="button" class="chip-btn'+(active==='tokens'?' on':'')+'" data-lane="tokens" role="tab">Tokens</button>'
      + '<button type="button" class="chip-btn'+(active==='markets'?' on':'')+'" data-lane="markets" role="tab">Markets</button>'
      + '</div>';
  }
  function wireLane(el, handlers){
    Array.prototype.forEach.call(el.querySelectorAll('[data-lane]'), function(b){
      b.addEventListener('click', function(){ if (handlers.onLane) handlers.onLane(b.getAttribute('data-lane')); });
    });
  }
  DOSC.perpStripFor = function(symbol, book, embedded){
    var base = String(symbol || '').toUpperCase().replace(/-PERP$/, '').replace(/[^A-Z0-9]/g, '');
    if (['SOL', 'BTC', 'ETH', 'HYPE', 'ZEC'].indexOf(base) < 0) return null;
    if (!book && embedded) return embedded;
    var rows = (book && book.markets) || [];
    var row = null;
    for (var i = 0; i < rows.length; i++) if (rows[i].base === base) row = rows[i];
    if (!row && embedded) return embedded;
    var fallback = !!(book && book.fallback);
    return {
      base: base, venue: fallback ? null : 'Velocity',
      mark: row ? row.mark : null,
      oracle: row && !fallback ? row.oracle : null,
      funding_rate: row && !fallback ? row.funding_rate : null,
      open_interest: row && !fallback ? row.open_interest : null,
      skew_long: row && !fallback ? row.skew_long : null,
      feed: book ? book.feed : (embedded && embedded.feed) || 'down',
      source: book ? book.source : (embedded && embedded.source) || 'unavailable',
      age_s: book ? book.age_s : (embedded && embedded.age_s),
      ok: book ? book.ok !== false : !!(embedded && embedded.mark != null),
      fallback: fallback
    };
  };
  DOSC.renderPerpStrip = function(el, strip){
    if (!el) return;
    if (!strip){ el.hidden = true; el.innerHTML = ''; return; }
    el.hidden = false;
    var skew = num(strip.skew_long);
    el.innerHTML = feedDot(strip)
      + '<span class="mono">'+esc(strip.base)+'-PERP</span>'
      + '<span><span class="k">Mark</span> <span class="mono">'+esc(fmtPx(strip.mark))+'</span></span>'
      + '<span><span class="k">Oracle</span> <span class="mono">'+esc(fmtPx(strip.oracle))+'</span></span>'
      + '<span><span class="k">Fund</span> <span class="mono">'+esc(fmtFunding(strip.funding_rate))+'</span></span>'
      + '<span><span class="k">OI</span> <span class="mono">'+esc(fmtNum(strip.open_interest, 2))+'</span></span>'
      + '<span><span class="k">Skew</span> <span class="mono">'+(skew === null ? 'n/a' : Math.round(skew * 100) + '% long')+'</span></span>'
      + '<span class="mono dos-mkt-age">'+esc(ageLabel(strip))+'</span>';
  };

  /* 2) Left Rail Token List */
  DOSC.renderTokenList = function(el, tokens, state, handlers){
    if (!el) return;
    tokens = dedupeByMint(tokens || []);
    var sort = state.sort || 'trending';
    var tf = state.tf || '1h';
    var q = (state.query || '').trim().toLowerCase();
    var activeMint = state.mint || '';
    var wl = DOSC.watchlist.list();

    var filtered = tokens.filter(function(t){
      if (sort === 'watch' && wl.indexOf(t.mint) === -1) return false;
      if (!q) return true;
      return String(t.symbol || '').toLowerCase().indexOf(q) !== -1
        || String(t.mint || '').toLowerCase().indexOf(q) !== -1;
    }).slice();

    if (sort === 'new') filtered.sort(function(a, b){ return (a.age_min || 9999) - (b.age_min || 9999); });
    else if (sort === 'top') filtered.sort(function(a, b){ return (b.mcap_usd || b.liq_usd || 0) - (a.mcap_usd || a.liq_usd || 0); });
    else filtered.sort(function(a, b){ return (b.vol_1h || b.liq_usd || 0) - (a.vol_1h || a.liq_usd || 0); });

    var rowsHtml = filtered.length ? filtered.slice(0, 60).map(function(t){
      var isAct = t.mint === activeMint;
      var starred = wl.indexOf(t.mint) !== -1;
      var volStr = t.vol_1h != null ? ('Vol 1h ' + fmtUsd(t.vol_1h)) : 'Vol 1h n/a';
      var ageStr = fmtAgeMin(t.age_min);
      var tfA = '5m';
      var tfB = secondaryChgTf(tf);
      return '<div class="dos-tok-row'+(isAct?' on':'')+'" data-mint="'+esc(t.mint)+'">'
        + '<div class="dos-tok-top">'
        + '<div class="dos-tok-l">'
        + '<button type="button" class="dos-star'+(starred?' on':'')+'" data-star="'+esc(t.mint)+'" aria-label="Toggle watchlist">&#9733;</button>'
        + avatarHtml(t.symbol, t.image_url, 22)
        + '<div class="dos-tok-meta"><div class="dos-tok-sym">'+esc(maskSym(t.symbol, t.mint))+'</div>'
        + '<div class="dos-tok-sub mono">'+esc(volStr)+' · '+esc(ageStr)+'</div></div>'
        + '</div>'
        + '<div class="dos-tok-r"><div class="dos-tok-px mono">'+esc(fmtPx(t.price_usd))+'</div></div>'
        + '</div>'
        + '<div class="dos-tok-pills">'+pctPill(t.chg_5m, tfA)+pctPill(chgForTf(t, tfB), tfB)+'</div>'
        + '</div>';
    }).join('') : '<div class="dos-empty">'+(tokens.length ? 'No matching tokens.' : 'No data — token feed unavailable.')+'</div>';

    var nNew = tokens.filter(function(t){ return t.trenches_stage === 'new'; }).length;
    var nMig = tokens.filter(function(t){ return t.trenches_stage === 'almost_migrated' || t.trenches_stage === 'migrated'; }).length;

    el.innerHTML =
      '<div class="dos-rail-hd">'
      + laneToggle('tokens')
      + '<div class="dos-sort-row">'
      + '<button type="button" class="chip-btn'+(sort==='trending'?' on':'')+'" data-sort="trending">Trending</button>'
      + '<button type="button" class="chip-btn'+(sort==='new'?' on':'')+'" data-sort="new">New</button>'
      + '<button type="button" class="chip-btn'+(sort==='top'?' on':'')+'" data-sort="top">Top</button>'
      + '<button type="button" class="chip-btn'+(sort==='watch'?' on':'')+'" data-sort="watch" style="margin-left:auto">&#9733; Watch</button>'
      + '</div>'
      + '<div class="dos-filter-row">'
      + '<input class="dos-filter-inp" id="dosRailSearch" type="search" placeholder="Filter tickers..." value="'+esc(state.query || '')+'">'
      + '<div class="dos-tf-mini mono">'
      + '<button type="button" class="'+(tf==='5m'?'on':'')+'" data-rtf="5m">5m</button>'
      + '<button type="button" class="'+(tf==='1h'?'on':'')+'" data-rtf="1h">1h</button>'
      + '</div></div></div>'
      + '<div class="dos-tok-list">'+rowsHtml+'</div>'
      + '<div class="dos-rail-ft"><button type="button" class="dos-trenches-btn" id="dosOpenTrenches">Trenches · New / Migrating</button>'
      + '<span class="mono">'+(tokens.length ? (nNew + ' new · ' + nMig + ' mig') : 'No data')+'</span></div>';

    var inp = el.querySelector('#dosRailSearch');
    if (inp) inp.addEventListener('input', function(){ handlers.onFilter(inp.value); });
    Array.prototype.forEach.call(el.querySelectorAll('[data-sort]'), function(b){
      b.addEventListener('click', function(){ handlers.onSort(b.getAttribute('data-sort')); });
    });
    Array.prototype.forEach.call(el.querySelectorAll('[data-rtf]'), function(b){
      b.addEventListener('click', function(){ handlers.onTf(b.getAttribute('data-rtf')); });
    });
    Array.prototype.forEach.call(el.querySelectorAll('[data-star]'), function(b){
      b.addEventListener('click', function(ev){
        ev.stopPropagation();
        DOSC.watchlist.toggle(b.getAttribute('data-star'));
        handlers.onRefresh();
      });
    });
    Array.prototype.forEach.call(el.querySelectorAll('.dos-tok-row'), function(r){
      r.addEventListener('click', function(){
        var m = r.getAttribute('data-mint');
        if (m) handlers.onSelect(m);
      });
    });
    var tb = el.querySelector('#dosOpenTrenches');
    if (tb && handlers.onTrenches) tb.addEventListener('click', handlers.onTrenches);
    wireLane(el, handlers);
  };

  /* 2b) Markets lane: perps and event markets. Quote-only; rows select a preview. */
  DOSC.renderMarketsLane = function(el, state, handlers){
    if (!el) return;
    var tab = state.tab === 'events' ? 'events' : 'perps';
    var book = tab === 'events' ? state.events : state.perps;
    var q = (state.query || '').trim().toLowerCase();
    var rows = (book && book.markets) ? book.markets.slice() : [];
    if (q){
      rows = rows.filter(function(m){
        var hay = ((m.symbol || '') + ' ' + (m.base || '') + ' ' + (m.question || '')).toLowerCase();
        return hay.indexOf(q) !== -1;
      });
    }
    function shortAddr(addr){
      addr = String(addr || '');
      return addr.length >= 8 ? addr.slice(0, 4) + '…' + addr.slice(-4) : (addr || 'n/a');
    }
    var viewerLine = (tab === 'events' && state.viewer)
      ? '<div class="dos-mkt-viewer mono" title="'+esc(state.viewer)+'">Viewer '+esc(shortAddr(state.viewer))+' · devnet pm-AMM read</div>'
      : '';
    var note = 'n/a';
    if (book && book.ok !== false && book.feed !== 'down'){
      if (tab === 'perps'){
        if (book.feed === 'fixture') note = 'Venue: Velocity · fixture';
        else if (book.fallback) note = 'Velocity unavailable · mark and volume only';
        else if (book.source === 'velocity') note = 'Venue: Velocity';
      } else if (book.feed === 'fixture') note = 'Event markets · fixture';
      else if (book.source === 'pm-amm') note = 'Event markets · devnet';
    }
    var body;
    if (!book || book.ok === false || book.feed === 'down'){
      body = '<div class="dos-empty">n/a — market feed unavailable.</div>';
    } else if (!rows.length){
      body = '<div class="dos-empty">No data — no markets in this feed.</div>';
    } else if (tab === 'events'){
      body = rows.map(function(m){
        return '<button type="button" class="dos-mkt-row'+(m.id===state.selectedId?' on':'')+'" data-kind="event" data-mid="'+esc(m.id)+'">'
          + '<div class="dos-mkt-q">'+esc(m.question || 'n/a')+'</div>'
          + '<div class="dos-mkt-meta mono"><span>YES '+esc(fmtProb(m.yes))+'</span><span>NO '+esc(fmtProb(m.no))+'</span></div>'
          + '<div class="dos-mkt-meta mono"><span>Liq '+(num(m.liquidity_usdc)===null?'n/a':esc(fmtUsd(m.liquidity_usdc)))+'</span>'
          + '<span>'+esc(fmtRemain(m.remaining_s))+'</span></div></button>';
      }).join('');
    } else {
      body = rows.map(function(m){
        var skew = num(m.skew_long);
        return '<button type="button" class="dos-mkt-row'+(m.id===state.selectedId?' on':'')+'" data-kind="perp" data-mid="'+esc(m.id)+'">'
          + '<div class="dos-mkt-top"><span class="dos-tok-sym">'+esc(m.base || m.symbol)+'</span><span class="mono">'+esc(fmtPx(m.mark))+'</span></div>'
          + '<div class="dos-mkt-meta mono"><span>Oracle '+esc(fmtPx(m.oracle))+'</span><span>Fund '+esc(fmtFunding(m.funding_rate))+'</span></div>'
          + '<div class="dos-mkt-meta mono"><span>OI '+esc(fmtNum(m.open_interest, 2))+'</span>'
          + '<span>Skew '+(skew===null?'n/a':Math.round(skew*100)+'% long')+'</span></div></button>';
      }).join('');
    }
    el.innerHTML =
      '<div class="dos-rail-hd">'
      + laneToggle('markets')
      + '<div class="dos-mkt-tabs" role="tablist" aria-label="Markets">'
      + '<button type="button" class="chip-btn'+(tab==='perps'?' on':'')+'" data-mtabk="perps" role="tab">Perps</button>'
      + '<button type="button" class="chip-btn'+(tab==='events'?' on':'')+'" data-mtabk="events" role="tab">Events</button>'
      + '</div>'
      + '<div class="dos-mkt-note">'+feedDot(book)+'<span>'+esc(note)+'</span><span class="mono">'+esc(ageLabel(book))+'</span></div>'
      + viewerLine
      + '<input class="dos-filter-inp" id="dosMktSearch" type="search" placeholder="Filter markets..." value="'+esc(state.query || '')+'">'
      + '</div>'
      + '<div class="dos-mkt-list">'+body+'</div>'
      + '<div class="dos-rail-ft"><span class="mono">Quotes only · no orders</span></div>';
    wireLane(el, handlers);
    Array.prototype.forEach.call(el.querySelectorAll('[data-mtabk]'), function(b){
      b.addEventListener('click', function(){ if (handlers.onTab) handlers.onTab(b.getAttribute('data-mtabk')); });
    });
    var inp = el.querySelector('#dosMktSearch');
    if (inp && handlers.onFilter) inp.addEventListener('input', function(){ handlers.onFilter(inp.value); });
    Array.prototype.forEach.call(el.querySelectorAll('.dos-mkt-row'), function(r){
      r.addEventListener('click', function(){
        if (handlers.onSelect) handlers.onSelect(r.getAttribute('data-kind'), r.getAttribute('data-mid'));
      });
    });
  };

  /* 3) Token Header + Security Chips */
  DOSC.renderTokenHeader = function(el, mint, card, detail){
    if (!el) return;
    card = card || {};
    detail = detail || {};
    var fg = detail.feed_grade || {};
    var rk = detail.risk_cache || {};
    var conc = detail.concentration || {};
    var sym = maskSym(card.symbol || fg.symbol, mint);
    var quoteSym = (card.pair_label && card.pair_label.indexOf('/') !== -1) ? card.pair_label.split('/')[1] : 'SOL';
    var px = card.price_usd || fg.price_usd;
    var chg24 = num(card.change24h != null ? card.change24h : fg.chg_24h);
    var chg1h = num(card.ch_h1 != null ? card.ch_h1 : fg.chg_1h);
    var showChg = chg24 !== null ? chg24 : chg1h;
    var showChgLbl = chg24 !== null ? '24h' : '1h';
    var chgCls = showChg === null ? 'mono' : showChg > 0 ? 'mono dos-tape-up' : showChg < 0 ? 'mono dos-tape-dn' : 'mono';
    var mc = card.mcap_usd || card.fdv_usd || fg.mcap_usd;
    var liq = card.liq_usd != null ? card.liq_usd : fg.liq_usd;
    var vol24 = card.vol24 != null ? card.vol24 : fg.vol_24h;

    var socials = [];
    (card.socials || []).forEach(function(s){
      if (s && s.url) socials.push('<a href="'+esc(s.url)+'" target="_blank" rel="noopener">'+esc(s.type || 'Social')+'</a>');
    });
    (card.websites || []).forEach(function(w){
      if (w && w.url) socials.push('<a href="'+esc(w.url)+'" target="_blank" rel="noopener">'+esc(w.label || 'Web')+'</a>');
    });
    var socHtml = socials.length ? '<span class="dos-socials">'+socials.slice(0, 3).join(' · ')+'</span>' : '<span class="dos-tape-na" style="font-size:11px">No socials</span>';

    var devHist = detail.dev_history;
    var devLine = devHist && devHist.launched != null
      ? 'Dev history: launched ' + devHist.launched + ' tokens' + (devHist.rugged != null ? ' · ' + devHist.rugged + ' rugged' : '')
      : 'Dev history: No data';
    var ageText = card.pair_age && card.pair_age !== '?' ? card.pair_age : (fg.age_min != null ? fmtAgeMin(fg.age_min) + ' old' : 'Age n/a');

    var mintAuth = rk.mint || fg.mint_auth || null;
    var freezeAuth = rk.freeze || fg.freeze_auth || null;
    var top10 = conc.top10_pct != null ? conc.top10_pct : fg.top10_pct;
    var devPct = rk.dev && rk.dev.pct != null ? rk.dev.pct : fg.dev_pct;
    var insiderPct = rk.insider_pct != null ? rk.insider_pct : fg.insider_pct;
    var sniperPct = rk.sniper_pct != null ? rk.sniper_pct : fg.sniper_pct;
    var bundlePct = fg.bundle_held_pct != null ? fg.bundle_held_pct : fg.bundle_launch_pct;
    var lpSt = rk.lp && rk.lp.status ? String(rk.lp.status) : null;

    function secChip(label, val, tone){
      var cls = tone === 'good' ? 'pill-green' : tone === 'bad' ? 'pill-red' : tone === 'warn' ? 'pill-amber' : 'pill-grey';
      return '<span class="pill '+cls+' mono">'+esc(label)+': '+esc(val)+'</span>';
    }
    var secDefs = [
      {label: 'Mint', ready: mintAuth === 'revoked' || mintAuth === 'active',
       val: mintAuth === 'revoked' ? 'Disabled' : 'Active', tone: mintAuth === 'revoked' ? 'good' : 'bad'},
      {label: 'Freeze', ready: freezeAuth === 'revoked' || freezeAuth === 'active',
       val: freezeAuth === 'revoked' ? 'Disabled' : 'Active', tone: freezeAuth === 'revoked' ? 'good' : 'bad'},
      {label: 'Top 10', ready: top10 != null,
       val: top10 != null ? Number(top10).toFixed(1) + '%' : '', tone: top10 >= 40 ? 'bad' : top10 >= 25 ? 'warn' : 'good'},
      {label: 'Dev', ready: devPct != null,
       val: devPct != null ? Number(devPct).toFixed(1) + '%' : '', tone: devPct >= 10 ? 'bad' : devPct >= 5 ? 'warn' : 'good'},
      {label: 'Insiders', ready: insiderPct != null,
       val: insiderPct != null ? Number(insiderPct).toFixed(1) + '%' : '', tone: insiderPct >= 15 ? 'bad' : 'warn'},
      {label: 'Snipers', ready: sniperPct != null,
       val: sniperPct != null ? Number(sniperPct).toFixed(1) + '%' : '', tone: sniperPct >= 15 ? 'bad' : 'warn'},
      {label: 'Bundles', ready: bundlePct != null,
       val: bundlePct != null ? Number(bundlePct).toFixed(1) + '%' : '', tone: bundlePct >= 25 ? 'bad' : bundlePct >= 10 ? 'warn' : 'good'},
      {label: 'LP', ready: !!lpSt,
       val: lpSt ? (lpSt.charAt(0).toUpperCase() + lpSt.slice(1)) : '', tone: lpSt === 'burned' || lpSt === 'locked' ? 'good' : lpSt === 'unlocked' ? 'bad' : 'none'}
    ];
    var chips = [];
    var unsourced = 0;
    secDefs.forEach(function(sd){
      if (sd.ready) chips.push(secChip(sd.label, sd.val, sd.tone));
      else unsourced++;
    });
    if (detail.large_lp_pull){
      chips.push('<span class="pill pill-lp-rem mono">LP Pull Flagged</span>');
    }
    if (unsourced > 0){
      chips.push('<span class="dos-sec-more mono">More checks not scanned yet</span>');
    }

    el.innerHTML =
      '<div class="dos-tok-head-top">'
      + '<div class="dos-tok-id">'
      + avatarHtml(sym, card.image_url, 34)
      + '<div style="min-width:0"><div class="dos-tok-title">'
      + '<h1>'+esc(sym)+' / '+esc(quoteSym)+'</h1>'
      + '<button type="button" class="dos-ca-btn mono" id="dosCopyCa" title="Copy contract address" aria-label="Copy contract address">'+esc(mint ? (mint.slice(0,5)+'…'+mint.slice(-4)) : '—')+' '+copyCaIcon()+'</button>'
      + socHtml
      + '</div><div class="dos-dev-line">'+esc(devLine)+' · '+esc(ageText)+'</div></div>'
      + '</div>'
      + '<div class="dos-tok-metrics">'
      + '<div class="dos-tok-pxbig"><div class="px mono">'+esc(fmtPx(px))+'</div>'
      + '<div class="'+chgCls+'">'+esc(fmtPct(showChg))+' ('+esc(showChgLbl)+')</div></div>'
      + '<div class="dos-tok-kpis">'
      + '<div><div class="k">MC</div><div class="v mono">'+esc(fmtUsd(mc))+'</div></div>'
      + '<div><div class="k">Liq</div><div class="v mono" style="'+(detail.large_lp_pull?'color:var(--lp-rem)':'')+'">'+esc(fmtUsd(liq))+'</div></div>'
      + '<div><div class="k">24h Vol</div><div class="v mono">'+esc(fmtUsd(vol24))+'</div></div>'
      + '</div></div></div>'
      + '<div class="dos-sec-chips">'+chips.join('')+'</div>'
      + '<div class="dos-perp-strip" id="dosPerpStrip" hidden></div>';

    var cpy = el.querySelector('#dosCopyCa');
    if (cpy && mint){
      cpy.addEventListener('click', function(){
        try { navigator.clipboard.writeText(mint); cpy.textContent = 'Copied ✓'; setTimeout(function(){ cpy.innerHTML = esc(mint.slice(0,5)+'…'+mint.slice(-4))+' '+copyCaIcon(); }, 1200); } catch(e){}
      });
    }
  };

  /* 4) Chart Layer Filter Chips + Hover Callout Card + Callouts Strip */
  DOSC.attachChartEnhancements = function(opts){
    var filterEl = opts.filterEl;
    var hoverEl = opts.hoverEl;
    var lpBannerEl = opts.lpBannerEl;
    var calloutsEl = opts.calloutsEl;
    var chartCtrl = opts.chartCtrl;
    if (!chartCtrl || !chartCtrl.onData) return;

    var activeFilters = {smart: true, callers: true, whales: false, fresh: false, dev: true, liq: true};
    var hasData = {smart: false, callers: false, whales: false, fresh: false, dev: false, liq: false};
    var cached = {api: null, markersRes: null, detail: null, entries: []};

    function computeLayerAvailability(m){
      var mk = (m && m.markers) || [];
      var cols = (m && m.callers) || [];
      var lps = (m && m.lp_events) || [];
      hasData.smart = mk.some(function(f){
        var tags = f.tags || ['Tracked'];
        return tags.indexOf('Smart') !== -1 || (tags.indexOf('Dev') === -1 && tags.indexOf('KOL') === -1);
      });
      hasData.callers = cols.length > 0 || mk.some(function(f){ return (f.tags || []).indexOf('KOL') !== -1; });
      hasData.whales = mk.some(function(f){ return (Number(f.sol) || 0) >= 10 || (f.tags || []).indexOf('Whale') !== -1; });
      hasData.fresh = mk.some(function(f){ return (f.tags || []).indexOf('Fresh') !== -1; });
      hasData.dev = mk.some(function(f){ return (f.tags || []).indexOf('Dev') !== -1; }) || lps.some(function(e){ return e.kind === 'dev_tx'; });
      hasData.liq = lps.length > 0;
    }

    function renderFilterBar(){
      if (!filterEl) return;
      var chips = [
        {k:'smart', label:'Smart money', cls:''},
        {k:'callers', label:'Callers', cls:''},
        {k:'whales', label:'Whales', cls:''},
        {k:'fresh', label:'Fresh wallets', cls:''},
        {k:'dev', label:'Dev', cls:''},
        {k:'liq', label:'💧 Liquidity', cls:'lp'}
      ];
      filterEl.innerHTML = chips.map(function(c){
        var avail = !!hasData[c.k];
        var on = avail && !!activeFilters[c.k];
        var cls = 'chip-btn' + (on ? (c.cls === 'lp' ? ' lp-on' : ' on') : '');
        var dis = avail ? '' : ' disabled aria-disabled="true"';
        return '<button type="button" class="'+cls+'" data-gfilter="'+c.k+'"'+dis+'>'+esc(c.label)+'</button>';
      }).join('');
      Array.prototype.forEach.call(filterEl.querySelectorAll('[data-gfilter]'), function(b){
        b.addEventListener('click', function(){
          var k = b.getAttribute('data-gfilter');
          if (!hasData[k]) return;
          activeFilters[k] = !activeFilters[k];
          renderFilterBar();
          applyFilteredMarkers();
        });
      });
    }

    function showHoverCard(entry){
      if (!hoverEl) return;
      if (!entry){ hoverEl.hidden = true; hoverEl.innerHTML = ''; return; }
      hoverEl.hidden = false;
      if (entry.isLp){
        var isRem = entry.kind === 'lp_remove';
        hoverEl.className = 'dos-hover-card ' + (isRem ? 'lp-rem' : entry.kind === 'lp_add' ? 'lp-add' : '');
        hoverEl.innerHTML =
          '<div class="dos-hover-hc-hd"><span style="font-weight:700;color:'+(isRem?'#FFB499':'#93C5FD')+'">'+esc(entry.title)+'</span>'
          + '<button type="button" class="dos-ca-btn" id="dosCloseHc" style="padding:0 5px">✕</button></div>'
          + '<div class="dos-hover-hc-grid">'
          + '<span class="dos-hover-hc-k">Amount</span><span class="dos-hover-hc-v mono">'+(entry.amount_usd != null ? fmtUsd(entry.amount_usd) : (entry.amount_sol != null ? entry.amount_sol.toFixed(2)+' SOL' : 'n/a'))+'</span>'
          + '<span class="dos-hover-hc-k">Pool Share</span><span class="dos-hover-hc-v mono">'+(entry.pool_pct != null ? entry.pool_pct.toFixed(1)+'%' : 'n/a')+'</span>'
          + '<span class="dos-hover-hc-k">Wallet</span><span class="dos-hover-hc-v mono">'+(entry.wallet ? esc(entry.wallet.slice(0,6)+'…'+entry.wallet.slice(-4)) : 'n/a')+'</span>'
          + '<span class="dos-hover-hc-k">Time</span><span class="dos-hover-hc-v mono">'+esc(fmtAgo(entry.ts))+'</span>'
          + '</div>';
      } else {
        hoverEl.className = 'dos-hover-card';
        var wLink = entry.addr ? '<a href="/cockpit/wallet/'+encodeURIComponent(entry.addr)+'" style="color:var(--cyan);font-weight:600">'+esc(entry.label)+' ↗</a>'
          : '<span style="color:var(--violet);font-weight:600">'+esc(entry.label)+'</span>';
        hoverEl.innerHTML =
          '<div class="dos-hover-hc-hd">'+wLink+tagPill((entry.tags && entry.tags[0]) || (entry.isCaller?'KOL':'Tracked'))
          + '<button type="button" class="dos-ca-btn" id="dosCloseHc" style="padding:0 5px">✕</button></div>'
          + '<div class="dos-hover-hc-grid">'
          + '<span class="dos-hover-hc-k">Size</span><span class="dos-hover-hc-v mono">'+(entry.amount_usd != null ? fmtUsd(entry.amount_usd) : (entry.sol != null ? entry.sol.toFixed(2)+' SOL' : 'n/a'))+'</span>'
          + '<span class="dos-hover-hc-k">Entry MC</span><span class="dos-hover-hc-v mono">'+(entry.entry_mc != null ? fmtUsd(entry.entry_mc) : 'n/a')+'</span>'
          + '<span class="dos-hover-hc-k">PnL Since</span><span class="dos-hover-hc-v mono">'+(entry.pnl_pct != null ? fmtPct(entry.pnl_pct) : 'n/a')+'</span>'
          + '<span class="dos-hover-hc-k">Time</span><span class="dos-hover-hc-v mono">'+esc(fmtAgo(entry.ts))+'</span>'
          + '</div>';
      }
      var cl = hoverEl.querySelector('#dosCloseHc');
      if (cl) cl.addEventListener('click', function(){ hoverEl.hidden = true; });
    }

    function applyFilteredMarkers(){
      var api = cached.api, m = cached.markersRes;
      if (!api || !api.times || !api.times.length || !m) return;
      var bucket = api._bucket;
      var entries = [];
      var outMarkers = [];

      function snap(ts){ return bucket ? bucket(ts, api.times) : null; }

      (m.markers || []).forEach(function(f){
        var tags = f.tags || ['Tracked'];
        var isDev = tags.indexOf('Dev') !== -1;
        var isKol = tags.indexOf('KOL') !== -1;
        var isWhale = (Number(f.sol) || 0) >= 10 || tags.indexOf('Whale') !== -1;
        var isFresh = tags.indexOf('Fresh') !== -1;
        var show = (isDev && activeFilters.dev) || (isKol && activeFilters.callers) || (isWhale && activeFilters.whales) || (isFresh && activeFilters.fresh) || (!isDev && !isKol && activeFilters.smart);
        if (!show) return;
        var t = snap(f.ts);
        if (t == null) return;
        var buy = f.side !== 'sell';
        outMarkers.push({
          time: t, position: buy ? 'belowBar' : 'aboveBar',
          color: buy ? '#3DDC84' : '#FF6B5E',
          shape: buy ? 'arrowUp' : 'arrowDown', size: 1,
          text: (isDev ? 'DEV ' : '') + (buy ? 'B ' : 'S ') + (f.wallet_label || '').slice(0, 10)
        });
        entries.push({ts: f.ts, time: t, isLp: false, label: f.wallet_label, addr: f.addr, tags: tags, sol: f.sol, amount_usd: f.amount_usd, entry_mc: f.entry_mc, pnl_pct: f.pnl_pct});
      });

      if (activeFilters.callers){
        (m.callers || []).forEach(function(c){
          var t = snap(c.ts);
          if (t == null) return;
          outMarkers.push({
            time: t, position: 'aboveBar', color: '#A78BFA', shape: 'circle', size: 1,
            text: c.handle ? c.handle.slice(0, 12) : 'KOL'
          });
          entries.push({ts: c.ts, time: t, isLp: false, isCaller: true, label: c.handle, tags: ['KOL'], pnl_pct: c.pnl_pct});
        });
      }

      if (activeFilters.liq){
        (m.lp_events || []).forEach(function(ev){
          var t = snap(ev.ts);
          if (t == null) return;
          var color = '#3B82F6', pos = 'belowBar', shape = 'arrowUp', txt = '+LP';
          if (ev.kind === 'lp_remove'){
            color = ev.flagged ? '#FF6B3D' : '#8B93A7';
            pos = 'aboveBar'; shape = 'arrowDown';
            txt = '-LP' + (ev.pool_pct ? ' ' + Math.round(ev.pool_pct) + '%' : '');
          }
          else if (ev.kind === 'lp_lock' || ev.kind === 'lp_burn'){ color = '#8EA2FF'; pos = 'belowBar'; shape = 'square'; txt = ev.kind === 'lp_burn' ? 'BURN' : 'LOCK'; }
          else if (ev.kind === 'migration'){ color = '#C084FC'; pos = 'aboveBar'; shape = 'square'; txt = 'MIG'; }
          else if (ev.kind === 'dev_tx'){ color = '#F472B6'; pos = 'aboveBar'; shape = 'circle'; txt = 'DEV'; }
          outMarkers.push({time: t, position: pos, color: color, shape: shape, size: 2, text: txt});
          entries.push({ts: ev.ts, time: t, isLp: true, kind: ev.kind, title: ev.label || ev.kind, amount_usd: ev.amount_usd, amount_sol: ev.amount_sol, pool_pct: ev.pool_pct, wallet: ev.wallet});
        });
      }

      outMarkers.sort(function(a, b){ return a.time - b.time; });
      cached.entries = entries;
      chartCtrl.setCustomMarkers(outMarkers);
    }

    function renderCallouts(m, detail){
      var lpCap = m && m.lp_history_captured;
      if (lpBannerEl){
        if (lpCap === false){
          lpBannerEl.hidden = false;
          lpBannerEl.innerHTML = '<span>&#9432; <b>LP history not captured</b> — on-chain pool add/remove events have not been recorded for this mint yet.</span>';
        } else {
          lpBannerEl.hidden = true;
        }
      }
      if (!calloutsEl) return;
      var list = (detail && detail.callouts) || [];
      if (!list.length){
        calloutsEl.innerHTML = '<div class="dos-callout-item" style="cursor:default"><span class="dos-tape-na">No tracked wallet or LP callouts recorded for this token yet.</span></div>';
        return;
      }
      var alerts = list.filter(function(c){ return c.kind === 'lp_remove' && c.flagged; });
      var hist = list.filter(function(c){ return c.kind === 'lp_remove' && !c.flagged; });
      var rest = list.filter(function(c){ return c.kind !== 'lp_remove'; }).slice(0, 4);
      var html = alerts.slice(0, 1).map(function(c){
        return '<button type="button" class="dos-callout-alert" data-jump-ts="'+c.ts+'">'
          + '<span><span class="pill pill-lp-rem mono">ALERT -LP</span> <b style="margin-left:6px">'+esc(c.text)+'</b> · <span class="mono">'+esc(fmtAgo(c.ts))+'</span></span>'
          + '<span style="color:#FFB499;font-size:10.5px">Jump to candle &#8599;</span></button>';
      }).join('');
      if (hist.length || rest.length){
        html += '<div class="dos-callout-grid">' + hist.slice(0, 2).concat(rest).slice(0, 6).map(function(c){
          var cls = c.kind === 'lp_add' ? ' lp-add' : '';
          var pill = c.kind === 'lp_add' ? '<span class="pill pill-lp-add">💧 +LP</span>'
            : c.kind === 'lp_remove' ? '<span class="pill pill-grey mono">LP history</span>'
            : c.kind === 'caller' ? '<span class="pill pill-violet">KOL</span>'
            : '<span class="pill pill-grey">Tracked</span>';
          return '<button type="button" class="dos-callout-item'+cls+'" data-jump-ts="'+c.ts+'">'
            + '<span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+pill+' '+esc(c.text)+'</span>'
            + '<span class="mono" style="color:var(--text-3);flex:none">'+esc(fmtAgo(c.ts))+'</span></button>';
        }).join('') + '</div>';
      }
      calloutsEl.innerHTML = html;
      Array.prototype.forEach.call(calloutsEl.querySelectorAll('[data-jump-ts]'), function(btn){
        btn.addEventListener('click', function(){
          var ts = Number(btn.getAttribute('data-jump-ts'));
          chartCtrl.jumpToTime(ts);
          var hit = cached.entries.filter(function(e){ return Math.abs(e.ts - ts) <= 3600; })[0];
          if (hit) showHoverCard(hit);
        });
      });
    }

    renderFilterBar();
    chartCtrl.onData(function(api, d, m){
      cached.api = api; cached.markersRes = m;
      computeLayerAvailability(m);
      renderFilterBar();
      applyFilteredMarkers();
      renderCallouts(m, cached.detail);
      if (api && api.chart && !api._hoverHooked){
        api._hoverHooked = true;
        try {
          api.chart.subscribeCrosshairMove(function(param){
            if (!param || !param.time){ return; }
            var hit = cached.entries.filter(function(e){ return e.time === param.time; })[0];
            if (hit) showHoverCard(hit);
          });
        } catch(e){}
      }
    });

    return {
      updateDetail: function(detail){
        cached.detail = detail;
        renderCallouts(cached.markersRes, detail);
      },
      jumpToTs: function(ts){
        chartCtrl.jumpToTime(ts);
        var hit = cached.entries.filter(function(e){ return Math.abs(e.ts - ts) <= 3600; })[0];
        if (hit) showHoverCard(hit);
      }
    };
  };

  /* 5) Buy/Sell Split Bar */
  DOSC.renderSplitBar = function(el, card, tf, onTfChange){
    if (!el) return;
    card = card || {};
    var txMap = card.txns || {};
    var row = txMap[tf] || (tf === 'h24' && card.buys24 != null ? {buys: card.buys24, sells: card.sells24} : null);
    var buys = row && row.buys != null ? Number(row.buys) : null;
    var sells = row && row.sells != null ? Number(row.sells) : null;
    var total = (buys !== null && sells !== null) ? (buys + sells) : null;
    var buyPct = (total && total > 0) ? Math.round((buys / total) * 100) : 0;

    var volMap = {m5: card.vol_m5, h1: card.vol_h1, h6: card.vol_h6, h24: card.vol_h24};
    var chgMap = {m5: card.ch_m5, h1: card.ch_h1, h6: card.ch_h6, h24: card.ch_h24};
    var volCur = num(volMap[tf]);

    el.innerHTML =
      '<div style="display:flex;gap:3px;flex-wrap:wrap">'
      + [['m5','5m'],['h1','1h'],['h6','6h'],['h24','24h']].map(function(x){
          var cv = num(chgMap[x[0]]);
          var cStr = cv != null ? (' <span style="color:'+(cv>=0?'var(--green)':'var(--red)')+'">'+fmtPct(cv)+'</span>') : '';
          return '<button type="button" class="chip-btn mono'+(tf===x[0]?' on':'')+'" data-stf="'+x[0]+'">'+x[1]+cStr+'</button>';
        }).join('')
      + '</div>'
      + '<div>'
      + '<div class="dos-bar-lbls"><span>Buys <span class="mono" style="color:var(--green)">'+(buys!=null?buys.toLocaleString():'No data')+'</span></span>'
      + '<span style="color:var(--text-3)">Txns <span class="mono">'+(total!=null?total.toLocaleString():'—')+'</span> · Vol <span class="mono">'+esc(fmtUsd(volCur))+'</span></span>'
      + '<span>Sells <span class="mono" style="color:var(--red)">'+(sells!=null?sells.toLocaleString():'No data')+'</span></span></div>'
      + '<div class="dos-bar-track'+(total?' has-data':'')+'"><div class="dos-bar-buy" style="width:'+buyPct+'%"></div></div>'
      + '</div>'
      + '<div>'
      + '<div class="dos-bar-lbls"><span>Buyers <span class="mono" style="color:var(--text-3)">No data</span></span>'
      + '<span style="color:var(--text-3)">Makers <span class="mono">n/a</span></span>'
      + '<span>Sellers <span class="mono" style="color:var(--text-3)">No data</span></span></div>'
      + '<div class="dos-bar-track"><div class="dos-bar-buy" style="width:0%"></div></div>'
      + '</div>';

    Array.prototype.forEach.call(el.querySelectorAll('[data-stf]'), function(b){
      b.addEventListener('click', function(){ onTfChange(b.getAttribute('data-stf')); });
    });
  };

  /* 6) Lower Tabs: Smart money / Trades / Holders / Order book / Trenches */
  DOSC.renderLowerTabs = function(el, detail, tokens, activeTab, handlers){
    if (!el) return;
    detail = detail || {};
    var tabs = [
      {k:'smart', label:'Smart money'},
      {k:'trades', label:'Trades'},
      {k:'holders', label:'Holders'},
      {k:'dev', label:'Dev history'},
      {k:'book', label:'Order book'},
      {k:'trenches', label:'Trenches'}
    ];
    var bodyHtml = '';
    if (activeTab === 'smart'){
      var sm = detail.smart_money || [];
      bodyHtml = sm.length ? sm.map(function(w){
        var net = num(w.net) || 0;
        var act = net >= 0 ? 'BUY' : 'SELL';
        var actCls = net >= 0 ? 'pill-green' : 'pill-red';
        var tHtml = (w.tags || ['Tracked']).slice(0, 2).map(tagPill).join(' ');
        var wLink = w.addr ? '/cockpit/wallet/' + encodeURIComponent(w.addr) : '#';
        var pnlVal = w.realized_pnl != null ? ((Number(w.realized_pnl)>=0?'+':'')+Number(w.realized_pnl).toFixed(2)+' SOL') : (w.pnl_pct != null ? fmtPct(w.pnl_pct) : ((net>=0?'+':'')+net.toFixed(2)+' SOL'));
        var pnlCol = (w.realized_pnl != null ? Number(w.realized_pnl) : net) >= 0 ? 'var(--green)' : 'var(--red)';
        return '<div class="dos-sm-row">'
          + '<div style="display:flex;align-items:center;gap:6px;min-width:0">'
          + '<a href="'+wLink+'" style="color:var(--cyan);font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+esc(w.wallet || 'wallet')+' &#8599;</a>'
          + tHtml + '</div>'
          + '<div><span class="pill '+actCls+'">'+act+'</span></div>'
          + '<div class="mono" style="text-align:right">'+(w.buy||0).toFixed(2)+' SOL</div>'
          + '<div class="mono dos-sm-hide-mob" style="text-align:right;color:var(--text-2)">'+(w.sell||0).toFixed(2)+' SOL</div>'
          + '<div class="mono" style="text-align:right;color:'+pnlCol+'">'+esc(pnlVal)+'</div>'
          + '</div>';
      }).join('') : '<div class="dos-empty">No data — no tracked smart-money fills on this token yet.</div>';
    } else if (activeTab === 'trades'){
      var tr = detail.recent_trades || [];
      bodyHtml = tr.length ? tr.map(function(t){
        var buy = t.side !== 'sell';
        var wLink = t.addr ? '/cockpit/wallet/' + encodeURIComponent(t.addr) : '#';
        return '<div class="dos-sm-row">'
          + '<div><a href="'+wLink+'" style="color:var(--cyan);font-weight:600">'+esc(t.wallet_label)+' &#8599;</a></div>'
          + '<div><span class="pill '+(buy?'pill-green':'pill-red')+'">'+(buy?'BUY':'SELL')+'</span></div>'
          + '<div class="mono" style="text-align:right">'+Number(t.sol||0).toFixed(3)+' SOL</div>'
          + '<div class="mono dos-sm-hide-mob" style="text-align:right;color:var(--text-3)">'+(t.tx?esc(t.tx.slice(0,8))+'…':'—')+'</div>'
          + '<div class="mono" style="text-align:right;color:var(--text-3)">'+esc(fmtAgo(t.ts))+'</div>'
          + '</div>';
      }).join('') : '<div class="dos-empty">No data — no tracked tape fills recorded for this token.</div>';
    } else if (activeTab === 'holders'){
      var conc = detail.concentration || {};
      var hs = conc.holders || conc.top_holders || [];
      bodyHtml = hs.length ? hs.slice(0, 20).map(function(h){
        var pct = num(h.pct != null ? h.pct : h.percentage) || 0;
        var addr = h.address || h.addr || '';
        return '<div class="dos-sm-row">'
          + '<div style="min-width:0"><a href="/cockpit/wallet/'+encodeURIComponent(addr)+'" class="mono" style="color:var(--cyan)">'+esc(h.label || (addr ? addr.slice(0,6)+'…'+addr.slice(-4) : 'holder'))+'</a>'
          + '<div class="dos-holder-bar"><div style="width:'+Math.min(100, pct)+'%"></div></div></div>'
          + '<div>'+tagPill(h.kind || 'Tracked')+'</div>'
          + '<div class="mono" style="text-align:right">'+pct.toFixed(2)+'%</div>'
          + '<div class="dos-sm-hide-mob"></div><div></div>'
          + '</div>';
      }).join('') : '<div class="dos-empty">No data — top holder breakdown unavailable from free cache right now.</div>';
    } else if (activeTab === 'dev'){
      var dh = detail.dev_history || {};
      var lCnt = dh.launched != null ? String(dh.launched) : 'No data';
      var mPct = dh.migrated_pct != null ? Number(dh.migrated_pct).toFixed(1) + '%' : 'No data';
      var rCnt = dh.rugged != null ? String(dh.rugged) : 'No data';
      var fWal = dh.funding_wallet ? (String(dh.funding_wallet).slice(0, 6) + '…' + String(dh.funding_wallet).slice(-4)) : 'No data';
      var dTokens = dh.tokens || [];
      bodyHtml = '<div class="dos-dev-grid" style="padding:10px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px">'
        + '<div class="panel-dashed dos-stat-card"><div style="font-size:10.5px;color:var(--text-3)">Launches</div><div class="mono" style="font-size:14px;font-weight:700;margin-top:3px">'+esc(lCnt)+'</div></div>'
        + '<div class="panel-dashed dos-stat-card"><div style="font-size:10.5px;color:var(--text-3)">Migrated %</div><div class="mono" style="font-size:14px;font-weight:700;margin-top:3px">'+esc(mPct)+'</div></div>'
        + '<div class="panel-dashed dos-stat-card"><div style="font-size:10.5px;color:var(--text-3)">Rugged</div><div class="mono" style="font-size:14px;font-weight:700;margin-top:3px">'+esc(rCnt)+'</div></div>'
        + '<div class="panel-dashed dos-stat-card"><div style="font-size:10.5px;color:var(--text-3)">Funding wallet</div><div class="mono" style="font-size:12px;font-weight:600;margin-top:4px">'+esc(fWal)+'</div></div>'
        + '</div>'
        + (dTokens.length ? dTokens.slice(0, 8).map(function(dt){
            return '<div class="dos-sm-row"><div>'+esc(dt.symbol || dt.mint || 'token')+'</div>'
              + '<div><span class="pill '+(dt.migrated?'pill-green':'pill-incomplete')+'">'+(dt.migrated?'Migrated':'Not migrated')+'</span></div>'
              + '<div class="mono" style="text-align:right">'+esc(fmtUsd(dt.mcap_usd))+'</div>'
              + '<div class="dos-sm-hide-mob"></div><div class="mono" style="text-align:right;color:var(--text-3)">'+esc(fmtAgo(dt.ts))+'</div></div>';
          }).join('') : '<div class="dos-empty" style="padding-top:4px">No data — dev launch history and funding wallet not captured for this mint yet.</div>');
    } else if (activeTab === 'book'){
      var ob = detail.order_book || {};
      bodyHtml = '<div class="dos-empty"><span class="pill pill-incomplete" style="margin-bottom:6px">No data</span><div>'+esc(ob.note || 'Order book requires paid CLOB feed')+'</div></div>';
    } else if (activeTab === 'trenches'){
      var nw = (tokens || []).filter(function(t){ return t.trenches_stage === 'new'; }).slice(0, 6);
      var am = (tokens || []).filter(function(t){ return t.trenches_stage === 'almost_migrated'; }).slice(0, 6);
      var mg = (tokens || []).filter(function(t){ return t.trenches_stage === 'migrated'; }).slice(0, 6);
      function tCol(title, arr){
        var inner = arr.length ? arr.map(function(t){
          return '<div class="dos-tok-row" data-tmint="'+esc(t.mint)+'" style="min-height:38px;padding:4px 6px">'
            + '<span class="dos-tok-sym">'+esc(t.symbol)+'</span>'
            + '<span class="mono" style="font-size:10.5px;color:var(--text-3)">MC '+esc(fmtUsd(t.mcap_usd))+'</span>'
            + '</div>';
        }).join('') : '<div class="dos-empty" style="padding:10px 4px">No data</div>';
        return '<div class="dos-trench-col"><h3>'+esc(title)+' ('+arr.length+')</h3>'+inner+'</div>';
      }
      bodyHtml = '<div class="dos-trenches-grid">'
        + tCol('New', nw) + tCol('About to migrate', am) + tCol('Migrated', mg) + '</div>';
    }

    el.innerHTML =
      '<div class="dos-tabs-hd"><div class="dos-tabs-row">'
      + tabs.map(function(tb){
          return '<button type="button" class="dos-tab-btn'+(activeTab===tb.k?' on':'')+'" data-ltab="'+tb.k+'">'+esc(tb.label)+'</button>';
        }).join('')
      + '</div><div style="display:flex;align-items:center;gap:10px">'
      + '<button type="button" class="dos-csv-link mono" id="dosTabCsv">.csv export</button>'
      + '<span style="font-size:10.5px;color:var(--text-3)">Entity links open wallet profile</span>'
      + '</div></div>'
      + '<div>'+bodyHtml+'</div>';

    Array.prototype.forEach.call(el.querySelectorAll('[data-ltab]'), function(b){
      b.addEventListener('click', function(){ handlers.onTab(b.getAttribute('data-ltab')); });
    });
    Array.prototype.forEach.call(el.querySelectorAll('[data-tmint]'), function(r){
      r.addEventListener('click', function(){ handlers.onSelect(r.getAttribute('data-tmint')); });
    });
    var csvB = el.querySelector('#dosTabCsv');
    if (csvB){
      csvB.addEventListener('click', function(){
        var hdr = ['wallet','tags','buy_sol','sell_sol','net_sol'];
        var rows = (detail.smart_money || []).map(function(w){ return [w.addr || w.wallet, (w.tags||[]).join('|'), w.buy, w.sell, w.net]; });
        downloadCsv('degenos-' + activeTab + '.csv', hdr, rows, ['Source: degenOS tape & wallet_tags']);
      });
    }
  };

  /* 7) Bottom Grid: Real Stat Tiles + X Caller Posts & Reserved Trollbox */
  DOSC.renderStatsAndFeed = function(statsEl, feedEl, detail){
    detail = detail || {};
    var st = detail.stats || {};
    var tiles = st.tiles || [];
    var card = detail.card || {};

    if (statsEl){
      var tileHtml = tiles.slice(0, 2).map(function(t){
        var val = t.v != null ? (t.fmt === 'usd' ? fmtUsd(t.v) : Number(t.v).toLocaleString()) : null;
        if (val === null){
          return '<div class="panel-dashed dos-stat-card">'
            + '<div class="dos-stat-card-hd"><span>'+esc(t.k)+'</span><span style="color:var(--text-3)">.csv</span></div>'
            + '<div style="margin:5px 0"><span class="pill pill-incomplete">No data</span> <span style="font-size:11px;color:var(--text-3)">Unavailable</span></div>'
            + '<div class="dos-stat-card-src">Source: '+esc(st.source || 'unavailable')+'</div></div>';
        }
        return '<div class="panel dos-stat-card">'
          + '<div class="dos-stat-card-hd"><span>'+esc(t.k)+'</span><button type="button" class="dos-csv-link mono" data-scsv="'+esc(t.k)+'">.csv</button></div>'
          + '<div class="dos-stat-card-val mono">'+esc(val)+'</div>'
          + '<div class="dos-stat-card-src">Source: '+esc(st.source || 'public DEX pair data')+'</div></div>';
      }).join('');

      var poolStr = (card.pooled_base && card.pooled_quote) ? (card.pooled_base + ' · ' + card.pooled_quote) : null;
      var wideCard = poolStr
        ? '<div class="panel dos-stat-card" style="display:flex;justify-content:space-between;align-items:center">'
          + '<div><div style="font-size:11px;color:var(--text-2)">Pooled Liquidity Depth</div>'
          + '<div class="mono" style="font-size:13px;font-weight:600;margin-top:2px">'+esc(poolStr)+'</div></div>'
          + '<div style="text-align:right;font-size:10px;color:var(--text-3)"><button type="button" class="dos-csv-link mono" data-scsv="pool">.csv</button><div>Source: public DEX pair data</div></div></div>'
        : '<div class="panel-dashed dos-stat-card"><div style="font-size:11px;color:var(--text-2)">Pooled Liquidity Depth</div><div style="margin:4px 0"><span class="pill pill-incomplete">No data</span></div><div class="dos-stat-card-src">Source: public DEX pair data</div></div>';

      statsEl.innerHTML = '<div class="dos-stat-cards">' + tileHtml + '</div>' + wideCard;
      Array.prototype.forEach.call(statsEl.querySelectorAll('[data-scsv]'), function(b){
        b.addEventListener('click', function(){
          downloadCsv('degenos-stats.csv', ['metric','value','source'],
            tiles.map(function(t){ return [t.k, t.v == null ? 'No data' : t.v, st.source || '']; }));
        });
      });
    }

    if (feedEl){
      var posts = detail.social_feed || [];
      var postsHtml = posts.length ? posts.slice(0, 3).map(function(p){
        var pnl = num(p.pnl_pct);
        var pCls = pnl === null ? 'pill-grey' : pnl > 0 ? 'pill-green' : pnl < 0 ? 'pill-red' : 'pill-grey';
        var pTxt = pnl === null ? 'Entry n/a' : ((pnl > 0 ? '+' : '') + pnl.toFixed(1) + '% since');
        return '<div class="dos-post">'
          + '<div class="dos-post-hd"><div style="display:flex;align-items:center;gap:6px">'
          + avatarHtml(p.handle, null, 20)
          + '<span style="font-weight:600;font-size:11.5px">'+esc(p.handle)+'</span>'
          + '<span class="mono" style="font-size:10px;color:var(--text-3)">'+esc(fmtAgo(p.ts))+'</span>'
          + '</div><span class="pill '+pCls+' mono" style="font-size:10px">'+esc(pTxt)+'</span></div>'
          + '<div class="dos-post-txt">'+esc(p.text || ('Called at ' + fmtPx(p.price_at_call)))+'</div>'
          + '</div>';
      }).join('') : '<div class="dos-empty" style="padding:12px 6px"><span class="pill pill-incomplete">No data</span> <span style="margin-left:6px">No recorded caller posts for this token.</span></div>';

      feedEl.innerHTML =
        '<div class="panel dos-feed-box">'
        + '<div><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">'
        + '<span style="font-size:12px;font-weight:600">𝕏 Caller Posts</span>'
        + '<span style="font-size:10px;color:var(--text-3)">Source: degenOS caller ledger</span></div>'
        + postsHtml + '</div>'
        + '<div class="panel-dashed dos-trollbox">'
        + '<span>Trollbox · Chat coming soon</span>'
        + '<span class="pill pill-grey" style="font-size:9.5px">Reserved</span>'
        + '</div></div>';
    }
  };

  /* 8) Quote-Only TradePanel + Safety Grade + Mobile Quote Bottom Sheet */
  DOSC.renderTradePanel = function(panelEl, gradeEl, sheetEl, stickyEl, opts){
    var state = {side: 'buy', usd: 500, quote: null, loading: false, error: null, liqBlocked: null, preview: null};

    function marketHtml(isSheet){
      var p = state.preview || {};
      var rows = p.kind === 'event'
        ? [['YES', fmtProb(p.yes)], ['NO', fmtProb(p.no)],
           ['Liquidity', num(p.liquidity_usdc) === null ? 'n/a' : fmtUsd(p.liquidity_usdc)],
           ['Time left', fmtRemain(p.remaining_s)], ['Age', ageLabel(p)]]
        : [['Mark', fmtPx(p.mark)], ['Oracle', fmtPx(p.oracle)], ['Funding', fmtFunding(p.funding_rate)],
           ['Open interest', fmtNum(p.open_interest, 2)],
           ['Long skew', num(p.skew_long) === null ? 'n/a' : Math.round(p.skew_long * 100) + '% long'],
           ['Age', ageLabel(p)]];
      var title = p.kind === 'event' ? (p.question || 'Event quote') : ((p.base || p.symbol || 'Perp') + ' mark');
      return (isSheet ? '<div class="dos-sheet-grab"></div><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:9px"><span style="font-weight:700;font-size:14px">Quote preview</span><button type="button" class="dos-ca-btn" id="dosCloseSheet">Close ✕</button></div>' : '')
        + '<div class="dos-mkt-kicker">'+esc(title)+'</div>'
        + '<div class="dos-quote-summary">'
        + rows.map(function(r){
            return '<div class="dos-quote-row"><span style="color:var(--text-3)">'+esc(r[0])+'</span><span class="mono" style="font-weight:650;text-align:right">'+esc(r[1])+'</span></div>';
          }).join('')
        + (p.ok === false ? '<div style="color:var(--text-3);font-size:10.5px">n/a</div>' : '')
        + '</div>'
        + '<button type="button" class="dos-connect-disabled" disabled aria-disabled="true" title="Execution is disabled in this build: quotes only, no transactions">Trading disabled · quotes only</button>';
    }
    var SOL_PRICE_FALLBACK = 180;
    var quoteTimer = null;

    function currentLiqUsd(){
      var c = opts.card || {}, fg = (opts.detail && opts.detail.feed_grade) || {};
      return c.liq_usd != null ? c.liq_usd : fg.liq_usd;
    }

    function fetchQuote(){
      var mint = opts.mint;
      if (!mint) return;
      var guard = checkLiquidityForQuote(state.usd, currentLiqUsd());
      if (!guard.ok){
        state.loading = false; state.quote = null; state.error = null; state.liqBlocked = guard;
        paintAll();
        return;
      }
      state.liqBlocked = null;
      state.loading = true; state.error = null;
      paintAll();
      var sizeSol = Math.max(0.05, Math.min(200, state.usd / SOL_PRICE_FALLBACK));
      var url = '/cockpit/api/trade/quote?mint=' + encodeURIComponent(mint)
        + '&side=' + encodeURIComponent(state.side)
        + (state.side === 'buy' ? ('&size_usd=' + encodeURIComponent(state.usd) + '&size_sol=' + sizeSol.toFixed(3)) : '&pct=50');
      fetch(url, {cache: 'no-store'}).then(function(r){ return r.json(); }).then(function(d){
        state.loading = false;
        if (d && d.ok){ state.quote = d; state.error = null; }
        else { state.quote = null; state.error = (d && d.error) || 'No quote route'; }
        paintAll();
      }).catch(function(){
        state.loading = false; state.quote = null; state.error = 'Quote feed offline';
        paintAll();
      });
    }

    function quoteHtml(isSheet){
      if (state.preview) return marketHtml(isSheet);
      var sym = (opts.card && opts.card.symbol) || (opts.mint ? opts.mint.slice(0, 6) : 'TOKEN');
      var q = state.quote;
      var outTxt = 'No data';
      if (state.liqBlocked) outTxt = state.liqBlocked.reason;
      else if (state.loading) outTxt = 'quoting…';
      else if (q && q.deferred) outTxt = q.note || 'Sized at sign time';
      else if (q && q.out_amount_raw){
        outTxt = state.side === 'buy' ? (Number(q.out_amount_raw) / 1e6).toLocaleString('en-US', {maximumFractionDigits: 2}) + ' ' + sym
          : (Number(q.out_amount_raw) / 1e9).toFixed(4) + ' SOL';
      }
      var impN = (q && q.price_impact_pct != null) ? Number(q.price_impact_pct) : null;
      if (impN != null && !isFinite(impN)) impN = null;
      var imp = (impN != null) ? (impN.toFixed(2) + '%') : 'n/a';
      var slp = (q && q.slippage_bps != null) ? ((q.slippage_bps / 100).toFixed(2) + '%') : '3.00%';
      var fee = (q && q.fee_bps != null) ? ((q.fee_bps / 100).toFixed(2) + '%') : 'n/a';

      return (isSheet ? '<div class="dos-sheet-grab"></div><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:9px"><span style="font-weight:700;font-size:14px">'+esc(sym)+' Quote preview</span><button type="button" class="dos-ca-btn" id="dosCloseSheet">Close ✕</button></div>' : '')
        + '<div class="dos-bs-switch">'
        + '<button type="button" class="dos-bs-btn'+(state.side==='buy'?' on-buy':'')+'" data-side="buy">Buy</button>'
        + '<button type="button" class="dos-bs-btn'+(state.side==='sell'?' on-sell':'')+'" data-side="sell">Sell</button>'
        + '</div>'
        + '<div style="font-size:11px;color:var(--text-2);margin-bottom:4px;display:flex;justify-content:space-between">'
        + '<span>'+(state.side==='buy'?'Amount (USDC)':'Sell share')+'</span><span class="mono" style="color:var(--text-3)">Quote preview</span></div>'
        + '<div class="dos-amt-box"><input class="mono" id="'+(isSheet?'dosAmtS':'dosAmtD')+'" type="number" min="1" step="10" value="'+esc(state.usd)+'"><span class="mono" style="font-size:11px;color:var(--text-2)">USDC</span></div>'
        + '<div class="dos-presets">'
        + [100, 500, 1000].map(function(v){
            return '<button type="button" class="dos-preset mono'+(state.usd===v?' on':'')+'" data-preset="'+v+'">$'+(v===1000?'1k':v)+'</button>';
          }).join('')
        + '</div>'
        + '<div class="dos-quote-summary">'
        + '<div class="dos-quote-row"><span style="color:var(--text-2)">You get</span><span class="mono" style="font-weight:700">'+esc(outTxt)+'</span></div>'
        + '<div class="dos-quote-row"><span style="color:var(--text-3)">Price impact / Slippage</span><span class="mono"><span style="color:'+impactTone(impN)+'">'+esc(imp)+'</span> / <span style="color:var(--text)">'+esc(slp)+'</span></span></div>'
        + '<div class="dos-quote-row"><span style="color:var(--text-3)">Route fee</span><span class="mono">'+esc(fee)+'</span></div>'
        + (state.liqBlocked ? '<div style="color:var(--text-3);font-size:10.5px">'+esc(state.liqBlocked.detail)+'</div>' : state.error ? '<div style="color:var(--text-3);font-size:10.5px">'+esc(state.error)+'</div>' : '')
        + '</div>'
        + '<button type="button" class="dos-connect-disabled" disabled aria-disabled="true" title="Execution is disabled in this build: quotes only, no transactions">Trading disabled · quotes only</button>';
    }

    function wireTradeBox(root){
      if (!root) return;
      Array.prototype.forEach.call(root.querySelectorAll('[data-side]'), function(b){
        b.addEventListener('click', function(){ state.side = b.getAttribute('data-side'); fetchQuote(); });
      });
      Array.prototype.forEach.call(root.querySelectorAll('[data-preset]'), function(b){
        b.addEventListener('click', function(){ state.usd = Number(b.getAttribute('data-preset')); fetchQuote(); });
      });
      var inp = root.querySelector('input[type="number"]');
      if (inp){
        inp.addEventListener('input', function(){
          var v = Number(inp.value);
          if (v > 0){
            state.usd = v;
            clearTimeout(quoteTimer);
            quoteTimer = setTimeout(fetchQuote, 350);
          }
        });
      }
      var cl = root.querySelector('#dosCloseSheet');
      if (cl && opts.onCloseSheet) cl.addEventListener('click', opts.onCloseSheet);
    }

    function paintGrade(){
      if (!gradeEl) return;
      var detail = opts.detail || {};
      var fg = detail.feed_grade || {};
      var rk = detail.risk_cache || {};
      var conc = detail.concentration || {};
      var g = fg.grade || fg.verdict || 'INCOMPLETE';
      var gCls = g === 'PASS' ? 'pill-green' : g === 'AVOID' ? 'pill-red' : g === 'WATCH' ? 'pill-amber' : 'pill-incomplete';
      var rt = fg.rt_cost_pct != null ? ('$' + (500 * fg.rt_cost_pct / 100).toFixed(2) + ' (' + fg.rt_cost_pct.toFixed(1) + '%)') : 'No data';
      var lp = rk.lp || {};
      var lpTxt = lp.status ? lp.status : 'No data';

      gradeEl.innerHTML =
        '<div class="dos-grade-hd"><div><div style="font-size:12px;font-weight:600">Safety Grade</div>'
        + '<div style="font-size:10.5px;color:var(--text-3)">Cost to trade $500: <span class="mono">'+esc(rt)+'</span></div></div>'
        + '<span class="pill '+gCls+' mono" style="font-size:12px;padding:4px 10px">'+esc(g)+'</span></div>'
        + '<div class="dos-grade-list">'
        + (detail.large_lp_pull
            ? '<div class="dos-grade-item"><span>Liquidity Pool Alert</span><span class="pill pill-lp-rem mono">Large LP Pull</span></div>'
            : (function(){
                var evs = detail.lp_events || [];
                var hist = null;
                evs.forEach(function(e){
                  if (e.kind === 'lp_remove' && e.large && !e.flagged) hist = e;
                });
                return hist ? '<div class="dos-grade-item"><span>Liquidity Pool</span><span class="pill pill-grey mono">'+esc(hist.label || 'LP history')+'</span></div>' : '';
              })())
        + (function(){
            var m = rk.mint || fg.mint_auth, f = rk.freeze || fg.freeze_auth;
            var mfCls = (m==='revoked'&&f==='revoked') ? 'pill-green' : (m==='active'||f==='active') ? 'pill-red' : 'pill-incomplete';
            var mfTxt = (m==='revoked'&&f==='revoked') ? 'PASS · Revoked' : (m==='active'||f==='active') ? 'Active (Risk)' : (m==='revoked'||f==='revoked') ? 'Partial' : 'Not scanned';
            var t10 = conc.top10_pct != null ? conc.top10_pct : fg.top10_pct;
            var t10Cls = t10 != null ? (Number(t10) >= 40 ? 'pill-red' : Number(t10) >= 25 ? 'pill-amber' : 'pill-green') : 'pill-incomplete';
            return '<div class="dos-grade-item"><span>Mint &amp; Freeze</span><span class="pill '+mfCls+'">'+esc(mfTxt)+'</span></div>'
              + '<div class="dos-grade-item"><span>Top 10 Holders</span><span class="pill '+t10Cls+' mono">'+esc(t10!=null?Number(t10).toFixed(1)+'%':'Not scanned')+'</span></div>';
          })()
        + '<div class="dos-grade-item"><span>LP Lock Status</span><span class="pill '+(lp.status==='burned'||lp.status==='locked'?'pill-green':lp.status==='unlocked'?'pill-red':'pill-incomplete')+'">'+esc(lpTxt)+'</span></div>'
        + '<div class="dos-grade-item"><span>Model</span><span class="mono" style="color:var(--text-3)">'+esc(fg.grade_model_version || 'sol-2026.11.0-v1')+'</span></div>'
        + '</div>';
    }

    function paintAll(){
      if (panelEl){ panelEl.innerHTML = quoteHtml(false); wireTradeBox(panelEl); }
      if (sheetEl){ sheetEl.innerHTML = quoteHtml(true); wireTradeBox(sheetEl); }
      if (stickyEl){
        if (state.preview){
          var p = state.preview;
          var summary = p.kind === 'event'
            ? ('YES ' + fmtProb(p.yes) + ' · NO ' + fmtProb(p.no))
            : ('Mark ' + fmtPx(p.mark));
          stickyEl.innerHTML =
            '<div style="flex:1;min-width:0"><div style="font-size:10px;color:var(--text-3)">Quote preview</div>'
            + '<div class="mono" style="font-size:12px;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+esc(summary)+'</div></div>'
            + '<button type="button" class="btn-buy" id="dosMobPreview">Preview</button>';
          var pv = stickyEl.querySelector('#dosMobPreview');
          if (pv && opts.onOpenSheet) pv.addEventListener('click', function(){ opts.onOpenSheet(); });
        } else {
          var sym = (opts.card && opts.card.symbol) || 'TOKEN';
          var q = state.quote;
          var summary2 = state.liqBlocked ? 'Not enough liquidity' : (q && q.out_amount_raw ? ((Number(q.out_amount_raw)/1e6).toFixed(1) + ' ' + sym) : 'Quote preview');
          stickyEl.innerHTML =
            '<div style="flex:1;min-width:0"><div style="font-size:10px;color:var(--text-3)">Quote $'+esc(state.usd)+' USDC</div>'
            + '<div class="mono" style="font-size:12px;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'+esc(summary2)+'</div></div>'
            + '<button type="button" class="btn-buy" id="dosMobBuy">Buy</button>'
            + '<button type="button" class="btn-sell" id="dosMobSell">Sell</button>';
          var mb = stickyEl.querySelector('#dosMobBuy');
          var ms = stickyEl.querySelector('#dosMobSell');
          if (mb && opts.onOpenSheet) mb.addEventListener('click', function(){ state.side = 'buy'; fetchQuote(); opts.onOpenSheet(); });
          if (ms && opts.onOpenSheet) ms.addEventListener('click', function(){ state.side = 'sell'; fetchQuote(); opts.onOpenSheet(); });
        }
      }
      paintGrade();
    }

    paintAll();
    fetchQuote();
    return {
      setToken: function(mint, card, detail){
        opts.mint = mint; opts.card = card; opts.detail = detail;
        if (!state.preview) fetchQuote();
        else paintAll();
      },
      showMarket: function(preview){
        state.preview = preview || null;
        if (!state.preview) fetchQuote();
        else paintAll();
      }
    };
  };
})();
