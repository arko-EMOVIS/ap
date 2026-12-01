/* DRAFT layouts of the Invoices list (not the real screen): a row is selected, never opened, and a panel beside
   the list shows it. Three ways to lay it out, to try on the real data; the real Invoices screen is untouched.
     inv-draft-a  Draft A: Details Beside  the table, and a resizable pane with Details · PDF · History tabs
     inv-draft-b  Draft B: PDF Beside      the table, and a pane with a short summary over the PDF
     inv-draft-c  Draft C: Three Panes     a narrow list, the details and history, the PDF (reading-pane style)
   All three: a click or the arrow keys select a row and the panel follows; Enter or a double click opens the
   invoice page (AP.invoices.openPage's job, done here with this list's own row); the first row is selected on
   load; the PDF is loaded only after the selection has rested for PDF_DELAY ms. They follow the record like the
   Invoices screen (AP.fresh, AP.setRows, AP.on('backend')). Shown from View → Show Invoice List Drafts, or by
   the address (#inv-draft-a …). Reads only; nothing here changes the record or any file. */
(function () {
  var AP = window.AP = window.AP || {};
  var I = AP.invoices;
  if (!I) return;
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var app = document.querySelector('.s4-app');
  var OPEN = I.OPEN, BANDS = ['0–30', '31–60', '61–90', '90+'];
  var PDF_DELAY = 150;
  var STORE = 'ap-invoice-drafts';
  var KINDS = { a: 'inv-draft-a', b: 'inv-draft-b', c: 'inv-draft-c' };

  /* ---------- the rows (as the Invoices screen makes them, the parts these drafts need) ---------- */
  function band(age) { return age <= 30 ? BANDS[0] : age <= 60 ? BANDS[1] : age <= 90 ? BANDS[2] : BANDS[3]; }
  function toRow(r, today) {
    var open = OPEN.indexOf(r.status) >= 0, row = {};
    for (var k in r) row[k] = r[k];
    row.amount_text = r.amount;
    row.amount = r.amount == null ? null : Number(r.amount);
    row.age = open && r.age_days != null ? r.age_days : null;
    row.age_band = row.age == null ? '' : band(row.age);
    row.flag = r.flags.length ? r.flags[0].label : '';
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
  var money = I.money, dateText = I.dateText;
  function ageText(r) { return r.age != null ? r.age + ' Days' : ''; }
  function receivedText(r) { return dateText(r.date_received) + (r.age != null ? ' · ' + ageText(r) : ''); }
  function invNo(r) { return 'Inv. ' + (r.invoice_number || 'No Number'); }

  /* what the invoice needs next, in a line (the first flag says it for a Pending one) */
  function nextStep(r) {
    var s = r.status;
    if (s === 'Void') return { text: 'This invoice is void. Nothing more to do.' };
    if (s === 'Paid') return { text: 'Done' };
    if (s === 'Recorded') return { text: 'Waiting for payment' };
    if (s === 'Ready to Record') return { text: 'Record it in SAP', go: 'record' };
    var f = r.flags[0];
    return { text: f ? (f.note || f.label) : 'No flags. Open the invoice to check it.' };
  }
  function nextHtml(r) {
    var n = nextStep(r);
    return '<div class="ap-dr-next"><span class="s4-label-large ap-dr-next-label">Next Step</span><span class="ap-dr-next-text">' + esc(n.text) + '</span>' +
      (n.go ? '<button class="s4-button" data-variant="text" type="button" data-dr-go="' + n.go + '">Go to Record in SAP</button>' : '') + '</div>';
  }
  function flagsHtml(r) {
    return r.flags.length
      ? '<ul class="ap-flag-list">' + r.flags.map(function (f) { return '<li><b>' + esc(f.label) + '</b>' + (f.note ? '<span>' + esc(f.note) + '</span>' : '') + '</li>'; }).join('') + '</ul>'
      : 'None';
  }
  function flagLine(r) {
    return r.flags.length ? '<span class="ap-flag-word">' + esc(r.flag_all) + '</span>' : '<span class="ap-flag-none">No Flags</span>';
  }
  function dl(rows) {
    return '<dl class="s4-dl">' + rows.map(function (x) {
      var empty = x[1] == null || x[1] === '';
      return '<div class="s4-dl-row"><dt>' + esc(x[0]) + '</dt><dd>' + (empty ? '—' : x[2] ? x[1] : esc(x[1])) + '</dd></div>';
    }).join('') + '</dl>';
  }
  /* [label, value, value is html] */
  var H = function (l, html) { return [l, html, true]; };
  var R = function (l, v) { return [l, v, false]; };
  function summaryRows(r) {
    return [
      H('Status', I.statusPill(r.status)), H('Flags', flagsHtml(r)),
      R('Vendor', r.vendor_name), R('Vendor ID', r.vendor_id), R('Company', r.company_label),
      H('Amount', money(r) || ''), R('Invoice Date', dateText(r.invoice_date)), R('Received', receivedText(r)),
      R('PO / PR', r.pr_po), R('Requestor', r.requestor), R('SAP Doc #', r.sap_doc), R('SAP Payment #', r.sap_payment), R('Notes', r.notes)
    ];
  }
  /* the rows not already in Draft B's summary */
  function restRows(r) {
    return [
      H('Flags', flagsHtml(r)), R('Vendor ID', r.vendor_id), R('Company', r.company_label), R('Invoice Date', dateText(r.invoice_date)),
      R('Requestor', r.requestor), R('SAP Doc #', r.sap_doc), R('SAP Payment #', r.sap_payment), R('Notes', r.notes)
    ];
  }

  /* the history, oldest first, as the invoice page draws it */
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return iso || '';
    return d.toLocaleString('en-US', { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  function describe(h) {
    var name = String(h.field_label || h.field || '').replace(/\bId\b/g, 'ID');
    if (h.action === 'created') return ['Invoice Added', ''];
    if (h.action === 'status' && /^Set by hand/.test(h.note || '')) return [/undone/.test(h.note) ? 'Status Set by Hand, Undone' : 'Status Set by Hand', (h.old || '—') + ' → ' + (h.new || '—') + ' · ' + h.note];
    if (h.action === 'status') return [h.new === 'Void' ? 'Invoice Voided' : 'Status Changed', (h.old || '—') + ' → ' + (h.new || '—') + (h.note ? ' · ' + h.note : '')];
    if (h.action === 'edited') return [name + ' Changed', (h.old == null ? 'Blank' : h.old) + ' → ' + (h.new == null ? 'Blank' : h.new)];
    if (h.action === 'lines') return ['PO Lines Changed', h.new || h.note || ''];
    if (h.action === 'flags') return ['Flags Changed', h.new || h.note || ''];
    if (h.action === 'document') return ['PDF Filed', h.new || h.note || ''];
    return [name || 'Change', h.note || ''];
  }
  function historyHtml(list) {
    if (!list || !list.length) return '<p class="ap-notes-help">No changes recorded yet.</p>';
    return '<ol class="ap-history" aria-label="History, oldest first">' + list.map(function (h) {
      var d = describe(h);
      return '<li><i aria-hidden="true"></i><b>' + esc(d[0]) + '</b>' + (d[1] ? '<span class="ap-history-change">' + esc(d[1]) + '</span>' : '') +
        '<span class="ap-history-who">' + esc(h.by) + ' · ' + esc(when(h.at)) + '</span></li>';
    }).join('') + '</ol>';
  }

  /* copy boxes: the SAME boxes as Record in SAP (AP.record.copyBox) and the same formats: dates MM/DD/YYYY, amounts
     1,234.56 with no sign or currency (record_service.copy_date / copy_money). A click copies, as there. */
  function copyAmount(t) {
    var m = /^-?(\d+)(?:\.(\d+))?$/.exec(String(t == null ? '' : t).trim());
    return m ? m[1].replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+$)/g, ',') + '.' + ((m[2] || '') + '00').slice(0, 2) : '';
  }
  function copyBoxes(r) {
    var box = AP.record && AP.record.copyBox; if (!box) return '';
    var list = [['inv-no', 'Invoice No.', r.invoice_number], ['inv-date', 'Invoice Date', dateText(r.invoice_date)], ['amount', 'Amount', copyAmount(r.amount_text != null ? r.amount_text : r.amount)],
      ['vendor', 'Vendor', r.vendor_name], ['vendor-id', 'Vendor ID', r.vendor_id], ['po', 'PO / PR', r.pr_po]];
    if (r.sap_doc) list.push(['sap-doc', 'SAP Doc #', r.sap_doc]);
    if (r.sap_payment) list.push(['sap-pay', 'SAP Payment #', r.sap_payment]);
    return '<div class="ap-dr-copy" role="group" aria-label="Copy details">' + list.map(function (x) {
      return box({ key: x[0], label: x[1], copy: x[2] || '', shown: x[2] || '' });
    }).join('') + '</div>';
  }
  function wireCopy(pane) {
    pane.addEventListener('click', function (e) {
      var go = e.target.closest('[data-copy-go], [data-copy-icon]'); if (!go || go.disabled) return;
      var b = go.closest('.ap-copy'); if (!b || b.hasAttribute('data-off') || !pane.contains(b)) return;
      AP.invoices.copyText(b.dataset.copy, 'Copied ' + b.querySelector('.ap-copy-label').textContent);
      var icon = b.querySelector('[data-copy-icon] .s4-icon'); if (icon) { S4.icon.set(icon, 'check'); setTimeout(function () { S4.icon.set(icon, 'copy'); }, 1800); }
      b.setAttribute('data-copied', ''); setTimeout(function () { b.removeAttribute('data-copied'); }, 1800);
    });
  }
  function emptyPane(cls) {
    return AP.views.empty({ cls: cls, icon: 'bills', title: 'No Invoice Selected', text: 'Select an invoice to see it here' });
  }
  function headHtml(r, menu) {
    return '<div class="ap-dr-headline"><h2 class="s4-title-medium s4-emphasized ap-dr-vendor">' + esc(r.vendor_name || 'Unknown Vendor') + '</h2>' +
        '<p class="ap-dr-sub"><span class="s4-num">' + esc(invNo(r)) + '</span>' + I.statusPill(r.status) + '</p></div>' +
      '<div class="ap-dr-actions"><button class="s4-button" data-variant="filled" type="button" data-dr-open>Open Invoice</button>' +
        '<button class="s4-icon-button" type="button" data-menu="' + menu + '" aria-label="More Actions" data-tooltip="More Actions"><span class="s4-icon" data-icon="more"></span></button></div>';
  }
  function moreMenu(id) {
    return '<div class="s4-menu" id="' + id + '" data-align="end" aria-label="More actions">' +
      '<button class="s4-menu-item" type="button" value="acrobat"><span class="s4-icon" data-icon="export"></span>Open in Acrobat</button>' +
      '<button class="s4-menu-item" type="button" value="copyno"><span class="s4-icon" data-icon="copy"></span>Copy Invoice No.</button>' +
      '<button class="s4-menu-item" type="button" value="copytext"><span class="s4-icon" data-icon="copy"></span>Copy Text</button></div>';
  }

  /* ---------- the controller: which row is selected, and what the panel is told ---------- */
  /* ui: { show(row), detail(row, inv, history), error(row, text), empty(), mark(id), first(), wantsPdf(), pdf(inv) } */
  function Controller(section, ui) {
    var c = { section: section, ui: ui, rows: [], byId: {}, sel: null, inv: null, ready: false, timer: 0, token: 0 };
    function visible() { return !section.hidden; }
    c.flush = function () {
      if (c.ready && c.inv && c.inv.id === c.sel && visible() && ui.wantsPdf()) ui.pdf(c.inv);
    };
    c.row = function () { return c.sel == null ? null : c.byId[c.sel] || null; };
    c.select = function (id, force) {
      id = id == null ? null : +id;
      if (id === c.sel && !force) return;
      c.sel = id; c.inv = null; c.ready = false;
      clearTimeout(c.timer);
      var mine = ++c.token, r = id == null ? null : c.byId[id];
      if (!r) { c.sel = null; ui.mark(null); ui.empty(); return; }
      ui.mark(id); ui.show(r);
      c.timer = setTimeout(function () { if (mine === c.token) { c.ready = true; c.flush(); } }, PDF_DELAY);
      AP.api.invoice(id).then(function (res) {
        if (mine !== c.token) return;
        if (AP.isError(res)) { ui.error(r, res.error.message); return; }
        c.inv = res.invoice; ui.detail(r, res.invoice, res.history); c.flush();
      });
    };
    c.setRows = function (rows) {
      c.rows = rows; c.byId = {}; rows.forEach(function (r) { c.byId[r.id] = r; });
    };
    /* after a reload or a filter: keep the selection if it is still shown, else the first row shown */
    c.settle = function (shown, refresh) {
      if (c.sel != null && shown(c.sel)) { ui.mark(c.sel); if (refresh || !c.inv) c.select(c.sel, true); return; }
      c.select(ui.first(), true);
    };
    c.open = function (id) {
      var r = c.byId[id == null ? c.sel : id]; if (!r) return;
      S4.pages.open(app, 'invoice', { id: String(r.id), title: I.label(r) });
    };
    /* the actions of the header (Open Invoice, the More menu, Go to Record in SAP) on a pane */
    c.wire = function (pane, menu) {
      pane.addEventListener('click', function (e) {
        if (e.target.closest('[data-dr-open]')) c.open();
        var g = e.target.closest('[data-dr-go]'); if (g) S4.app.go(app, g.dataset.drGo);
      });
      var m = document.getElementById(menu);
      if (m) m.addEventListener('s4-select', function (e) {
        var r = c.row(), a = e.detail && e.detail.value; if (!r) return;
        if (a === 'acrobat') I.openAcrobat(r.id);
        else if (a === 'copyno') I.copyText(r.invoice_number || '', 'Copied ' + (r.invoice_number || 'invoice number'));
        else if (a === 'copytext') I.copyText(I.label(r), 'Copied ' + I.label(r));
      });
    };
    new MutationObserver(function () { if (!section.hidden) c.flush(); }).observe(section, { attributes: true, attributeFilter: ['hidden'] });
    return c;
  }

  /* the PDF in a pane: mounted when first wanted, loaded again only for another document */
  function PdfPane(el) {
    var p = { el: el, viewer: null, key: null };
    p.show = function (inv) {
      if (!p.viewer) p.viewer = AP.viewer.mount(el);
      var v = p.viewer, doc = inv.documents && inv.documents[0], key = doc ? doc.doc_id : 'none:' + inv.id;
      if (p.key === key) return;
      p.key = key;
      var ext = v.bar.querySelector('[data-act="external"]');
      if (doc) { if (ext) ext.disabled = false; v.load(doc.doc_id); return; }
      var note = (inv.flags.filter(function (f) { return f.code === 'pdf_not_found'; })[0] || {}).note;
      v.token = (v.token || 0) + 1; v.docId = null; v.doc = null; v.setEnabled(false);
      if (ext) ext.disabled = true;
      v.state(AP.views.empty({ cls: 'ap-viewer-state', icon: 'document', title: 'PDF Not Found',
        text: (note || 'No PDF is filed for this invoice').replace(/[.\s]+$/, '') + '. The record is kept; the invoice can still be read.' }), false);
    };
    return p;
  }

  /* ---------- the register table of Drafts A and B ---------- */
  function th(field, text, attrs, num) {
    return '<th scope="col" data-field="' + field + '"' + (attrs || '') + (num ? ' class="s4-num"' : '') + ' aria-sort="none"><button type="button" class="s4-table-sort">' + text + '<span class="s4-icon" data-icon="chevron-down"></span></button></th>';
  }
  function listStates(k) {
    return '<div class="s4-states" id="dr-' + k + '-states" data-state="loading">' +
      '<div data-when="loading" data-table-skeleton="8"></div>' +
      '<div class="s4-table-wrap" data-when="ready" data-sticky>' +
        '<table class="s4-table ap-dr-table" id="dr-' + k + '-table">' +
          '<caption class="s4-visually-hidden">Invoices</caption>' +
          '<thead><tr>' +
            th('invoice_number', 'Invoice No.', ' data-primary') + th('vendor_name', 'Vendor', ' data-fill') +
            th('date_received', 'Received', '', true) + th('amount', 'Amount', '', true) +
            th('status', 'Status', '') + th('pr_po', 'PO / PR', '') +
          '</tr></thead><tbody></tbody>' +
        '</table>' +
      '</div>' +
      AP.views.empty({ when: 'no-results', icon: 'search', title: 'No Invoices Match', text: 'Nothing in the register fits these filters. Take one away, or clear them all.',
        action: '<button class="s4-button" type="button" data-clear-filters>Clear Filters</button>' }) +
      AP.views.empty({ when: 'empty', icon: 'bills', title: 'No Invoices Yet', titleAttrs: 'data-empty-title', text: 'There are no invoices yet.', textAttrs: 'data-empty-text' }) +
      AP.views.empty({ when: 'error', icon: 'warning', title: 'Couldn’t Open the Register', text: 'AP could not read the invoices. Nothing was changed.', textAttrs: 'data-error-text',
        action: '<button class="s4-button" type="button" data-retry>Try Again</button>' }) +
    '</div>';
  }
  function filterBar(k) {
    return '<div class="s4-filter" id="dr-' + k + '-filter" data-for="#dr-' + k + '-table" data-key="ap-draft-' + k + '" aria-label="Filter invoices" hidden>' +
      '<div class="s4-filter-views" aria-label="Saved Views"></div>' +
      '<div class="s4-filter-bar"><div class="s4-search" role="search"><span class="s4-icon" data-icon="search"></span>' +
        '<input class="s4-search-input" type="search" placeholder="Search Invoice No., Vendor, PO, SAP Doc #" aria-label="Search invoices">' +
        '<button class="s4-icon-button s4-search-clear" type="button" aria-label="Clear Search" hidden><span class="s4-icon" data-icon="close"></span></button></div></div>' +
      '<p class="s4-filter-count"></p></div>';
  }
  var VIEWS = function () {
    var open = OPEN.slice();
    return [
      { id: 'all', name: 'All Invoices', hidden: true },
      { id: 'open', name: 'Open', state: { f: { status: open } } },
      { id: 'ready', name: 'Ready to Record', state: { f: { status: ['Ready to Record'] } } },
      { id: 'awaiting', name: 'Awaiting Payment', state: { f: { status: ['Recorded'] } } },
      { id: 'thirty', name: 'Over 30 Days', state: { f: { status: open, age_band: [BANDS[1], BANDS[2], BANDS[3]] }, sort: { field: 'date_received', dir: 'ascending' } } },
      { id: 'paid', name: 'Paid This Month', state: { f: { status: ['Paid'], paid_when: ['This Month'] } } }
    ];
  };
  var EMPTY_HOW = function () {
    return AP.mode === 'folder'
      ? 'This folder has no invoices yet. Open the Inbox, pick an email or a PDF and press Add Invoice. It will show up here.'
      : 'AP has no invoices yet. Add one from the Inbox, or import the tracker to fill the record.';
  };

  /* the table, its filter and the selection: used by A and B. ctl.ui is completed by the draft. */
  function tableSide(section, k, ctl, ui) {
    var tableEl = section.querySelector('#dr-' + k + '-table'), states = section.querySelector('#dr-' + k + '-states'), filterEl = section.querySelector('#dr-' + k + '-filter');
    var filter = null, marked = null;
    var cellDate = function (v) { return '<span class="ap-nowrap">' + esc(dateText(v)) + '</span>'; };
    var table = S4.table(tableEl, {
      id: 'id', noun: 'invoice', nouns: 'invoices',
      cell: {
        /* plain text, never a link: a click selects the row and nothing more */
        invoice_number: function (v) { return '<span class="s4-num">' + esc(v || 'No Number') + '</span>'; },
        vendor_name: function (v) { return esc(v || ''); },
        date_received: function (v, r) { return cellDate(v) + (r.age != null ? '<span class="ap-age">' + r.age + ' days</span>' : ''); },
        amount: function (v, r) { return money(r); },
        pr_po: function (v) { return esc(v == null ? '' : v); },
        status: function (v, r) { return I.statusPill(v) + (r.flags.length ? '<span class="ap-flags" title="' + esc(r.flag_all) + '">' + esc(r.flag_all) + '</span>' : ''); }
      },
      detail: null
    });
    function inView(id) { return table.view.some(function (i) { return table.rows[i] && table.rows[i].id === id; }); }
    ui.mark = function (id) {
      if (marked != null && marked !== id) table.pick(marked, false);
      marked = id;
      if (id != null) table.pick(id, true);
    };
    ui.first = function () { var r = table.rows[table.view[0]]; return r ? r.id : null; };
    /* scroll the selected row into view, for a selection the keyboard did not make */
    function reveal(id) {
      for (var n = 0; n < table.items.length; n++) {
        var it = table.items[n];
        if (it.t === 'r' && table.rows[it.i].id === id) { table.current = n; table.reveal(n); table.roving(); return; }
      }
    }
    function rowOf(tr) {
      var it = tr && table.items[+tr.dataset.n];
      return it && it.t === 'r' ? table.rows[it.i] : null;
    }

    var loaded = false;
    var load = AP.fresh(section, function () {
      if (!loaded) S4.states.set(states, 'loading');
      return AP.api.invoices().then(function (res) {
        if (AP.isError(res)) {
          states.querySelector('[data-error-text]').textContent = res.error.message;
          filterEl.hidden = true; loaded = false; S4.states.set(states, 'error'); return;
        }
        var db = res.database || {}, today = todayFrom(res.invoices);
        ctl.setRows(res.invoices.map(function (r) { return toRow(r, today); }));
        if (!db.present || !ctl.rows.length) {
          states.querySelector('[data-empty-title]').textContent = db.present ? 'The Register Is Empty' : 'No Invoices Yet';
          states.querySelector('[data-empty-text]').textContent = db.present ? EMPTY_HOW() : (db.message || EMPTY_HOW());
          filterEl.hidden = !db.present; AP.setRows(table, []); loaded = true; S4.states.set(states, 'empty'); ctl.select(null); return;
        }
        filterEl.hidden = false;
        AP.setRows(table, ctl.rows);
        loaded = true;
        if (!filter) makeFilter();
        var had = ctl.sel;
        ctl.settle(inView, true);
        if (ctl.sel != null && ctl.sel !== had) reveal(ctl.sel);
      });
    });
    function makeFilter() {
      filter = S4.filter(filterEl, {
        noun: 'invoice', nouns: 'invoices', searchFields: ['invoice_number', 'vendor_name', 'pr_po', 'sap_doc', 'description'],
        facets: [
          { field: 'status', label: 'Status', type: 'choice', values: ['Pending', 'Ready to Record', 'Recorded', 'Paid', 'Void'] },
          { field: 'age_band', label: 'Age (Days)', type: 'choice', values: BANDS },
          { field: 'paid_when', label: 'Paid', type: 'choice', values: ['This Month', 'Earlier'] }
        ],
        views: VIEWS()
      });
    }
    states.addEventListener('s4-retry', load);
    section.addEventListener('click', function (e) { if (e.target.closest('[data-clear-filters]') && filter) filter.clear(); });

    /* a click or the arrow keys: Orion puts the keyboard's row in focus, a click focuses it too */
    tableEl.addEventListener('focusin', function (e) {
      var r = rowOf(e.target.closest && e.target.closest('tbody tr[data-n]')); if (r) ctl.select(r.id);
    });
    tableEl.addEventListener('s4-select', function (e) {
      var r = e.detail && e.detail.data; if (r && r.id != null) ctl.select(r.id);
    });
    tableEl.addEventListener('s4-change', function (e) {
      if (e.detail && e.detail.type === 'view' && ctl.rows.length) { var had = ctl.sel; ctl.settle(inView); if (ctl.sel !== had) reveal(ctl.sel); }
    });
    /* Enter or a double click opens the invoice page */
    tableEl.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter' || e.target.closest('button, a, input')) return;
      var r = rowOf(e.target.closest('tbody tr[data-n]')); if (r) ctl.open(r.id);
    });
    tableEl.addEventListener('dblclick', function (e) {
      var r = rowOf(e.target.closest('tbody tr[data-n]')); if (r) ctl.open(r.id);
    });
    load(); AP.on('backend', load);
    return table;
  }

  /* the common frame: the empty and the filled panel switch on whether a row is selected */
  function swap(root, on) {
    root.querySelector('[data-dr-empty]').hidden = on;
    root.querySelector('[data-dr-panel]').hidden = !on;
  }

  /* ======================= Draft A: Details Beside ======================= */
  var A = {
    html: function () {
      return '<div class="s4-split ap-dr-split" data-layout="supporting" data-resizable data-resize-key="ap-draft-a">' +
        '<section class="s4-split-pane ap-dr-main" aria-label="Invoices">' + filterBar('a') + listStates('a') + '</section>' +
        '<aside class="s4-split-pane ap-dr-side" aria-label="Selected invoice">' +
          '<div data-dr-empty>' + emptyPane('ap-dr-empty') + '</div>' +
          '<div class="ap-dr-panel" data-dr-panel hidden>' +
            '<header class="ap-dr-head" data-dr-head></header>' +
            '<div class="s4-tabs" role="tablist" aria-label="Invoice" data-variant="secondary">' +
              '<button class="s4-tab" type="button" role="tab" id="dr-a-tab-details" aria-controls="dr-a-panel-details" aria-selected="true">Details</button>' +
              '<button class="s4-tab" type="button" role="tab" id="dr-a-tab-pdf" aria-controls="dr-a-panel-pdf" aria-selected="false">PDF</button>' +
              '<button class="s4-tab" type="button" role="tab" id="dr-a-tab-history" aria-controls="dr-a-panel-history" aria-selected="false">History</button>' +
            '</div>' +
            '<div class="s4-tab-panel ap-dr-scroll" role="tabpanel" id="dr-a-panel-details" aria-labelledby="dr-a-tab-details" data-dr-details></div>' +
            '<div class="s4-tab-panel ap-dr-tabfill" role="tabpanel" id="dr-a-panel-pdf" aria-labelledby="dr-a-tab-pdf" hidden><div data-dr-viewer></div></div>' +
            '<div class="s4-tab-panel ap-dr-scroll" role="tabpanel" id="dr-a-panel-history" aria-labelledby="dr-a-tab-history" data-dr-history hidden></div>' +
          '</div>' +
        '</aside></div>' + moreMenu('dr-a-more');
    },
    wire: function (section) {
      var $ = function (s) { return section.querySelector(s); };
      var tab = 'details', pdf = null, ui = {};
      var ctl = Controller(section, ui);
      ui.show = function (r) {
        swap(section, true);
        $('[data-dr-head]').innerHTML = headHtml(r, 'dr-a-more'); S4.init($('[data-dr-head]'));
        $('[data-dr-details]').innerHTML = nextHtml(r) + copyBoxes(r) + dl(summaryRows(r));
        $('[data-dr-history]').innerHTML = '<p class="ap-notes-help">Loading the history.</p>';
      };
      ui.detail = function (r, inv, history) {
        var merged = {}; for (var k in r) merged[k] = r[k]; for (var j in inv) if (inv[j] != null && inv[j] !== '') merged[j] = inv[j];
        merged.age = r.age; merged.flag_all = r.flag_all;
        $('[data-dr-details]').innerHTML = nextHtml(merged) + copyBoxes(merged) + dl(summaryRows(merged));
        $('[data-dr-history]').innerHTML = historyHtml(history);
      };
      ui.error = function (r, text) { $('[data-dr-history]').innerHTML = '<p class="ap-notes-help">' + esc(text) + '</p>'; };
      ui.empty = function () { swap(section, false); };
      ui.wantsPdf = function () { return tab === 'pdf'; };
      ui.pdf = function (inv) { if (!pdf) pdf = PdfPane($('[data-dr-viewer]')); pdf.show(inv); };
      tableSide(section, 'a', ctl, ui);
      ctl.wire($('.ap-dr-side'), 'dr-a-more'); wireCopy($('[data-dr-details]'));
      /* the tab chosen stays while moving between rows; the PDF is only asked for when its tab is shown */
      $('.s4-tabs').addEventListener('s4-change', function (e) {
        var id = e.detail && e.detail.tab && e.detail.tab.id;
        tab = id === 'dr-a-tab-pdf' ? 'pdf' : id === 'dr-a-tab-history' ? 'history' : 'details';
        if (tab === 'pdf') ctl.flush();
      });
    }
  };

  /* ======================= Draft B: PDF Beside ======================= */
  var B = {
    html: function () {
      return '<div class="s4-split ap-dr-split" data-layout="supporting" data-resizable data-resize-key="ap-draft-b">' +
        '<section class="s4-split-pane ap-dr-main" aria-label="Invoices">' + filterBar('b') + listStates('b') + '</section>' +
        '<aside class="s4-split-pane ap-dr-side ap-dr-side-b" aria-label="Selected invoice">' +
          '<div data-dr-empty>' + emptyPane('ap-dr-empty') + '</div>' +
          '<div class="ap-dr-panel" data-dr-panel hidden>' +
            '<header class="ap-dr-head" data-dr-head></header>' +
            '<div class="ap-dr-summary" data-dr-summary></div>' +
            '<button class="s4-button ap-dr-more-btn" data-variant="text" type="button" data-expand="dr-b-more" aria-expanded="false">More Details<span class="s4-icon" data-icon="chevron-down"></span></button>' +
            '<div class="s4-expand" id="dr-b-more" data-variant="inset" hidden><div class="s4-expand-body" data-dr-more></div></div>' +
            '<div class="ap-dr-pdf" data-dr-viewer></div>' +
          '</div>' +
        '</aside></div>' + moreMenu('dr-b-more-menu');
    },
    wire: function (section) {
      var $ = function (s) { return section.querySelector(s); };
      var pdf = null, ui = {};
      var ctl = Controller(section, ui);
      function summary(r) {
        return '<p class="ap-dr-amount s4-title-large s4-emphasized">' + (money(r) || '—') + '</p>' +
          '<p class="ap-dr-line">' + flagLine(r) + '</p>' +
          '<p class="ap-dr-line ap-dr-muted">' + (r.pr_po ? 'PO / PR ' + esc(r.pr_po) + ' · ' : '') + 'Received ' + esc(receivedText(r)) + '</p>' + nextHtml(r) + copyBoxes(r);
      }
      ui.show = function (r) {
        swap(section, true);
        $('[data-dr-head]').innerHTML = headHtml(r, 'dr-b-more-menu'); S4.init($('[data-dr-head]'));
        $('[data-dr-summary]').innerHTML = summary(r);
        $('[data-dr-more]').innerHTML = dl(restRows(r));
      };
      ui.detail = function (r, inv) {
        var merged = {}; for (var k in r) merged[k] = r[k]; for (var j in inv) if (inv[j] != null && inv[j] !== '') merged[j] = inv[j];
        merged.age = r.age; merged.flag_all = r.flag_all;
        $('[data-dr-summary]').innerHTML = summary(merged);
        $('[data-dr-more]').innerHTML = dl(restRows(merged));
      };
      ui.error = function () {};
      ui.empty = function () { swap(section, false); };
      ui.wantsPdf = function () { return true; };
      ui.pdf = function (inv) { if (!pdf) pdf = PdfPane($('[data-dr-viewer]')); pdf.show(inv); };
      tableSide(section, 'b', ctl, ui);
      ctl.wire($('.ap-dr-side'), 'dr-b-more-menu'); wireCopy($('[data-dr-summary]'));
    }
  };

  /* ======================= Draft C: Three Panes ======================= */
  var C_VIEWS = [
    ['all', 'All', null], ['open', 'Open', function (r) { return OPEN.indexOf(r.status) >= 0; }],
    ['ready', 'Ready to Record', function (r) { return r.status === 'Ready to Record'; }],
    ['awaiting', 'Awaiting Payment', function (r) { return r.status === 'Recorded'; }],
    ['thirty', 'Over 30 Days', function (r) { return r.age != null && r.age > 30; }],
    ['paid', 'Paid This Month', function (r) { return r.status === 'Paid' && r.paid_when === 'This Month'; }]
  ];
  var C = {
    html: function () {
      return '<div class="ap-dr-three">' +
        '<section class="ap-dr-col ap-dr-list-col" aria-label="Invoices">' +
          '<div class="ap-dr-list-tools">' +
            '<div class="s4-search" role="search"><span class="s4-icon" data-icon="search"></span>' +
              '<input class="s4-search-input" type="search" placeholder="Search Invoice No., Vendor, PO" aria-label="Search invoices" data-dr-search>' +
              '<button class="s4-icon-button s4-search-clear" type="button" aria-label="Clear Search" hidden><span class="s4-icon" data-icon="close"></span></button></div>' +
            '<div class="s4-chip-set ap-dr-chips" data-select="single" aria-label="Views">' +
              C_VIEWS.map(function (v, i) { return '<button class="s4-chip" data-type="filter" type="button" value="' + v[0] + '" aria-pressed="' + (i === 0 ? 'true' : 'false') + '">' + v[1] + '</button>'; }).join('') +
            '</div>' +
            '<p class="s4-label-medium ap-dr-count" role="status" aria-live="polite" data-dr-count></p>' +
          '</div>' +
          '<div class="ap-dr-list-scroll"><ul class="s4-list ap-dr-list" role="listbox" aria-label="Invoices" data-lines="2" data-dr-list></ul>' +
            '<div data-dr-none hidden>' + AP.views.empty({ icon: 'search', title: 'No Invoices Match', text: 'Nothing in the register fits this view or search. Try another view.' }) + '</div></div>' +
        '</section>' +
        '<section class="ap-dr-col ap-dr-detail-col" aria-label="Selected invoice">' +
          '<div data-dr-empty>' + emptyPane('ap-dr-empty') + '</div>' +
          '<div class="ap-dr-panel" data-dr-panel hidden>' +
            '<header class="ap-dr-head" data-dr-head></header>' +
            '<div class="ap-dr-scroll" data-dr-details></div>' +
          '</div>' +
        '</section>' +
        '<section class="ap-dr-col ap-dr-pdf-col" aria-label="Invoice PDF">' +
          '<div class="ap-dr-pdf-empty" data-dr-empty2>' + emptyPane('ap-dr-empty') + '</div>' +
          '<div class="ap-dr-pdf" data-dr-viewer hidden></div>' +
        '</section></div>' + moreMenu('dr-c-more');
    },
    wire: function (section) {
      var $ = function (s) { return section.querySelector(s); };
      var list = $('[data-dr-list]'), none = $('[data-dr-none]'), search = $('[data-dr-search]'), clear = $('.s4-search-clear'), chips = $('.ap-dr-chips');
      var view = 'all', q = '', shown = [], pdf = null, ui = {};
      var ctl = Controller(section, ui);
      var norm = function (s) { return String(s == null ? '' : s).toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').trim(); };

      function item(r) {
        return '<li role="none"><div class="s4-list-item" role="option" tabindex="-1" aria-selected="false" data-value="' + r.id + '">' +
          '<span class="s4-list-content"><span class="s4-list-headline">' + esc(r.vendor_name || 'Unknown Vendor') + '</span>' +
            '<span class="s4-list-supporting"><span class="s4-num">' + esc(invNo(r)) + '</span> · ' + esc(r.status) + (r.age != null ? ' · ' + r.age + ' Days' : '') + '</span></span>' +
          '<span class="s4-list-trailing">' + (money(r) || '') + '</span></div></li>';
      }
      function draw() {
        var f = C_VIEWS.filter(function (v) { return v[0] === view; })[0][2], needle = norm(q);
        shown = ctl.rows.filter(function (r) { return (!f || f(r)) && (!needle || norm(r.search_text).indexOf(needle) >= 0); });
        list.innerHTML = shown.map(item).join('');
        none.hidden = !!shown.length || !ctl.rows.length; list.hidden = !shown.length;
        $('[data-dr-count]').textContent = shown.length.toLocaleString() + ' of ' + ctl.rows.length.toLocaleString() + ' invoices';
        ui.mark(ctl.sel);
      }
      var opt = function (id) { return list.querySelector('.s4-list-item[data-value="' + id + '"]'); };
      ui.mark = function (id) {
        var tabbable = id != null && opt(id) ? opt(id) : list.querySelector('.s4-list-item');
        list.querySelectorAll('.s4-list-item').forEach(function (o) {
          o.setAttribute('aria-selected', String(id != null && +o.dataset.value === id));
          o.tabIndex = o === tabbable ? 0 : -1;
        });
      };
      ui.first = function () { return shown.length ? shown[0].id : null; };
      function reveal(id) { var o = opt(id); if (o) o.scrollIntoView({ block: 'nearest' }); }

      function body(r, inv, history) {
        var m = {}; for (var k in r) m[k] = r[k]; for (var j in inv || {}) if (inv[j] != null && inv[j] !== '') m[j] = inv[j];
        m.age = r.age; m.flag_all = r.flag_all;
        return nextHtml(m) + copyBoxes(m) + dl(summaryRows(m)) + '<h3 class="s4-title-small ap-dr-section">History</h3>' +
          (history ? historyHtml(history) : '<p class="ap-notes-help">Loading the history.</p>');
      }
      ui.show = function (r) {
        swap(section, true);
        $('[data-dr-empty2]').hidden = true; $('[data-dr-viewer]').hidden = false;
        $('[data-dr-head]').innerHTML = headHtml(r, 'dr-c-more'); S4.init($('[data-dr-head]'));
        $('[data-dr-details]').innerHTML = body(r, null, null);
        /* the PDF pane is always on screen: it loads once the selection rests, so it is asked for here */
      };
      ui.detail = function (r, inv, history) { $('[data-dr-details]').innerHTML = body(r, inv, history); };
      ui.error = function (r, text) { $('[data-dr-details]').insertAdjacentHTML('beforeend', '<p class="ap-notes-help">' + esc(text) + '</p>'); };
      ui.empty = function () { swap(section, false); $('[data-dr-empty2]').hidden = false; $('[data-dr-viewer]').hidden = true; };
      ui.wantsPdf = function () { return true; };
      ui.pdf = function (inv) { if (!pdf) pdf = PdfPane($('[data-dr-viewer]')); pdf.show(inv); };

      ctl.wire($('.ap-dr-detail-col'), 'dr-c-more'); wireCopy($('[data-dr-details]'));

      list.addEventListener('focusin', function (e) {
        var o = e.target.closest('.s4-list-item'); if (o) ctl.select(o.dataset.value);
      });
      list.addEventListener('click', function (e) {
        var o = e.target.closest('.s4-list-item'); if (o) ctl.select(o.dataset.value);
      });
      list.addEventListener('dblclick', function (e) {
        var o = e.target.closest('.s4-list-item'); if (o) ctl.open(o.dataset.value);
      });
      list.addEventListener('keydown', function (e) {
        var o = e.target.closest('.s4-list-item'); if (e.key === 'Enter' && o) { e.preventDefault(); ctl.open(o.dataset.value); }
      });
      chips.addEventListener('s4-change', function (e) { view = e.detail.value; redraw(); });
      search.addEventListener('input', function () { q = search.value; clear.hidden = !q; redraw(); });
      clear.addEventListener('click', function () { search.value = ''; q = ''; clear.hidden = true; redraw(); });
      function inShown(id) { return shown.some(function (r) { return r.id === id; }); }
      function redraw() {
        draw();
        var had = ctl.sel; ctl.settle(inShown);
        if (ctl.sel !== had) reveal(ctl.sel);
      }

      var load = AP.fresh(section, function () {
        return AP.api.invoices().then(function (res) {
          if (AP.isError(res)) { list.innerHTML = ''; none.hidden = false; $('[data-dr-count]').textContent = res.error.message; return; }
          var today = todayFrom(res.invoices);
          ctl.setRows(res.invoices.map(function (r) { return toRow(r, today); }));
          draw();
          if (!ctl.rows.length) { ctl.select(null); return; }
          var had = ctl.sel; ctl.settle(inShown, true);
          if (ctl.sel !== had) reveal(ctl.sel);
        });
      });
      load(); AP.on('backend', load);
    }
  };

  AP.views.register(KINDS.a, A);
  AP.views.register(KINDS.b, B);
  AP.views.register(KINDS.c, C);

  /* ---------- showing the drafts: View → Show Invoice List Drafts, or the address (#inv-draft-a …) ---------- */
  function stored() { try { return localStorage.getItem(STORE) === '1'; } catch (e) { return false; } }
  var byAddress = /^#inv-draft-/.test(location.hash);
  function setNav(on) {
    document.querySelectorAll('#rail .s4-nav-item[data-draft]').forEach(function (a) { a.hidden = !on; });
  }
  setNav(stored() || byAddress);
  AP.invoiceDrafts = {
    shown: function () { return stored(); },
    set: function (on) {
      try { localStorage.setItem(STORE, on ? '1' : '0'); } catch (e) {}
      setNav(on);
      var here = Object.keys(KINDS).some(function (k) { var v = document.querySelector('.s4-view[data-view="' + KINDS[k] + '"]'); return v && !v.hidden; });
      if (!on && here) S4.app.go(app, 'invoices');
    }
  };
})();
