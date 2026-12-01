/* Devnet wallet session for the public extract.
   Connect and disconnect through the Wallet Standard registry (app-ready detail is
   {register}, and the register-wallet detail is a callback that receives that object).
   The cluster is hard-coded to solana:devnet. A mainnet report is refused.
   The only signature this file requests is an ownership message.
   Balances come from this origin. Nothing here stores a key or enables trading. */
(function () {
  'use strict';

  var DEVNET_CHAIN = 'solana:devnet';
  var MAINNET_CHAINS = { 'solana:mainnet': 1, 'solana:mainnet-beta': 1 };
  var ALLOWED = {
    'standard:connect': 1,
    'standard:disconnect': 1,
    'standard:events': 1,
    'solana:signMessage': 1
  };
  var B58 = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

  var state = {
    wallets: [],
    wallet: null,
    account: null,
    off: null,
    balance: '',
    proof: '',
    notice: '',
    noticeWarn: false,
    busy: '',
    picking: false,
    empty: false
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function trunc(addr) {
    addr = String(addr || '');
    if (addr.length < 8) return addr || 'n/a';
    return addr.slice(0, 4) + '…' + addr.slice(-4);
  }

  function walletLabel(w) {
    var name = String(w && w.name || 'Wallet').replace(/\s+/g, ' ').trim();
    if (!name) name = 'Wallet';
    if (name.length > 28) name = name.slice(0, 28);
    return name;
  }

  function feature(wallet, key) {
    if (!ALLOWED[key] || !wallet || !wallet.features) return null;
    return wallet.features[key] || null;
  }

  function accountAddress(account) {
    var addr = account && account.address;
    if (typeof addr !== 'string' || !B58.test(addr)) return '';
    return addr;
  }

  function listedChains(wallet, account) {
    var fromAccount = account && account.chains;
    if (fromAccount && fromAccount.length) return fromAccount;
    var fromWallet = wallet && wallet.chains;
    return (fromWallet && fromWallet.length) ? fromWallet : [];
  }

  function classify(wallet, account) {
    var list = listedChains(wallet, account);
    var dev = false;
    var main = false;
    var i;
    for (i = 0; i < list.length; i++) {
      var c = String(list[i]);
      if (c === DEVNET_CHAIN) dev = true;
      if (MAINNET_CHAINS[c]) main = true;
    }
    var active = '';
    if (account && typeof account.chain === 'string') active = account.chain;
    else if (account && typeof account.activeChain === 'string') active = account.activeChain;
    else if (wallet && typeof wallet.chain === 'string') active = wallet.chain;
    else if (wallet && typeof wallet.activeChain === 'string') active = wallet.activeChain;
    if (active === DEVNET_CHAIN) dev = true;
    if (MAINNET_CHAINS[active]) main = true;
    return { devnet: dev, mainnet: main, explicitMain: !!MAINNET_CHAINS[active] };
  }

  function refusalMessage(address, verdict) {
    if (!address) return 'The wallet returned an address this page cannot read.';
    if (verdict.explicitMain || (verdict.mainnet && !verdict.devnet)) {
      return 'Devnet only. The wallet reported mainnet, so it was not connected.';
    }
    return 'Devnet only. The wallet did not report devnet, so it was not connected.';
  }

  function emit(detail) {
    try {
      window.dispatchEvent(new CustomEvent('dos-wallet-change', { detail: detail }));
    } catch (e) {}
  }

  function fmtSol(lamports) {
    var n = Number(lamports);
    if (!isFinite(n) || n < 0 || Math.floor(n) !== n) return 'n/a';
    var whole = Math.floor(n / 1000000000);
    var frac = n % 1000000000;
    if (!frac) return whole + ' SOL';
    var s = String(frac).padStart(9, '0').slice(0, 4).replace(/0+$/, '');
    if (!s) return '<0.0001 SOL';
    return whole + '.' + s + ' SOL';
  }

  function extraHtml() {
    var html = '';
    if (state.proof) html += '<div class="dos-wallet-meta" id="dosWalletProof">' + esc(state.proof) + '</div>';
    if (state.notice) {
      html += '<div class="dos-wallet-notice' + (state.noticeWarn ? ' warn' : '') + '" role="status">' + esc(state.notice) + '</div>';
    }
    return html;
  }

  function render() {
    var slot = document.getElementById('dosWalletSlot');
    if (!slot) return;
    if (state.account && state.wallet) {
      renderConnected(slot);
      return;
    }
    var label = state.busy === 'connect' ? 'Connecting…' : (state.empty ? 'No wallet installed' : 'Connect wallet');
    var menu = '';
    if (state.picking && state.wallets.length > 1) {
      menu = '<div class="dos-wallet-menu" role="menu">' + state.wallets.map(function (w, i) {
        return '<button type="button" data-act="pick" data-i="' + i + '">' + esc(walletLabel(w)) + '</button>';
      }).join('') + '</div>';
    }
    slot.innerHTML = '<button type="button" class="dos-wallet-btn" id="dosWalletConnect" data-act="connect"'
      + (state.empty ? ' data-state="empty"' : '')
      + (state.busy ? ' aria-disabled="true"' : '')
      + ' title="Connect a devnet wallet. Trading stays off.">' + esc(label) + '</button>' + menu + extraHtml();
  }

  function renderConnected(slot) {
    var address = accountAddress(state.account);
    var signBag = feature(state.wallet, 'solana:signMessage');
    var canSign = !!(signBag && typeof signBag.signMessage === 'function');
    var verifyBtn = canSign
      ? '<button type="button" data-act="verify"' + (state.busy ? ' aria-disabled="true"' : '')
        + ' title="Sign a message: verify you own this wallet. No transaction.">'
        + (state.busy === 'verify' ? 'Waiting…' : 'Verify') + '</button>'
      : '';
    var gradeHref = '/cockpit/wallet/' + encodeURIComponent(address);
    var eventsHref = '/terminal?lane=markets&tab=events&viewer=' + encodeURIComponent(address);
    slot.innerHTML = '<div class="dos-wallet-chip" id="dosWalletChip" data-cluster="devnet">'
      + '<span class="dos-wallet-cluster">Devnet</span>'
      + '<span class="mono" id="dosWalletAddr" title="' + esc(address) + '">' + esc(trunc(address)) + '</span>'
      + '<span class="mono" id="dosWalletBal" title="Devnet SOL balance">' + esc(state.balance || 'n/a') + '</span>'
      + '<span class="dos-wallet-actions">'
      + verifyBtn
      + '<a href="' + esc(gradeHref) + '" title="Open the wallet grade for this address">Grade</a>'
      + '<a href="' + esc(eventsHref) + '" data-act="events" title="Show this address on the devnet event markets">Events</a>'
      + '<button type="button" data-act="disconnect" title="Disconnect this wallet">Disconnect</button>'
      + '</span></div>' + extraHtml();
  }

  function addWallet(wallet) {
    if (!wallet || !wallet.features || typeof wallet.features !== 'object') return;
    var i;
    for (i = 0; i < state.wallets.length; i++) {
      if (state.wallets[i] === wallet) return;
    }
    state.wallets.push(wallet);
    if (state.picking) render();
  }

  var api = { register: addWallet };

  function announce() {
    try {
      window.dispatchEvent(new CustomEvent('wallet-standard:app-ready', { detail: api }));
    } catch (e) {}
  }

  function listen() {
    window.addEventListener('wallet-standard:register-wallet', function (event) {
      var detail = event && event.detail;
      if (typeof detail !== 'function') return;
      try { detail(api); } catch (e) {}
    });
  }

  function wait(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function clearSession(wallet, previous) {
    if (state.off) {
      try { state.off(); } catch (e) {}
    }
    state.off = null;
    state.wallet = null;
    state.account = null;
    state.balance = '';
    state.proof = '';
    state.busy = '';
    state.picking = false;
    if (wallet) {
      var bag = feature(wallet, 'standard:disconnect');
      if (bag && typeof bag.disconnect === 'function') {
        try { Promise.resolve(bag.disconnect()).catch(function () {}); } catch (e) {}
      }
    }
    emit({ connected: false, address: '', previous: previous || '' });
  }

  function refuse(wallet, message) {
    var previous = accountAddress(state.account);
    clearSession(wallet, previous);
    state.notice = message;
    state.noticeWarn = true;
    render();
  }

  function watchChanges(wallet) {
    if (state.off) {
      try { state.off(); } catch (e) {}
      state.off = null;
    }
    var bag = feature(wallet, 'standard:events');
    if (!bag || typeof bag.on !== 'function') return;
    try {
      var off = bag.on('change', function () {
        if (state.wallet !== wallet) return;
        var accounts = wallet.accounts || [];
        var account = accounts[0] || state.account;
        var address = accountAddress(account);
        var verdict = classify(wallet, account);
        if (!address || !verdict.devnet || verdict.explicitMain) {
          refuse(wallet, refusalMessage(address, verdict));
          return;
        }
        var prev = accountAddress(state.account);
        state.account = account;
        if (verdict.mainnet) {
          state.notice = 'Devnet only. The wallet also reported mainnet. Balance and reads use devnet.';
          state.noticeWarn = true;
        }
        if (prev !== address) {
          state.balance = '…';
          state.proof = '';
          loadBalance(address);
        }
        emit({ connected: true, address: address, previous: prev });
        render();
      });
      if (typeof off === 'function') state.off = off;
    } catch (e) {}
  }

  function loadBalance(address) {
    var url = '/cockpit/api/devnet/balance?address=' + encodeURIComponent(address);
    fetch(url, { cache: 'no-store' }).then(function (r) {
      return r.json();
    }).then(function (d) {
      if (!state.account || accountAddress(state.account) !== address) return;
      if (!d || d.cluster !== 'devnet' || d.trading !== false || d.quote_only !== true) {
        state.balance = 'n/a';
        state.notice = 'Balance refused: the response was not a devnet read.';
        state.noticeWarn = true;
        render();
        return;
      }
      state.balance = (d.ok && d.lamports != null) ? fmtSol(d.lamports) : 'n/a';
      render();
    }).catch(function () {
      if (!state.account || accountAddress(state.account) !== address) return;
      state.balance = 'n/a';
      render();
    });
  }

  function accept(wallet, account, address, alsoMainnet) {
    state.busy = '';
    state.wallet = wallet;
    state.account = account;
    state.balance = '…';
    state.proof = '';
    state.notice = alsoMainnet ? 'Devnet only. The wallet also reported mainnet. Balance and reads use devnet.' : '';
    state.noticeWarn = !!alsoMainnet;
    state.empty = false;
    state.picking = false;
    watchChanges(wallet);
    emit({ connected: true, address: address, previous: '' });
    render();
    loadBalance(address);
  }

  function connectWallet(wallet) {
    if (state.busy) return;
    state.picking = false;
    state.empty = false;
    state.notice = '';
    state.noticeWarn = false;
    state.proof = '';
    state.busy = 'connect';
    render();
    var bag = feature(wallet, 'standard:connect');
    if (!bag || typeof bag.connect !== 'function') {
      state.busy = '';
      state.notice = 'This wallet cannot connect. Trading stays off.';
      state.noticeWarn = true;
      render();
      return;
    }
    var pending;
    try { pending = bag.connect(); }
    catch (err) { pending = Promise.reject(err); }
    Promise.resolve(pending).then(function (res) {
      var accounts = (res && res.accounts && res.accounts.length) ? res.accounts : (wallet.accounts || []);
      var account = accounts[0];
      var address = accountAddress(account);
      var verdict = classify(wallet, account);
      if (!address || !verdict.devnet || verdict.explicitMain) {
        refuse(wallet, refusalMessage(address, verdict));
        return;
      }
      accept(wallet, account, address, verdict.mainnet);
    }).catch(function () {
      state.busy = '';
      state.notice = 'Connection cancelled.';
      state.noticeWarn = false;
      render();
    });
  }

  function onConnect() {
    if (state.busy) return;
    state.notice = '';
    state.proof = '';
    announce();
    var ready = state.wallets.length ? Promise.resolve() : wait(400).then(function () { announce(); return wait(200); });
    ready.then(function () {
      if (state.busy) return;
      if (!state.wallets.length) {
        state.empty = true;
        state.picking = false;
        state.notice = 'No wallet installed. Trading stays off.';
        state.noticeWarn = true;
        render();
        return;
      }
      state.empty = false;
      if (state.wallets.length === 1) connectWallet(state.wallets[0]);
      else {
        state.picking = !state.picking;
        render();
      }
    });
  }

  function bytesOf(v) {
    if (!v) return null;
    if (v instanceof Uint8Array) return v;
    if (ArrayBuffer.isView(v)) return new Uint8Array(v.buffer, v.byteOffset, v.byteLength);
    return null;
  }

  function checkSig(account, message, signature) {
    var pub = bytesOf(account && account.publicKey);
    var sig = bytesOf(signature);
    var msg = bytesOf(message);
    if (!pub || !sig || !msg || !window.crypto || !crypto.subtle || typeof crypto.subtle.importKey !== 'function') {
      return Promise.resolve(null);
    }
    return crypto.subtle.importKey('raw', pub, { name: 'Ed25519' }, false, ['verify']).then(function (key) {
      return crypto.subtle.verify({ name: 'Ed25519' }, key, sig, msg);
    }).then(function (ok) {
      return !!ok;
    }).catch(function () {
      return null;
    });
  }

  function verify() {
    var wallet = state.wallet;
    var account = state.account;
    var address = accountAddress(account);
    var bag = feature(wallet, 'solana:signMessage');
    if (!wallet || !address || state.busy || !bag || typeof bag.signMessage !== 'function') return;
    var text = 'degenOS devnet\nverify you own this wallet\n' + address + '\n' + new Date().toISOString();
    var message;
    try { message = new TextEncoder().encode(text); }
    catch (e) {
      state.proof = 'This browser cannot build the proof.';
      render();
      return;
    }
    state.busy = 'verify';
    state.proof = '';
    render();
    var pending;
    try { pending = bag.signMessage([{ account: account, message: message }]); }
    catch (err) { pending = Promise.reject(err); }
    Promise.resolve(pending).then(function (out) {
      if (!state.account || accountAddress(state.account) !== address) return;
      var row = out && out[0];
      var signature = row && row.signature;
      if (!signature) {
        state.busy = '';
        state.proof = 'The wallet returned no signature.';
        render();
        return;
      }
      return checkSig(account, message, signature).then(function (ok) {
        if (!state.account || accountAddress(state.account) !== address) return;
        state.busy = '';
        if (ok === true) state.proof = 'Signature matches this address. Not stored.';
        else if (ok === false) state.proof = 'Signature did not match this address.';
        else state.proof = 'Proof signed. Not stored.';
        render();
      });
    }).catch(function () {
      if (!state.account || accountAddress(state.account) !== address) return;
      state.busy = '';
      state.proof = 'Signature cancelled.';
      render();
    });
  }

  function disconnect() {
    var previous = accountAddress(state.account);
    var wallet = state.wallet;
    clearSession(wallet, previous);
    state.notice = '';
    state.noticeWarn = false;
    render();
  }

  function onSlotClick(ev) {
    var node = ev.target;
    if (node && node.nodeType !== 1) node = node.parentElement;
    var slot = document.getElementById('dosWalletSlot');
    var t = node && node.closest ? node.closest('[data-act]') : null;
    if (!t || !slot || !slot.contains(t)) return;
    if (t.getAttribute('aria-disabled') === 'true') {
      ev.preventDefault();
      return;
    }
    var act = t.getAttribute('data-act');
    if (act === 'connect') onConnect();
    else if (act === 'pick') {
      var w = state.wallets[Number(t.getAttribute('data-i'))];
      if (w) connectWallet(w);
    } else if (act === 'disconnect') disconnect();
    else if (act === 'verify') verify();
    else if (act === 'events') {
      var custom = new CustomEvent('dos-wallet-events', {
        cancelable: true,
        detail: { address: accountAddress(state.account) }
      });
      if (!window.dispatchEvent(custom)) ev.preventDefault();
    }
  }

  function mount() {
    var slot = document.getElementById('dosWalletSlot');
    if (!slot || slot.getAttribute('data-ready') === '1') return;
    slot.setAttribute('data-ready', '1');
    slot.addEventListener('click', onSlotClick);
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && state.picking) {
        state.picking = false;
        render();
      }
    });
    listen();
    announce();
    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
})();
