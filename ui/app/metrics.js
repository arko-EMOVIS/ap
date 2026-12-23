/* Metrics: who does not follow the purchasing process, how the invoices move, and the vendors. Every number is worked out
   in src/ap/metrics.py. One that stands on fewer than three invoices is not shown as a rate, and one AP cannot know yet
   says since when it is watching. Currencies are never added together. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$;
  var FEW = 3, OLD = 30;                      /* an invoice that waits longer than this is red */
  var WHAT = { PO: 'No PO', PA: 'In Approval', GR: 'No GR' };
  var STEP = {
    po: ['Received to PO', 'For invoices without a PR or PO when AP first saw them'], gr: ['Received to GR', 'One posted before the invoice came counts as 0'],
    gr_record: ['GR to Recorded', 'Waiting for you'], record: ['Received to Recorded', 'The whole way'], pay: ['Recorded to Paid', '']
  };
  var period = '12', who = null;

  function M() { return S.snap.metrics; }
  function P() { return M().periods.filter(function (p) { return p.key === period; })[0]; }
  function day(iso) { return AP.month(iso).slice(0, 3) + ' ' + +iso.slice(8, 10); }
  function since() { return M().watched_since ? 'Since ' + day(M().watched_since) : ''; }
  function days(n) { return AP.n(n, 'day'); }
  function total(list) { return list.length ? ', ' + AP.amounts(list) : ''; }
  function dash(note) { return h`<span class="am-muted" aria-label="Not known">–</span>${note ? h`<small>${note}</small>` : ''}`; }
  /* a median and how many invoices it stands on */
  function typical(t, watched) {
    if (!t.of) return watched && since() ? h`<span class="am-note">${since()}</span>` : dash();
    return t.of < FEW ? dash(AP.n(t.of, 'invoice')) : h`${t.days}<small>${AP.n(t.of, 'invoice')}</small>`;
  }
  function percent(f) { return Math.round(100 * f.yes / f.of); }
  function rate(f) {
    if (!f.of) return since() ? h`<span class="am-note">${since()}</span>` : dash();
    if (f.of < FEW) return dash(f.yes + ' of ' + f.of);
    var p = percent(f);
    return h`<span class="am-rate" data-low="${p < 50}" style="--am-part: ${p}%"><i aria-hidden="true"></i><span>${p}%<small>${f.yes} of ${f.of}</small></span></span>`;
  }
  function count(n) { return n ? h`${n}` : h`<span class="am-muted">0</span>`; }
  function old(n) { return n == null ? dash() : h`<span class="${n > OLD ? 'am-old' : ''}">${days(n)}</span>`; }
  function byName(name) { return P().people.filter(function (p) { return p.name === name; })[0]; }

  /* ---------- People ---------- */
  function people() {
    var p = P(), un = M().unnamed;
    if (!p.people.length) { AP.draw($('metrics-who'), AP.empty('chart', 'No Numbers Yet', 'They show up once the tracker has invoices.')); AP.draw($('metrics-person'), h``); return; }
    AP.draw($('metrics-who'), h`<section class="s4-pane" aria-labelledby="metrics-who-title">
      <div class="am-metrics-head"><h2 class="s4-pane-title" id="metrics-who-title">Who Follows the Process</h2><span class="am-note">Most invoices without a PO first</span></div>
      <div class="s4-table-wrap" data-layout="scroll"><table class="s4-table am-table am-who" aria-labelledby="metrics-who-title"><thead><tr><th scope="col">Person</th><th scope="col" class="s4-num">Invoices</th><th scope="col">PO Before the Invoice</th><th scope="col" class="s4-num">Days to a PO</th><th scope="col" class="s4-num">Days to a GR</th><th scope="col" class="s4-num">No PO Now</th><th scope="col" class="s4-num">No GR Now</th><th scope="col" class="s4-num">Oldest</th></tr></thead>
      <tbody id="metrics-rows">${p.people.map(function (x) {
        return h`<tr tabindex="0" data-person="${x.name}"><th scope="row">${x.name}</th><td class="s4-num">${x.invoices}</td><td>${rate(x.po_first)}</td><td class="s4-num">${typical(x.to_po, true)}</td><td class="s4-num">${typical(x.to_gr)}</td><td class="s4-num">${count(x.no_po)}</td><td class="s4-num">${count(x.no_gr)}</td><td class="s4-num">${old(x.oldest_days)}</td></tr>`;
      })}</tbody></table></div>
      ${M().watched_since ? h`<p class="am-note">SAP does not say when a PO was made. “PO Before the Invoice” means a PR or PO was there when AP first saw the invoice, within 7 days of the day it came. It and “Days to a PO” count invoices received since ${AP.date(M().watched_since)}, and leave out what AP cannot know.</p>` : ''}
      ${un ? h`<p class="am-note">${un === 1 ? '1 open invoice names' : un + ' open invoices name'} nobody, or several people, and ${un === 1 ? 'is' : 'are'} not in this list.</p>` : ''}</section>`);
    pick(who && byName(who) ? who : p.people[0].name);
  }
  function pick(name) {
    who = name;
    $('metrics-rows').querySelectorAll('tr').forEach(function (tr) { tr.setAttribute('aria-selected', String(tr.dataset.person === name)); });
    person(byName(name));
  }
  function waits(p) {
    var now = [];
    if (p.no_po) now.push(AP.n(p.no_po, 'invoice') + (p.no_po === 1 ? ' has' : ' have') + ' no PO now');
    if (p.no_gr) now.push((now.length ? p.no_gr : AP.n(p.no_gr, 'invoice')) + (p.no_gr === 1 ? ' waits' : ' wait') + ' for a GR');
    return now.length ? now.join(' and ') + '.' : 'Nothing waits for a PO or a GR now.';
  }
  function summary(p) {
    var f = p.po_first, out = [], all = P().everyone.to_po;
    if (f.of >= FEW) {
      out.push('AP found no PR or PO for ' + (f.of - f.yes) + ' of ' + f.of + ' invoices when it first saw them, counted since ' + AP.monthDay(M().watched_since) + '.');
      if (p.to_po.of >= FEW) out.push('A PO then took ' + days(p.to_po.days) + (all.of >= FEW ? ', against ' + all.days + ' for everyone.' : '.'));
    }
    out.push(waits(p));
    if (p.oldest_days != null) out.push('The oldest came ' + days(p.oldest_days) + ' ago.');
    return out.join(' ');
  }
  function invoice(id, amount, cur) {
    var i = S.inv[id];
    return i ? h`${AP.link('invoice', id, i.vendor)}<small>${i.number}, ${amount == null ? S.amount(i) : AP.money(amount, cur)}</small>` : h`${id.split('|')[0]}`;
  }
  function came(id) { var i = S.inv[id]; return i ? AP.date(i.received || i.invoice_date) : ''; }
  function list(title, end, rows) {
    return h`<section class="s4-pane" aria-label="${title}"><h3 class="s4-pane-title">${title}</h3><div class="s4-table-wrap" data-layout="scroll"><table class="s4-table am-table" aria-label="${title}"><thead><tr><th scope="col">Vendor</th><th scope="col">Received</th><th scope="col" class="s4-num">${end}</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
  }
  function person(p) {
    AP.draw($('metrics-person'), h`<section class="s4-pane am-metrics-person" aria-label="${p.name}"><h2 class="s4-headline-small">${p.name}</h2><p>${summary(p)}</p>
      <dl class="am-facts"><div><dt>Invoices with No PO Now</dt><dd>${p.no_po}${total(p.no_po_amounts)}</dd></div><div><dt>Missing GR Now</dt><dd>${p.no_gr}${total(p.no_gr_amounts)}</dd></div><div><dt>Days to Record</dt><dd>${p.to_record.of < FEW ? 'Too few to say' : p.to_record.days + ', of ' + AP.n(p.to_record.of, 'invoice')}</dd></div></dl>
      <div class="s4-row"><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="metrics-copy">${AP.icon('copy')}Copy Summary</button>${p.waiting.length ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="metrics-remind">${AP.icon('mail')}Remind</button>` : ''}</div></section>
      ${p.waiting.length ? list('Waiting Now', 'What', p.waiting.map(function (w) { return h`<tr><td>${invoice(w.invoice_id, w.amount, w.currency)}</td><td>${came(w.invoice_id)}</td><td class="s4-num"><span class="${w.days > OLD && w.missing !== 'check' ? 'am-old' : ''}">${w.why || WHAT[w.missing]}</span>${w.days == null ? '' : h`<small>${days(w.days)}</small>`}</td></tr>`; })) : ''}
      ${p.early.length ? list('No PO When First Seen', 'PO After', p.early.map(function (e) { return h`<tr><td>${invoice(e.invoice_id)}</td><td>${came(e.invoice_id)}</td><td class="s4-num">${e.days == null ? 'Not known' : days(e.days)}</td></tr>`; })) : ''}`);
  }

  /* ---------- Invoices ---------- */
  function amounts(list) { return list.length ? list.map(function (a) { return h`<span class="am-po">${AP.money(a.amount, a.currency)}</span>`; }) : dash(); }
  function invoices() {
    var m = M(), st = m.stages, you = m.people.filter(function (p) { return p.name === 'You'; })[0], mine = you ? you.count : 0; /* as in Waiting On, the list and the export */
    var open = st.reduce(function (a, s) { return a + s.count; }, 0), heads = m.aging.slice(0, 4).map(function (a) { return a.name.replace(' to ', '–').replace(/ Days$/, ''); });
    AP.draw($('metrics-stages'), h`<section class="s4-pane" aria-labelledby="metrics-stage-title"><div class="am-metrics-head"><h2 class="s4-pane-title" id="metrics-stage-title">${AP.n(open, 'Open Invoice')}</h2><span class="am-note">${mine} ${mine === 1 ? 'waits' : 'wait'} for you</span></div>
      <div class="s4-table-wrap" data-layout="scroll"><table class="s4-table am-table" aria-labelledby="metrics-stage-title"><thead><tr><th scope="col">Stage</th><th scope="col" class="s4-num">Invoices</th>${heads.map(function (t) { return h`<th scope="col" class="s4-num">${t} Days</th>`; })}<th scope="col" class="s4-num">Oldest</th><th scope="col" class="s4-num">Amount</th></tr></thead>
      <tbody>${st.map(function (s) { return h`<tr><th scope="row">${S.STAGE[s.stage]}</th><td class="s4-num">${count(s.count)}</td>${s.ages.map(function (n) { return h`<td class="s4-num">${count(n)}</td>`; })}<td class="s4-num">${old(s.oldest_days)}</td><td class="s4-num">${amounts(s.amounts)}</td></tr>`; })}</tbody></table></div></section>
      ${fig('m-flow', 'column', 'Received and Recorded by Month', h`data-legend="toggle"`)}`);
    var known = P().steps.filter(function (s) { return s.typical.of >= FEW; }), most = Math.max.apply(null, known.map(function (s) { return s.typical.days; }).concat(1));
    AP.draw($('metrics-days'), h`<section class="s4-pane" aria-labelledby="metrics-days-title"><h2 class="s4-pane-title" id="metrics-days-title">Where the Days Go</h2><p class="am-note">The usual (median) number of days. Each step is known for other invoices, so they do not add up.</p>
      ${P().steps.map(function (s) {
        var t = s.typical, ok = t.of >= FEW, name = STEP[s.key];
        var note = ok ? 'From ' + AP.n(t.of, 'invoice') : t.of ? 'Only ' + AP.n(t.of, 'invoice') + ' so far' : s.key === 'po' && since() ? 'Nothing yet s' + since().slice(1) : 'No invoices yet';
        return h`<div class="s4-meter" data-value="${ok ? t.days : 0}" data-max="${most}"><div class="s4-meter-head"><span class="s4-meter-label">${name[0]}</span><span class="s4-meter-value">${ok ? h`<strong>${t.days}</strong> ${t.days === 1 ? 'day' : 'days'}` : '–'}</span></div>${ok ? h`<div class="s4-meter-track"><i class="s4-meter-fill"></i></div>` : ''}<p class="am-note">${note}${name[1] ? '. ' + name[1] : ''}</p></div>`;
      })}</section>
      ${m.history.length > 1 ? fig('m-trend', 'area', 'Open Invoices by Day') : ''}`);
  }

  /* ---------- Vendors ---------- */
  function vendors() {
    var v = P().vendors;
    if (!v.length) { AP.draw($('metrics-vendor-list'), AP.empty('chart', 'No Vendors Yet', 'They show up once the tracker has invoices.')); AP.draw($('metrics-vendor-charts'), h``); return; }
    function head(t, num) { return h`<th scope="col" class="${num ? 's4-num' : ''}" aria-sort="none"><button type="button" class="s4-table-sort">${t}${AP.icon('chevron-down')}</button></th>`; }
    AP.draw($('metrics-vendor-list'), h`<section class="s4-pane" aria-labelledby="metrics-vendor-title"><div class="am-metrics-head"><h2 class="s4-pane-title" id="metrics-vendor-title">Vendors</h2><span class="am-note">Most often without a PO first</span></div>
      <div class="s4-table-wrap" data-layout="scroll"><table class="s4-table am-table" aria-labelledby="metrics-vendor-title"><thead><tr>${head('Vendor')}${head('Invoices', true)}${head('No PO When First Seen', true)}${head('No PO Now', true)}${head('Open Now', true)}<th scope="col" class="s4-num">Open Amount</th>${head('Oldest', true)}</tr></thead>
      <tbody>${v.map(function (x) { return h`<tr><th scope="row">${x.name}</th><td class="s4-num" data-value="${x.invoices}">${x.invoices}</td><td class="s4-num" data-value="${x.early}">${count(x.early)}</td><td class="s4-num" data-value="${x.no_po}">${count(x.no_po)}</td><td class="s4-num" data-value="${x.open}">${count(x.open)}</td><td class="s4-num">${amounts(x.open_amounts)}</td><td class="s4-num" data-value="${x.oldest_days == null ? -1 : x.oldest_days}">${old(x.oldest_days)}</td></tr>`; })}</tbody></table></div>
      ${since() ? h`<p class="am-note">“No PO When First Seen” counts what AP saw itself, ${since()[0].toLowerCase() + since().slice(1)}.</p>` : ''}</section>`);
    AP.draw($('metrics-vendor-charts'), h`${fig('m-most', 'bar', 'Most Invoices')}${top('open').length ? fig('m-open', 'bar', 'Most Open Now') : ''}`);
  }
  function top(key) { return P().vendors.filter(function (x) { return x[key]; }).sort(function (a, b) { return b[key] - a[key]; }).slice(0, 6); }

  /* ---------- charts: drawn while their tab is in front ---------- */
  function fig(id, type, title, extra) { return h`<section class="s4-pane am-chart" aria-label="${title}"><figure class="s4-chart" id="${id}" data-chart data-type="${type}" ${extra || ''}><figcaption class="s4-chart-title">${title}</figcaption></figure></section>`; }
  function charts() {
    if (!S.snap || !P()) return;
    function one(id, labels, series) {
      var el = $(id), key = JSON.stringify([labels, series]);
      if (!el || !el.getClientRects().length || el._apChart === key) return;
      el._apChart = key; S4.chart(el, { labels: labels, series: series });
    }
    var from = P().since.slice(0, 7), mo = M().months.filter(function (x) { return x.month >= from; }), hist = M().history.filter(function (d) { return d.day >= P().since; });
    one('m-flow', mo.map(function (x) { return AP.month(x.month).slice(0, 3); }), [{ name: 'Received', values: mo.map(function (x) { return x.received; }) }, { name: 'Recorded', values: mo.map(function (x) { return x.recorded; }) }]);
    one('m-trend', hist.map(function (d) { return day(d.day); }), [{ name: 'Open', values: hist.map(function (d) { return d.open; }) }]);
    [['m-most', 'invoices', 'Invoices'], ['m-open', 'open', 'Open']].forEach(function (c) { var t = top(c[1]); one(c[0], t.map(function (x) { return x.name; }), [{ name: c[2], values: t.map(function (x) { return x[c[1]]; }) }]); });
  }

  function render() {
    if (!S.snap) return;
    /* a result saved by an older AP has no periods: the refresh that is running brings them */
    if (!P()) { AP.draw($('metrics-who'), AP.empty('chart', 'One Moment', 'The numbers come with the next refresh.')); return; }
    people(); invoices(); vendors(); charts(); AP.bar.draw();
  }

  /* the tabs stand beside the screen's name. The bar may draw itself again, so they are put back, never drawn again */
  var tabs = $('metrics-tabs');
  AP.bar('metrics', function () {
    queueMicrotask(function () { var slot = $('metrics-slot'); if (slot && tabs.parentNode !== slot) slot.appendChild(tabs); });
    var p = P();
    return {
      note: h`<div id="metrics-slot"></div>`,
      actions: h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="metrics-period" data-menu="metrics-periods">${AP.icon('calendar')}${p ? p.label : 'Last 12 Months'}</button><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-cmd="export">${AP.icon('export')}Export</button>`
    };
  });
  tabs.addEventListener('s4-change', charts);
  $('metrics-periods').addEventListener('s4-select', function (e) {
    var item = e.detail.item; if (!item || item.dataset.period === period) return;
    period = item.dataset.period;
    $('metrics-periods').querySelectorAll('[data-period]').forEach(function (b) { b.setAttribute('aria-checked', String(b === item)); });
    render();
  });
  $('metrics').addEventListener('s4-select', function (e) {
    var tr = e.detail && e.detail.row; if (!tr || !tr.dataset.person) return;
    pick(tr.dataset.person); AP.reveal($('metrics-person').firstElementChild);
  });
  $('metrics').addEventListener('keydown', function (e) {
    var tr = e.target.closest && e.target.closest('tr[data-person]'), to = tr && (e.key === 'ArrowDown' ? tr.nextElementSibling : e.key === 'ArrowUp' ? tr.previousElementSibling : null);
    if (!to) return;
    e.preventDefault(); to.focus(); pick(to.dataset.person);
  });
  $('metrics').addEventListener('click', function (e) {
    if (e.target.closest('#metrics-remind')) AP.go('reminders');
    if (e.target.closest('#metrics-copy')) AP.toClipboard(who + '\n' + summary(byName(who)), {}).then(function (ok) { if (ok) AP.say('Summary for ' + who + ' copied'); });
  });
  AP.on('data', render);
  new ResizeObserver(charts).observe($('metrics'));
  ['people', 'invoices', 'vendors'].forEach(function (t) { new ResizeObserver(charts).observe($('metrics-' + t)); });
})();
