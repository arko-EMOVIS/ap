/* Accrual: the month's invoices that are not in SAP yet, what to accrue for each and with which coding. AP selects both
   (src/ap/accrual.py); a person changes what is not right. A table by company; an open invoice stands beside it.
   What is chosen is saved at once, by month (src/ap/accrual_desk.py), and is in History. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, CENT = 0.005, FEW = 6;
  var A = null, server = null, chosen = {}, months = [], month = '', failed = '';      /* server: Python's last answer; A: the same with the ticks being saved */
  var show = 'on', at = '', opened = false, kept = '';      /* at: the row the keys are on; kept: stays in a filter while it is open */
  var split = null, other = null, typedAmount = null, wrong = '', more = {}, seen = {}, spread = {};
  var side, find = $('acc-find');
  var HIDE = { Matched: '', Likely: 'info', Check: 'warning', 'No Match': 'error' };

  /* ---------- words and numbers ---------- */
  function num(n) { if (n == null) return ''; var t = Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); return n < 0 ? '(' + t + ')' : t; }
  function sum(list) { return list.reduce(function (t, n) { return t + Math.round(n * 100); }, 0) / 100; }
  function cost(c) { return c ? c.wbs || c.cost_center : ''; }
  function code(c) { return c ? [c.gl, c.wbs, c.cost_center].join('|') : ''; }
  function said(c) { return [c.gl || 'No GL', cost(c) || 'No WBS or cost center'].join(' / '); }
  function monthName(m) { return m ? AP.month(m) + ' ' + m.slice(0, 4) : ''; }
  function match(m) { return m === 'Matched' ? h`<span class="am-muted">Matched</span>` : AP.status(m, HIDE[m]); }
  /* the parts with something to accrue; one that has its whole GR is only in the open invoice */
  function lines(r) { var some = r.lines.filter(function (x) { return Math.abs(x.amount) >= CENT; }); return some.length ? some : r.lines.slice(0, 1); }
  function toCheck(r) { return r.on && lines(r).some(function (x) { return x.match !== 'Matched'; }); }
  function row(id) { return A && A.rows.filter(function (r) { return r.id === id; })[0]; }
  function mine(r) { return chosen[r.id] || {}; }
  /* a typed amount or a split that still counts: AP does not use one from before the invoice or its GR changed */
  function typedNow(r) { var m = mine(r); return m.amount != null && Math.abs(m.amount - r.to_accrue) < CENT; }
  function byHand(r) { return r.lines.some(function (x) { return /^you\|/.test(x.key); }); }

  /* ---------- which rows ---------- */
  var SHOW = { on: function (r) { return r.on || !r.left_out; }, check: toCheck, out: function (r) { return !!r.left_out && r.left_out !== 'elsewhere'; } };
  function count(k) { return !A ? 0 : A.rows.filter(k === 'on' ? function (r) { return r.on; } : k === 'out' ? function (r) { return !r.on; } : toCheck).length; }
  function shown() {
    if (!A) return [];
    var hit = AP.matcher(find.value);
    return A.rows.filter(function (r) {
      return (SHOW[show](r) || show === 'out' && !r.on || r.id === kept) && hit([r.vendor, r.vendor_id, r.number, r.company, r.prpo, r.description, num(r.amount), num(r.to_accrue)].concat(r.lines.map(function (x) { return x.label + ' ' + (x.coding ? said(x.coding) : ''); })).join(' '));
    });
  }
  function groups(rows) {
    var out = [], by = {};
    rows.forEach(function (r) { var k = r.company + '|' + r.currency; if (!by[k]) out.push(by[k] = { company: r.company, currency: r.currency, rows: [] }); by[k].rows.push(r); });
    return out;
  }

  /* ---------- the table ---------- */
  function codes(x) { return h`<td class="am-acc-code">${x.coding ? x.coding.gl || '–' : '–'}</td><td class="am-acc-code am-acc-cost"><span>${cost(x.coding) || '–'}</span></td><td class="am-acc-match">${match(x.match)}</td>`; }
  function one(r) {
    var some = lines(r), parts = some.length > 1, out = show === 'out';
    return h`<tr class="am-acc-row" id="${'acc-row-' + r.id}" data-id="${r.id}" tabindex="${r.id === at ? '0' : '-1'}" aria-selected="${String(opened && r.id === at)}" data-off="${String(!r.on)}">
      <td data-check><label class="s4-checkbox"><input type="checkbox" tabindex="-1" data-acc-on="${r.id}" ${r.on ? h`checked` : ''} aria-label="${'Accrue ' + r.vendor + ' ' + r.number}"><span class="s4-checkbox-box"></span></label></td>
      <td class="am-acc-vendor"><span>${r.vendor}</span></td><td class="am-acc-no"><span>${r.number}</span></td><td class="am-acc-w1">${AP.date(r.invoice_date)}</td>
      <td class="am-acc-w2 am-acc-text"><span>${r.description}</span></td><td class="am-acc-w1 am-acc-text"><span>${r.prpo}</span></td><td class="s4-num am-acc-amount">${r.amount == null ? '–' : num(r.amount)}</td>
      <td class="s4-num am-acc-to">${num(r.to_accrue)}</td>${out ? h`<td colspan="3" class="am-acc-why">${r.reason || 'Unticked'}</td>` : parts ? h`<td colspan="3" class="am-muted">${AP.n(some.length, 'line')}</td>` : codes(some[0])}</tr>
      ${parts && !out ? some.map(function (x) { return h`<tr class="am-acc-part" data-of="${r.id}" data-off="${String(!r.on)}"><td></td><td colspan="2" class="am-acc-text"><span>${x.label || 'Split'}</span></td><td class="am-acc-w1"></td><td class="am-acc-w2"></td><td class="am-acc-w1"></td><td class="am-acc-amount"></td><td class="s4-num am-acc-to">${num(x.amount)}</td>${codes(x)}</tr>`; }) : ''}`;
  }
  function group(g) {
    var on = g.rows.filter(function (r) { return r.on; }), whole = show === 'on' && !find.value.trim(), t = A.totals.filter(function (x) { return x.company === g.company && x.currency === g.currency; })[0];
    var total = whole && t ? t.to_accrue : sum(on.map(function (r) { return r.to_accrue; })), none = whole && t ? t.uncoded : 0, n = show === 'out' ? g.rows.length : on.length;
    return h`<tbody><tr class="am-acc-group"><th scope="rowgroup" colspan="2">${g.company}${g.currency ? h` <span>${g.currency}</span>` : ''}</th><td>${AP.n(n, 'invoice')}</td><td class="am-acc-w1"></td><td class="am-acc-w2"></td><td class="am-acc-w1"></td><td class="am-acc-amount"></td>
      <td class="s4-num">${show === 'out' ? '' : AP.money(total, g.currency)}</td><td colspan="3">${none ? h`<span class="am-acc-none">${AP.money(none, g.currency)} without coding</span>` : ''}</td></tr>${g.rows.map(one)}</tbody>`;
  }
  function again() { return h`<button class="s4-button" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-acc-again>Try Again</button>`; }
  function table() {
    var rows = shown();
    if (!A) return failed ? AP.empty('warning', 'Accrual Not Available', failed, again()) : AP.empty('calendar', 'Loading', 'Matching the invoices with SAP.');
    if (!rows.length) return find.value.trim() ? AP.empty('search', 'No Results', 'Try a different search.') : show === 'check' ? AP.empty('check', 'Nothing to Check', 'Every ticked invoice has its coding.') : show === 'out' ? AP.empty('check', 'Nothing Left Out', 'Every invoice of the month is ticked.') : AP.empty('calendar', 'Nothing to Accrue', 'No invoice of ' + monthName(month) + ' is waiting to be recorded.');
    return h`<table class="s4-table" aria-label="${'Accrual, ' + monthName(month)}"><thead><tr><th data-check><span class="s4-visually-hidden">Accrue</span></th><th scope="col">Vendor</th><th scope="col">Invoice #</th><th scope="col" class="am-acc-w1">Date</th><th scope="col" class="am-acc-w2">Description</th><th scope="col" class="am-acc-w1">PR/PO</th><th scope="col" class="s4-num am-acc-amount">Amount</th><th scope="col" class="s4-num am-acc-to">To Accrue</th>${show === 'out' ? h`<th scope="col" colspan="3">Reason</th>` : h`<th scope="col">GL</th><th scope="col">WBS/Cost Center</th><th scope="col">Match</th>`}</tr></thead>${groups(rows).map(group)}</table>`;
  }

  /* ---------- the open invoice ---------- */
  function field(id, label, value, extra) { return h`<div class="s4-text-field" ${extra || ''}><input id="${id}" type="text" autocomplete="off" spellcheck="false" maxlength="40" value="${value}"><label for="${id}">${label}</label></div>`; }
  function small(text, data, icon) { return h`<button class="s4-button" data-variant="tonal" data-color="neutral" data-size="xs" type="button" ${data}>${icon ? AP.icon(icon) : ''}${text}</button>`; }
  /* the codings of a line, always in the order they were first seen: selecting one never moves the others */
  function options(r, x) {
    var k = month + r.id + '|' + x.key, order = seen[k] = seen[k] || [], by = {};
    x.options.concat(x.coding && !x.options.some(function (o) { return code(o.coding) === code(x.coding); }) ? [{ coding: x.coding, source: x.source, match: x.match, reason: x.reason }] : []).forEach(function (o) { var c = code(o.coding); if (!by[c] || by[c].source === 'you') by[c] = o; if (order.indexOf(c) < 0) order.push(c); });
    return order.filter(function (c) { return by[c]; }).map(function (c) { return by[c]; });
  }
  function own(r, x) { var m = mine(r); return !!(m.parts && m.parts[x.key] || r.lines.length === 1 && m.coding); }
  function coding(r, x, n) {
    var all = options(r, x), k = r.id + x.key, open = more[k] || all.length <= FEW, now = code(x.coding);
    var list = open ? all : all.filter(function (o, i) { return i < FEW - 1 || code(o.coding) === now; });
    return h`${all.length ? h`<div class="am-acc-options" role="group" aria-label="Coding">${list.map(function (o) {
      var is = !!x.coding && code(o.coding) === now;
      return h`<button class="am-acc-option" type="button" aria-pressed="${String(is)}" data-acc-code="${n}" data-at="${all.indexOf(o)}">${AP.icon('check')}<span class="am-grow"><b>${said(o.coding)}</b><small>${is ? x.reason : o.reason}</small></span></button>`;
    })}</div>` : h`<p class="am-muted">${x.reason}</p>`}${all.length && !x.coding ? h`<p class="am-warn">${AP.icon('warning')}<span>${x.reason}</span></p>` : ''}
      ${other && other.key === x.key ? h`<div class="am-acc-type">${field('acc-gl', 'GL', other.gl)}${field('acc-cost', 'WBS or Cost Center', other.cost)}<button class="s4-button" type="button" id="acc-use" data-acc-use="${n}">Use</button></div>` :
        h`<div class="am-acc-tools">${open ? '' : small('Show All ' + all.length, h`data-acc-more="${k}"`)}${small('Other Coding', h`data-acc-other="${x.key}"`, 'edit')}${r.lines.length > 1 ? '' : small('Split Amount', h`id="acc-split"`)}${own(r, x) ? small('Restore', h`data-acc-restore="${n}"`, 'undo') : ''}${x.amount < 0 && r.lines.length > 1 && !byHand(r) ? small('Net Against Another Line', h`data-acc-net="${x.key}"`) : ''}</div><div data-slot="${'acc net ' + x.key}"></div>`}
      ${x.netted.map(function (one) { return h`<p class="am-muted">Another line is netted here. <button class="am-link" type="button" data-acc-apart="${one}">Separate</button></p>`; })}`;
  }
  function amountOf(r) {
    var typed = typedNow(r), bits = r.amount == null ? [] : ['Invoice ' + num(r.amount)];
    if (r.credits) bits.push('credit memos ' + num(r.credits)); if (r.gr) bits.push((r.gr < 0 ? 'GR reversed ' : 'GR in SAP ') + num(Math.abs(r.gr)));
    if (typed) bits.push('entered by you');
    return h`<div class="am-acc-amounts">${field('acc-amount', 'To Accrue', typedAmount != null ? typedAmount : num(r.to_accrue).replace(/^\((.*)\)$/, '-$1'), wrong ? h`data-error="${wrong}"` : '')}<p class="am-muted">${bits.join(', ')}${typed ? h` <button class="am-link" type="button" id="acc-amount-back">Restore</button>` : ''}</p></div>`;
  }
  function left() { var r = row(at), s = 0; split.lines.forEach(function (x) { var v = AP.readMoney(x.amount); s += Math.round((typeof v === 'number' ? v : 0) * 100); }); return (Math.round(r.to_accrue * 100) - s) / 100; }
  function splitLeft() { var n = left(), r = row(at); return Math.abs(n) < CENT ? h`<span class="am-muted">Adds up to ${AP.money(r.to_accrue, r.currency)}</span>` : h`<span class="am-acc-none">${AP.money(Math.abs(n), r.currency)} ${(n > 0) === (r.to_accrue >= 0) ? 'left' : 'too much'}</span>`; }
  function splitForm() {
    return h`<section class="s4-pane" aria-label="Split"><h3 class="s4-pane-title">Split</h3><div class="am-acc-split">${split.lines.map(function (x, n) {
      return h`<div class="am-acc-split-line" role="group" aria-label="${'Line ' + (n + 1)}">${field('acc-s-gl-' + n, 'GL', x.gl)}${field('acc-s-cost-' + n, 'WBS or Cost Center', x.cost)}${field('acc-s-amount-' + n, 'Amount', x.amount)}<button class="s4-icon-button" type="button" data-acc-drop="${n}" aria-label="${'Remove line ' + (n + 1)}" ${split.lines.length < 3 ? h`disabled` : ''}>${AP.icon('close')}</button></div>`;
    })}</div><div class="am-acc-tools">${small('Add Line', h`id="acc-s-add"`, 'add')}<span class="am-grow"></span><p id="acc-s-left" role="status">${splitLeft()}</p></div>
      <p class="am-acc-problem" id="acc-s-problem" role="alert">${split.problem || ''}</p><div class="am-buttons"><button class="s4-button" type="button" id="acc-s-save">Save Split</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="acc-s-cancel">Cancel</button></div></section>`;
  }
  function fileOf(r) { return r.id.indexOf('new|') === 0 ? 'mail-' + r.id.slice(4) : (S.inv[r.id] || {}).file_id || ''; }
  /* a line of an invoice with several: its choices are open while it needs a look, else on a click */
  function part(r, x, n) {
    var k = r.id + x.key, open = k in spread ? spread[k] : x.match !== 'Matched' && Math.abs(x.amount) >= CENT;
    return h`<div class="am-acc-one"><button class="am-acc-fold" type="button" aria-expanded="${String(open)}" id="${'acc-fold-' + n}" data-acc-fold="${n}">${AP.icon(open ? 'chevron-up' : 'chevron-down')}<span class="am-grow"><b>${x.label || 'Line ' + (n + 1)}</b><small>${[x.coding ? said(x.coding) : 'No coding', x.gr ? 'billed ' + num(x.billed) + ', GR in SAP ' + num(x.gr) : ''].filter(Boolean).join(', ')}</small></span>${x.match === 'Matched' ? '' : AP.status(x.match, HIDE[x.match])}<span class="s4-num">${num(x.amount)}</span></button>${open ? coding(r, x, n) : ''}</div>`;
  }
  function detail(r) {
    var some = r.lines, many = some.length > 1;
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${r.vendor}</h2><p class="am-muted">${[r.number, AP.date(r.invoice_date), r.prpo && r.prpo !== 'No' ? r.prpo : '', r.description].filter(Boolean).join(', ')}</p></div><button class="s4-icon-button" type="button" id="acc-close" aria-label="Close" data-tooltip="Close">${AP.icon('close')}</button></header>
      ${r.reason ? h`<p class="am-acc-reason">${AP.icon('info')}<span>${r.reason}</span></p>` : ''}
      ${r.notes.map(function (t) { return /check/i.test(t) ? h`<p class="am-warn">${AP.icon('warning')}<span>${t}</span></p>` : h`<p class="am-acc-reason">${AP.icon('info')}<span>${t}</span></p>`; })}
      <section class="s4-pane" aria-label="Amount">${amountOf(r)}</section>
      ${split && split.id === r.id ? splitForm() : byHand(r) ? h`<section class="s4-pane" aria-label="Split"><h3 class="s4-pane-title">Split</h3><dl class="s4-dl">${some.map(function (x) { return h`<div class="s4-dl-row"><dt>${x.coding ? said(x.coding) : 'No coding'}</dt><dd>${num(x.amount)}</dd></div>`; })}</dl><div class="am-acc-tools">${small('Edit Split', h`id="acc-split"`, 'edit')}${small('Remove Split', h`id="acc-unsplit"`)}</div></section>` :
        h`${many ? h`<section class="s4-pane am-acc-parts" aria-label="Lines">${some.map(function (x, n) { return part(r, x, n); })}</section>` : h`<section class="s4-pane" aria-label="Coding"><div class="am-acc-part-head"><h3 class="s4-pane-title am-grow">Coding</h3>${some[0].match === 'Matched' ? '' : AP.status(some[0].match, HIDE[some[0].match])}</div>${coding(r, some[0], 0)}</section>`}${many && !r.shared ? h`<div class="am-acc-tools">${small('Split Amount', h`id="acc-split"`)}</div>` : ''}`}
      <div class="am-buttons">${P.pdfButton(fileOf(r))}${r.id.indexOf('new|') === 0 ? '' : h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-page-open="invoice" data-page-id="${r.id}">View Invoice</button>`}<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="acc-toggle">${r.on ? 'Leave Out' : 'Include'}${AP.kbd('Space')}</button></div>`;
  }

  /* ---------- drawing ---------- */
  /* what is being typed, and the row the keys are on, stay where they are */
  function paint(el, html) {
    var a = document.activeElement, id = el.contains(a) ? a.id || (a.closest('.am-acc-row') || {}).id : '', from = id && a.selectionStart, to = id && a.selectionEnd;
    if (!AP.draw(el, html) || !id) return; var b = $(id); if (!b) return;
    b.focus({ preventScroll: true });
    if (from != null && b.setSelectionRange && b.type === 'text') b.setSelectionRange(from, to);
  }
  /* what is cut has its whole text as a tooltip */
  function tips() {
    $('acc-table').querySelectorAll('td > span:not(.am-muted, .s4-status, .am-acc-none)').forEach(function (s) { var cut = s.scrollWidth > s.clientWidth + 1; if (cut !== s.hasAttribute('data-tooltip')) { if (cut) s.dataset.tooltip = s.textContent; else delete s.dataset.tooltip; } });
  }
  new ResizeObserver(tips).observe($('acc-table'));
  function render() {
    var view = AP.view(); if (!S.snap || view !== 'accrual') return;
    var rows = shown(), r = row(at);
    if (at && !rows.some(function (x) { return x.id === at; })) { at = rows[0] ? rows[0].id : ''; opened = false; r = row(at); } else if (!at && rows[0]) { at = rows[0].id; r = rows[0]; }
    var open = opened && !!r;
    $('acc-body').toggleAttribute('data-open', open); $('acc-detail').hidden = !open;
    AP.draw($('acc-month'), h`${AP.icon('calendar')}<span>${monthName(month) || 'Month'}</span>${AP.icon('chevron-down')}`);
    AP.draw($('acc-months'), h`${months.map(function (m) { return h`<button class="s4-menu-item" type="button" role="menuitemradio" aria-checked="${String(m === month)}" data-month="${m}">${monthName(m)}</button>`; })}`);
    [['on', 'Accrue'], ['check', 'To Check'], ['out', 'Left Out']].forEach(function (x) { var b = $('acc-show').querySelector('[value="' + x[0] + '"]'); AP.draw(b, h`${x[1]}<span class="am-acc-count">${A ? count(x[0]) : ''}</span>`); b.setAttribute('aria-pressed', String(show === x[0])); });
    AP.draw($('acc-notes'), h`${A && failed ? h`<p class="am-warn" role="alert">${AP.icon('warning')}<span>Not up to date. ${failed}</span>${again()}</p>` : ''}${(A ? A.warnings : []).map(function (w) { return h`<p class="am-warn">${AP.icon('warning')}<span>${w}</span></p>`; })}`);
    paint($('acc-table'), table()); tips();
    if (open) { paint($('acc-work'), detail(r)); AP.picker.put($('acc-work')); side(h``, fileOf(r)); }
    AP.picker.put($('acc-add')); AP.bar.draw();
  }

  /* ---------- Python ---------- */
  /* one call after the other, each answered: what fails is an answer too */
  var chain = Promise.resolve(), queued = null, wants = [];
  function call(fn) {
    return chain = chain.then(fn).catch(function (e) { console.warn('AP: Accrual', e); return { error: { code: 'failed', message: 'The accrual could not be read. Try again.' } }; });
  }
  /* the rows with the ticks that Python does not have yet */
  function overlay() {
    A = server; if (!A || !wants.length) return;
    var on = {}, by = {}; wants.forEach(function (w) { on[w.id] = w.on; });
    A = Object.assign({}, server, { totals: server.totals.map(function (t) { return by[t.company + t.currency] = Object.assign({}, t); }) });
    A.rows = server.rows.map(function (r) {
      if (!(r.id in on) || on[r.id] === r.on) return r;
      var t = by[r.company + r.currency], up = on[r.id];
      if (t) { t.to_accrue = sum([t.to_accrue, up ? r.to_accrue : -r.to_accrue]); t.invoices += up ? 1 : -1; }
      return Object.assign({}, r, { on: up });
    });
  }
  function take(r) {
    if (month && r.month !== month) return;                  /* of the month before: this one's is on its way */
    server = r.accrual; chosen = r.choices; months = r.months; month = r.month; failed = '';
    wants = wants.filter(function (w) { return !w.saved; }); overlay();
  }
  /* one that did not start yet asks for the month of that moment, so it is enough for everyone who wants one */
  function load() {
    return queued = queued || call(function () {
      var m = month; queued = null;
      return AP.api.accrual(m || null).then(function (r) { if (!AP.isError(r)) take(r); else if (m === month) failed = r.error.message; return r; });
    }).then(function (r) { render(); return r; });
  }
  function choose(id, change, after, want) {
    var of = month, r = row(id) || S.inv[id] || {}, about = { company: r.company, number: r.number, amount: r.amount };
    return S.queue(call(function () { return AP.api.choose_accrual(of, id, change, about); }).then(function (r) {
      var bad = AP.isError(r);
      if (bad) { wants = wants.filter(function (w) { return w !== want; }); overlay(); if (after) after(r.error.message); else AP.say(r.error.message); }
      else { if (want) want.saved = true; if (r.accrual) take(r); if (after) after(''); if (r.act) S.readActs(); }
      render(); if (!bad && r.accrual) return true;
      return load().then(function () { return !bad; });
    }));
  }
  /* what is being typed or saved comes first: Copy and Export give what the screen then shows */
  function ready() {
    var a = document.activeElement; if (typedAmount != null && a && a.id === 'acc-amount') amount(a);
    var now = chain; return now.then(function () { return now === chain ? null : ready(); });
  }
  function tick(id) {
    var r = row(id); if (!r) return; var want = { id: id, on: !r.on };
    if (want.on && r.amount == null && mine(r).amount == null) { open(id); AP.say('Enter the amount to accrue first.'); return; }
    wants.push(want); overlay();
    if (show === 'check') kept = id; render(); choose(id, { on: want.on }, null, want);
  }

  /* ---------- moving ---------- */
  function fresh() { split = null; other = null; typedAmount = null; wrong = ''; }
  function focusRow() { var el = $('acc-row-' + at); if (el) { el.focus({ preventScroll: true }); AP.reveal(el); } }
  function open(id, on) { if (id !== at) { fresh(); $('acc-detail').scrollTop = 0; $('acc-work').scrollTop = 0; } at = kept = id; opened = on !== false; render(); focusRow(); }
  function close() { opened = false; kept = ''; fresh(); render(); focusRow(); }
  function step(by) {
    var ids = shown().map(function (r) { return r.id; }), n = ids.indexOf(at) + by; if (!ids[n]) return;
    if (opened) return open(ids[n]); at = ids[n]; kept = ''; render(); focusRow();
  }
  function setShow(v) { show = v; kept = ''; at = ''; opened = false; fresh(); render(); $('acc-table').scrollTop = 0; }
  function setMonth(m) { if (!m || m === month) return; month = m; A = server = null; wants = []; failed = ''; at = kept = ''; opened = false; fresh(); render(); load(); }

  /* ---------- acts ---------- */
  function put(n, value) { var r = row(at), x = r.lines[n]; other = null; choose(r.id, r.lines.length === 1 ? { coding: value } : { part: x.key, coding: value }); }
  function restore(n) { var r = row(at), x = r.lines[n], m = mine(r); choose(r.id, m.parts && m.parts[x.key] ? { part: x.key, coding: null } : { coding: null }); }
  function use(n) {
    var gl = other.gl.trim(), c = other.cost.trim(), r = row(at), x = r.lines[n]; if (!gl) { $('acc-gl').focus(); return AP.say('Enter a GL.'); }
    var value = { gl: gl, cost: c };
    choose(r.id, r.lines.length === 1 ? { coding: value } : { part: x.key, coding: value }, function (error) { if (error) AP.say(error); else other = null; });
  }
  function amount(input) {
    var r = row(at), v = AP.readMoney(input.value); typedAmount = input.value; wrong = '';
    if (v === '' ) { typedAmount = null; return choose(r.id, { amount: null }); }
    if (v.error) { wrong = v.error; return render(); }
    typedAmount = null; if (Math.abs(v - r.to_accrue) < CENT) return render();
    choose(r.id, { amount: v });
  }
  function startSplit() {
    var r = row(at);
    function line(x) { return { gl: x.coding ? x.coding.gl : '', cost: cost(x.coding), amount: num(x.amount).replace(/^\((.*)\)$/, '-$1') }; }
    split = { id: r.id, lines: byHand(r) || r.lines.length > 1 ? r.lines.map(line) : [line(r.lines[0]), { gl: '', cost: '', amount: '' }], problem: '' };
    render(); var f = $('acc-s-amount-0'); f.focus(); f.select();
  }
  function saveSplit() {
    var bad = '', out = split.lines.map(function (x, n) { var v = AP.readMoney(x.amount); if (!bad && !x.gl.trim()) bad = 'Enter a GL on line ' + (n + 1) + '.'; if (!bad && typeof v !== 'number') bad = 'Enter an amount on line ' + (n + 1) + '.'; return { amount: v, coding: { gl: x.gl, cost: x.cost } }; });
    if (!bad && Math.abs(left()) >= CENT) bad = 'The lines do not add up to the amount to accrue.';
    if (bad) { split.problem = bad; return render(); }
    choose(at, { lines: out }, function (error) { if (!split) return; if (error) split.problem = error; else split = null; });
  }
  function net(key) {
    var r = row(at);
    AP.picker.open($('acc-work'), { key: 'acc net ' + key, label: 'Find a line', from: function () { return r.lines.filter(function (x) { return x.key !== key; }).map(function (x) { return { id: x.key, title: x.label || 'Line', text: x.coding ? said(x.coding) : 'No coding', amount: num(x.amount) }; }); }, pick: function (onto) { choose(r.id, { net: key, onto: onto }); } });
  }
  function add() {
    if (AP.picker.key() === 'acc add') return AP.picker.close();
    AP.picker.open($('acc-add'), { key: 'acc add', label: 'Find an invoice in the tracker',
      from: function () { var on = {}; A.rows.forEach(function (r) { if (r.on) on[r.id] = true; }); return AP.invoiceChoices(S.snap.invoices.filter(function (i) { return !on[i.id]; }), function (i) { return S.stage(i) === 'paid' ? 1 : 0; }); },
      pick: function (id) { find.value = ''; show = 'on'; fresh(); choose(id, { on: true }).then(function (ok) { if (ok) open(id); }); } });
  }
  function copy() {
    ready().then(function () { return AP.api.accrual_table(month); }).then(function (r) {
      if (AP.isError(r)) return AP.say(r.error.message);
      AP.toClipboard(r.text, { html: r.html }).then(function (ok) { if (ok) AP.say(AP.n(r.lines, 'line') + ' copied' + (r.uncoded ? ', ' + r.uncoded + ' without coding' : '')); });
    });
  }

  document.querySelector('[data-view="accrual"].s4-view').addEventListener('click', function (e) {
    var b = e.target.closest('button, input'), d = b && b.dataset, r = row(at), tr;
    if (b && d.accAgain != null) return load();
    if (!b) { if (e.target.closest('[data-check]')) return; tr = e.target.closest('[data-id], [data-of]'); if (tr) { var id = tr.dataset.id || tr.dataset.of; if (opened && id === at) close(); else open(id); } return; }
    if (d.accOn != null) { at = d.accOn === at || opened ? at : d.accOn; e.preventDefault(); setTimeout(function () { tick(d.accOn); focusRow(); }, 0); }
    else if (b.closest('#acc-show')) setShow(b.value);
    else if (b.id === 'acc-add-open') add();
    else if (!r) return;
    else if (b.id === 'acc-close') close();
    else if (b.id === 'acc-toggle') tick(at);
    else if (d.accCode != null) { var x = r.lines[+d.accCode], o = options(r, x)[+d.at]; if (!x.coding || x.match !== 'Matched' || code(o.coding) !== code(x.coding)) put(+d.accCode, o.coding); }
    else if (d.accFold != null) { spread[r.id + r.lines[+d.accFold].key] = b.getAttribute('aria-expanded') !== 'true'; render(); }
    else if (d.accOther != null) { other = { key: d.accOther, gl: '', cost: '' }; render(); $('acc-gl').focus(); }
    else if (d.accUse != null) use(+d.accUse);
    else if (d.accRestore != null) restore(+d.accRestore);
    else if (d.accMore != null) { more[d.accMore] = true; render(); }
    else if (d.accNet != null) net(d.accNet);
    else if (d.accApart != null) choose(at, { net: d.accApart, onto: null });
    else if (b.id === 'acc-amount-back') { typedAmount = null; choose(at, { amount: null }); }
    else if (b.id === 'acc-split') startSplit();
    else if (b.id === 'acc-unsplit') choose(at, { lines: [] });
    else if (b.id === 'acc-s-add') { var n = left(); split.lines.push({ gl: '', cost: '', amount: Math.abs(n) < CENT ? '' : AP.plain(n) }); split.problem = ''; render(); $('acc-s-gl-' + (split.lines.length - 1)).focus(); }
    else if (d.accDrop != null) { split.lines.splice(+d.accDrop, 1); split.problem = ''; render(); }
    else if (b.id === 'acc-s-save') saveSplit();
    else if (b.id === 'acc-s-cancel') { split = null; render(); }
  });
  $('acc-months').addEventListener('s4-select', function (e) { if (e.detail.item) setMonth(e.detail.item.dataset.month); });
  find.addEventListener('input', render);
  var work = $('acc-work');
  work.addEventListener('input', function (e) {
    var m = /^acc-s-(gl|cost|amount)-(\d+)$/.exec(e.target.id);
    if (m && split) { split.lines[+m[2]][m[1]] = e.target.value; split.problem = ''; AP.draw($('acc-s-left'), splitLeft()); $('acc-s-problem').textContent = ''; }
    else if (other && e.target.id === 'acc-gl') other.gl = e.target.value; else if (other && e.target.id === 'acc-cost') other.cost = e.target.value;
    else if (e.target.id === 'acc-amount') typedAmount = e.target.value;
  });
  /* the last empty amount of a split takes what is left */
  work.addEventListener('focusin', function (e) {
    var m = /^acc-s-amount-(\d+)$/.exec(e.target.id), n; if (!m || !split || e.target.value || Math.abs(n = left()) < CENT) return;
    split.lines[+m[1]].amount = e.target.value = AP.plain(n); e.target.select(); AP.draw($('acc-s-left'), splitLeft());
  });
  work.addEventListener('change', function (e) { if (e.target.id === 'acc-amount' && typedAmount != null) amount(e.target); });
  work.addEventListener('keydown', function (e) {
    var id = e.target.id || ''; if (!e.target.matches('input') || e.target.closest('.am-picker')) return;
    if (e.key === 'Enter') { e.preventDefault(); if (id === 'acc-amount') { if (typedAmount != null) amount(e.target); } else if (/^acc-s-/.test(id)) saveSplit(); else use(+$('acc-use').dataset.accUse); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); fresh(); render(); focusRow(); }
  });
  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || AP.view() !== 'accrual' || S4.pages.current(AP.app()) || AP.typing(e) || document.querySelector('dialog[open]')) return;
    if (Array.prototype.some.call(document.querySelectorAll('[role="menu"]'), function (m) { return m.getClientRects().length > 0; })) return;
    var t = e.target, free = !t.closest('button, a, summary') || !!t.closest('.am-acc-row'), key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (key === 'ArrowDown' || key === 'ArrowUp') { if (t.closest('#acc-show, .s4-nav-rail')) return; e.preventDefault(); if (!$('acc-table').contains(t) && !opened) focusRow(); else step(key === 'ArrowDown' ? 1 : -1); }
    else if (key === 'Escape' && opened) { e.preventDefault(); close(); }
    else if (e.repeat || !at) return;
    else if (key === 'u') { e.preventDefault(); S.undo(); }
    else if (key === ' ' && free) { e.preventDefault(); e.stopPropagation(); tick(at); }
    else if (key === 'Enter' && free) { e.preventDefault(); e.stopPropagation(); if (opened) close(); else open(at); }
  }, true);                                          /* before Orion, which makes a click of Enter on a row */

  side = P.side($('acc-side'));
  AP.accrualView = { month: function () { return month; }, ready: ready };
  AP.bar('accrual', function () { return { note: '', actions: h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="acc-copy" ${A && count('on') ? '' : h`disabled`}>${AP.icon('copy')}Copy Table</button>${AP.exportButton}` }; });
  document.addEventListener('click', function (e) { if (e.target.closest('#acc-copy')) copy(); });
  /* it is worked out when the screen is open, and again when something it is made of changed */
  var stale = true;
  function ask() { if (AP.view() === 'accrual' && S.snap && stale) { stale = false; load().then(function (r) { if (AP.isError(r)) stale = true; }); } }
  AP.on('view', function (v) { if (v === 'accrual') { render(); ask(); } });
  AP.on('data', function () { stale = true; ask(); });
  AP.on('new', function () { stale = true; ask(); });
})();
