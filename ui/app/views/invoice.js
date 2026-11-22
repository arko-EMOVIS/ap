/* The invoice page (AP_Design.md §5.4): .s4-subpage[data-page="invoice"], a supporting split with the PDF viewer on the
   left and Details · History on the right. P2 edits one field only, Notes (Enter saves, Escape reverts, Undo in a
   snackbar); status is never typed. Match and Reminders tabs come with P4 and P7. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var page = document.querySelector('[data-page="invoice"]');
  if (!page) return;
  var $ = function (sel) { return page.querySelector(sel); };
  var viewer = null, current = null, token = 0;

  var FIELD_LABEL_FALLBACK = { status: 'Status', created: 'Created' };
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return iso || '';
    return d.toLocaleString('en-US', { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  function dl(rows) {
    return '<dl class="s4-dl">' + rows.filter(function (r) { return r[2] === true || (r[1] != null && r[1] !== ''); }).map(function (r) {
      var empty = r[1] == null || r[1] === '';
      return '<div class="s4-dl-row"><dt>' + esc(r[0]) + '</dt><dd>' + (empty ? '—' : r[3] ? r[1] : esc(r[1])) + '</dd></div>';
    }).join('') + '</dl>';
  }
  /* [label, value, always shown, value is html] */
  function R(label, value, always) { return [label, value, always === true]; }
  function H(label, html, always) { return [label, html, always === true, true]; }

  function header(inv) {
    $('.s4-subpage-title').textContent = (inv.vendor_name || 'Unknown Vendor') + ' · Inv. ' + (inv.invoice_number || 'No Number');
    var meta = AP.invoices.statusPill(inv.status);
    inv.flags.forEach(function (f) { meta += '<span class="ap-flag-word" title="' + esc(f.note || '') + '">' + esc(f.label) + '</span>'; });
    if (!inv.flags.length) meta += '<span class="ap-flag-none">No Flags</span>';
    $('[data-inv-meta]').innerHTML = meta;
  }

  function details(inv) {
    var money = AP.invoices.money({ amount_text: inv.amount, currency: inv.currency });
    var age = inv.age_days != null && AP.invoices.OPEN.indexOf(inv.status) >= 0 ? ' · ' + inv.age_days + ' Days' : '';
    var lines = inv.lines.length ? '<section class="ap-lines" aria-label="PO Lines"><h3 class="s4-title-small">PO Lines</h3><ul class="s4-list" data-density="compact">' +
      inv.lines.map(function (l) {
        return '<li><div class="s4-list-item"><span class="s4-list-content"><span class="s4-list-headline s4-num">' + esc(l.po || l.pr || 'No PO') + '</span>' +
          '<span class="s4-list-supporting">' + esc([l.requestor, l.note].filter(Boolean).join(' · ')) + '</span></span>' +
          '<span class="s4-list-trailing"><span class="s4-list-amount s4-num">' + esc(l.amount ? AP.invoices.money({ amount_text: l.amount, currency: inv.currency }) : 'Not Split') + '</span></span></div></li>';
      }).join('') + '</ul></section>' : '';
    var flags = inv.flags.length
      ? '<ul class="ap-flag-list">' + inv.flags.map(function (f) { return '<li><b>' + esc(f.label) + '</b>' + (f.note ? '<span>' + esc(f.note) + '</span>' : '') + '</li>'; }).join('') + '</ul>'
      : '';
    var out =
      dl([H('Status', AP.invoices.statusPill(inv.status), true), H('Flags', flags || 'None', true),
        R('Vendor', inv.vendor_name, true), R('Vendor ID', inv.vendor_id), R('Company', inv.company_label, true), R('Invoice No.', inv.invoice_number, true),
        R('Invoice Date', AP.invoices.dateText(inv.invoice_date), true), R('Received', AP.invoices.dateText(inv.date_received) + age, true),
        H('Amount', '<span class="s4-num">' + esc(money) + '</span>', true), R('Tax', inv.tax), R('GST', inv.gst), R('QST', inv.qst),
        R('Description', inv.description), R('Requestor', inv.requestor), R('PO / PR', inv.pr_po, true), R('GR', inv.gr), R('GR Variance', inv.gr_variance)]) +
      lines +
      '<h3 class="s4-title-small ap-dl-head">Coding</h3>' +
      dl([R('GL', inv.gl), R('Cost Center / WBS', inv.cost_center), R('Service Period', inv.service_period), R('Passthrough', inv.passthrough),
        R('Passthrough Month', AP.invoices.dateText(inv.passthrough_month)), R('Project', inv.project)]) +
      '<h3 class="s4-title-small ap-dl-head">SAP</h3>' +
      dl([R('SAP Doc #', inv.sap_doc, true), R('Recorder', inv.recorder), R('Date Recorded', AP.invoices.dateText(inv.date_recorded)), R('Paid By', inv.paid_by),
        R('Payment Date', AP.invoices.dateText(inv.payment_date)), R('SAP Payment #', inv.sap_payment), R('Reviewed By', inv.reviewed_by),
        R('Follow-Up Attempts', inv.follow_up_attempts == null ? '' : String(inv.follow_up_attempts)), R('Follow-Up Date', AP.invoices.dateText(inv.follow_up_date))]) +
      '<div class="s4-inline-edit ap-notes"><label for="inv-notes">Notes</label><input id="inv-notes" maxlength="4000" value="' + esc(inv.notes || '') + '" data-undo-text="Notes changed" autocomplete="off"></div>' +
      '<p class="ap-notes-help">Notes are the one thing you can change here. Enter saves, Escape puts it back.</p>';
    var box = $('[data-inv-details]');
    box.innerHTML = out;
    S4.init(box);
    var input = box.querySelector('#inv-notes'), wrapEl = input.closest('.s4-inline-edit');
    wrapEl.addEventListener('s4-change', function (e) {
      var value = e.detail.value, previous = e.detail.previous, id = inv.id;
      AP.api.update_notes(id, value).then(function (res) {
        if (AP.isError(res)) { S4.inlineEdit.set(wrapEl, previous == null ? '' : previous); S4.snackbar({ text: res.error.message }); return; }
        if (current && current.invoice.id === id) { current = res; history(res.history); }
      });
    });
  }

  function describe(h) {
    var name = h.field_label || h.field || '';
    if (h.action === 'created') return ['Invoice Added', ''];
    if (h.action === 'status') return ['Status Changed', (h.old || '—') + ' → ' + (h.new || '—')];
    if (h.action === 'edited') return [name + ' Changed', (h.old == null ? 'Blank' : h.old) + ' → ' + (h.new == null ? 'Blank' : h.new)];
    if (h.action === 'lines') return ['PO Lines Changed', h.new || h.note || ''];
    if (h.action === 'flags') return ['Flags Changed', h.new || h.note || ''];
    if (h.action === 'document') return ['PDF Filed', h.new || h.note || ''];
    return [name || FIELD_LABEL_FALLBACK[h.action] || 'Change', h.note || ''];
  }
  function history(list) {
    var box = $('[data-inv-history]');
    if (!list.length) { box.innerHTML = '<p class="ap-notes-help">No changes recorded yet.</p>'; return; }
    box.innerHTML = '<ol class="ap-history" aria-label="History, oldest first">' + list.map(function (h) {
      var d = describe(h);
      return '<li><i aria-hidden="true"></i><b>' + esc(d[0]) + '</b>' + (d[1] ? '<span class="ap-history-change">' + esc(d[1]) + '</span>' : '') +
        '<span class="ap-history-who">' + esc(h.by) + ' · ' + esc(when(h.at)) + '</span></li>';
    }).join('') + '</ol>';
  }

  function showViewer(inv) {
    var el = $('[data-inv-viewer]');
    viewer = AP.viewer.mount(el);
    var ext = viewer.bar.querySelector('[data-act="external"]');
    var doc = inv.documents[0];
    if (doc) {
      if (ext) ext.disabled = false;
      viewer.load(doc.doc_id);
    } else {
      var note = (inv.flags.filter(function (f) { return f.code === 'pdf_not_found'; })[0] || {}).note;
      viewer.token = (viewer.token || 0) + 1; viewer.docId = null; viewer.doc = null; viewer.setEnabled(false);
      if (ext) ext.disabled = true;
      viewer.state('<div class="s4-empty ap-viewer-state"><span class="s4-empty-icon"><span class="s4-icon" data-icon="document"></span></span>' +
        '<h2 class="s4-empty-title">PDF Not Found</h2><p class="s4-empty-text">' + esc((note || 'No PDF is filed for this invoice').replace(/[.\s]+$/, '') + '.') +
        ' The record is kept; the invoice can still be read and its notes changed.</p></div>', false);
    }
  }

  function load(id) {
    var mine = ++token;
    return AP.api.invoice(id).then(function (res) {
      if (mine !== token) return;
      if (AP.isError(res)) {
        $('.s4-subpage-title').textContent = 'Invoice';
        $('[data-inv-meta]').innerHTML = '';
        $('[data-inv-details]').innerHTML = '<div class="s4-empty"><span class="s4-empty-icon"><span class="s4-icon" data-icon="warning"></span></span><h3 class="s4-empty-title">Couldn’t Open This Invoice</h3><p class="s4-empty-text">' + esc(res.error.message) + '</p></div>';
        S4.init($('[data-inv-details]'));
        $('[data-inv-history]').innerHTML = '';
        current = null; return;
      }
      current = res;
      header(res.invoice); details(res.invoice); history(res.history); showViewer(res.invoice);
      AP.emit('invoice-position'); S4.commands.refresh();
    });
  }

  page.addEventListener('s4-open', function (e) {
    var id = +(e.detail && e.detail.id); if (!id) return;
    AP.invoices.state.current = id;
    load(id);
  });
  /* a reload or a link (#invoices/invoice/12) lands here before the first s4-open could be heard: read the address */
  function ensure() {
    var cur = S4.pages && S4.pages.current(document.querySelector('.s4-app'));
    if (!page.hidden && cur && cur.name === 'invoice' && +cur.id && !(current && current.invoice.id === +cur.id)) { AP.invoices.state.current = +cur.id; load(+cur.id); }
  }
  setTimeout(ensure, 0);
  AP.on('backend', ensure);
  page.addEventListener('s4-close', function () { token++; current = null; S4.commands.refresh(); });

  AP.invoicePage = {
    current: function () { return current && current.invoice; },
    isOpen: function () { return !page.hidden; }
  };
  $('[data-inv-acrobat]').addEventListener('click', function () { if (viewer) viewer.openExternal(); });
  document.getElementById('inv-more').addEventListener('s4-select', function (e) {
    var inv = AP.invoicePage.current(); if (!inv) return;
    if (e.detail.value === 'copyno') AP.invoices.copyText(inv.invoice_number || '', 'Copied ' + (inv.invoice_number || 'invoice number'));
    if (e.detail.value === 'copytext') AP.invoices.copyText(AP.invoices.label(inv), 'Copied ' + AP.invoices.label(inv));
  });
})();
