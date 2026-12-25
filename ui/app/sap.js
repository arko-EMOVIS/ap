/* Invoice Filing: one box for whatever SAP lists. Recorded invoices (5500 lines) get their number and move to Recorded.
   For payments (1500 lines) the person picks the company and which invoices each one paid, and those move to their vendor's
   folder (src/ap/sap_numbers.py, src/ap/stamping.py). What AP is not sure about starts unselected.
   Under it: invoices without a number yet, and the dates to enter in the tracker, each with a way back. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, side = P.side($('sap-side')), SHOWN = 8;
  var running = false, places = {}, picking = null, pickWhite = false, later = false, told = {};       /* places: where a person wants a new stamp, by the row's key */

  var T = { kind: 'recorded', box: $('sap-lines'), rows: $('sap-rows'), result: $('sap-result'), after: $('sap-after'), clear: $('sap-clear'),
    plan: null, ticks: {}, current: '', file: '', turn: 0, timer: 0, looking: false, stale: false, ending: false, problem: '', failed: [], company: '', picks: {}, pdfs: {}, into: {}, seen: {}, pays: false };      /* pdfs, into: the PDFs and vendor folders a person selected */

  /* recorded invoices come first when both are pasted: a payment files what is recorded */
  function pays(line) { return /^\s*15\d{8}\b/.test(line); }
  function kindOf(text) {
    var all = text.split('\n').filter(function (l) { return /^\s*(\d{1,2}\/\d{1,2}\/\d{4}\s+)?\d{10}\b/.test(l); });     /* SAP can put a date first */
    return all.some(pays) && (T.pays || all.every(pays)) ? 'paid' : 'recorded';
  }

  function can(r) { return r.state === 'ready' || r.state === 'check'; }
  function on(r) { return can(r) && (tick(r) in T.ticks ? T.ticks[tick(r)] : r.state === 'ready' || !r.doubt && (!!T.pdfs[r.line] || !!T.into[r.vendor_key])); }
  function rowOf(id) { return T.plan && T.plan.rows.filter(function (r) { return r.id === id; })[0]; }
  /* a person's tick stays with the PDF for as long as AP says the same about it, wherever its stamp goes */
  function tick(r) { return r.key ? [r.key, r.state].concat(r.given, r.lines, r.why, r.goes).join('\n') : r.id; }

  /* ---------- payments ---------- */
  function rowsOf(p) { return p.choices.map(function (c) { return c.row && rowOf(c.row); }).filter(Boolean); }
  /* SAP does not always say it: then that of the selected invoices, or of all when they agree */
  function money(p) {
    function one(list) { return list.length && list.every(function (c) { return c.currency === list[0].currency; }) ? list[0].currency : ''; }
    return p.currency || one(picked(p)) || one(p.choices) || (T.company === '1320' && !p.choices.length ? 'CAD' : 'USD');
  }
  function picked(p) { return p.choices.filter(function (c) { return p.picked.indexOf(c.id) >= 0; }); }
  function cents(n) { return Math.round(n * 100); }
  function sum(p) { return picked(p).reduce(function (n, c) { return n + cents(c.amount); }, 0); }
  /* what the selection is over (or, below 0, short). Payments of one invoice are looked at together */
  function excess(p) {
    var group = [p], have = {}, n = 0, found = true;
    while (found) { found = false; T.plan.payments.forEach(function (x) { if (group.indexOf(x) < 0 && group.some(function (g) { return g.picked.some(function (id) { return x.picked.indexOf(id) >= 0; }); })) { group.push(x); found = true; } }); }
    group.forEach(function (g) { n -= cents(g.amount); picked(g).forEach(function (c) { if (!have[c.id]) { have[c.id] = true; n += cents(c.amount); } }); });
    return n;
  }

  /* what the button would do */
  function go() {
    if (!T.plan) return [];
    if (T.kind === 'recorded') return T.plan.rows.filter(on);
    return [].concat.apply([], T.plan.payments.map(function (p) { return picked(p).map(function (c) { return c.row && rowOf(c.row); }); })).filter(function (r, n, all) { return r && can(r) && all.indexOf(r) === n; });       /* once, also with two payments */
  }

  function ask() { var pay = T.kind === 'paid'; return { lines: T.box.value, places: places, company: pay ? T.company : '', picks: pay ? T.picks : {}, pdfs: T.pdfs, into: T.into }; }
  function look() {
    var text = T.box.value, mine = ++T.turn, open = rowOf(T.current); clearTimeout(T.timer); stopPicking(); T.stale = false;
    T.clear.hidden = !text; T.kind = kindOf(text); $('sap-company-row').hidden = T.kind !== 'paid';
    if (!text.trim() || T.kind === 'paid' && !T.company) { T.plan = null; T.looking = T.ending = false; T.problem = ''; render(); return Promise.resolve(); }
    T.looking = true; T.problem = ''; render();
    return AP.api.stamp_look(ask()).then(function (r) {
      if (mine !== T.turn) return;                       /* the lines changed meanwhile */
      T.looking = false;
      if (T.ending && !AP.isError(r) && over(r)) { if (r.others) return rest(); empty(); render(); $('sap-main').scrollTop = 0; return; }
      T.ending = false;
      if (AP.isError(r)) { T.problem = r.error.message; T.plan = null; }
      else {
        T.plan = r;
        /* another spot makes another row: the selection stays with the PDF */
        r.rows.forEach(function (x) { if (x.key && open && open.key === x.key || open && open.invoice_id && open.invoice_id === x.invoice_id) T.current = x.id; });
      }
      render();
    });
  }
  /* both kinds were pasted: go to the payments or back. Only what is done leaves the box */
  function turn(pay) { T.pays = pay; T.failed = []; T.ending = false; T.plan = null; T.file = ''; return look(); }
  function rest() { var paid = T.kind === 'paid'; T.box.value = T.box.value.split('\n').filter(function (l) { return pays(l) !== paid; }).join('\n'); return turn(!paid); }

  /* ---------- drawing ---------- */
  function place(r) {
    if (r.state === 'blocked') return 'Not moved';
    if (r.state === 'done') return r.goes;
    return r.moves ? r.goes.replace(/ (\d{4})$/, '\u00a0$1') : 'Stays in ' + r.goes;
  }
  function why(r) {
    var warn = r.state === 'blocked' || r.state === 'check';
    return h`<span class="${r.state === 'blocked' ? 'am-muted' : ''}">${place(r)}</span>${r.why.map(function (w, n) { return h`<small class="${warn && !n ? 'am-sap-warn' : ''}">${w}</small>`; })}${r.can_place && r.state === 'blocked' ? h`<button class="s4-button am-sap-spot" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-spot="${r.id}">Place Stamp</button>` : ''}${r.state === 'blocked' && r.line && !r.file_id ? h`<button class="s4-button am-sap-spot" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-pdf="${r.id}">Select PDF</button>` : ''}${r.state === 'blocked' && r.vendor_key ? h`<button class="s4-button am-sap-spot" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-folder="${r.id}">Select Folder</button>` : ''}`;
  }
  /* where the picker of a row opens */
  function under(r, cols) { return r ? h`<tr class="am-slot"><td colspan="${cols}"><div data-slot="${'row ' + (r.line || r.vendor_key)}"></div></td></tr>` : ''; }
  function credit(n) { return n < 0 ? h`<small>${AP.status('Credit Memo', 'warning')}</small>` : ''; }
  var DONE = h`<span class="am-sap-done" data-tooltip="Completed">${AP.icon('check')}</span>`;
  function check(attr, id, name) { return h`<label class="s4-checkbox"><input type="checkbox" ${attr}="${id}" aria-label="${name}"><span class="s4-checkbox-box"></span></label>`; }
  function row(r) {
    return h`<tr data-row="${r.id}" data-state="${r.state}" aria-selected="false">
      <td>${can(r) ? h`<label class="s4-checkbox"><input type="checkbox" data-tick="${r.id}" aria-label="${r.vendor + ' ' + r.invoice}"><span class="s4-checkbox-box"></span></label>` : r.state === 'done' ? DONE : ''}</td>
      <td class="am-sap-no">${r.given.map(function (n) { return h`<span>${n}</span>`; })}</td>
      <td>${r.file_id ? h`<button class="am-link" type="button">${r.vendor}</button>` : r.vendor}<small>${r.invoice}</small></td>
      <td class="s4-num">${r.amount == null ? '' : AP.money(r.amount, r.currency || 'USD')}${credit(r.amount)}</td>
      <td>${why(r)}</td></tr>${under(r, 5)}`;
  }
  function table(cols, head, body) {
    return h`<div class="s4-table-wrap am-table am-sap-table" data-layout="scroll"><table class="s4-table"><colgroup>${cols.map(function (c) { return h`<col data-c="${c}">`; })}</colgroup><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }
  function choice(p, c) {
    var r = c.row && rowOf(c.row), done = r && r.state === 'done', ticked = p.picked.indexOf(c.id) >= 0;
    return h`<tr data-choice="${c.id}" data-row="${r ? r.id : ''}" data-state="${r ? r.state : ''}" aria-selected="false">
      <td>${done ? DONE : h`<label class="s4-checkbox"><input type="checkbox" data-paid="${c.id}" aria-label="${c.vendor + ' ' + c.number}"><span class="s4-checkbox-box"></span></label>`}</td>
      <td><button class="am-link" type="button">${c.number || 'No number'}</button>${p.choices.some(function (x) { return x.vendor !== c.vendor; }) ? h`<small>${c.vendor}</small>` : ''}</td>
      <td>${c.day ? AP.date(c.day) : ''}</td>
      <td class="s4-num">${AP.money(c.amount, c.currency || money(p))}${credit(c.amount)}</td>
      <td>${c.taken ? h`<span class="am-muted">Selected for ${c.taken}</span>` : r ? why(r) : c.recorded ? '' : h`<span class="am-muted">Not Recorded</span>`}</td></tr>${under(r, 5)}`;
  }
  function state(p) {
    var gap = excess(p), m = money(p);
    if (p.problem) return AP.status('Needs Review', 'warning');
    if (!p.picked.length) return AP.status('No Invoices Selected', 'warning');
    if (p.state === 'mixed') return AP.status('Two Currencies', 'warning');
    if (!gap) return rowsOf(p).length && rowsOf(p).every(function (r) { return r.state === 'done'; }) ? AP.status('Done', 'success') : AP.status('Matched', 'success');
    if (p.state === 'withheld') return AP.status('Matched, 10% Withheld', 'info');
    return AP.status(AP.money(Math.abs(gap) / 100, m) + (gap > 0 ? ' Over' : ' Short'), 'warning');
  }
  function payment(p) {
    var seen = T.seen[p.number] = T.seen[p.number] || {}, m = money(p), all = p.choices, offer = p.hint.length && !p.picked.length, list, gap;
    all.forEach(function (c) { if (p.picked.indexOf(c.id) >= 0 || offer && p.hint.indexOf(c.id) >= 0) seen[c.id] = true; });
    /* AP's own answer that matches needs no list beside it; once a person sees more, it stays */
    if (seen.few == null) seen.few = !p.touched && p.state === 'match'; else if (p.touched) seen.few = false;
    list = all.filter(function (c, n) { return seen.all || n < (seen.few ? 0 : SHOWN) || seen[c.id]; });
    gap = excess(p) !== 0;
    return h`<section class="s4-pane am-pay" data-pay="${p.number}" aria-label="${'Payment to ' + p.vendor}">
      <div class="am-line"><div class="am-grow"><h3 class="s4-pane-title">${p.vendor}</h3><p class="am-muted">Payment ${p.number}, ${AP.date(p.day)}</p></div><div class="am-pay-end"><span class="am-pay-sum">${AP.money(p.amount, m)}</span>${state(p)}</div></div>
      ${p.problem ? h`<p class="am-sap-warn">${p.problem}</p>` : ''}
      ${!p.problem && !all.length ? h`<p class="am-muted">No open invoices for this vendor in ${T.company}.</p>` : ''}
      ${list.length ? table(['tick', 'inv', 'day', 'amount', 'to'], h`<th><span class="s4-visually-hidden">Paid</span></th><th>Invoice</th><th>Date</th><th class="s4-num">Amount</th><th>Destination</th>`, list.map(function (c) { return choice(p, c); })) : ''}
      ${p.note && !p.picked.length ? h`<p class="am-muted">${p.note}</p>` : ''}
      ${p.problem ? '' : h`<div class="am-pay-foot">${p.picked.length && gap ? h`<p class="am-pay-total">Selected <b>${AP.money(sum(p) / 100, m)}</b> of ${AP.money(p.amount, m)}</p>` : ''}
        ${offer ? h`<p class="am-muted">${all.filter(function (c) { return p.hint.indexOf(c.id) >= 0; }).map(function (c) { return c.number; }).join(', ')} ${p.note ? 'would match. Review before selecting.' : 'would match with 10% withheld.'}</p><button class="s4-button" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-hint>Select</button>` : ''}
        <span class="am-grow"></span>${list.length < all.length ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-more>Show All ${all.length}</button>` : ''}<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-add>Find Invoice</button></div><div data-slot="${'pay ' + p.number}"></div>`}
    </section>`;
  }

  function invoices(what) { return S.snap ? Object.keys(S.snap[what]).map(function (id) { return S.inv[id]; }).filter(Boolean) : []; }
  function waiting() { return invoices('recorded').filter(function (i) { return !S.snap.recorded[i.id].sap; }).sort(AP.recordView.order); }
  /* a date to enter in the tracker: [invoice, recorded or paid] */
  function toEnter() {
    return [].concat(invoices('recorded').filter(function (i) { return S.snap.recorded[i.id].sap; }).map(function (i) { return [i, 'recorded']; }), invoices('paid').map(function (i) { return [i, 'paid']; }))
      .sort(function (a, b) { return a[0].row - b[0].row; });
  }
  var FIELD = { recorded: 'Date Recorded', paid: 'Payment Date' };
  function who(i) { return h`<span class="s4-list-content"><button class="am-link s4-list-headline" type="button" data-look="${i.id}">${i.vendor}</button><span class="s4-list-supporting">${i.number}, ${S.amount(i)}</span></span>`; }
  function small(way, i, kind, text) { return h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-way="${way}" data-id="${i.id}" data-kind="${kind}" aria-label="${text + ': ' + i.vendor + ' ' + i.number}">${text}</button>`; }
  /* what is still to do for what was stamped or recorded, whoever pasted it and whenever */
  function after() {
    var have = {}, enter = toEnter(), some = T.plan && T.kind === 'recorded' && T.plan.rows.length;
    if (some) T.plan.rows.forEach(function (r) { if (r.invoice_id) have[r.invoice_id] = true; });
    var missing = T.kind === 'paid' && T.plan ? [] : waiting().filter(function (i) { return !have[i.id]; });
    return h`${missing.length ? h`<section class="s4-pane am-sap-list" aria-label="Awaiting SAP Number"><h3 class="s4-pane-title">Awaiting SAP Number <span class="am-sub">${missing.length}</span></h3>
        <p class="am-muted">${some ? 'Marked as recorded, but not in the pasted lines.' : 'Marked as recorded. Paste their SAP lines above.'}</p>
        <ul class="s4-list" data-style="segmented">${missing.map(function (i) {
          return h`<li><div class="s4-list-item am-past" data-waits="${i.id}">${who(i)}<span class="am-sap-date"><span>${AP.when(S.snap.recorded[i.id].at, S.today)}</span></span>${small('not', i, 'recorded', 'Mark as Not Recorded')}</div></li>`;
        })}</ul></section>` : ''}
      ${enter.length ? h`<section class="s4-pane am-sap-list" aria-label="Update Tracker"><h3 class="s4-pane-title">Update Tracker <span class="am-sub">${enter.length}</span></h3>
        <p class="am-muted">These dates go in the tracker. Items leave this list when it is saved.</p>
        <ul class="s4-list" data-style="segmented">${enter.map(function (x) {
          var i = x[0], k = x[1];
          return h`<li><div class="s4-list-item am-past" data-enter="${i.id}" data-kind="${k}">${who(i)}<span class="am-sap-date"><span>${AP.date(dateOf(i, k))}</span><small>${FIELD[k]}</small></span><button class="s4-button" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-way="update" data-id="${i.id}" data-kind="${k}" aria-label="${'Update Cell: ' + i.vendor + ' ' + i.number}">Update Cell</button>${small('enter', i, k, 'Go to Cell')}${small('back', i, k, 'Remove Stamp')}</div>${told[k + i.id] ? h`<p class="am-muted am-sap-told" role="status">${told[k + i.id]}</p>` : ''}</li>`;
        })}</ul></section>` : ''}`;
  }
  function dateOf(i, kind) { return kind === 'paid' ? S.snap.paid[i.id].day : AP.local(S.snap.recorded[i.id].at).slice(0, 10); }

  function render() {
    if (!S.snap) return;
    AP.picker.keep();
    var t = T, plan = t.plan, text = t.box.value.trim(), none = !plan || !plan.rows.length && !plan.unread.length && !plan.payments.length;
    AP.draw(t.result, t.failed.length ? h`<section class="s4-pane am-sap-result" aria-label="Not Completed"><h3 class="s4-pane-title">Not Completed</h3>${t.failed.map(function (x) { return h`<p class="am-sap-warn">${x}</p>`; })}</section>` : h``);
    var rest = plan ? h`${plan.unread.length ? h`<div class="am-sap-unread"><p class="am-sap-warn">AP could not read ${AP.n(plan.unread.length, 'line')}:</p>${plan.unread.map(function (x) { return h`<p class="am-muted">${x}</p>`; })}</div>` : ''}
      ${plan.others && !none ? h`<div class="am-line"><p class="am-grow am-muted">${t.kind === 'paid' ? AP.n(plan.others, 'recorded invoice') + ' also pasted.' : AP.n(plan.others, 'payment') + ' also pasted.'}</p><button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-other>${t.kind === 'paid' ? 'Go to Invoices' : 'Go to Payments'}</button></div>` : ''}` : '';
    AP.draw(t.rows, t.problem ? AP.empty('warning', 'PDF Check Failed', t.problem, h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-again>Try Again</button>`)
      : t.kind === 'paid' && text && !t.company ? h``
      : none ? (t.looking ? h`<p class="am-muted" role="status">Checking PDFs…</p>` : text ? AP.empty('search', 'No SAP Numbers Found', 'The pasted lines contain no SAP numbers.') : h``)
      : t.kind === 'paid' ? h`${plan.payments.map(payment)}${rest}`
      : h`<section class="s4-pane" aria-label="The PDFs">${plan.rows.length ? table(['tick', 'no', 'who', 'amount', 'to'], h`<th><span class="s4-visually-hidden">Stamp</span></th><th>SAP Number</th><th>Invoice</th><th class="s4-num">Amount</th><th>Destination</th>`, plan.rows.map(row)) : ''}${rest}</section>`);
    AP.picker.put($('sap-main')); t.rows.toggleAttribute('data-busy', t.looking);
    AP.draw(t.after, after());
    if (plan) {
      plan.rows.forEach(function (r) { var x = t.rows.querySelector('[data-tick="' + r.id + '"]'); if (x) x.checked = on(r); });
      plan.payments.forEach(function (p) { t.rows.querySelectorAll('[data-pay="' + p.number + '"] [data-paid]').forEach(function (x) { x.checked = p.picked.indexOf(x.dataset.paid) >= 0; }); });
    }
    show(); AP.bar.draw();
  }
  function show() {
    var t = T, all = t.plan ? t.plan.rows : [], r = t.file ? null : rowOf(t.current) || all.filter(function (x) { return x.file_id; })[0], i = t.file && S.inv[t.file];
    t.current = r ? r.id : '';
    $('sap-side').closest('.am-duo').toggleAttribute('data-bare', !r && !i);      /* no PDF to show yet */
    t.rows.querySelectorAll('tr[data-row]').forEach(function (tr) { tr.setAttribute('aria-selected', String(r ? tr.dataset.row === r.id : !!i && tr.dataset.choice === i.id)); });
    if (picking && (!r || picking.id !== r.id)) stopPicking();
    if (picking) return drawSpot(r);
    side(spot(r), r ? r.file_id : i ? i.file_id : '', '', r ? r.why[0] : i ? '' : 'Select an invoice to preview its PDF with the stamp.');
    var title = $('sap-side').querySelector('.s4-empty-title'); if (title && !r && !i) title.textContent = 'No PDF Selected';
  }

  /* ---------- the stamp's spot: AP's own unless the person picks one, in black or in white for a dark page ---------- */
  function colors(white) {
    return h`<div class="s4-button-group" data-connected data-select="single" data-fit="content" id="sap-color" aria-label="Stamp color">
      <button class="s4-button" type="button" value="black" aria-pressed="${!white}">Black</button><button class="s4-button" type="button" value="white" aria-pressed="${white}">White</button></div>`;
  }
  function spot(r) {
    if (!r || !r.file_id || !(r.can_place || r.line || r.vendor_key)) return h``;
    return h`<div class="am-line am-sap-place">${r.can_place ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-spot="${r.id}">${r.placed ? 'Move Stamp' : 'Place Stamp'}</button>` : ''}
      ${r.line ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-pdf="${r.id}">Change PDF</button>` : ''}${r.vendor_key ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-folder="${r.id}">Change Folder</button>` : ''}
      ${r.placed ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="sap-auto">Automatic Position</button><span class="am-grow"></span>${colors(r.white)}` : ''}</div>`;
  }
  function drawSpot() {
    var top = $('sap-side').querySelector('.am-side-top');
    AP.draw(top, h`<div class="am-line am-sap-place"><p class="am-grow">Click the page to place the stamp.</p>${colors(pickWhite)}<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="sap-spot-stop">Cancel</button></div>`);
  }
  function stopPicking() { if (picking) { var p = picking; picking = null; p.tool.end(); } }
  function stopped() { stopPicking(); if (later) { later = false; look(); } else show(); }
  function pick(id) {
    var r = rowOf(id); if (!r || !r.can_place || running || T.looking) return;
    stopPicking(); T.current = id; T.file = ''; show();
    var view = side.viewer(); if (!view) return AP.say('Widen the window to place the stamp.');
    var had = places[r.key]; pickWhite = !!(had && had.white);
    picking = { id: id };
    picking.tool = view.pick({ fileId: r.file_id + '-plain', lines: r.lines, size: r.size, white: pickWhite, at: had ? [had.x, had.y] : null,
      done: function (x, y) { picking = null; places[r.key] = { x: x, y: y, white: pickWhite }; look(); },
      stop: stopped });
    drawSpot();
  }

  /* ---------- doing it ---------- */
  function run() {
    var t = T, all = go(); if (!all.length || running || t.looking) return;
    stopPicking(); running = true; t.failed = []; show(); AP.bar.draw(); t.box.readOnly = true;
    var want = ask(); want.rows = all.map(function (r) { return r.id; });
    S.queue(AP.api.stamp(want)).then(function (r) {
      running = false; t.box.readOnly = false;
      if (AP.isError(r)) { AP.say(r.error.message); return look(); }
      t.failed = r.failed;
      if (r.acts.length) AP.say(words(r.rows.length, true), 'Undo', function () { if (r.batch) S.undoBatch(r.batch); else S.undo(r.acts[0]); });
      S.readActs();
      t.ending = !r.failed.length;
      return S.reload().then(look);        /* they wait for the tracker now */
    });
  }
  /* all that was pasted is done: the box is ready for the next lines */
  function over(plan) {
    return !plan.unread.length && plan.rows.length && plan.rows.every(function (x) { return x.state === 'done'; }) && plan.payments.every(function (p) { return p.picked.length; });
  }
  function words(n, past) { return past ? 'Filed ' + AP.n(n, 'invoice') : 'File ' + AP.n(n, 'Invoice'); }
  function empty() { clearTimeout(T.timer); T.turn += 1; T.box.value = ''; T.plan = null; T.looking = T.ending = false; T.problem = T.file = T.company = ''; T.failed = []; T.picks = {}; T.pdfs = {}; T.into = {}; T.seen = {}; T.kind = 'recorded'; T.pays = false; T.clear.hidden = $('sap-company-row').hidden = true;
    $('sap-company').querySelectorAll('button').forEach(function (b) { b.setAttribute('aria-pressed', 'false'); }); }

  /* ---------- what the person does ---------- */
  function setPicks(p, ids) {
    /* an invoice has one payment: selected here, it leaves the other one for good. Unless they are parts of it: for
       nothing else, and together no more than it (_paid_once in src/ap/sap_numbers.py) */
    var others = T.plan.payments.filter(function (x) { return x !== p && x.picked.some(function (id) { return ids.indexOf(id) >= 0; }); });
    var it = p.choices.concat.apply([], others.map(function (x) { return x.choices; })).filter(function (c) { return c.id === ids[0]; })[0];
    var parts = ids.length === 1 && it && others.every(function (x) { return x.picked.length === 1 && x.state !== 'withheld'; }) &&
      others.reduce(function (n, x) { return n + cents(x.amount); }, cents(p.amount)) <= cents(it.amount);
    others.forEach(function (x) {
      if (parts) { T.picks[x.number] = x.picked.slice(); return; }
      x.picked = x.picked.filter(function (id) { return ids.indexOf(id) < 0; });
      if (T.picks[x.number]) T.picks[x.number] = x.picked.slice();
    });
    T.picks[p.number] = ids; p.picked = ids.slice(); T.file = '';
    T.turn += 1;        /* a look that is still on its way knows nothing of this */
    T.looking = true; render(); clearTimeout(T.timer); T.timer = setTimeout(look, 120);
  }
  /* ---------- what AP did not suggest can still be selected ---------- */
  function findInvoice(p) {
    var gap = cents(p.amount) - sum(p), name = AP.matcher(p.vendor.split(/\s+/)[0]);
    AP.picker.open($('sap-main'), { key: 'pay ' + p.number, label: 'Find an invoice by vendor, number or amount',
      from: function () { return AP.invoiceChoices(S.snap.invoices.filter(function (i) { return i.number && p.picked.indexOf(i.id) < 0; }), function (i) { return (cents(i.amount) === gap ? 0 : 1) + (name(i.vendor) ? 0 : 2) + (S.stage(i) === 'paid' ? 4 : 0); }); },
      pick: function (id) { var now = T.plan && T.plan.payments.filter(function (x) { return x.number === p.number; })[0]; if (now) { (T.seen[p.number] = T.seen[p.number] || {})[id] = true; setPicks(now, now.picked.concat([id])); T.file = id; show(); } } });
  }
  /* a suggestion of AP's becomes the person's, so it stays while they change something about it */
  function own(line) { var n = line.split('|')[0], p = T.plan && T.plan.payments.filter(function (x) { return x.number === n; })[0]; if (p && !p.touched) T.picks[n] = p.picked.slice(); }
  function asked(what) { return what.then(function (r) { if (AP.isError(r)) { AP.say(r.error.message); return null; } return r; }); }
  function selectPdf(r) {
    if (!r || !r.line || running) return; var line = r.line, like = AP.matcher(r.vendor.split(/\s+/)[0]);
    AP.picker.open($('sap-main'), { key: 'row ' + line, label: 'Find a PDF in Pending or Recorded',
      from: function () { return asked(AP.api.stamp_pdfs()).then(function (x) { return x && x.pdfs.map(function (f) { return { id: f.id, title: f.name, text: f.folder, words: f.name + ' ' + f.folder }; }).sort(function (a, b) { return like(b.title) - like(a.title); }); }); },
      pick: function (id) { own(line); T.pdfs[line] = id; T.current = r.id; T.file = ''; look().then(function () { var x = T.plan && T.plan.rows.filter(function (y) { return y.line === line; })[0]; if (x) { T.current = x.id; show(); } }); } });
  }
  function selectFolder(r) {
    if (!r || !r.vendor_key || running) return; var line = r.line, key = r.vendor_key, like = AP.matcher(r.vendor.split(/\s+/)[0]);
    AP.picker.open($('sap-main'), { key: 'row ' + line, label: 'Find a vendor folder in ' + r.company + ' Paid',
      from: function () { return asked(AP.api.stamp_folders(r.company)).then(function (x) { return x && x.folders.map(function (n) { return { id: n, title: n }; }).sort(function (a, b) { return like(b.title) - like(a.title); }); }); },
      pick: function (name) { own(line); T.into[key] = name; look(); } });
  }
  T.box.addEventListener('input', function () { T.failed = []; T.ending = false; T.file = ''; clearTimeout(T.timer); T.timer = setTimeout(look, 350); });
  T.clear.addEventListener('click', function () { empty(); render(); });
  T.rows.addEventListener('change', function (e) {
    var d = e.target.dataset, p;
    if (d.tick) { T.ticks[tick(rowOf(d.tick))] = e.target.checked; T.current = d.tick; T.file = ''; show(); AP.bar.draw(); }
    else if (d.paid) {
      p = payOf(e.target);
      setPicks(p, e.target.checked ? p.picked.concat([d.paid]) : p.picked.filter(function (id) { return id !== d.paid; }));
      T.file = d.paid; show();
    }
  });
  T.rows.addEventListener('click', function (e) {
    var b = e.target.closest('button'), p = payOf(e.target);
    if (b && b.dataset.spot) return pick(b.dataset.spot);
    if (b && b.hasAttribute('data-again')) return void look();
    if (b && b.hasAttribute('data-other')) return void turn(T.kind !== 'paid');
    if (b && b.hasAttribute('data-hint')) {
      T.plan.payments.forEach(function (x) { if (p.shares.indexOf(x.number) >= 0) { T.picks[x.number] = p.hint.slice(); x.picked = p.hint.slice(); } });
      return setPicks(p, p.hint.slice());
    }
    if (b && b.hasAttribute('data-more')) { T.seen[p.number].all = true; return render(); }
    if (b && b.hasAttribute('data-add')) return findInvoice(p);
    if (b && b.dataset.pdf) return selectPdf(rowOf(b.dataset.pdf));
    if (b && b.dataset.folder) return selectFolder(rowOf(b.dataset.folder));
    var tr = e.target.closest('tr[data-row]'); if (!tr || e.target.closest('.s4-checkbox')) return;
    var r = rowOf(tr.dataset.row); T.file = r && r.file_id ? '' : tr.dataset.choice || ''; if (r) T.current = r.id; show();
    narrow(r && r.file_id || T.file && S.inv[T.file] && S.inv[T.file].file_id);
  });
  function payOf(el) { var s = el.closest('[data-pay]'); return s && T.plan && T.plan.payments.filter(function (p) { return p.number === s.dataset.pay; })[0]; }
  function narrow(file) { var pane = $('sap-side').querySelector('.am-side-pdf'); if (file && !pane.getClientRects().length) AP.open('pdf', file); }     /* a narrow window has no room beside */

  $('sap-main').addEventListener('click', function (e) {
    var b = e.target.closest('[data-look], [data-way]'), i = b && S.inv[b.dataset.look || b.dataset.id]; if (!i) return;
    if (b.dataset.look) { T.file = i.id; show(); return narrow(i.file_id); }
    var kind = b.dataset.kind;
    if (b.disabled) return; b.disabled = true;
    if (b.dataset.way === 'update') return void AP.updateDate(i, FIELD[kind]).then(function (t) { b.disabled = false; told = {}; told[kind + i.id] = t; render(); });
    if (b.dataset.way === 'enter') return void AP.enterDate(i, FIELD[kind], AP.date(dateOf(i, kind))).then(function (t) { b.disabled = false; told = {}; told[kind + i.id] = t; render(); });
    var act = b.dataset.way === 'back' ? S.snap[kind][i.id][kind === 'paid' ? 'act' : 'stamp'] : '';
    (act ? S.undo(act) : S.notRecorded(i.id).then(function (a) { if (a) AP.say('Marked as not recorded: ' + i.vendor + ' ' + i.number, 'Undo', function () { S.undo(a); }); return a; })).then(function (ok) { if (!ok) b.disabled = false; });
  });
  $('sap-company').addEventListener('s4-change', function (e) { if (e.detail.value === T.company) return; T.company = e.detail.value || ''; T.picks = {}; T.seen = {}; T.file = ''; look(); });
  $('sap-side').addEventListener('click', function (e) {
    var b = e.target.closest('button'), r = rowOf(T.current); if (!b) return;
    if (b.dataset.spot) pick(b.dataset.spot);
    else if (b.dataset.pdf) selectPdf(rowOf(b.dataset.pdf));
    else if (b.dataset.folder) selectFolder(rowOf(b.dataset.folder));
    else if (b.id === 'sap-spot-stop') stopped();
    else if (b.id === 'sap-auto' && r) { delete places[r.key]; look(); }
  });
  $('sap-side').addEventListener('s4-change', function (e) {
    if (e.target.id !== 'sap-color') return;
    var white = e.detail.value === 'white', r = rowOf(T.current);
    if (picking) { pickWhite = white; picking.tool.white(white); $('sap-side').querySelector('.am-viewer-pages').focus({ preventScroll: true }); }
    else if (r && places[r.key] && places[r.key].white !== white) { places[r.key].white = white; look(); }
  });
  AP.on('view', function () { if (picking && AP.view() !== 'sap') stopped(); });
  document.addEventListener('click', function (e) { if (e.target.closest('#sap-run')) run(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Enter' && e.ctrlKey && !e.repeat && !picking && AP.view() === 'sap' && !document.querySelector('.s4-subpage:not([hidden])')) { e.preventDefault(); run(); } });
  AP.sapView = {
    /* the end of a round of recording: what was recorded, and the cursor in the box, once the screen has come in */
    finish: function () {
      var n = 0, t = setInterval(function () { if (AP.view() === 'sap') T.box.focus({ preventScroll: true }); if (++n > 8) clearInterval(t); }, 60);
      AP.go('sap');
    },
    left: function () { return S.snap ? Object.keys(S.snap.recorded).length + Object.keys(S.snap.paid).length : 0; }
  };
  AP.on('data', function () {
    if (T.box.value.trim()) T.stale = true;
    if (picking) later = true; else if (T.stale && !running && AP.view() === 'sap') look(); else if (!running) render();
  });
  AP.on('view', function (v) { if (v === 'sap' && T.stale && !running && !picking) look(); });
  AP.on('undone', function (act) { if (act.kind === 'stamp') T.failed = []; });
  AP.bar('sap', function () {
    var all = go(), n = all.length, out = T.kind === 'paid' && T.plan ? T.plan.payments.filter(function (p) { return !p.picked.length || p.state !== 'withheld' && excess(p) !== 0; }).length : 0, company = T.kind === 'paid' && T.box.value.trim() && !T.company;
    return { note: running ? 'Filing' : T.looking ? 'Checking PDFs' : company ? 'Select a company' : out ? AP.n(out, 'payment', 'payments') + ' to review' : '',
      actions: h`<button class="s4-button" type="button" id="sap-run" ${n && !running && !T.looking ? '' : 'disabled'}>${AP.icon('check')}${n ? words(n) : 'File Invoices'}${AP.kbd('Ctrl Enter')}</button>` };
  });
})();
