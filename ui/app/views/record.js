/* Record in SAP (AP_Design.md §5.5): the Ready to Record invoices, oldest first. Opening one goes to the Record Invoice
   page (views/record_invoice.js). "Record a Batch…" opens a panel above the list: paste SAP's posted list, see the pairs
   and the lines that could not be paired, Confirm All. Nothing is changed until a person confirms; nothing is guessed. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var state = { rows: [], byId: {}, table: null, section: null, pairs: null };

  function app() { return document.querySelector('.s4-app'); }
  function label(r) { return (r.vendor_name || 'Unknown Vendor') + ' Inv. ' + (r.invoice_number || 'No Number'); }
  function openPage(id) {
    var r = state.byId[id];
    S4.pages.open(app(), 'record-invoice', { id: String(id), title: r ? label(r) : 'Record Invoice' });
  }
  function th(field, text, attrs, num) {
    return '<th scope="col" data-field="' + field + '"' + (attrs || '') + (num ? ' class="s4-num"' : '') + ' aria-sort="none"><button type="button" class="s4-table-sort">' + text + '<span class="s4-icon" data-icon="chevron-down"></span></button></th>';
  }

  var STATUS_WORD = { matched: 'Matched', ambiguous: 'Not Paired', not_found: 'Not Found', already_recorded: 'Already Recorded', not_read: 'Could Not Read' };

  function html() {
    return '' +
    '<div class="ap-rec-view">' +
      '<div class="ap-rec-toolbar">' +
        '<p class="ap-rec-count" data-rec-count aria-live="polite"></p>' +
        '<div class="ap-rec-actions">' +
          '<button class="s4-button" data-variant="tonal" type="button" data-rec-batch-toggle aria-expanded="false" aria-controls="rec-batch"><span class="s4-icon" data-icon="bills"></span>Record a Batch…</button>' +
          '<button class="s4-button" data-variant="filled" type="button" data-rec-first disabled><span class="s4-icon" data-icon="check"></span>Record Oldest</button>' +
        '</div>' +
      '</div>' +
      '<div class="s4-expand ap-rec-batch" id="rec-batch" hidden><div class="s4-expand-body">' +
        '<h2 class="s4-title-medium">Record a Batch</h2>' +
        '<p class="ap-rec-help">Paste SAP’s list of posted documents, one per line, for example <span class="s4-num">5500000758 RE 08/03/2026 AceApplications Inv. 5674</span>. AP pairs each line with a Ready invoice by vendor and invoice number. A line it cannot pair clearly is listed, never guessed.</p>' +
        '<div class="s4-text-field"><label for="rec-batch-text">SAP List</label><textarea id="rec-batch-text" rows="6" spellcheck="false" autocomplete="off"></textarea></div>' +
        '<div class="ap-rec-batch-row">' +
          '<div class="s4-text-field"><label for="rec-batch-who">Recorder</label><input id="rec-batch-who" autocomplete="off" maxlength="80"></div>' +
          '<div class="s4-text-field"><label for="rec-batch-date">Date Recorded</label><input id="rec-batch-date" autocomplete="off" inputmode="numeric" placeholder="MM/DD/YYYY"></div>' +
          '<button class="s4-button" data-variant="tonal" type="button" data-rec-pair>Pair Lines</button>' +
        '</div>' +
        '<div class="ap-rec-pairs" data-rec-pairs aria-live="polite"></div>' +
        '<div class="s4-expand-actions">' +
          '<button class="s4-button" data-variant="text" type="button" data-rec-batch-close>Close</button>' +
          '<button class="s4-button" data-variant="filled" type="button" data-rec-confirm-all disabled>Confirm All</button>' +
        '</div>' +
      '</div></div>' +
      '<div class="s4-states" id="rec-states" data-state="loading">' +
        '<div data-when="loading" data-table-skeleton="8"></div>' +
        '<div class="s4-table-wrap" data-when="ready" data-sticky>' +
          '<table class="s4-table" id="rec-table" data-key="ap-record" data-resizable>' +
            '<caption class="s4-visually-hidden">Invoices ready to record, oldest first</caption>' +
            '<thead><tr>' +
              th('date_received', 'Received', ' data-pin', true) +
              th('invoice_number', 'Invoice No.', ' data-primary') +
              th('vendor_name', 'Vendor', ' data-fill') +
              th('company_label', 'Company', '') +
              th('invoice_date', 'Invoice Date', '', true) +
              th('amount', 'Amount', '', true) +
              th('pr_po', 'PO / PR', '') +
              th('requestor', 'Requestor', '') +
              '<th scope="col" data-row-actions data-pin="end"><span class="s4-visually-hidden">Actions</span></th>' +
            '</tr></thead><tbody></tbody>' +
          '</table>' +
        '</div>' +
        AP.views.empty({ when: 'empty', icon: 'check', title: 'Nothing to Record', titleAttrs: 'data-empty-title',
          text: 'No invoice is Ready to Record. An invoice becomes Ready when the goods receipt covers it.', textAttrs: 'data-empty-text' }) +
        AP.views.empty({ when: 'error', icon: 'warning', title: 'Couldn’t Open the List', text: 'AP could not read the invoices. Nothing was changed.', textAttrs: 'data-error-text',
          action: '<button class="s4-button" type="button" data-retry>Try Again</button>' }) +
      '</div>' +
    '</div>';
  }

  function renderPairs(box, res, canConfirm) {
    if (!res.pairs.length) { box.innerHTML = '<p class="ap-rec-help">Nothing was pasted yet.</p>'; return; }
    box.innerHTML = '<p class="ap-rec-help">' + res.matched + ' paired, ' + res.not_paired + ' not paired.</p>' +
      '<div class="s4-table-wrap"><table class="s4-table" data-density="compact"><caption class="s4-visually-hidden">Pairs</caption><thead><tr>' +
      '<th scope="col" class="s4-num">SAP Number</th><th scope="col">Date</th><th scope="col">Text</th><th scope="col">Invoice</th><th scope="col">Result</th></tr></thead><tbody>' +
      res.pairs.map(function (p) {
        return '<tr><td class="s4-num">' + esc(p.sap_doc || '—') + '</td><td class="s4-num">' + esc(p.date || '—') + '</td><td>' + esc(p.text || p.line) + '</td>' +
          '<td>' + esc(p.status === 'matched' ? p.detail : '') + '</td>' +
          '<td><span class="s4-status"' + (p.status === 'matched' ? ' data-tone="success"' : '') + '>' + esc(STATUS_WORD[p.status] || p.status) + '</span>' +
          (p.status !== 'matched' ? '<span class="ap-rec-why">' + esc(p.detail) + '</span>' : '') + (p.warning ? '<span class="ap-rec-why">' + esc(p.warning) + '</span>' : '') + '</td></tr>';
      }).join('') + '</tbody></table></div>';
    var btn = state.section.querySelector('[data-rec-confirm-all]');
    btn.disabled = !(canConfirm && res.matched > 0);
    btn.textContent = res.matched > 1 ? 'Confirm All ' + res.matched : 'Confirm All';
  }

  function wire(section) {
    state.section = section;
    section.dataset.width = 'full';   /* the list uses the whole window, as the register does */
    var tableEl = section.querySelector('#rec-table'), states = section.querySelector('#rec-states');
    var count = section.querySelector('[data-rec-count]'), first = section.querySelector('[data-rec-first]');
    var cellDate = function (v) { return '<span class="ap-nowrap">' + esc(AP.invoices.dateText(v)) + '</span>'; };
    var table = state.table = S4.table(tableEl, {
      id: 'id', noun: 'invoice', nouns: 'invoices',
      cell: {
        date_received: function (v, r) { return cellDate(v) + (r.age_days != null ? '<span class="ap-age">' + r.age_days + ' days</span>' : ''); },
        invoice_number: function (v, r) {
          return '<button type="button" class="s4-table-link s4-num" data-page-open="record-invoice" data-page-id="' + r.id + '" data-page-title="' + esc(label(r)) + '">' + esc(v || 'No Number') + '</button>';
        },
        invoice_date: cellDate,
        amount: function (v, r) { return AP.moneyHtml(r.amount_text, r.currency); },
        company_label: function (v, r) { return '<span title="' + esc(v || '') + '">' + esc(r.company || v || '') + '</span>'; },
        pr_po: function (v) { return String(v == null ? '' : v).split(' ').map(function (p) { return p === '/' ? p : '<span class="ap-nowrap">' + esc(p) + '</span>'; }).join(' '); }
      },
      detail: null
    });

    S4.tableColumns(tableEl).width('amount', 150);
    var loaded = false;   /* the grey skeleton only while there is nothing to show */
    var load = AP.fresh(section, function () {
      if (!loaded) S4.states.set(states, 'loading');
      return AP.api.record_list().then(function (res) {
        if (AP.isError(res)) {
          var big = res.error.code === 'no_database';
          states.querySelector('[data-error-text]').textContent = res.error.message;
          count.textContent = ''; first.disabled = true; loaded = false;
          if (big) { states.querySelector('[data-empty-title]').textContent = 'No Database Yet'; states.querySelector('[data-empty-text]').textContent = res.error.message; S4.states.set(states, 'empty'); }
          else S4.states.set(states, 'error');
          return;
        }
        AP.record.user = res.user; AP.record.today = res.today;
        state.rows = res.invoices.map(function (r) { var row = {}; for (var k in r) row[k] = r[k]; row.amount_text = r.amount; row.amount = r.amount == null ? null : Number(r.amount); return row; });
        state.byId = {}; state.rows.forEach(function (r) { state.byId[r.id] = r; });
        AP.setRows(table, state.rows); loaded = true;
        count.textContent = state.rows.length ? state.rows.length + (state.rows.length === 1 ? ' invoice is' : ' invoices are') + ' Ready to Record, oldest first.' : '';
        first.disabled = !state.rows.length;
        S4.states.set(states, state.rows.length ? 'ready' : 'empty');
        AP.emit('record-loaded', state.rows.length);
      });
    });
    AP.record = AP.record || {};
    AP.record.reload = load;
    AP.record.openPage = openPage;
    states.addEventListener('s4-retry', load);
    first.addEventListener('click', function () { if (state.rows.length) openPage(state.rows[0].id); });

    /* the batch panel */
    var panel = section.querySelector('#rec-batch'), toggle = section.querySelector('[data-rec-batch-toggle]');
    var text = section.querySelector('#rec-batch-text'), who = section.querySelector('#rec-batch-who'), when = section.querySelector('#rec-batch-date');
    var pairsBox = section.querySelector('[data-rec-pairs]'), all = section.querySelector('[data-rec-confirm-all]');
    function today() { var d = new Date(); return ('0' + (d.getMonth() + 1)).slice(-2) + '/' + ('0' + d.getDate()).slice(-2) + '/' + d.getFullYear(); }
    function setPanel(on) {
      if (on) S4.expand.open(panel); else S4.expand.close(panel);
      toggle.setAttribute('aria-expanded', String(on));
    }
    toggle.addEventListener('click', function () {
      var on = toggle.getAttribute('aria-expanded') !== 'true'; setPanel(on);
      if (on) { if (!when.value) when.value = AP.record.dateText(AP.record.today) || today(); if (!who.value) who.value = (AP.record.user || ''); text.focus(); }
    });
    section.querySelector('[data-rec-batch-close]').addEventListener('click', function () { setPanel(false); });
    text.addEventListener('input', function () { all.disabled = true; });
    section.querySelector('[data-rec-pair]').addEventListener('click', function () {
      AP.api.record_batch_pair(text.value).then(function (res) {
        if (AP.isError(res)) { pairsBox.innerHTML = '<p class="ap-rec-why">' + esc(res.error.message) + '</p>'; all.disabled = true; return; }
        state.pairs = res; renderPairs(pairsBox, res, true); S4.init(pairsBox);
      });
    });
    all.addEventListener('click', function () {
      all.disabled = true;
      AP.api.record_batch_confirm(text.value, who.value, AP.record.isoDate(when.value)).then(function (res) {
        if (AP.isError(res)) { S4.snackbar({ text: res.error.message }); all.disabled = false; return; }
        var lines = res.results.map(function (r) { return '<li><span class="s4-num">' + esc(r.sap_doc) + '</span> ' + esc(r.message) + '</li>'; }).join('');
        pairsBox.innerHTML = '<p class="ap-rec-help"><b>' + res.recorded + ' recorded' + (res.failed ? ', ' + res.failed + ' not' : '') + '.</b></p><ul class="ap-rec-results">' + lines + '</ul>';
        S4.snackbar({ text: res.recorded + (res.recorded === 1 ? ' invoice' : ' invoices') + ' recorded and moved' + (res.not_stamped ? ', ' + res.not_stamped + ' not stamped (see their history)' : ', stamped') + (res.failed ? '; ' + res.failed + ' need a look' : '') });
        text.value = ''; AP.emit('record-changed', { source: 'record' });
      });
    });

    load();
    AP.on('backend', load);
  }

  /* MM/DD/YYYY as typed, or an ISO date, to the ISO date Python wants (invalid text is passed on; Python says so) */
  AP.record = AP.record || {};
  AP.record.isoDate = function (t) {
    var m = /^\s*(\d{1,2})\/(\d{1,2})\/(\d{4})\s*$/.exec(t || '');
    return m ? m[3] + '-' + ('0' + m[1]).slice(-2) + '-' + ('0' + m[2]).slice(-2) : String(t || '').trim();
  };
  AP.record.dateText = function (iso) { return AP.invoices.dateText(iso); };
  AP.views.register('record', { html: html, wire: wire });
})();
