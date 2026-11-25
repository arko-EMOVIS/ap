/* Inbox (AP_Design.md §5.2): the PDF beside the intake form.
   The PDF viewer (elements/viewer.js) on the left, the form on the right in a resizable split; "N Waiting", Previous / Next
   and Not an Invoice above them; the PDFs waiting in the AP Inbox folders are also the sidebar's Inbox Files tree.
   Everything that decides (money, dates, names, checks, moving files) is Python's: the page only shows it.
   - suggestions (vendor, invoice no., date, amount, POs printed on the PDF) arrive marked (.ap-suggested) and are never
     trusted: the person accepts them by typing, pressing Enter in the field, or just adding the invoice.
   - checks come back as one banner above the form; they never block.
   - a half-filled form keeps a draft per file in this page's localStorage ("Draft" in the tree); there is no dialog.
   Shared as AP.inbox. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var DRAFT = 'ap-inbox-draft:';
  var POLL_MS = 5000;
  var CURRENCIES = ['USD', 'CAD', 'EUR', 'GBP'];
  var PREFIX = { USD: '$', CAD: 'CAD$', EUR: '€', GBP: '£' };
  var REASONS = ['Statement', 'Remittance', 'Reminder', 'Not AP', 'Duplicate'];

  var S = { files: [], labels: {}, today: '', companies: [], current: null, busy: false, loaded: false, error: null,
            needsLook: [], quiet: false, suggested: {}, touched: {}, dirty: false, vendors: {}, selText: '', token: 0, sig: '', loadedPdf: null };
  var root = null, section = null, viewer = null, pollTimer = null, checkTimer = null, checkToken = 0;
  var $ = function (sel) { return root && root.querySelector(sel); };
  var $$ = function (sel) { return root ? Array.prototype.slice.call(root.querySelectorAll(sel)) : []; };

  /* ---------- small helpers ---------- */
  function bytes(b64) { var s = atob(b64), a = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; }
  function active() { return !!section && !section.hidden; }
  function currentFile() { return S.files.filter(function (f) { return f.id === S.current; })[0] || null; }
  function index() { for (var i = 0; i < S.files.length; i++) if (S.files[i].id === S.current) return i; return -1; }
  function dateText(iso) { return AP.invoices ? AP.invoices.dateText(iso) : (iso || ''); }
  function say(text) { S4.snackbar({ text: text }); }
  function hasDraft(id) { try { return !!localStorage.getItem(DRAFT + id); } catch (e) { return false; } }
  function readDraft(id) { try { var t = localStorage.getItem(DRAFT + id); return t ? JSON.parse(t) : null; } catch (e) { return null; } }
  function writeDraft(id, v) { try { localStorage.setItem(DRAFT + id, JSON.stringify(v)); } catch (e) {} }
  function clearDraft(id) { try { localStorage.removeItem(DRAFT + id); } catch (e) {} }
  function prefixFor(cur) { return PREFIX[cur] != null ? PREFIX[cur] : (cur || '$'); }
  function defaultCurrency(company) { return company === '1320' ? 'CAD' : 'USD'; }

  /* ---------- the form ---------- */
  function field(key, label, control, o) {
    o = o || {};
    return '<div class="s4-text-field' + (o.cls ? ' ' + o.cls : '') + '" data-in-field="' + key + '"' + (o.attrs ? ' ' + o.attrs : '') + '>' +
      (o.prefix != null ? '<span class="s4-text-field-affix" data-prefix data-in-prefix>' + esc(o.prefix) + '</span>' : '') +
      control + '<label for="in-' + key + '">' + esc(label) + (o.suggest !== false ? '<span class="ap-suggested-slot"></span>' : '') + '</label>' +
      (o.help ? '<div class="s4-text-field-supporting" data-in-help>' + esc(o.help) + '</div>' : '') + '</div>';
  }
  function input(key, v, extra) { return '<input id="in-' + key + '" data-f="' + key + '" value="' + esc(v || '') + '" autocomplete="off" ' + (extra || '') + '>'; }
  function select(key, v, options) {
    return '<select id="in-' + key + '" data-f="' + key + '">' + options.map(function (o) {
      return '<option value="' + esc(o[0]) + '"' + (o[0] === v ? ' selected' : '') + '>' + esc(o[1]) + '</option>'; }).join('') + '</select>';
  }
  function glRow(l, i) {
    l = l || {};
    return '<div class="ap-in-gl" data-in-gl role="group" aria-label="GL line ' + (i + 1) + '">' +
      '<div class="s4-text-field"><input id="in-gl-' + i + '-gl" data-g="gl" value="' + esc(l.gl || '') + '" autocomplete="off" inputmode="numeric"><label for="in-gl-' + i + '-gl">GL</label></div>' +
      '<div class="s4-text-field"><input id="in-gl-' + i + '-cc" data-g="cost_center" value="' + esc(l.cost_center || '') + '" autocomplete="off"><label for="in-gl-' + i + '-cc">Cost Center or WBS</label></div>' +
      '<div class="s4-text-field"><input id="in-gl-' + i + '-amt" data-g="amount" value="' + esc(l.amount || '') + '" inputmode="decimal" autocomplete="off"><label for="in-gl-' + i + '-amt">Amount</label></div>' +
      '<div class="s4-text-field"><input id="in-gl-' + i + '-txt" data-g="text" value="' + esc(l.text || '') + '" autocomplete="off"><label for="in-gl-' + i + '-txt">Text</label></div>' +
      '<button class="s4-icon-button" type="button" data-in-gl-remove aria-label="Remove GL line ' + (i + 1) + '" data-tooltip="Remove Line"><span class="s4-icon" data-icon="delete"></span></button></div>';
  }
  function formHtml(v) {
    var cur = v.currency, pre = prefixFor(cur);
    var companyOpts = S.companies.map(function (c) { return [c, S.labels[c] ? c + ' · ' + String(S.labels[c]).replace(/^\d+\s*[-·]?\s*/, '') : c]; });
    var sug = (v._poSuggestions || []).map(function (p) { return '<option value="' + esc(p.value) + '" data-supporting="Printed on the PDF">' + esc(p.value) + '</option>'; }).join('');
    var lines = (v.gl_lines && v.gl_lines.length ? v.gl_lines : [{}]).map(glRow).join('');
    return '' +
      '<div data-in-banner></div>' +
      '<fieldset class="ap-in-group"><legend class="s4-title-small">Invoice</legend>' +
        '<div class="s4-form-row">' +
          field('date_received', 'Date Received', input('date_received', v.date_received, 'type="date"'), { suggest: false }) +
          field('company', 'Company', select('company', v.company, companyOpts), { suggest: false }) +
        '</div>' +
        field('vendor_name', 'Vendor', '<input id="in-vendor_name" data-f="vendor_name" value="' + esc(v.vendor_name || '') + '" autocomplete="off"><input type="hidden" data-f="vendor_id" value="' + esc(v.vendor_id || '') + '"><template></template>',
          { cls: 's4-combobox', attrs: 'data-free data-min-chars="0"', help: 'Pick a vendor, or type a new one.' }) +
        '<div class="s4-form-row">' +
          field('invoice_number', 'Invoice No.', input('invoice_number', v.invoice_number)) +
          field('invoice_date', 'Invoice Date', input('invoice_date', v.invoice_date, 'type="date"')) +
        '</div>' +
        '<div class="s4-form-row">' +
          field('currency', 'Currency', select('currency', cur, CURRENCIES.map(function (c) { return [c, c]; })), { suggest: false }) +
          field('amount', 'Amount', input('amount', v.amount, 'inputmode="decimal"'), { prefix: pre, help: 'A credit memo is negative: -412.50 or (412.50).' }) +
        '</div>' +
        '<div class="s4-form-row">' +
          field('tax', 'Tax', input('tax', v.tax, 'inputmode="decimal"'), { prefix: pre, suggest: false }) +
          '<span class="ap-in-gst" data-in-1320 ' + (v.company === '1320' ? '' : 'hidden') + '>' +
            field('gst', 'GST', input('gst', v.gst, 'inputmode="decimal"'), { prefix: pre, suggest: false }) +
            field('qst', 'QST', input('qst', v.qst, 'inputmode="decimal"'), { prefix: pre, suggest: false }) +
          '</span>' +
        '</div>' +
        field('description', 'Description', input('description', v.description), { suggest: false }) +
        field('requestor', 'Requestor', '<input id="in-requestor" data-f="requestor" value="' + esc(v.requestor || '') + '" autocomplete="off"><template></template>',
          { cls: 's4-combobox', attrs: 'data-free data-min-chars="0"', suggest: false, help: 'Who asked for it. They are the one reminded.' }) +
      '</fieldset>' +
      '<fieldset class="ap-in-group"><legend class="s4-title-small">Coding</legend>' +
        '<div class="ap-in-coding" role="radiogroup" aria-label="Coding">' +
          '<label class="s4-radio"><input type="radio" name="in-coding" value="po" data-f="coding"' + (v.coding === 'po' ? ' checked' : '') + '><span class="s4-radio-ring"></span>PO / PR</label>' +
          '<label class="s4-radio"><input type="radio" name="in-coding" value="no_po" data-f="coding"' + (v.coding === 'no_po' ? ' checked' : '') + '><span class="s4-radio-ring"></span>No PO Needed</label>' +
        '</div>' +
        '<div data-in-po ' + (v.coding === 'po' ? '' : 'hidden') + '>' +
          '<div class="s4-text-field s4-tag-input" data-in-field="po_numbers" data-create data-noun="PO or PR number" data-values="' + esc((v.po_numbers || []).join(', ')) + '">' +
            '<label for="in-po_numbers">PO / PR<span class="ap-suggested-slot"></span></label><input id="in-po_numbers"><template>' + sug + '</template>' +
            '<div class="s4-text-field-supporting">PO numbers start 45, PRs 20. Press Enter or a comma after each. None means the invoice is flagged No PO.</div></div>' +
        '</div>' +
        '<div data-in-nopo ' + (v.coding === 'no_po' ? '' : 'hidden') + '>' +
          '<div class="ap-in-lines" data-in-field="gl_lines"><div data-in-gl-list>' + lines + '</div>' +
            '<div class="ap-in-lines-foot"><button class="s4-button" data-variant="text" type="button" data-in-gl-add><span class="s4-icon" data-icon="add"></span>Add Line</button>' +
            '<span class="ap-in-alloc" data-in-alloc aria-live="polite"></span></div>' +
            '<div class="s4-text-field-supporting" data-in-help></div></div>' +
        '</div>' +
      '</fieldset>' +
      '<fieldset class="ap-in-group"><legend class="s4-title-small">Details</legend>' +
        field('service_period', 'Service Period', input('service_period', v.service_period), { suggest: false }) +
        '<div class="s4-form-row">' +
          field('passthrough', 'Passthrough', input('passthrough', v.passthrough), { suggest: false }) +
          field('project', 'Project', input('project', v.project), { suggest: false }) +
        '</div>' +
        field('passthrough_month', 'Passthrough Month', input('passthrough_month', v.passthrough_month, 'type="month"'), { suggest: false }) +
        field('notes', 'Notes', '<textarea id="in-notes" data-f="notes" rows="2" maxlength="4000">' + esc(v.notes || '') + '</textarea>', { suggest: false, cls: '' }) +
      '</fieldset>' +
      '<div class="s4-form-actions ap-in-actions"><span class="s4-form-status" role="status" data-in-status></span>' +
        '<button class="s4-button" data-variant="filled" type="button" data-in-add><span class="s4-icon" data-icon="check"></span>Add Invoice<kbd class="s4-kbd" data-mod-enter></kbd></button></div>';
  }

  function blank(file) {
    var company = file ? file.company : (S.companies[0] || '1391');
    return { date_received: S.today, company: company, vendor_id: '', vendor_name: '', invoice_number: '', invoice_date: '', currency: defaultCurrency(company),
      tax: '', gst: '', qst: '', amount: '', description: '', requestor: '', coding: 'po', po_numbers: [], gl_lines: [], service_period: '',
      passthrough: '', project: '', passthrough_month: '', notes: '' };
  }

  /* what the form holds now, as Python's FormIn wants it (all text) */
  function collect() {
    var f = $('[data-in-form]'), v = {};
    if (!f) return v;
    f.querySelectorAll('[data-f]').forEach(function (el) {
      var k = el.dataset.f;
      if (el.type === 'radio') { if (el.checked) v[k] = el.value; return; }
      v[k] = el.value;
    });
    var tag = f.querySelector('[data-in-field="po_numbers"]');
    v.po_numbers = tag && S4.tagInput ? S4.tagInput.values(tag) : [];
    v.suggested = Object.keys(S.suggested);          /* Add Invoice counts as accepting these: Python writes them in the history */
    v.gl_lines = Array.prototype.map.call(f.querySelectorAll('[data-in-gl]'), function (row) {
      var l = {}; row.querySelectorAll('[data-g]').forEach(function (el) { l[el.dataset.g] = el.value; }); return l;
    });
    return v;
  }
  function setVal(key, value) {
    var el = $('[data-f="' + key + '"]'); if (!el) return;
    el.value = value == null ? '' : value;
    var box = el.closest('.s4-text-field');
    if (el.tagName === 'SELECT' && window.S4 && S4.textField) { try { S4.textField.refresh && S4.textField.refresh(box); } catch (e) {} }
    if (box && box.classList.contains('s4-combobox')) return;   /* an input event would open the list: never on its own */
    S.quiet = true; el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); S.quiet = false;   /* a script's change is not the person's: callers say what it counts as */
  }
  function setTags(tag, list) { S.quiet = true; try { S4.tagInput.set(tag, list); } finally { S.quiet = false; } }

  /* ---------- suggestion marks (.ap-suggested, §6.5) ---------- */
  function mark(key, source) {
    var box = $('[data-in-field="' + key + '"]'); if (!box) return;
    S.suggested[key] = source;
    box.classList.add('ap-suggested');
    var slot = box.querySelector('.ap-suggested-slot');
    if (slot) slot.innerHTML = '<span class="ap-suggested-mark" role="img" tabindex="0" aria-label="Suggested: ' + esc(source) + '" data-tooltip="Suggested. ' + esc(source) + '. Change it, or press Enter, to accept." ><span class="s4-icon" data-icon="sparkle"></span><span class="ap-suggested-word">Suggested</span></span>';
    S4.init(box);
  }
  function accept(key) {
    if (!S.suggested[key]) return;
    delete S.suggested[key];
    var box = $('[data-in-field="' + key + '"]'); if (!box) return;
    box.classList.remove('ap-suggested');
    var slot = box.querySelector('.ap-suggested-slot'); if (slot) slot.innerHTML = '';
  }

  /* ---------- checks: a banner, field errors ---------- */
  function setError(key, text) {
    var box = $('[data-in-field="' + key + '"]'); if (!box) return;
    if (text) box.setAttribute('data-error', text); else box.removeAttribute('data-error');
  }
  function showCheck(res, all) {
    if (!root || AP.isError(res)) return;
    var banner = $('[data-in-banner]'), list = res.warnings || [];
    var rows = list.map(function (w) { return '<li>' + esc(w.text) + '</li>'; });
    if (res.vendor_not_set_up) rows.push('<li>This vendor has no SAP vendor ID, so the invoice will be flagged Vendor Not Set Up.</li>');
    if (S.error) banner.innerHTML = '<div class="s4-banner" role="alert" data-tone="error"><span class="s4-icon" data-icon="error"></span><div class="s4-banner-text"><b>Not Added</b><br>' + esc(S.error) + '</div></div>';
    else banner.innerHTML = rows.length
      ? '<div class="s4-banner" role="status" data-tone="tertiary"><span class="s4-icon" data-icon="warning"></span><div class="s4-banner-text"><b>' + (list.length ? 'Check Before Adding' : 'Good to Know') + '</b><ul class="ap-in-warnings">' + rows.join('') + '</ul><span class="ap-in-warn-note">You can still add it. The warning is kept on the invoice as a flag.</span></div></div>'
      : '';
    S4.init(banner);
    ['company', 'invoice_date', 'date_received', 'passthrough_month', 'tax', 'gst', 'qst', 'amount', 'po_numbers', 'gl_lines', 'currency'].forEach(function (k) {
      setError(k, (all || S.touched[k]) ? (res.problems || {})[k] || '' : '');
    });
    Object.keys(res.required || {}).forEach(function (k) { if (all || S.touched[k]) setError(k, res.required[k]); });
    var gl = $('[data-in-gl-list]'), box = $('[data-in-field="gl_lines"]');
    if (box) { var h = box.querySelector('[data-in-help]'); if (h) h.textContent = (res.problems || {}).gl_lines || ''; }
    var alloc = $('[data-in-alloc]');
    if (alloc) {
      var a = res.allocation, cur = ($('[data-f="currency"]') || {}).value;
      alloc.textContent = a ? 'Invoice Total ' + AP.money(a.total, cur).text + ' · Allocated ' + AP.money(a.allocated, cur).text + ' · Left to Allocate ' + AP.money(a.left, cur).text : '';
    }
    var vend = $('[data-in-field="vendor_name"] [data-in-help]');
    if (vend) vend.textContent = res.vendor_not_set_up ? 'Not in the vendor list: flagged Vendor Not Set Up.' : (($('[data-f="vendor_id"]') || {}).value ? 'SAP vendor ID ' + $('[data-f="vendor_id"]').value + '.' : 'Pick a vendor, or type a new one.');
    return res;
  }
  function runCheck(all) {
    var mine = ++checkToken;
    return AP.api.inbox_check(collect()).then(function (res) { if (mine === checkToken) return showCheck(res, all); return res; });
  }
  function scheduleCheck() { clearTimeout(checkTimer); checkTimer = setTimeout(function () { runCheck(false); }, 350); }

  function changed(e) {
    if (S.quiet) return;
    var el = e && e.target && e.target.closest ? e.target.closest('[data-in-field]') : null;
    if (el) { S.touched[el.dataset.inField] = true; accept(el.dataset.inField); }
    S.dirty = true; S.error = null; saveDraft(); scheduleCheck();
  }
  function saveDraft() {
    var f = currentFile(); if (!f || !S.dirty) return;
    var v = collect(); v._suggested = Object.keys(S.suggested);
    writeDraft(f.id, v); renderTree();
  }

  /* ---------- wiring the form's controls ---------- */
  function wireForm() {
    var form = $('[data-in-form]');
    S4.init(form);
    var vend = form.querySelector('[data-in-field="vendor_name"]'), req = form.querySelector('[data-in-field="requestor"]');
    S4.combobox.source(vend, function (q) {
      return AP.api.inbox_lookup_vendors(q).then(function (r) {
        if (AP.isError(r)) return [];
        return r.vendors.map(function (x) { S.vendors[x.name] = x; return { value: x.name, label: x.name, supporting: x.id ? 'ID ' + x.id : 'No ID yet' }; });
      });
    });
    vend.addEventListener('s4-change', function (e) {
      var d = e.detail || {}, v = S.vendors[d.label || d.value];
      form.querySelector('[data-f="vendor_id"]').value = v && v.id ? v.id : '';
      var t = vend.querySelector('[data-f="vendor_name"]'); if (v) t.value = v.name;
    });
    vend.addEventListener('input', function (e) {
      if (e.target.dataset.f !== 'vendor_name') return;
      var v = S.vendors[e.target.value];
      form.querySelector('[data-f="vendor_id"]').value = v && v.id ? v.id : '';   /* a typed name that is not a listed one has no ID */
    });
    S4.combobox.source(req, function (q) {
      return AP.api.inbox_lookup_people(q).then(function (r) { return AP.isError(r) ? [] : r.people.map(function (p) { return { value: p.name, label: p.name }; }); });
    });
    form.addEventListener('input', changed);
    form.addEventListener('change', changed);
    form.addEventListener('s4-change', changed);
    form.addEventListener('focusout', function (e) {
      var box = e.target.closest && e.target.closest('[data-in-field]');
      if (box) { S.touched[box.dataset.inField] = true; scheduleCheck(); }
    });
    /* Enter accepts a suggestion in place (and never submits) */
    form.addEventListener('keydown', function (e) {
      var box = e.target.closest && e.target.closest('[data-in-field]');
      if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && box && S.suggested[box.dataset.inField] && e.target.tagName !== 'TEXTAREA') { accept(box.dataset.inField); e.preventDefault(); }
    });
    form.addEventListener('click', function (e) {
      var m = e.target.closest('.ap-suggested-mark'); if (m) { var b = m.closest('[data-in-field]'); if (b) say('Suggested: ' + S.suggested[b.dataset.inField] + '. Change it or press Enter to accept.'); }
    });
    var company = form.querySelector('[data-f="company"]'), currency = form.querySelector('[data-f="currency"]');
    company.addEventListener('change', function () {
      form.querySelector('[data-in-1320]').hidden = company.value !== '1320';
      if (!S.touched.currency) { currency.value = defaultCurrency(company.value); currency.dispatchEvent(new Event('change', { bubbles: true })); }
    });
    currency.addEventListener('change', function () {
      form.querySelectorAll('[data-in-prefix]').forEach(function (p) { p.textContent = prefixFor(currency.value); });
    });
    form.querySelectorAll('[data-f="coding"]').forEach(function (r) {
      r.addEventListener('change', function () {
        var po = form.querySelector('[data-f="coding"]:checked').value === 'po';
        form.querySelector('[data-in-po]').hidden = !po; form.querySelector('[data-in-nopo]').hidden = po;
      });
    });
    form.querySelector('[data-in-gl-add]').addEventListener('click', function () {
      var list = form.querySelector('[data-in-gl-list]'), n = list.querySelectorAll('[data-in-gl]').length;
      list.insertAdjacentHTML('beforeend', glRow({}, n)); S4.init(list); changed(); });
    form.querySelector('[data-in-gl-list]').addEventListener('click', function (e) {
      var b = e.target.closest('[data-in-gl-remove]'); if (!b) return;
      var row = b.closest('[data-in-gl]'), list = row.parentElement, saved = collect().gl_lines;
      if (list.querySelectorAll('[data-in-gl]').length === 1) { row.querySelectorAll('input').forEach(function (i) { i.value = ''; }); changed(); return; }
      var at = Array.prototype.indexOf.call(list.children, row), gone = saved[at];
      row.remove(); changed();
      S4.snackbar({ text: 'GL line removed', action: 'Undo', onAction: function () {
        var wrap = document.createElement('div'); wrap.innerHTML = glRow(gone, list.children.length);
        var node = wrap.firstChild; list.insertBefore(node, list.children[at] || null); S4.init(node); changed(); } });
    });
    form.querySelector('[data-in-add]').addEventListener('click', function () { add(); });
    var kbd = form.querySelector('[data-mod-enter]'); if (kbd) kbd.textContent = (/Mac|iP/.test(navigator.platform) ? '⌘' : 'Ctrl') + '+Enter';
    /* pdf suggestions for POs */
  }

  /* ---------- opening a file ---------- */
  function renderForm(values, poSuggestions) {
    var host = $('[data-in-form]'); S.suggested = {}; S.touched = {}; S.dirty = false; S.error = null;
    values._poSuggestions = poSuggestions || [];
    host.innerHTML = formHtml(values);
    wireForm();
  }

  function loadPdf(file) {
    if (!viewer || !file) return;
    var id = file.id;
    viewer.docId = id; viewer.local = false; viewer.name = file.name;
    S.loadedPdf = id;
    viewer.show(AP.api.inbox_pdf(id).then(function (r) { return AP.isError(r) ? r : { name: r.name, data: bytes(r.data_base64) }; }));
  }

  function openFile(id, quiet) {
    var file = S.files.filter(function (f) { return f.id === id; })[0];
    if (!file) { return; }
    var mine = ++S.token;
    if (S.current && S.current !== id && S.dirty) saveDraft();
    S.current = id; S.selText = '';
    $('[data-in-split]').hidden = false; $('[data-in-empty]').hidden = true;
    loadPdf(file);
    var draft = readDraft(id), values = blank(file);
    if (draft) { for (var k in draft) if (k.charAt(0) !== '_') values[k] = draft[k]; }
    renderForm(values);
    S.dirty = !!draft;
    chrome(); renderTree();
    runCheck(false);
    if (draft) return;
    AP.api.inbox_suggest(id).then(function (s) {
      if (mine !== S.token || AP.isError(s)) return;
      applySuggestions(s);
    });
  }

  /* suggestions fill an EMPTY field, marked; a field the person has already touched is left alone */
  function applySuggestions(s) {
    var v = collect();
    function put(key, value, source) {
      if (!value || (v[key] || '').trim() || S.touched[key]) return;
      setVal(key, value); S.dirty = false; mark(key, source);
    }
    if (s.vendor && !(v.vendor_name || '').trim()) {
      var box = $('[data-in-field="vendor_name"]');
      S.vendors[s.vendor.name] = { id: s.vendor.id, name: s.vendor.name };
      setVal('vendor_name', s.vendor.name); $('[data-f="vendor_id"]').value = s.vendor.id || '';
      if (box) S.touched.vendor_name = false;
      mark('vendor_name', s.vendor.source || 'Found in the PDF text and the vendor list'); S.dirty = false;
    }
    if (s.invoice_number) put('invoice_number', s.invoice_number.value, s.invoice_number.source);
    if (s.invoice_date) put('invoice_date', s.invoice_date.value, s.invoice_date.source);
    if (s.amount) put('amount', s.amount.value, s.amount.source);
    if (s.po_numbers && s.po_numbers.length) {
      var tag = $('[data-in-field="po_numbers"]');
      if (tag && !S4.tagInput.values(tag).length) {
        var tpl = tag.querySelector('template');
        tpl.innerHTML = s.po_numbers.map(function (p) { return '<option value="' + esc(p.value) + '" data-supporting="Printed on the PDF">' + esc(p.value) + '</option>'; }).join('');
        setTags(tag, s.po_numbers.map(function (p) { return p.value; }));
        mark('po_numbers', 'Printed on the PDF'); S.dirty = false;
      }
    }
    if (s.note) { var h = $('[data-in-status]'); if (h) h.textContent = s.note; }
    runCheck(false);
  }

  /* ---------- the list: the tree, the count, the empty state ---------- */
  function renderTree() {
    var tree = document.getElementById('inbox-files'), empty = document.getElementById('inbox-files-empty');
    if (!tree) return;
    var sig = JSON.stringify(S.files.map(function (f) { return [f.id, hasDraft(f.id), f.id === S.current]; }));
    if (empty) { empty.hidden = !!S.files.length; empty.textContent = S.loaded ? 'No files waiting. PDFs put in a company’s AP Inbox folder show here.' : 'Looking for files…'; }
    if (sig === S.sig) return; S.sig = sig;
    S4.tree.render(tree, S.files.map(function (f) {
      return { id: f.id, label: f.name.replace(/\.pdf$/i, ''), icon: 'document', count: hasDraft(f.id) ? 'Draft' : '', selected: f.id === S.current };
    }));
    tree.querySelectorAll('.s4-tree-item').forEach(function (it, i) {
      var f = S.files[i]; if (!f) return;
      it.dataset.fileId = f.id; it.title = f.name + ' · ' + f.company + ' · added ' + dateText(f.added);   /* the date added is in the tooltip: a date beside the name squeezed it */
    });
  }
  /* files AP moved but has no record of (a stop halfway): listed with where they are and what to do; nothing is fixed for you */
  function showLook() {
    var box = $('[data-in-look]'); if (!box) return;
    var list = S.needsLook || [];
    box.innerHTML = list.length ? '<div class="s4-banner" role="status" data-tone="tertiary"><span class="s4-icon" data-icon="warning"></span><div class="s4-banner-text"><b>Needs a Look</b>' +
      '<ul class="ap-in-warnings">' + list.map(function (x) { return '<li><b>' + esc(x.name) + '</b> is at ' + esc(x.where) + '. ' + esc(x.what) + '</li>'; }).join('') + '</ul></div></div>' : '';
    S4.init(box);
  }
  function chrome() {
    if (!root) return;
    var n = S.files.length, i = index();
    $('[data-in-count]').textContent = n ? n + ' Waiting' : 'Nothing Waiting';
    $('[data-in-prev]').disabled = i <= 0; $('[data-in-next]').disabled = i < 0 || i >= n - 1;
    var f = currentFile();
    $('[data-in-which]').textContent = f ? f.name + ' · ' + f.company : '';
    $('[data-in-notinv]').disabled = !f;
    S4.commands.refresh();
  }
  function showEmpty() {
    S.current = null;
    $('[data-in-split]').hidden = true; $('[data-in-empty]').hidden = false;
    var e = $('[data-in-empty]').querySelector('.s4-empty-text');
    if (e) e.textContent = S.error || 'Put invoice PDFs in a company’s AP Inbox folder and they open here beside the form.';
    var t = $('[data-in-empty]').querySelector('.s4-empty-title'); if (t) t.textContent = S.error ? 'The Inbox Can’t Be Read' : 'No Files Waiting';
    chrome(); renderTree();
  }

  /* re-list the folder: when the view opens and every few seconds while it is open; a file still syncing is just listed */
  function refresh(opts) {
    opts = opts || {};
    return AP.api.inbox_files().then(function (r) {
      if (!root) return;
      if (AP.isError(r)) { S.error = r.error.message; S.files = []; S.loaded = true; showEmpty(); return; }
      S.error = null; S.loaded = true; S.needsLook = r.needs_look || []; showLook(); S.labels = r.labels || {}; S.companies = r.companies || []; S.today = r.today || S.today;
      var before = index(), was = S.current;
      S.files = r.files;
      if (!S.files.length) { showEmpty(); return; }
      var cur = currentFile();
      if (opts.open && S.files.some(function (f) { return f.id === opts.open; })) { openFile(opts.open); return; }
      if (opts.after != null && !cur) { openFile(S.files[Math.min(Math.max(opts.after, 0), S.files.length - 1)].id); return; }
      if (!cur) { openFile(S.files[Math.min(Math.max(before, 0), S.files.length - 1)].id); return; }
      if (cur && viewer && S.loadedPdf === cur.id && !cur.busy && viewer.doc == null && !viewer.area.hasAttribute('aria-busy') && was === cur.id) loadPdf(cur);  /* it finished syncing: try again */
      chrome(); renderTree();
    });
  }
  function startPolling() { stopPolling(); pollTimer = setInterval(function () { if (active() && !document.hidden && !S.busy) refresh(); }, POLL_MS); }
  function stopPolling() { clearInterval(pollTimer); pollTimer = null; }

  /* ---------- actions ---------- */
  function go(d) {
    var i = index(), n = i + d; if (i < 0 || n < 0 || n >= S.files.length) return;
    openFile(S.files[n].id);
  }
  function firstProblem(res) {
    var order = ['company', 'vendor_name', 'invoice_number', 'invoice_date', 'currency', 'amount', 'tax', 'gst', 'qst', 'po_numbers', 'gl_lines', 'date_received', 'passthrough_month'];
    var keys = {}; Object.keys(res.problems || {}).concat(Object.keys(res.required || {})).forEach(function (k) { keys[k] = 1; });
    return order.filter(function (k) { return keys[k]; })[0];
  }
  function add() {
    var f = currentFile(); if (!f || S.busy) return;
    S.busy = true; S4.commands.refresh();
    var status = $('[data-in-status]'); if (status) status.textContent = 'Adding…';
    var values = collect();
    AP.api.inbox_check(values).then(function (res) {
      if (AP.isError(res)) { S.busy = false; if (status) status.textContent = ''; say(res.error.message); return; }
      var bad = firstProblem(res);
      if (bad) {
        S.busy = false; if (status) status.textContent = '';
        showCheck(res, true);
        var el = $('[data-in-field="' + bad + '"] input, [data-in-field="' + bad + '"] select');
        if (el) { el.scrollIntoView({ block: 'center' }); el.focus(); }
        return;
      }
      return AP.api.inbox_add(f.id, values).then(function (r) {
        S.busy = false; if (status) status.textContent = '';
        if (AP.isError(r)) { S.error = r.error.message; showCheck(res, false); S4.commands.refresh(); return; }
        var at = index(); clearDraft(f.id); S.dirty = false;
        S4.snackbar({ text: r.message + (r.notice ? '. ' + r.notice : ''), action: 'Undo', multiline: !!r.notice, duration: r.notice ? 12000 : undefined, onAction: function () { undoAdd(r.token); } });
        AP.emit('inbox-changed');
        refresh({ after: at });
      });
    }).then(function () { S.busy = false; S4.commands.refresh(); });
  }
  function undoAdd(token) {
    AP.api.inbox_undo_add(token).then(function (r) {
      if (AP.isError(r)) { say(r.error.message); return; }
      say(r.message + (r.notice ? '. ' + r.notice : '')); AP.emit('inbox-changed'); refresh({ open: r.file_id });
    });
  }
  function notInvoice(reason) {
    var f = currentFile(); if (!f || S.busy) return;
    S.busy = true;
    AP.api.inbox_not_invoice(f.id, reason).then(function (r) {
      S.busy = false;
      if (AP.isError(r)) { say(r.error.message); return; }
      var at = index(); clearDraft(f.id);
      var text = r.message + (r.notice ? '. ' + r.notice : '');
      if (r.undo_available === false) { S4.snackbar({ text: text, multiline: true, duration: 12000 }); refresh({ after: at }); return; }   /* moved, but there is nothing to undo with */
      S4.snackbar({ text: text, multiline: !!r.notice, action: 'Undo', onAction: function () {
        AP.api.inbox_undo_not_invoice(r.token).then(function (u) {
          if (AP.isError(u)) { say(u.error.message); return; }
          say(u.message); refresh({ open: u.file_id });
        }); } });
      refresh({ after: at });
    });
  }

  /* text selected in the viewer -> a field (cleaned by Python) */
  function useSelection(kind) {
    var text = S.selText; if (!text || !active() || !currentFile()) return;
    AP.api.inbox_parse(kind, text).then(function (r) {
      if (AP.isError(r)) { say(r.error.message); return; }
      var key = { date: 'invoice_date', amount: 'amount', invoice_no: 'invoice_number' }[kind];
      if (kind === 'po') {
        var tag = $('[data-in-field="po_numbers"]'), now = S4.tagInput.values(tag);
        if (now.indexOf(r.value) < 0) setTags(tag, now.concat([r.value]));
        accept('po_numbers'); S.touched.po_numbers = true;
        var radio = $('[data-f="coding"][value="po"]'); if (radio && !radio.checked) { radio.checked = true; radio.dispatchEvent(new Event('change', { bubbles: true })); }
      } else { setVal(key, r.value); accept(key); S.touched[key] = true; }
      S.selText = ''; S.dirty = true; saveDraft(); scheduleCheck(); S4.commands.refresh();
      say('Used “' + text + '” as ' + { invoice_no: 'Invoice No.', date: 'Invoice Date', amount: 'Amount', po: 'PO' }[kind]);
    });
  }
  function trackSelection() {
    var sel = window.getSelection && window.getSelection();
    if (!sel || sel.isCollapsed || !viewer) return;
    var n = sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement);
    if (n && viewer.el.contains(n) && n.closest('.ap-viewer-text')) {
      var t = sel.toString().replace(/\s+/g, ' ').trim().slice(0, 200);
      if (t) { S.selText = t; S4.commands.refresh(); }
    }
  }

  /* ---------- the view ---------- */
  function html() {
    return '' +
    '<div class="ap-in-bar">' +
      '<span class="ap-in-count s4-title-medium" role="status" aria-live="polite" data-in-count>Looking…</span>' +
      '<span class="ap-in-which" data-in-which></span>' +
      '<span class="ap-in-grow"></span>' +
      '<button class="s4-button" data-variant="text" type="button" data-in-prev data-cmd="go.previous"><span class="s4-icon" data-icon="back"></span>Previous</button>' +
      '<button class="s4-button" data-variant="text" type="button" data-in-next data-cmd="go.next">Next<span class="s4-icon" data-icon="forward"></span></button>' +
      '<button class="s4-button" data-variant="tonal" type="button" data-menu="in-notinv-menu" data-in-notinv>Not an Invoice<span class="s4-icon" data-icon="chevron-down"></span></button>' +
      '<div class="s4-menu" id="in-notinv-menu" data-align="end" aria-label="Not an Invoice">' + REASONS.map(function (r) {
        return '<button class="s4-menu-item" type="button" value="' + esc(r) + '">' + esc(r) + '</button>'; }).join('') + '</div>' +
    '</div>' +
    '<div data-in-look class="ap-in-look"></div>' +
    '<div class="s4-split ap-in-split" data-layout="supporting" data-resizable data-resize-key="intake" data-in-split hidden>' +
      '<section class="s4-split-pane ap-in-main" aria-label="Invoice PDF"><div data-in-viewer data-context-menu="viewer-selection"></div></section>' +
      '<aside class="s4-split-pane ap-in-side" data-sticky aria-label="Invoice form"><form class="s4-form ap-in-form" data-in-form novalidate autocomplete="off"></form></aside>' +
    '</div>' +
    '<div class="ap-in-empty" data-in-empty hidden>' +
      AP.views.empty({ icon: 'inbox', title: 'No Files Waiting',
        text: 'Put invoice PDFs in a company’s AP Inbox folder and they open here beside the form.',
        action: '<button class="s4-button" data-variant="tonal" type="button" data-cmd="help.samplePdf"><span class="s4-icon" data-icon="document"></span>Show Sample PDF</button>' }) +
    '</div>';
  }

  function wire(sec) {
    section = sec; root = sec;
    sec.classList.add('ap-fill'); sec.dataset.width = 'full';       /* the PDF and the form fill the room; each pane scrolls on its own */
    viewer = AP.viewer.mount($('[data-in-viewer]'));
    viewer.openExternal = function () {
      if (!S.current) return;
      AP.api.inbox_open(S.current).then(function (r) { if (AP.isError(r)) say(r.error.message); });
    };
    sec.querySelector('#in-notinv-menu').addEventListener('s4-select', function (e) { notInvoice(e.detail.value); });
    var tree = document.getElementById('inbox-files');
    tree.addEventListener('s4-change', function (e) {
      var it = e.detail && e.detail.item, id = it && (it.dataset.fileId || it.getAttribute('data-id'));
      if (id && id !== S.current) { if (!active()) S4.app.go(document.querySelector('.s4-app'), 'inbox'); openFile(id); }
    });
    tree.addEventListener('s4-select', function (e) {
      var it = e.detail && e.detail.item, id = it && (it.dataset.fileId || it.getAttribute('data-id'));
      if (!active()) S4.app.go(document.querySelector('.s4-app'), 'inbox');
      if (id) openFile(id);
    });
    document.addEventListener('selectionchange', trackSelection);
    document.addEventListener('contextmenu', function (e) { if (viewer.el.contains(e.target)) trackSelection(); }, true);
    /* the right-click menu of the viewer's selection: made from the same commands as the Invoice menu and the palette */
    setTimeout(function () { S4.commands.menu('viewer-selection', ['use.invoiceNo', 'use.invoiceDate', 'use.amount', 'use.po']); }, 0);

    registerCommands();
    new MutationObserver(function () { if (active()) opened(); else stopPolling(); }).observe(sec, { attributes: true, attributeFilter: ['hidden'] });
    AP.on('backend', function () { if (active()) opened(); });
    if (active()) opened();
  }
  function opened() { startPolling(); refresh(); }

  AP.inbox = { files: function () { return S.files; }, current: currentFile, refresh: refresh };
  AP.views.register('inbox', { html: html, wire: wire });

  /* ---------- commands (AP.commandsFor: they replace the stubs in commands.js) ---------- */
  var ok = function () { return active() && !!currentFile(); };
  var use = function (id, label, kind) { return { id: id, label: label, group: 'Use Selection as', palette: true, paletteLabel: 'Use Selection as ' + label, icon: 'sparkle', enabled: function () { return ok() && !!S.selText; }, run: function () { useSelection(kind); } }; };
  var not = function (id, label, reason) { return { id: id, label: label, group: 'Not an Invoice', palette: false, enabled: function () { return ok() && !S.busy; }, run: function () { notInvoice(reason); } }; };
  /* registered at load once AP.commandsFor is there (views.js); until then, from wire() */
  var registered = false;
  function registerCommands() { if (registered || !AP.commandsFor) return; registered = true; AP.commandsFor('inbox', [
    { id: 'invoice.add', label: 'Add Invoice', group: 'Invoice', icon: 'check', shortcut: 'mod+enter', enabled: function () { return ok() && !S.busy; }, run: function () { add(); } },
    { id: 'go.next', label: 'Next', group: 'Go', icon: 'forward', shortcut: 'mod+j', enabled: function () { return active() && index() >= 0 && index() < S.files.length - 1; }, run: function () { go(1); } },
    { id: 'go.previous', label: 'Previous', group: 'Go', icon: 'back', shortcut: 'mod+shift+j', enabled: function () { return active() && index() > 0; }, run: function () { go(-1); } },
    use('use.invoiceNo', 'Invoice No.', 'invoice_no'), use('use.invoiceDate', 'Invoice Date', 'date'), use('use.amount', 'Amount', 'amount'), use('use.po', 'PO', 'po'),
    not('notInvoice.statement', 'Statement', 'Statement'), not('notInvoice.remittance', 'Remittance', 'Remittance'), not('notInvoice.reminder', 'Reminder', 'Reminder'),
    not('notInvoice.notAp', 'Not AP', 'Not AP'), not('notInvoice.duplicate', 'Duplicate Of…', 'Duplicate')
  ]); }
  registerCommands();
})();
