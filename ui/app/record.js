/* Record in SAP: the invoices the tracker calls Ready to Record, with a box to copy for every field SAP asks for, in the
   order SAP asks. A person types them in SAP; AP only remembers what they said is recorded (src/ap/recorded.py). Then the
   SAP Numbers screen stamps the PDFs, and the date goes in the tracker by hand. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, TWICE = 400, SLOW = 1000;   /* Windows lets a double-click be slow, and nobody records an invoice in a second */
  var q, side, last = null, told = '', settledAt = 0, leaving = false, undoNow = false, back = null, going = false, copyClick = 0;

  function state(i) { var r = S.snap.recorded[i.id]; return !r ? 'ready' : r.sap ? 'enter' : 'number'; }
  function all() { return S.snap.invoices.filter(function (i) { return i.record; }); }
  /* Arko's order: company, vendor, invoice date, invoice number (9 before 10); one with no date comes last of its vendor */
  var words = new Intl.Collator('en', { numeric: true, sensitivity: 'base' }).compare;
  function order(a, b) {
    return words(a.company, b.company) || words(a.vendor, b.vendor) || words(a.invoice_date || '9999', b.invoice_date || '9999') || words(a.number, b.number) || a.row - b.row;
  }
  function of(what) { return all().filter(function (i) { return state(i) === what; }).sort(order); }

  function sections() {
    /* the vendor, the number and the amount are what Arko looks for */
    function one(i) { return { id: i.id, title: i.vendor, text: h`<span class="am-rec-no">${i.number || 'No number'}</span>`, amount: S.amount(i), note: i.invoice_date ? AP.date(i.invoice_date) : '' }; }
    function sap(i) { var x = one(i); x.note = 'SAP ' + S.snap.recorded[i.id].sap; return x; }
    var out = [], ready = of('ready'), codes = ready.map(function (i) { return i.company; }).filter(function (c, n, a) { return a.indexOf(c) === n; }).sort();
    codes.forEach(function (c) {
      [[true, ' With PO'], [false, ' Without PO']].forEach(function (k) {
        out.push({ title: c + k[1], items: ready.filter(function (i) { return i.company === c && !!i.record.pos.length === k[0]; }).map(one) });
      });
    });
    return out.concat([{ title: 'Needs Its SAP Number', items: of('number').map(one) }, { title: 'Enter in the Tracker', items: of('enter').map(sap) }]);
  }

  /* [label, what is shown, what is copied], in the order of SAP's screens */
  function boxes(i) {
    var r = i.record, out = [['Company', i.company]], credit = i.amount < 0, gl = r.gl, cost = r.cost, k;
    function lacks(what) { return r.missing.indexOf(what) >= 0; }
    function put(label, text, paste) { if (text) out.push([label, text, paste == null ? text : paste]); }
    function nth(what, n, of) { return of > 1 ? what + ' ' + (n + 1) + ' of ' + of : what; }
    function center(n) { var c = cost[n]; put(nth(/-/.test(c) ? 'WBS' : 'Cost Center', n, cost.length), c); }
    if (!r.pos.length) put('Vendor ID', i.vendor_id);
    put('Invoice Date', AP.date(i.invoice_date));
    put('Invoice Number', i.number);
    if (!lacks('amount')) put(credit ? 'Amount, Credit Memo' : 'Amount', AP.money(Math.abs(i.amount), i.currency).replace(/^[^\d]+/, ''), AP.plain(Math.abs(i.amount)));
    if (!lacks('currency')) put('Currency', i.currency);
    if (i.number) put('Description', i.vendor + ' Inv. ' + i.number);
    r.pos.forEach(function (p, n) { put(nth('PO', n, r.pos.length), p); });
    /* as many of both: they go together, line by line */
    if (gl.length === cost.length) for (k = 0; k < gl.length; k++) { put(nth('GL', k, gl.length), gl[k]); center(k); }
    else { gl.forEach(function (g, n) { put(nth('GL', n, gl.length), g); }); cost.forEach(function (c, n) { center(n); }); }
    return out;
  }
  /* what to look at before it is in SAP for good */
  function warnings(i) {
    var out = [], change = S.pending().filter(function (c) { return c.invoice_id === i.id; })[0], r = i.record;
    if (change) out.push([change.sure ? 'Today says to change ' + change.field + ' to ' + change.to + ' first.' : 'Today has a suggestion for ' + change.field + ': ' + change.to + '.', i.id]);
    else if (i.stage !== 'ready') out.push(['SAP does not agree that it is ready' + (i.next_step ? ': ' + i.next_step : '') + '.']);
    if (S.twins(i.id).length) out.push(['It is in the tracker more than once. Is it recorded already?']);
    if (r.filed) out.push(['Its PDF is past Pending already. Check in SAP that it is not recorded yet.']);
    if (!r.pos.length && !i.vendor_id) out.push(['The tracker has no vendor ID for it.']);
    if (!i.number) out.push(['The tracker has no invoice number.']);
    if (r.missing.indexOf('amount') >= 0) out.push(['The tracker has no amount that AP can read.']);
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
  function box(b) { return h`<button class="s4-copy am-rec-box" type="button" data-copy-value="${b[2] == null ? b[1] : b[2]}"><span class="s4-copy-label">${b[0]}</span><span class="s4-copy-value">${b[1]}</span></button>`; }
  function part(title, body) { return h`<section class="am-rec-part" aria-label="${title}"><h3 class="s4-group-title">${title}</h3>${body}</section>`; }
  function taxes(i) {
    var all = i.record.tax_parts; if (!all.length) return '';
    var unknown = all.filter(function (t) { return !t.gl; }).map(function (t) { return t.kind; });
    return part(all.map(function (t) { return t.kind; }).join(' and '), h`${all.map(function (t) {
      var n = Math.abs(t.amount), sum = [t.kind + ' Amount', AP.money(n, i.currency).replace(/^[^\d]+/, ''), AP.plain(n)];
      return h`<div class="am-rec-pair">${t.gl ? box([t.kind + ' GL', t.gl]) : ''}${box(sum)}</div>`;
    })}${unknown.length ? h`<p class="am-muted">AP was not told the GL for ${unknown.join(' and ')}. It goes in ap-setup.json.</p>` : ''}`);
  }
  /* what SAP has on the PO, one row for each different coding; the tracker's own GL and WBS stay in the boxes above */
  function coding(i) {
    var r = i.record; if (!r.pos.length) return '';
    var many = r.pos.length > 1;
    function which(c, all) { return all.length < 2 ? '' : (c.lines.length > 3 ? c.lines.length + ' Lines' : (c.lines.length > 1 ? 'Lines ' : 'Line ') + c.lines.join(', ')) + ' '; }
    return part(many ? 'Coding on the POs' : 'Coding on the PO', h`<p class="am-muted">From SAP, only for a manual adjustment.</p>
      ${r.pos.map(function (po) {
        var all = r.coding.filter(function (c) { return c.po === po; });
        if (r.unlisted.indexOf(po) >= 0) return h`<p class="am-muted">PO ${po} is not in SAP’s PO list.</p>`;
        return h`${many ? h`<p class="am-rec-po">PO ${po}</p>` : ''}${!all.length ? h`<p class="am-muted">SAP’s PO list has no coding for it.</p>` : ''}${all.map(function (c) {
          var line = which(c, all);
          return h`<div class="am-rec-pair">${c.gl ? box([line + 'GL', c.gl]) : ''}${c.wbs ? box([line + 'WBS', c.wbs]) : ''}${c.cost_center ? box([line + 'Cost Center', c.cost_center]) : ''}</div>`;
        })}`;
      })}
      ${r.differs.length ? h`<div class="am-rec-warn">${AP.icon('warning')}<p class="am-grow">The tracker has ${r.differs.join(' and ')} for it. The ${many ? 'POs do' : 'PO does'} not.</p></div>` : ''}`);
  }
  function recordedOn(i) { return AP.date(AP.local(S.snap.recorded[i.id].at).slice(0, 10)); }

  function open(id) {
    var i = id && S.inv[id], el = $('record-work'); if (!i || !i.record) { last = null; AP.draw(el, h``); return; }
    var what = state(i);
    if (last !== id) told = '';
    AP.draw(el, h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${under(i)}</p></div>${P.pdfButton(i.file_id)}</header>
      ${what === 'ready' ? warnings(i).map(function (w) { return h`<div class="am-rec-warn">${AP.icon('warning')}<p class="am-grow">${w[0]}</p>${w[1] ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" data-to-today="${w[1]}">Show</button>` : ''}</div>`; }) : ''}
      ${what === 'number' ? h`<section class="s4-pane am-rec-state"><p class="am-say">Recorded ${recordedOn(i)}. Paste its line from SAP, and AP stamps and moves the PDF.</p>
        <div class="am-buttons"><button class="s4-button" type="button" id="record-paste">Paste the SAP Numbers</button><span class="am-grow"></span><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="record-not">Not Recorded</button></div></section>` : ''}
      ${what === 'enter' ? h`<section class="s4-pane am-rec-state"><p class="am-say">SAP ${S.snap.recorded[id].sap} is on the PDF. Now enter the date in the tracker, and it leaves this list.</p>
        ${AP.copy('Date Recorded', recordedOn(i))}
        <div class="am-buttons"><button class="s4-button" type="button" id="record-date">Copy and Go to Cell${AP.kbd('Enter')}</button><span class="am-grow"></span><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="record-not">Not Recorded</button></div></section>` : ''}
      <div class="am-rec-boxes" aria-label="What SAP asks for" role="group">${boxes(i).map(box)}</div>${taxes(i)}${coding(i)}
      ${what === 'ready' ? h`<div class="am-buttons am-rec-end"><button class="s4-button" type="button" id="record-done">${AP.icon('check')}Recorded, Next Invoice${AP.kbd('R')}</button><span class="am-grow"></span><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="record-skip">Skip${AP.kbd('S')}</button></div>` : ''}
      <p class="am-muted am-told" id="record-told" role="status"></p>`);
    paint();
    if (last !== id) { el.scrollTop = 0; el.closest('.am-detail').scrollTop = 0; } last = id;
    side(h``, i.file_id, '', '');
  }
  function paint() { $('record-told').textContent = told; }

  function enter() {
    var i = S.inv[q.current]; if (!i) return;
    if (state(i) === 'enter') return date();
    if (state(i) === 'number') AP.sapView.paste();
  }

  function readyIds() { return q.order.filter(function (id) { return S.inv[id] && state(S.inv[id]) === 'ready'; }); }
  function after(id) { var a = readyIds(), n = a.indexOf(id); return a.slice(n + 1).concat(a.slice(0, Math.max(n, 0)))[0] || ''; }
  function skip() {
    var i = S.inv[q.current]; if (!i || leaving || state(i) !== 'ready') return;
    var to = after(i.id); if (to) q.select(to, true); else { told = 'This is the last one.'; paint(); }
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

  function date() {
    var i = S.inv[q.current]; if (!i || going) return; going = true;
    function tell(t) { if (q.current === i.id) { told = t; paint(); } }
    AP.toClipboard(recordedOn(i)).then(function (ok) {
      if (!ok) return tell('Not copied. Try again.');
      return AP.api.go_to_cell(i.id, 'Date Recorded').then(function (r) {
        if (!AP.isError(r)) return tell(r.hidden ? 'Copied. ' + (r.message || 'A filter hides that row in Excel.') : 'Copied, ' + r.cell + ' is selected in Excel. It leaves this list once the tracker is saved.');
        if (r.error.code === 'tracker_not_open') AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker);
        tell('Copied. ' + r.error.message);
      });
    }).then(function () { going = false; }, function () { going = false; });
  }

  /* what is on the PDF stays there: only what AP remembers is taken back, and Undo brings that back */
  function notRecorded() {
    var i = S.inv[q.current], r = i && S.snap.recorded[i.id]; if (!r || going) return;
    if (!r.sap && r.act) return S.undo(r.act);
    going = true;
    S.notRecorded(i.id).then(function (act) {
      going = false; if (act) AP.say('Not recorded: ' + i.vendor + ' ' + i.number, 'Undo', function () { S.undo(act); });
    }, function () { going = false; });
  }

  function render() {
    q.render();
    var none = !all().length, n = of('number').length, el = $('record-finished');
    $('record-split').toggleAttribute('data-alone', none); $('record-work').closest('.am-duo').hidden = none; el.hidden = !none;
    if (none) AP.draw(el, h`<div class="am-finish am-done"><div><h2 class="s4-display-small">Nothing to Record</h2><p>An invoice comes here when the tracker says Ready to Record.</p></div></div>`);
    AP.draw($('record-end'), n ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-record-paste>${AP.icon('tag')}Paste ${AP.n(n, 'SAP Number')}</button>` : h``);
    AP.bar.draw();
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'record-done') done();
    else if (b.id === 'record-skip') skip();
    else if (b.id === 'record-date') { if (Date.now() - copyClick > TWICE) { copyClick = Date.now(); date(); } }
    else if (b.id === 'record-paste' || b.hasAttribute('data-record-paste')) AP.sapView.paste();
    else if (b.id === 'record-not') notRecorded();
  });
  AP.recordView = {
    left: function () { return of('ready').length; },
    toEnter: function () { return S.snap ? of('enter').length : 0; },
    enter: function () { var i = of('enter')[0]; AP.go('record'); if (i) q.select(i.id); }
  };
  AP.bar('record', function () {
    var a = of('ready').length, b = of('number').length, c = of('enter').length;
    return { note: [a ? a + ' to record' : '', b ? AP.n(b, 'needs its SAP number', 'need their SAP numbers') : '', c ? c + ' to enter in the tracker' : ''].filter(Boolean).join(', ') };
  });
  side = P.side($('record-side'));
  q = AP.queue({ list: 'record-list', sections: sections, open: open, keys: { Enter: enter, r: done, s: skip, u: undo } });
  /* the list came on screen, or got shorter for the Paste button: the open invoice stays in sight */
  var tall = 0;
  new ResizeObserver(function (all) { var now = all[0].contentRect.height, was = tall; tall = now; if (now && now < was || now && !was) AP.reveal(q.el()); }).observe($('record-list').closest('.am-scroll'));
  AP.on('data', render);
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view === 'record' && S.snap) render(); });
})();
