/* Overview (AP_Design.md §5.1): the day at a glance. Counts by status and by flag, the aging bands (Decisions 42), the
   oldest open invoices, the export dates and what needs attention. Every number opens the Invoices register filtered to
   it. Python counts (sapdata_overview); this view only draws. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var OPEN = ['Pending', 'Ready to Record', 'Recorded'];
  var TO_RECORD = ['Pending', 'Ready to Record'];
  var section = null;

  function html() {
    return '<div class="ap-ov">' +
      '<div class="s4-states" data-ov-states data-state="loading">' +
        '<div data-when="loading" class="ap-sd-skeleton"><div class="s4-skeleton" data-shape="card"></div><div class="s4-skeleton" data-shape="card"></div></div>' +
        '<div data-when="ready" data-ov-body></div>' +
        AP.views.empty({ when: 'empty', icon: 'dashboard', title: 'Nothing to Show Yet', text: 'AP has no invoices yet. Add one from the Inbox, or import the tracker to fill the record.', textAttrs: 'data-ov-empty' }) +
        AP.views.empty({ when: 'error', icon: 'warning', title: 'Couldn’t Count the Invoices', text: 'AP could not read the record. Nothing was changed.', textAttrs: 'data-ov-error',
          action: '<button class="s4-button" type="button" data-retry>Try Again</button>' }) +
      '</div></div>';
  }

  /* a number that opens the register filtered: data-filter holds S4.filter's facet state */
  function link(text, f, cls) {
    return '<button type="button" class="ap-ov-link' + (cls ? ' ' + cls : '') + '" data-filter="' + esc(JSON.stringify(f)) + '">' + text + '</button>';
  }
  function stat(label, value, f, meta) {
    return '<div class="s4-stat"><span class="s4-stat-label">' + esc(label) + '</span><span class="s4-stat-value">' + link(String(value), f) + '</span>' +
      (meta ? '<span class="s4-stat-meta">' + meta + '</span>' : '') + '</div>';
  }

  function draw(d) {
    var s = d.stats, body = section.querySelector('[data-ov-body]');
    var dateText = AP.invoices.dateText;
    var banner = '';
    if (!d.exports || d.exports.stale) {
      banner = '<div class="s4-banner" role="status" data-tone="error"><span class="s4-icon" data-icon="warning"></span>' +
        '<p class="s4-banner-text">' + (d.exports ? 'SAP exports are from ' + esc(dateText(d.exports.as_of)) + '. Load today’s exports.' : 'No SAP exports have been loaded yet. Load today’s exports.') + '</p>' +
        '<div class="s4-banner-actions"><button class="s4-button" data-variant="text" type="button" data-go-sapdata>Go to SAP Data</button></div></div>';
    }
    var notRecorded = s.not_recorded.length ? s.not_recorded.map(function (t) { return AP.moneyHtml(t.amount, t.currency); }) : ['<span class="s4-num">$0.00</span>'];
    var stats = '<section class="s4-pane" aria-label="Key Numbers"><div class="s4-stat-row">' +
      stat('Open Invoices', s.open, { status: OPEN }, esc(s.pending + ' Pending')) +
      stat('Ready to Record', s.ready, { status: ['Ready to Record'] }) +
      stat('Awaiting Payment', s.awaiting, { status: ['Recorded'] }) +
      '<div class="s4-stat"><span class="s4-stat-label">Not Recorded</span><span class="s4-stat-value">' + link(notRecorded[0], { status: TO_RECORD }) + '</span>' +
        '<span class="s4-stat-meta">' + (notRecorded.length > 1 ? 'Also ' + notRecorded.slice(1).join(' · ') : 'Pending and Ready to Record') + '</span></div>' +
      '</div></section>';

    var maxAge = Math.max.apply(null, d.aging.map(function (b) { return b.count; }).concat([1]));
    var aging = '<section class="s4-pane ap-ov-aging" aria-labelledby="ov-age"><h2 class="s4-pane-title" id="ov-age">Open by Age</h2>' +
      '<p class="s4-pane-supporting">Days since received: Pending, Ready to Record and Recorded.</p>' +
      '<figure class="s4-chart" data-type="column" data-name="Invoices" data-no-table data-labels="' + esc(d.aging.map(function (b) { return b.band + ' Days'; }).join(',')) + '" data-values="' + d.aging.map(function (b) { return b.count; }).join(',') + '">' +
        '<figcaption class="s4-visually-hidden">Open Invoices by Age</figcaption></figure>' +
      '<ul class="ap-ov-bands">' + d.aging.map(function (b) {
        return '<li>' + link('<span>' + esc(b.band) + ' Days</span><b class="s4-num">' + b.count + '</b>', { status: OPEN, age_band: [b.band] }) + '</li>';
      }).join('') + '</ul>' + (maxAge ? '' : '') + '</section>';

    var flagTotal = d.flags.reduce(function (n, f) { return n + f.count; }, 0);
    var flags = '<section class="s4-pane ap-ov-flags" aria-labelledby="ov-flags"><h2 class="s4-pane-title" id="ov-flags">Flags on Open Invoices</h2>' +
      '<p class="s4-pane-supporting">Why invoices are still Pending. An invoice with several flags counts under each.</p>' +
      (d.flags.length ? '<ul class="s4-list" data-density="compact">' + d.flags.map(function (f) {
        return '<li><button type="button" class="s4-list-item" data-filter="' + esc(JSON.stringify({ status: TO_RECORD, flag: [f.label] })) + '">' +
          '<span class="s4-list-content"><span class="s4-list-headline">' + esc(f.label) + '</span></span>' +
          '<span class="s4-list-trailing"><span class="s4-list-amount s4-num">' + f.count + '</span></span></button></li>';
      }).join('') + '</ul>' : '<p class="ap-sd-note">No open invoice has a flag.</p>') +
      (flagTotal ? '<p class="ap-ov-foot">' + flagTotal + ' flags on ' + (s.pending + s.ready) + ' invoices not recorded yet.</p>' : '') + '</section>';

    var att = d.attention.map(function (a) {
      var act = a.kind === 'exports' ? '<button class="s4-button" data-variant="text" type="button" data-go-sapdata>SAP Data</button>' :
        a.kind === 'flag' ? link('Show', { status: TO_RECORD, flag: [a.flag] }, 'ap-ov-show') :
        a.kind === 'age' ? link('Show', { status: OPEN, age_band: [a.band] }, 'ap-ov-show') : '';
      return '<li class="ap-ov-att"><div class="ap-ov-att-row"><span class="s4-status"' + (a.tone === 'error' ? ' data-tone="error"' : ' data-tone="warning"') + '>' +
        (a.tone === 'error' ? 'Late' : 'Look') + '</span><span class="ap-ov-att-text">' + esc(a.text) + '</span>' + act + '</div>' +
        (a.invoices ? AP.sapdata.invoiceList(a.invoices, function (x) { return x.reason; }) : '') + '</li>';
    }).join('');
    var attention = '<section class="s4-pane ap-ov-attention" aria-labelledby="ov-att"><h2 class="s4-pane-title" id="ov-att">Needs Attention</h2>' +
      (att ? '<ul class="ap-ov-att-list">' + att + '</ul>' : '<p class="ap-sd-note">Nothing needs attention.</p>') + '</section>';

    var oldest = '<section class="s4-pane ap-ov-oldest" aria-labelledby="ov-old"><h2 class="s4-pane-title" id="ov-old">Oldest Not Recorded</h2>' +
      (d.oldest.length ? AP.sapdata.invoiceList(d.oldest, function (x) {
        return x.age_days + ' days · ' + x.status + (x.flags.length ? ' · ' + x.flags.join(', ') : '');
      }) : '<p class="ap-sd-note">Every invoice is recorded.</p>') + '</section>';

    var exportsPane = '<section class="s4-pane ap-ov-exports" aria-labelledby="ov-exp"><h2 class="s4-pane-title" id="ov-exp">SAP Exports</h2>' +
      (d.exports ? '<p class="s4-pane-supporting">Exports of ' + esc(dateText(d.exports.as_of)) + ', loaded ' + esc(AP.sapdata.when(d.exports.at)) + ' by ' + esc(d.exports.by) + '.</p>' +
        '<dl class="s4-dl">' + d.exports.files.map(function (f) {
          return '<div class="s4-dl-row"><dt>' + esc(f.title) + '</dt><dd class="s4-num">' + esc(dateText(f.date)) + '</dd></div>';
        }).join('') + '</dl>' : '<p class="s4-pane-supporting">None loaded yet.</p>') +
      '<button class="s4-button" data-variant="tonal" type="button" data-go-sapdata><span class="s4-icon" data-icon="refresh"></span>Open SAP Data</button></section>';

    body.innerHTML = banner + stats +
      '<div class="ap-ov-grid">' + aging + flags + attention + '</div>' +
      '<div class="ap-ov-grid ap-ov-grid-2">' + oldest + exportsPane + '</div>';
    S4.init(body);
    S4.states.set(section.querySelector('[data-ov-states]'), 'ready');
  }

  function refresh() {
    if (!section) return;
    var states = section.querySelector('[data-ov-states]');
    AP.api.sapdata_overview().then(function (d) {
      if (AP.isError(d)) {
        if (d.error.code === 'no_database') { S4.states.set(states, 'empty'); return; }
        section.querySelector('[data-ov-error]').textContent = d.error.message;
        S4.states.set(states, 'error'); return;
      }
      draw(d);
    });
  }

  function wire(s) {
    section = s;
    s.dataset.width = 'full';
    s.addEventListener('click', function (e) {
      var f = e.target.closest('[data-filter]');
      if (f) { AP.sapdata.showInvoices(JSON.parse(f.getAttribute('data-filter'))); return; }
      if (e.target.closest('[data-go-sapdata]')) S4.app.go(document.querySelector('.s4-app'), 'sapdata');
    });
    AP.sapdata.wireLinks(s);
    /* reloads on every change to the record and when it is shown (the grey skeleton shows only on the first load) */
    var reload = AP.fresh(s, refresh);
    s.querySelector('[data-ov-states]').addEventListener('s4-retry', reload);
    reload();
    AP.on('backend', reload);
    AP.on('exports-loaded', reload);
    AP.on('lines-changed', reload);
    new MutationObserver(function () { if (!s.hidden) reload(); }).observe(s, { attributes: true, attributeFilter: ['hidden'] });
  }

  AP.views.register('overview', { html: html, wire: wire });
})();
