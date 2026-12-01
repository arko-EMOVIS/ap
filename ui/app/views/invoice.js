/* The invoice page (AP_Design.md §5.4): .s4-subpage[data-page="invoice"], a supporting split with the PDF viewer on the
   left and Details · History on the right. P3 edits every spreadsheet field in place (Enter saves, Escape reverts, Undo
   in a snackbar; each save is a store change with history), edits the PO lines in an expand, and voids from More with
   a reason, inline. Status is never typed; the SAP fields are shown and are set on Record in SAP and Payments. Match
   and Reminders tabs come with P4 and P7. */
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

  /* ---------- editing (AP_Design.md §5.4): every save goes through Python (edit_invoice), which checks it and writes the
     history; the page redraws from what Python answers ---------- */
  var info = { editable: null, read_only: {}, companies: [] };
  AP.api.edit_info().then(function (r) { if (!AP.isError(r)) { info = r; if (current) details(current.invoice); } });
  function canEdit(f) { return !info.editable || info.editable.indexOf(f) >= 0; }
  function val(v) { return v == null ? '' : String(v); }
  function toast(text) { S4.snackbar({ text: text }); }
  function E(inv, field, label, o) {
    o = o || {};
    if (!canEdit(field)) return dl([R(label, val(inv[field]))]);
    return '<div class="s4-inline-edit ap-field" data-field="' + field + '"><label for="f-' + field + '">' + esc(label) + '</label>' +
      '<input id="f-' + field + '" value="' + esc(val(inv[field])) + '" maxlength="' + (o.max || 100) + '"' +
      (o.mode ? ' inputmode="' + o.mode + '"' : '') + (o.ph ? ' placeholder="' + o.ph + '"' : '') +
      ' data-undo-text="' + esc(label.replace(/ \(.*\)$/, '')) + ' changed" autocomplete="off"></div>';
  }
  function money(inv, field, label) { return E(inv, field, label + (inv.currency ? ' (' + inv.currency + ')' : ''), { mode: 'decimal', ph: '0.00', max: 20 }); }
  function dateField(inv, field, label) { return E(inv, field, label, { ph: 'YYYY-MM-DD', max: 10 }); }
  function companyField(inv) {
    var opts = '<option value=""></option>', seen = false;
    info.companies.forEach(function (c) {
      if (c.code === inv.company) seen = true;
      opts += '<option value="' + esc(c.code) + '"' + (c.code === inv.company ? ' selected' : '') + '>' + esc(c.label) + '</option>';
    });
    if (inv.company && !seen) opts += '<option value="' + esc(inv.company) + '" selected>' + esc(inv.company) + '</option>';
    return '<div class="s4-text-field ap-field" data-field="company"><select id="f-company" data-previous="' + esc(val(inv.company)) + '">' + opts + '</select><label for="f-company">Company</label></div>';
  }
  function grid(items) { return '<div class="ap-edit-grid">' + items.join('') + '</div>'; }

  /* cents from text, for the little "adds up" note only: Python is the one that decides */
  function cents(t) {
    if (t == null || String(t).trim() === '') return null;
    var m = /^\s*([-(]?)\$?([0-9,]*)(?:\.([0-9]*))?\)?\s*$/.exec(String(t)); if (!m || (m[2] === '' && !m[3])) return NaN;
    var whole = m[2].replace(/,/g, '') || '0', frac = ((m[3] || '') + '00').slice(0, 2), v = parseInt(whole + frac, 10);
    return m[1] ? -v : v;
  }
  function fmtCents(c) { var a = Math.abs(c), t = Math.floor(a / 100).toLocaleString('en-US') + '.' + ('0' + (a % 100)).slice(-2); return (c < 0 ? '-' : '') + t; }
  function splitNote(amounts, total) {
    var filled = amounts.filter(function (a) { return a != null; });
    if (!amounts.length) return '';
    if (!filled.length) return 'Not split yet: no line has an amount.';
    if (filled.length !== amounts.length) return 'Fill in every line’s amount, or leave them all blank.';
    if (filled.some(isNaN)) return 'One of the amounts is not a number.';
    var sum = filled.reduce(function (a, b) { return a + b; }, 0);
    if (total == null || isNaN(total)) return 'Lines add up to ' + fmtCents(sum) + '. Set the invoice amount to check them.';
    return sum === total ? 'Lines add up to the invoice amount (' + fmtCents(sum) + ').'
      : 'Lines add up to ' + fmtCents(sum) + ' of ' + fmtCents(total) + ': ' + (sum < total ? 'short' : 'over') + ' by ' + fmtCents(Math.abs(total - sum)) + '.';
  }
  function lineSummary(inv) { return splitNote(inv.lines.map(function (l) { return cents(l.amount); }), cents(inv.amount)); }

  function linesSection(inv) {
    var list = inv.lines.length ? '<ul class="s4-list" data-density="compact">' + inv.lines.map(function (l) {
      return '<li><div class="s4-list-item"><span class="s4-list-content"><span class="s4-list-headline s4-num">' + esc(l.po || l.pr || (l.no_po_needed ? 'No PO Needed' : 'No PO')) + '</span>' +
        '<span class="s4-list-supporting">' + esc([l.requestor, l.gl, l.cost_center, l.note].filter(Boolean).join(' · ')) + '</span></span>' +
        '<span class="s4-list-trailing"><span class="s4-list-amount s4-num">' + (l.amount ? AP.moneyHtml(l.amount, inv.currency) : 'Not Split') + '</span></span></div></li>';
    }).join('') + '</ul>' : '<p class="ap-notes-help">No PO lines yet. Add one when an invoice covers several POs or requestors.</p>';
    return '<section class="ap-lines" aria-label="PO Lines"><div class="ap-lines-head"><h3 class="s4-title-small">PO Lines</h3>' +
      '<button class="s4-button" data-variant="text" data-size="s" type="button" data-expand="inv-lines-edit" data-lines-open>Edit Lines</button></div>' +
      list + '<p class="ap-notes-help" data-lines-note>' + esc(lineSummary(inv)) + '</p>' +
      '<div class="s4-expand" id="inv-lines-edit" data-variant="inset" hidden><form class="s4-expand-body" data-lines-form novalidate>' +
        '<div data-lines-rows></div>' +
        '<p class="ap-notes-help" data-lines-sum aria-live="polite"></p>' +
        '<p class="ap-edit-error" role="alert" data-lines-error hidden></p>' +
        '<div class="s4-expand-actions"><button class="s4-button" data-variant="text" type="button" data-lines-add><span class="s4-icon" data-icon="add"></span>Add Line</button>' +
        '<button class="s4-button" data-variant="text" type="button" data-expand-close="cancel">Cancel</button>' +
        '<button class="s4-button" data-variant="tonal" type="submit">Save Lines</button></div>' +
      '</form></div></section>';
  }
  var LINE_FIELDS = [['po', 'PO', 40], ['pr', 'PR', 40], ['amount', 'Amount', 20], ['requestor', 'Requestor', 100], ['gl', 'GL', 40], ['cost_center', 'Cost Center / WBS', 60], ['note', 'Note', 500]];
  function lineRow(l, n) {
    var id = 'ln-' + n + '-';
    return '<fieldset class="ap-line-edit" data-minor="' + (l.minor_pr ? 1 : 0) + '"><legend class="s4-title-small">Line ' + (n + 1) + '</legend>' +
      '<div class="ap-edit-grid">' + LINE_FIELDS.map(function (f) {
        return '<div class="s4-text-field"><input id="' + id + f[0] + '" data-lf="' + f[0] + '" value="' + esc(val(l[f[0]])) + '" maxlength="' + f[2] + '"' +
          (f[0] === 'amount' ? ' inputmode="decimal"' : '') + ' autocomplete="off"><label for="' + id + f[0] + '">' + f[1] + '</label></div>';
      }).join('') + '</div>' +
      '<div class="ap-line-actions"><label class="s4-checkbox"><input type="checkbox" data-lf="no_po_needed"' + (l.no_po_needed ? ' checked' : '') + '><span class="s4-checkbox-box"></span>No PO Needed</label>' +
      '<button class="s4-button" data-variant="text" data-size="s" type="button" data-line-remove aria-label="Remove Line ' + (n + 1) + '"><span class="s4-icon" data-icon="close"></span>Remove Line</button></div></fieldset>';
  }
  function readLines(form) {
    return Array.prototype.map.call(form.querySelectorAll('.ap-line-edit'), function (fs) {
      var o = { minor_pr: fs.dataset.minor === '1' };
      fs.querySelectorAll('[data-lf]').forEach(function (i) { o[i.dataset.lf] = i.type === 'checkbox' ? i.checked : i.value; });
      return o;
    });
  }
  function wireLines(box, inv) {
    var form = box.querySelector('[data-lines-form]'), rows = form.querySelector('[data-lines-rows]');
    var err = form.querySelector('[data-lines-error]'), sum = form.querySelector('[data-lines-sum]');
    function note() {
      sum.textContent = splitNote(readLines(form).map(function (l) { return cents(l.amount); }), cents(inv.amount));
    }
    function draw(lines) { rows.innerHTML = lines.map(lineRow).join(''); S4.init(rows); err.hidden = true; note(); }
    function snapshot() {
      return inv.lines.map(function (l) {
        return { po: l.po, pr: l.pr, minor_pr: l.minor_pr, no_po_needed: l.no_po_needed, amount: l.amount, requestor: l.requestor, gl: l.gl, cost_center: l.cost_center, note: l.note };
      });
    }
    box.querySelector('[data-lines-open]').addEventListener('click', function () { draw(snapshot()); });
    form.addEventListener('input', note);
    form.addEventListener('click', function (e) {
      if (e.target.closest('[data-lines-add]')) { var ls = readLines(form); ls.push({}); draw(ls); return; }
      var rm = e.target.closest('[data-line-remove]');
      if (rm) {
        var all = readLines(form), idx = Array.prototype.indexOf.call(form.querySelectorAll('.ap-line-edit'), rm.closest('.ap-line-edit'));
        all.splice(idx, 1); draw(all);
      }
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var before = snapshot(), id = inv.id;
      AP.api.edit_lines(id, readLines(form)).then(function (res) {
        if (AP.isError(res)) { err.textContent = res.error.message; err.hidden = false; return; }
        accept(res, true);
        S4.snackbar({ text: 'PO lines changed', action: 'Undo', onAction: function () {
          AP.api.edit_lines(id, before).then(function (r2) { if (AP.isError(r2)) toast(r2.error.message); else accept(r2, true); });
        } });
      });
    });
  }

  /* ---------- Void: an inline question with a reason, never a dialog (AP_Design.md §11) ---------- */
  function voidReason(h) {
    for (var i = h.length - 1; i >= 0; i--) if (h[i].action === 'status' && h[i].new === 'Void') return h[i].note || '';
    return '';
  }
  function voidForm(inv) {
    if (inv.status === 'Void') return '';
    var insap = inv.status === 'Recorded' || inv.status === 'Paid';
    return '<div class="s4-expand" id="inv-void" data-variant="inset" hidden><form class="s4-expand-body" data-void-form novalidate>' +
      '<p>Void this invoice? It stays in the record with the status Void, and Undo puts it back.</p>' +
      (insap ? '<label class="s4-checkbox"><input type="checkbox" data-void-sap><span class="s4-checkbox-box"></span>This invoice is ' + esc(inv.status) + ' in SAP. I know voiding it here does not change SAP.</label>' : '') +
      '<div class="s4-text-field"><input id="inv-void-reason" maxlength="500" data-void-reason autocomplete="off"><label for="inv-void-reason">Reason</label></div>' +
      '<p class="ap-edit-error" role="alert" data-void-error hidden></p>' +
      '<div class="s4-expand-actions"><button class="s4-button" data-variant="text" type="button" data-expand-close="cancel">Cancel</button>' +
      '<button class="s4-button" data-variant="tonal" data-color="error" type="submit">Void Invoice</button></div></form></div>';
  }
  function wireVoid(box, inv) {
    var form = box.querySelector('[data-void-form]'); if (!form) return;
    var err = form.querySelector('[data-void-error]');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var sap = form.querySelector('[data-void-sap]'), id = inv.id;
      AP.api.void_invoice(id, form.querySelector('[data-void-reason]').value, sap ? sap.checked : false).then(function (res) {
        if (AP.isError(res)) { err.textContent = res.error.message; err.hidden = false; return; }
        accept(res, true);
        S4.snackbar({ text: 'Invoice voided', action: 'Undo', onAction: function () {
          AP.api.undo_void(id).then(function (r2) { if (AP.isError(r2)) toast(r2.error.message); else accept(r2, true); });
        } });
      });
    });
  }
  /* ---------- a status set by hand (Decisions 48): an inline question, the history says "Set by hand" ---------- */
  var BY_HAND = { Pending: 'Pending', 'Ready to Record': 'Ready to Record', Recorded: 'Recorded', Paid: 'Paid' };
  var pendingStatus = null;   /* {id, status}: asked from the register's row menu before the page had loaded */
  function statusForm() {
    return '<div class="s4-expand" id="inv-status" data-variant="inset" hidden><form class="s4-expand-body" data-status-form novalidate>' +
      '<p data-status-text></p>' +
      '<label class="s4-checkbox"><input type="checkbox" data-status-move checked><span class="s4-checkbox-box"></span>Move the PDF Too (to the folder for that status)</label>' +
      '<div class="s4-text-field"><input id="inv-status-note" maxlength="500" data-status-note autocomplete="off"><label for="inv-status-note">Note (Optional)</label></div>' +
      '<p class="ap-edit-error" role="alert" data-status-error hidden></p>' +
      '<div class="s4-expand-actions"><button class="s4-button" data-variant="text" type="button" data-expand-close="cancel">Cancel</button>' +
      '<button class="s4-button" data-variant="tonal" type="submit" data-status-go>Set Status</button></div></form></div>';
  }
  function wireStatus(box) {
    var form = box.querySelector('[data-status-form]'); if (!form) return;
    var err = form.querySelector('[data-status-error]');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var inv = AP.invoicePage.current(); if (!inv) return;
      var id = inv.id, st = form.dataset.status;
      AP.api.set_status_by_hand(id, st, form.querySelector('[data-status-note]').value, form.querySelector('[data-status-move]').checked).then(function (res) {
        if (AP.isError(res)) { err.textContent = res.error.message; err.hidden = false; return; }
        accept(res, true);
        var moved = res.done && res.done.moved_to;
        S4.snackbar({ text: 'Marked ' + st + (moved ? ', PDF moved to ' + moved : ''), action: 'Undo', onAction: function () {
          AP.api.undo_status_by_hand(id).then(function (r2) { if (AP.isError(r2)) toast(r2.error.message); else accept(r2, true); });
        } });
      });
    });
  }
  function openStatus(status) {
    var inv = AP.invoicePage.current(); if (!inv || !BY_HAND[status]) return;
    if (inv.status === status) { toast('This invoice is already ' + status + '.'); return; }
    var tab = document.getElementById('inv-tab-details'); if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
    var f = $('[data-status-form]'); if (!f) return;
    f.dataset.status = status;
    f.querySelector('[data-status-text]').textContent = 'Mark this invoice ' + status + ' by hand? It is ' + inv.status +
      ' now. The history will say the status was set by hand, and Undo puts it back.';
    f.querySelector('[data-status-go]').textContent = 'Mark ' + status;
    f.querySelector('[data-status-error]').hidden = true;
    S4.expand.open('inv-status');
  }
  function openVoid() {
    var inv = AP.invoicePage.current(); if (!inv || inv.status === 'Void') return;
    var tab = document.getElementById('inv-tab-details'); if (tab && tab.getAttribute('aria-selected') !== 'true') tab.click();
    var f = $('[data-void-form]'); if (f) { f.querySelector('[data-void-error]').hidden = true; S4.expand.open('inv-void'); }
  }

  /* a redraw from what Python answered (after lines or Void); one field only refreshes what depends on it */
  function accept(res, redraw) {
    current = res;
    header(res.invoice); history(res.history);
    if (redraw) details(res.invoice);
    AP.emit('record-changed', { source: 'invoices' });   /* the Invoices list, Record, Payments, Reminders, the status bar */
    AP.emit('invoice-position'); S4.commands.refresh();
  }
  function ageText(inv) { return inv.age_days != null && AP.invoices.OPEN.indexOf(inv.status) >= 0 ? inv.age_days + ' Days' : '—'; }
  function saveField(field, value, previous, put) {
    var id = current.invoice.id, changes = {};
    changes[field] = value;
    AP.api.edit_invoice(id, changes).then(function (res) {
      if (AP.isError(res)) { put(previous); toast(res.error.message); return; }
      if (!current || current.invoice.id !== id) return;
      accept(res, false);
      put(res.invoice[field]);
      var inv = res.invoice;
      if (field === 'currency') { details(inv); return; }
      if (field === 'amount') { var n = $('[data-lines-note]'); if (n) n.textContent = lineSummary(inv); }
      if (field === 'date_received') { var a = $('[data-age]'); if (a) a.textContent = ageText(inv); }
    });
  }

  function details(inv) {
    var flags = inv.flags.length
      ? '<ul class="ap-flag-list">' + inv.flags.map(function (f) { return '<li><b>' + esc(f.label) + '</b>' + (f.note ? '<span>' + esc(f.note) + '</span>' : '') + '</li>'; }).join('') + '</ul>'
      : '';
    var banner = inv.status === 'Void'
      ? '<div class="s4-banner ap-void-banner" role="status" data-tone="error"><span class="s4-icon" data-icon="warning"></span><p class="s4-banner-text"><b>This invoice is void.</b> Reason: ' +
        esc(voidReason(current ? current.history : []) || 'none written') + '. It stays in the record.</p></div>'
      : '';
    var out = banner + voidForm(inv) + statusForm() +
      dl([H('Status', AP.invoices.statusPill(inv.status), true), H('Flags', flags || 'None', true)]) +
      grid([E(inv, 'vendor_name', 'Vendor', { max: 200 }), E(inv, 'vendor_id', 'Vendor ID', { max: 20 }), companyField(inv),
        E(inv, 'invoice_number', 'Invoice No.'), dateField(inv, 'invoice_date', 'Invoice Date'), dateField(inv, 'date_received', 'Received'),
        E(inv, 'currency', 'Currency', { max: 3, ph: 'USD' }), money(inv, 'amount', 'Amount'), money(inv, 'tax', 'Tax'), money(inv, 'gst', 'GST'), money(inv, 'qst', 'QST'),
        E(inv, 'requestor', 'Requestor'), E(inv, 'pr_po', 'PO / PR')]) +
      '<div class="ap-edit-wide">' + E(inv, 'description', 'Description', { max: 500 }) + '</div>' +
      dl([H('Age', '<span data-age>' + esc(ageText(inv)) + '</span>', true), R('GR', inv.gr), R('GR Variance', inv.gr_variance)]) +
      '<p class="ap-notes-help">GR and GR Variance are worked out by AP from the SAP exports, never typed.</p>' +
      linesSection(inv) +
      '<h3 class="s4-title-small ap-dl-head">Coding</h3>' +
      grid([E(inv, 'gl', 'GL', { max: 40 }), E(inv, 'cost_center', 'Cost Center / WBS', { max: 60 }), E(inv, 'service_period', 'Service Period', { max: 60 }),
        E(inv, 'passthrough', 'Passthrough', { max: 60 }), dateField(inv, 'passthrough_month', 'Passthrough Month'), E(inv, 'project', 'Project')]) +
      '<h3 class="s4-title-small ap-dl-head">SAP</h3>' +
      dl([R('SAP Doc #', inv.sap_doc, true), R('Recorder', inv.recorder), R('Date Recorded', AP.invoices.dateText(inv.date_recorded)),
        R('Paid By', inv.paid_by), R('Payment Date', AP.invoices.dateText(inv.payment_date)), R('SAP Payment #', inv.sap_payment)]) +
      '<p class="ap-notes-help">Set on Record in SAP (document number, recorder, date recorded) and on Payments (payment number, paid by, payment date). They are shown here, not typed.</p>' +
      '<h3 class="s4-title-small ap-dl-head">Review and Follow-Up</h3>' +
      grid([E(inv, 'reviewed_by', 'Reviewed By'), E(inv, 'follow_up_attempts', 'Follow-Up Attempts', { max: 4, mode: 'numeric' }), dateField(inv, 'follow_up_date', 'Follow-Up Date')]) +
      '<div class="ap-edit-wide ap-notes">' + E(inv, 'notes', 'Notes', { max: 4000 }) + '</div>' +
      '<p class="ap-notes-help">Every field here can be changed in place. Enter saves, Escape puts it back, and Undo is in the snackbar. Status is never typed: AP works it out.</p>';
    var box = $('[data-inv-details]');
    box.innerHTML = out;
    S4.init(box);
    box.querySelectorAll('.s4-inline-edit[data-field]').forEach(function (el) {
      el.addEventListener('s4-change', function (e) {
        saveField(el.dataset.field, e.detail.value, e.detail.previous == null ? '' : e.detail.previous, function (v) { S4.inlineEdit.set(el, v == null ? '' : v); });
      });
    });
    var sel = box.querySelector('select#f-company');
    if (sel) sel.addEventListener('change', function () {
      var previous = sel.dataset.previous || '', now = sel.value;
      sel.dataset.previous = now;
      var put = function (v) { sel.value = v == null ? '' : v; sel.dataset.previous = sel.value; };
      saveField('company', now, previous, put);
      S4.snackbar({ text: 'Company changed', action: 'Undo', onAction: function () { put(previous); saveField('company', previous, now, put); } });
    });
    wireLines(box, inv); wireVoid(box, inv); wireStatus(box);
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
      viewer.state(AP.views.empty({ cls: 'ap-viewer-state', icon: 'document', title: 'PDF Not Found',
        text: (note || 'No PDF is filed for this invoice').replace(/[.\s]+$/, '') + '. The record is kept; the invoice can still be read and its notes changed.' }), false);
    }
  }

  function load(id) {
    var mine = ++token;
    return AP.api.invoice(id).then(function (res) {
      if (mine !== token) return;
      if (AP.isError(res)) {
        $('.s4-subpage-title').textContent = 'Invoice';
        $('[data-inv-meta]').innerHTML = '';
        $('[data-inv-details]').innerHTML = AP.views.empty({ icon: 'warning', title: 'Couldn’t Open This Invoice', text: res.error.message });
        S4.init($('[data-inv-details]'));
        $('[data-inv-history]').innerHTML = '';
        current = null; return;
      }
      current = res;
      header(res.invoice); details(res.invoice); history(res.history); showViewer(res.invoice);
      AP.emit('invoice-position'); S4.commands.refresh();
      if (pendingStatus && pendingStatus.id === res.invoice.id) { var st = pendingStatus.status; pendingStatus = null; openStatus(st); }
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

  /* the page follows the record: it redraws on 'record-changed' while it shows, and when it is shown again after a
     change (Back from Match, say). Never while a field, the status form or the Void form has the keyboard: that waits
     until the focus leaves. The PDF viewer is left alone. */
  function typing() {
    var a = document.activeElement, box = $('[data-inv-details]');
    return !!(a && box && box.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
  }
  var waiting = false, follow = null;
  function followNow() {
    if (page.hidden || !current) return;
    if (typing()) { waiting = true; return; }
    var id = current.invoice.id, mine = token;
    return AP.api.invoice(id).then(function (res) {
      if (mine !== token || AP.isError(res) || !current || current.invoice.id !== id) return;
      if (typing()) { waiting = true; return; }
      current = res;
      header(res.invoice); details(res.invoice); history(res.history);
      AP.emit('invoice-position'); S4.commands.refresh();
    });
  }
  function startFollow() { follow = AP.fresh(page, followNow); }   /* AP.fresh comes from ap.js, the last script */
  if (document.readyState === 'complete') startFollow(); else window.addEventListener('load', startFollow, { once: true });
  page.addEventListener('focusout', function () {
    setTimeout(function () { if (waiting && follow && !typing()) { waiting = false; follow(); } }, 0);
  });

  AP.invoicePage = {
    current: function () { return current && current.invoice; },
    isOpen: function () { return !page.hidden; },
    /* the register's row menu: ask once the page has this invoice (it may still be loading) */
    markStatus: function (id, status) {
      if (current && current.invoice.id === id && !page.hidden) openStatus(status); else pendingStatus = { id: id, status: status };
    }
  };
  $('[data-inv-acrobat]').addEventListener('click', function () { if (viewer) viewer.openExternal(); });
  /* the commands this page owns (Match and Record in SAP are stubs in commands.js until their screens register them) */
  AP.commandsFor('edit', [
    { id: 'invoice.void', label: 'Void', group: 'Invoice', keywords: 'cancel remove delete duplicate',
      enabled: function () { var i = AP.invoicePage.isOpen() && AP.invoicePage.current(); return !!i && i.status !== 'Void'; }, run: openVoid }
  ].concat([['invoice.markPending', 'Pending'], ['invoice.markReady', 'Ready to Record'], ['invoice.markRecorded', 'Recorded'], ['invoice.markPaid', 'Paid']].map(function (c) {
    return { id: c[0], label: 'Mark ' + c[1] + '…', group: 'Invoice', keywords: 'status by hand set change',
      enabled: function () { var i = AP.invoicePage.isOpen() && AP.invoicePage.current(); return !!i && i.status !== c[1]; },
      run: function () { openStatus(c[1]); } };
  })));
  document.getElementById('inv-more').addEventListener('s4-select', function (e) {
    var inv = AP.invoicePage.current(); if (!inv) return;
    if (e.detail.value === 'copyno') AP.invoices.copyText(inv.invoice_number || '', 'Copied ' + (inv.invoice_number || 'invoice number'));
    if (e.detail.value === 'copytext') AP.invoices.copyText(AP.invoices.label(inv), 'Copied ' + AP.invoices.label(inv));
    if (/^status:/.test(e.detail.value || '')) openStatus(e.detail.value.slice(7));
  });
})();
