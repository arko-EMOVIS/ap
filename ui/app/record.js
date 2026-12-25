/* Record in SAP: the invoices the tracker calls Ready to Record, with a box to copy for every field SAP asks for, in the
   order SAP asks. A person types them in SAP; AP only remembers what they said is recorded (src/ap/recorded.py). Finish Up
   goes on to Invoice Filing with what was recorded. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, TWICE = 400, SLOW = 1000;   /* Windows lets a double-click be slow, and nobody records an invoice in a second */
  var q, side, last = null, added = {}, told = '', settledAt = 0, leaving = false, undoNow = false, back = null, going = false, copyClick = 0;

  function state(i) { var r = S.snap.recorded[i.id]; return !r ? 'ready' : r.sap ? 'enter' : 'number'; }
  function all() { return S.snap.invoices.filter(function (i) { return i.record && (i.record.ready || added[i.id] || S.snap.recorded[i.id]); }); }      /* added: not ready, but a person records it anyway */
  /* Arko's order: company, vendor, invoice date, invoice number (9 before 10); one with no date comes last of its vendor */
  var words = new Intl.Collator('en', { numeric: true, sensitivity: 'base' }).compare;
  function order(a, b) {
    return words(a.company, b.company) || words(a.vendor, b.vendor) || words(a.invoice_date || '9999', b.invoice_date || '9999') || words(a.number, b.number) || a.row - b.row;
  }
  /* another order for the ones to record, until AP is closed; ties keep Arko's */
  var by = 'usual', groups = true, SORT = {
    usual: function (a, b) { return words(a.company, b.company) || !a.record.pos.length - !b.record.pos.length || order(a, b); },
    vendor: function (a, b) { return words(a.vendor, b.vendor) || words(a.invoice_date || '9999', b.invoice_date || '9999') || words(a.number, b.number); },
    old: function (a, b) { return words(a.invoice_date || '9999', b.invoice_date || '9999'); },
    new: function (a, b) { return words(b.invoice_date || '0000', a.invoice_date || '0000'); },
    large: function (a, b) { return b.amount - a.amount; },
    small: function (a, b) { return a.amount - b.amount; }
  };
  function of(what) { return all().filter(function (i) { return state(i) === what; }).sort(function (a, b) { return (what === 'ready' ? SORT[by](a, b) : 0) || order(a, b); }); }

  function sections() {
    /* the vendor, the number and the amount are what Arko looks for */
    function one(i) { return { id: i.id, title: i.vendor, text: h`<span class="am-rec-no">${i.number || 'No number'}</span>`, amount: S.amount(i), note: i.amount < 0 ? 'Credit Memo' : i.invoice_date ? AP.date(i.invoice_date) : '' }; }
    function sap(i) { var x = one(i); x.note = 'SAP ' + S.snap.recorded[i.id].sap; return x; }
    var out = [], ready = of('ready'), codes = ready.map(function (i) { return i.company; }).filter(function (c, n, a) { return a.indexOf(c) === n; }).sort();
    if (!groups) out.push({ title: 'To Record', items: ready.map(one) });
    else codes.forEach(function (c) {
      [[true, ' With PO'], [false, ' Without PO']].forEach(function (k) {
        out.push({ title: (c || 'No Company') + k[1], items: ready.filter(function (i) { return i.company === c && !!i.record.pos.length === k[0]; }).map(one) });
      });
    });
    return out.concat([{ title: 'Awaiting SAP Number', items: of('number').map(one) }, { title: 'Update Tracker', items: of('enter').map(sap) }]);
  }

  /* [label, what is shown, what is copied], in the order of SAP's screens */
  function boxes(i) {
    var r = i.record, out = lacks('company') ? [] : [['Company', i.company]], credit = i.amount < 0, gl = r.gl, cost = r.cost, k;
    function lacks(what) { return i.record.missing.indexOf(what) >= 0; }
    function put(label, text, paste) { if (text) out.push([label, text, paste == null ? text : paste]); }
    function nth(what, n, of) { return of > 1 ? what + ' ' + (n + 1) + ' of ' + of : what; }
    function center(n) { var c = cost[n]; put(nth(/-/.test(c) ? 'WBS' : 'Cost Center', n, cost.length), c); }
    if (r.pos.length) gl = cost = [];            /* with a PO, the PO has the coding: coding() shows it */
    else put('Vendor ID', i.vendor_id);
    put('Invoice Date', AP.date(i.invoice_date));
    put('Invoice Number', i.number);
    if (!lacks('amount')) put(credit ? 'Amount, Credit Memo' : 'Amount', AP.money(Math.abs(i.amount), i.currency).replace(/^[^\d]+/, ''), AP.plain(Math.abs(i.amount)));
    if (!lacks('currency')) put('Currency', i.currency);
    if (i.number) put('Description', i.vendor + (credit ? ' Cr. ' : ' Inv. ') + i.number);
    r.pos.forEach(function (p, n) { put(nth('PO', n, r.pos.length), p); });
    /* as many of both: they go together, line by line */
    if (gl.length === cost.length) for (k = 0; k < gl.length; k++) { put(nth('GL', k, gl.length), gl[k]); center(k); }
    else { gl.forEach(function (g, n) { put(nth('GL', n, gl.length), g); }); cost.forEach(function (c, n) { center(n); }); }
    return out;
  }
  /* what to look at before it is in SAP for good */
  function warnings(i) {
    var out = [], pending = S.pending().filter(function (c) { return c.invoice_id === i.id; }), r = i.record, note = S.snap.tax.notes[i.id];
    var change = pending.filter(function (c) { return !S.isTax(c.field); })[0], tax = pending.filter(function (c) { return S.isTax(c.field); })[0];
    if (!r.ready) out.push(['The tracker does not have this invoice as Ready to Record' + (i.next_step ? ': ' + i.next_step : '') + '.', '', added[i.id]]);
    if (change) out.push([change.sure ? 'Today says to change ' + change.field + ' to ' + change.to + ' first.' : 'Today has a suggestion for ' + change.field + ': ' + change.to + '.', i.id]);
    else if (r.ready && i.stage !== 'ready') out.push(['SAP does not show this invoice as ready' + (i.next_step ? ': ' + i.next_step : '') + '.']);
    if (S.twins(i.id).length) out.push(['This invoice is in the tracker more than once. Check whether it is already recorded.']);
    if (r.filed) out.push(['The PDF is no longer in Pending. Confirm in SAP that the invoice is not already recorded.']);
    if (!r.pos.length && !i.vendor_id) out.push(['The tracker has no vendor ID for it.']);
    if (!i.number) out.push(['The tracker has no invoice number.']);
    if (r.missing.indexOf('company') >= 0) out.push(['The company in the tracker cannot be read.']);
    if (r.missing.indexOf('amount') >= 0) out.push(['The tracker has no readable amount.']);
    if (r.missing.indexOf('tax') >= 0) out.push(['The GST or QST in the tracker cannot be read.']);
    if (tax) out.push([(tax.now ? '' : 'GST or QST is missing in the tracker. ') + tax.why, i.id, false, true]);
    else if (note && !S.snap.changes.some(function (c) { return c.invoice_id === i.id && S.isTax(c.field); })) out.push(['The tracker has no GST or QST. ' + note]);
    if (r.missing.indexOf('currency') >= 0) out.push(['The tracker has no currency for it.']);
    if (!r.pos.length && !r.gl.length) out.push(['The tracker has no GL for it.']);
    if (!r.pos.length && !r.cost.length) out.push(['The tracker has no cost center or WBS for it.']);
    if (!i.invoice_date) out.push(['The tracker has no invoice date.']);
    return out;
  }
  function under(i) {
    var tax = i.record.taxes.filter(function (t) { return !i.record.tax_parts.some(function (p) { return p.kind === t[0]; }); }).map(function (t) { return AP.money(t[1], i.currency) + ' ' + (t[0] === 'Tax' ? 'tax' : t[0]); });
    return 'Invoice ' + i.number + ', ' + S.amount(i) + (tax.length ? ', includes ' + tax.join(' and ') : '');
  }
  function box(b) { return h`<button class="s4-copy am-rec-box" type="button" data-copy-value="${b[2] == null ? b[1] : b[2]}"><span class="s4-copy-label">${b[0]}</span><span class="s4-copy-value">${AP.copyValue(b[1])}</span></button>`; }
  function part(title, body) { return h`<section class="am-rec-part" aria-label="${title}"><h3 class="s4-group-title">${title}</h3>${body}</section>`; }
  function taxes(i) {
    var all = i.record.tax_parts; if (!all.length) return '';
    var unknown = all.filter(function (t) { return !t.gl; }).map(function (t) { return t.kind; });
    return part(all.map(function (t) { return t.kind; }).join(' and '), h`${all.map(function (t) {
      var n = Math.abs(t.amount), sum = [t.kind + ' Amount', AP.money(n, i.currency).replace(/^[^\d]+/, ''), AP.plain(n)];
      return h`<div class="am-rec-pair">${t.gl ? box([t.kind + ' GL', t.gl]) : ''}${box(sum)}</div>`;
    })}${unknown.length ? h`<p class="am-muted">No GL is set up for ${unknown.join(' and ')}. Add it to ap-setup.json.</p>` : ''}`);
  }
  /* what SAP has on the PO, one row for each different coding, never the tracker's own GL and WBS */
  function coding(i) {
    var r = i.record; if (!r.pos.length) return '';
    var many = r.pos.length > 1;
    function which(c, all) { return all.length < 2 ? '' : (c.lines.length > 3 ? c.lines.length + ' Lines' : (c.lines.length > 1 ? 'Lines ' : 'Line ') + c.lines.join(', ')) + ' '; }
    return part(many ? 'PO Coding' : 'PO Coding', h`<p class="am-muted">From SAP, for manual adjustments.</p>
      ${r.pos.map(function (po) {
        var all = r.coding.filter(function (c) { return c.po === po; });
        if (r.unlisted.indexOf(po) >= 0) return h`<p class="am-muted">PO ${po} is not in SAP’s PO list.</p>`;
        return h`${many ? h`<p class="am-rec-po">PO ${po}</p>` : ''}${!all.length ? h`<p class="am-muted">SAP’s PO list has no coding for it.</p>` : ''}${all.map(function (c) {
          var line = which(c, all);
          return h`<div class="am-rec-pair">${c.gl ? box([line + 'GL', c.gl]) : ''}${c.wbs ? box([line + 'WBS', c.wbs]) : ''}${c.cost_center ? box([line + 'Cost Center', c.cost_center]) : ''}</div>`;
        })}`;
      })}`);
  }
  function recordedOn(i) { return AP.date(AP.local(S.snap.recorded[i.id].at).slice(0, 10)); }

  function open(id) {
    var i = id && S.inv[id], el = $('record-work'); if (!i || !i.record) { last = null; AP.draw(el, h``); return; }
    var what = state(i);
    if (last !== id) told = '';
    AP.draw(el, h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${under(i)}</p></div>${P.pdfButton(i.file_id)}</header>
      ${what === 'ready' && i.amount < 0 ? h`<div class="am-rec-credit">${AP.icon('info')}<div><b>Record as a Credit Memo</b><p>Not as an invoice. The amount is copied without the minus sign.</p></div></div>` : ''}
      ${what === 'ready' ? warnings(i).map(function (w) { return h`<div class="am-rec-warn">${AP.icon('warning')}<p class="am-grow">${w[0]}</p>${w[1] ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-to-today="${w[1]}"${w[3] ? h` data-tax` : ''}>Show</button>` : w[2] ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" id="record-drop">Remove</button>` : ''}</div>`; }) : ''}
      ${what === 'number' ? h`<section class="s4-pane am-rec-state"><p class="am-say">Recorded ${recordedOn(i)}. Paste its SAP line to stamp and file the PDF.</p>
        <div class="am-buttons"><button class="s4-button" type="button" id="record-paste">File Invoices</button></div></section>` : ''}
      ${what === 'enter' ? h`<section class="s4-pane am-rec-state"><p class="am-say">SAP ${S.snap.recorded[id].sap} is on the PDF. Enter the date in the tracker to complete it.</p>
        ${AP.copy('Date Recorded', recordedOn(i))}
        <div class="am-buttons"><button class="s4-button" type="button" id="record-update">Update Cell${AP.kbd('Ctrl Enter')}</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="record-date" data-tooltip="Copy the date and select the cell">Go to Cell${AP.kbd('Enter')}</button></div></section>` : ''}
      ${what === 'ready' ? '' : P.did(id)}
      <div class="am-rec-boxes" aria-label="What SAP asks for" role="group">${boxes(i).map(box)}</div>${coding(i)}${taxes(i)}
      ${what === 'ready' ? h`<div class="am-buttons am-rec-end"><button class="s4-button" type="button" id="record-done">${AP.icon('check')}Mark as Recorded${AP.kbd('R')}</button><span class="am-grow"></span><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="record-skip">Skip${AP.kbd('S')}</button></div>` : ''}
      <p class="am-muted am-told" id="record-told" role="status"></p>`);
    paint();
    if (last !== id) { el.scrollTop = 0; el.closest('.am-detail').scrollTop = 0; } last = id;
    side(h``, i.file_id, '', '');
  }
  function paint() { $('record-told').textContent = told; }

  function enter() {
    var i = S.inv[q.current]; if (!i) return;
    if (state(i) === 'enter') return date();
    if (state(i) === 'number') AP.sapView.finish();
  }

  function readyIds() { return q.order.filter(function (id) { return S.inv[id] && state(S.inv[id]) === 'ready'; }); }
  function after(id) { var a = readyIds(), n = a.indexOf(id); return a.slice(n + 1).concat(a.slice(0, Math.max(n, 0)))[0] || ''; }
  function skip() {
    var i = S.inv[q.current]; if (!i || leaving || state(i) !== 'ready') return;
    var to = after(i.id); if (to) q.select(to, true); else { told = 'This is the last invoice.'; paint(); }
  }
  function done() {
    var i = S.inv[q.current]; if (!i || leaving || state(i) !== 'ready' || q.held() || Date.now() - settledAt < SLOW) return;
    var to = after(i.id), over;
    q.acted = true; leaving = true; settledAt = Date.now();
    S.queue(new Promise(function (r) { over = r; }));
    q.leave(function () {
      leaving = false; q.acted = true;
      if (to) q.current = to;
      var saved = S.setRecorded(i.id);
      AP.say('Recorded: ' + i.vendor + ' ' + i.number, 'Undo', back = function () { back = null; saved.then(function (act) { if (act) S.undo(act); }); });
      saved.then(over, over);
      if (undoNow) { undoNow = false; back(); }
    });
  }
  function undo() { if (leaving) undoNow = true; else if (back) back(); else S.undo(); }
  AP.on('view', function () { back = null; });
  AP.on('undone', function (act) {
    back = null; if (act.kind !== 'recorded' || !act.undo || !S.snap) return;
    var id = act.undo.key, off = function () { q.select(id, q.visible()); };
    setTimeout(function wait(n) { if (S.inv[id] && S.inv[id].record && state(S.inv[id]) === 'ready') off(); else if ((n || 0) < 20) setTimeout(wait, 100, (n || 0) + 1); }, 0);
  });

  /* any invoice that is not recorded yet, whatever its status */
  function find() {
    AP.picker.open($('record-split'), { key: 'record', label: 'Find an invoice',
      from: function () { return AP.invoiceChoices(S.snap.invoices.filter(function (i) { return i.record && !i.record.ready && !added[i.id] && !S.snap.recorded[i.id]; }), function () { return 0; }); },
      pick: add });
  }
  function add(id) { var i = S.inv[id]; if (!i || !i.record) return; if (!i.record.ready && !S.snap.recorded[id]) added[id] = true; AP.go('record'); q.current = id; render(); q.select(id, true); }

  function date() {
    var i = S.inv[q.current]; if (!i || going) return; going = true;
    function tell(t) { if (q.current === i.id) { told = t; paint(); } }
    AP.enterDate(i, 'Date Recorded', recordedOn(i)).then(function (t) { going = false; tell(t); });
  }
  function update() {
    var i = S.inv[q.current]; if (!i || going || state(i) !== 'enter') return; going = true; told = 'Updating…'; paint();
    AP.updateDate(i, 'Date Recorded').then(function (t) { going = false; if (q.current === i.id) { told = t; paint(); } });
  }
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' || !e.ctrlKey || e.shiftKey || e.altKey || e.repeat || !q.visible() || AP.typing(e)) return;
    e.preventDefault(); update();
  });

  /* AP enters the date in the open tracker. The promise gives what to say */
  AP.updateDate = function (i, field) {
    return AP.api.update_date(i.id, field).then(function (r) {
      if (AP.isError(r)) { if (r.error.code === 'tracker_not_open') AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker); return r.error.message; }
      if (r.already) return r.cell + ' already has this date. It leaves this list once the tracker is saved.';
      AP.say('Updated ' + r.cell + ': ' + i.vendor + ' ' + i.number, 'Undo', function () { S.undo(r.act); });
      return 'Updated ' + r.cell + '. ' + (r.saves ? 'It leaves this list after the next refresh.' : 'Save the tracker to keep it.');
    }).catch(function () { return 'Not updated. Try again.'; });
  };

  /* a date for the tracker: on the clipboard, and its cell selected in Excel. The promise gives what to say */
  AP.enterDate = function (i, field, date) {
    return AP.toClipboard(date).then(function (ok) {
      if (!ok) return 'Not copied. Try again.';
      return AP.api.go_to_cell(i.id, field).then(function (r) {
        if (!AP.isError(r)) return r.hidden ? 'Copied. ' + (r.message || 'A filter hides that row in Excel.') : 'Copied, ' + r.cell + ' is selected in Excel.' + (r.cleared ? ' AP cleared the filter.' : '') + ' It leaves this list once the tracker is saved.';
        if (r.error.code === 'tracker_not_open') AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker);
        return 'Copied. ' + r.error.message;
      });
    }).catch(function () { return 'Not copied. Try again.'; });
  };

  function render() {
    q.render();
    var none = !all().length, n = of('number').length, m = of('enter').length, el = $('record-finished');
    $('record-split').toggleAttribute('data-alone', none); $('record-work').closest('.am-duo').hidden = none; el.hidden = !none;
    if (none) AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">Nothing to Record</h2><p>Invoices marked Ready to Record in the tracker appear here.</p></div></div>`);
    AP.picker.put($('record-split'));
    AP.draw($('record-end'), n + m ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-finish>${AP.icon('tag')}${n ? 'File Invoices' : 'Update Tracker'} (${n || m})</button>` : h``);
    AP.draw($('record-sort'), h`${AP.icon('sort')}${$('record-orders').querySelector('[data-order="' + by + '"]').textContent}`);
    AP.bar.draw();
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'record-done') done();
    else if (b.id === 'record-add') find();
    else if (b.id === 'record-drop') { var gone = q.current, to = after(gone); delete added[gone]; if (to) q.select(to, true); render(); }
    else if (b.id === 'record-skip') skip();
    else if (b.id === 'record-update') update();
    else if (b.id === 'record-date') { if (Date.now() - copyClick > TWICE) { copyClick = Date.now(); date(); } }
    else if (b.id === 'record-paste' || b.hasAttribute('data-finish')) AP.sapView.finish();
  });
  $('record-orders').addEventListener('s4-select', function (e) {
    var item = e.detail.item; if (!item || !item.dataset.order) return;
    by = item.dataset.order; render(); AP.reveal(q.el());
  });
  /* Orion marks a checkbox item itself and sends no event */
  $('record-orders').addEventListener('click', function (e) {
    var item = e.target.closest('[data-groups]'); if (!item) return;
    setTimeout(function () { groups = item.getAttribute('aria-checked') === 'true'; render(); AP.reveal(q.el()); }, 0);
  });
  AP.recordView = { add: add, order: order, left: function () { return of('ready').length; } };
  AP.bar('record', function () {
    var a = of('ready').length, b = of('number').length, c = of('enter').length;
    return { note: [a ? a + ' to record' : '', b ? b + ' awaiting SAP number' : '', c ? c + ' to update in the tracker' : ''].filter(Boolean).join(', ') };
  });
  side = P.side($('record-side'));
  q = AP.queue({ list: 'record-list', sections: sections, open: open, keys: { Enter: enter, r: done, s: skip, u: undo } });
  /* the list came on screen, or got shorter for the Paste button: the open invoice stays in sight */
  var tall = 0;
  new ResizeObserver(function (all) { var now = all[0].contentRect.height, was = tall; tall = now; if (now && now < was || now && !was) AP.reveal(q.el()); }).observe($('record-list').closest('.am-scroll'));
  AP.on('data', render); AP.on('acts', function () { var i = S.snap && q.current && S.inv[q.current]; if (i && i.record && state(i) !== 'ready') open(q.current); });
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view === 'record' && S.snap) render(); });
})();
