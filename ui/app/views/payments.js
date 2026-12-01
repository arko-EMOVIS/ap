/* Payments (AP_Design.md §5.6): Recorded invoices awaiting payment, oldest first, each with Pending Match / Matched and
   whether its vendor has a folder. Pay a row or a selection: Payment Date (today), Paid By (you), the SAP payment number
   you type; AP puts it on the stamp, checks it and files the PDF in the vendor's folder by year and month. A vendor with
   no folder waits: AP never makes one; a person picks one that exists. Nothing is saved until Confirm Paid. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var state = { rows: [], byId: {}, table: null, selected: [], data: null, mode: 'awaiting', section: null };
  var FOLDER_WORD = { ready: 'Folder Ready', confirm: 'Confirm Folder', needed: 'Folder Needed' };

  function th(field, text, attrs, num) {
    return '<th scope="col" data-field="' + field + '"' + (attrs || '') + (num ? ' class="s4-num"' : '') + ' aria-sort="none"><button type="button" class="s4-table-sort">' + text + '<span class="s4-icon" data-icon="chevron-down"></span></button></th>';
  }
  function dmy(iso) { var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || ''); return m ? m[2] + '/' + m[3] + '/' + m[1] : ''; }
  function iso(t) { return AP.record && AP.record.isoDate ? AP.record.isoDate(t) : t; }
  function label(r) { return (r.vendor_name || 'Unknown Vendor') + ' Inv. ' + (r.invoice_number || 'No Number'); }

  function html() {
    return '' +
    '<div class="ap-pay-view">' +
      '<div class="ap-rec-toolbar">' +
        '<div class="s4-button-group" data-connected data-select="single" data-fit="content" data-pay-mode aria-label="Show">' +
          '<button class="s4-button" type="button" value="awaiting" aria-pressed="true">Awaiting Payment</button>' +
          '<button class="s4-button" type="button" value="paid">Paid Recently</button></div>' +
        '<p class="ap-rec-count" data-pay-count aria-live="polite"></p>' +
        '<div class="ap-rec-actions">' +
          '<span class="ap-pay-file"><button class="s4-button" data-variant="text" type="button" disabled aria-describedby="pay-file-why"><span class="s4-icon" data-icon="export"></span>Load Payment File…</button>' +
          '<span class="ap-rec-why" id="pay-file-why">The batch payment file comes later; for now mark each invoice paid by hand.</span></span>' +
          '<button class="s4-button" data-variant="filled" type="button" data-pay-open disabled><span class="s4-icon" data-icon="wallet"></span>Pay Selected…</button>' +
        '</div>' +
      '</div>' +
      '<p class="ap-rec-help" data-pay-hint hidden></p>' +
      '<div class="s4-expand ap-pay-panel" id="pay-panel" hidden><div class="s4-expand-body">' +
        '<h2 class="s4-title-medium" data-pay-title>Pay</h2>' +
        '<p class="ap-rec-help" data-pay-who></p>' +
        '<div class="ap-rec-batch-row">' +
          '<div class="s4-text-field"><label for="pay-date">Payment Date</label><input id="pay-date" autocomplete="off" inputmode="numeric" placeholder="MM/DD/YYYY"></div>' +
          '<div class="s4-text-field"><label for="pay-by">Paid By</label><input id="pay-by" autocomplete="off" maxlength="80"></div>' +
          '<div class="s4-text-field" data-pay-num-field><label for="pay-num">SAP Payment #</label><input id="pay-num" autocomplete="off" inputmode="numeric" maxlength="10" placeholder="1500000000"><div class="s4-text-field-supporting" data-pay-help>10 digits, usually starting 1500. You type it; AP never makes one.</div></div>' +
        '</div>' +
        '<p class="ap-rec-help">Paid By can be you or AUTOPAY. The number goes on the PDF’s stamp, which AP checks before and after, and the PDF is <span data-pay-where>filed in the vendor’s folder by year and month</span>.</p>' +
        '<div class="ap-pay-results" data-pay-results aria-live="polite"></div>' +
        '<div class="s4-expand-actions"><button class="s4-button" data-variant="text" type="button" data-pay-close>Close</button>' +
        '<button class="s4-button" data-variant="filled" type="button" data-pay-confirm disabled>Confirm Paid</button></div>' +
      '</div></div>' +
      '<div class="s4-expand ap-pay-panel" id="pay-folder" hidden><div class="s4-expand-body">' +
        '<h2 class="s4-title-medium" data-folder-title>Vendor Folder</h2>' +
        '<p class="ap-rec-help" data-folder-detail></p>' +
        '<div class="ap-folder-choices" data-folder-choices></div>' +
        '<p class="ap-rec-help">AP never makes a vendor folder. If the folder is not listed, make it in Vendors’ Files first, then open this again.</p>' +
        '<div class="s4-expand-actions"><button class="s4-button" data-variant="text" type="button" data-folder-close>Close</button></div>' +
      '</div></div>' +
      '<div class="s4-states" id="pay-states" data-state="loading">' +
        '<div data-when="loading" data-table-skeleton="8"></div>' +
        '<div class="s4-table-wrap" data-when="ready" data-sticky>' +
          '<table class="s4-table" id="pay-table" data-key="ap-payments" data-resizable>' +
            '<caption class="s4-visually-hidden" data-pay-caption>Recorded invoices awaiting payment, oldest first</caption>' +
            '<thead><tr>' +
              '<th scope="col" data-check><label class="s4-checkbox"><input type="checkbox" aria-label="Select All Shown Invoices"><span class="s4-checkbox-box"></span></label></th>' +
              th('date_recorded', 'Recorded', ' data-pin', true) +
              th('invoice_number', 'Invoice No.', ' data-primary') +
              th('vendor_name', 'Vendor', ' data-fill') +
              th('company_label', 'Company', '') +
              th('amount', 'Amount', '', true) +
              th('sap_doc', 'SAP Doc #', '') +
              th('sap_status', 'SAP Match', '') +
              th('folder_word', 'Vendor Folder', '') +
              th('pay_note', 'Payment', '') +
            '</tr></thead><tbody></tbody>' +
          '</table>' +
        '</div>' +
        AP.views.empty({ when: 'empty', icon: 'wallet', title: 'No Payments Waiting', titleAttrs: 'data-empty-title',
          text: 'No recorded invoice is waiting for payment.', textAttrs: 'data-empty-text' }) +
        AP.views.empty({ when: 'error', icon: 'warning', title: 'Couldn’t Open the List', text: 'AP could not read the invoices. Nothing was changed.', textAttrs: 'data-error-text',
          action: '<button class="s4-button" type="button" data-retry>Try Again</button>' }) +
      '</div>' +
    '</div>';
  }

  function toRow(r, paid) {
    var row = {}; for (var k in r) row[k] = r[k];
    row.amount_text = r.amount; row.amount = r.amount == null ? null : Number(r.amount);
    row.folder_word = r.folder ? FOLDER_WORD[r.folder.state] : '';
    row.pay_note = paid ? (r.paid_by || '') + (r.payment_date ? ' · ' + dmy(r.payment_date) : '') : '';
    row.sap_status = r.sap_status || '';
    return row;
  }

  function wire(section) {
    state.section = section;
    section.dataset.width = 'full';
    var $ = function (s) { return section.querySelector(s); };
    var tableEl = $('#pay-table'), states = $('#pay-states'), count = $('[data-pay-count]'), payBtn = $('[data-pay-open]');
    var cellDate = function (v) { return '<span class="ap-nowrap">' + esc(dmy(v)) + '</span>'; };
    var table = state.table = S4.table(tableEl, {
      id: 'id', noun: 'invoice', nouns: 'invoices',
      cell: {
        date_recorded: function (v, r) { return cellDate(v) + (r.waiting_days != null && state.mode === 'awaiting' ? '<span class="ap-age">' + r.waiting_days + ' days</span>' : ''); },
        invoice_number: function (v, r) {
          return '<button type="button" class="s4-table-link s4-num" data-page-open="invoice" data-page-id="' + r.id + '" data-page-title="' + esc(label(r)) + '">' + esc(v || 'No Number') + '</button>';
        },
        amount: function (v, r) { return AP.moneyHtml(r.amount_text, r.currency); },
        company_label: function (v, r) { return '<span title="' + esc(v || '') + '">' + esc(r.company || v || '') + '</span>'; },
        sap_status: function (v) { return v ? '<span class="s4-status ap-match-pill"' + (v === 'Matched' ? ' data-tone="success"' : '') + '>' + esc(v) + '</span>' : ''; },
        folder_word: function (v, r) {
          if (!r.folder) return '';
          var btn = r.folder.state === 'ready' ? '' : '<button type="button" class="s4-button" data-variant="text" data-folder-pick="' + r.id + '">Choose Folder</button>';
          return '<span class="ap-folder-cell"><span class="ap-folder-word">' + esc(v) + '</span>' + (r.folder.folder ? '<span class="ap-rec-why">' + esc(r.folder.folder) + '</span>' : '') + btn + '</span>';
        },
        pay_note: function (v, r) {
          if (r.status !== 'Paid') return '<span class="ap-rec-why">Not paid yet</span>';
          return r.status === 'Paid' ? '<span class="ap-nowrap">' + esc(v) + '</span>' + (r.sap_payment ? '<span class="ap-rec-why s4-num">' + esc(r.sap_payment) + '</span>' : '') +
            (r.undoable ? '<button type="button" class="s4-button" data-variant="text" data-pay-undo="' + r.id + '">Undo</button>' : '') : '';
        }
      },
      detail: null
    });

    var cols = S4.tableColumns(tableEl); cols.width('amount', 150); cols.width('sap_status', 130); cols.width('folder_word', 220);
    function show() {
      var d = state.data, paid = state.mode === 'paid';
      var rows = (paid ? d.paid : d.invoices).map(function (r) { return toRow(r, paid); });
      state.rows = rows; state.byId = {}; rows.forEach(function (r) { state.byId[r.id] = r; });
      state.selected = state.selected.filter(function (id) { return state.byId[id]; });   /* still ticked in the table */
      tableEl.querySelectorAll('[data-check]').forEach(function (c) { c.hidden = paid; });
      AP.setRows(table, rows);
      count.textContent = paid ? rows.length + ' paid in the last 45 days.' :
        rows.length ? rows.length + (rows.length === 1 ? ' invoice' : ' invoices') + ' awaiting payment' + (AP.mode === 'folder' ? '.' : ': ' + d.counts.matched + ' Matched, ' + d.counts.pending + ' Pending Match.') : '';
      $('[data-pay-where]').textContent = AP.mode === 'folder' ? 'moved to Paid Invoices' : 'filed in the vendor’s folder by year and month';
      var hint = $('[data-pay-hint]'), hintText = d.hint && AP.mode === 'folder'
        ? 'This demo folder has no SAP file to check against, so every invoice reads Pending Match. You can still pay them: tick one and press Pay Selected.' : d.hint;
      hint.hidden = !hintText || paid; hint.textContent = hintText || '';
      $('[data-pay-caption]').textContent = paid ? 'Invoices paid recently' : 'Recorded invoices awaiting payment, oldest first';
      var e = states.querySelector('[data-empty-title]');
      if (!rows.length) { e.textContent = paid ? 'Nothing Paid Recently' : 'No Payments Waiting'; states.querySelector('[data-empty-text]').textContent = paid ? 'No invoice was paid in the last 45 days.' : 'No recorded invoice is waiting for payment.'; }
      S4.states.set(states, rows.length ? 'ready' : 'empty');
      sync();
    }
    function sync() { payBtn.disabled = state.mode !== 'awaiting' || !state.selected.length; payBtn.textContent = ''; payBtn.innerHTML = '<span class="s4-icon" data-icon="wallet"></span>' + (state.selected.length > 1 ? 'Pay ' + state.selected.length + ' Selected…' : 'Pay Selected…'); S4.init(payBtn); S4.commands.refresh(); }

    var loaded = false;   /* the grey skeleton only while there is nothing to show */
    var load = AP.fresh(section, function () {
      if (!loaded) S4.states.set(states, 'loading');
      return AP.api.payments_list().then(function (res) {
        if (AP.isError(res)) {
          states.querySelector('[data-error-text]').textContent = res.error.message;
          count.textContent = ''; loaded = false;
          if (res.error.code === 'no_database') { states.querySelector('[data-empty-title]').textContent = 'No Database Yet'; states.querySelector('[data-empty-text]').textContent = res.error.message; S4.states.set(states, 'empty'); }
          else S4.states.set(states, 'error');
          return;
        }
        res.paid.forEach(function (r) { r.undoable = !!state.undoable && state.undoable[r.id]; });
        state.data = res; loaded = true; show();
      });
    });
    state.undoable = {};
    AP.payments = { reload: load, selected: function () { return state.selected.slice(); }, openPay: function () { openPay(); } };
    states.addEventListener('s4-retry', load);
    $('[data-pay-mode]').addEventListener('click', function (e) {
      var b = e.target.closest('button[value]'); if (!b || !state.data) return;
      state.mode = b.value; show();
    });
    tableEl.addEventListener('s4-change', function (e) {
      var d = e.detail || {};
      if (d.type === 'select') { state.selected = (d.rows || []).map(function (r) { return r.id; }); sync(); }
    });

    /* Pay panel */
    var panel = $('#pay-panel'), date = $('#pay-date'), by = $('#pay-by'), num = $('#pay-num'), go = $('[data-pay-confirm]'), help = $('[data-pay-help]'), field = $('[data-pay-num-field]');
    var base = help.textContent;
    function checkPay() {
      var v = num.value.replace(/\s+/g, ''); if (v !== num.value) num.value = v;
      var ok = /^\d{10}$/.test(v), warn = ok && v.indexOf('1500') !== 0;
      field.removeAttribute('data-error');
      help.textContent = warn ? 'This number does not start with 1500, which is how SAP payment numbers usually begin. Check it. The PDF will not be stamped.' : base;
      go.disabled = !(ok && date.value.trim() && by.value.trim() && state.selected.length);
      return warn;
    }
    function openPay() {
      if (!state.selected.length || state.mode !== 'awaiting') return;
      var waiting = state.selected.filter(function (id) { return state.byId[id] && state.byId[id].folder.state !== 'ready'; });
      date.value = dmy(state.data.payment_date); by.value = state.data.paid_by; num.value = '';
      $('[data-pay-title]').textContent = state.selected.length > 1 ? 'Pay ' + state.selected.length + ' Invoices' : 'Pay ' + label(state.byId[state.selected[0]]);
      $('[data-pay-who]').textContent = (state.selected.length > 1 ? 'One SAP payment number goes on all of them. ' : '') +
        (waiting.length ? waiting.length + (waiting.length === 1 ? ' of these has' : ' of these have') + ' no confirmed vendor folder and will wait: choose the folder first.' : '');
      $('[data-pay-results]').innerHTML = '';
      S4.expand.open(S4.util ? panel : panel); checkPay(); num.focus();
    }
    payBtn.addEventListener('click', openPay);
    [num, date, by].forEach(function (i) { i.addEventListener('input', checkPay); });
    $('[data-pay-close]').addEventListener('click', function () { S4.expand.close(panel); });
    function confirmPay() {
      if (go.disabled) return;
      var ids = state.selected.slice(), number = num.value.trim(), warn = number.indexOf('1500') !== 0;
      go.disabled = true;
      AP.api.payments_pay(ids, iso(date.value), by.value, number, warn).then(function (res) {
        if (AP.isError(res)) { field.dataset.error = res.error.message; S4.snackbar({ text: res.error.message }); checkPay(); return; }
        var lines = res.results.map(function (r) {
          var v = state.byId[r.invoice_id], name = v ? label(v) : 'Invoice ' + r.invoice_id;
          return '<li><b>' + esc(name) + '</b>: ' + (r.ok ? 'paid, ' + (r.stamped ? 'stamped and ' : 'not stamped, ') + (AP.mode === 'folder' ? 'moved to ' : 'filed in ') + esc(r.filed_in) : esc(r.message)) + '</li>';
        }).join('');
        $('[data-pay-results]').innerHTML = '<p class="ap-rec-help"><b>' + res.paid + ' paid' + (res.failed ? ', ' + res.failed + ' not' : '') + '.</b></p><ul class="ap-rec-results">' + lines + '</ul>';
        res.results.forEach(function (r) { if (r.ok) state.undoable[r.invoice_id] = true; });
        if (res.paid) {
          var done = res.results.filter(function (r) { return r.ok; }).map(function (r) { return r.invoice_id; });
          S4.snackbar({ text: res.paid + (res.paid === 1 ? ' invoice' : ' invoices') + ' paid and ' + (AP.mode === 'folder' ? 'moved to Paid Invoices' : 'filed') + (res.not_stamped ? ', ' + res.not_stamped + ' not stamped (see their history)' : ', stamped'), action: 'Undo', onAction: function () { undoMany(done); } });
        }
        AP.emit('record-changed', { source: 'payments' });
        if (!res.failed) S4.expand.close(panel);
      });
    }
    go.addEventListener('click', confirmPay);
    panel.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); confirmPay(); } });
    function undoMany(ids) {
      var left = ids.slice(), bad = [];
      (function next() {
        if (!left.length) { S4.snackbar({ text: bad.length ? bad[0] : 'Payment undone. The payment number stays on the PDF; the original is kept.' }); AP.emit('record-changed', { source: 'payments' }); return; }
        var id = left.shift();
        AP.api.payments_undo(id).then(function (r) { if (AP.isError(r)) bad.push(r.error.message); else delete state.undoable[id]; next(); });
      })();
    }
    section.addEventListener('click', function (e) {
      var u = e.target.closest('[data-pay-undo]'); if (u) undoMany([+u.dataset.payUndo]);
      var p = e.target.closest('[data-folder-pick]'); if (p) openFolder(+p.dataset.folderPick);
      if (e.target.closest('[data-folder-close]')) S4.expand.close($('#pay-folder'));
      var c = e.target.closest('[data-folder-choice]');
      if (c) {
        AP.api.payments_pick_folder(+c.dataset.id, c.dataset.folderChoice).then(function (r) {
          if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
          S4.snackbar({ text: 'Folder kept: ' + r.folder }); S4.expand.close($('#pay-folder')); load();
        });
      }
    });
    function openFolder(id) {
      AP.api.payments_folder(id).then(function (r) {
        if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
        $('[data-folder-title]').textContent = 'Folder for ' + (r.vendor || 'This Vendor') + ' (' + r.company + ')';
        $('[data-folder-detail]').textContent = (r.folder ? 'AP proposes “' + r.folder + '”. ' : 'AP has no proposal. ') + r.detail + ' It is not used until you choose it.';
        $('[data-folder-choices]').innerHTML = r.candidates.length ? r.candidates.map(function (f) {
          return '<button type="button" class="s4-button" data-variant="' + (f === r.folder ? 'tonal' : 'outlined') + '" data-folder-choice="' + esc(f) + '" data-id="' + id + '"><span class="s4-icon" data-icon="folder"></span>' + esc(f) + '</button>';
        }).join('') : '<p class="ap-rec-why">This company has no vendor folders yet.</p>';
        S4.init($('[data-folder-choices]')); S4.expand.open($('#pay-folder'));
      });
    }
    load();
    AP.on('backend', load);
  }

  AP.views.register('payments', { html: html, wire: wire });

  /* commands: Mark Paid… replaces its stub; Pay Selected opens the panel for the ticked rows */
  AP.commandsFor('payments', [
    { id: 'invoice.markPaid', label: 'Mark Paid…', group: 'Invoice', icon: 'wallet', keywords: 'pay payment sap 1500',
      enabled: function () {
        var open = AP.invoicePage && AP.invoicePage.isOpen() && AP.invoicePage.current();
        var r = open || (AP.invoices && AP.invoices.current());
        return !!(r && r.status === 'Recorded');
      },
      run: function () { S4.app.go(document.querySelector('.s4-app'), 'payments'); S4.snackbar({ text: 'Tick the invoice, then press Pay Selected.' }); } },
    { id: 'payments.pay', label: 'Pay Selected…', group: 'Invoice', icon: 'wallet', keywords: 'payments pay',
      enabled: function () { return !!(AP.payments && AP.payments.selected().length); }, run: function () { AP.payments.openPay(); } }
  ]);
})();
