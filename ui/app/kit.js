/* What every screen shares: safe HTML, numbers and dates in the house style, and the small pieces.
   h`...` is the page's only way to write HTML. Every value put into it is escaped, text and attributes alike, unless it is
   itself h`...` (or a list of them): nothing from the tracker, SAP or a PDF can become markup. */
(function () {
  var AP = window.AP;

  /* ---------- safe HTML ---------- */
  function Html(s) { this.s = s; }
  Html.prototype.toString = function () { return this.s; };
  function esc(v) { return String(v).replace(/[&<>"'`]/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
  function put(v) {
    if (v == null) return '';
    if (v instanceof Html) return v.s;
    if (Array.isArray(v)) return v.map(put).join('');
    return esc(v);
  }
  var h = AP.h = function (parts) {
    var out = parts[0];
    for (var i = 1; i < parts.length; i++) out += put(arguments[i]) + parts[i];
    return new Html(out);
  };
  /* draw(el, h`...`): replaces the content only when it changed, so a quiet refresh never disturbs what is on screen */
  AP.draw = function (el, html) {
    if (!(html instanceof Html)) throw new Error('AP.draw needs h`...`');
    if (el._apHtml === html.s) return false;
    el._apHtml = html.s; el.innerHTML = html.s;
    return true;
  };
  AP.$ = function (id) { return document.getElementById(id); };
  AP.app = function () { return document.querySelector('.s4-app'); };
  var said = null;
  AP.say = function (text, action, onAction) {
    said = S4.snackbar(action ? { text: text, action: action, onAction: onAction } : { text: text });
    return said;
  };
  /* what the last message offered was done another way (U): take it off the screen */
  AP.unsay = function () { if (said) said.dismiss(); said = null; };

  /* ---------- numbers and dates ---------- */
  var SIGN = { USD: '$', CAD: 'CAD$', EUR: '€', MXN: 'MXN$', GBP: '£' };
  function digits(n, d) { return Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }); }
  function sign(cur) { return SIGN[cur] || (cur ? cur + ' ' : '$'); }
  AP.money = function (n, cur) { if (n == null) return ''; var t = sign(cur) + digits(n, 2); return n < 0 ? '(' + t + ')' : t; };
  /* what is pasted into SAP or a cell: the number alone */
  AP.plain = function (n) { return (n < 0 ? '-' : '') + Math.abs(n).toFixed(2); };
  /* an amount a person typed: '' for nothing, { error } when it is none */
  AP.readMoney = function (text) {
    text = text.trim(); if (!text) return '';
    var t = text.replace(/^(\(?-?)\s*(?:CAD|USD|EUR|GBP|MXN)?\s*[$€£]?\s*/i, '$1'), less = /^\(.*\)$/.test(t) || /^-|-$/.test(t);
    t = t.replace(/^[(-]+|[)-]+$/g, '').trim();
    return /^(\d{1,3}(,\d{3})+|\d+)?(\.\d{1,2})?$/.test(t) && /\d/.test(t) ? (less ? -1 : 1) * +t.replace(/,/g, '') : { error: 'Enter an amount, such as 1,234.50.' };
  };
  AP.short = function (n, cur) {
    var a = Math.abs(n), t = a >= 999500 ? digits(a / 1e6, 1) + 'M' : a >= 10000 ? digits(a / 1000, 0) + 'K' : a >= 1000 ? digits(a / 1000, 1) + 'K' : digits(a, 0);
    return (n < 0 ? '-' : '') + sign(cur) + t;
  };
  AP.date = function (iso) { return iso ? iso.slice(5, 7) + '/' + iso.slice(8, 10) + '/' + iso.slice(0, 4) : ''; };
  var MONTHS = 'January February March April May June July August September October November December'.split(' ');
  AP.month = function (ym) { return MONTHS[+ym.slice(5, 7) - 1]; };
  AP.monthDay = function (iso) { return MONTHS[+iso.slice(5, 7) - 1] + ' ' + +iso.slice(8, 10); };
  AP.dayName = function (iso) { return 'Sunday Monday Tuesday Wednesday Thursday Friday Saturday'.split(' ')[new Date(iso.slice(0, 10) + 'T12:00').getDay()]; };
  /* Python writes moments in UTC ("...Z"); everything here is shown, and counted, in this PC's own time */
  AP.local = function (iso) {
    if (!iso || !/T.*(Z|[+-]\d\d:?\d\d)$/.test(iso)) return iso;
    var d = new Date(iso), two = function (n) { return String(n).padStart(2, '0'); };
    return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()) + 'T' + two(d.getHours()) + ':' + two(d.getMinutes()) + ':' + two(d.getSeconds());
  };
  AP.time = function (iso) {
    iso = AP.local(iso);
    var hh = +iso.slice(11, 13), m = iso.slice(14, 16);
    return (hh % 12 || 12) + ':' + m + (hh < 12 ? ' AM' : ' PM');
  };
  /* "9:06 AM" today, "Yesterday 9:06 AM", else "December 18" */
  AP.when = function (iso, today) {
    if (!iso) return '';
    iso = AP.local(iso);
    var gap = Math.round((new Date(today + 'T12:00') - new Date(iso.slice(0, 10) + 'T12:00')) / 864e5);
    var t = iso.length > 10 ? ' ' + AP.time(iso) : '';
    return gap === 0 ? (t ? t.trim() : 'Today') : gap === 1 ? 'Yesterday' + t : AP.monthDay(iso);
  };
  AP.n = function (n, one, many) { return n.toLocaleString('en-US') + ' ' + (n === 1 ? one : many || one + 's'); };
  /* a month of money in several currencies: never added together */
  AP.amounts = function (list, short) { return list.map(function (m) { return (short ? AP.short : AP.money)(m.amount, m.currency); }).join(' + '); };

  /* ---------- small pieces ---------- */
  AP.icon = function (name) { return h`<span class="s4-icon" data-icon="${name}"></span>`; };
  /* a value people paste: value is shown, paste is what goes to the clipboard when it differs */
  /* Orion issue #58: its line breaks spoil "&" and the like, and it leaves a value alone that has a span of its own */
  AP.copyValue = function (v) { return /[&<>"'`]/.test(v) ? h`<span>${v}</span>` : v; };
  AP.copy = function (label, value, paste, tip) {
    return h`<button class="s4-copy" type="button" ${tip ? h`data-tooltip="${tip}" ` : ''}data-copy-value="${paste == null ? value : paste}"><span class="s4-copy-label">${label}</span><span class="s4-copy-value">${AP.copyValue(value)}</span></button>`;
  };
  AP.status = function (text, tone) { return h`<span class="s4-status" data-tone="${tone || ''}">${text}</span>`; };
  AP.kbd = function (k) { return h`<kbd class="s4-kbd" aria-hidden="true">${k}</kbd>`; };
  /* links between things: the page opens over the screen you are on, and Back returns to it */
  AP.link = function (page, id, text) { return h`<button class="am-link" type="button" data-page-open="${page}" data-page-id="${id}">${text}</button>`; };
  /* Orion issue #59: another item on the page that is open takes its place, so it is no new step for Back */
  var push = history.pushState;
  history.pushState = function (state) {
    var now = history.state, same = state && state.s4page && now && now.s4page === state.s4page;
    return (same ? history.replaceState : push).apply(history, arguments);
  };
  AP.open = function (page, id, from) { return S4.pages.open(AP.app(), page, { id: id, from: from }); };
  AP.go = function (view) {
    if (view === 'files' || view === 'sap') { AP.filing.tab(view); view = 'sap'; }
    S4.app.go(AP.app(), view);
  };
  /* Invoice Filing is one screen with two tabs; to the rest of the app they are 'sap' and 'files' */
  AP.filing = {
    now: function () { return AP.$('tab-files').getAttribute('aria-selected') === 'true' ? 'files' : 'sap'; },
    tab: function (view) { if (AP.filing.now() !== view) AP.$('tab-' + view).click(); }
  };
  AP.empty = function (icon, title, text, action) {
    return h`<div class="s4-empty"><span class="s4-empty-icon">${AP.icon(icon)}</span><h2 class="s4-empty-title">${title}</h2><p class="s4-empty-text">${text}</p>${action || ''}</div>`;
  };
  /* what a screen says beside its title, and its own buttons at the end of that line. Drawn while the screen is in front.
     AP.bar('files', function () { return { note: '4 file issues', actions: h`…` }; }); call AP.bar.draw() when it changed */
  var bars = {};
  AP.bar = function (view, fn) { bars[view] = fn; AP.bar.draw(); };
  AP.bar.draw = function () {
    if (!AP.view || !AP.store.snap) return;
    var sub = S4.pages.current(AP.app()), fn = sub ? bars['page:' + sub.name] : bars[AP.view()], b = (fn && fn()) || {};
    AP.draw(AP.$('bar-note'), h`${b.note || ''}`); AP.draw(AP.$('bar-actions'), h`${b.actions || ''}`);
  };
  AP.openTracker = function () { return AP.api.open_tracker().then(function (r) { if (AP.isError(r)) AP.say(r.error.message); }); };
  AP.reveal = function (el) { if (el) el.scrollIntoView({ block: 'nearest' }); };
  /* any words of a search, in any order */
  AP.matcher = function (q) {
    var words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
    return function (text) { text = text.toLowerCase(); return words.every(function (w) { return text.indexOf(w) >= 0; }); };
  };
  /* typing in a field: the screens' own keys stay out of the way */
  /* copy, and say so when Windows refused: what is pasted next would be an older copy. Gives false then */
  AP.toClipboard = function (text, opt) {
    return S4.copy.write(text, opt || {}).then(function (ok) { if (ok === false) AP.say('Windows did not let AP copy. Try again.'); return ok !== false; });
  };
  AP.typing = function (e) { return !!(e.target.closest && e.target.closest('input, textarea, select, [contenteditable]')); };

  /* what differs between two names or two folders, one phrase at a time: [[text, isDifferent], …] for each side.
     whole: everything from the first difference to the last is one phrase (a folder is one thing, a file name is several) */
  AP.diff = function (a, b, whole) {
    function bits(t) { return t.split(/(\s+|\/|,(?=\s)|\.pdf$)/i).filter(Boolean); }
    var x = bits(a), y = bits(b), L = [];
    for (var i = x.length; i >= 0; i--) { L[i] = []; for (var j = y.length; j >= 0; j--) L[i][j] = i === x.length || j === y.length ? 0 : x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]); }
    var A = [], B = []; i = 0; j = 0;
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) { A.push([x[i++], false]); B.push([y[j++], false]); }
      else if (j >= y.length || (i < x.length && L[i + 1][j] >= L[i][j + 1])) A.push([x[i++], true]);
      else B.push([y[j++], true]);
    }
    return [phrases(A, whole), phrases(B, whole)];
  };
  function phrases(parts, whole) {
    var word = function (p) { return p[1] && /[^\s,/]/.test(p[0]); }, on = parts.map(word), first = on.indexOf(true), last = on.lastIndexOf(true), out = [];
    parts.forEach(function (p, k) {
      var hit = on[k] || (k > first && k < last && first >= 0 && (whole || (!p[0].trim() && on[k - 1] && on[k + 1]))), end = out[out.length - 1];
      if (end && end[1] === hit) end[0] += p[0]; else out.push([p[0], hit]);
    });
    return out;
  }
  AP.marked = function (parts) { return parts.map(function (p) { return p[1] ? h`<mark class="am-diff">${p[0]}</mark>` : h`${p[0]}`; }); };
  /* "1279, Awaiting Payment", then the file's name on a line of its own; either half can be missing */
  AP.place = function (text) {
    var l = String(text || '').split('\n'), name = /\.pdf$/i.test(l[l.length - 1]) ? l.pop() : '';
    return { folder: l.join(', '), name: name };
  };
  /* a folder a person can recognise: its company and its own name. The whole path is what gets copied */
  AP.folder = function (path) {
    var p = String(path || '').split(/[\\/]/).filter(Boolean), co = p.filter(function (x) { return /^\d{4}\b/.test(x); })[0];
    return p.length < 2 ? path : (co && co !== p[p.length - 1] ? co.slice(0, 4) + ', ' : '') + p[p.length - 1];
  };
  /* "November 1 - November 30, 2026" is November 2026. Any other span stays as it is written */
  AP.period = function (t) {
    var m = /^([A-Z][a-z]+) 1(?:, (\d{4}))? ?[-–] ?(?:([A-Z][a-z]+) )?(\d\d?), (\d{4})$/.exec(t || ''), k = m ? MONTHS.indexOf(m[1]) : -1;
    return k >= 0 && (!m[2] || m[2] === m[5]) && (!m[3] || m[3] === m[1]) && +m[4] === new Date(+m[5], k + 1, 0).getDate() ? m[1] + ' ' + m[5] : t || '';
  };
})();
