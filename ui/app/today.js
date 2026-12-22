/* Today: what to change in the tracker, one invoice at a time. The one act: copy the new value and go to its cell; then
   say it is done. An invoice with both a PR/PO and a GR change is one item, worked left to right. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, step = AP.twoStep(), company = '', q, side, last = null;
  var FIELDS = ['PR/PO', 'GR'], WRONG = 'today-wrong';

  /* a change marked done that the tracker does not show. The run may no longer list it; then the key says what it was */
  function lateChange(c) {
    if (S.change[c.key]) return Object.assign({}, S.change[c.key], { late: c.detail });
    var i = S.inv[c.invoice_id];
    return { key: c.key, invoice_id: c.invoice_id, field: S.field(c.key), to: S.said(c.key), now: i ? (S.field(c.key) === 'GR' ? i.gr : i.prpo) : '', title: c.label, why: '', next: '', sure: true, checks: [], po_numbers: i ? i.po_numbers : [], gr_docs: [], late: c.detail };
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
    if (!items().length) { last = null; AP.draw(AP.$('today-work'), h``); return; }      /* finished() has the screen */
    var x = item(); if (!id && S.twins().length) return openTwins(); if (!id || !x) return;
    var i = x.inv, c = x.changes[0], both = x.changes[1], cell = (c.column || (c.field === 'GR' ? 'O' : 'N')) + i.row, done = step.is(c.key), low = x.changes.some(function (y) { return y.po_numbers.some(function (n) { return S.po[n] && S.po[n].lane === 'low'; }); });
    AP.drawWithNote(AP.$('today-work'), h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i)}</p></div>${P.pdfButton(i.file_id)}</header>
      <section class="s4-pane am-act" aria-label="The change">
        <div class="am-line"><div class="am-grow"><h3 class="s4-title-large">${c.title}</h3>${c.late ? h`<p>${c.late}</p>` : c.why || c.next ? h`<p class="am-muted">${c.why} ${both ? '' : c.next}</p>` : ''}</div><span class="am-tags">${c.late ? AP.status('Not in the Tracker Yet', 'warning') : c.sure ? '' : AP.status('Suggestion, ' + c.confidence, 'info')}${low ? AP.status('PO Running Low', 'warning') : ''}</span></div>
        ${P.change(x.changes, c)}
        <div class="s4-row am-buttons">
          ${done ? h`${button('today-done', 'Done', 'D', true)}${button('today-copy', 'Copy Again', 'Enter')}` : h`${button('today-copy', 'Copy and Go to ' + cell, 'Enter', true)}${button('today-done', 'Done', 'D')}`}
          ${button('today-bad', 'Wrong', 'W')}</div>
        ${AP.wrongNote(WRONG, c.key, 'Claude reads this before its next run and will not suggest it again.')}
      </section>
      ${c.checks.length ? h`<section class="s4-pane" aria-label="Does it match?">${P.match(i, c, both)}${P.checks(c)}</section>` : ''}
      ${c.po_numbers.map(function (n) { return P.po(n, i.id, c.gr_docs, c.sure); })}`, WRONG);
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
      if (active() && active().key === c.key) { q.acted = true; q.show(q.current); }
      if (!AP.isError(r)) return AP.say(r.hidden ? c.to + ' copied. ' + (r.message || 'A filter hides that row in Excel.') : c.to + ' copied. Paste it in ' + r.cell + '.');
      if (r.error.code === 'tracker_not_open') return AP.say(c.to + ' copied. The tracker is not open.', 'Open Tracker', AP.openTracker);
      AP.say(c.to + ' copied. ' + r.error.message);
    });
  }
  function settle(status, note) {
    var x = item(), c = x && x.changes[0]; if (!c) return;
    var before = S.marks[c.key], name = x.inv.vendor + ' ' + x.inv.number, id = q.current;
    q.acted = true;
    /* U works from the moment of the mark: saving can take a while on a slow folder, and the undo waits for it */
    var go, taken = false, saved = new Promise(function (ok) { go = ok; });
    function save() {
      S.mark(c.key, status, note).then(function (ok) {
        go(ok);
        if (!ok) { if (lastAct === undo) lastAct = null; return; }
        step.clear(c.key);
        if (!taken) AP.say(name + (status === 'done' ? ': done' : ': marked wrong'), 'Undo', undo);
      });
    }
    function undo() {
      if (taken) return;
      taken = true; if (lastAct === undo) lastAct = null;
      saved.then(function (ok) { return ok && S.unmark(c.key, before); }).then(function () { q.select(id, true); });
    }
    lastAct = undo;
    if (x.changes.length > 1) save(); else q.leave(save);
  }
  var lastAct = null;
  function doneIt() { if (step.ready()) settle('done'); }
  AP.today = {
    /* what Export to Excel writes: every change with its mark, for the company picked */
    ids: function () { return company ? S.snap.changes.filter(function (c) { return S.inv[c.invoice_id].company === company; }).map(function (c) { return c.key; }) : null; },
    copy: copy, done: doneIt, wrong: function () { if (active()) AP.askWrong(WRONG); },
    undo: function () { if (lastAct) { AP.unsay(); lastAct(); } else AP.say('There is nothing to undo.'); },
    any: function () { return S.phase === 'ready' && !!active(); }, canUndo: function () { return !!lastAct; }, left: left,
    open: function (invoiceId) { AP.go('today'); company = ''; render(); items().some(function (x) { return x.inv.id === invoiceId && q.select(x.id); }); }
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.closest('#today-work .am-change[data-on="true"]')) { var now = active(); if (now && !step.is(now.key)) { step.copied(now.key); setTimeout(function () { q.acted = true; q.show(q.current); }, 1200); } }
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
  /* everything marked wrong, newest first, with a way back: Undo is only on screen for a moment */
  function wrongs() { return Object.keys(S.marks).filter(function (k) { return S.marks[k].status === 'wrong'; }).sort(function (a, b) { return S.marks[a].at < S.marks[b].at ? 1 : -1; }); }
  function wrongList() {
    return h`<ul class="am-wrongs">${wrongs().map(function (k) {
      var p = k.split('|'), i = S.inv[p[0] + '|' + p[1]], m = S.marks[k], f = S.field(k), said = f === 'GR' || f === 'PR/PO' ? f + ' ' + S.said(k) : f === 'FILE' ? 'File' : f === 'DUP' ? 'Not a duplicate' : 'GR request';
      return h`<li><div class="am-grow"><b>${i ? i.vendor : p[0]}</b><span>${i ? i.number + ', ' : ''}${said}</span>${m.note ? h`<q>${m.note}</q>` : ''}<small>${+m.at.slice(0, 4) > 2000 ? AP.when(AP.local(m.at).slice(0, 10), S.today) : 'Marked before AP'}</small></div><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-put-back="${k}">Put Back</button></li>`;
    })}</ul>`;
  }
  function backs() { return Array.prototype.filter.call(document.querySelectorAll('[data-put-back]'), function (x) { return x.getClientRects().length; }); }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-put-back]'); if (!b) return;
    var at = backs().indexOf(b);
    S.unmark(b.dataset.putBack).then(function (ok) { if (!ok) return; AP.say('Put back. If it still applies, it shows now or after Claude’s next run.'); S.recheck(); });
    /* the list was drawn again: on to the next one, so several can go back in a row */
    var left = backs(), to = left[Math.min(at, left.length - 1)] || q.el(); if (to) to.focus({ preventScroll: true });
  });
  function top() {
    var n = left(), done = S.doneToday(FIELDS), held = S.snap.run.held_suggestions, el = AP.$('today-top');
    var cos = items().map(function (x) { return x.inv.company; }).filter(function (c, k, a) { return a.indexOf(c) === k; }).sort();
    if (company && cos.indexOf(company) < 0) company = '';
    if (!el.firstChild) {
      el.innerHTML = '<div id="today-twins"></div><div class="am-tally"><b id="today-left"></b><span id="today-of"></span></div><div class="s4-progress" id="today-bar" data-value="0" aria-label="Done today"></div><div id="today-news"></div><div id="today-wrongs"></div><div id="today-companies"></div>';
      AP.$('today-left').textContent = n;
    }
    var num = AP.$('today-left'); if (num.textContent !== String(n)) S4.transition.roll(num, String(n));
    AP.$('today-of').textContent = (n === 1 ? 'Change' : 'Changes') + ' to Make' + (done ? ', ' + done + ' Done' : '');
    AP.$('today-bar').dataset.value = n + done ? done / (n + done) : 1;
    AP.draw(AP.$('today-news'), S.snap.news.length ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand="news">${AP.n(S.snap.news.length, 'Thing')} Changed Since Yesterday</button><div class="s4-expand" id="news" hidden><div class="s4-expand-body">${newsList()}</div></div>` : h``);
    var bad = wrongs().length, box = AP.$('today-wrongs');       /* the parts are drawn one by one: an open list stays open */
    if (!box.firstChild) box.innerHTML = '<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-expand="wrongs"></button><div class="s4-expand" id="wrongs" hidden><div class="s4-expand-body" id="wrongs-list"></div></div>';
    box.hidden = !bad; box.firstChild.textContent = bad + ' Marked Wrong'; 
    var had = document.activeElement, at = had && had.closest('#wrongs-list') ? backs().indexOf(had) : -1;
    if (AP.draw(AP.$('wrongs-list'), bad ? wrongList() : h``) && at >= 0) { var rest = backs(), to = rest[Math.min(at, rest.length - 1)]; if (to) to.focus({ preventScroll: true }); }
    AP.draw(AP.$('today-companies'), cos.length > 1 && (items().length > 8 || company) ? h`<div class="s4-chip-set" data-select="single" data-clearable aria-label="Company">${cos.map(function (c) { return h`<button class="s4-chip" data-type="filter" type="button" value="${c}" aria-pressed="${c === company}">${c}</button>`; })}</div>` : h``);
    AP.$('today-list').dataset.held = held;
  }
  document.addEventListener('s4-change', function (e) {
    var c = e.target.closest('#today-companies .s4-chip'); if (!c) return;
    company = AP.$('today-companies').querySelector('[aria-pressed="true"]') ? AP.$('today-companies').querySelector('[aria-pressed="true"]').value : '';
    AP.$('today-companies')._apHtml = null; q.render();
  });

  /* ---------- nothing left: a plain page that says so, what is worth doing next, and what changed since yesterday ---------- */
  var peek = false;          /* the double entries, opened from here */
  function next() {
    var ask = {}; S.snap.shared.forEach(function (s) { S.owing(s).forEach(function (p) { ask[p.person] = 1; }); });
    return [
      ['twins', S.twins().length, 'Duplicate', 'Duplicates', 'To check in SAP'],
      ['orders', S.snap.pos.filter(function (p) { return p.lane === 'short'; }).length, 'PO Short', 'POs Short', 'Need another PO'],
      ['shared', Object.keys(ask).length, 'Person Owes a GR', 'People Owe a GR', 'On shared invoices'],
      ['files', AP.filesView.list().length, 'File to Fix', 'Files to Fix', 'Name or folder'],
      ['ready', S.snap.invoices.filter(function (i) { return i.stage === 'ready'; }).length, 'Invoice Ready', 'Invoices Ready', 'To record in SAP']
    ].filter(function (x) { return x[1]; });
  }
  function finished() {
    var el = AP.$('today-finished'), none = !items().length; AP.$('today-split').hidden = none; el.hidden = !none; if (!none) { peek = false; return; }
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
    AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">${done ? 'All Caught Up' : 'Nothing to Change'}</h2>
      <p>${done ? 'You made ' + AP.n(done, 'change') + ' today. ' : ''}${held ? AP.n(held, 'suggestion') + (held === 1 ? ' waits' : ' wait') + ' for Claude’s next run.' : S.snap.changes.length ? done ? 'The next refresh checks them against the tracker.' : 'What is left was marked wrong.' : 'The tracker matches ' + (r.exports_fresh || !r.exports_date ? 'SAP' : 'the SAP exports from ' + AP.monthDay(r.exports_date)) + '.'}</p></div>
      ${go.length ? h`<section class="am-onward" aria-labelledby="today-next"><h3 class="s4-group-title" id="today-next">Worth Doing Next</h3><div class="am-onward-row">${go.map(function (x) { return h`<button class="am-stage" type="button" data-next="${x[0]}"><b>${x[1]}</b><span>${x[1] === 1 ? x[2] : x[3]}</span><span class="am-muted">${x[4]}</span>${AP.icon('chevron-right')}</button>`; })}</div></section>` : ''}
      ${S.snap.news.length ? h`<section class="am-onward" aria-labelledby="today-since"><h3 class="s4-group-title" id="today-since">Changed Since Yesterday</h3>${newsList()}</section>` : ''}
      ${wrongs().length ? h`<section class="am-onward" aria-labelledby="today-bad-list"><h3 class="s4-group-title" id="today-bad-list">Marked Wrong</h3>${wrongList()}</section>` : ''}</div>`);
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-next], #today-peek-back'); if (!b) return;
    if (b.dataset.next === 'twins' || b.id) { peek = !b.id; finished(); var to = AP.$('today-finished').querySelector(peek ? '#today-peek-back' : '[data-next="twins"]'); if (to) to.focus({ preventScroll: true }); AP.$('today-finished').scrollTop = 0; }
    else if (b.dataset.next === 'ready') AP.invoicesView.show('ready'); else AP.go(b.dataset.next);
  });
  function render() { top(); if (q.off && !S.twins().length) q.off = false; q.render(); finished(); }

  side = P.side(AP.$('today-side'));
  q = AP.queue({ above: function () { var b = AP.$('today-twins-open'); if (b) b.click(); }, list: 'today-list', sections: sections, open: open, none: function () { return AP.empty('tick', 'Nothing to Change', company ? 'No changes for this company.' : 'No changes are waiting.'); }, keys: {
    Enter: function () { var c = active(); if (!c) return; if (step.is(c.key)) doneIt(); else copy(); }, d: function () { settle('done'); }, w: function () { if (active()) AP.askWrong(WRONG); }, u: function () { AP.today.undo(); }
  } });
  AP.on('data', render);
})();
