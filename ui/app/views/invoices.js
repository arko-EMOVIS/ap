/* Invoices: the register of every invoice (AP_Design.md §5.3), in Orion's data-table pattern.
   S4.table with virtual rows; S4.filter for the views, search and facets; the inspector (the .s4-inspector in
   index.html) follows the row you are on. No editing in the table: changes go through the invoice page.
   Shared with the invoice page and the commands as AP.invoices. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var OPEN = ['Pending', 'Ready to Record', 'Recorded'];
  var BANDS = ['0–30', '31–60', '61–90', '90+'];
  /* status is a word first; the tone only helps scanning (quiet for usual states, warm only for what needs action) */
  var TONE = { 'Ready to Record': 'success', 'Recorded': 'info' };

  var state = { rows: [], byId: {}, current: null, table: null, filter: null, today: null };

  /* Money as the tracker shows it (AP_Design §2.3): $6,112.40, CAD$3,947.29, €5,840.00, £1,200.00; a credit in brackets,
     ($412.50), in the error tone. Python sends the exact string; it is only cut into digits here, never a float. */
  var PREFIX = { USD: '$', CAD: 'CAD$', EUR: '€', GBP: '£' };
  AP.money = function (amount, currency) {
    var m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(amount == null ? '' : amount).trim());
    if (!m) return { text: '', credit: false };
    var frac = ((m[3] || '') + '00').slice(0, 2), whole = m[2].replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+$)/g, ',');
    var prefix = !currency ? '$' : (PREFIX[currency] != null ? PREFIX[currency] : currency + ' ');
    var credit = m[1] === '-' && /[1-9]/.test(m[2] + frac);
    var body = prefix + whole + '.' + frac;
    return { text: credit ? '(' + body + ')' : body, credit: credit };
  };
  AP.moneyHtml = function (amount, currency) {
    var r = AP.money(amount, currency);
    return r.text ? '<span class="s4-num ap-money' + (r.credit ? ' ap-credit' : '') + '">' + esc(r.text) + '</span>' : '';
  };
  function money(r) { return AP.moneyHtml(r.amount_text, r.currency); }
  /* dates as the tracker shows them, MM/DD/YYYY, cut from the ISO text (no time zones involved) */
  function dateText(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
    return m ? m[2] + '/' + m[3] + '/' + m[1] : (iso || '');
  }
  function band(age) { return age <= 30 ? BANDS[0] : age <= 60 ? BANDS[1] : age <= 90 ? BANDS[2] : BANDS[3]; }

  /* the page's row from the bridge's row */
  function toRow(r, today) {
    var open = OPEN.indexOf(r.status) >= 0, row = {};
    for (var k in r) row[k] = r[k];
    row.amount_text = r.amount;
    row.amount = r.amount == null ? null : Number(r.amount);                /* for sorting and the range only */
    row.age = open && r.age_days != null ? r.age_days : null;
    row.age_band = row.age == null ? '' : band(row.age);
    row.flag = r.flags.length ? r.flags[0].label : '';                      /* the facet works on one value per row */
    row.flag_all = r.flags.map(function (f) { return f.label; }).join(', ');
    row.paid_when = r.status === 'Paid' && r.payment_date ? (r.payment_date.slice(0, 7) === today.slice(0, 7) ? 'This Month' : 'Earlier') : '';
    row.search_text = [r.invoice_number, r.vendor_name, r.pr_po, r.sap_doc, r.description].join(' ');
    return row;
  }
  function todayFrom(list) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].date_received && list[i].age_days != null) {
        var d = new Date(list[i].date_received + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + list[i].age_days);
        return d.toISOString().slice(0, 10);
      }
    }
    return new Date().toISOString().slice(0, 10);
  }

  /* ---------- shared helpers ---------- */
  function copyText(text, said) {
    function done() { S4.snackbar({ text: said || 'Copied' }); }
    function fallback() {
      var t = document.createElement('textarea'); t.value = text; t.setAttribute('readonly', ''); t.className = 's4-visually-hidden';
      document.body.appendChild(t); t.select(); try { document.execCommand('copy'); done(); } catch (e) { S4.snackbar({ text: 'Could not copy. Select the text and press Ctrl+C.' }); } t.remove();
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, fallback); else fallback();
  }
  function label(r) { return (r.vendor_name || 'Unknown Vendor') + ' Inv. ' + (r.invoice_number || 'No Number'); }
  function openPage(id) {
    var r = state.byId[id];
    S4.pages.open(document.querySelector('.s4-app'), 'invoice', { id: String(id), title: r ? label(r) : 'Invoice' });
  }
  function openAcrobat(id) {
    var r = state.byId[id];
    if (!r || !r.has_pdf) { S4.snackbar({ text: 'This invoice has no PDF to open.' }); return; }
    AP.api.invoice(id).then(function (res) {
      var doc = !AP.isError(res) && res.invoice.documents[0];
      if (!doc) { S4.snackbar({ text: AP.isError(res) ? res.error.message : 'This invoice has no PDF to open.' }); return; }
      AP.api.open_external(doc.doc_id).then(function (o) { if (AP.isError(o)) S4.snackbar({ text: o.error.message }); });
    });
  }
  AP.invoices = {
    state: state, money: money, dateText: dateText, label: label, copyText: copyText, openPage: openPage, openAcrobat: openAcrobat,
    TONE: TONE, OPEN: OPEN,
    byId: function (id) { return state.byId[id] || null; },
    current: function () { return state.current ? state.byId[state.current] || null : null; },
    /* the position shown in the status bar: "Invoice 3 of 214" */
    position: function () {
      var t = state.table, r = AP.invoices.current(); if (!t || !r) return '';
      var i = t.rows.indexOf(r), at = t.view.indexOf(i);
      return at < 0 ? '' : 'Invoice ' + (at + 1).toLocaleString() + ' of ' + t.view.length.toLocaleString();
    },
    statusPill: function (s) { return '<span class="s4-status"' + (TONE[s] ? ' data-tone="' + TONE[s] + '"' : '') + '>' + esc(s) + '</span>'; }
  };

  /* ---------- the inspector: the summary of the row you are on ---------- */
  function inspect() {
    var box = document.getElementById('inv-inspector-body'); if (!box) return;
    var r = AP.invoices.current();
    AP.emit('invoice-position');
    if (!r) {
      box.innerHTML = '<p class="ap-inspector-empty">Select an invoice to see its summary here. Press the arrow keys to move between rows.</p>';
      return;
    }
    function row(k, v) { return '<div class="s4-inspector-row"><span>' + esc(k) + '</span><span>' + (v == null || v === '' ? '—' : v) + '</span></div>'; }
    var flags = r.flags.length
      ? '<ul class="ap-flag-list">' + r.flags.map(function (f) { return '<li><b>' + esc(f.label) + '</b>' + (f.note ? '<span>' + esc(f.note) + '</span>' : '') + '</li>'; }).join('') + '</ul>'
      : '<p class="ap-inspector-none">No flags.</p>';
    box.innerHTML =
      '<p class="ap-inspector-name"><b>' + esc(label(r)) + '</b></p>' +
      '<details class="s4-inspector-group" open><summary>Summary</summary><div class="s4-inspector-fields">' +
        row('Status', AP.invoices.statusPill(r.status)) + row('Vendor', esc(r.vendor_name)) + row('Company', esc(r.company_label)) +
        row('Amount', money(r)) + row('PO / PR', esc(r.pr_po)) + row('Requestor', esc(r.requestor)) +
        row('Invoice Date', esc(dateText(r.invoice_date))) + row('Received', esc(dateText(r.date_received)) + (r.age != null ? ' · ' + r.age + ' Days' : '')) +
        row('SAP Doc #', esc(r.sap_doc)) +
      '</div></details>' +
      '<details class="s4-inspector-group" open><summary>Flags</summary><div class="s4-inspector-fields">' + flags + '</div></details>' +
      '<details class="s4-inspector-group" open><summary>PDF</summary><div class="s4-inspector-fields">' +
        (r.has_pdf ? '<p class="ap-inspector-none">A PDF is filed for this invoice.</p><button class="s4-button" data-variant="text" type="button" data-inspector-acrobat><span class="s4-icon" data-icon="export"></span>Open in Acrobat</button>'
          : '<p class="ap-inspector-none">PDF Not Found. No file is filed for this invoice.</p>') +
      '</div></details>' +
      '<button class="s4-button" data-variant="filled" type="button" data-inspector-open>Open Invoice</button>';
    S4.init(box);
    var a = box.querySelector('[data-inspector-acrobat]'); if (a) a.addEventListener('click', function () { openAcrobat(r.id); });
    box.querySelector('[data-inspector-open]').addEventListener('click', function () { openPage(r.id); });
  }
  function setCurrent(id) {
    id = id == null ? null : +id;
    if (id === state.current) return;
    state.current = id; inspect();
  }

  /* ---------- the view ---------- */
  function th(field, text, attrs, num) {
    return '<th scope="col" data-field="' + field + '"' + (attrs || '') + (num ? ' class="s4-num"' : '') + ' aria-sort="none"><button type="button" class="s4-table-sort">' + text + '<span class="s4-icon" data-icon="chevron-down"></span></button></th>';
  }
  function html() {
    return '' +
    '<div class="ap-register">' +
      '<div class="s4-filter" id="inv-filter" data-for="#inv-table" data-key="ap-invoices" aria-label="Filter invoices" hidden>' +
        '<div class="s4-filter-views" aria-label="Saved Views"></div>' +
        '<div class="s4-filter-bar">' +
          '<div class="s4-search" role="search"><span class="s4-icon" data-icon="search"></span>' +
            '<input class="s4-search-input" type="search" placeholder="Search Invoice No., Vendor, PO, SAP Doc #" aria-label="Search invoices">' +
            '<button class="s4-icon-button s4-search-clear" type="button" aria-label="Clear Search" hidden><span class="s4-icon" data-icon="close"></span></button></div>' +
          '<button class="s4-button" data-variant="tonal" type="button" data-filter-add data-menu="inv-add"><span class="s4-icon" data-icon="add"></span>Add Filter</button>' +
          '<div class="s4-menu" id="inv-add" aria-label="Add a filter"></div>' +
          '<button class="s4-button" data-variant="text" type="button" data-filter-panel data-sheet="inv-panel"><span class="s4-icon" data-icon="filter"></span><span class="s4-filter-label">All Filters</span><span class="s4-badge" hidden></span></button>' +
          '<button class="s4-button" data-variant="text" type="button" data-filter-sort data-menu="inv-sort"><span class="s4-icon" data-icon="sort"></span><span class="s4-filter-sort-label">Sort</span></button>' +
          '<div class="s4-menu" id="inv-sort" aria-label="Sort"></div>' +
          '<button class="s4-button" data-variant="text" type="button" data-menu="inv-columns"><span class="s4-icon" data-icon="columns"></span><span class="s4-filter-label">Columns</span></button>' +
          '<div class="s4-menu" id="inv-columns" data-table-columns="#inv-table" data-align="end" aria-label="Columns"></div>' +
          '<button class="s4-icon-button" type="button" data-filter-views data-menu="inv-views" aria-label="View Options" data-tooltip="View Options"><span class="s4-icon" data-icon="bookmark"></span></button>' +
          '<div class="s4-menu" id="inv-views" data-align="end" aria-label="View options"></div>' +
        '</div>' +
        '<div class="s4-filter-active" aria-label="Active Filters" hidden></div>' +
        '<p class="s4-filter-count"></p>' +
      '</div>' +
      '<div class="s4-states" id="inv-states" data-state="loading">' +
        '<div data-when="loading" data-table-skeleton="10"></div>' +
        '<div class="s4-table-wrap" data-when="ready" data-sticky>' +
          '<table class="s4-table" id="inv-table" data-key="ap-invoices" data-resizable data-column-menu data-row-menu="#inv-row-menu">' +
            '<caption class="s4-visually-hidden">Invoices</caption>' +
            '<thead><tr>' +
              '<th scope="col" data-check><label class="s4-checkbox"><input type="checkbox" aria-label="Select All Shown Invoices"><span class="s4-checkbox-box"></span></label></th>' +
              th('invoice_number', 'Invoice No.', ' data-pin data-primary') +
              th('vendor_name', 'Vendor', ' data-groupable data-fill') +
              th('company_label', 'Company', ' data-groupable') +
              th('invoice_date', 'Invoice Date', ' data-format="date"', true) +
              th('date_received', 'Received', '', true) +
              th('amount', 'Amount', '', true) +
              th('pr_po', 'PO / PR', '') +
              th('status', 'Status', ' data-groupable') +
              th('requestor', 'Requestor', ' data-groupable') +
              th('sap_doc', 'SAP Doc #', '') +
              th('gl', 'GL', ' hidden') + th('cost_center', 'Cost Center / WBS', ' hidden') + th('service_period', 'Service Period', ' hidden') +
              th('passthrough', 'Passthrough', ' hidden') + th('project', 'Project', ' hidden') + th('recorder', 'Recorder', ' hidden') +
              th('date_recorded', 'Date Recorded', ' hidden data-format="date"', true) + th('paid_by', 'Paid By', ' hidden') +
              th('payment_date', 'Payment Date', ' hidden data-format="date"', true) + th('sap_payment', 'SAP Payment #', ' hidden') +
              th('follow_up_attempts', 'Follow-Up Attempts', ' hidden data-format="integer"', true) +
              '<th scope="col" data-row-actions data-pin="end"><span class="s4-visually-hidden">Actions</span></th>' +
            '</tr></thead>' +
            '<tbody></tbody>' +
          '</table>' +
        '</div>' +
        AP.views.empty({ when: 'no-results', icon: 'search', title: 'No Invoices Match', text: 'Nothing in the register fits these filters. Take one away, or clear them all.',
          action: '<button class="s4-button" type="button" data-clear-filters>Clear Filters</button>' }) +
        AP.views.empty({ when: 'empty', icon: 'bills', title: 'No Invoices Yet', titleAttrs: 'data-empty-title',
          text: 'There are no invoices yet.', textAttrs: 'data-empty-text' }) +
        AP.views.empty({ when: 'error', icon: 'warning', title: 'Couldn’t Open the Register', text: 'AP could not read the invoices. Nothing was changed.', textAttrs: 'data-error-text',
          action: '<button class="s4-button" type="button" data-retry>Try Again</button>' }) +
      '</div>' +
    '</div>';
  }

  /* how to get the first invoice in: a demo folder takes them from the Inbox; the real record from the tracker */
  function EMPTY_HOW() {
    return AP.mode === 'folder'
      ? 'This folder has no invoices yet. Open the Inbox, pick an email or a PDF and press Add Invoice. It will show up here.'
      : 'AP has no invoices yet. Add one from the Inbox, or import the tracker to fill the record.';
  }

  function wire(section) {
    var tableEl = section.querySelector('#inv-table'), states = section.querySelector('#inv-states'), filterEl = section.querySelector('#inv-filter');
    var cellDate = function (v) { return '<span class="ap-nowrap">' + esc(dateText(v)) + '</span>'; };
    var table = state.table = S4.table(tableEl, {
      id: 'id', noun: 'invoice', nouns: 'invoices',
      cell: {
        invoice_number: function (v, r) {
          return '<button type="button" class="s4-table-link s4-num" data-page-open="invoice" data-page-id="' + r.id + '" data-page-title="' + esc(label(r)) + '">' + esc(v || 'No Number') + '</button>' +
            '';
        },
        vendor_name: function (v) { return esc(v || ''); },
        invoice_date: cellDate, date_recorded: cellDate, payment_date: cellDate,
        pr_po: function (v) { return String(v == null ? '' : v).split(' ').map(function (p) { return p === '/' ? p : '<span class="ap-nowrap">' + esc(p) + '</span>'; }).join(' '); },
        company_label: function (v, r) { return '<span title="' + esc(v || '') + '">' + esc(r.company || v || '') + '</span>'; },
        date_received: function (v, r) { return cellDate(v) + (r.age != null ? '<span class="ap-age">' + r.age + ' days</span>' : ''); },
        amount: function (v, r) { return money(r); },
        sap_doc: function (v) { return v ? '<span class="ap-nowrap">' + esc(v) + '</span>' : ''; },
        status: function (v, r) {
          return AP.invoices.statusPill(v) + (r.flags.length ? '<span class="ap-flags" title="' + esc(r.flag_all) + '">' + esc(r.flag_all) + '</span>' : '');
        }
      },
      detail: null
    });
    var cols = S4.tableColumns(tableEl);

    var loaded = false;   /* the grey skeleton only while there is nothing to show; a reload redraws in place */
    var load = AP.fresh(section, function () {
      if (!loaded) S4.states.set(states, 'loading');
      return AP.api.invoices().then(function (res) {
        if (AP.isError(res)) {
          states.querySelector('[data-error-text]').textContent = res.error.message;
          filterEl.hidden = true; loaded = false; S4.states.set(states, 'error'); return;
        }
        var db = res.database || {};
        var today = state.today = todayFrom(res.invoices);
        state.rows = res.invoices.map(function (r) { return toRow(r, today); });
        state.byId = {}; state.rows.forEach(function (r) { state.byId[r.id] = r; });
        if (state.current != null && !state.byId[state.current]) state.current = null;
        if (!db.present) {
          states.querySelector('[data-empty-title]').textContent = 'No Invoices Yet';
          states.querySelector('[data-empty-text]').textContent = db.message || EMPTY_HOW();
          filterEl.hidden = true; AP.setRows(table, []); loaded = true; S4.states.set(states, 'empty'); inspect(); return;
        }
        if (!state.rows.length) {
          states.querySelector('[data-empty-title]').textContent = 'The Register Is Empty';
          states.querySelector('[data-empty-text]').textContent = EMPTY_HOW();
        }
        filterEl.hidden = false;
        AP.setRows(table, state.rows);
        loaded = true;
        if (!state.filter) makeFilter();
        inspect();
      });
    });

    function makeFilter() {
      var open = OPEN.slice();
      state.filter = S4.filter(filterEl, {
        noun: 'invoice', nouns: 'invoices', searchFields: ['invoice_number', 'vendor_name', 'pr_po', 'sap_doc', 'description'],
        facets: [
          { field: 'status', label: 'Status', type: 'choice', icon: 'info', values: ['Pending', 'Ready to Record', 'Recorded', 'Paid', 'Void'] },
          { field: 'flag', label: 'Flag', type: 'choice', icon: 'warning' },
          { field: 'company_label', label: 'Company', type: 'choice', icon: 'bills' },
          { field: 'vendor_name', label: 'Vendor', type: 'tags', icon: 'tag', noun: 'vendors' },
          { field: 'requestor', label: 'Requestor', type: 'tags', icon: 'person', noun: 'people' },
          { field: 'age_band', label: 'Age (Days)', type: 'choice', icon: 'calendar', values: BANDS },
          { field: 'paid_when', label: 'Paid', type: 'choice', icon: 'check', values: ['This Month', 'Earlier'] },
          { field: 'amount', label: 'Amount', type: 'range', icon: 'wallet', grouping: true }
        ],
        views: [
          { id: 'all', name: 'All Invoices', hidden: true },  /* no chip: none pressed is everything (Orion 0070) */
          { id: 'open', name: 'Open', state: { f: { status: open } } },
          { id: 'ready', name: 'Ready to Record', state: { f: { status: ['Ready to Record'] } } },
          { id: 'awaiting', name: 'Awaiting Payment', state: { f: { status: ['Recorded'] } } },
          { id: 'thirty', name: 'Over 30 Days', state: { f: { status: open, age_band: [BANDS[1], BANDS[2], BANDS[3]] }, sort: { field: 'date_received', dir: 'ascending' } } },
          { id: 'paid', name: 'Paid This Month', state: { f: { status: ['Paid'], paid_when: ['This Month'] } } }
        ]
      });
    }

    states.addEventListener('s4-retry', load);
    document.addEventListener('click', function (e) {
      if (e.target.closest('[data-clear-filters]') && state.filter && section.contains(e.target)) state.filter.clear();
      if (e.target.closest('[data-filter-clear-all]') && state.filter) state.filter.clear();
    });

    /* the row you are on: the inspector and the status bar follow it (the keyboard's row, or a single ticked row) */
    function rowId(tr) { var l = tr && tr.querySelector('[data-page-id]'); return l ? l.getAttribute('data-page-id') : null; }
    tableEl.addEventListener('focusin', function (e) {
      var tr = e.target.closest && e.target.closest('tbody tr'); var id = rowId(tr); if (id != null) setCurrent(id);
    });
    tableEl.addEventListener('s4-change', function (e) {
      var d = e.detail || {};
      if (d.type === 'select' && d.rows && d.rows.length === 1) setCurrent(d.rows[0].id);
      if (d.type === 'view') AP.emit('invoice-position');
    });
    /* the inspector's "Open Invoice" and Enter on a row go to the page; remember the scroll place for Back */
    var wrap = tableEl.closest('.s4-table-wrap'), place = 0;
    section.addEventListener('click', function (e) { if (e.target.closest('[data-page-open]')) place = wrap.scrollTop; }, true);
    document.querySelector('[data-page="invoice"]').addEventListener('s4-close', function () {
      requestAnimationFrame(function () { wrap.scrollTop = place; });
    });

    /* right-click: the row menu at the pointer (Shift+F10 and the menu key use the row's own menu button) */
    var menu = document.getElementById('inv-row-menu');
    tableEl.addEventListener('contextmenu', function (e) {
      var tr = e.target.closest('tbody tr'), id = rowId(tr); if (id == null || !state.byId[id]) return;
      e.preventDefault();
      table.menuRow = state.byId[id]; table.menuId = String(id); setCurrent(id);
      var x = e.clientX, y = e.clientY;
      S4.menu.close(menu, false);
      requestAnimationFrame(function () {
        S4.menu.open(menu, { getBoundingClientRect: function () { return { left: x, right: x, top: y, bottom: y, width: 0, height: 0 }; }, setAttribute: function () {}, focus: function () { tr.focus({ preventScroll: true }); }, contains: function () { return false; } });
      });
    });
    tableEl.addEventListener('s4-row-action', function (e) {
      var r = e.detail.row, a = e.detail.action; if (!r) return;
      if (a === 'open') openPage(r.id);
      else if (a === 'acrobat') openAcrobat(r.id);
      else if (a === 'copyno') copyText(r.invoice_number || '', 'Copied ' + (r.invoice_number || 'invoice number'));
      else if (a === 'copytext') copyText(label(r), 'Copied ' + label(r));
      else if (/^status:/.test(a || '')) { AP.invoicePage.markStatus(r.id, a.slice(7)); openPage(r.id); }
    });

    /* first widths for the columns whose cells are wider than their numbers; a width the person set is kept */
    var saved = (cols.saved && cols.saved.widths) || {};
    { var DEFAULTS = { invoice_number: 108, vendor_name: 144, company_label: 76, invoice_date: 124, date_received: 124, amount: 140, pr_po: 132, status: 164, requestor: 112, sap_doc: 128 };
      /* on the 1440p monitor there is room: names and PR numbers on one line (AP_Design §13) */
      if (window.innerWidth >= 2200) { DEFAULTS.requestor = 176; DEFAULTS.pr_po = 168; DEFAULTS.status = 184; }
      Object.keys(DEFAULTS).forEach(function (f) { if (!saved[f]) cols.width(f, DEFAULTS[f]); }); }
    AP.invoices.reload = load;
    AP.invoices.columns = cols;
    load();
    AP.on('backend', load);
  }

  AP.views.register('invoices', { html: html, wire: wire });
})();
