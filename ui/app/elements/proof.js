/* AP.proof: the pieces of evidence, drawn the same on every screen. The app's own signature pieces live here:
     change what the tracker says now, and the new value
     match  invoice, PO and GR side by side, and whether each pair agrees
     fuel   a PO's money, used up from the left; what does not fit runs past its end
     road   how far an invoice is, from PO to paid
     twins  the tracker rows that look like one invoice, side by side
     seam   two halves of one shape, what is and what should be, with an arrow on the seam
   The joined two-tone shape means one thing: this value becomes that one. Only change and seam wear it. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store;
  var P = AP.proof = {};
  function sentence(t) { return t ? h`<p>${t}${/[.?!]$/.test(t) ? '' : '.'}</p>` : ''; }
  function sum(list, by) { return Math.round(list.reduce(function (a, x) { return a + x[by]; }, 0) * 100) / 100; }
  P.fact = function (label, value) { return value ? h`<div><dt>${label}</dt><dd>${value}</dd></div>` : ''; };

  /* ---------- the change: what it says now, and the value to put there, ready to copy ---------- */
  function breaks(v) { return String(v).split('/').map(function (p, i) { return h`${i ? h`/<wbr>` : ''}${p}`; }); }
  P.change = function (list, active) {
    return h`<div class="am-changes">${list.map(function (c) {
      return h`<div class="am-change" data-on="${c === active}" data-long="${(c.now || '').length + c.to.length > 24}" role="group" aria-label="${c.field}, from ${c.now || 'empty'} to ${c.to}"><span class="am-change-label">${c.field}</span>
        <span class="am-change-now">${c.now ? breaks(c.now) : 'Empty'}</span><span class="am-change-arrow">${AP.icon('forward')}</span>
        <button class="s4-copy am-change-new" type="button" data-copy-value="${c.to}"><span class="s4-copy-label s4-visually-hidden">New ${c.field}</span><span class="s4-copy-value">${breaks(c.to)}</span></button></div>`;
    })}</div>`;
  };

  /* ---------- a name or a folder: what it is now over what it should be ---------- */
  P.seam = function (a, was, b, will) {
    return h`<dl class="am-seam"><div><dt>${a}</dt><dd>${was}</dd></div>${b ? h`<span class="am-seam-joint" aria-hidden="true">${AP.icon('chevron-down')}</span><div data-new><dt>${b}</dt><dd>${will}</dd></div>` : ''}</dl>`;
  };

  /* ---------- the same invoice twice: its rows side by side, and only what differs is marked ---------- */
  P.twins = function (d, at) {
    var rows = d.invoice_ids.map(function (id) { return S.inv[id]; }).filter(Boolean);
    /* two payment dates can be one SAP invoice typed twice: say what the tracker shows, never that money left twice */
    var paid = rows.filter(function (i) { return i.payment_date; }).length, says = d.paid_twice ? (paid === rows.length ? paid === 2 ? 'Both' : 'All ' + paid : paid) + ' rows are marked paid. Check SAP for one payment or two.' : d.detail;
    function got(i) { return i.received ? 'Received ' + AP.date(i.received) : 'No received date'; }
    function paidOn(i) { return i.payment_date ? 'Paid ' + AP.date(i.payment_date) : S.STAGE[i.stage]; }
    function tell(say, i) { return rows.every(function (r) { return say(r) === say(rows[0]); }) ? say(i) : h`<mark class="am-diff">${say(i)}</mark>`; }
    return h`<section class="s4-pane am-act" aria-label="Possible duplicate, ${d.vendor} ${d.number}">
      <div class="am-line"><div class="am-grow"><h3 class="s4-title-large">In the Tracker ${rows.length === 2 ? 'Twice' : rows.length + ' Times'}</h3><p class="am-muted">${at ? '' : h`${d.vendor}, invoice ${d.number}. `}${says}${d.same_amount ? '' : ' The amounts differ.'}</p></div>${d.paid_twice ? AP.status('Check SAP', 'warning') : d.open ? AP.status('Check Before Paying', 'warning') : AP.status('Check', 'warning')}</div>
      <div class="am-twins">${rows.map(function (i) {
        return h`<div class="am-twin" role="group" aria-label="Row ${i.row}">
          <span class="am-twin-row">${i.id === at ? 'This one, row ' : 'Row '}${i.row}</span><b>${tell(S.amount, i)}</b><span>${tell(got, i)}</span><span>${tell(paidOn, i)}</span>
          <div class="s4-row"><button class="s4-button" data-size="xs" data-variant="tonal" data-color="neutral" type="button" data-to-row="${i.id}">Go to Cell</button>${i.id === at ? '' : h`<button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-page-open="invoice" data-page-id="${i.id}">Open</button>`}</div></div>`;
      })}</div>
      <div class="s4-row"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-not-twins="${d.key}">Not a Duplicate</button></div></section>`;
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-to-row], [data-not-twins]'); if (!b) return;
    if (b.dataset.toRow) {
      AP.api.go_to_cell(b.dataset.toRow, 'PR/PO').then(function (r) {
        if (!AP.isError(r)) return AP.say(r.hidden ? r.message || 'A filter hides that row in Excel.' : 'Excel is at ' + r.cell + '.');
        if (r.error.code === 'tracker_not_open') return AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker);
        AP.say(r.error.message);
      });
    } else {
      var key = b.dataset.notTwins, before = S.marks[key];
      S.mark(key, 'wrong').then(function (ok) { if (ok) AP.say(key.split('|')[0] + ': not a duplicate', 'Undo', function () { S.unmark(key, before); }); });
    }
  });

  /* ---------- three-way match ---------- */
  var LINK = { ok: 'tick', check: 'warning', wrong: 'error', open: 'minus' };
  function link(state, word) { return h`<li class="am-match-link" data-state="${state}"><span class="am-dot">${AP.icon(LINK[state])}</span><span>${word}</span></li>`; }
  function node(label, value, sub, off) { return h`<li class="am-match-node" data-off="${!!off}"><span>${label}</span><b>${value}</b><span>${sub}</span></li>`; }
  P.match = function (i, c, grToo) {
    var nos = c && c.field === 'PR/PO' ? c.po_numbers : c && c.po_numbers.length ? c.po_numbers : i.po_numbers;
    var pos = nos.map(function (n) { return S.po[n]; }).filter(Boolean), pr = nos.map(function (n) { return S.pr[n]; }).filter(Boolean)[0];
    if (i.prpo === 'N/A') return '';
    if (pos.length) nos = pos.map(function (p) { return p.number; });
    var docs = [].concat.apply([], pos.map(function (p) { return p.grs.filter(function (g) { return g.counts_for === i.id || (c && c.gr_docs.indexOf(g.doc) >= 0); }); }));
    var taxed = Math.abs(i.amount - i.net) > 0.005, cur = i.currency, a, b, guess = c && !c.sure;
    if (!nos.length) a = ['open', 'No PO yet'];
    else if (pr && !pos.length) a = [guess ? 'check' : 'open', guess ? 'A guess' : 'Still a PR'];
    else if (!pos.length) a = ['wrong', 'Not in SAP'];
    else if (pos.some(function (p) { return !p.usable; })) a = ['open', 'In approval'];
    else if (guess && c.field === 'PR/PO') a = ['check', 'A guess'];
    else if (pos.some(function (p) { return S.shortFor(p, i, c); })) a = ['check', 'PO short'];
    else a = ['ok', 'Fits'];
    var gr = c && c.field === 'GR' ? c.to : grToo ? grToo.to : i.gr;
    if (!docs.length) b = gr === 'Yes' ? ['ok', 'Marked Yes'] : ['open', 'No GR yet'];
    else if (guess && c.field === 'GR') b = ['check', 'A guess'];
    else b = gr === 'Yes' ? ['ok', 'Covers it'] : ['check', gr === 'Partial' ? 'Covers part' : 'Tracker says ' + (gr || 'nothing')];
    return h`<ol class="am-match" aria-label="Invoice, PO and GR">
      ${node('Invoice', AP.money(i.net, cur), i.number + (taxed ? ', before tax' : ''))}${link(a[0], a[1])}
      ${node(pr && !pos.length ? 'PR' : pos.length > 1 ? pos.length + ' POs, Left' : 'PO, Left', pos.length ? AP.money(sum(pos, 'left'), pos[0].currency) : pr ? AP.money(pr.value, pr.currency) : 'None', nos.join(', ') || 'Nobody has sent one', !pos.length && !pr)}${link(b[0], b[1])}
      ${node(docs.length > 1 ? docs.length + ' GRs' : 'GR', docs.length ? AP.money(sum(docs, 'amount'), docs[0].currency) : 'None', docs.length ? docs[docs.length > 1 ? 0 : 0].posted_by : 'Nothing posted', !docs.length)}
    </ol>`;
  };

  /* what was compared, one line each */
  var RESULT = { ok: ['tick', 'Matches'], check: ['warning', 'Check'], wrong: ['error', 'Different'] };
  P.checks = function (c) {
    if (!c.checks.length) return '';
    return h`<table class="am-checks"><thead><tr><th scope="col"><span class="s4-visually-hidden">Check</span></th><th scope="col">On the Invoice</th><th scope="col">In SAP</th><th scope="col"><span class="s4-visually-hidden">Result</span></th></tr></thead><tbody>
      ${c.checks.map(function (x) {
        return h`<tr data-result="${x.result}"><th scope="row">${x.label}</th><td>${x.invoice}</td><td>${x.sap}${x.note ? h`<small>${x.note}</small>` : ''}</td><td><span class="am-result">${AP.icon(RESULT[x.result][0])}<span class="${x.result === 'ok' ? 's4-visually-hidden' : ''}">${RESULT[x.result][1]}</span></span></td></tr>`;
      })}</tbody></table>
      ${c.printed ? h`<p class="am-printed">Printed on the PDF: <q>${c.printed}</q></p>` : ''}`;
  };

  /* ---------- a purchase order's money ---------- */
  P.fuel = function (p, mine) {
    var wait = sum(p.queue, 'amount'), over = Math.max(0, Math.round((p.invoiced + wait - p.value) * 100) / 100), all = Math.max(p.value, p.invoiced + wait);
    if (!(all > 0)) return '';
    var m = function (n) { return AP.money(n, p.currency); }, pc = function (n) { return Math.max(0, n / all * 100).toFixed(2) + '%'; };
    var parts = [['used', 'Invoiced', p.invoiced], ['wait', 'Waiting', wait], over ? ['over', 'Short', over] : ['left', 'Left', p.value - p.invoiced - wait]].filter(function (x) { return x[2] > 0.004; });
    return h`<div class="am-fuel" role="img" aria-label="${parts.map(function (x) { return x[1] + ' ' + m(x[2]); }).join(', ')}">
        <div class="am-fuel-bar"><i data-part="left" style="inline-size: ${pc(p.value)}"></i>
          <div class="am-fuel-run">${p.invoiced > 0 ? h`<i data-part="used" style="inline-size: ${pc(p.invoiced)}"></i>` : ''}${p.queue.map(function (q) { return h`<i data-part="wait" data-mine="${q.invoice_id === mine}" style="inline-size: ${pc(q.amount)}"></i>`; })}</div>
          ${over ? h`<i data-part="over" style="inline-size: ${pc(over)}"></i>` : ''}</div>
        ${over ? h`<span class="am-fuel-end" style="inset-inline-start: ${pc(p.value)}">PO ends</span>` : ''}</div>
      <ul class="am-legend">${parts.map(function (x) { return h`<li data-part="${x[0]}"><span>${x[1]}</span> <b>${m(x[2])}</b></li>`; })}</ul>`;
  };
  P.headline = function (p) {
    var gap = S.short(p);
    if (gap) return [AP.money(gap, p.currency), p.left_after < 0 ? 'PO Short, Needs Another PO' : 'PO Short for the GRs Still to Post', 'error'];
    if (p.lane === 'short') return [AP.money(p.left_after, p.currency), 'Left, Not Enough', 'error'];
    return [AP.money(p.left_after, p.currency), p.queue.length ? 'Left After the Waiting Invoices' : 'Left', ''];
  };
  /* the headline already says how much is short: keep only what the note adds ("On the way: …") */
  function rest(note) { return note.replace(/^(\S+ short for the (invoices waiting on it|GRs still to post)|Needs another PO)\.?\s*/i, ''); }
  function tone(p) { return p.usable && p.lane !== 'closed_wbs' ? '' : 'warning'; }

  /* the reference once, then what the GR is for. The label is "77120, waiting", or words alone ("Not used yet"): its number
     is left out when the reference already says it ("INV#77120") */
  function used(ref, label) {
    var k = label.indexOf(', '), no = k > 0 ? label.slice(0, k) : '', bare = function (t) { return t.replace(/[^a-z0-9]/gi, '').toUpperCase(); };
    if (!no) return label ? ref + ', ' + label.charAt(0).toLowerCase() + label.slice(1) : ref;
    return bare(no) && bare(ref).slice(-bare(no).length) === bare(no) ? ref + label.slice(k) : ref + ', for ' + label;
  }
  /* every GR on it: which invoice each one is for. mark: the documents that settle the open change */
  P.grs = function (grs, invoiceId, mark, certain) {
    var doc = function (d) { return d.replace(/^\d{4}\//, ''); };      /* SAP's year in front is not part of the number */
    if (!grs.length) return h`<p class="am-muted">No GR on this PO yet.</p>`;
    mark = mark || [];
    return h`<div class="s4-table-wrap am-table" data-layout="scroll"><table class="s4-table" data-copy-cells><thead><tr>
      <th scope="col">GR</th><th scope="col">Posted</th><th scope="col">Reference</th><th scope="col" class="s4-num">Amount</th></tr></thead><tbody>
      ${grs.map(function (g) {
        var sure = !!invoiceId && g.counts_for === invoiceId, mine = sure || mark.indexOf(g.doc) >= 0;
        var ref = g.reference || 'Blank', what = sure ? ref + ', this invoice' : mine ? ref + (certain ? ', used for this invoice' : ', maybe this invoice') : used(ref, g.counts_label);
        return h`<tr data-mine="${mine}"><td data-copy-value="${doc(g.doc)}">${doc(g.doc)}</td><td data-copy-value="${AP.date(g.date)}">${AP.date(g.date)}<small>${g.posted_by}</small></td><td data-copy-value="${g.reference}">${what}</td><td class="s4-num" data-copy-value="${AP.plain(g.amount)}">${AP.money(g.amount, g.currency)}</td></tr>`;
      })}</tbody></table></div>`;
  };

  /* beside a change: just enough of the PO to believe it */
  P.po = function (no, invoiceId, mark, certain) {
    var p = S.po[no], pr = S.pr[no];
    if (pr) return h`<section class="s4-pane" aria-label="PR ${no}"><div class="am-line"><h3 class="s4-pane-title am-grow">${AP.link('order', no, 'PR ' + no)}</h3>${AP.status(pr.status)}</div>
      <p>${pr.text}</p><dl class="am-facts">${P.fact('Value', AP.money(pr.value, pr.currency))}${P.fact('Vendor', pr.vendor || 'Not assigned yet')}${P.fact('Owner', pr.owner)}</dl></section>`;
    if (!p) return h`<section class="s4-pane" aria-label="PO ${no}"><h3 class="s4-pane-title">PO ${no}</h3><p class="am-muted">This number is not in the SAP exports.</p></section>`;
    return h`<section class="s4-pane" aria-label="PO ${no}">
      <div class="am-line"><div class="am-grow"><h3 class="s4-pane-title">${AP.link('order', no, 'PO ' + no)}</h3><p class="am-muted">${p.text}</p></div>${AP.status(p.status, tone(p))}</div>
      ${P.fuel(p, invoiceId)}${P.grs(p.grs, invoiceId, mark, certain)}</section>`;
  };

  /* the whole PO or PR: its page, and the pane beside the list */
  P.order = function (no) {
    var p = S.po[no], pr = S.pr[no];
    if (pr) return P.request(pr);
    if (!p) return AP.empty('cart', 'Not in the SAP Exports', 'PO ' + no + ' was not in the newest files. Check the number in the tracker.');
    var head = P.headline(p), left = p.left, lane = S.LANES.filter(function (l) { return l[0] === p.lane; })[0][1];
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${p.vendor || 'No Vendor Yet'}</h2>
        <p class="am-muted">${p.text}</p></div>${p.lane === 'ok' ? AP.status(p.status, tone(p)) : AP.status(p.usable ? lane : p.status, p.lane === 'short' ? 'error' : 'warning')}</header>
      <section class="s4-pane" aria-label="How much is left">
        <div class="am-hero" data-tone="${head[2]}"><b>${head[0]}</b><span>${head[1]}</span></div>
        ${P.fuel(p)}${sentence(S.short(p) ? rest(p.note) : p.note)}
        <div class="am-copies">${AP.copy('PO', p.number)}${AP.copy('Vendor ID', p.vendor_id)}${p.coding ? AP.copy('Coding', p.coding) : ''}</div>
        <dl class="am-facts">${P.fact('PO Value', AP.money(p.value, p.currency))}${P.fact('Received', AP.money(p.received, p.currency))}${P.fact('Received, Not Invoiced', p.open_gr ? AP.money(p.open_gr, p.currency) : '')}${P.fact('Posts the GR', p.owner)}${P.fact('Company', p.company)}${P.fact('Delivery Date', AP.date(p.delivery_date))}</dl>
      </section>
      <section class="s4-pane" aria-label="Invoices waiting on it"><h3 class="s4-pane-title">Invoices Waiting on It</h3>
        ${p.queue.length ? h`<div class="s4-table-wrap am-table" data-layout="scroll"><table class="s4-table"><thead><tr><th scope="col">Invoice</th><th scope="col">Received</th><th scope="col">GR</th><th scope="col" class="s4-num">${p.currency === 'CAD' ? 'Before Tax' : 'Amount'}</th><th scope="col" class="s4-num">Then Left</th></tr></thead><tbody>
          ${p.queue.map(function (q) {
            var i = S.inv[q.invoice_id]; left = Math.round((left - q.amount) * 100) / 100;
            return h`<tr><td>${i ? AP.link('invoice', i.id, i.number) : q.invoice_id}</td><td>${i ? AP.date(i.received) || 'No date' : ''}</td><td>${i ? i.gr : ''}</td><td class="s4-num">${AP.money(q.amount, p.currency)}</td><td class="s4-num">${left < 0 ? h`<span class="am-short">${AP.money(-left, p.currency)} short</span>` : AP.money(left, p.currency)}</td></tr>`;
          })}</tbody></table></div>` : h`<p class="am-muted">No open invoice is waiting on this PO.</p>`}</section>
      <section class="s4-pane" aria-label="GRs"><h3 class="s4-pane-title">Every GR on It</h3>${P.grs(p.grs)}</section>`;
  };
  P.request = function (p) {
    var waits = p.invoice_ids.concat(p.suggested_for).map(function (id) { return S.inv[id]; }).filter(Boolean);
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${p.vendor || 'No Vendor Yet'}</h2><p class="am-muted">${p.text}</p></div>${AP.status(p.to_convert ? 'Convert to a PO' : p.status, p.to_convert || !p.approved ? 'warning' : '')}</header>
      <section class="s4-pane" aria-label="The PR">
        <div class="am-hero"><b>${AP.money(p.value, p.currency)}</b><span>${p.approved ? 'Approved' : 'Waiting for Approval'}</span></div>
        ${p.to_convert ? h`<p>This PR is approved, but nobody has made it a PO yet.</p>` : p.po ? h`<p>It became ${AP.link('order', p.po, 'PO ' + p.po)}.</p>` : ''}${sentence(p.note)}
        <div class="am-copies">${AP.copy('PR', p.number)}</div>
        <dl class="am-facts">${P.fact('Owner', p.owner)}${P.fact('Company', p.company)}${P.fact('Delivery Date', AP.date(p.delivery_date))}</dl></section>
      ${waits.length ? h`<section class="s4-pane" aria-label="Invoices for it"><h3 class="s4-pane-title">Invoices for It</h3><ul class="s4-list" data-style="segmented">${waits.map(function (i) {
        return h`<li><button class="s4-list-item" type="button" data-page-open="invoice" data-page-id="${i.id}"><span class="s4-list-content"><span class="s4-list-headline">${i.vendor}</span><span class="s4-list-supporting">${i.number}${p.suggested_for.indexOf(i.id) >= 0 ? ', a suggestion' : ''}</span></span><span class="s4-list-trailing"><span class="s4-list-amount">${S.amount(i)}</span></span></button></li>`;
      })}</ul></section>` : ''}`;
  };

  /* ---------- an invoice ---------- */
  P.under = function (i, people) { /* people: who has a part of a shared invoice, when the tracker names others too */
    var who = people || i.requestor.split(/\s*[,;]\s*/).filter(Boolean);
    return h`Invoice ${AP.link('invoice', i.id, i.number)}, ${i.received ? 'received ' + AP.date(i.received) : i.invoice_date ? 'dated ' + AP.date(i.invoice_date) : 'no date'}, company ${i.company}${who.length > 2 ? h`, <span data-tooltip="${who.join(', ')}">${who.length} people</span>` : who.length ? ', ' + who.join(', ') : ''}`;
  };
  P.copies = function (i) {
    return h`<div class="am-copies">${AP.copy('Invoice Number', i.number)}${AP.copy('Amount', S.amount(i), AP.plain(i.amount))}${i.invoice_date ? AP.copy('Invoice Date', AP.date(i.invoice_date)) : ''}${i.vendor_id ? AP.copy('Vendor ID', i.vendor_id) : ''}</div>`;
  };
  /* the side column: the values people paste, then the PDF. The viewer outlives redraws; it loads when the column shows */
  P.side = function (el) {
    el.innerHTML = '<div class="am-side-top"></div><div class="am-side-pdf"></div><div class="am-side-none" hidden></div>';
    var top = el.children[0], box = el.children[1], none = el.children[2], view = null, timer = 0, want = null;
    function load() { if (want && box.getClientRects().length) { view = view || AP.viewer.mount(box); view.load(want.id, want.find); } }
    new ResizeObserver(load).observe(el);
    return function (html, fileId, find, missing) {
      AP.draw(top, html);
      want = fileId ? { id: fileId, find: find || '' } : null;
      box.hidden = !fileId; none.hidden = !!fileId;
      if (!fileId) AP.draw(none, AP.empty('document', 'PDF Not Found', missing || 'AP looked in the invoice folders and did not find it.'));
      clearTimeout(timer); timer = setTimeout(load, 120);      /* holding Down through the list loads only where you stop */
    };
  };
  /* on a narrow window the PDF is a page of its own */
  P.pdfButton = function (fileId) { return fileId ? h`<button class="s4-button am-narrow" data-variant="tonal" data-color="neutral" type="button" data-page-open="pdf" data-page-id="${fileId}">${AP.icon('document')}View PDF</button>` : ''; };

  P.road = function (i) {
    var at = { no_po: 0, approval: 1, waiting_gr: 2, ready: 3, to_pay: 4, paid: 5 }[i.stage];
    if (at == null) return '';
    return h`<ol class="am-road" aria-label="How far it is">${['PO Found', 'PO Approved', 'GR Posted', 'Recorded', 'Paid'].map(function (s, n) {
      return h`<li data-state="${n < at ? 'done' : n === at ? 'here' : ''}" aria-current="${n === at ? 'step' : 'false'}"><i></i><span>${s}</span></li>`;
    })}</ol>`;
  };
})();
