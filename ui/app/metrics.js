/* Metrics: how the work is going, in a page that can be shown to someone. Each chart answers one question, and the line
   above it says the answer. Currencies are never added together. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store;
  function m3(iso) { return AP.month(iso).slice(0, 3); }
  function median(a) { a = a.filter(function (x) { return x != null; }).sort(function (x, y) { return x - y; }); return a.length ? a[Math.floor(a.length / 2)] : null; }
  /* one heading: what the chart says. Its name for a screen reader adds what is drawn */
  function fig(id, type, title, say, extra, wide) { return h`<section class="s4-pane am-chart${wide ? ' am-lead' : ''}" aria-label="${title}"><figure class="s4-chart" id="${id}" data-chart data-type="${type}" ${extra || ''}><figcaption class="s4-chart-title">${say}</figcaption></figure></section>`; }

  function render() {
    var el = AP.$('metrics'), M = S.snap.metrics, st = M.stages, mo = M.months.slice(-12);
    if (!st.length && !mo.length) { AP.draw(el, AP.empty('chart', 'No Numbers Yet', 'They show up once the tracker has invoices.')); return; }
    var open = st.reduce(function (a, s) { return a + s.count; }, 0), by = {};
    st.forEach(function (s) { s.amounts.forEach(function (a) { by[a.currency] = (by[a.currency] || 0) + a.amount; }); });
    var cur = Object.keys(by).sort(function (a, b) { return by[b] - by[a]; });
    var you = M.people.filter(function (p) { return p.name === 'You'; })[0], mine = you ? you.count : 0; /* as in Waiting On, the list and the export */
    var lastM = mo[mo.length - 1] || {}, firstM = mo.filter(function (x) { return x.days_to_record != null; })[0] || {}, old = M.aging[M.aging.length - 1], deep = M.aging.filter(function (a) { return a.count; }).pop();
    var hist = M.history, dh = hist.length > 1 ? hist[hist.length - 1].open - hist[0].open : 0;
    var others = M.people.filter(function (p) { return p.name && p.name !== 'You'; }).slice(0, 6), rec = mo.reduce(function (a, x) { return a + x.recorded - x.received; }, 0);
    var rd = mo.filter(function (x) { return x.days_to_record != null; }), pd = mo.filter(function (x) { return x.days_to_pay != null; });
    var faster = firstM.days_to_record != null && lastM.days_to_record != null ? firstM.days_to_record - lastM.days_to_record : 0;

    if (AP.draw(el, h`
      <section class="s4-pane am-lead" aria-label="Key numbers"><div class="s4-stat-row" data-many="${cur.length > 2}">
        <div class="s4-stat" data-size="hero"><span class="s4-stat-label">Open Invoices</span><span class="s4-stat-value">${open}</span><span class="s4-stat-meta">${mine} ${mine === 1 ? 'waits' : 'wait'} for you</span></div>
        ${cur.map(function (c) { return h`<div class="s4-stat"><span class="s4-stat-label">Open in ${c}</span><span class="s4-stat-value">${AP.short(by[c], c)}</span><span class="s4-stat-meta">${AP.n(S.snap.invoices.filter(function (i) { return S.OPEN.indexOf(i.stage) >= 0 && i.currency === c; }).length, 'invoice')}</span></div>`; })}
        ${lastM.days_to_record != null ? h`<div class="s4-stat"><span class="s4-stat-label">Days to Record</span><span class="s4-stat-value">${lastM.days_to_record}</span><span class="s4-stat-meta">${faster > 0 ? AP.n(faster, 'day') + ' faster than in ' + AP.month(firstM.month) : faster < 0 ? AP.n(-faster, 'day') + ' slower than in ' + AP.month(firstM.month) : 'Median, ' + AP.month(lastM.month)}</span></div>` : ''}
        ${old ? h`<div class="s4-stat"><span class="s4-stat-label">${old.name}</span><span class="s4-stat-value">${old.count}</span><span class="s4-stat-meta">${old.oldest_days ? 'The oldest is ' + old.oldest_days + ' days' : 'Nothing that old'}</span></div>` : ''}
      </div>
      ${open ? h`<ol class="am-band" aria-label="Open invoices by stage">${st.filter(function (s) { return s.count; }).map(function (s) { return h`<li data-you="${s.stage === 'ready' || s.stage === 'to_pay'}" style="flex-grow: ${s.count}"><b>${s.count}</b><span>${S.STAGE[s.stage]}</span></li>`; })}</ol>` : ''}</section>
      ${others.length ? fig('m-people', 'bar', 'Open Invoices by Person', 'Waiting On: ' + others[0].name + ' Has the Most, ' + others[0].count) : ''}
      ${M.aging.length ? fig('m-age', 'bar', 'Open Invoices by Age', deep ? 'Age: ' + AP.n(deep.count, 'Invoice') + ' at ' + deep.name : 'Nothing Is Open') : ''}
      ${rd.length ? fig('m-days', 'column', 'Median Days to Record by Month', 'Days to Record: ' + (faster ? (faster > 0 ? 'Down' : 'Up') + ' from ' + firstM.days_to_record + ' to ' + lastM.days_to_record : 'Median by Month')) : ''}
      ${pd.length ? fig('m-pay', 'column', 'Median Days to Pay by Month', 'Days to Pay: ' + pd[pd.length - 1].days_to_pay + ' in ' + AP.month(pd[pd.length - 1].month)) : ''}
      ${mo.length ? fig('m-flow', 'column', 'Received and Recorded by Month', 'Received and Recorded: ' + (rec >= 0 ? 'Keeping Up' : AP.n(-rec, 'Invoice') + ' Behind This Year'), h`data-legend="toggle"`, hist.length < 2) : ''}
      ${hist.length > 1 ? fig('m-trend', 'area', 'Open Invoices by Day', 'Open Invoices: ' + (dh ? Math.abs(dh) + (dh < 0 ? ' Fewer' : ' More') + ' Than on ' : 'The Same as on ') + AP.monthDay(hist[0].day)) : ''}`)) {
      el._due = true;
    }
    chart();
    function chart() {
      if (!el._due || !el.getClientRects().length) return;
      el._due = false;
      var one = function (id, labels, name, values) { if (AP.$(id)) S4.chart(AP.$(id), { labels: labels, series: [{ name: name, values: values }] }); };
      one('m-people', others.map(function (p) { return p.name; }), 'Invoices', others.map(function (p) { return p.count; }));
      one('m-age', M.aging.map(function (a) { return a.name; }), 'Invoices', M.aging.map(function (a) { return a.count; }));
      one('m-trend', hist.map(function (d) { return m3(d.day) + ' ' + (+d.day.slice(8, 10)); }), 'Open', hist.map(function (d) { return d.open; }));
      if (AP.$('m-flow')) S4.chart(AP.$('m-flow'), { labels: mo.map(function (x) { return m3(x.month); }), series: [{ name: 'Received', values: mo.map(function (x) { return x.received; }) }, { name: 'Recorded', values: mo.map(function (x) { return x.recorded; }) }] });
      /* one chart each, on the months that have a number: Orion draws a missing value as 0, and 0 days would be wrong (Orion #45) */
      one('m-days', rd.map(function (x) { return m3(x.month); }), 'Days', rd.map(function (x) { return x.days_to_record; }));
      one('m-pay', pd.map(function (x) { return m3(x.month); }), 'Days', pd.map(function (x) { return x.days_to_pay; }));
    }
    AP.metricsDraw = chart;
  }
  AP.on('data', render);
  new ResizeObserver(function () { if (AP.metricsDraw) AP.metricsDraw(); }).observe(AP.$('metrics'));
})();
