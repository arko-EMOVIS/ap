/* Metrics (AP_Design.md §5.8): the counts, the ages, the days and the accrual list, from the database. A range (Week,
   Month, Quarter, Custom) is shared by the tables that depend on dates. Every pane is a table first, with a chart where
   it helps (Orion's chart has its own Table button), and its own Export to Excel, which writes a new dated workbook.
   Money is shown per currency, never mixed. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var state = { range: 'month', start: null, end: null, data: null, root: null };

  function html() {
    return '<div class="ap-met">' +
      '<div class="ap-met-bar">' +
        '<div class="s4-button-group" data-connected data-select="single" data-fit="content" data-met-range aria-label="Range">' +
          '<button class="s4-button" type="button" value="week">Week</button>' +
          '<button class="s4-button" type="button" value="month" aria-pressed="true">Month</button>' +
          '<button class="s4-button" type="button" value="quarter">Quarter</button>' +
          '<button class="s4-button" type="button" value="custom">Custom</button></div>' +
        '<div class="ap-met-custom" data-met-custom hidden>' +
          '<div class="s4-text-field"><label for="met-from">From</label><input id="met-from" type="date" data-met-from></div>' +
          '<div class="s4-text-field"><label for="met-to">To</label><input id="met-to" type="date" data-met-to></div>' +
          '<button class="s4-button" data-variant="tonal" type="button" data-met-apply>Apply</button></div>' +
        '<p class="ap-met-days" data-met-days></p>' +
        '<span class="ap-met-grow"></span>' +
        '<button class="s4-button" data-variant="filled" type="button" data-met-export-all><span class="s4-icon" data-icon="export"></span>Export All to Excel</button>' +
      '</div>' +
      '<div class="ap-met-grid" data-met-grid></div>' +
    '</div>';
  }

  function dateText(iso) { return AP.invoices ? AP.invoices.dateText(iso) : (iso || ''); }
  function cell(c, row) {
    var v = row[c.key];
    if (v == null || v === '') return c.kind === 'days' || c.kind === 'int' ? '<span class="ap-met-none">—</span>' : '';
    if (c.kind === 'money') return AP.moneyHtml(v, row.currency || 'USD');
    if (c.kind === 'date') return esc(dateText(v));
    if (c.kind === 'int' || c.kind === 'days') return '<span class="s4-num">' + esc(v) + '</span>';
    return esc(v);
  }
  function th(c) { return '<th scope="col"' + (c.kind === 'text' ? '' : ' class="s4-num"') + '>' + esc(c.label) + '</th>'; }
  function tableHtml(t) {
    if (!t.rows.length) return '<p class="ap-met-empty">Nothing to show for this range.</p>';
    var body = t.rows.map(function (r) {
      return '<tr>' + t.columns.map(function (c) { return '<td' + (c.kind === 'text' ? '' : ' class="s4-num"') + '>' + cell(c, r) + '</td>'; }).join('') + '</tr>';
    }).join('');
    var foot = '';
    if (t.total) {
      foot = '<tfoot>' + t.total.rows.map(function (r) {
        return '<tr>' + t.columns.map(function (c, i) {
          var v = i === 0 ? t.total.label : (r[c.key] == null ? '' : cell(c, r));
          return '<td' + (i && c.kind !== 'text' ? ' class="s4-num"' : '') + '>' + (i === 0 ? '<b>' + esc(v) + '</b>' : v) + '</td>';
        }).join('') + '</tr>';
      }).join('') + '</tfoot>';
    }
    return '<div class="s4-table-wrap ap-met-table"><table class="s4-table"><caption class="s4-visually-hidden">' + esc(t.title) + '</caption>' +
      '<thead><tr>' + t.columns.map(th).join('') + '</tr></thead><tbody>' + body + '</tbody>' + foot + '</table></div>';
  }
  function chartSpec(t) {
    var ch = t.chart; if (!ch) return null;
    var labels, values;
    if (ch.labels) { labels = ch.labels; values = ch.values; }
    else {
      var rows = t.rows.filter(function (r) { return Number(r[ch.value_key]) > 0; }).slice(0, ch.limit || 10);
      labels = rows.map(function (r) { return String(r[ch.label_key]); }); values = rows.map(function (r) { return Number(r[ch.value_key]); });
    }
    if (!values.some(function (v) { return v > 0; })) return null;
    return { type: ch.type, labels: labels, values: values, title: ch.title, name: ch.name || t.title };
  }
  function pane(t) {
    var spec = chartSpec(t);
    return '<section class="s4-pane ap-met-pane" aria-labelledby="met-' + esc(t.id) + '" data-table-id="' + esc(t.id) + '">' +
      '<div class="ap-met-head"><h2 class="s4-pane-title" id="met-' + esc(t.id) + '">' + esc(t.title) + '</h2>' +
        '<button class="s4-button" data-variant="text" type="button" data-met-export="' + esc(t.id) + '">Export to Excel</button></div>' +
      (t.note ? '<p class="s4-pane-supporting">' + esc(t.note) + '</p>' : '') +
      (spec ? '<figure class="s4-chart" data-type="' + esc(spec.type) + '" data-name="' + esc(spec.name) + '"><figcaption class="s4-chart-title">' + esc(spec.title) + '</figcaption></figure>' : '') +
      tableHtml(t) + '</section>';
  }

  function draw(root) {
    var d = state.data, grid = root.querySelector('[data-met-grid]');
    root.querySelector('[data-met-days]').textContent = d ? 'Dates ' + dateText(d.start) + ' to ' + dateText(d.end) + '. Open-invoice tables are as of ' + dateText(d.today) + '.' : '';
    if (!d) return;
    grid.innerHTML = d.tables.map(pane).join('');
    S4.init(grid);
    d.tables.forEach(function (t) {
      var spec = chartSpec(t); if (!spec) return;
      var fig = grid.querySelector('[data-table-id="' + t.id + '"] .s4-chart');
      if (fig && S4.chart) S4.chart(fig, { labels: spec.labels, series: [{ name: spec.name, values: spec.values }] });
    });
  }
  var reload = null;   /* the coalescing load (AP.fresh), set in wire */
  function load(root) {
    return AP.api.metrics_overview(state.range, state.start, state.end).then(function (r) {
      var grid = root.querySelector('[data-met-grid]');
      if (AP.isError(r)) {
        state.data = null; root.querySelector('[data-met-days]').textContent = '';
        grid.innerHTML = AP.views.empty({ icon: 'chart', title: 'No Metrics Yet', text: r.error.message }); S4.init(grid); return;
      }
      state.data = r; draw(root);
    });
  }
  function exportTable(id) {
    AP.api.metrics_export(id, state.range, state.start, state.end).then(function (r) {
      if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
      S4.snackbar({ text: 'Saved ' + r.name + ' in AP App, Metrics.' });
    });
  }
  function wire(root) {
    state.root = root;
    var custom = root.querySelector('[data-met-custom]');
    root.querySelector('[data-met-range]').addEventListener('s4-change', function (e) {
      var v = (e.detail && e.detail.value) || '';
      if (['week', 'month', 'quarter', 'custom'].indexOf(v) < 0) return;
      state.range = v; custom.hidden = v !== 'custom';
      if (v !== 'custom') { state.start = state.end = null; reload(); }
    });
    root.querySelector('[data-met-apply]').addEventListener('click', function () {
      var a = root.querySelector('[data-met-from]').value, b = root.querySelector('[data-met-to]').value;
      if (!a || !b || a > b) { S4.snackbar({ text: 'Pick a first and a last day, the first not after the last.' }); return; }
      state.start = a; state.end = b; reload();
    });
    root.addEventListener('click', function (e) {
      var b = e.target.closest('[data-met-export]'); if (b) exportTable(b.getAttribute('data-met-export'));
      if (e.target.closest('[data-met-export-all]')) exportTable(null);
    });
    AP.commandsFor('metrics', [
      { id: 'metrics.exportAll', label: 'Export Metrics to Excel', group: 'File', keywords: 'metrics workbook xlsx', run: function () { exportTable(null); } }
    ]);
    reload = AP.fresh(root, function () { return load(root); });
    reload();
    AP.on('backend', reload);
  }

  AP.metrics = { state: state, reload: function () { if (reload) return reload(); } };
  AP.views.register('metrics', { html: html, wire: wire });
})();
