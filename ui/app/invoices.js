/* Invoices: every row of the tracker. The stages across the top are the way through (and the filter); search looks at paid
   ones too. An invoice opens as a page: how far it is, what was found, its POs and its PDF. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, stage = '', twice = false, table = null, find = AP.$('invoices-find'), group = '';
  var CELL = {
    vendor: function (v, r) { return String(h`<button class="am-link" type="button" data-page-open="invoice" data-page-id="${r.id}">${v}</button>`); },
    number: function (v, r) { return String(r.twin ? h`<span class="am-twice">${v}<span class="s4-icon" data-icon="warning" role="img" aria-label="Possible duplicate"></span></span>` : h`${v}`); },
    amount: function (v, r) { return String(h`<span class="${v < 0 ? 'am-credit' : ''}">${AP.money(v, r.currency)}</span>`); },
    step: function (v, r) { return String(h`${r.stage === 'paid' ? AP.status('Paid', 'success') : v || S.STAGE[r.stage]}`); },
    waiting: function (v) { return String(v === 'You' ? h`<b>You</b>` : h`${v}`); },
    days: function (v) { return String(v == null ? h`` : v > 60 ? h`<span class="am-old">${v}</span>` : h`${v}`); },
    prpo: function (v) { return String(h`${v}`); }, company: function (v) { return String(h`${v}`); }
  };
  function build() {
    if (table) return;
    table = S4.table(AP.$('invoices-table'), { id: 'id', noun: 'invoice', nouns: 'invoices', cell: CELL });
    /* Orion issue: #43. A column is sized from the raw value (41280.75), not from what cell() shows
       (CAD$41,280.75), so money was cut off. Size it from what is shown, once, when the table is first on screen. */
    var cols = S4.tableColumns(AP.$('invoices-table')), raw = cols.texts;
    cols.texts = function (f) { return f === 'amount' ? table.view.map(function (n) { var r = table.rows[n]; return AP.money(r.amount, r.currency); }) : raw.call(cols, f); };
    /* The columns that never fold (a long name in each) can together be wider than the window: then Days was cut off. They
       give way here, for as long as the window is that narrow, and their text wraps. */
    var fitted = false, box = cols.wrap;
    function room() {
      var kept = cols.cols.filter(function (c) { return !c.hidden && !c.prio; }), over = kept.reduce(function (n, c) { return n + c.width; }, 0) - box.clientWidth;
      [['number', 160], ['waiting', 160], ['step', 200], ['vendor', 180]].forEach(function (x) {
        var c = cols.col(x[0]), cut = c && !c.hidden ? Math.min(over, c.width - x[1]) : 0;
        if (cut > 0) { cols.width(x[0], c.width - cut, true); over -= cut; }
      });
    }
    new ResizeObserver(function () {
      if (!table.view.length || !box.clientWidth) return;
      requestAnimationFrame(function () { if (!fitted) { fitted = true; cols.fit('amount'); } room(); });
    }).observe(box);
  }
  function rows() {
    return S.snap.invoices.map(function (i) {
      return { id: i.id, vendor: i.vendor, number: i.number, amount: i.amount, currency: i.currency, step: i.next_step, waiting: i.waiting_on, days: i.days, prpo: i.prpo, company: i.company, stage: i.stage, twin: !!S.twins(i.id).length,
        hay: [i.vendor, i.number, i.company, i.vendor_id, i.requestor, i.prpo, i.description, AP.plain(i.amount), AP.money(i.amount, i.currency), i.waiting_on, i.flags.join(' ')].join(' ') };
    }).sort(function (a, b) { return (b.days == null ? -1 : b.days) - (a.days == null ? -1 : a.days); });
  }
  function totals(k) {
    var by = {}, n = 0;
    S.snap.invoices.forEach(function (i) { if (i.stage !== k) return; n++; by[i.currency] = (by[i.currency] || 0) + i.amount; });
    return { n: n, money: Object.keys(by).sort(function (a, b) { return b === 'USD' ? 1 : a === 'USD' ? -1 : 0; }).map(function (c) { return AP.short(by[c], c); }) };
  }
  function strip() {
    var most = Math.max.apply(null, [1].concat(S.OPEN.map(function (k) { return totals(k).n; })));
    var el = AP.$('stages'), had = el.contains(document.activeElement) && document.activeElement.value;
    AP.draw(el, h`${S.OPEN.concat(['paid']).map(function (k) {
      var t = totals(k);
      return h`<button class="am-stage" type="button" value="${k}" aria-pressed="${k === stage}" data-you="${k === 'ready' || k === 'to_pay'}" style="--am-part: ${k === 'paid' ? 0 : (t.n / most).toFixed(3)}">${k === 'paid' || !t.n ? '' : h`<i></i>`}<span>${S.STAGE[k]}</span><b>${t.n.toLocaleString('en-US')}</b><span class="am-muted">${k === 'paid' ? 'This year' : t.money.length ? t.money.map(function (m, n) { return h`${n ? ' ' : ''}<span>${n ? '+ ' : ''}${m}</span>`; }) : 'None'}</span></button>`;
    })}`);
    if (had) { var b = el.querySelector('[value="' + had + '"]'); if (b) b.focus(); }
  }
  function apply() {
    if (!S.snap || !table) return;
    var hit = AP.matcher(find.value), asked = !!find.value.trim(), n, st = AP.$('invoices-states');
    table.filter(function (r) { return twice ? r.twin && (!asked || hit(r.hay)) : (stage ? r.stage === stage : asked || S.OPEN.indexOf(r.stage) >= 0) && (!asked || hit(r.hay)); });
    table.group(group || null);
    n = table.view.length;
    S4.states.set(st, !S.snap.invoices.length ? 'empty' : n ? 'ready' : 'no-results');
    AP.$('invoices-count').textContent = AP.n(n, 'invoice') + (twice ? ' entered more than once' : stage ? '' : asked ? ', paid ones too' : ' open');
  }
  function twins() {
    var n = S.twins().length, el = AP.$('invoices-twins'); if (!n) twice = false;
    AP.draw(el, n ? h`<button class="s4-chip" data-type="filter" type="button" aria-pressed="${twice}">${AP.icon('warning')}${AP.n(n, 'Possible Duplicate')}</button>` : h``);
  }
  AP.$('invoices-twins').addEventListener('click', function (e) { if (!e.target.closest('button')) return; twice = !twice; if (twice) stage = ''; AP.$('invoices-twins')._apHtml = null; twins(); strip(); apply(); });
  function render() { build(); twins(); strip(); table.setRows(rows()); apply(); }
  AP.$('stages').addEventListener('click', function (e) { var b = e.target.closest('.am-stage'); if (!b) return; stage = stage === b.value ? '' : b.value; twice = false; twins(); strip(); apply(); });
  find.addEventListener('input', apply);
  AP.$('invoices-clear').addEventListener('click', function () { find.value = ''; stage = ''; twice = false; twins(); strip(); apply(); });
  AP.$('invoices-group').addEventListener('click', function (e) { var b = e.target.closest('[value]'); if (b) { group = b.value; if (table) table.sort(null); apply(); } });
  AP.invoicesView = {
    ids: function () { return table ? table.view.map(function (n) { return table.rows[n].id; }) : []; },
    show: function (k, q) { AP.go('invoices'); stage = k || ''; twice = false; twins(); find.value = q || ''; strip(); apply(); },
    search: function () {
      var view = find.closest('.s4-view'), to = function () { find.focus(); find.select(); };
      /* Orion puts the focus on a screen once it has come in: it goes on to the field from there */
      if (view.hidden) view.addEventListener('focus', to, { once: true });
      AP.go('invoices'); if (!view.hidden) to();
    }
  };
  AP.on('data', render);

  /* ---------- one invoice ---------- */
  var page = document.querySelector('[data-page="invoice"]'), at = null, side = P.side(AP.$('invoice-side'));
  function draw() {
    var i = at && S.inv[at]; if (!i) return;
    var twin = S.twins(at);
    var pend = S.pending().filter(function (c) { return c.invoice_id === at; }), share = S.snap.shared.filter(function (s) { return s.invoice_id === at; })[0], file = S.files().filter(function (f) { return f.invoice_id === at; });
    AP.draw(AP.$('invoice-work'), h`
      <header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${i.vendor}</h2><p class="am-muted">${i.description || 'No description'}</p></div>${P.pdfButton(i.file_id)}</header>
      <section class="s4-pane" aria-label="How far it is">
        <div class="am-line"><div class="am-hero am-grow"><b>${S.amount(i)}</b><span>Invoice ${i.number}</span></div>${AP.status(S.STAGE[i.stage], i.stage === 'paid' ? 'success' : i.waiting_on === 'You' ? 'info' : '')}</div>
        ${P.road(i)}
        ${i.next_step ? h`<p class="am-next">${AP.icon('forward')}<span>${i.next_step}${i.waiting_on && i.next_step.indexOf(i.waiting_on) < 0 ? h`. Waiting on ${i.waiting_on === 'You' ? 'you' : i.waiting_on}` : ''}${i.days != null ? ', ' + AP.n(i.days, 'day') + ' so far' : ''}.</span></p>` : ''}
        ${i.flags.length ? h`<div class="s4-row">${i.flags.map(function (f) { return AP.status(f, 'warning'); })}</div>` : ''}
      </section>
      ${twin.map(function (d) { return P.twins(d, at); })}
      ${pend.length || share || file.length ? h`<section class="s4-pane" aria-label="To do"><h3 class="s4-pane-title">To Do</h3><ul class="s4-list" data-style="segmented">
        ${pend.map(function (c) { return h`<li><button class="s4-list-item" type="button" data-to-today="${i.id}">${AP.icon('inbox')}<span class="s4-list-content"><span class="s4-list-headline">${c.title}</span><span class="s4-list-supporting">Change ${c.field} to ${c.to}</span></span>${AP.icon('chevron-right')}</button></li>`; })}
        ${share && S.owing(share).length ? h`<li><button class="s4-list-item" type="button" data-to-shared="${i.id}">${AP.icon('people')}<span class="s4-list-content"><span class="s4-list-headline">${AP.n(S.owing(share).length, 'Person', 'People')} Still to Post a GR</span><span class="s4-list-supporting">Shared by ${share.shares.length}</span></span>${AP.icon('chevron-right')}</button></li>` : ''}
        ${file.map(function (f) { return h`<li><button class="s4-list-item" type="button" data-go="files">${AP.icon('folder')}<span class="s4-list-content"><span class="s4-list-headline">${f.title}</span><span class="s4-list-supporting">${f.what_to_do}</span></span>${AP.icon('chevron-right')}</button></li>`; })}</ul></section>` : ''}
      ${i.stage !== 'paid' && i.prpo !== 'N/A' ? h`<section class="s4-pane" aria-label="Match"><h3 class="s4-pane-title">Invoice, PO and GR</h3>${P.match(i, null)}</section>` : ''}
      ${i.findings.length || i.notes ? h`<section class="s4-pane" aria-label="Notes"><h3 class="s4-pane-title">Notes</h3>${i.notes ? h`<p>${i.notes}</p>` : ''}${i.findings.map(function (f) { return h`<p>${f}</p>`; })}</section>` : ''}
      ${i.po_numbers.map(function (n) { return P.po(n, i.id); })}
      <section class="s4-pane" aria-label="In the tracker"><h3 class="s4-pane-title">In the Tracker</h3><dl class="am-facts">${P.fact('Row', String(i.row))}${P.fact('Company', i.company)}${P.fact('PR/PO', i.prpo)}${P.fact('GR', i.gr)}${P.fact('Requestor', i.requestor)}${P.fact('Before Tax', Math.abs(i.net - i.amount) > 0.005 ? AP.money(i.net, i.currency) : '')}${P.fact('Received', AP.date(i.received) || 'No date')}${P.fact('Recorded', AP.date(i.date_recorded))}${P.fact('Paid', AP.date(i.payment_date))}${P.fact('Paid By', i.paid_by)}</dl></section>`);
    side(P.copies(i), i.file_id);
  }
  page.addEventListener('s4-open', function (e) {
    if (e.target !== page) return; if (!e.detail.id || (S.snap && !S.inv[e.detail.id])) return e.preventDefault();
    at = e.detail.id; page.dataset.title = 'Invoice ' + at.split('|')[0]; draw(); AP.$('invoice-work').scrollTop = 0;
  });
  AP.on('data', draw);
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-to-today], [data-to-shared], [data-go]'); if (!b) return;
    if (b.dataset.toToday) AP.today.open(b.dataset.toToday); else if (b.dataset.toShared) AP.sharedView.open(b.dataset.toShared); else AP.go(b.dataset.go);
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
