/* AP.proof: the pieces of evidence, drawn the same on every screen:
     becomes what a value is now, an arrow, and the new value to copy (a cell, a folder, a file's name)
     match   invoice, PO and GR side by side, and whether each pair agrees
     fuel    a PO's money: invoiced, waiting, left or not covered
     order   one PO or PR explained in full
     road    how far an invoice is, from PO to paid
     twins   the tracker rows that look like one invoice, side by side */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store;
  var P = AP.proof = {};
  function sentence(t) { return t ? h`<p>${t}${/[.?!]$/.test(t) ? '' : '.'}</p>` : ''; }
  function sum(list, by) { return Math.round(list.reduce(function (a, x) { return a + x[by]; }, 0) * 100) / 100; }
  P.fact = function (label, value) { return value ? h`<div><dt>${label}</dt><dd>${value}</dd></div>` : ''; };

  /* ---------- one value becomes another ---------- */
  function breaks(v) { return String(v).split('/').map(function (p, i) { return h`${i ? h`/<wbr>` : ''}${p}`; }); }
  /* x: { label, was, will, paste, tip, line }. was and will may be h`...` with what differs marked. stack: under each other, for
     a value as long as a file's name */
  P.becomes = function (x, stack) {
    return h`<div class="am-becomes" data-stack="${!!stack}"${x.line == null ? '' : h` data-line="${x.line}"`} role="group" aria-label="${x.label}">
      <div class="am-was"><span>${x.label}</span><span>${x.was}</span></div>${AP.icon('forward')}
      <button class="s4-copy" type="button" data-copy-value="${x.paste}"${x.tip ? h` data-tooltip="${x.tip}"` : ''}><span class="s4-copy-label s4-visually-hidden">New ${x.label}</span><span class="s4-copy-value">${x.will}</span></button></div>`;
  };
  P.cell = function (c, i) { return (c.column || (c.field === 'GR' ? 'O' : 'N')) + i.row; };
  P.changes = function (list, i) {
    return h`<div class="am-changes" data-many="${list.length > 1}">${list.map(function (c, k) {
      return P.becomes({ label: c.field + (list.length > 1 ? ', ' + P.cell(c, i) : ''), was: c.now ? breaks(c.now) : 'Empty', will: breaks(c.to), paste: c.to, line: k });
    })}</div>`;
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
      AP.api.go_to_cell(b.dataset.toRow, b.dataset.toField || 'PR/PO').then(function (r) {
        if (!AP.isError(r)) return AP.say(r.hidden ? r.message || 'A filter hides that row in Excel.' : 'Excel is at ' + r.cell + '.' + (r.cleared ? ' AP cleared the filter.' : ''));
        if (r.error.code === 'tracker_not_open') return AP.say('The tracker is not open.', 'Open Tracker', AP.openTracker);
        AP.say(r.error.message);
      });
    } else {
      var key = b.dataset.notTwins;
      S.mark(key, 'wrong').then(function (act) { if (act) AP.say(key.split('|')[0] + ': not a duplicate', 'Undo', function () { S.undo(act); }); });
    }
  });

  /* ---------- three-way match ---------- */
  var LINK = { ok: 'tick', check: 'warning', wrong: 'error', open: 'minus' };
  function link(state, word) { return h`<li class="am-match-link" data-state="${state}"><span class="am-joint">${AP.icon(LINK[state])}</span><span>${word}</span></li>`; }
  /* a sum for each currency */
  function money(list, by) { return list.map(function (x) { return x.currency; }).filter(function (c, k, a) { return a.indexOf(c) === k; }).map(function (c) { return AP.money(sum(list.filter(function (x) { return x.currency === c; }), by), c); }).join(' + '); }
  function node(label, value, sub, off) { return h`<li class="am-match-node" data-off="${!!off}"><span>${label}</span><b>${value}</b><span>${sub}</span></li>`; }
  P.match = function (i, c, grToo) {
    var nos = c && c.field === 'PR/PO' ? c.po_numbers : c && c.po_numbers.length ? c.po_numbers : i.po_numbers;
    var pos = nos.map(function (n) { return S.po[n]; }).filter(Boolean), pr = nos.map(function (n) { return S.pr[n]; }).filter(Boolean)[0];
    if (i.prpo === 'N/A') return '';
    if (pos.length) nos = pos.map(function (p) { return p.number; });
    var docs = [].concat.apply([], pos.map(function (p) { return p.grs.filter(function (g) { return g.counts_for === i.id || (c && c.gr_docs.indexOf(g.doc) >= 0); }); }));
    var taxed = Math.abs(i.amount - i.net) > 0.005, cur = i.currency, a, b, guess = c && !c.sure;
    if (!nos.length) a = ['open', 'No PO yet'];
    else if (pr && !pos.length) a = [guess ? 'check' : 'open', guess ? 'Suggested' : 'Still a PR'];
    else if (!pos.length) a = ['wrong', 'Not in SAP'];
    else if (pos.some(function (p) { return !p.usable; })) a = ['open', 'In approval'];
    else if (guess && c.field === 'PR/PO') a = ['check', 'Suggested'];
    else if (pos.some(function (p) { return S.shortFor(p, i, c); })) a = ['check', 'PO short'];
    else a = ['ok', 'Fits'];
    var gr = c && c.field === 'GR' ? c.to : grToo ? grToo.to : i.gr;
    if (!docs.length) b = gr === 'Yes' ? ['ok', 'Marked Yes'] : ['open', 'No GR yet'];
    else if (guess && c.field === 'GR') b = ['check', 'Suggested'];
    else b = gr === 'Yes' ? ['ok', 'Covered'] : ['check', gr === 'Partial' ? 'Partly covered' : 'Tracker says ' + (gr || 'nothing')];
    return h`<ol class="am-match" aria-label="Invoice, PO and GR">
      ${node('Invoice', AP.money(i.net, cur), i.number + (taxed ? ', before tax' : ''))}${link(a[0], a[1])}
      ${node(pr && !pos.length ? 'PR' : pos.length > 1 ? pos.length + ' POs, Left' : 'PO, Left', pos.length ? money(pos, 'left') : pr ? AP.money(pr.value, pr.currency) : 'None', nos.join(', ') || 'Not provided', !pos.length && !pr)}${link(b[0], b[1])}
      ${node(docs.length > 1 ? docs.length + ' GRs' : 'GR', docs.length ? money(docs, 'amount') : 'None', docs.length ? docs[0].posted_by : 'Nothing posted', !docs.length)}
    </ol>`;
  };

  /* what was compared, one line each */
  var RESULT = { ok: ['tick', 'Matches'], check: ['warning', 'Check'], wrong: ['error', 'Different'] };
  P.checks = function (c, heads) {
    if (!c.checks.length) return '';
    return h`<table class="am-checks"><thead><tr><th scope="col"><span class="s4-visually-hidden">Check</span></th><th scope="col">${heads ? heads[0] : 'On the Invoice'}</th><th scope="col">${heads ? heads[1] : 'In SAP'}</th><th scope="col"><span class="s4-visually-hidden">Result</span></th></tr></thead><tbody>
      ${c.checks.map(function (x) {
        return h`<tr data-result="${x.result}"><th scope="row">${x.label}</th><td>${x.invoice}</td><td>${x.sap}${x.note ? h`<small>${x.note}</small>` : ''}</td><td><span class="am-result">${AP.icon(RESULT[x.result][0])}<span class="${x.result === 'ok' ? 's4-visually-hidden' : ''}">${RESULT[x.result][1]}</span></span></td></tr>`;
      })}</tbody></table>
      ${c.printed ? h`<p class="am-printed">Printed on the PDF: <q>${c.printed}</q></p>` : ''}`;
  };

  /* ---------- a purchase order's money ---------- */
  /* The engine's numbers are the answer: p.left before the waiting invoices, p.left_after once they are in. Nothing here counts
     them again; books() only names what stands between them, so the bar, the headline and the table all end on the engine's. */
  function cents(n) { return Math.round(n * 100) / 100; }
  function some(n) { return Math.abs(n) > 0.004; }
  function books(p) {
    var waits = p.queue.map(function (q) { return { q: q, i: S.inv[q.invoice_id] }; }), odd = waits.filter(function (x) { return x.i && x.i.currency !== p.currency; })[0];
    var b = { waits: waits, odd: odd && odd.i.currency, credits: [],
      gone: cents(p.value - p.invoiced - p.left),              /* on a line that takes no more invoices; below 0: a line is invoiced above its value */
      back: cents(sum(p.queue, 'amount') - (p.left - p.left_after)) };              /* credit taken off what waits */
    b.goneName = /Partly closed/.test(p.note) ? 'On a Closed Line' : 'Closed by SAP';
    var memos = !b.odd && b.back > 0.004 ? S.snap.invoices.filter(function (i) {
      return i.net < 0 && i.currency === p.currency && i.po_numbers.length === 1 && i.po_numbers[0] === p.number && ['to_pay', 'paid', 'na'].indexOf(i.stage) < 0 && !p.queue.some(function (q) { return q.invoice_id === i.id; });
    }) : [];
    if (memos.length && !some(sum(memos, 'net') + b.back)) b.credits = memos;
    b.told = !b.odd && (!some(b.back) || !!b.credits.length);              /* the rows add up to the engine's number */
    return b;
  }
  function parts(p) {
    var b = books(p), who = b.waits.length === 1 && b.waits[0].i, over = cents(Math.max(0, -p.left_after)), name = who && !b.credits.length ? who.number + ', ' : '';
    var list = [['used', 'Invoiced', p.invoiced], ['gone', b.goneName, b.gone]];
    /* amounts in two currencies are never put together: only what is left before that invoice */
    list = list.concat(b.odd ? [['left', 'Left Before the Waiting Invoices', p.left]] : [
      ['wait', name ? name + (over ? 'Covered' : 'Waiting') : over ? 'Waiting, Covered' : b.back > 0.004 ? 'Waiting, Less Credit' : 'Waiting', cents(p.left - Math.max(0, p.left_after))],
      ['over', name + 'Not Covered', over], ['left', 'Left', p.left_after]]);
    return list.filter(function (x) { return x[2] > 0.004; });
  }
  function strip(list) { return list.map(function (x) { return h`<i data-part="${x[0]}" style="flex-grow: ${x[2]}"></i>`; }); }
  /* one part has nothing beside it to compare, so there is no bar */
  function tells(list) { return list.length > 1 || !!list.length && list[0][0] === 'over'; }
  P.mini = function (p) { var list = parts(p); return tells(list) ? h`<span class="am-mini" aria-hidden="true">${strip(list)}</span>` : ''; };
  P.fuel = function (p) {
    var list = parts(p); if (!tells(list)) return '';
    return h`<div class="am-fuel" aria-hidden="true">${strip(list)}</div><ul class="am-legend">${list.map(function (x) { return h`<li data-part="${x[0]}"><span>${x[1]}</span> <b>${AP.money(x[2], p.currency)}</b></li>`; })}</ul>`;
  };
  /* the same in full, with the words in it */
  P.bar = function (p) {
    var list = parts(p); if (!list.length) return '';
    return h`<ul class="am-bar" aria-label="The PO’s money">${list.map(function (x) { return h`<li data-part="${x[0]}" style="flex-grow: ${x[2]}"><span>${x[1]}</span><b>${AP.money(x[2], p.currency)}</b></li>`; })}</ul>`;
  };
  /* what to do about it: [the headline, then a sentence or two] */
  /* another PO is only asked for when the engine says that this one is too small, not when SAP has more invoices than GRs on it */
  P.asks = function (p) { return p.lane === 'short' && !books(p).odd && !/is invoiced .* more than it received/.test(p.note); };
  P.headline = function (p) {
    var gap = S.short(p), m = function (n) { return AP.money(n, p.currency); }, asks = P.asks(p), own = p.owner || 'the PO’s owner', add = asks ? 'Ask ' + own + ' for another PO, or to add ' + m(gap) + ' to this one.' : '', odd = books(p).odd;
    if (p.lane === 'closed_wbs') return ['This PO is on a closed project', ''];
    if (odd) return ['An invoice in ' + odd + ' waits on this ' + p.currency + ' PO', 'Check which PO it belongs to. ' + m(p.left) + ' is left before it.'];
    if (gap && p.left_after < 0) {
      var no = p.queue.filter(function (x) { return !x.fits; }), last = p.queue[p.queue.length - 1], one = no.length === 1 && no[0] === last && S.inv[last.invoice_id];
      return [(one ? 'Invoice ' + one.number + ' needs ' : 'The waiting invoices need ') + m(gap) + ' more than this PO has', add];
    }
    if (gap) return ['The GRs still to post need ' + m(gap) + ' more than this PO has', add];
    if (asks) return ['Not enough is left for an invoice waiting on this PO', 'Ask ' + own + ' for another PO.'];
    if (p.lane === 'short') return ['More is invoiced than received on this PO', ''];
    if (!p.usable) return ['Waiting for approval in SAP', ''];
    return [(p.lane === 'low' && p.left_after > 0.004 ? 'Running low: ' : '') + (some(p.left_after) ? m(p.left_after) : 'Nothing') + ' is left' + (p.queue.length ? ' after the waiting ' + (p.queue.length > 1 ? 'invoices' : 'invoice') : ''), ''];
  };
  /* the headline already says how much is short or left: keep only what the note adds ("On the way: …") */
  function rest(note) { return note.replace(/^(\S+ short for the (invoices waiting on it|GRs still to post)|Needs another PO|Not enough left for an invoice waiting on it|Nothing is left after the waiting invoices)\.?\s*/i, ''); }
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

  /* what a person noted in Settings about these numbers and this vendor */
  P.noted = function (numbers, vendorId, vendor) {
    var words = numbers.join(' ').match(/\d{10}/g) || [], name = String(vendor || '').toLowerCase();
    return (S.snap.notes || []).filter(function (n) {
      if (n.about !== 'vendor') return words.indexOf(n.ref) >= 0;
      return vendorId && n.ref === vendorId || name && (n.ref.toLowerCase() === name || !vendorId && n.name.toLowerCase() === name);
    });
  };
  P.notes = function (numbers, vendorId, vendor) {
    return P.noted(numbers, vendorId, vendor).map(function (n) { return h`<div class="am-noted" role="note">${AP.icon('comment')}<p><b>${n.about === 'vendor' ? n.name || n.ref : n.about + ' ' + n.ref}</b> ${n.text}</p></div>`; });
  };

  /* beside a change: just enough of the PO to believe it */
  P.po = function (no, invoiceId, mark, certain) {
    var p = S.po[no], pr = S.pr[no];
    if (pr) return h`<section class="s4-pane" aria-label="PR ${no}"><div class="am-line"><h3 class="s4-pane-title am-grow">${AP.link('order', no, 'PR ' + no)}</h3>${AP.status(pr.status)}</div>
      <p>${pr.text}</p><dl class="am-facts">${P.fact('Value', AP.money(pr.value, pr.currency))}${P.fact('Vendor', pr.vendor || 'Not assigned yet')}${P.fact('Owner', pr.owner)}</dl></section>`;
    if (!p) return h`<section class="s4-pane" aria-label="PO ${no}"><h3 class="s4-pane-title">PO ${no}</h3><p class="am-muted">This number is not in the SAP exports.</p></section>`;
    return h`<section class="s4-pane" aria-label="PO ${no}">
      <div class="am-line"><div class="am-grow"><h3 class="s4-pane-title">${AP.link('order', no, 'PO ' + no)}</h3><p class="am-muted">${p.text}</p></div>${AP.status(p.status, tone(p))}</div>
      ${P.fuel(p)}<dl class="am-facts">${P.fact('PO Value', AP.money(p.value, p.currency))}${P.fact('Left After Waiting', p.queue.length && !books(p).odd ? AP.money(p.left_after, p.currency) : '')}${P.fact('Coding', p.coding)}${P.fact('GR', p.grs.length ? '' : 'None')}</dl>${p.grs.length ? P.grs(p.grs, invoiceId, mark, certain) : ''}</section>`;
  };

  /* everything on a PO in order: what SAP and the tracker have on it by date, then the invoices that wait, and what each leaves.
     What a row left is only said when the rows add up to the engine's number; else the engine's number stands alone at the end */
  P.story = function (p) {
    var b = books(p), doc = function (d) { return d.replace(/^\d{4}\//, ''); };
    var known = S.snap.invoices.filter(function (i) { return (i.stage === 'to_pay' || i.stage === 'paid') && i.po_numbers.indexOf(p.number) >= 0; });
    var alone = known.every(function (i) { return i.po_numbers.length === 1 && i.currency === p.currency; }), other = alone ? cents(p.invoiced - sum(known, 'net')) : 0;
    var exact = alone && other > -0.005 && b.gone > -0.005, left = p.value, rows = [];
    function row(date, what, sub, no, amount, after, copy, cur) {
      rows.push(h`<tr><td>${date ? AP.date(date) : ''}</td><td>${what}${sub ? h`<small>${sub}</small>` : ''}</td><td${copy ? h` data-copy-value="${copy}"` : ''}>${no}</td>${amount == null ? h`<td></td>` : h`<td class="s4-num" data-copy-value="${AP.plain(amount)}">${AP.money(amount, cur || p.currency)}</td>`}<td class="s4-num">${after == null ? '' : after < -0.004 ? h`<span class="am-short">${AP.money(-after, p.currency)} short</span>` : AP.money(after, p.currency)}</td></tr>`);
    }
    function take(n) { left = cents(left - n); return left; }
    function gives(t) { return !t ? '' : t.indexOf(', ') > 0 ? 'for ' + t : t === 'Not known' ? 'not known for which invoice' : t.charAt(0).toLowerCase() + t.slice(1); }
    function kind(n) { return n < 0 ? 'Credit memo ' : 'Invoice '; }
    function recorded(i) { row(i.date_recorded || i.received, kind(i.net) + (i.stage === 'paid' ? 'recorded and paid' : 'recorded'), i.po_numbers.length > 1 ? 'On ' + i.po_numbers.length + ' POs, this is all of it' : i.currency !== p.currency ? 'In ' + i.currency + ', the PO is in ' + p.currency : '', AP.link('invoice', i.id, i.number), i.net, exact ? take(i.net) : null, i.number, i.currency); }
    function received(g) { row(g.date, g.amount < 0 ? 'GR reversed' : 'GR posted', [g.posted_by, gives(g.counts_label)].filter(Boolean).join(', '), doc(g.doc), g.amount, null, doc(g.doc), g.currency); }
    function waiting(x) { row(x.i && x.i.received, kind(x.q.amount) + 'waiting', x.i ? 'GR ' + (x.i.gr || 'blank') : '', x.i ? AP.link('invoice', x.i.id, x.i.number) : x.q.invoice_id, x.q.amount, b.told ? take(x.q.amount) : null, x.i && x.i.number, x.i && x.i.currency); }
    function day(x) { return (x.g ? x.g.date : x.q ? x.i && x.i.received : x.i.date_recorded || x.i.received) || ''; }
    /* what no invoice can use any more goes before the first one that waits */
    var closed = b.gone > 0.004;
    function close() { if (closed) { closed = false; row(null, b.goneName, 'No more invoices can go on it', '', b.gone, exact ? take(b.gone) : p.left); } }

    row(null, 'PO value', '', p.number, p.value, p.value, p.number);
    if (exact && other > 0.004) row(null, 'Other invoices in SAP', 'Not matched to a row of the tracker', '', other, take(other));
    /* the waiting ones stand among the GRs by date, unless one came in before the last recorded one: then what is left would be
       counted in the wrong order, and they come last */
    var past = known.map(function (i) { return { i: i }; }).concat(p.grs.map(function (g) { return { g: g }; })), waits = b.waits;
    var latest = past.reduce(function (d, x) { return !x.g && day(x) > d ? day(x) : d; }, '');
    if (exact && b.told && !b.credits.length && waits.every(function (x, k) { return day(x) && day(x) >= latest && (!k || day(x) >= day(waits[k - 1])); })) { past = past.concat(waits); waits = []; }
    past.sort(function (x, y) { return day(x).localeCompare(day(y)); }).forEach(function (x) { if (x.q) { close(); waiting(x); } else if (x.g) received(x.g); else recorded(x.i); });
    if (!exact) row(null, 'All invoices in SAP', b.gone < -0.004 ? 'Used for the balance. Part of it is above the value of its line' : 'Used for the balance', '', p.invoiced, closed ? null : p.left);
    close();
    left = exact && !waits.length ? left : p.left;
    b.credits.forEach(function (i) { row(i.received, 'Credit memo waiting', 'Deducted from waiting invoices', AP.link('invoice', i.id, i.number), i.net, take(i.net), i.number); });
    waits.forEach(waiting);
    if (!b.told) row(null, b.odd ? 'Left before the waiting invoices' : 'Left after the waiting invoices', '', '', null, b.odd ? p.left : p.left_after);
    return h`<div class="s4-table-wrap am-table am-story" data-layout="scroll"><table class="s4-table" data-copy-cells><thead><tr><th scope="col">Date</th><th scope="col">Transaction</th><th scope="col">Number</th><th scope="col" class="s4-num">${p.currency === 'CAD' ? 'Before Tax' : 'Amount'}</th><th scope="col" class="s4-num">Left on the PO</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  };

  /* the PO by the month of its invoices, and the months it still covers (src/ap/po_months.py) */
  var MONTH = { recorded: 'Recorded', ready: 'Ready', waiting: 'Waiting', none: 'No Invoice' };
  function ym(m, n) { var k = +m.slice(0, 4) * 12 + +m.slice(5, 7) - 1 + n; return Math.floor(k / 12) + '-' + ('0' + (k % 12 + 1)).slice(-2); }
  function year(m) { return AP.month(m) + ' ' + m.slice(0, 4); }
  P.months = function (p) {
    var b = p.by_month; if (!b || !b.usual && b.months.filter(function (x) { return x.state !== 'none'; }).length < 3) return '';
    var ahead = [], end = b.months[b.months.length - 1].month, k;
    if (b.usual) {
      for (k = 1; k <= Math.min(b.covers, 6); k++) ahead.push({ month: ym(end, k), amount: b.usual, state: 'ahead' });
      if (b.covers < 6) ahead.push({ month: ym(end, b.covers + 1), amount: b.usual, state: 'over' });
    }
    var list = b.months.slice(-(12 - Math.min(ahead.length, 6))).concat(ahead), top = Math.max.apply(null, list.map(function (x) { return x.amount || 0; })) || 1;
    var say = !b.usual ? '' : !b.covers ? (p.left_after > 0.004 ? 'Less than one more month is left' : 'Nothing left after ' + year(b.last)) : 'Covers about ' + AP.n(b.covers, 'more month') + ', to ' + year(b.last);
    return h`<section class="s4-pane" aria-label="By month"><div class="am-line"><h3 class="s4-pane-title am-grow">By Month</h3>${say ? h`<span class="${b.covers ? '' : 'am-short'}"><b>${say}</b></span>` : ''}</div>
      <ol class="am-months">${list.map(function (x) {
        var one = x.invoice_ids && x.invoice_ids.length === 1 && S.inv[x.invoice_ids[0]], word = x.state === 'ahead' ? 'Covered' : x.state === 'over' ? 'Short' : MONTH[x.state];
        return h`<li data-state="${x.state}" style="--am-part: ${Math.max(0, Math.round(100 * (x.amount || 0) / top))}%"><b>${x.state === 'none' ? h`&nbsp;` : x.amount == null ? 'Not known' : (x.amount < 1e5 ? AP.money : AP.short)(x.amount, p.currency).replace(/\.00$/, '')}</b><i aria-hidden="true"></i><span>${AP.month(x.month).slice(0, 3)}${x.month.slice(5) === '01' ? ' ' + x.month.slice(0, 4) : ''}</span><small>${one ? AP.link('invoice', one.id, word) : h`<span>${word}</span>`}</small></li>`;
      })}</ol><p class="am-note">By invoice date.${b.usual ? ' A usual month is ' + AP.money(b.usual, p.currency) + '.' : ''}</p></section>`;
  };

  /* the whole PO or PR: its page, and the pane beside the list */
  P.order = function (no) {
    var p = S.po[no], pr = S.pr[no];
    if (pr) return P.request(pr);
    if (!p) return h`${P.notes([no])}${AP.empty('cart', 'Not in the SAP Exports', 'PO ' + no + ' was not in the newest files. Check the number in the tracker.')}`;
    var say = P.headline(p), ask = P.asks(p) && p.owner;
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${p.vendor || 'No Vendor Yet'}</h2><p class="am-muted">PO ${p.number}${p.text ? ', ' + p.text : ''}</p></div>${P.copyButton('Copy PO', p.number)}</header>
      ${P.notes([p.number], p.vendor_id, p.vendor)}
      <section class="s4-pane am-act" aria-label="What to do">
        <div class="am-line"><h3 class="s4-title-large am-grow">${say[0]}</h3>${AP.status(p.status, tone(p))}</div>${sentence(say[1])}${sentence(rest(p.note))}
        <div class="am-stack"><p class="am-muted am-bar-of"><span>The PO, ${AP.money(p.value, p.currency)}</span><span>Received ${AP.money(p.received, p.currency)}${p.open_gr ? ', ' + AP.money(p.open_gr, p.currency) + ' not invoiced yet' : ''}</span></p>${P.bar(p)}</div>
        ${ask ? h`<div class="s4-row"><button class="s4-button" type="button" data-ask="${p.owner}">${AP.icon('mail')}Remind ${p.owner}</button>${P.copyButton('Copy Request', 'PO ' + p.number + (p.text ? ' (' + p.text + ')' : '') + ': ' + say[0].charAt(0).toLowerCase() + say[0].slice(1) + '.' + (S.short(p) ? ' Please submit another PO, or add ' + AP.money(S.short(p), p.currency) + ' to this one.' : ' Please submit another PO.'))}</div>` : ''}
      </section>
      ${P.months(p)}
      <section class="s4-pane" aria-label="PO activity"><h3 class="s4-pane-title">PO Activity</h3>${P.story(p)}</section>
      <section class="s4-pane" aria-label="Details"><dl class="am-facts">${P.fact('Posts the GR', p.owner)}${P.fact('Company', p.company)}${P.fact('Vendor ID', p.vendor_id)}${P.fact('Coding', p.coding)}${P.fact('Delivery Date', AP.date(p.delivery_date))}</dl></section>`;
  };
  P.copyButton = function (label, value) { return h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-copy-text="${value}">${AP.icon('copy')}${label}</button>`; };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-copy-text], [data-ask]'); if (!b) return;
    if (b.dataset.copyText) AP.toClipboard(b.dataset.copyText).then(function (ok) { if (ok) AP.say(b.textContent.trim().replace(/^Copy /, '') + ' copied'); });
    else { AP.go('reminders'); if (AP.remindersView.show) AP.remindersView.show(b.dataset.ask); }
  });
  P.request = function (p) {
    var waits = p.invoice_ids.concat(p.suggested_for).map(function (id) { return S.inv[id]; }).filter(Boolean);
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${p.vendor || 'No Vendor Yet'}</h2><p class="am-muted">PR ${p.number}${p.text ? ', ' + p.text : ''}</p></div>${P.copyButton('Copy PR', p.number)}</header>
      ${P.notes([p.number], '', p.vendor)}
      <section class="s4-pane" aria-label="The PR">
        <div class="am-line"><h3 class="s4-title-large am-grow">${p.to_convert ? 'This PR is approved but not yet converted to a PO' : p.approved ? 'This PR is approved' : 'Waiting for approval in SAP'}</h3>${AP.status(p.to_convert ? 'Convert to a PO' : p.status, p.to_convert || !p.approved ? 'warning' : '')}</div>
        ${p.to_convert ? '' : p.po ? h`<p>It became ${AP.link('order', p.po, 'PO ' + p.po)}.</p>` : ''}${sentence(p.note)}
        <dl class="am-facts">${P.fact('Value', AP.money(p.value, p.currency))}${P.fact('Owner', p.owner)}${P.fact('Company', p.company)}${P.fact('Delivery Date', AP.date(p.delivery_date))}</dl></section>
      ${waits.length ? h`<section class="s4-pane" aria-label="Invoices for it"><h3 class="s4-pane-title">Invoices for It</h3><ul class="s4-list" data-style="segmented">${waits.map(function (i) {
        return h`<li><button class="s4-list-item" type="button" data-page-open="invoice" data-page-id="${i.id}"><span class="s4-list-content"><span class="s4-list-headline">${i.vendor}</span><span class="s4-list-supporting">${i.number}${p.suggested_for.indexOf(i.id) >= 0 ? ', a suggestion' : ''}</span></span><span class="s4-list-trailing"><span class="s4-list-amount">${S.amount(i)}</span></span></button></li>`;
      })}</ul></section>` : ''}`;
  };

  /* ---------- an invoice ---------- */
  P.under = function (i, people, here) { /* people: who has a part of a shared invoice, when the tracker names others too */
    var who = people || i.requestor.split(/\s*[,;]\s*/).filter(Boolean);
    return h`${here ? '' : h`Invoice ${AP.link('invoice', i.id, i.number)}, `}${S.amount(i)}, ${i.received ? 'received ' + AP.date(i.received) : i.invoice_date ? 'dated ' + AP.date(i.invoice_date) : 'no date'}, company ${i.company}${who.length > 2 ? h`, <span data-tooltip="${who.join(', ')}">${who.length} people</span>` : who.length ? ', ' + who.join(', ') : ''}`;
  };
  P.copies = function (i) {
    return h`<div class="am-copies">${AP.copy('Invoice Number', i.number)}${AP.copy('Amount', S.amount(i), AP.plain(i.amount))}${i.invoice_date ? AP.copy('Invoice Date', AP.date(i.invoice_date)) : ''}${i.vendor_id ? AP.copy('Vendor ID', i.vendor_id) : ''}</div>`;
  };
  /* the side column: the values people paste, then the PDF. The viewer outlives redraws; it loads when the column shows */
  P.side = function (el) {
    el.innerHTML = '<div class="am-side-top"></div><div class="am-side-pdf"></div><div class="am-side-none" hidden></div>';
    var top = el.children[0], box = el.children[1], none = el.children[2], view = null, timer = 0, want = null;
    function load() { if (view && view.picking) return; if (want && box.getClientRects().length) { view = view || AP.viewer.mount(box); view.load(want.id, want.find); } }
    new ResizeObserver(load).observe(el);
    function draw(html, fileId, find, missing, title) {
      AP.draw(top, html);
      want = fileId ? { id: fileId, find: find || '' } : null;
      box.hidden = !fileId; none.hidden = !!fileId;
      if (!fileId) AP.draw(none, AP.empty('document', title || 'PDF Not Found', missing || 'The PDF is not in the invoice folders.'));
      clearTimeout(timer); timer = setTimeout(load, 120);      /* holding Down through the list loads only where you stop */
    }
    /* the viewer, once the column is on screen: Invoice Filing lets a person choose the stamp's spot on it */
    draw.viewer = function () { clearTimeout(timer); if (!box.getClientRects().length) return null; return view = view || AP.viewer.mount(box); };
    return draw;
  };
  /* on a narrow window the PDF is a page of its own */
  P.pdfButton = function (fileId) { return fileId ? h`<button class="s4-button am-narrow" data-variant="tonal" data-color="neutral" type="button" data-page-open="pdf" data-page-id="${fileId}">${AP.icon('document')}View PDF</button>` : ''; };

  /* what the person did with this invoice, each with its way back, however long ago */
  P.did = function (id) {
    var acts = S.did(id), i = S.inv[id]; if (!acts.length) return '';
    function say(t) { return t.replace(new RegExp(':? ' + (i.vendor + ' ' + i.number).replace(/[^\w ]/g, '\\$&') + '(, )?'), function (m, more) { return more ? (m[0] === ':' ? ': ' : ', ') : ''; }); }
    return h`<section class="s4-pane am-did" aria-label="Activity"><h3 class="s4-pane-title">Activity</h3><ul class="s4-list" data-style="segmented">${acts.map(function (a) {
      return h`<li><div class="s4-list-item am-past"><span class="s4-list-content"><span class="s4-list-headline">${say(a.text)}</span><span class="s4-list-supporting">${AP.when(a.at, S.today)}</span></span><button class="s4-button" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-back="${a.id}">${S.BACK[a.kind] || 'Undo'}</button></div></li>`;
    })}</ul></section>`;
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-back]'), a = b && !b.disabled && S.acts.filter(function (x) { return x.id === b.dataset.back; })[0]; if (!a) return;
    b.disabled = true; S.takeBack(a).then(function (ok) { if (!ok) b.disabled = false; });
  });

  P.road = function (i) {
    var at = { no_po: 0, approval: 1, waiting_gr: 2, ready: 3, to_pay: 4, paid: 5 }[i.stage];
    /* first the vendor, only where it is not in SAP. Its PO and GR do not wait for that: a GR in the tracker is there */
    var first = i.stage === 'vendor_setup', there = first && /^yes$/i.test(i.gr.trim());
    if (first) at = 0;
    if (at == null) return '';
    return h`<ol class="am-road" aria-label="Status">${(first ? ['Vendor Set Up'] : []).concat('PO Found', 'PO Approved', 'GR Posted', 'Recorded', 'Paid').map(function (s, n) {
      return h`<li data-state="${n < at || (there && n > 0 && n < 4) ? 'done' : n === at ? 'here' : ''}" aria-current="${n === at ? 'step' : 'false'}"><i></i><span>${s}</span></li>`;
    })}</ol>`;
  };
})();
