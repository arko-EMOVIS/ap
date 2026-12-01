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

  var S = { offered: null, folderPath: '', imported: {}, pending: null, importing: false, email: null, att: -1, attData: {}, files: [], labels: {}, today: '', companies: [], current: null, busy: false, loaded: false, error: null,
            needsLook: [], quiet: false, suggested: {}, touched: {}, dirty: false, vendors: {}, selText: '', token: 0, sig: '', loadedPdf: null };
  var root = null, section = null, viewer = null, pollTimer = null, checkTimer = null, checkToken = 0, idTimer = null, idToken = 0;
  var COMPANY_KEY = 'ap-inbox-company';   /* a demo folder has no company: the one picked last time is suggested */
  var IMPORT_TYPES = ['.pdf', '.msg', '.eml'], IMPORT_MAX = 25 * 1024 * 1024;
  var $ = function (sel) { return root && root.querySelector(sel); };
  var $$ = function (sel) { return root ? Array.prototype.slice.call(root.querySelectorAll(sel)) : []; };

  /* ---------- small helpers ---------- */
  function bytes(b64) { var s = atob(b64), a = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; }
  function active() { return !!section && !section.hidden; }
  function isEmail(f) { return !!f && f.kind === 'email'; }
  function dkey(f) { return f ? (isEmail(f) ? f.id + '#' + S.att : f.id) : ''; }
  function where(f) { return f.company ? ' · ' + f.company : ''; }
  function currentFile() { return S.files.filter(function (f) { return f.id === S.current; })[0] || null; }
  function index() { for (var i = 0; i < S.files.length; i++) if (S.files[i].id === S.current) return i; return -1; }
  function dateText(iso) { return AP.invoices ? AP.invoices.dateText(iso) : (iso || ''); }
  function say(text) { S4.snackbar({ text: text }); }
  /* the record changed (Add Invoice, Undo, Not an Invoice, an email done, a Match pick): other screens reload on this */
  /* another screen changed the record (exports loaded, a match made there): an open Match Now panel is drawn again from it */
  function refreshMatch() {
    var el = $('[data-in-match]'), host = el && el.querySelector('[data-mp-host]');
    if (!host || !S.offered || !AP.matchPanel) return;
    var wasOpen = !host.hidden, again = AP.matchPanel.offer(el, S.offered.id, S.offered.label);
    if (wasOpen && again) again.open();
  }
  function recordChanged() { AP.emit('inbox-changed'); AP.emit('record-changed', { source: 'inbox' }); }
  function hasDraft(id) { try { return !!localStorage.getItem(DRAFT + id); } catch (e) { return false; } }
  function readDraft(id) { try { var t = localStorage.getItem(DRAFT + id); return t ? JSON.parse(t) : null; } catch (e) { return null; } }
  function writeDraft(id, v) { try { localStorage.setItem(DRAFT + id, JSON.stringify(v)); } catch (e) {} }
  function clearDraft(id) { try { localStorage.removeItem(DRAFT + id); } catch (e) {} }
  function prefixFor(cur) { return PREFIX[cur] != null ? PREFIX[cur] : (cur || '$'); }
  function defaultCurrency(company) { return company === '1320' ? 'CAD' : 'USD'; }
  function inboxWhere() { return AP.mode === 'folder' ? 'the demo folder’s Inbox' : 'a company’s AP Inbox folder'; }
  function companyKey() { return S.folderPath ? COMPANY_KEY + ':' + S.folderPath : ''; }   /* one memory per demo folder */
  function rememberedCompany() { try { var k = companyKey(); return k ? localStorage.getItem(k) || '' : ''; } catch (e) { return ''; } }
  function rememberCompany(c) { try { var k = companyKey(); if (c && k) localStorage.setItem(k, c); } catch (e) {} }
  /* the company a new form starts on: the file's own; the one company that has files; in a demo folder the last one
     picked (a suggestion); otherwise none, and the person picks */
  function companyStart(file) {
    if (file && file.company) return { value: file.company };
    var seen = {}; S.files.forEach(function (f) { if (f.company) seen[f.company] = 1; });
    var one = Object.keys(seen);
    if (one.length === 1) return { value: one[0] };
    var last = AP.mode === 'folder' ? rememberedCompany() : '';
    if (last && S.companies.indexOf(last) >= 0) return { value: last, suggested: true };
    return { value: '' };
  }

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
    var companyOpts = (v.company ? [] : [['', 'Pick a Company']]).concat(S.companies.map(function (c) { return [c, S.labels[c] ? c + ' · ' + String(S.labels[c]).replace(/^\d+\s*[-·]?\s*/, '') : c]; }));
    var sug = (v._poSuggestions || []).map(function (p) { return '<option value="' + esc(p.value) + '" data-supporting="Printed on the PDF">' + esc(p.value) + '</option>'; }).join('');
    var lines = (v.gl_lines && v.gl_lines.length ? v.gl_lines : [{}]).map(glRow).join('');
    return '' +
      '<div data-in-banner></div>' +
      '<fieldset class="ap-in-group"><legend class="s4-title-small">Invoice</legend>' +
        '<div class="s4-form-row">' +
          field('date_received', 'Date Received', input('date_received', v.date_received, 'type="date"'), { suggest: false }) +
          field('company', 'Company', select('company', v.company, companyOpts)) +
        '</div>' +
        field('vendor_name', 'Vendor', '<input id="in-vendor_name" data-f="vendor_name" value="' + esc(v.vendor_name || '') + '" autocomplete="off"><template></template>',
          { cls: 's4-combobox', attrs: 'data-free data-min-chars="0"', help: 'Pick a vendor, or type a new one.' }) +
        field('vendor_id', 'Vendor ID', input('vendor_id', v.vendor_id, 'inputmode="numeric"'), { help: 'The vendor’s SAP number. Leave it empty if there is none yet.' }) +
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
    var start = companyStart(file), company = start.value;
    return { _companySuggested: !!start.suggested || !!(file && S.imported[file.id] && company), date_received: S.today, company: company, vendor_id: '', vendor_name: '', invoice_number: '', invoice_date: '', currency: defaultCurrency(company),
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
    if (!banner) return res;   /* the form was replaced while the check ran */
    var rows = list.map(function (w) { return '<li>' + esc(w.text) + '</li>'; });
    if (res.vendor_not_set_up) rows.push('<li>This vendor has no SAP vendor ID, so the invoice will be flagged Vendor Not Set Up.</li>');
    if (S.error) banner.innerHTML = '<div class="s4-banner" role="alert" data-tone="error"><span class="s4-icon" data-icon="error"></span><div class="s4-banner-text"><b>Not Added</b><br>' + esc(S.error) + '</div></div>';
    else banner.innerHTML = rows.length
      ? '<div class="s4-banner" role="status" data-tone="' + (list.length ? 'warning' : 'info') + '"><span class="s4-icon" data-icon="warning"></span><div class="s4-banner-text"><b>' + (list.length ? 'Check Before Adding' : 'Good to Know') + '</b><ul class="ap-in-warnings">' + rows.join('') + '</ul><span class="ap-in-warn-note">You can still add it. The warning is kept on the invoice as a flag.</span></div></div>'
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
  function scheduleCheck() { clearTimeout(checkTimer); checkTimer = setTimeout(function () { checkTimer = null; if ($('[data-in-banner]')) runCheck(false); }, 350); }
  /* the form is being replaced or emptied: nothing planned for the old one may run on the new */
  function dropPending() { clearTimeout(checkTimer); checkTimer = null; clearTimeout(idTimer); idTimer = null; checkToken++; idToken++; }

  /* the SAP vendor number is suggested from the vendor's name using the vendors AP knows (SAP vendor records, earlier
     invoices); a number the person typed is never replaced */
  function putVendorId(id, source) {
    var el = $('[data-f="vendor_id"]'); if (!el) return;
    if (id) { setVal('vendor_id', id); mark('vendor_id', source); }
    else if (el.value && S.suggested.vendor_id) { setVal('vendor_id', ''); accept('vendor_id'); }
    else if (el.value && !S.touched.vendor_id) setVal('vendor_id', '');
    runCheck(false);
  }
  function suggestVendorId(name) {
    clearTimeout(idTimer); var mine = ++idToken, text = String(name || '').trim();
    if (S.touched.vendor_id) return;
    if (!text) { putVendorId('', ''); return; }
    idTimer = setTimeout(function () {
      idTimer = null;
      AP.api.inbox_lookup_vendors(text).then(function (r) {
        if (mine !== idToken || S.touched.vendor_id || AP.isError(r) || !$('[data-f="vendor_id"]')) return;
        var hit = r.vendors.filter(function (v) { return v.id && v.name.trim().toLowerCase() === text.toLowerCase(); })[0];
        putVendorId(hit ? hit.id : '', hit ? (hit.source === 'sapdata' ? 'From the SAP vendor records' : 'From an earlier invoice from this vendor') : '');
      });
    }, 250);
  }

  function changed(e) {
    if (S.quiet) return;
    var el = e && e.target && e.target.closest ? e.target.closest('[data-in-field]') : null;
    if (el) { S.touched[el.dataset.inField] = true; accept(el.dataset.inField); }
    S.dirty = true; S.error = null; saveDraft(); scheduleCheck();
  }
  function saveDraft() {
    var f = currentFile(); if (!f || !S.dirty) return;
    var v = collect(); v._suggested = Object.assign({}, S.suggested);   /* key: where the suggestion came from */
    writeDraft(dkey(f), v); renderTree();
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
      var t = vend.querySelector('[data-f="vendor_name"]'); if (v) t.value = v.name;
      if (v && v.id && !S.touched.vendor_id) putVendorId(v.id, v.source === 'sapdata' ? 'From the SAP vendor records' : 'From an earlier invoice from this vendor');
      else suggestVendorId(t ? t.value : '');
    });
    vend.addEventListener('input', function (e) {
      if (e.target.dataset.f !== 'vendor_name') return;
      suggestVendorId(e.target.value);   /* a typed name has no ID until a known vendor of that name is found */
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
      if (AP.mode === 'folder' && !S.quiet) rememberCompany(company.value);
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
    var host = $('[data-in-form]'); dropPending(); S.suggested = {}; S.touched = {}; S.dirty = false; S.error = null;
    values._poSuggestions = poSuggestions || [];
    host.innerHTML = formHtml(values);
    wireForm();
    if (values._companySuggested && values.company) mark('company', 'The company picked last time in this demo folder');
  }

  function loadPdf(file) {
    if (!viewer || !file) return;
    var id = file.id;
    viewer.docId = id; viewer.local = false; viewer.name = file.name;
    S.loadedPdf = id;
    viewer.show(AP.api.inbox_pdf(id).then(function (r) { return AP.isError(r) ? r : { name: r.name, data: bytes(r.data_base64) }; }));
  }

  function showPane(which) {   /* the left pane shows one thing: 'pdf' (the viewer), 'email', 'sheet', 'image' or 'other' */
    ['pdf', 'email', 'sheet', 'image', 'other'].forEach(function (k) {
      var el = k === 'pdf' ? $('[data-in-viewer]') : $('[data-in-pane="' + k + '"]');
      if (el) el.hidden = k !== which;
    });
    var tabs = $('[data-in-tabs]'); if (tabs) tabs.hidden = !isEmail(currentFile());
  }

  function openFile(id, quiet) {
    var file = S.files.filter(function (f) { return f.id === id; })[0];
    if (!file) { return; }
    var mine = ++S.token;
    if (S.current && S.current !== id && S.dirty) saveDraft();
    S.current = id; S.selText = ''; S.email = null; S.att = -1;
    $('[data-in-split]').hidden = false; $('[data-in-empty]').hidden = true;
    if (isEmail(file)) { openEmail(file, mine); return; }
    showPane('pdf'); $('[data-in-atts]').innerHTML = ''; $('[data-in-tabs]').innerHTML = '';
    loadPdf(file);
    openForm(file, mine);
  }
  /* a restored draft: what was still a suggestion is marked again; everything else that holds something counts as
     typed (a lookup never replaces it) */
  function restoreMarks(draft) {
    var sug = draft._suggested || {};
    if (Array.isArray(sug)) { var o = {}; sug.forEach(function (k) { o[k] = 'Suggested earlier'; }); sug = o; }
    Object.keys(draft).forEach(function (k) {
      if (k.charAt(0) === '_' || sug[k] || k === 'gl_lines' || k === 'suggested') return;
      var v = draft[k];
      if ((typeof v === 'string' && v.trim() !== '') || (Array.isArray(v) && v.length)) S.touched[k] = true;
    });
    Object.keys(sug).forEach(function (k) { mark(k, sug[k] || 'Suggested earlier'); });
  }
  function openForm(file, mine) {
    var key = dkey(file), draft = readDraft(key), values = blank(file);
    if (draft) { for (var k in draft) if (k.charAt(0) !== '_') values[k] = draft[k]; values._companySuggested = false; }
    renderForm(values);
    if (draft) restoreMarks(draft);
    S.dirty = !!draft;
    chrome(); renderTree();
    runCheck(false);
    if (draft) return;
    var call = isEmail(file) ? AP.api.inbox_attachment_suggest(file.id, S.att) : AP.api.inbox_suggest(file.id);
    call.then(function (s) {
      if (mine !== S.token || AP.isError(s)) return;
      applySuggestions(s);
    });
  }

  /* ---------- an email: shown like the email, each attachment viewable and flagged ---------- */
  var SIZE_UNITS = ['bytes', 'KB', 'MB'];
  function sizeText(n) { var i = 0; while (n >= 1024 && i < 2) { n /= 1024; i++; } return (i ? n.toFixed(1) : n) + ' ' + SIZE_UNITS[i]; }
  function sentText(iso) { if (!iso) return ''; try { return new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }); } catch (e) { return iso; } }
  var FLAGS = [['invoice', 'Invoice'], ['statement', 'Statement'], ['other', 'Other']];
  function openEmail(file, mine) {
    showPane('email');
    $('[data-in-pane="email"]').innerHTML = '<p class="ap-em-note" role="status">Opening the email…</p>';
    dropPending(); $('[data-in-form]').innerHTML = ''; $('[data-in-atts]').innerHTML = ''; $('[data-in-tabs]').innerHTML = '';
    chrome(); renderTree();
    AP.api.inbox_email(file.id).then(function (r) {
      if (mine !== S.token) return;
      if (AP.isError(r)) { $('[data-in-pane="email"]').innerHTML = '<p class="ap-em-note" role="alert">' + esc(r.error.message) + '</p>'; return; }
      S.email = r; S.attData = {};
      renderEmail(); renderAtts(); renderTabs(); selectAtt(-1);
    });
  }
  function renderEmail() {
    var e = S.email, host = $('[data-in-pane="email"]');
    var rows = [['From', e.from], ['To', (e.to || []).join('; ')], ['Cc', (e.cc || []).join('; ')], ['Date', sentText(e.sent)]].filter(function (r) { return r[1]; });
    var pics = e.body.removed_images;
    host.innerHTML =
      '<article class="ap-em" aria-label="Email">' +
        '<header class="ap-em-head"><h2 class="s4-title-medium ap-em-subject">' + esc(e.subject) + '</h2>' +
          '<dl class="ap-em-meta">' + rows.map(function (r) { return '<dt>' + r[0] + '</dt><dd>' + esc(r[1]) + '</dd>'; }).join('') + '</dl></header>' +
        (pics || e.body.removed_links ? '<p class="ap-em-note">For safety AP does not load pictures from the internet or follow links in emails' +
          (pics ? ' (' + pics + ' picture' + (pics > 1 ? 's' : '') + ' not shown)' : '') + '. Hover a link to see where it goes.</p>' : '') +
        '<iframe class="ap-em-body" sandbox title="Email body" data-in-frame></iframe>' +
      '</article>';
    host.querySelector('[data-in-frame]').srcdoc = e.body.doc;
  }
  function renderTabs() {
    var e = S.email, tabs = $('[data-in-tabs]');
    tabs.innerHTML = '<div class="s4-button-group" data-connected data-select="single" data-fit="content" aria-label="Show">' +
      '<button class="s4-button" type="button" data-in-tab="-1" aria-pressed="' + (S.att === -1) + '">Email</button>' +
      e.attachments.map(function (a) { return '<button class="s4-button" type="button" data-in-tab="' + a.index + '" aria-pressed="' + (S.att === a.index) + '">' + esc(a.name) + '</button>'; }).join('') + '</div>';
    S4.init(tabs);
  }
  function renderAtts() {
    var e = S.email, host = $('[data-in-atts]'); if (!e) { host.innerHTML = ''; return; }
    var rows = e.attachments.map(function (a) {
      var seg = '<div class="s4-button-group" data-connected data-fit="content" aria-label="' + esc(a.name) + ' is">' + FLAGS.map(function (f) {
        var off = a.added || (f[0] === 'invoice' && a.kind !== 'pdf');
        return '<button class="s4-button" type="button" data-in-flag="' + a.index + '" value="' + f[0] + '" aria-pressed="' + (a.flag === f[0]) + '"' + (off ? ' disabled' : '') + '>' + f[1] + '</button>'; }).join('') + '</div>';
      var state = a.added ? '<span class="s4-status" data-tone="success">Added</span> ' + esc(a.added.label || '') + ' <button class="s4-button" data-variant="text" type="button" data-in-att-undo="' + esc(a.added.token || '') + '">Undo</button>'
        : a.flag === 'invoice' ? '<span class="s4-status" data-tone="tertiary">To Add</span>'
        : a.flag ? '<span class="s4-status" data-tone="neutral">Handled</span>' : '<span class="s4-status" data-tone="tertiary">To Do</span>';
      return '<li class="ap-em-att" data-in-att-row="' + a.index + '"><div class="ap-em-att-name"><button class="s4-button" data-variant="text" type="button" data-in-tab="' + a.index + '"><span class="s4-icon" data-icon="document"></span>' + esc(a.name) + '</button>' +
        '<span class="ap-em-att-meta">' + esc(sizeText(a.size)) + '</span></div><div class="ap-em-att-flag">' + seg + '</div><div class="ap-em-att-state">' + state + '</div></li>';
    }).join('');
    host.innerHTML = '<section class="ap-in-group ap-em-atts" aria-label="Attachments"><h3 class="s4-title-small">Attachments</h3>' +
      (e.attachments.length ? '<ul class="ap-em-att-list">' + rows + '</ul><p class="ap-em-note">' + e.handled + ' of ' + e.total + ' handled. Statement and Other only mark the attachment: no file is written. When all are handled the email moves to Done.</p>'
        : '<p class="ap-em-note">This email has no attachment.</p>') +
      (e.attachments.length === 0 || e.complete ? '<div><button class="s4-button" data-variant="tonal" type="button" data-in-done><span class="s4-icon" data-icon="check"></span>Mark Email Done</button></div>' : '') + '</section>';
    S4.init(host);
  }
  function selectAtt(i) {
    var e = S.email, f = currentFile(); if (!e || !f) return;
    if (S.dirty) saveDraft();
    var mine = ++S.token; S.att = i; S.selText = '';
    $$('[data-in-tabs] [data-in-tab]').forEach(function (b) { b.setAttribute('aria-pressed', String(Number(b.dataset.inTab) === i)); });
    $$('[data-in-att-row]').forEach(function (r) { r.classList.toggle('ap-em-att-open', Number(r.dataset.inAttRow) === i); });
    var a = i >= 0 ? e.attachments[i] : null;
    if (!a) { showPane('email'); chrome(); formFor(null, mine); return; }
    var got = S.attData[i] ? Promise.resolve(S.attData[i]) : AP.api.inbox_attachment(f.id, i).then(function (r) { if (!AP.isError(r)) S.attData[i] = r; return r; });
    if (a.kind === 'pdf') {
      showPane('pdf'); viewer.docId = f.id + '#' + i; viewer.local = false; viewer.name = a.name; S.loadedPdf = null;
      viewer.show(got.then(function (r) { return AP.isError(r) ? r : { name: r.name, data: bytes(r.data_base64) }; }));
    } else got.then(function (r) { if (mine === S.token) showAttachment(a, r); });
    chrome(); formFor(a, mine);
  }
  function showAttachment(a, r) {
    if (AP.isError(r)) { showPane('other'); $('[data-in-pane="other"]').innerHTML = '<p class="ap-em-note" role="alert">' + esc(r.error.message) + '</p>'; return; }
    if (r.kind === 'sheet') {
      showPane('sheet');
      var rows = r.rows || [];
      $('[data-in-pane="sheet"]').innerHTML = '<div class="ap-em-sheet-head"><b>' + esc(r.name) + '</b> · Sheet ' + esc(r.sheet || '') + ' · Values Only' + (r.truncated ? ' · First ' + rows.length + ' Rows' : '') + '</div>' +
        '<div class="ap-em-sheet-scroll"><table class="s4-table ap-em-sheet" aria-label="' + esc(r.name) + '"><tbody>' + rows.map(function (row, n) {
          return '<tr><th scope="row" class="ap-em-rowno">' + (n + 1) + '</th>' + row.map(function (c) { return '<td>' + esc(c) + '</td>'; }).join('') + '</tr>'; }).join('') + '</tbody></table></div>';
    } else if (r.kind === 'image') {
      showPane('image');
      $('[data-in-pane="image"]').innerHTML = '<img class="ap-em-image" alt="' + esc(r.name) + '" src="data:' + esc(r.mime) + ';base64,' + r.data_base64 + '">';
    } else {
      showPane('other');
      $('[data-in-pane="other"]').innerHTML = '<div class="ap-em-other"><span class="s4-icon" data-icon="document"></span><b>' + esc(r.name) + '</b><span class="ap-em-note">' + esc(sizeText(r.size || 0)) + '</span>' +
        '<p class="ap-em-note">' + esc(r.note || 'AP cannot show this kind of file here.') + '</p>' +
        '<button class="s4-button" data-variant="tonal" type="button" data-in-open-att="' + a.index + '"><span class="s4-icon" data-icon="export"></span>Open in Default App</button></div>';
      S4.init($('[data-in-pane="other"]'));
    }
  }
  /* the form shows beside a PDF flagged Invoice that is not added yet; otherwise a sentence says what to do */
  function formFor(a, mine) {
    var host = $('[data-in-form]'), f = currentFile();
    dropPending(); S.dirty = false;
    if (a && a.kind === 'pdf' && a.flag === 'invoice' && !a.added) { openForm(f, mine); return; }
    S.suggested = {}; S.touched = {};
    host.innerHTML = '<p class="ap-em-note">' + (!a ? 'Open an attachment, then flag it Invoice, Statement or Other.' :
      a.added ? 'This invoice is added. Use Undo in the list above to take it back.' :
      a.kind === 'pdf' ? 'Flag this PDF as an Invoice to fill in the form.' : 'Flag this attachment Statement or Other. Only a PDF can be an invoice.') + '</p>';
    chrome();
  }
  function flagAtt(i, flag) {
    var f = currentFile(); if (!f || S.busy || !S.email) return;
    S.busy = true;
    AP.api.inbox_email_flag(f.id, i, flag).then(function (r) {
      S.busy = false;
      if (AP.isError(r)) { say(r.error.message); return; }
      var e = S.email; e.attachments[i].flag = flag;
      e.handled = e.attachments.filter(function (a) { return a.flag && (a.flag !== 'invoice' || a.added); }).length;
      e.complete = e.handled === e.total;
      if (r.done) { emailDone(r.done); return; }
      renderAtts(); selectAtt(flag === 'invoice' ? i : S.att); AP.emit('inbox-changed'); refresh();
    });
  }
  function emailDone(done) {
    var at = index(); recordChanged();
    var text = done.message + (done.notice ? '. ' + done.notice : '');
    if (!done.token || done.undo_available === false) S4.snackbar({ text: text, multiline: true, duration: 12000 });
    else S4.snackbar({ text: text, multiline: !!done.notice, action: 'Undo', onAction: function () {
      AP.api.inbox_email_undo_done(done.token).then(function (u) { if (AP.isError(u)) { say(u.error.message); return; } say(u.message); recordChanged(); refresh({ open: u.id }); }); } });
    refresh({ after: at });
  }
  function markDone() {
    var f = currentFile(); if (!f || S.busy) return;
    S.busy = true;
    AP.api.inbox_email_done(f.id).then(function (r) { S.busy = false; if (AP.isError(r)) { say(r.error.message); return; } emailDone(r); });
  }
  function reloadEmail(keep) {
    var f = currentFile(); if (!f || !isEmail(f)) return;
    AP.api.inbox_email(f.id).then(function (e) { if (!AP.isError(e)) { S.email = e; renderAtts(); selectAtt(keep); } });
  }
  function undoEmailAdd(token) {
    AP.api.inbox_email_undo_add(token).then(function (r) {
      if (AP.isError(r)) { say(r.error.message); return; }
      var mm = $('[data-in-match]'); if (mm) mm.innerHTML = ''; S.offered = null;   /* the Match Now step was for that invoice, as in undoAdd */
      say(r.message + (r.notice ? '. ' + r.notice : '')); recordChanged();
      reloadEmail(S.att); refresh();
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
      setVal('vendor_name', s.vendor.name);
      if (box) S.touched.vendor_name = false;
      mark('vendor_name', s.vendor.source || 'Found in the PDF text and the vendor list'); S.dirty = false;
      if (s.vendor.id && !S.touched.vendor_id && !(v.vendor_id || '').trim()) { setVal('vendor_id', s.vendor.id); mark('vendor_id', s.vendor.source || 'Found in the PDF text and the vendor list'); S.dirty = false; }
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
  function treeNode(f) {
    return { id: f.id, label: isEmail(f) ? (f.subject || f.name) : f.name.replace(/\.pdf$/i, ''), icon: isEmail(f) ? 'mail' : 'document',
      count: isEmail(f) ? (f.todo ? f.todo + ' To Do' : (f.attachments ? 'Handled' : '')) : (hasDraft(f.id) ? 'Draft' : ''), selected: f.id === S.current };
  }
  function itemTip(it, f) {
    it.dataset.fileId = f.id; it.title = f.name + where(f) + ' · ' + (isEmail(f) ? 'received ' : 'added ') + dateText(f.added);   /* the date added is in the tooltip: a date beside the name squeezed it */
  }
  /* the same files as already drawn: only the selection, the labels and the counts change, in place. The list is never
     redrawn inside the click that chose an item (that threw away the node Orion was still using, and the focus with it) */
  function updateTree(tree, items) {
    items.forEach(function (it, i) {
      var f = S.files[i], n = treeNode(f), row = it.querySelector(':scope > .s4-tree-row');
      it.setAttribute('aria-selected', String(n.selected));
      var label = row && row.querySelector('.s4-tree-label'); if (label && label.textContent !== n.label) label.textContent = n.label;
      var trailing = row && row.querySelector(':scope > .s4-tree-trailing'), count = trailing && trailing.querySelector('.s4-tree-count');
      if (n.count) {
        if (count) { if (count.textContent !== n.count) count.textContent = n.count; }
        else if (row) { if (trailing) trailing.remove(); row.insertAdjacentHTML('beforeend', '<span class="s4-tree-trailing"><span class="s4-tree-count">' + esc(n.count) + '</span></span>'); }
      } else if (trailing) trailing.remove();
      itemTip(it, f);
    });
  }
  function renderTree() {
    var tree = document.getElementById('inbox-files'), empty = document.getElementById('inbox-files-empty');
    if (!tree) return;
    if (empty) { empty.hidden = !!S.files.length; empty.textContent = S.loaded ? 'No files waiting. PDFs and emails put in ' + inboxWhere() + ' show here.' : 'Looking for files…'; }
    var items = Array.prototype.slice.call(tree.querySelectorAll(':scope > .s4-tree-item'));
    var same = items.length === S.files.length && S.files.length > 0 && items.every(function (it, i) { return it.dataset.fileId === S.files[i].id; });
    if (same) { updateTree(tree, items); return; }
    var ring = document.activeElement && tree.contains(document.activeElement) && document.activeElement.closest('.s4-tree-item');
    var focusId = ring && ring.dataset.fileId;
    S4.tree.render(tree, S.files.map(treeNode));
    tree.querySelectorAll('.s4-tree-item').forEach(function (it, i) { if (S.files[i]) itemTip(it, S.files[i]); });
    if (focusId) { var again = tree.querySelector('.s4-tree-item[data-file-id="' + focusId + '"]'); if (again) again.focus({ preventScroll: true }); }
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
    $('[data-in-which]').textContent = f ? (isEmail(f) ? (f.subject || f.name) : f.name) + where(f) : '';
    $('[data-in-notinv]').disabled = !f || isEmail(f);
    S4.commands.refresh();
  }
  function showEmpty() {
    S.current = null; dropPending();
    $('[data-in-split]').hidden = true; $('[data-in-empty]').hidden = false;
    var e = $('[data-in-empty]').querySelector('.s4-empty-text');
    if (e) e.textContent = S.error || 'Put invoice PDFs or emails in ' + inboxWhere() + ', or drop them here, and they open beside the form.';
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
      if (!active() && !opts.open) { chrome(); renderTree(); return; }   /* the sidebar's list is kept even before this screen is opened; nothing is opened until it is */
      if (opts.open && S.files.some(function (f) { return f.id === opts.open; })) { openFile(opts.open); return; }
      if (opts.after != null && !cur) { openFile(S.files[Math.min(Math.max(opts.after, 0), S.files.length - 1)].id); return; }
      if (!cur) { openFile(S.files[Math.min(Math.max(before, 0), S.files.length - 1)].id); return; }
      if (cur && !isEmail(cur) && viewer && S.loadedPdf === cur.id && !cur.busy && viewer.doc == null && !viewer.area.hasAttribute('aria-busy') && was === cur.id) loadPdf(cur);  /* it finished syncing: try again */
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
    var f = currentFile(); if (!f || S.busy || !$('[data-in-add]')) return;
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
      var sent = isEmail(f) ? AP.api.inbox_email_add(f.id, S.att, values) : AP.api.inbox_add(f.id, values);
      return sent.then(function (r) {
        S.busy = false; if (status) status.textContent = '';
        if (AP.isError(r)) { S.error = r.error.message; showCheck(res, false); S4.commands.refresh(); return; }
        var at = index(); clearDraft(dkey(f)); S.dirty = false;
        S4.snackbar({ text: r.message + (r.notice ? '. ' + r.notice : ''), action: 'Undo', multiline: !!r.notice, duration: r.notice ? 12000 : undefined, onAction: function () { undoAdd(r.token); } });
        recordChanged();
        if (AP.matchPanel && r.invoice_id) { S.offered = { id: r.invoice_id, label: r.label }; AP.matchPanel.offer($('[data-in-match]'), r.invoice_id, r.label); }
        if (isEmail(f)) { afterEmailAdd(r, f); return; }
        refresh({ after: at });
      });
    }).then(function () { S.busy = false; S4.commands.refresh(); });
  }
  /* an attachment's invoice is added: the email stays open for its other attachments, unless that was the last one */
  function afterEmailAdd(r, f) {
    if (r.done) {
      var text = r.message + '. The email is done and moved to Done' + (r.notice ? '. ' + r.notice : '');
      S4.snackbar({ text: text, multiline: true, duration: 10000, action: r.done.token ? 'Undo Done' : undefined, onAction: function () {
        AP.api.inbox_email_undo_done(r.done.token).then(function (u) { if (AP.isError(u)) { say(u.error.message); return; } say(u.message); recordChanged(); refresh({ open: u.id }); }); } });
      refresh({ after: index() }); return;
    }
    S4.snackbar({ text: r.message + (r.notice ? '. ' + r.notice : ''), action: 'Undo', multiline: !!r.notice, duration: r.notice ? 12000 : undefined, onAction: function () { undoEmailAdd(r.token); } });
    reloadEmail(S.att); refresh();
  }
  function undoAdd(token) {
    AP.api.inbox_undo_add(token).then(function (r) {
      if (AP.isError(r)) { say(r.error.message); return; }
      var mm = $('[data-in-match]'); if (mm) mm.innerHTML = ''; S.offered = null;   /* the Match Now step was for that invoice */
      say(r.message + (r.notice ? '. ' + r.notice : '')); recordChanged(); refresh({ open: r.file_id });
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
      recordChanged();
      if (r.undo_available === false) { S4.snackbar({ text: text, multiline: true, duration: 12000 }); refresh({ after: at }); return; }   /* moved, but there is nothing to undo with */
      S4.snackbar({ text: text, multiline: !!r.notice, action: 'Undo', onAction: function () {
        AP.api.inbox_undo_not_invoice(r.token).then(function (u) {
          if (AP.isError(u)) { say(u.error.message); return; }
          say(u.message); recordChanged(); refresh({ open: u.file_id });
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

  /* ---------- files put in by hand: Add Files…, or a drop on this screen (Outlook emails dragged in arrive as Files too) ---------- */
  function extOf(name) { var m = /\.[^.\\/]*$/.exec(name || ''); return m ? m[0].toLowerCase() : ''; }
  function toBase64(file) {
    return new Promise(function (resolve, reject) {
      var r = new FileReader();
      r.onload = function () { var s = String(r.result), i = s.indexOf(','); resolve(i < 0 ? '' : s.slice(i + 1)); };
      r.onerror = function () { reject(r.error); };
      r.readAsDataURL(file);
    });
  }
  function importFiles(files) {
    files = Array.prototype.slice.call(files || []).filter(function (f) { return f && (f.name || f.size); });
    if (!files.length) return Promise.resolve();
    if (S.importing || S.pending) { say('Still adding the last files'); return Promise.resolve(); }
    if (AP.mode !== 'folder') { askCompany(files); return Promise.resolve(); }   /* several Inboxes: the person says which, never the open file's */
    return runImport(files, null);
  }
  function askCompany(files) {
    var host = $('[data-in-importpick]'); if (!host) return;
    S.pending = files;
    var opts = '<option value="">Pick a Company</option>' + S.companies.map(function (c) {
      return '<option value="' + esc(c) + '">' + esc(S.labels[c] ? c + ' · ' + String(S.labels[c]).replace(/^\d+\s*[-·]?\s*/, '') : c) + '</option>'; }).join('');
    host.innerHTML = '<section class="s4-pane ap-in-pick" aria-label="Which Inbox">' +
      '<span class="ap-in-pick-text"><b>' + files.length + (files.length === 1 ? ' file' : ' files') + '</b> to add. Which company’s Inbox are they for?</span>' +
      '<div class="s4-text-field" data-in-field="import_company"><select id="in-import_company" data-in-importco>' + opts + '</select><label for="in-import_company">Company</label></div>' +
      '<button class="s4-button" data-variant="tonal" type="button" data-in-importgo disabled>Add to This Inbox</button>' +
      '<button class="s4-button" data-variant="text" type="button" data-in-importcancel>Cancel</button></section>';
    S4.init(host);
    var sel = host.querySelector('select'), go = host.querySelector('[data-in-importgo]');
    sel.addEventListener('change', function () { go.disabled = !sel.value; });
    host.querySelector('[data-in-importcancel]').addEventListener('click', function () { S.pending = null; host.innerHTML = ''; });
    go.addEventListener('click', function () {
      if (!sel.value || !S.pending) return;
      var list = S.pending, company = sel.value; S.pending = null; host.innerHTML = '';
      runImport(list, company);
    });
    sel.focus();
  }
  function runImport(files, company) {
    S.importing = true;
    var added = [], skipped = [];
    var chain = files.reduce(function (p, f) {
      return p.then(function () {
        if (IMPORT_TYPES.indexOf(extOf(f.name)) < 0) { skipped.push(f.name + ': only PDF, MSG and EML files'); return; }
        if (f.size > IMPORT_MAX) { skipped.push(f.name + ': over 25 MB'); return; }
        if (!f.size) { skipped.push(f.name + ': empty'); return; }
        return toBase64(f).then(function (b64) { return AP.api.inbox_import(f.name, b64, company); }).then(function (r) {
          if (AP.isError(r)) skipped.push(f.name + ': ' + r.error.message); else added.push(r);
        }, function () { skipped.push(f.name + ': could not be read'); });
      });
    }, Promise.resolve());
    return chain.then(function () {
      S.importing = false;
      var text = added.length ? (added.length === 1 ? added[0].message : added.length + ' files added to the Inbox') : '';
      var notes = added.map(function (a) { return a.notice; }).filter(Boolean); if (notes.length) text += '. ' + notes[0];
      added.forEach(function (a) { S.imported[a.id] = true; });
      if (skipped.length) text += (text ? '. ' : '') + 'Not added: ' + skipped.join('; ');
      if (text) S4.snackbar({ text: text, multiline: true, duration: skipped.length || notes.length ? 12000 : undefined });
      if (!added.length) return;
      if (!active()) S4.app.go(document.querySelector('.s4-app'), 'inbox');
      return refresh({ open: added[0].id });   /* the list is read again and the first new file opens */
    });
  }
  function droppedFiles(dt) {
    var out = [];
    if (dt.items && dt.items.length) Array.prototype.forEach.call(dt.items, function (it) { if (it.kind === 'file') { var f = it.getAsFile(); if (f) out.push(f); } });
    return out.length ? out : Array.prototype.slice.call(dt.files || []);
  }
  function hasFiles(e) { var t = e.dataTransfer && e.dataTransfer.types; return !!t && Array.prototype.indexOf.call(t, 'Files') >= 0; }
  function wireImport(sec) {
    var overlay = sec.querySelector('[data-in-drop]'), input = sec.querySelector('[data-in-fileinput]'), depth = 0;
    function over(on) { sec.classList.toggle('ap-in-dropping', on); if (overlay) overlay.hidden = !on; }
    sec.addEventListener('click', function (e) { if (e.target.closest && e.target.closest('[data-in-addfiles]')) input.click(); });
    input.addEventListener('change', function () { var list = Array.prototype.slice.call(input.files || []); input.value = ''; importFiles(list); });
    /* capture phase: a drop on this screen is handled here and never reaches the PDF Preview's handler on the document */
    sec.addEventListener('dragenter', function (e) { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); depth++; over(true); }, true);
    sec.addEventListener('dragover', function (e) { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'; }, true);
    sec.addEventListener('dragleave', function (e) { if (!hasFiles(e)) return; e.stopPropagation(); depth = Math.max(0, depth - 1); if (!depth) over(false); }, true);
    sec.addEventListener('drop', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault(); e.stopPropagation(); depth = 0; over(false);
      importFiles(droppedFiles(e.dataTransfer));
    }, true);
  }

  /* ---------- the view ---------- */
  function html() {
    return '' +
    '<div class="ap-in-bar">' +
      '<span class="ap-in-count s4-title-medium" role="status" aria-live="polite" data-in-count>Looking…</span>' +
      '<span class="ap-in-which" data-in-which></span>' +
      '<span class="ap-in-grow"></span>' +
      '<button class="s4-button" data-variant="text" type="button" data-in-addfiles><span class="s4-icon" data-icon="add"></span>Add Files…</button>' +
      '<input type="file" multiple accept=".pdf,.msg,.eml" hidden data-in-fileinput aria-label="Add Files to the Inbox">' +
      '<button class="s4-button" data-variant="text" type="button" data-in-prev data-cmd="go.previous"><span class="s4-icon" data-icon="back"></span>Previous</button>' +
      '<button class="s4-button" data-variant="text" type="button" data-in-next data-cmd="go.next">Next<span class="s4-icon" data-icon="forward"></span></button>' +
      '<button class="s4-button" data-variant="tonal" type="button" data-menu="in-notinv-menu" data-in-notinv>Not an Invoice<span class="s4-icon" data-icon="chevron-down"></span></button>' +
      '<div class="s4-menu" id="in-notinv-menu" data-align="end" aria-label="Not an Invoice">' + REASONS.map(function (r) {
        return '<button class="s4-menu-item" type="button" value="' + esc(r) + '">' + esc(r) + '</button>'; }).join('') + '</div>' +
    '</div>' +
    '<div data-in-look class="ap-in-look"></div>' +
    '<div data-in-importpick></div>' +
    '<div data-in-match></div>' +   /* "Match Now" for the invoice just added (elements/match_panel.js) */
    '<div class="s4-split ap-in-split" data-layout="supporting" data-resizable data-resize-key="intake" data-in-split hidden>' +
      '<section class="s4-split-pane ap-in-main" aria-label="Invoice PDF or email"><div class="ap-em-tabs" data-in-tabs hidden></div>' +
        '<div data-in-viewer data-context-menu="viewer-selection"></div>' +
        '<div class="ap-em-pane" data-in-pane="email" hidden></div><div class="ap-em-pane" data-in-pane="sheet" hidden></div>' +
        '<div class="ap-em-pane" data-in-pane="image" hidden></div><div class="ap-em-pane" data-in-pane="other" hidden></div></section>' +
      '<aside class="s4-split-pane ap-in-side" data-sticky aria-label="Invoice form"><div data-in-atts></div><form class="s4-form ap-in-form" data-in-form novalidate autocomplete="off"></form></aside>' +
    '</div>' +
    '<div class="ap-in-empty" data-in-empty hidden>' +
      AP.views.empty({ icon: 'inbox', title: 'No Files Waiting',
        text: 'Put invoice PDFs or emails in a company’s AP Inbox folder, or drop them here, and they open beside the form.',
        action: '<span class="ap-in-empty-actions"><button class="s4-button" data-variant="tonal" type="button" data-in-addfiles><span class="s4-icon" data-icon="add"></span>Add Files…</button>' +
          '<button class="s4-button" data-variant="text" type="button" data-cmd="help.samplePdf"><span class="s4-icon" data-icon="document"></span>Show Sample PDF</button></span>' }) +
    '</div>' +
    '<div class="ap-in-drop" data-in-drop hidden role="status"><span class="s4-icon" data-icon="add"></span><span class="s4-title-medium">Drop Files to Add Them to the Inbox</span>' +
      '<span class="ap-em-note">PDF, MSG and EML files. They are copied in as new files; nothing is replaced.</span></div>';
  }

  function wire(sec) {
    section = sec; root = sec;
    sec.classList.add('ap-fill'); sec.dataset.width = 'full';       /* the PDF and the form fill the room; each pane scrolls on its own */
    viewer = AP.viewer.mount($('[data-in-viewer]'));
    viewer.openExternal = function () {
      if (!S.current) return;
      if (S.email) { if (S.att >= 0) AP.api.inbox_attachment_open(S.current, S.att).then(function (r) { if (AP.isError(r)) say(r.error.message); }); return; }
      AP.api.inbox_open(S.current).then(function (r) { if (AP.isError(r)) say(r.error.message); });
    };
    sec.addEventListener('click', function (e) {
      var t = e.target.closest ? e.target.closest('[data-in-tab], [data-in-flag], [data-in-att-undo], [data-in-done], [data-in-open-att]') : null; if (!t || !S.email) return;
      if (t.dataset.inTab != null) selectAtt(Number(t.dataset.inTab));
      else if (t.dataset.inFlag != null) flagAtt(Number(t.dataset.inFlag), t.value);
      else if (t.dataset.inAttUndo) undoEmailAdd(t.dataset.inAttUndo);
      else if (t.dataset.inDone != null) markDone();
      else if (t.dataset.inOpenAtt != null) AP.api.inbox_attachment_open(S.current, Number(t.dataset.inOpenAtt)).then(function (r) { if (AP.isError(r)) say(r.error.message); });
    });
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

    AP.ready.then(function () { return AP.api.app_info(); }).then(function (i) { S.folderPath = (i && i.folder && i.folder.path) || ''; });
    registerCommands();
    new MutationObserver(function () { if (active()) opened(); else stopPolling(); }).observe(sec, { attributes: true, attributeFilter: ['hidden'] });
    AP.on('backend', function () { if (active()) opened(); else refresh(); });   /* the sidebar's Inbox Files list does not wait for this screen to be opened */
    AP.on('lines-changed', function () { var host = $('[data-in-match] [data-mp-host]'); if (active() && host && !host.hidden) recordChanged(); });   /* a Match pick in Match Now */
    AP.on('record-changed', function (e) { if (e && e.source === 'inbox') return; if (active() && S.busy) return; refresh(); refreshMatch(); });
    if (active()) opened(); else refresh();
    wireImport(sec);
  }
  function opened() { startPolling(); refresh(); }

  AP.inbox = { files: function () { return S.files; }, current: currentFile, refresh: refresh };
  AP.views.register('inbox', { html: html, wire: wire });

  /* ---------- commands (AP.commandsFor: they replace the stubs in commands.js) ---------- */
  var ok = function () { return active() && !!currentFile(); };
  var use = function (id, label, kind) { return { id: id, label: label, group: 'Use Selection as', palette: true, paletteLabel: 'Use Selection as ' + label, icon: 'sparkle', enabled: function () { return ok() && !!S.selText; }, run: function () { useSelection(kind); } }; };
  var not = function (id, label, reason) { return { id: id, label: label, group: 'Not an Invoice', palette: false, enabled: function () { return ok() && !isEmail(currentFile()) && !S.busy; }, run: function () { notInvoice(reason); } }; };
  /* registered at load once AP.commandsFor is there (views.js); until then, from wire() */
  var registered = false;
  function registerCommands() { if (registered || !AP.commandsFor) return; registered = true; AP.commandsFor('inbox', [
    { id: 'invoice.add', label: 'Add Invoice', group: 'Invoice', icon: 'check', shortcut: 'mod+enter', enabled: function () { return ok() && !S.busy && !!$('[data-in-add]'); }, run: function () { add(); } },
    { id: 'go.next', label: 'Next', group: 'Go', icon: 'forward', shortcut: 'mod+j', enabled: function () { return active() && index() >= 0 && index() < S.files.length - 1; }, run: function () { go(1); } },
    { id: 'go.previous', label: 'Previous', group: 'Go', icon: 'back', shortcut: 'mod+shift+j', enabled: function () { return active() && index() > 0; }, run: function () { go(-1); } },
    use('use.invoiceNo', 'Invoice No.', 'invoice_no'), use('use.invoiceDate', 'Invoice Date', 'date'), use('use.amount', 'Amount', 'amount'), use('use.po', 'PO', 'po'),
    not('notInvoice.statement', 'Statement', 'Statement'), not('notInvoice.remittance', 'Remittance', 'Remittance'), not('notInvoice.reminder', 'Reminder', 'Reminder'),
    not('notInvoice.notAp', 'Not AP', 'Not AP'), not('notInvoice.duplicate', 'Duplicate Of…', 'Duplicate')
  ]); }
  registerCommands();
})();
