/* Match (AP_Design.md §6.3): the invoice's PDF beside the vendor's PO lines (ordered, delivered, invoiced, open), the
   receipts, the PRs and what they became, other open invoices on the same POs, and the GR check for each PO in words.
   Opened as the page [data-page="match"] (#invoices/match/<id>) by the command invoice.match. The GR Check pane says
   where the invoice stands now; below it the Match panel (elements/match_panel.js) lets a person tick the PO line(s)
   and goods receipt(s): a GR that covers the invoice marks it Ready to Record (Decisions 48). The GR result always comes
   from Python's calculation (sapdata_match, sapdata_match_check, sapdata_match_pick); this page never computes it. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var page = document.querySelector('[data-page="match"]');
  if (!page) return;
  var root = page.querySelector('[data-match-root]');
  var viewer = null, panel = null, current = null, token = 0;

  var CALL = { Yes: 'GR in Place', Partial: 'Partial GR', No: 'No GR', Unclear: 'A Person Decides' };
  function money(v, cur) { return v == null ? '<span class="ap-sd-quiet">—</span>' : AP.moneyHtml(v, cur); }
  function dateText(iso) { return AP.invoices.dateText(iso); }
  function statusPill(s) { return AP.invoices.statusPill(s); }
  function poStatus(list) {
    return (list && list.length ? list : ['Unknown']).map(function (s) {
      var ok = /^(approved|without release strategy)$/i.test(s);
      return '<span class="s4-status"' + (ok ? '' : ' data-tone="warning"') + '>' + esc(s) + '</span>';
    }).join(' ');
  }

  function shell() {
    root.innerHTML =
      '<header class="s4-subpage-header ap-inv-head"><div class="ap-inv-headline"><h2 class="s4-subpage-title" data-m-title>Match</h2>' +
        '<div class="s4-subpage-meta" data-m-meta></div></div>' +
        '<div class="ap-inv-actions"><button class="s4-button" data-variant="tonal" type="button" data-m-invoice><span class="s4-icon" data-icon="bills"></span>Open Invoice</button></div></header>' +
      '<div class="s4-split ap-inv-split ap-m-split" data-layout="supporting" data-resizable data-resize-key="ap-match">' +
        '<section class="s4-split-pane ap-inv-main" aria-label="Invoice PDF"><div data-m-viewer></div></section>' +
        '<aside class="s4-split-pane ap-inv-side ap-m-side" aria-label="PO lines and GR check"><div data-m-body><div class="s4-pane" data-m-panel></div><div data-m-gr></div><div data-m-prs></div></div></aside>' +
      '</div>';
    root.classList.add('ap-fill');
    S4.init(root);
    root.querySelector('[data-m-invoice]').addEventListener('click', function () {
      if (current) AP.sapdata.openInvoice(current.invoice.id, current.invoice.label);
    });
  }

  function grPane(m) {
    var g = m.gr_check, inv = m.invoice;
    if (!g || !g.available) return '<section class="s4-pane ap-m-gr" aria-label="GR check"><h3 class="s4-title-medium">GR Check Now</h3><p class="ap-sd-note">' + esc((g && g.words) || m.message || '') + '</p></section>';
    var asOf = m.exports && m.exports.as_of ? 'As of the SAP exports of ' + dateText(m.exports.as_of) + (m.exports.fresh ? '' : ' (not today’s: no GR call is made)') + '.' : '';
    var verdict = g.ready ? 'Ready to Record' : 'Pending';
    var parts = g.parts.map(function (p) {
      return '<li class="ap-m-part"><div class="ap-m-part-head"><b class="s4-num">PO ' + esc(p.po) + '</b>' +
        (p.call ? '<span class="s4-status"' + (p.call === 'Yes' ? ' data-tone="success"' : ' data-tone="warning"') + '>' + esc(CALL[p.call]) + '</span>' : '<span class="s4-status" data-tone="warning">Not Checked</span>') +
        '</div><p class="ap-m-words s4-num">' + esc(p.words) + '</p>' +
        '<dl class="s4-dl ap-m-dl">' +
          '<div class="s4-dl-row"><dt>Part of the Invoice</dt><dd>' + money(p.amount, inv.currency) + '</dd></div>' +
          '<div class="s4-dl-row"><dt>Open GR on the PO</dt><dd>' + money(p.open_gr, inv.currency) + '</dd></div>' +
          (p.taken_by_older && p.taken_by_older !== '0' && p.taken_by_older !== '0.00' ? '<div class="s4-dl-row"><dt>Taken by Older Invoices</dt><dd>' + money(p.taken_by_older, inv.currency) + (p.older_invoices.length ? ' (' + esc(p.older_invoices.join(', ')) + ')' : '') + '</dd></div>' : '') +
          (p.tolerance_text != null ? '<div class="s4-dl-row"><dt>Tolerance</dt><dd><span class="s4-num">' + esc(p.tolerance_text) + '</span></dd></div>' : '') +
          (p.variance != null ? '<div class="s4-dl-row"><dt>GR Variance</dt><dd>' + money(p.variance, inv.currency) + '</dd></div>' : '') +
          (p.funds_left != null ? '<div class="s4-dl-row"><dt>Left to Invoice</dt><dd>' + money(p.funds_left, inv.currency) + '</dd></div>' : '') +
        '</dl></li>';
    }).join('');
    var flags = g.flags.concat(g.kept).map(function (f) {
      return '<li><b>' + esc(f.label) + '</b>' + (f.note ? '<span>' + esc(f.note) + '</span>' : '') + '</li>';
    }).join('');
    return '<section class="s4-pane ap-m-gr" aria-labelledby="m-gr"><div class="ap-m-gr-head"><h3 class="s4-title-medium" id="m-gr">GR Check Now</h3>' + statusPill(verdict) + '</div>' +
      '<p class="s4-pane-supporting">' + esc(asOf) + ' Worked out by AP’s calculation: open GR (Delivered − Invoiced) against the net amount, tolerance 0.5% of net and at most 25.00.</p>' +
      (parts ? '<ul class="ap-m-parts">' + parts + '</ul>' : '') +
      (flags ? '<ul class="ap-flag-list">' + flags + '</ul>' : '') +
      (g.ready ? '<p class="ap-sd-note">' + esc(g.reasons[0] || '') + '</p>' : '') + '</section>';
  }

  function prsPane(m) {
    return m.prs && m.prs.length ? '<section class="s4-pane" aria-labelledby="m-prs"><h3 class="s4-title-medium" id="m-prs">Requisitions on the Invoice</h3><ul class="s4-list" data-density="compact">' +
      m.prs.map(function (p) {
        return '<li><div class="s4-list-item"><span class="s4-list-content"><span class="s4-list-headline s4-num">' + (p.minor ? 'Minor PR ' : 'PR ') + esc(p.pr) + '</span>' +
          '<span class="s4-list-supporting">' + esc(p.words) + '</span></span><span class="s4-list-trailing">' + (p.statuses.length ? poStatus(p.statuses) : '') + '</span></div></li>';
      }).join('') + '</ul></section>' : '';
  }

  function header(m) {
    var inv = m.invoice;
    root.querySelector('[data-m-title]').textContent = 'Match · ' + inv.label;
    var meta = statusPill(inv.status) + '<span class="ap-m-meta s4-num">' + AP.moneyHtml(inv.amount, inv.currency) + ' · PO / PR ' + esc(inv.pr_po || '—') + '</span>';
    inv.flags.forEach(function (f) { meta += '<span class="ap-flag-word" title="' + esc(f.note || '') + '">' + esc(f.label) + '</span>'; });
    root.querySelector('[data-m-meta]').innerHTML = meta;
  }

  function draw(m, keepPanel) {
    current = m;
    header(m);
    var gr = root.querySelector('[data-m-gr]'), prs = root.querySelector('[data-m-prs]');
    gr.innerHTML = grPane(m); prs.innerHTML = prsPane(m);
    S4.init(gr); S4.init(prs);
    if (!panel) panel = AP.matchPanel.mount(root.querySelector('[data-m-panel]'), { onPicked: function () { load(m.invoice.id, true); } });
    if (!keepPanel) panel.load(m.invoice.id);
    if (keepPanel) return;
    var v = root.querySelector('[data-m-viewer]');
    if (!viewer) viewer = AP.viewer.mount(v);
    if (m.invoice.doc_id) viewer.load(m.invoice.doc_id);
    else viewer.state(AP.views.empty({ cls: 'ap-viewer-state', icon: 'document', title: 'PDF Not Found', text: 'No PDF is filed for this invoice.' }), false);
  }

  function load(id, keepPanel) {
    var mine = ++token;
    return AP.api.sapdata_match(id).then(function (m) {
      if (mine !== token) return;
      if (AP.isError(m)) {
        current = null;
        root.querySelector('[data-m-title]').textContent = 'Match';
        root.querySelector('[data-m-meta]').innerHTML = '';
        var box = root.querySelector('[data-m-gr]');
        box.innerHTML = AP.views.empty({ icon: 'warning', title: 'Couldn’t Open Match', text: m.error.message });
        root.querySelector('[data-m-panel]').innerHTML = ''; root.querySelector('[data-m-prs]').innerHTML = '';
        S4.init(box); return;
      }
      draw(m, keepPanel);
    });
  }

  shell();
  root.addEventListener('click', function (e) {
    if (e.target.closest('[data-m-panel]')) return;  /* the panel handles its own clicks */
    var o = e.target.closest('[data-open-invoice]');
    if (o && root.contains(o)) AP.sapdata.openInvoice(+o.getAttribute('data-open-invoice'), o.getAttribute('data-label'));
  });
  page.addEventListener('s4-open', function (e) { var id = +(e.detail && e.detail.id); if (id) load(id); });
  page.addEventListener('s4-close', function () { token++; current = null; });
  /* a reload or a link (#invoices/match/12) lands here before s4-open could be heard */
  function ensure() {
    var cur = S4.pages && S4.pages.current(document.querySelector('.s4-app'));
    if (!page.hidden && cur && cur.name === 'match' && +cur.id && !(current && current.invoice.id === +cur.id)) load(+cur.id);
  }
  setTimeout(ensure, 0);
  AP.on('backend', ensure);
  /* a change made elsewhere (the invoice page, Record, Inbox...) refreshes the open page; the panel's own are not heard twice */
  AP.on('record-changed', function (d) { if (!page.hidden && current && !(d && d.from === 'match')) load(current.invoice.id); });
  /* reached again by going Back to it (no s4-open then): read the record afresh */
  new MutationObserver(function () { if (!page.hidden && current) load(current.invoice.id); })
    .observe(page, { attributes: true, attributeFilter: ['hidden'] });
  AP.on('exports-loaded', function () { if (!page.hidden && current) load(current.invoice.id); });
})();
