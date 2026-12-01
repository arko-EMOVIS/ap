/* The Record Invoice page (AP_Design.md §5.5, §6.1, §6.2, §6.4): .s4-subpage[data-page="record-invoice"].
   The PDF on the left (about 60%), numbered copy boxes on the right, then the SAP Document box. The boxes and their order
   come from Python (rules/sap_entry.toml: Claude's reading until SAP's invoice screens are mapped with Arko), so this file
   draws whatever it is given. A click on a box copies its value and marks the next box as Next. Every value can be edited
   in place. Nothing is recorded until a person types the SAP number and presses Confirm Recorded. */
(function () {
  var AP = window.AP = window.AP || {};
  AP.record = AP.record || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var page = document.querySelector('[data-page="record-invoice"]');
  if (!page) return;
  var root = page.querySelector('[data-record-invoice-root]');
  var cur = null, viewer = null, token = 0, glEditing = false, glDraft = null, nextKey = null;

  function app() { return document.querySelector('.s4-app'); }
  function $(sel) { return root.querySelector(sel); }
  function say(text) { S4.snackbar({ text: text }); }
  function dateText(iso) { return AP.invoices.dateText(iso); }

  /* money in cents without floats, for the live total while the GL lines are being edited (Python checks again) */
  function cents(text) {
    var m = /^\s*(-?)(\d*)(?:\.(\d{0,2}))?\s*$/.exec(String(text || '').replace(/[,$]/g, ''));
    if (!m || (m[2] === '' && !m[3])) return null;
    var v = parseInt(m[2] || '0', 10) * 100 + parseInt(((m[3] || '') + '00').slice(0, 2), 10);
    return m[1] ? -v : v;
  }
  function fromCents(c) { var s = c < 0 ? '-' : ''; c = Math.abs(c); return s + Math.floor(c / 100) + '.' + ('0' + (c % 100)).slice(-2); }
  function group(text) { return String(text).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function moneyShown(t) { if (t == null || t === '') return ''; var m = /^(-?)(\d+)\.(\d\d)$/.exec(t); return m ? (m[1] ? '(' : '') + group(m[2]) + '.' + m[3] + (m[1] ? ')' : '') : t; }

  /* ---------- the copy box (§6.1) ---------- */
  var seq = 0;
  function copyBox(o) {
    /* o: key, label, n, value (shown), copy, editLabel, editable, disabled, why */
    var id = 'cb' + (++seq), empty = !o.copy;
    return '<div class="ap-copy" data-copy-key="' + esc(o.key) + '" data-copy="' + esc(o.copy) + '"' + (o.disabled || empty ? ' data-off' : '') + '>' +
      (o.n ? '<span class="ap-copy-n s4-num" aria-hidden="true">' + o.n + '</span>' : '') +
      '<button type="button" class="ap-copy-main" id="' + id + '" data-copy-go' + (o.disabled || empty ? ' disabled' : '') + ' aria-label="Copy ' + esc(o.label) + (empty ? ' (empty)' : '') + '"' + (o.why ? ' title="' + esc(o.why) + '"' : '') + '>' +
        '<span class="ap-copy-label">' + esc(o.label) + '</span>' +
        '<span class="ap-copy-value s4-num">' + (empty ? '<span class="ap-copy-empty">—</span>' : esc(o.shown == null ? o.copy : o.shown)) + '</span>' +
      '</button>' +
      '<span class="ap-copy-next" aria-hidden="true">Next</span>' +
      (o.editable ? '<button type="button" class="s4-icon-button" data-copy-edit aria-label="Edit ' + esc(o.label) + '" data-tooltip="Edit (F2)"><span class="s4-icon" data-icon="edit"></span></button>' : '') +
      '<button type="button" class="s4-icon-button" data-copy-icon' + (o.disabled || empty ? ' disabled' : '') + ' aria-label="Copy ' + esc(o.label) + '" data-tooltip="Copy"><span class="s4-icon" data-icon="copy"></span></button>' +
    '</div>';
  }
  AP.record.copyBox = copyBox;   /* the Invoice List Drafts draw the same boxes (views/invoices_drafts.js) */

  function boxesHtml(e) {
    return '<ol class="ap-copy-list" aria-label="SAP entry, in the order SAP asks">' + e.boxes.map(function (b) {
      var shown = b.copy;
      return '<li>' + copyBox({ key: b.key, label: b.label, n: b.n, copy: b.copy, shown: shown, editable: b.editable }) + '</li>';
    }).join('') + '</ol>';
  }

  function poHtml(e) {
    var inv = e.invoice, boxes = e.po_copy;
    return '<section class="ap-po" aria-label="PO Lines"><h3 class="s4-title-small">PO Lines</h3><ul class="ap-po-list">' + e.po_lines.map(function (l) {
      return '<li class="ap-po-row" data-line="' + l.line_no + '">' +
        '<p class="ap-po-head"><span>Line ' + l.line_no + '</span><span class="ap-po-item">PO item ' + (l.item ? '<b class="s4-num">' + esc(l.item) + '</b>' : 'not known yet') + '</span>' +
        (l.requestor ? '<span>' + esc(l.requestor) + '</span>' : '') + '</p>' +
        '<div class="ap-po-boxes" data-view-row>' +
          copyBox({ key: 'po-' + l.line_no, label: 'PO Number', copy: boxes.indexOf('po') >= 0 ? l.po : '', shown: l.po, editable: false }) +
          copyBox({ key: 'po-amount-' + l.line_no, label: 'Amount', copy: boxes.indexOf('amount') >= 0 ? l.copy_amount : '', shown: l.copy_amount || 'Not split', editable: false }) +
          '<button type="button" class="s4-button" data-variant="text" data-po-edit="' + l.line_no + '"><span class="s4-icon" data-icon="edit"></span>Edit Line</button>' +
        '</div>' +
        '<form class="ap-po-form" data-po-form="' + l.line_no + '" hidden>' +
          '<div class="s4-text-field"><label for="po-n-' + l.line_no + '">PO Number</label><input id="po-n-' + l.line_no + '" value="' + esc(l.po) + '" maxlength="10" inputmode="numeric" autocomplete="off"></div>' +
          '<div class="s4-text-field"><label for="po-a-' + l.line_no + '">Amount</label><input id="po-a-' + l.line_no + '" value="' + esc(l.amount || '') + '" inputmode="decimal" autocomplete="off"></div>' +
          '<button type="submit" class="s4-button" data-variant="tonal">Save Line</button>' +
          '<button type="button" class="s4-button" data-variant="text" data-po-cancel>Cancel</button>' +
        '</form>' +
      '</li>';
    }).join('') + '</ul></section>';
  }

  /* ---------- the GL lines (§6.4) ---------- */
  function glFoot(t) {
    return '<dl class="ap-gl-foot" aria-live="polite"><div><dt>Invoice Total</dt><dd class="s4-num" data-gl-total>' + esc(moneyShown(t.total)) + '</dd></div>' +
      '<div><dt>Allocated</dt><dd class="s4-num" data-gl-alloc>' + esc(moneyShown(t.allocated)) + '</dd></div>' +
      '<div><dt>Left to Allocate</dt><dd class="s4-num" data-gl-left>' + esc(moneyShown(t.left)) + '</dd><span class="ap-gl-word" data-gl-word>' + (t.adds_up ? 'Adds Up' : 'Does Not Add Up') + '</span></div></dl>';
  }
  function glHtml(e) {
    var cols = e.gl_columns, t = e.gl_totals, lines = glEditing ? glDraft : e.gl_lines;
    var head = '<h3 class="s4-title-small">GL Lines</h3>';
    if (glEditing) {
      return '<section class="ap-gl" aria-label="GL Lines">' + head +
        '<p class="ap-rec-help">This invoice has no PO, so it is entered as GL lines. Add a line to split it. The lines can be copied once they add up to the invoice.</p>' +
        '<div class="s4-table-wrap"><table class="s4-table ap-gl-table" data-density="compact"><caption class="s4-visually-hidden">GL lines</caption><thead><tr>' +
        cols.map(function (c) { return '<th scope="col"' + (c.format === 'money' ? ' class="s4-num"' : '') + '>' + esc(c.label) + '</th>'; }).join('') + '<th scope="col"><span class="s4-visually-hidden">Remove</span></th></tr></thead><tbody>' +
        lines.map(function (l, i) {
          return '<tr data-gl-row="' + i + '">' + cols.map(function (c) {
            return '<td><input class="ap-gl-input' + (c.format === 'money' ? ' s4-num' : '') + '" data-gl-field="' + c.key + '" value="' + esc(l[c.key] || '') + '" aria-label="' + esc(c.label) + ', line ' + (i + 1) + '" autocomplete="off"' + (c.format === 'money' ? ' inputmode="decimal"' : '') + '></td>';
          }).join('') + '<td><button type="button" class="s4-icon-button" data-gl-remove="' + i + '" aria-label="Remove Line ' + (i + 1) + '"' + (lines.length < 2 ? ' disabled' : '') + '><span class="s4-icon" data-icon="close"></span></button></td></tr>';
        }).join('') + '</tbody></table></div>' +
        '<div data-gl-foot>' + glFoot(liveTotals()) + '</div>' +
        '<div class="ap-gl-actions"><button type="button" class="s4-button" data-variant="text" data-gl-add><span class="s4-icon" data-icon="add"></span>Add Line</button>' +
        '<span class="ap-grow"></span><button type="button" class="s4-button" data-variant="text" data-gl-cancel>Cancel</button><button type="button" class="s4-button" data-variant="tonal" data-gl-save>Save Lines</button></div></section>';
    }
    var ok = t.adds_up;
    return '<section class="ap-gl" aria-label="GL Lines">' + head +
      (ok ? '' : '<p class="ap-rec-help" role="status">The lines do not add up to the invoice yet, so they cannot be copied. Edit the lines.</p>') +
      '<ol class="ap-gl-list">' + lines.map(function (l, i) {
        return '<li class="ap-gl-line"><p class="ap-po-head"><span>Line ' + (i + 1) + '</span></p><div class="ap-gl-boxes">' + cols.map(function (c) {
          var v = l[c.key] || '';
          var copy = c.format === 'money' && v ? group(v.replace('-', '')) : v;
          return copyBox({ key: 'gl-' + i + '-' + c.key, label: c.label, copy: copy, shown: copy, editable: false, disabled: !ok, why: ok ? '' : 'The lines must add up first' });
        }).join('') + '</div></li>';
      }).join('') + '</ol>' + glFoot(t) +
      '<div class="ap-gl-actions"><button type="button" class="s4-button" data-variant="tonal" data-gl-edit><span class="s4-icon" data-icon="edit"></span>Edit Lines</button></div></section>';
  }
  function liveTotals() {
    var total = cents(cur.gl_totals.total), sum = 0;
    glDraft.forEach(function (l) { var c = cents(l.amount); if (c != null) sum += c; });
    var left = (total || 0) - sum;
    return { total: cur.gl_totals.total, allocated: fromCents(sum), left: fromCents(left), adds_up: total != null && left === 0 };
  }
  function readDraft() {
    glDraft = Array.prototype.map.call(root.querySelectorAll('[data-gl-row]'), function (tr) {
      var l = {}; tr.querySelectorAll('[data-gl-field]').forEach(function (i) { l[i.dataset.glField] = i.value; }); return l;
    });
  }

  /* ---------- the SAP Document box (§6.2) ---------- */
  function sapHtml(e) {
    var inv = e.invoice;
    if (inv.status === 'Recorded' || inv.status === 'Paid') {
      var pending = e.sap_status !== 'Matched';
      return '<section class="ap-sapdoc" aria-label="SAP Document"><h3 class="s4-title-small">SAP Document</h3>' +
        '<p class="ap-sapdoc-done"><span class="s4-num ap-sapdoc-number">' + esc(inv.sap_doc || '') + '</span>' +
        '<span class="s4-status"' + (pending ? '' : ' data-tone="success"') + '>' + esc(e.sap_status || 'Pending Match') + '</span></p>' +
        '<p class="ap-rec-help">' + (inv.status === 'Paid' ? 'This invoice is Paid.' : 'Recorded by ' + esc(inv.recorder || '') + ' on ' + esc(dateText(inv.date_recorded)) + '. ' + (pending ? (AP.mode === 'folder' ? 'SAP has not confirmed this number. In a demo folder that is expected.' : 'SAP has not confirmed this number yet. It will once the next Vendor Items file is loaded in SAP Data.') : 'SAP has confirmed this number.')) + '</p>' +
        (inv.status === 'Recorded' ? '<button class="s4-button" data-variant="text" type="button" data-rec-undo><span class="s4-icon" data-icon="undo"></span>Undo Recording</button>' : '') + '</section>';
    }
    var off = !e.can_record;
    return '<section class="ap-sapdoc" aria-label="SAP Document"><h3 class="s4-title-small">SAP Document</h3>' +
      (e.problem ? '<p class="ap-rec-help" role="status">' + esc(e.problem) + '</p>' : '') +
      '<div class="ap-sapdoc-fields">' +
        '<div class="s4-text-field ap-sapdoc-number-field" data-sapdoc-field><label for="rec-sapdoc">SAP Document #</label><input id="rec-sapdoc" inputmode="numeric" maxlength="10" placeholder="5500000000" autocomplete="off"' + (off ? ' disabled' : '') + '><div class="s4-text-field-supporting" data-sapdoc-help>10 digits, usually starting 5500. You type it; AP never makes one.</div></div>' +
        '<div class="s4-text-field"><label for="rec-who">Recorder</label><input id="rec-who" value="' + esc(e.recorder) + '" maxlength="80" autocomplete="off"' + (off ? ' disabled' : '') + '></div>' +
        '<div class="s4-text-field" data-date-field><label for="rec-date">Date Recorded</label><input id="rec-date" value="' + esc(dateText(e.date_recorded)) + '" placeholder="MM/DD/YYYY" inputmode="numeric" autocomplete="off"' + (off ? ' disabled' : '') + '></div>' +
      '</div>' +
      '<div class="ap-sapdoc-go"><button class="s4-button" data-variant="filled" type="button" data-rec-confirm disabled><span class="s4-icon" data-icon="check"></span>Confirm Recorded</button>' +
      '<span class="ap-rec-keys">Ctrl+Enter confirms. AP stamps the PDF, checks the stamp and ' + (AP.mode === 'folder' ? 'moves it to Recorded Invoices' : 'files it in Awaiting Payment') + '.</span></div></section>';
  }

  /* ---------- drawing ---------- */
  function header(e) {
    var inv = e.invoice, cb = '';
    $('.s4-subpage-title').textContent = (inv.vendor_name || 'Unknown Vendor') + ' · Inv. ' + (inv.invoice_number || 'No Number');
    var meta = AP.invoices.statusPill(inv.status);
    if (e.credit) meta += '<span class="ap-flag-word">Credit Memo: enter it as a credit in SAP</span>';
    (inv.flags || []).forEach(function (f) { meta += '<span class="ap-flag-word" title="' + esc(f.note || '') + '">' + esc(f.label) + '</span>'; });
    $('[data-rec-meta]').innerHTML = meta;
    var skip = $('[data-rec-skip]');
    skip.hidden = !e.next_id; skip.dataset.next = e.next_id || ''; skip.dataset.label = e.next_label || '';
    return cb;
  }
  function entryHtml(e) {
    return '<div class="ap-rec-entry-body">' +
      '<h3 class="s4-title-small">SAP Entry</h3>' +
      '<p class="ap-rec-help">Click a box to copy it, then go down the column. Copy them from the top down: the order follows SAP’s invoice screen.</p>' +
      boxesHtml(e) +
      (e.mode === 'po' ? poHtml(e) : glHtml(e)) + sapHtml(e) + '</div>';
  }
  function render() {
    var box = $('[data-rec-entry]');
    box.innerHTML = entryHtml(cur);
    S4.init(box);
    markNext(nextKey);
    wireSap();
    S4.commands.refresh();
  }
  function showViewer(e) {
    var el = $('[data-rec-viewer]'), doc = e.documents[0];
    viewer = AP.viewer.mount(el);
    var ext = viewer.bar.querySelector('[data-act="external"]');
    if (doc) { if (ext) ext.disabled = false; viewer.load(doc.doc_id); }
    else {
      viewer.token = (viewer.token || 0) + 1; viewer.docId = null; viewer.doc = null; viewer.setEnabled(false);
      if (ext) ext.disabled = true;
      viewer.state(AP.views.empty({ cls: 'ap-viewer-state', icon: 'document', title: 'PDF Not Found', text: 'No PDF is filed for this invoice.' }), false);
    }
  }
  function shell() {
    root.innerHTML = '<div class="ap-rec-root">' +
      '<header class="s4-subpage-header ap-inv-head"><div class="ap-inv-headline"><h2 class="s4-subpage-title">Record Invoice</h2><div class="s4-subpage-meta" data-rec-meta></div></div>' +
      '<div class="ap-inv-actions"><button class="s4-button" data-variant="text" type="button" data-rec-skip hidden><span class="s4-icon" data-icon="forward"></span>Skip to Next</button>' +
      '<button class="s4-button" data-variant="tonal" type="button" data-rec-acrobat><span class="s4-icon" data-icon="export"></span>Open in Acrobat</button></div></header>' +
      '<div class="s4-split ap-inv-split ap-rec-split" data-layout="supporting" data-resizable data-resize-key="ap-record">' +
        '<section class="s4-split-pane ap-inv-main" aria-label="Invoice PDF"><div data-rec-viewer></div></section>' +
        '<aside class="s4-split-pane ap-inv-side ap-rec-side" data-sticky aria-label="SAP entry"><div data-rec-entry></div></aside>' +
      '</div></div>';
    S4.init(root);
    $('[data-rec-acrobat]').addEventListener('click', function () { if (viewer) viewer.openExternal(); });
    $('[data-rec-skip]').addEventListener('click', function (ev) {
      var b = ev.currentTarget; openPage(+b.dataset.next, b.dataset.label);
    });
    wireEntry($('[data-rec-entry]'));
  }
  function openPage(id, label) { S4.pages.open(app(), 'record-invoice', { id: String(id), title: label || 'Record Invoice' }); }

  /* ---------- copy: a click copies, the icon says so, the next box is marked ---------- */
  function boxes() { return Array.prototype.slice.call(root.querySelectorAll('.ap-copy:not([data-off])')); }
  function markNext(key) {
    root.querySelectorAll('.ap-copy[data-next]').forEach(function (b) { b.removeAttribute('data-next'); });
    var all = boxes(), target = null;
    if (key) { var i = all.findIndex(function (b) { return b.dataset.copyKey === key; }); target = all[i + 1] || null; }
    else target = all[0] || null;
    if (target) target.setAttribute('data-next', '');
    nextKey = key;
  }
  function copyBoxEl(b) {
    if (!b || b.hasAttribute('data-off')) return;
    var label = b.querySelector('.ap-copy-label').textContent, value = b.dataset.copy;
    AP.invoices.copyText(value, 'Copied ' + label);
    var icon = b.querySelector('[data-copy-icon] .s4-icon'); if (icon) { S4.icon.set(icon, 'check'); setTimeout(function () { S4.icon.set(icon, 'copy'); }, 1800); }
    b.setAttribute('data-copied', ''); setTimeout(function () { b.removeAttribute('data-copied'); }, 1800);
    markNext(b.dataset.copyKey);
  }
  function copyByKey(key) { var b = root.querySelector('.ap-copy[data-copy-key="' + key + '"]'); copyBoxEl(b); }
  function copyNext() { var b = root.querySelector('.ap-copy[data-next]'); copyBoxEl(b); }

  /* ---------- editing a box in place (Enter saves with Undo, Escape cancels) ---------- */
  function editBox(b) {
    var key = b.dataset.copyKey, box = cur.boxes.filter(function (x) { return x.key === key; })[0];
    if (!box || !box.editable) return;
    var shown = box.value == null ? '' : box.value;
    if (box.format === 'date' && shown) shown = dateText(shown);
    var wrap = document.createElement('div'); wrap.className = 's4-inline-edit ap-copy-edit'; wrap.dataset.undoText = box.label + ' changed';
    if (box.makes_pending) wrap.setAttribute('data-no-undo', '');
    wrap.innerHTML = '<label for="ed-' + key + '">' + esc(box.label) + '</label><input id="ed-' + key + '" value="' + esc(shown) + '" autocomplete="off"' + (box.format === 'money' ? ' inputmode="decimal"' : '') + '>';
    var main = b.querySelector('.ap-copy-main'); main.hidden = true; b.querySelector('.ap-copy-n') && (b.querySelector('.ap-copy-n').hidden = false);
    main.after(wrap); S4.init(wrap);
    var input = wrap.querySelector('input'); input.focus(); input.select();
    var saving = false;
    wrap.addEventListener('s4-change', function (ev) {
      saving = true;
      var id = cur.invoice.id, value = ev.detail.value;
      AP.api.record_edit(id, box.field, AP.record.isoDate(value)).then(function (res) {
        if (AP.isError(res)) { say(res.error.message); load(id); return; }
        if (cur && cur.invoice.id === id) { cur = res; header(res); render(); if (res.invoice.status === 'Pending') say(box.label + ' changed. The invoice is Pending until GR is worked out again with the next exports.'); }
      });
    });
    input.addEventListener('focusout', function () { setTimeout(function () { if (!saving && wrap.isConnected) render(); }, 0); });
  }

  /* ---------- events on the entry column ---------- */
  function wireEntry(box) {
    box.addEventListener('click', function (ev) {
      var t = ev.target;
      var go = t.closest('[data-copy-go], [data-copy-icon]');
      if (go && !go.disabled) { copyBoxEl(go.closest('.ap-copy')); return; }
      var ed = t.closest('[data-copy-edit]'); if (ed) { editBox(ed.closest('.ap-copy')); return; }
      var pe = t.closest('[data-po-edit]');
      if (pe) { var row = pe.closest('.ap-po-row'); row.querySelector('[data-view-row]').hidden = true; row.querySelector('[data-po-form]').hidden = false; row.querySelector('input').focus(); return; }
      if (t.closest('[data-po-cancel]')) { render(); return; }
      if (t.closest('[data-gl-edit]')) { glEditing = true; glDraft = cur.gl_lines.map(function (l) { return Object.assign({}, l); }); render(); return; }
      if (t.closest('[data-gl-cancel]')) { glEditing = false; glDraft = null; render(); return; }
      if (t.closest('[data-gl-add]')) { readDraft(); glDraft.push({ gl: '', amount: '', text: cur.boxes.filter(function (b) { return b.key === 'text'; }).map(function (b) { return b.copy; })[0] || '', cost_center: '', assignment: '', tax: '' }); render(); return; }
      var rm = t.closest('[data-gl-remove]');
      if (rm) {
        readDraft(); var at = +rm.dataset.glRemove, gone = glDraft.splice(at, 1)[0]; render();
        S4.snackbar({ text: 'Line ' + (at + 1) + ' removed', action: 'Undo', onAction: function () { if (glEditing && glDraft) { readDraft(); glDraft.splice(at, 0, gone); render(); } } });
        return;
      }
      if (t.closest('[data-gl-save]')) {
        readDraft();
        AP.api.record_save_gl(cur.invoice.id, glDraft).then(function (res) {
          if (AP.isError(res)) { say(res.error.message); return; }
          glEditing = false; glDraft = null; cur = res; render();
          say(res.gl_totals.adds_up ? 'GL lines saved. They add up, so they can be copied.' : 'GL lines saved. They do not add up yet, so they cannot be copied.');
        });
        return;
      }
      if (t.closest('[data-rec-undo]')) undo(cur.invoice.id);
      if (t.closest('[data-rec-confirm]')) confirm();
    });
    box.addEventListener('input', function (ev) {
      if (ev.target.closest('[data-gl-row]')) { readDraft(); $('[data-gl-foot]').innerHTML = glFoot(liveTotals()); }
    });
    box.addEventListener('keydown', function (ev) {
      if (ev.key === 'F2') { var b = ev.target.closest && ev.target.closest('.ap-copy'); if (b && b.querySelector('[data-copy-edit]')) { ev.preventDefault(); editBox(b); } }
      if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey) && ev.target.closest('.ap-sapdoc')) { ev.preventDefault(); confirm(); }
    });
    box.addEventListener('submit', function (ev) {
      var f = ev.target.closest('[data-po-form]'); if (!f) return;
      ev.preventDefault();
      var line = +f.dataset.poForm, inputs = f.querySelectorAll('input');
      AP.api.record_edit_po(cur.invoice.id, line, inputs[0].value, inputs[1].value).then(function (res) {
        if (AP.isError(res)) { say(res.error.message); return; }
        cur = res; header(res); render(); say(res.invoice.status === 'Pending' ? 'PO line changed. The invoice is Pending until GR is worked out again with the next exports.' : 'PO line changed');
      });
    });
  }

  /* ---------- the SAP Document box ---------- */
  var DIGITS = /^\d{10}$/;
  function wireSap() {
    var num = $('#rec-sapdoc'); if (!num) return;
    var who = $('#rec-who'), when = $('#rec-date'), btn = $('[data-rec-confirm]'), help = $('[data-sapdoc-help]'), field = $('[data-sapdoc-field]');
    var base = help.textContent;
    function check(final) {
      var v = num.value.replace(/\s+/g, '');
      if (num.value !== v) num.value = v;
      var ok = DIGITS.test(v), warn = ok && v.indexOf('5500') !== 0;
      if (final && v && !ok) { field.dataset.error = 'A SAP document number is 10 digits.'; }
      else { field.removeAttribute('data-error'); }
      help.textContent = warn ? 'This number does not start with 5500, which is how SAP document numbers usually begin. Check it. The PDF will not be stamped.' : base;
      btn.disabled = !(ok && who.value.trim() && when.value.trim() && cur.can_record);
      return warn;
    }
    num.addEventListener('input', function () { check(false); });
    num.addEventListener('blur', function () { check(true); });
    who.addEventListener('input', function () { check(false); });
    when.addEventListener('input', function () { check(false); });
    check(false);
  }
  function confirm() {
    var num = $('#rec-sapdoc'), btn = $('[data-rec-confirm]'); if (!num || !btn || btn.disabled) return;
    var id = cur.invoice.id, number = num.value.trim(), warn = number.indexOf('5500') !== 0;
    btn.disabled = true;
    AP.api.record_confirm(id, number, $('#rec-who').value, AP.record.isoDate($('#rec-date').value), warn).then(function (res) {
      if (AP.isError(res)) {
        var f = $('[data-sapdoc-field]'); if (f && res.error.code !== 'locked') f.dataset.error = res.error.message;
        say(res.error.message); btn.disabled = false; return;
      }
      var text = 'Recorded ' + res.sap_doc + (res.stamped ? ', stamped and moved' : ', moved (not stamped)');
      /* one snackbar, so its Undo is never replaced by a second one */
      S4.snackbar({ text: res.next_id ? text : text + '. That was the last Ready invoice.', action: 'Undo', onAction: function () { undo(id); } });
      AP.emit('record-changed', { source: 'record' });
      if (res.next_id) openPage(res.next_id, res.next_label);
      else S4.pages.back(app());
    });
  }
  function undo(id) {
    AP.api.record_undo(id).then(function (res) {
      if (AP.isError(res)) { say(res.error.message); return; }
      say(res.pending ? 'Recording undone. Something changed since, so the invoice is Pending until GR is worked out again. The stamp stays on the PDF.' : 'Recording undone. The stamp stays on the PDF; the original is kept.');
      AP.emit('record-changed', { source: 'record' });
      var here = S4.pages.current(app());
      if (here && here.name === 'record-invoice' && +here.id === id) load(id); else openPage(id);
    });
  }

  /* ---------- loading ---------- */
  function load(id) {
    var mine = ++token;
    if (!root.firstChild) shell();
    return AP.api.record_entry(id).then(function (res) {
      if (mine !== token) return;
      if (AP.isError(res)) {
        $('.s4-subpage-title').textContent = 'Record Invoice'; $('[data-rec-meta]').innerHTML = '';
        $('[data-rec-entry]').innerHTML = AP.views.empty({ icon: 'warning', title: 'Couldn’t Open This Invoice', text: res.error.message });
        S4.init($('[data-rec-entry]')); cur = null; return;
      }
      cur = res; glEditing = false; glDraft = null; nextKey = null;
      header(res); render(); showViewer(res);
    });
  }
  page.addEventListener('s4-open', function (e) { var id = +(e.detail && e.detail.id); if (id) load(id); });
  function ensure() {
    var here = S4.pages && S4.pages.current(app());
    if (!page.hidden && here && here.name === 'record-invoice' && +here.id && !(cur && cur.invoice.id === +here.id)) load(+here.id);
  }
  setTimeout(ensure, 0);
  AP.on('backend', ensure);
  page.addEventListener('s4-close', function () { token++; cur = null; S4.commands.refresh(); });

  AP.record.page = {
    isOpen: function () { return !page.hidden; },
    current: function () { return cur; },
    confirm: confirm, copyNext: copyNext, copyByKey: copyByKey,
    canConfirm: function () { var b = page.querySelector('[data-rec-confirm]'); return !!(b && !b.disabled); }
  };

  /* ---------- commands (§12): every box's copy is one, Confirm Recorded and Record in SAP replace stubs ---------- */
  var onPage = function () { return AP.record.page.isOpen() && !!cur; };
  var list = [
    { id: 'invoice.record', label: 'Record in SAP', group: 'Invoice', icon: 'check', keywords: 'sap copy boxes enter ready',
      enabled: function () {
        var open = AP.invoicePage && AP.invoicePage.isOpen() && AP.invoicePage.current();
        var r = open || (AP.invoices && AP.invoices.current());
        return !!(r && r.status === 'Ready to Record' && !onPage());
      },
      run: function () {
        var open = AP.invoicePage && AP.invoicePage.isOpen() && AP.invoicePage.current();
        var r = open || (AP.invoices && AP.invoices.current()); if (!r) return;
        S4.pages.open(app(), 'record-invoice', { id: String(r.id), title: AP.invoices.label(r) });
      } },
    { id: 'record.confirm', label: 'Confirm Recorded', group: 'Invoice', icon: 'check', enabled: function () { return onPage() && AP.record.page.canConfirm(); }, run: confirm },
    { id: 'record.copyNext', label: 'Copy Next Box', group: 'Invoice', icon: 'copy', keywords: 'record sap next copy', enabled: onPage, run: copyNext }
  ];
  [['company_code', 'Company Code'], ['vendor_id', 'Vendor'], ['invoice_date', 'Invoice Date'], ['reference', 'Reference'], ['amount', 'Amount'],
    ['currency', 'Currency'], ['tax', 'Tax'], ['text', 'Text']].forEach(function (k) {
    list.push({ id: 'record.copy.' + k[0], label: 'Copy ' + k[1], group: 'Invoice', icon: 'copy', keywords: 'record sap copy box', enabled: onPage, run: function () { copyByKey(k[0]); } });
  });
  AP.commandsFor('record', list);
})();
