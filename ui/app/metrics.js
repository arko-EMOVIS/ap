/* Metrics: how the work is going, in a page that can be shown to someone. Each chart answers one question, and the line
   above it says the answer. Currencies are never added together. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store;
  function m3(iso) { return AP.month(iso).slice(0, 3); }
  function median(a) { a = a.filter(function (x) { return x != null; }).sort(function (x, y) { return x - y; }); return a.length ? a[Math.floor(a.length / 2)] : null; }
  /* one heading: what the chart says. Its name for a screen reader adds what is drawn */
  function fig(id, type, title, say, extra) { return h`<section class="s4-pane am-chart" aria-label="${title}"><figure class="s4-chart" id="${id}" data-chart data-type="${type}" ${extra || ''}><figcaption class="s4-chart-title">${say}</figcaption></figure></section>`; }

  function render() {
    var el = AP.$('metrics'), M = S.snap.metrics, st = M.stages, mo = M.months.slice(-12);
    if (!st.length && !mo.length) { AP.draw(el, AP.empty('chart', 'No Numbers Yet', 'They show up once the tracker has invoices.')); return; }
    var open = st.reduce(function (a, s) { return a + s.count; }, 0), by = {};
    st.forEach(function (s) { s.amounts.forEach(function (a) { by[a.currency] = (by[a.currency] || 0) + a.amount; }); });
    var cur = Object.keys(by).sort(function (a, b) { return by[b] - by[a]; });
    var top = st.slice().sort(function (a, b) { return b.count - a.count; })[0], mine = st.filter(function (s) { return s.stage === 'ready' || s.stage === 'to_pay'; }).reduce(function (a, s) { return a + s.count; }, 0);
    var lastM = mo[mo.length - 1] || {}, firstM = mo.filter(function (x) { return x.days_to_record != null; })[0] || {}, old = M.aging[M.aging.length - 1];
    var hist = M.history, dh = hist.length > 1 ? hist[hist.length - 1].open - hist[0].open : 0;
    var others = M.people.filter(function (p) { return p.name && p.name !== 'You'; }).slice(0, 8), rec = mo.reduce(function (a, x) { return a + x.recorded - x.received; }, 0);
    var faster = firstM.days_to_record != null && lastM.days_to_record != null ? firstM.days_to_record - lastM.days_to_record : 0;

    if (AP.draw(el, h`
      <section class="s4-pane am-lead" aria-label="Key numbers"><div class="s4-stat-row">
        <div class="s4-stat" data-size="hero"><span class="s4-stat-label">Open Invoices</span><span class="s4-stat-value">${open}</span><span class="s4-stat-meta">${mine} are ready for you</span></div>
        ${cur.map(function (c) { return h`<div class="s4-stat"><span class="s4-stat-label">Open in ${c}</span><span class="s4-stat-value">${AP.short(by[c], c)}</span><span class="s4-stat-meta">${AP.n(S.snap.invoices.filter(function (i) { return S.OPEN.indexOf(i.stage) >= 0 && i.currency === c; }).length, 'invoice')}</span></div>`; })}
        ${lastM.days_to_record != null ? h`<div class="s4-stat"><span class="s4-stat-label">Days to Record</span><span class="s4-stat-value">${lastM.days_to_record}</span><span class="s4-stat-meta">${faster > 0 ? AP.n(faster, 'day') + ' faster than in ' + AP.month(firstM.month) : faster < 0 ? AP.n(-faster, 'day') + ' slower than in ' + AP.month(firstM.month) : 'Median, ' + AP.month(lastM.month)}</span></div>` : ''}
        ${old ? h`<div class="s4-stat"><span class="s4-stat-label">${old.name}</span><span class="s4-stat-value">${old.count}</span><span class="s4-stat-meta">${old.oldest_days ? 'The oldest is ' + old.oldest_days + ' days' : 'None'}</span></div>` : ''}
      </div></section>
      ${st.length ? fig('m-stage', 'bar', 'Open Invoices by Stage', top.count ? top.count + ' of ' + open + ' ' + ({ no_po: 'Need a PO', approval: 'Are in Approval', waiting_gr: 'Are Waiting for a GR', ready: 'Are Ready to Record', to_pay: 'Are to Be Paid' }[top.stage]) : 'Nothing Is Open') : ''}
      ${others.length ? fig('m-people', 'bar', 'Open Invoices by Person', 'Waiting On: ' + others[0].name + ' Has the Most, ' + others[0].count) : ''}
      ${mo.length ? fig('m-flow', 'column', 'Received and Recorded by Month', 'Received and Recorded: ' + (rec >= 0 ? 'Keeping Up' : AP.n(-rec, 'Invoice') + ' Behind This Year'), h`data-legend="toggle"`) : ''}
      ${mo.length ? fig('m-days', 'line', 'Median Days to Record and to Pay', 'Days to Record: ' + (faster ? (faster > 0 ? 'Down' : 'Up') + ' from ' + firstM.days_to_record + ' to ' + lastM.days_to_record : 'Steady'), h`data-legend="toggle"`) : ''}
      ${M.aging.length ? fig('m-age', 'column', 'Open Invoices by Age', old.count ? AP.n(old.count, 'Open Invoice') + ' Older Than 60 Days' : 'Nothing Is Older Than 60 Days') : ''}
      ${hist.length > 1 ? fig('m-trend', 'area', 'Open Invoices by Day', 'Open Invoices: ' + (dh ? Math.abs(dh) + (dh < 0 ? ' Fewer' : ' More') + ' Than on ' : 'The Same as on ') + AP.monthDay(hist[0].day)) : ''}`)) {
      el._due = true;
    }
    chart();
    function chart() {
      if (!el._due || !el.getClientRects().length) return;
      el._due = false;
      var one = function (id, labels, name, values) { if (AP.$(id)) S4.chart(AP.$(id), { labels: labels, series: [{ name: name, values: values }] }); };
      one('m-stage', st.map(function (s) { return S.STAGE[s.stage]; }), 'Invoices', st.map(function (s) { return s.count; }));
      one('m-people', others.map(function (p) { return p.name; }), 'Invoices', others.map(function (p) { return p.count; }));
      one('m-age', M.aging.map(function (a) { return a.name; }), 'Invoices', M.aging.map(function (a) { return a.count; }));
      one('m-trend', hist.map(function (d) { return AP.monthDay(d.day); }), 'Open', hist.map(function (d) { return d.open; }));
      if (AP.$('m-flow')) S4.chart(AP.$('m-flow'), { labels: mo.map(function (x) { return m3(x.month); }), series: [{ name: 'Received', values: mo.map(function (x) { return x.received; }) }, { name: 'Recorded', values: mo.map(function (x) { return x.recorded; }) }] });
      var full = mo.filter(function (x) { return x.days_to_record != null && x.days_to_pay != null; });
      if (AP.$('m-days')) S4.chart(AP.$('m-days'), { labels: full.map(function (x) { return m3(x.month); }), series: [{ name: 'To Record', values: full.map(function (x) { return x.days_to_record; }) }, { name: 'To Pay', values: full.map(function (x) { return x.days_to_pay; }) }] });
    }
    AP.metricsDraw = chart;
  }
  AP.on('data', render);
  new ResizeObserver(function () { if (AP.metricsDraw) AP.metricsDraw(); }).observe(AP.$('metrics'));
})();
