/* Today: what to change in the tracker, one invoice at a time. The one act: copy the new value and go to its cell; then
   say it is done. An invoice with both a PR/PO and a GR change is one item, worked left to right. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, step = AP.twoStep(), company = '', q, side, last = null;
  var FIELDS = ['PR/PO', 'GR'], WRONG = 'today-wrong';

  /* a change marked done that the tracker does not show. The run may no longer list it; then the key says what it was */
  function lateChange(c) {
    if (S.change[c.key]) return Object.assign({}, S.change[c.key], { late: c.detail });
    var k = c.key.split('|'), i = S.inv[c.invoice_id];
    return { key: c.key, invoice_id: c.invoice_id, field: S.field(c.key), to: k[k.length - 1] === 'YES' ? 'Yes' : k[k.length - 1], now: i ? (S.field(c.key) === 'GR' ? i.gr : i.prpo) : '', title: c.label, why: '', next: '', sure: true, checks: [], po_numbers: i ? i.po_numbers : [], gr_docs: [], late: c.detail };
  }
  function items() {
    var late = S.late('change').map(lateChange), seen = {}, lateKeys = late.map(function (c) { return c.key; }), out = late.slice();
    S.pending().forEach(function (c) { if (lateKeys.indexOf(c.key) < 0) out.push(c); });
    var list = [];
    out.forEach(function (c) {
      var id = (c.late ? 'late:' + c.key : c.invoice_id + (c.sure ? '' : ':maybe'));
      if (!S.inv[c.invoice_id]) return;
      if (!seen[id]) list.push(seen[id] = { id: id, inv: S.inv[c.invoice_id], changes: [], group: c.late ? 0 : c.sure ? 1 : 2 });
      seen[id].changes.push(c);
    });
    list.forEach(function (x) { x.changes.sort(function (a, b) { return FIELDS.indexOf(a.field) - FIELDS.indexOf(b.field); }); });
    return list;
  }
  function shown() { return items().filter(function (x) { return !company || x.inv.company === company; }); }
  function sections() {
    var all = shown();
    return ['Not in the Tracker Yet', 'Update the Tracker', 'Suggestions to Check'].map(function (t, n) {
      return { title: t, items: all.filter(function (x) { return x.group === n; }).map(function (x) {
        return { id: x.id, title: x.inv.vendor, text: x.changes.length > 1 ? x.changes.length + ' changes: PR/PO and GR' : x.changes[0].title, amount: S.amount(x.inv), note: x.inv.number };
      }) };
    });
  }
  function item() { return items().filter(function (x) { return x.id === q.current; })[0]; }
  function active() { var x = item(); return x && x.changes[0]; }
  function left() { return items().reduce(function (n, x) { return n + x.changes.length; }, 0); }

  /* ---------- the open item ---------- */
  function button(id, label, key, filled) {
    return h`<button class="s4-button" type="button" id="${id}" data-tooltip="${label} (${key})"${filled ? '' : h` data-variant="tonal" data-color="neutral"`}>${label}${AP.kbd(key)}</button>`;
  }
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
    var x = item(); if (!id && S.twins().length) return openTwins(); if (!id || !x) return;
    var i = x.inv, c = x.changes[0], both = x.changes[1], cell = (c.column || (c.field === 'GR' ? 'O' : 'N')) + i.row, done = step.is(c.key);
    AP.drawWithNote(AP.$('today-work'), h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i)}</p></div>${P.pdfButton(i.file_id)}</header>
      <section class="s4-pane am-act" aria-label="The change">
        <div class="am-line"><div class="am-grow"><h3 class="s4-title-large">${c.title}</h3>${c.late ? h`<p>${c.late}</p>` : c.why || c.next ? h`<p class="am-muted">${c.why} ${both ? '' : c.next}</p>` : ''}</div>${c.late ? AP.status('Not in the Tracker Yet', 'warning') : c.sure ? '' : AP.status('Suggestion, ' + c.confidence, 'info')}</div>
        ${P.change(x.changes, c)}
        <div class="s4-row am-buttons">
          ${done ? h`${button('today-done', 'Done', 'D', true)}${button('today-copy', 'Copy Again', 'Enter')}` : h`${button('today-copy', 'Copy and Go to ' + cell, 'Enter', true)}${button('today-done', 'Done', 'D')}`}
          ${button('today-bad', 'Wrong', 'W')}</div>
        ${AP.wrongNote(WRONG, c.key, 'Claude reads this before its next run and will not suggest it again.')}
      </section>
      ${c.checks.length ? h`<section class="s4-pane" aria-label="Does it match?">${P.match(i, c, both)}${P.checks(c)}</section>` : ''}
      ${c.po_numbers.map(function (n) { return P.po(n, i.id, c.gr_docs); })}`, WRONG);
    if (last !== id) { AP.$('today-work').scrollTop = 0; AP.$('today-work').closest('.am-detail').scrollTop = 0; }
    last = id;
    side(P.copies(i), i.file_id, c.printed && /^[\w ]+$/.test(c.printed) ? c.printed : '');
  }

  /* ---------- acts ---------- */
  function copy() {
    var c = active(); if (!c) return;
    var i = S.inv[c.invoice_id];
    S4.copy.write(c.to, {}).then(function () {
      return AP.api.go_to_cell(i.id, c.field);
    }).then(function (r) {
      step.copied(c.key);
      if (active() && active().key === c.key) open(q.current);
      if (!AP.isError(r)) return AP.say(r.hidden ? c.to + ' copied. ' + (r.message || 'A filter hides that row in Excel.') : c.to + ' copied. Paste it in ' + r.cell + '.');
      if (r.error.code === 'tracker_not_open') return AP.say(c.to + ' copied. The tracker is not open.', 'Open Tracker', AP.openTracker);
      AP.say(c.to + ' copied. ' + r.error.message);
    });
  }
  function settle(status, note) {
    var x = item(), c = x && x.changes[0]; if (!c) return;
    var before = S.marks[c.key], name = x.inv.vendor + ' ' + x.inv.number, id = q.current;
    function save() {
      S.mark(c.key, status, note).then(function (ok) {
        if (!ok) return;
        step.clear(c.key); lastAct = undo;
        AP.say(name + (status === 'done' ? ': done' : ': marked wrong'), 'Undo', undo);
      });
    }
    function undo() { lastAct = null; S.unmark(c.key, before).then(function () { q.select(id); }); }
    if (x.changes.length > 1) save(); else q.leave(save);
  }
  var lastAct = null;
  function doneIt() { if (step.ready()) settle('done'); }
  AP.today = {
    copy: copy, done: doneIt, wrong: function () { if (active()) AP.askWrong(WRONG); },
    undo: function () { if (lastAct) { S4.snackbar.dismiss && S4.snackbar.dismiss(); lastAct(); } else AP.say('There is nothing to undo.'); },
    any: function () { return S.phase === 'ready' && !!active(); }, canUndo: function () { return !!lastAct; }, left: left,
    open: function (invoiceId) { AP.go('today'); company = ''; render(); items().some(function (x) { return x.inv.id === invoiceId && q.select(x.id); }); }
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.closest('#today-work .am-change[data-on="true"]')) { var now = active(); if (now && !step.is(now.key)) { step.copied(now.key); setTimeout(function () { open(q.current); }, 1200); } }
    if (b.id === 'today-twins-open') { q.clear(); var again = AP.$('today-twins-open'); if (again) again.focus({ preventScroll: true }); }
    else if (b.id === 'today-copy') copy(); else if (b.id === 'today-done') settle('done'); else if (b.id === 'today-bad') AP.askWrong(WRONG);
  });
  document.addEventListener('submit', function (e) {
    var f = e.target.closest('#' + WRONG + ' form'); if (!f) return;
    e.preventDefault(); settle('wrong', AP.draft.take(f.dataset.wrong));
  });

  /* ---------- above the list: how much is left, and what changed since yesterday ---------- */
  var NEWS = { new_invoice: 'inbox', sap: 'refresh', tracker: 'table', ready: 'tick', gone: 'archive', flag: 'warning' };
  function newsList() {
    return h`<ul class="am-news">${S.snap.news.map(function (n) { return h`<li>${AP.icon(NEWS[n.kind])}<span>${n.text}${n.invoice_id && S.inv[n.invoice_id] ? h` ${AP.link('invoice', n.invoice_id, 'Open')}` : ''}</span></li>`; })}</ul>`;
  }
  function top() {
    var n = left(), done = S.doneToday(FIELDS), held = S.snap.run.held_suggestions, el = AP.$('today-top');
    var cos = items().map(function (x) { return x.inv.company; }).filter(function (c, k, a) { return a.indexOf(c) === k; }).sort();
    if (company && cos.indexOf(company) < 0) company = '';
    if (!el.firstChild) {
      el.innerHTML = '<div id="today-twins"></div><div class="am-tally"><b id="today-left"></b><span id="today-of"></span></div><div class="s4-progress" id="today-bar" data-value="0" aria-label="Done today"></div><div id="today-news"></div><div id="today-companies"></div>';
      AP.$('today-left').textContent = n;
    }
    var num = AP.$('today-left'); if (num.textContent !== String(n)) S4.transition.roll(num, String(n));
    AP.$('today-of').textContent = (n === 1 ? 'Change' : 'Changes') + ' to Make' + (done ? ', ' + done + ' Done' : '');
    AP.$('today-bar').dataset.value = n + done ? done / (n + done) : 1;
    AP.draw(AP.$('today-news'), S.snap.news.length ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand="news">${AP.n(S.snap.news.length, 'Thing')} Changed Since Yesterday</button><div class="s4-expand" id="news" hidden><div class="s4-expand-body">${newsList()}</div></div>` : h``);
    AP.draw(AP.$('today-companies'), cos.length > 1 && (items().length > 8 || company) ? h`<div class="s4-chip-set" data-select="single" data-clearable aria-label="Company">${cos.map(function (c) { return h`<button class="s4-chip" data-type="filter" type="button" value="${c}" aria-pressed="${c === company}">${c}</button>`; })}</div>` : h``);
    AP.$('today-list').dataset.held = held;
  }
  document.addEventListener('s4-change', function (e) {
    var c = e.target.closest('#today-companies .s4-chip'); if (!c) return;
    company = AP.$('today-companies').querySelector('[aria-pressed="true"]') ? AP.$('today-companies').querySelector('[aria-pressed="true"]').value : '';
    AP.$('today-companies')._apHtml = null; q.render();
  });

  /* ---------- nothing left: a small reward, and where the work goes on ---------- */
  function finished() {
    var el = AP.$('today-finished'), none = !items().length && !S.twins().length; AP.$('today-split').hidden = none; el.hidden = !none; if (!none) { el._was = false; return; }
    var done = S.doneToday(FIELDS), r = S.snap.invoices.filter(function (i) { return i.stage === 'ready'; }).length, f = S.files().length, g = S.snap.shared.filter(function (s) { return S.owing(s).length; }).length;
    var next = [['invoices', 'bills', AP.n(r, 'Invoice') + ' Ready to Record', r], ['files', 'folder', AP.n(f, 'File') + ' to Fix', f], ['shared', 'people', AP.n(g, 'Shared Invoice') + ' Need a GR', g]].filter(function (x) { return x[3]; });
    AP.draw(el, h`<div class="am-finish"><span class="s4-done-mark" data-size="l"></span><h2 class="s4-headline-medium">${done ? 'All Caught Up' : 'Nothing to Change'}</h2>
      <p class="am-muted">${done ? 'You made ' + AP.n(done, 'change') + ' today. The tracker matches SAP.' : 'The tracker already matches the newest SAP exports.'}${S.snap.run.held_suggestions ? ' ' + AP.n(S.snap.run.held_suggestions, 'suggestion') + ' needs another look by Claude.'.replace('needs', S.snap.run.held_suggestions === 1 ? 'needs' : 'need') : ''}</p>
      ${next.length ? h`<ul class="s4-list am-onward" data-style="segmented">${next.map(function (x) { return h`<li><button class="s4-list-item" type="button" data-go="${x[0]}">${AP.icon(x[1])}<span class="s4-list-content"><span class="s4-list-headline">${x[2]}</span></span>${AP.icon('chevron-right')}</button></li>`; })}</ul>` : ''}
      ${S.snap.news.length ? h`<h3 class="s4-group-title">Since Yesterday</h3>${newsList()}` : ''}</div>`);
    if (!el._was) { el._was = true; S4.reward.done(el.querySelector('.s4-done-mark')); }
  }
  function render() { top(); if (q.off && !S.twins().length) q.off = false; q.render(); finished(); }

  side = P.side(AP.$('today-side'));
  q = AP.queue({ above: function () { var b = AP.$('today-twins-open'); if (b) b.click(); }, list: 'today-list', sections: sections, open: open, none: function () { return AP.empty('tick', 'Nothing to Change', company ? 'No changes for this company.' : 'The tracker matches the newest SAP exports.'); }, keys: {
    Enter: function () { var c = active(); if (!c) return; if (step.is(c.key)) doneIt(); else copy(); }, d: function () { settle('done'); }, w: function () { if (active()) AP.askWrong(WRONG); }, u: function () { AP.today.undo(); }
  } });
  AP.on('data', render);
})();
