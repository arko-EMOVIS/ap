/* Match (AP_Design.md §6.3): the invoice's PDF beside the vendor's PO lines (ordered, delivered, invoiced, open), the
   receipts, the PRs and what they became, other open invoices on the same POs, and the GR check for each PO in words.
   Opened as the page [data-page="match"] (#invoices/match/<id>) by the command invoice.match. Read-only, except the
   marked Use These Lines: the POs a person ticks (with an amount each) become the invoice's lines. The GR result always
   comes from Python's calculation (sapdata_match, sapdata_use_lines); this page never computes it. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var page = document.querySelector('[data-page="match"]');
  if (!page) return;
  var root = page.querySelector('[data-match-root]');
  var viewer = null, current = null, token = 0;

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
        '<aside class="s4-split-pane ap-inv-side ap-m-side" aria-label="PO lines and GR check"><div data-m-body></div></aside>' +
      '</div>';
    root.classList.add('ap-fill');
    S4.init(root);
    root.querySelector('[data-m-invoice]').addEventListener('click', function () {
      if (current) AP.sapdata.openInvoice(current.invoice.id, current.invoice.label);
    });
  }

  function grPane(m) {
    var g = m.gr_check, inv = m.invoice;
    if (!g || !g.available) return '<section class="s4-pane ap-m-gr" aria-label="GR check"><h3 class="s4-title-medium">GR Check</h3><p class="ap-sd-note">' + esc((g && g.words) || m.message || '') + '</p></section>';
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
    return '<section class="s4-pane ap-m-gr" aria-labelledby="m-gr"><div class="ap-m-gr-head"><h3 class="s4-title-medium" id="m-gr">GR Check</h3>' + statusPill(verdict) + '</div>' +
      '<p class="s4-pane-supporting">' + esc(asOf) + ' Worked out by AP’s calculation: open GR (Delivered − Invoiced) against the net amount, tolerance 0.5% of net and at most 25.00.</p>' +
      (parts ? '<ul class="ap-m-parts">' + parts + '</ul>' : '') +
      (flags ? '<ul class="ap-flag-list">' + flags + '</ul>' : '') +
      (g.ready ? '<p class="ap-sd-note">' + esc(g.reasons[0] || '') + '</p>' : '') + '</section>';
  }

  function poTable(b, inv, editable, i) {
    var lines = b.lines.map(function (ln) {
      return '<tr><td data-wrap><span class="s4-num">' + esc(ln.item) + '</span><span class="ap-sd-quiet ap-sd-sub">' + esc(ln.short_text) + '</span></td>' +
        '<td class="s4-num">' + money(ln.ordered, b.currency) + '</td><td class="s4-num">' + money(ln.delivered, b.currency) + '</td>' +
        '<td class="s4-num">' + money(ln.invoiced, b.currency) + '</td><td class="s4-num">' + money(ln.open, b.currency) + '</td></tr>';
    }).join('');
    var others = b.other_invoices.length ? '<p class="ap-m-others">Other open invoices on this PO: ' + b.other_invoices.map(function (o) {
      return '<button type="button" class="s4-table-link" data-open-invoice="' + o.id + '" data-label="' + esc(o.label) + '">' + esc(o.label) + '</button> (' + esc(o.status) + ')';
    }).join(', ') + '</p>' : '';
    var pick = editable ? '<div class="ap-m-pick"><label class="s4-checkbox"><input type="checkbox" data-pick="' + esc(b.po) + '"' + (b.named ? ' checked' : '') + '><span class="s4-checkbox-box"></span>Use This PO</label>' +
      '<div class="s4-text-field ap-m-amount"><label for="m-amt-' + i + '">Amount on This PO</label><input id="m-amt-' + i + '" inputmode="decimal" autocomplete="off" data-amount="' + esc(b.po) + '" value="' +
        esc(b.named && inv.lines.length > 1 ? (inv.lines.filter(function (l) { return l.po === b.po; })[0] || {}).amount || '' : '') + '"></div></div>' : '';
    return '<section class="ap-m-po" aria-label="PO ' + esc(b.po) + '">' +
      '<div class="ap-m-po-head"><h4 class="s4-title-small s4-num">PO ' + esc(b.po) + '</h4>' +
        (b.named ? '<span class="s4-status" data-tone="primary">On the Invoice</span>' : '<span class="s4-status">Same Vendor</span>') + poStatus(b.statuses) +
        '<span class="ap-m-po-sum s4-num">Open GR ' + money(b.open_gr, b.currency) + ' · Left to Invoice ' + money(b.funds_left, b.currency) + '</span></div>' +
      '<div class="s4-table-wrap"><table class="s4-table ap-m-table" data-density="compact"><caption class="s4-visually-hidden">PO ' + esc(b.po) + ' lines</caption><thead><tr>' +
        '<th scope="col">Item</th><th scope="col" class="s4-num">Ordered</th>' +
        '<th scope="col" class="s4-num">Delivered</th><th scope="col" class="s4-num">Invoiced</th><th scope="col" class="s4-num">Open GR</th></tr></thead><tbody>' + lines + '</tbody>' +
        (b.lines.length > 1 ? '<tfoot><tr><th scope="row">PO Total</th><td class="s4-num">' + money(b.ordered, b.currency) + '</td><td class="s4-num">' + money(b.delivered, b.currency) + '</td><td class="s4-num">' + money(b.invoiced, b.currency) + '</td><td class="s4-num">' + money(b.open_gr, b.currency) + '</td></tr></tfoot>' : '') +
      '</table></div>' + others + pick + '</section>';
  }

  function body(m) {
    var inv = m.invoice;
    if (!m.exports) {
      return grPane(m) + '<section class="s4-pane">' + AP.views.empty({ icon: 'refresh', title: 'No SAP Exports to Show', text: m.message || 'Load today’s exports on SAP Data.' }) + '</section>';
    }
    var editable = inv.editable;
    var pos = m.pos.map(function (b, i) { return poTable(b, inv, editable, i); }).join('');
    var missing = m.missing_pos && m.missing_pos.length ? '<p class="ap-sd-note">Not in the PO list: ' + esc(m.missing_pos.join(', ')) + '.</p>' : '';
    var prs = m.prs.length ? '<section class="s4-pane" aria-labelledby="m-prs"><h3 class="s4-title-medium" id="m-prs">Requisitions on the Invoice</h3><ul class="s4-list" data-density="compact">' +
      m.prs.map(function (p) {
        return '<li><div class="s4-list-item"><span class="s4-list-content"><span class="s4-list-headline s4-num">' + (p.minor ? 'Minor PR ' : 'PR ') + esc(p.pr) + '</span>' +
          '<span class="s4-list-supporting">' + esc(p.words) + '</span></span><span class="s4-list-trailing">' + (p.statuses.length ? poStatus(p.statuses) : '') + '</span></div></li>';
      }).join('') + '</ul></section>' : '';
    var receipts = m.receipts.length ? '<section class="s4-pane" aria-labelledby="m-rec"><h3 class="s4-title-medium" id="m-rec">Goods Receipts</h3>' +
      '<div class="s4-table-wrap"><table class="s4-table ap-m-table" data-density="compact"><caption class="s4-visually-hidden">Goods receipts</caption><thead><tr>' +
      '<th scope="col" class="s4-num">PO</th><th scope="col" class="s4-num">Material Doc.</th><th scope="col" class="s4-num">Posted</th><th scope="col">Movement</th><th scope="col" class="s4-num">Amount</th></tr></thead><tbody>' +
      m.receipts.map(function (r) {
        return '<tr><td class="s4-num">' + esc(r.po) + '</td><td class="s4-num">' + esc(r.material_document) + '</td><td class="s4-num">' + esc(dateText(r.posting_date)) + '</td>' +
          '<td>' + (r.movement_type === '102' ? 'Cancellation (102)' : r.movement_type === '101' ? 'Receipt (101)' : esc(r.movement_type)) + '</td><td class="s4-num">' + money(r.amount, r.currency) + '</td></tr>';
      }).join('') + '</tbody></table></div></section>' : '';
    var use = editable && m.pos.length ? '<div class="ap-m-use"><p class="ap-m-use-note"><span class="s4-icon" data-icon="info"></span>Tick the POs this invoice is for, with the amount on each when there are several. They become the invoice’s lines; the GR check above is then worked out again by AP, never set by hand.</p>' +
      '<button class="s4-button" data-variant="filled" type="button" data-m-use disabled><span class="s4-icon" data-icon="check"></span>Use These Lines</button></div>' : '';
    return grPane(m) +
      '<section class="s4-pane ap-m-pos" aria-labelledby="m-pos"><h3 class="s4-title-medium" id="m-pos">PO Lines</h3>' +
        '<p class="s4-pane-supporting">The POs on the invoice, then the vendor’s other POs with something open' + (m.more_pos ? ' (' + m.more_pos + ' more not shown)' : '') + '.</p>' +
        (pos || '<p class="ap-sd-note">The vendor has no PO in the PO list.</p>') + missing + use + '</section>' +
      prs + receipts;
  }

  function header(m) {
    var inv = m.invoice;
    root.querySelector('[data-m-title]').textContent = 'Match · ' + inv.label;
    var meta = statusPill(inv.status) + '<span class="ap-m-meta s4-num">' + AP.moneyHtml(inv.amount, inv.currency) + ' · PO / PR ' + esc(inv.pr_po || '—') + '</span>';
    inv.flags.forEach(function (f) { meta += '<span class="ap-flag-word" title="' + esc(f.note || '') + '">' + esc(f.label) + '</span>'; });
    root.querySelector('[data-m-meta]').innerHTML = meta;
  }

  function picked() {
    return Array.prototype.slice.call(root.querySelectorAll('[data-pick]:checked')).map(function (c) {
      var po = c.getAttribute('data-pick'), amt = root.querySelector('[data-amount="' + po + '"]');
      return { po: po, amount: amt && amt.value.trim() ? amt.value.trim() : null };
    });
  }
  function syncUse() { var b = root.querySelector('[data-m-use]'); if (b) b.disabled = !picked().length; }

  function draw(m) {
    current = m;
    header(m);
    var box = root.querySelector('[data-m-body]');
    box.innerHTML = body(m);
    S4.init(box);
    syncUse();
    var v = root.querySelector('[data-m-viewer]');
    if (!viewer) viewer = AP.viewer.mount(v);
    if (m.invoice.doc_id) viewer.load(m.invoice.doc_id);
    else viewer.state(AP.views.empty({ cls: 'ap-viewer-state', icon: 'document', title: 'PDF Not Found', text: 'No PDF is filed for this invoice.' }), false);
  }

  function load(id) {
    var mine = ++token;
    return AP.api.sapdata_match(id).then(function (m) {
      if (mine !== token) return;
      if (AP.isError(m)) {
        current = null;
        root.querySelector('[data-m-title]').textContent = 'Match';
        root.querySelector('[data-m-meta]').innerHTML = '';
        var box = root.querySelector('[data-m-body]');
        box.innerHTML = AP.views.empty({ icon: 'warning', title: 'Couldn’t Open Match', text: m.error.message });
        S4.init(box); return;
      }
      draw(m);
    });
  }

  function use() {
    if (!current) return;
    var id = current.invoice.id, lines = picked();
    var b = root.querySelector('[data-m-use]'); if (b) b.disabled = true;
    AP.api.sapdata_use_lines(id, lines).then(function (r) {
      if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); syncUse(); return; }
      draw(r);
      S4.snackbar({ text: 'Lines set. ' + (r.recomputed ? 'GR check worked out again: ' + (r.gr_check.ready ? 'Ready to Record.' : 'still Pending.') : 'The GR is worked out at the next load of today’s exports.') });
      AP.emit('lines-changed', id);
      if (AP.invoices && AP.invoices.reload) AP.invoices.reload();
    });
  }

  shell();
  root.addEventListener('change', function (e) { if (e.target.matches('[data-pick]')) syncUse(); });
  root.addEventListener('input', function (e) {
    if (e.target.matches('[data-amount]')) { var c = root.querySelector('[data-pick="' + e.target.getAttribute('data-amount') + '"]'); if (c && e.target.value.trim()) c.checked = true; syncUse(); }
  });
  root.addEventListener('click', function (e) {
    if (e.target.closest('[data-m-use]')) use();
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
  AP.on('exports-loaded', function () { if (!page.hidden && current) load(current.invoice.id); });
})();
