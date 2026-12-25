/* Metrics: one screen of charts. Who holds invoices up comes first, then how the work moves. Every number is worked out in
   src/ap/metrics.py. One that stands on fewer than three invoices is not shown as a rate, and one AP cannot know yet says
   since when it is watching. Currencies are never added together. A name opens the person's own page. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$;
  var FEW = 3, OLD = 30;                      /* an invoice that waits longer than this is red */
  var WHAT = { VENDOR: 'Vendor Setup', PO: 'No PO', PA: 'In Approval', GR: 'No GR' };
  var FIRST = 'A PR or PO was there when AP first saw the invoice, within 7 days of the day it came. SAP does not say when a PO was made.';
  var period = '12';

  function M() { return S.snap.metrics; }
  function P() { return M().periods.filter(function (p) { return p.key === period; })[0]; }
  function day(iso) { return AP.month(iso).slice(0, 3) + ' ' + +iso.slice(8, 10); }
  function since() { return M().watched_since ? 'Since ' + day(M().watched_since) : ''; }
  function days(n) { return AP.n(n, 'day'); }
  function percent(f) { return Math.round(100 * f.yes / f.of); }
  function step(key) { return P().steps.filter(function (s) { return s.key === key; })[0].typical; }
  function byName(name) { return P().people.filter(function (p) { return p.name === name; })[0]; }

  /* ---------- the parts of the screen ---------- */
  function pane(cls, title, note, body, tip) {
    return h`<section class="s4-pane ${cls}" aria-label="${title}"><div class="am-dash-head"><h2 class="s4-pane-title">${title}</h2>${note ? h`<span class="am-note" ${tip ? h`tabindex="0" data-tooltip="${tip}"` : ''}>${note}</span>` : ''}</div>${body}</section>`;
  }
  function none(text) { return h`<p class="am-muted am-dash-none">${text}</p>`; }
  /* a chart lying down whose names can be pressed. rows: { name, person, parts: [[kind, size]], value, note, low } */
  function bars(rows, most) {
    return h`<ul class="am-bars">${rows.map(function (r) {
      return h`<li data-low="${!!r.low}"><span class="am-bars-name">${r.person ? AP.link('person', r.name, r.name) : r.name}</span><span class="am-bars-track" aria-hidden="true">${r.parts.filter(function (x) { return x[1] > 0; }).map(function (x) { return h`<i data-kind="${x[0]}" style="inline-size: ${100 * x[1] / most}%"></i>`; })}</span><span class="am-bars-value"><b>${r.value}</b>${r.note ? h`<small>${r.note}</small>` : ''}</span></li>`;
    })}</ul>`;
  }
  function max(list) { return Math.max.apply(null, list.concat(1)); }

  function waitingFor() {
    var kinds = ['VENDOR', 'PO', 'PA', 'GR'], rows = P().people.map(function (p) {
      var n = kinds.map(function (k) { return p.waiting.filter(function (w) { return w.missing === k; }).length; });
      return { p: p, n: n, all: n.reduce(function (a, b) { return a + b; }, 0) };
    }).filter(function (r) { return r.all; }).sort(function (a, b) { return b.all - a.all || (b.p.oldest_days || 0) - (a.p.oldest_days || 0); });
    if (!rows.length) return none('Nothing waits for a PO or a GR.');
    return h`<ul class="am-legend am-dash-key">${kinds.filter(function (k, i) { return k !== 'VENDOR' || rows.some(function (r) { return r.n[i]; }); }).map(function (k) { return h`<li data-kind="${k}">${WHAT[k]}</li>`; })}</ul>${bars(rows.map(function (r) {
      return { name: r.p.name, person: true, parts: kinds.map(function (k, i) { return [k, r.n[i]]; }), value: r.all, note: r.p.oldest_days == null ? '' : h`<span class="${r.p.oldest_days > OLD ? 'am-old' : ''}">oldest ${days(r.p.oldest_days)}</span>` };
    }), max(rows.map(function (r) { return r.all; })))}`;
  }
  function poFirst() {
    var rows = P().people.filter(function (p) { return p.po_first.of >= FEW; }).sort(function (a, b) { return a.po_first.yes / a.po_first.of - b.po_first.yes / b.po_first.of || b.po_first.of - a.po_first.of; });
    return rows.length ? bars(rows.map(function (p) { var n = percent(p.po_first); return { name: p.name, person: true, low: n < 50, parts: [['rate', n]], value: n + '%', note: p.po_first.yes + ' of ' + p.po_first.of }; }), 100) : none('Nobody has ' + FEW + ' invoices to count yet.');
  }
  function toGr() {
    var rows = P().people.filter(function (p) { return p.to_gr.of >= FEW; }).sort(function (a, b) { return b.to_gr.days - a.to_gr.days; });
    return rows.length ? bars(rows.map(function (p) { return { name: p.name, person: true, parts: [['days', p.to_gr.days]], value: p.to_gr.days, note: AP.n(p.to_gr.of, 'invoice') }; }), max(rows.map(function (p) { return p.to_gr.days; }))) : none('No numbers yet.');
  }
  function early() {
    var rows = P().vendors.filter(function (v) { return v.early; }).slice(0, 7);
    return rows.length ? bars(rows.map(function (v) { return { name: v.name, parts: [['PO', v.early]], value: v.early, note: 'of ' + v.invoices }; }), max(rows.map(function (v) { return v.early; }))) : none('Every invoice had a PR or PO.');
  }
  function fig(id, type, title, extra) { return h`<section class="s4-pane am-chart" aria-label="${title}"><figure class="s4-chart" id="${id}" data-chart data-type="${type}" ${extra || ''}><figcaption class="s4-chart-title">${title}</figcaption></figure></section>`; }

  function stat(label, value, meta, more) { return h`<div class="s4-stat"><span class="s4-stat-label">${label}</span><span class="s4-stat-value">${value}</span><span class="s4-stat-meta">${meta}</span>${more || ''}</div>`; }
  function usual(label, t) { return t.of < FEW ? stat(label, '–', t.of ? 'Only ' + AP.n(t.of, 'invoice') : 'No invoices yet') : stat(label, t.days, 'Median of ' + t.of); }
  function numbers() {
    var m = M(), st = m.stages, open = 0, by = {}, first = P().everyone.po_first;
    var you = m.people.filter(function (p) { return p.name === 'You'; })[0], mine = you ? you.count : 0; /* as in Waiting On, the list and the export */
    st.forEach(function (s) { open += s.count; s.amounts.forEach(function (a) { by[a.currency] = (by[a.currency] || 0) + a.amount; }); });
    var late = st.reduce(function (a, s) { return a + s.ages.slice(1).reduce(function (x, y) { return x + y; }, 0); }, 0), oldest = Math.max.apply(null, st.map(function (s) { return s.oldest_days || 0; }).concat(0));
    return h`<section class="s4-pane am-dash-top" aria-label="Key numbers"><div class="s4-stat-row">
      ${stat('Open Invoices', open, mine + ' awaiting AP')}
      ${Object.keys(by).sort(function (a, b) { return by[b] - by[a]; }).map(function (c) { return stat('Open in ' + c, AP.short(by[c], c), AP.n(S.snap.invoices.filter(function (i) { return S.OPEN.indexOf(i.stage) >= 0 && i.currency === c; }).length, 'invoice')); })}
      ${stat('Over 30 Days', late, oldest ? 'Oldest: ' + days(oldest) : 'None')}
      ${first.of < FEW ? stat('PO Before the Invoice', '–', since() || 'No invoices yet') : stat('PO Before the Invoice', percent(first) + '%', first.yes + ' of ' + first.of)}
      ${usual('Days to Record', step('record'))}${usual('Days to Pay', step('pay'))}</div>
      ${open ? h`<ol class="am-band" aria-label="Open invoices by stage">${st.filter(function (s) { return s.count; }).map(function (s) { return h`<li data-you="${s.stage === 'ready' || s.stage === 'to_pay'}" style="flex-grow: ${s.count}"><b>${s.count}</b><span>${S.STAGE[s.stage]}</span></li>`; })}</ol>` : ''}</section>`;
  }

  /* ---------- Orion's charts: drawn while the screen is in front ---------- */
  function charts() {
    if (!S.snap || !P()) return;
    function one(id, labels, series) {
      var el = $(id), key = JSON.stringify([labels, series]);
      if (!el || !el.getClientRects().length || el._apChart === key) return;
      el._apChart = key; S4.chart(el, { labels: labels, series: series });
    }
    function name(x) { return AP.month(x.month).slice(0, 3); }
    var from = P().since.slice(0, 7), mo = M().months.filter(function (x) { return x.month >= from; }), age = M().aging;
    /* only months that have a number: Orion draws a missing value as 0, and 0 days would be wrong (Orion #45) */
    var rec = mo.filter(function (x) { return x.days_to_record != null; });
    one('m-flow', mo.map(name), [{ name: 'Received', values: mo.map(function (x) { return x.received; }) }, { name: 'Recorded', values: mo.map(function (x) { return x.recorded; }) }]);
    one('m-days', rec.map(name), [{ name: 'Days', values: rec.map(function (x) { return x.days_to_record; }) }]);
    one('m-age', age.map(function (a) { return a.name.replace(' to ', '–').replace(/ Days$/, ''); }), [{ name: 'Invoices', values: age.map(function (a) { return a.count; }) }]);
  }

  function render() {
    if (!S.snap) return;
    var el = $('metrics-dash');
    /* a result saved by an older AP has no periods: the refresh that is running brings them */
    if (!P()) { AP.draw(el, AP.empty('chart', 'Loading', 'Metrics appear after the next refresh.')); return; }
    if (!P().people.length && !P().vendors.length) { AP.draw(el, AP.empty('chart', 'No Metrics Yet', 'Metrics appear once the tracker has invoices.')); return; }
    var un = M().unnamed, watch = since();
    AP.draw(el, h`${numbers()}
      ${pane('am-dash-6 am-dash-people', 'Invoices by Owner', un ? un + (un === 1 ? ' names' : ' name') + ' nobody' : '', waitingFor(), 'Open invoices with no requestor, or with several, are not in this chart.')}
      ${pane('am-dash-people', 'PO Before the Invoice', watch, poFirst(), FIRST)}
      ${pane('am-dash-people', 'Days to a GR', 'Median', toGr(), 'From the day the invoice came. A GR posted before that counts as 0 days.')}
      ${fig('m-flow', 'column', 'Received and Recorded', h`data-legend="toggle"`)}
      ${fig('m-days', 'column', 'Days to Record')}
      ${fig('m-age', 'column', 'Open Invoices by Days Waiting')}
      ${pane('', 'Vendors Without POs', watch, early(), 'Invoices without a PR or PO when AP first saw them.')}`);
    charts(); person(); AP.bar.draw();
  }

  /* ---------- one person ---------- */
  var page = document.querySelector('[data-page="person"]'), who = null;
  function waits(p) {
    var now = [];
    if (p.no_po) now.push(AP.n(p.no_po, 'invoice') + (p.no_po === 1 ? ' has' : ' have') + ' no PO');
    if (p.no_gr) now.push((now.length ? p.no_gr : AP.n(p.no_gr, 'invoice')) + (p.no_gr === 1 ? ' waits' : ' wait') + ' for a GR');
    var setup = p.waiting.filter(function (w) { return w.missing === 'VENDOR'; }).length;
    if (setup) now.push((now.length ? setup : AP.n(setup, 'invoice')) + (setup === 1 ? ' needs' : ' need') + ' vendor setup');
    return now.length ? now.join(', ').replace(/, ([^,]*)$/, ' and $1') + '.' : 'Nothing waits for a PO or a GR now.';
  }
  /* in words, to paste in an email */
  function summary(p) {
    var f = p.po_first, out = [], all = P().everyone.to_po;
    if (f.of >= FEW) {
      out.push((f.of - f.yes) + ' of ' + f.of + ' invoices were received without a PR or PO, counted since ' + AP.monthDay(M().watched_since) + '.');
      if (p.to_po.of >= FEW) out.push('A PO then took ' + days(p.to_po.days) + (all.of >= FEW ? ', against ' + all.days + ' for everyone.' : '.'));
    }
    out.push(waits(p));
    if (p.oldest_days != null) out.push('The oldest was received ' + days(p.oldest_days) + ' ago.');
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
  function against(label, t, all) { return t.of < FEW ? stat(label, '–', t.of ? 'Only ' + AP.n(t.of, 'invoice') : 'No invoices yet') : stat(label, t.days, all.of >= FEW ? 'Everyone ' + all.days : 'Median'); }
  function now(label, n, amounts) { return stat(label, n, amounts.length ? AP.amounts(amounts, true) : 'Nothing waits'); }
  function person() {
    if (!who || !S.snap || !P()) return;
    var p = byName(who), all = P().everyone;
    if (!p) { AP.draw($('person-work'), AP.empty('account', 'No Invoices', who + ' has none in ' + P().label.toLowerCase() + '.')); return; }
    AP.draw($('person-work'), h`<header class="am-head"><div class="am-grow"><p class="am-muted">${AP.n(p.invoices, 'invoice')}, ${P().label.toLowerCase()}</p></div><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="person-copy">${AP.icon('copy')}Copy Summary</button>${p.waiting.length ? h`<button class="s4-button" type="button" id="person-remind">${AP.icon('mail')}Remind</button>` : ''}</header>
      <section class="s4-pane am-dash-top" aria-label="Key numbers"><div class="s4-stat-row">${now('Missing PO', p.no_po, p.no_po_amounts)}${now('Missing GR', p.no_gr, p.no_gr_amounts)}
        ${p.po_first.of < FEW ? stat('PO Before the Invoice', '–', since() || 'No invoices yet') : stat('PO Before the Invoice', percent(p.po_first) + '%', all.po_first.of >= FEW ? 'Everyone ' + percent(all.po_first) + '%' : p.po_first.yes + ' of ' + p.po_first.of)}
        ${against('Days to a PO', p.to_po, all.to_po)}${against('Days to a GR', p.to_gr, all.to_gr)}${against('Days to Record', p.to_record, all.to_record)}</div></section>
      ${p.waiting.length ? list('Waiting Now', 'Invoice', p.waiting.map(function (w) { return h`<tr><td>${invoice(w.invoice_id, w.amount, w.currency)}</td><td>${came(w.invoice_id)}</td><td class="s4-num"><span class="${w.days > OLD && w.missing !== 'check' ? 'am-old' : ''}">${w.why || WHAT[w.missing]}</span>${w.days == null ? '' : h`<small>${days(w.days)}</small>`}</td></tr>`; })) : ''}
      ${p.early.length ? list('Received Without a PO', 'PO After', p.early.map(function (e) { return h`<tr><td>${invoice(e.invoice_id)}</td><td>${came(e.invoice_id)}</td><td class="s4-num">${e.days == null ? 'Not known' : days(e.days)}</td></tr>`; })) : ''}`);
  }
  page.addEventListener('s4-open', function (e) {
    if (e.target !== page) return; if (!e.detail.id) return e.preventDefault();
    if (who !== e.detail.id) $('person-work').scrollTop = 0;
    who = e.detail.id; page.dataset.title = who; person();
  });
  page.addEventListener('click', function (e) {
    if (e.target.closest('#person-remind')) { AP.go('reminders'); if (AP.remindersView.show) AP.remindersView.show(who); }
    if (e.target.closest('#person-copy')) AP.toClipboard(who + '\n' + summary(byName(who)), {}).then(function (ok) { if (ok) AP.say('Summary for ' + who + ' copied'); });
  });

  AP.bar('metrics', function () {
    var p = P();
    return { note: '', actions: h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="metrics-period" data-menu="metrics-periods">${AP.icon('calendar')}${p ? p.label : 'Last 12 Months'}</button><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-cmd="export">${AP.icon('export')}Export</button>` };
  });
  $('metrics-periods').addEventListener('s4-select', function (e) {
    var item = e.detail.item; if (!item || item.dataset.period === period) return;
    period = item.dataset.period;
    $('metrics-periods').querySelectorAll('[data-period]').forEach(function (b) { b.setAttribute('aria-checked', String(b === item)); });
    render();
  });
  AP.on('data', render);
  new ResizeObserver(charts).observe($('metrics'));
})();
