/* Today: what to change in the tracker, one invoice at a time. Update enters the value in the open tracker and settles the
   change (Ctrl+Enter). Or copy it and go to its cell (Enter), paste it, then say it is done (D) or wrong (X). Enter alone never
   changes or marks anything, so a double press is harmless. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, company = '', q, side, foot, last = null;
  var FIELDS = ['PR/PO', 'GR', 'GST', 'QST'], WRONG = 'today-wrong', TWICE = 400;

  function now(i, field) { var t = S.isTax(field) && i.tax && i.tax[field.toLowerCase()]; return S.isTax(field) ? t ? AP.plain(t) : '' : field === 'GR' ? i.gr : i.prpo; }
  /* a change marked done that the tracker does not show. The run may no longer list it; then the key says what it was */
  function lateChange(c) {
    if (S.change[c.key]) return Object.assign({}, S.change[c.key], { late: c.detail });
    var i = S.inv[c.invoice_id];
    return { key: c.key, invoice_id: c.invoice_id, field: S.field(c.key), to: S.said(c.key), now: i ? now(i, S.field(c.key)) : '', title: c.label, why: '', next: '', sure: true, checks: [], po_numbers: i ? i.po_numbers : [], gr_docs: [], late: c.detail };
  }
  function items() {
    var late = S.late('change').map(lateChange), seen = {}, lateKeys = late.map(function (c) { return c.key; }), out = late.slice();
    S.pending().forEach(function (c) { if (lateKeys.indexOf(c.key) < 0) out.push(c); });
    /* two values for the same cell are a choice between them: each is an item of its own, never done together */
    function place(c) { return [c.invoice_id, c.sure, c.field].join('|'); }
    /* GST and QST are an item of their own: they come from the PDF, not from SAP */
    function kind(c) { return c.invoice_id + '|' + c.sure + (S.isTax(c.field) ? '|tax' : ''); }
    var list = [], many = {}, choice = {};
    S.snap.changes.forEach(function (c) { if (many[place(c)]) choice[kind(c)] = true; many[place(c)] = true; });
    out.forEach(function (c) {
      var id = (c.late ? 'late:' + c.key : c.invoice_id + (c.sure ? '' : ':maybe') + (S.isTax(c.field) ? ':tax' : '') + (choice[kind(c)] ? ':' + c.key : ''));
      if (!S.inv[c.invoice_id]) return;
      if (!seen[id]) list.push(seen[id] = { id: id, inv: S.inv[c.invoice_id], changes: [], choice: !c.late && !!choice[kind(c)], tax: S.isTax(c.field), group: c.late ? 0 : c.sure ? 1 : 2 });
      seen[id].changes.push(c);
    });
    list.forEach(function (x) { x.changes.sort(function (a, b) { return FIELDS.indexOf(a.field) - FIELDS.indexOf(b.field); }); });
    return list;
  }
  function shown() { return items().filter(function (x) { return !company || x.inv.company === company; }); }
  function what(x) { return x.changes.length > 1 ? x.tax ? 'GST and QST ' + (x.changes.every(function (c) { return !c.now; }) ? 'Missing' : 'Differ') : 'PR/PO and GR' : x.choice ? x.changes[0].field + ' ' + x.changes[0].to : x.changes[0].title; }
  function sections() {
    var all = shown(), pr = function (x) { return x.changes[0].field === 'PR/PO'; };
    return [
      ['Tracker Not Updated', function (x) { return x.group === 0; }], ['PR/PO', function (x) { return x.group === 1 && pr(x); }],
      ['GR', function (x) { return x.group === 1 && !pr(x) && !x.tax; }], ['GST and QST', function (x) { return x.group === 1 && x.tax; }], ['Suggestions', function (x) { return x.group === 2; }]
    ].map(function (g) {
      return { title: g[0], items: all.filter(g[1]).map(function (x) { return { id: x.id, title: x.inv.vendor, text: what(x), amount: S.amount(x.inv), note: x.inv.number }; }) };
    });
  }
  function item() { return items().filter(function (x) { return x.id === q.current; })[0]; }
  function left() { return items().reduce(function (n, x) { return n + x.changes.length; }, 0); }

  /* ---------- the open item ---------- */
  /* the same invoice entered twice: above the list, and in place of the open change once pressed */
  function twins() {
    var d = S.twins(), n = d.length, one = d[0];
    AP.draw(AP.$('today-twins'), n ? h`<button class="am-alert" type="button" id="today-twins-open" aria-pressed="${q.off}"><span class="am-alert-mark">${AP.icon('warning')}</span><span class="am-grow"><b>${n === 1 ? 'Possible Duplicate' : n + ' Possible Duplicates'}</b><span>${n === 1 ? one.vendor + ' ' + one.number : 'The same invoice, entered twice'}</span></span>${AP.icon('chevron-right')}</button>` : h``);
  }
  function openTwins() {
    var d = S.twins();
    AP.draw(AP.$('today-work'), h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${d.length === 1 ? 'Possible Duplicate' : d.length + ' Possible Duplicates'}</h2><p class="am-muted">The same vendor and invoice number is in the tracker more than once.</p></div></header>${d.map(function (x) { return P.twins(x); })}`);
    if (last !== 'twins') AP.$('today-work').scrollTop = 0; last = 'twins';
    var i = S.inv[d[0].invoice_ids[d[0].invoice_ids.length - 1]]; side(P.copies(i), i.file_id);
  }
  function open(id) {
    twins();
    if (!items().length) { last = null; AP.draw(AP.$('today-work'), h``); return; }      /* finished() has the pane */
    var x = item(); if (!id && S.twins().length) return openTwins(); if (!id || !x) return;
    var i = x.inv, c = x.changes[0], both = x.changes[1], low = x.changes.some(function (y) { return y.po_numbers.some(function (n) { return S.po[n] && S.po[n].lane === 'low'; }); });
    if (last !== id) { line = 0; copied = {}; told = ''; }
    AP.drawWithNote(AP.$('today-work'), h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i)}</p></div>${P.pdfButton(i.file_id)}</header>
      <section class="s4-pane am-act" aria-label="The change">
        <div class="am-line"><p class="am-say am-grow">${why(x)}</p><span class="am-tags">${c.late ? AP.status('Tracker Not Updated', 'warning') : c.sure ? '' : AP.status('Suggestion, ' + c.confidence, 'info')}${low ? AP.status('PO Running Low', 'warning') : ''}</span></div>
        ${c.to ? P.changes(x.changes, i) : ''}
        <div class="am-buttons">${ours(c) ? h`<button class="s4-button" type="button" id="today-update"><span>Update ${P.cell(c, i)}</span>${AP.kbd('Ctrl Enter')}</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="today-copy" data-tooltip="Copy the value and select the cell"><span>Go to Cell</span>${AP.kbd('Enter')}</button>` : h`<button class="s4-button" type="button" id="today-copy"><span>${c.to ? 'Copy and ' : ''}Go to ${P.cell(c, i)}</span>${AP.kbd('Enter')}</button>`}${x.tax && !c.sure && c.no_tax_key ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="today-no-tax">No GST or QST for This Vendor</button>` : ''}<span class="am-grow"></span>
          <button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="today-bad">Dismiss${AP.kbd('X')}</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="today-done">${AP.icon('check')}Done${AP.kbd('D')}</button></div>
        <p class="am-muted am-told" id="today-told" role="status"></p>
        ${AP.wrongNote(WRONG, c.key, x.tax ? 'It comes back only if the PDF or the tracker row changes.' : 'Claude reads this before its next run and will not suggest it again.', both && x.changes.map(function (y) { return [y.key, y.field + ' ' + y.to]; }))}
      </section>
      ${x.tax ? c.checks.length ? h`<section class="s4-pane" aria-label="What the PDF shows"><h3 class="s4-pane-title">What the PDF Shows</h3>${P.checks(c, ['On the PDF', 'In the Tracker'])}</section>` : '' : c.checks.length ? h`<section class="s4-pane" aria-label="What SAP shows"><h3 class="s4-pane-title">What SAP Shows</h3>${P.match(i, c, both)}${P.checks(all(x))}</section>` : ''}
      ${c.po_numbers.map(function (n) { return P.po(n, i.id, x.changes.reduce(function (a, y) { return a.concat(y.gr_docs); }, []), c.sure); })}`, WRONG);
    paint();
    if (last !== id) { AP.$('today-work').scrollTop = 0; AP.$('today-work').closest('.am-detail').scrollTop = 0; }
    last = id;
    side(P.copies(i), i.file_id, c.printed && /^[\w ]+$/.test(c.printed) ? c.printed : '');
  }
  /* what was compared, for both changes of one invoice: each line once */
  function all(x) {
    var seen = {}, c = x.changes[0];
    return { printed: c.printed, checks: x.changes.reduce(function (a, y) { return a.concat(y.checks); }, []).filter(function (k) { var id = [k.label, k.invoice, k.sap].join('|'); if (seen[id]) return false; return (seen[id] = true); }) };
  }
  /* why, in the words of each change, once */
  function why(x) { return x.changes.map(function (c) { return c.late || c.why || c.title + '.'; }).filter(function (t, k, a) { return a.indexOf(t) === k; }).join(' '); }

  /* ---------- copy: which line is next, and what was just copied. Changed in place, never drawn again ---------- */
  var line = 0, copied = {}, told = '', going = false, copyAt = 0, copyClick = 0, other = null;
  function paint() {
    var x = item(), b = AP.$('today-copy'); if (!x || !b) return;
    if (!x.changes[line]) line = 0;
    var c = x.changes[line], u = AP.$('today-update');
    if (u) u.firstChild.textContent = 'Update ' + P.cell(c, x.inv); else b.firstChild.textContent = (c.to ? 'Copy and Go to ' : 'Go to ') + P.cell(c, x.inv);
    AP.$('today-work').querySelectorAll('[data-line]').forEach(function (el, k) { el.dataset.on = String(k === line); });
    var next = x.changes[x.changes.length - 1].next;
    AP.$('today-told').textContent = told || (next ? 'Next: ' + next : '');
  }
  function copy() {
    var x = item(), c = x && x.changes[line]; if (!c || going || Date.now() - copyAt < TWICE) return;
    var i = x.inv, id = q.current; going = true; copyAt = Date.now(); other = null;
    function say(text) { if (q.current === id) { told = text; paint(); } }
    /* a value clicked while Excel was still on its way is the one on the clipboard: its cell is the one to end on */
    function go(c) {
      return AP.api.go_to_cell(i.id, c.field).then(function (r) { if (!other || other.key === c.key) return [r, c]; var d = other; other = null; return go(d); });
    }
    (c.to ? AP.toClipboard(c.to) : Promise.resolve(true)).then(function (ok) {
      if (!ok) { say('Not copied. Try again.'); return; }
      return go(c).then(function (a) {
        var r = a[0], c = a[1]; copied[c.key] = true; copyAt = Date.now();
        /* a tax AP could not read has no value to copy: only its cell */
        var did = c.to ? 'Copied. ' : '';
        if (!AP.isError(r)) say(r.hidden ? did + (r.message || 'A filter hides that row in Excel.') : (c.to ? 'Copied, ' : '') + r.cell + ' is selected in Excel.' + (r.cleared ? ' AP cleared the filter.' : ''));
        else if (r.error.code === 'tracker_not_open') { say(did + 'The tracker is not open.'); AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker); }
        else say(did + r.error.message);
        var now = q.current === id && item(), next = now && !AP.isError(r) ? now.changes.findIndex(function (y) { return !copied[y.key]; }) : -1;
        if (next >= 0) { line = next; paint(); }
      });
    }).then(function () { going = false; }, function () { going = false; });
  }

  /* ---------- update: AP enters the value ---------- */
  /* AP enters only what is on its list now, with the value written the tracker's way */
  var busy = false;
  /* an invoice the tracker has twice is entered by hand: its rows share their keys */
  function ours(c) { return !!S.change[c.key] && !S.isTax(c.field) && !S.inv[c.key.split('|').slice(0, 2).join('|') + '|2']; }
  function update() {
    var x = item(), c = x && x.changes[line]; if (!c || !ours(c) || going || leaving || q.held() || Date.now() - settledAt < SLOW) return;
    var id = q.current, name = x.inv.vendor + ' ' + x.inv.number, cell = P.cell(c, x.inv);
    going = busy = true; told = 'Updating ' + cell + '…'; paint();
    S.updateCell(c.key).then(function (r) {
      going = busy = false; settledAt = Date.now();
      var here = q.current === id;
      if (AP.isError(r)) {
        if (here) { told = r.error.message; paint(); }
        if (r.error.code === 'tracker_not_open') AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker); else if (!here) AP.say(name + ': ' + r.error.message);
        return;
      }
      var says = r.already ? r.cell + ' already has this value: ' + name : 'Updated ' + r.cell + ': ' + name + (r.saves ? '' : '. Save the tracker to keep it.'), now = here && item();
      function save() {
        leaving = false; if (here) { q.acted = true; told = ''; q.mine = now && now.changes.length < 2 ? id : null; }
        r.take();
        AP.say(says, 'Undo', back = function () { back = null; S.undo(r.act); });
        if (undoNow) { undoNow = false; back(); }
      }
      if (now && now.changes.length < 2) { leaving = true; q.leave(save); } else save();
    }, function () { going = busy = false; if (q.current === id) { told = 'Not updated. Try again.'; paint(); } });
  }
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || !e.ctrlKey || e.shiftKey || e.altKey || e.repeat || !q.visible() || AP.typing(e)) return;
    e.preventDefault(); update();
  });

  /* ---------- done and wrong ---------- */
  var SLOW = 800, leaving = false, undoNow = false, settledAt = 0, wanted = '', wantedAt = 0, back = null;
  function settle(status, note, some) {
    var x = item(); if (!x || leaving || busy || q.held() || Date.now() - settledAt < TWICE) return;
    var list = x.changes.filter(function (c) { return !some || some.indexOf(c.key) >= 0; }); if (!list.length) return;
    var name = x.inv.vendor + ' ' + x.inv.number;
    q.acted = true; leaving = true; settledAt = Date.now(); told = '';
    var over; S.queue(new Promise(function (done) { over = done; }));      /* Undo from the menu waits for this one too */
    function save() {
      leaving = false; q.acted = true; q.mine = list.length === x.changes.length ? q.current : null;         /* a refresh in between may have drawn the list */
      var saved = list.map(function (c) { return S.mark(c.key, status, note); });
      /* Undo is offered at once and waits for the marks: saving can take a while on a slow folder */
      AP.say((status === 'done' ? 'Done: ' : 'Dismissed: ') + name, 'Undo', back = function () {
        back = null;
        Promise.all(saved).then(function (acts) {
          acts.filter(function (a) { return typeof a === 'string'; }).forEach(function (a) { S.undo(a); });
        });
      });
      Promise.all(saved).then(over, over);
      if (undoNow) { undoNow = false; back(); }
    }
    if (list.length < x.changes.length) save(); else q.leave(save);
  }
  /* what was taken back opens again; not when it is done from the foot of the list, where several can go back in a row */
  function want(key) { wanted = key; wantedAt = Date.now(); }
  /* U: the last thing done here, also while it is still being saved */
  function undo() { if (leaving) undoNow = true; else if (back) back(); else S.undo(); }
  AP.on('view', function () { back = null; });
  AP.on('undone', function (act) { back = null; if (S.markOf(act) && !AP.foot.busy) want(S.markOf(act)); });
  function reopen() {
    if (!wanted) return;
    if (Date.now() - wantedAt > 8000) { wanted = ''; return; }
    var x = items().filter(function (y) { return y.changes.some(function (c) { return c.key === wanted; }); })[0]; if (!x) return;
    wanted = '';
    if (company && x.inv.company !== company) { company = ''; top(); q.render(); }
    var a = document.activeElement; q.select(x.id, q.visible() && (a === document.body || !!a.closest('#today-split, .s4-snackbar, .s4-snackbar-host, #undo')));
  }
  AP.today = {
    /* what Export to Excel writes: every change with its mark, for the company picked */
    ids: function () { return company ? S.snap.changes.filter(function (c) { return S.inv[c.invoice_id].company === company; }).map(function (c) { return c.key; }) : null; },
    copy: copy, update: update, canUpdate: function () { var x = item(); return !!x && !!x.changes[line] && ours(x.changes[line]); }, any: function () { return S.phase === 'ready' && !!item(); }, left: left,
    open: function (invoiceId, tax) { AP.go('today'); company = ''; render(); items().some(function (x) { return x.inv.id === invoiceId && (!tax || x.tax) && q.select(x.id); }); }
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    var own = b.closest('#today-work [data-line]');
    if (own) { line = +own.dataset.line; if (going) other = item().changes[line]; told = 'Copied.'; paint(); }
    if (b.id === 'today-twins-open') { q.clear(); var again = AP.$('today-twins-open'); if (again) again.focus({ preventScroll: true }); }
    else if (b.id === 'today-update') update();
    else if (b.id === 'today-copy') { copyClick = Date.now(); copy(); }
    else if (b.id === 'today-done') { if (Date.now() - copyClick > TWICE) settle('done'); }
    else if (b.id === 'today-bad') AP.askWrong(WRONG);
    else if (b.id === 'today-no-tax') { var x = item(); if (x && !leaving && !q.held()) { q.acted = true; S.noTax(x.changes[0].no_tax_key, x.inv.vendor); } }
  });
  document.addEventListener('submit', function (e) {
    var f = e.target.closest('#' + WRONG + ' form'); if (!f) return;
    e.preventDefault();
    var set = f.querySelector('[data-wrong-parts]'), some = set && Array.prototype.map.call(set.querySelectorAll('[aria-pressed="true"]'), function (b) { return b.value; });
    if (some && !some.length) return AP.say('Select what to dismiss first.');
    settle('wrong', AP.draft.take(f.dataset.wrong), some);
  });

  /* ---------- above the list: how much is left, and what changed since yesterday ---------- */
  var NEWS = { new_invoice: 'inbox', sap: 'refresh', tracker: 'table', ready: 'tick', gone: 'archive', flag: 'warning' };
  function newsList() {
    return h`<ul class="am-news">${S.snap.news.map(function (n) { return h`<li>${AP.icon(NEWS[n.kind])}<span>${n.text}${n.invoice_id && S.inv[n.invoice_id] ? h` ${AP.link('invoice', n.invoice_id, 'Open')}` : ''}</span></li>`; })}</ul>`;
  }
  /* a small panel from the button in the bar */
  function news(on) { var p = AP.$('today-news'), b = AP.$('today-news-open'); if (on) AP.draw(p, newsList()); p.hidden = !on; if (b) b.setAttribute('aria-expanded', String(on)); }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('#today-news-open');
    if (b) news(AP.$('today-news').hidden); else if (!AP.$('today-news').hidden && (!e.target.closest('#today-news') || e.target.closest('button'))) news(false);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !AP.$('today-news').hidden) { news(false); var b = AP.$('today-news-open'); if (b) b.focus({ preventScroll: true }); } });
  AP.on('view', function () { news(false); });
  AP.bar('today', function () {
    var n = left(), done = S.doneToday(FIELDS), k = S.snap.news.length, t = S.taxes;
    return { note: t && t.of ? 'Reading PDFs for GST and QST, ' + t.read + ' of ' + t.of : n ? AP.n(n, 'change') + ' to make' + (done ? ', ' + done + ' done today' : '') : done ? AP.n(done, 'change') + ' done today' : '',
      actions: h`${k ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="today-news-open" aria-expanded="false" aria-controls="today-news">${k} Changed Since Yesterday</button>` : ''}${AP.exportButton}` };
  });
  function top() {
    var el = AP.$('today-top'), cos = items().map(function (x) { return x.inv.company; }).filter(function (c, k, a) { return a.indexOf(c) === k; }).sort();
    if (company && cos.indexOf(company) < 0) company = '';
    if (!el.firstChild) el.innerHTML = '<div id="today-twins"></div><div id="today-companies"></div>';
    AP.draw(AP.$('today-companies'), cos.length > 1 && (items().length > 8 || company) ? h`<div class="s4-chip-set" data-select="single" data-clearable aria-label="Company">${cos.map(function (c) { return h`<button class="s4-chip" data-type="filter" type="button" value="${c}" aria-pressed="${c === company}">${c}</button>`; })}</div>` : h``);
  }
  document.addEventListener('s4-change', function (e) {
    var c = e.target.closest('#today-companies .s4-chip'); if (!c) return;
    company = AP.$('today-companies').querySelector('[aria-pressed="true"]') ? AP.$('today-companies').querySelector('[aria-pressed="true"]').value : '';
    AP.$('today-companies')._apHtml = null; q.render(); AP.bar.draw();
  });

  /* ---------- nothing left: a plain page that says so, what is worth doing next, and what changed since yesterday ---------- */
  var peek = false;          /* the double entries, opened from here */
  function next() {
    var ask = {}; S.snap.shared.forEach(function (s) { S.owing(s).forEach(function (p) { ask[p.person] = 1; }); });
    return [
      ['twins', S.twins().length, 'Duplicate', 'Duplicates', 'To check in SAP'],
      ['orders', S.snap.pos.filter(function (p) { return p.lane === 'short' && P.asks(p); }).length, 'PO Short', 'POs Short', 'Need another PO'],
      ['shared', Object.keys(ask).length, 'Outstanding GR', 'Outstanding GRs', 'On shared invoices'],
      ['files', AP.filesView.list().length, 'File Issue', 'File Issues', 'Name or folder'],
      ['ready', S.snap.invoices.filter(function (i) { return i.stage === 'ready'; }).length, 'Invoice Ready', 'Invoices Ready', 'To record in SAP']
    ].filter(function (x) { return x[1]; });
  }
  function finished() {
    var el = AP.$('today-finished'), none = !items().length, past = foot();
    AP.$('today-split').toggleAttribute('data-alone', none && !past); AP.$('today-work').closest('.am-duo').hidden = none; el.hidden = !none; if (!none) { peek = false; return; }
    /* what had the focus is gone, so the first thing here takes it */
    var lost = q.took || !!(el.contains(document.activeElement) && document.activeElement.closest('[data-not-twins]')); q.took = false;
    if (lost) setTimeout(function () {
      var to = document.activeElement === document.body && el.querySelector('[data-not-twins], [data-next], h2'); if (!to) return;
      if (to.tagName === 'H2') { to.tabIndex = -1; to.dataset.focusHere = ''; }
      to.focus({ preventScroll: true });
    }, 0);
    if (peek && !S.twins().length) peek = false;
    if (peek) return void AP.draw(el, h`<div class="am-main am-peek"><header class="am-head"><button class="s4-icon-button" type="button" id="today-peek-back" aria-label="Back to Today" data-tooltip="Back to Today">${AP.icon('back')}</button><div class="am-grow"><h2 class="s4-headline-small">${AP.n(S.twins().length, 'Possible Duplicate')}</h2><p class="am-muted">The same vendor and invoice number is in the tracker more than once.</p></div></header>${S.twins().map(function (x) { return P.twins(x); })}</div>`);
    var done = S.doneToday(FIELDS), r = S.snap.run, held = r.held_suggestions, go = next();
    AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">${done ? 'All Changes Completed' : 'No Open Changes'}</h2>
      <p>${done ? AP.n(done, 'change') + ' made today. ' : ''}${held ? AP.n(held, 'suggestion') + (held === 1 ? ' waits' : ' wait') + ' for Claude’s next run.' : S.snap.changes.length ? done ? 'The next refresh checks them against the tracker.' : 'The remaining suggestions were marked wrong.' : 'The tracker matches ' + (r.exports_fresh || !r.exports_date ? 'SAP' : 'the SAP exports from ' + AP.monthDay(r.exports_date)) + '.'}</p></div>
      ${go.length ? h`<section class="am-onward" aria-labelledby="today-next"><h3 class="s4-group-title" id="today-next">Next Steps</h3><div class="am-onward-row">${go.map(function (x) { return h`<button class="am-go" type="button" data-next="${x[0]}"><b>${x[1]}</b><span>${x[1] === 1 ? x[2] : x[3]}</span><span class="am-muted">${x[4]}</span>${AP.icon('chevron-right')}</button>`; })}</div></section>` : ''}</div>`);
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-next], #today-peek-back'); if (!b) return;
    if (b.dataset.next === 'twins' || b.id) { peek = !b.id; finished(); var to = AP.$('today-finished').querySelector(peek ? '#today-peek-back' : '[data-next="twins"]'); if (to) to.focus({ preventScroll: true }); AP.$('today-finished').scrollTop = 0; }
    else if (b.dataset.next === 'ready') AP.search.show('ready'); else AP.go(b.dataset.next);
  });
  function render() { top(); if (q.off && !S.twins().length) q.off = false; q.render(); finished(); reopen(); }

  side = P.side(AP.$('today-side')); foot = AP.foot(AP.$('today-foot'), ['PR/PO', 'GR', 'GST', 'QST', 'TAX', 'DUP', 'GRREQ']);
  q = AP.queue({ above: function () { var b = AP.$('today-twins-open'); if (b) b.click(); }, list: 'today-list', sections: sections, open: open, keys: {
    Enter: copy, d: function () { settle('done'); }, x: function () { if (item()) AP.askWrong(WRONG); }, w: function () { if (item()) AP.askWrong(WRONG); }, u: undo
  } });
  AP.on('data', render);
})();
