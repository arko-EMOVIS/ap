/* One invoice as a page: how far it is, what was found, its POs and its PDF. Search opens it from any screen. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof;

  /* ---------- one invoice ---------- */
  var page = document.querySelector('[data-page="invoice"]'), at = null, side = P.side(AP.$('invoice-side'));
  function next(i, stage) {
    var rec = S.snap.recorded[i.id];
    if (S.snap.paid[i.id]) return 'Paid. Enter the Payment Date in the tracker.';
    if (stage !== i.stage) return rec.sap ? 'Recorded in SAP. Enter the Date Recorded in the tracker.' : 'Recorded in SAP. Awaiting its SAP number.';
    if (!i.next_step) return S.STAGE[stage] + '.';
    return i.next_step + (i.waiting_on && i.waiting_on !== 'You' && i.next_step.indexOf(i.waiting_on) < 0 ? '. Waiting on ' + i.waiting_on : '') + (i.days != null ? '. Open for ' + AP.n(i.days, 'day') : '') + '.';
  }
  /* the status already says these */
  function flags(i, stage) { var said = { no_po: 'No PO', waiting_gr: 'No GR', ready: 'Ready to Record' }[stage]; return i.flags.filter(function (f) { return f !== said; }); }
  function findings(i, stage) { return i.findings.filter(function (f) { return stage !== 'waiting_gr' || !/^PO \d+ has no GR yet\.$/.test(f); }); }
  /* a recorded invoice without its tax, and an open one AP cannot tell about. A change for Today is under To Do */
  function taxes(i) {
    var m = S.untaxed(i.id)[0], note = !m && S.snap.tax.notes[i.id]; if (!m && !note) return '';
    return h`<section class="s4-pane" aria-label="GST and QST"><h3 class="s4-pane-title">GST and QST</h3><p>${m ? 'Not in the tracker: ' + m.text + '.' : 'The tracker has no GST or QST. ' + note}</p>
      <div class="am-buttons">${m ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-to-row="${i.id}" data-to-field="${m.field}">Go to Cell</button><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-no-tax="${m.no_tax_key}">No GST or QST for This Vendor</button><span class="am-grow"></span><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-tax-off="${m.key}">Dismiss</button>` : ''}</div></section>`;
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-no-tax], [data-tax-off]'), i = b && S.inv[at]; if (!i) return;
    if (b.dataset.noTax) return void S.noTax(b.dataset.noTax, i.vendor);
    S.mark(b.dataset.taxOff, 'wrong').then(function (act) { if (act) AP.say('Dismissed: ' + i.vendor + ' ' + i.number, 'Undo', function () { S.undo(act); }); });
  });
  function draw() {
    var i = at && S.inv[at]; if (!i) return;
    var twin = S.twins(at), stage = S.stage(i), marks = flags(i, stage), found = findings(i, stage);
    var pend = S.pending().filter(function (c) { return c.invoice_id === at; }), share = S.snap.shared.filter(function (s) { return s.invoice_id === at; })[0], file = S.files().filter(function (f) { return f.invoice_id === at; });
    AP.draw(AP.$('invoice-work'), h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${P.under(i, null, true)}${i.description ? ', ' + i.description : ''}</p></div>${P.pdfButton(i.file_id)}</header>
      ${P.notes([i.prpo].concat(i.po_numbers), i.vendor_id, i.vendor)}
      <section class="s4-pane" aria-label="Status">
        <div class="am-line"><p class="am-say am-grow">${next(i, stage)}</p>${AP.status(S.STAGE[stage], stage === 'paid' ? 'success' : stage === i.stage && i.waiting_on === 'You' ? 'info' : '')}</div>
        ${P.road(Object.assign({}, i, { stage: stage }))}
        ${marks.length ? h`<div class="s4-row">${marks.map(function (f) { return AP.status(f, 'warning'); })}</div>` : ''}
      </section>
      ${P.did(at)}
      ${twin.map(function (d) { return P.twins(d, at); })}
      ${pend.length || share || file.length ? h`<section class="s4-pane" aria-label="To do"><h3 class="s4-pane-title">To Do</h3><ul class="s4-list" data-style="segmented">
        ${pend.map(function (c) { return h`<li><button class="s4-list-item" type="button" data-to-today="${i.id}"${S.isTax(c.field) ? h` data-tax` : ''}>${AP.icon('inbox')}<span class="s4-list-content"><span class="s4-list-headline">${c.title}</span><span class="s4-list-supporting">${c.to ? 'Change ' + c.field + ' to ' + c.to : 'Check the PDF'}</span></span>${AP.icon('chevron-right')}</button></li>`; })}
        ${share && S.owing(share).length ? h`<li><button class="s4-list-item" type="button" data-to-shared="${i.id}">${AP.icon('people')}<span class="s4-list-content"><span class="s4-list-headline">${AP.n(S.owing(share).length, 'Person', 'People')} Still to Post a GR</span><span class="s4-list-supporting">Shared by ${share.shares.length}</span></span>${AP.icon('chevron-right')}</button></li>` : ''}
        ${file.map(function (f) { return h`<li><button class="s4-list-item" type="button" data-go="files">${AP.icon('folder')}<span class="s4-list-content"><span class="s4-list-headline">${f.title}</span><span class="s4-list-supporting">${f.what_to_do}</span></span>${AP.icon('chevron-right')}</button></li>`; })}</ul></section>` : ''}
      ${taxes(i)}
      ${i.stage !== 'paid' && i.prpo !== 'N/A' ? h`<section class="s4-pane" aria-label="Match"><h3 class="s4-pane-title">Invoice, PO and GR</h3>${P.match(i, null)}</section>` : ''}
      ${found.length || i.notes ? h`<section class="s4-pane" aria-label="Notes"><h3 class="s4-pane-title">Notes</h3>${i.notes ? h`<p>${i.notes}</p>` : ''}${found.map(function (f) { return h`<p>${f}</p>`; })}</section>` : ''}
      ${i.po_numbers.map(function (n) { return P.po(n, i.id); })}
      <section class="s4-pane" aria-label="In the tracker"><h3 class="s4-pane-title">In the Tracker</h3><dl class="am-facts">${P.fact('Row', String(i.row))}${P.fact('Company', i.company)}${P.fact('PR/PO', i.prpo)}${P.fact('GR', i.gr)}${P.fact('Requestor', i.requestor)}${P.fact('Before Tax', Math.abs(i.net - i.amount) > 0.005 ? AP.money(i.net, i.currency) : '')}${P.fact('GST', i.tax && i.tax.gst ? AP.money(i.tax.gst, i.currency) : '')}${P.fact('QST', i.tax && i.tax.qst ? AP.money(i.tax.qst, i.currency) : '')}${P.fact('Received', AP.date(i.received) || 'No date')}${P.fact('Recorded', AP.date(i.date_recorded))}${P.fact('Paid', AP.date(i.payment_date))}${P.fact('Paid By', i.paid_by)}</dl></section>`);
    side(P.copies(i), i.file_id);
  }
  AP.bar('page:invoice', function () { return at && S.inv[at] ? { actions: h`${S.inv[at].record && !S.snap.recorded[at] ? h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-to-record="${at}">Record in SAP</button>` : ''}<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-to-row="${at}">Go to Cell</button>` } : {}; });
  page.addEventListener('s4-open', function (e) {
    if (e.target !== page) return; if (!e.detail.id || (S.snap && !S.inv[e.detail.id])) return e.preventDefault();
    at = e.detail.id; page.dataset.title = 'Invoice ' + at.split('|')[0]; draw(); AP.$('invoice-work').scrollTop = 0;
  });
  AP.on('data', draw); AP.on('acts', draw);
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-to-today], [data-to-shared], [data-to-record], [data-go]'); if (!b) return;
    if (b.dataset.toRecord) AP.recordView.add(b.dataset.toRecord); else if (b.dataset.toToday) AP.today.open(b.dataset.toToday, 'tax' in b.dataset); else if (b.dataset.toShared) AP.sharedView.open(b.dataset.toShared); else AP.go(b.dataset.go);
  });

  /* ---------- a PDF by itself ---------- */
  var pdf = document.querySelector('[data-page="pdf"]'), viewer = null;
  pdf.addEventListener('s4-open', function (e) {
    if (e.target !== pdf) return; if (!e.detail.id) return e.preventDefault();
    var i = S.snap && S.snap.invoices.filter(function (x) { return x.file_id === e.detail.id; })[0];
    pdf.dataset.title = i ? i.vendor + ' ' + i.number : 'PDF';
    viewer = viewer || AP.viewer.mount(AP.$('pdf-large')); AP.$('pdf-large').dataset.large = '';
    setTimeout(function () { viewer.load(e.detail.id); }, 0);
  });
})();
