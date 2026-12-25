/* New Invoices: the invoice PDFs in the emails of the email folder. AP fills in the tracker's fields, a person checks them
   beside the PDF and saves the copy to Pending; then its row is copied for the tracker (src/ap/new_invoices.py, saving.py,
   tracker_row.py). It leaves the list once the tracker has it.
   The form is drawn once for each invoice and filled in place, so a refresh never takes what is being typed. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, P = AP.proof, $ = AP.$, MAIL = 'mail-', SLOW = 1000, TWICE = 400;
  var N = null, items = {}, others = {}, rows = {}, failed = '', reading = null;
  var q, side, shown = '', showTracked = false, showNot = false, leaving = false, openedAt = 0, copyClick = 0, back = null, told = {};
  var pending = {}, wrong = {}, spot = null, choices = null;

  var FIELDS = [
    ['company', 'Company', 'select', 'wide'], ['vendor', 'Vendor', 'pick', 'wide'], ['vendor_id', 'Vendor ID', 'text'], ['number', 'Invoice Number', 'text'],
    ['invoice_date', 'Invoice Date', 'date'], ['received', 'Date Received', 'date'], ['currency', 'Currency', 'select'], ['amount', 'Amount', 'money'],
    ['gst', 'GST', 'money'], ['qst', 'QST', 'money'], ['tax', 'Tax', 'money'], ['prpo', 'PR/PO', 'pick'], ['requestor', 'Requestor', 'pick'],
    ['description', 'Description', 'text', 'wide']
  ], KIND = {}, LABEL = {}, NAMED = ['company', 'vendor', 'number', 'invoice_date', 'currency', 'amount'];
  FIELDS.forEach(function (f) { KIND[f[0]] = f[2]; LABEL[f[0]] = f[1]; });
  var FIND = { vendor: 'Find a vendor', prpo: 'Find a PO or PR', requestor: 'Find a person' };

  /* ---------- values as a person writes them ---------- */
  function written(f, v) {
    if (v == null || v === '') return '';
    if (KIND[f] === 'date') return AP.date(v);
    if (KIND[f] === 'money') return (v < 0 ? '-' : '') + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return String(v);
  }
  /* the value of what was typed; { error } when it cannot be one */
  function typed(f, text) {
    text = text.trim(); if (!text) return '';
    if (KIND[f] === 'money') {
      var t = text.replace(/^(\(?-?)\s*(?:CAD|USD|EUR|GBP|MXN)?\s*[$€£]?\s*/i, '$1'), less = /^\(.*\)$/.test(t) || /^-|-$/.test(t);
      t = t.replace(/^[(-]+|[)-]+$/g, '').trim();
      return /^(\d{1,3}(,\d{3})+|\d+)?(\.\d{1,2})?$/.test(t) && /\d/.test(t) ? (less ? -1 : 1) * +t.replace(/,/g, '') : { error: 'Enter an amount, such as 1,234.50.' };
    }
    if (KIND[f] === 'date') {
      var m = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d\d)$/.exec(text), i = /^(\d{4})-(\d\d?)-(\d\d?)$/.exec(text), y = m ? +m[3] + (m[3].length < 4 ? 2000 : 0) : i ? +i[1] : 0, mo = m ? +m[1] : i ? +i[2] : 0, d = m ? +m[2] : i ? +i[3] : 0;
      var x = new Date(y, mo - 1, d); if (!y || x.getFullYear() !== y || x.getMonth() !== mo - 1 || x.getDate() !== d) return { error: 'Enter a date as MM/DD/YYYY.' };
      return y + '-' + String(mo).padStart(2, '0') + '-' + String(d).padStart(2, '0');
    }
    return text;
  }
  /* a date to choose is in words: 11/12 and 12/11 are what cannot be told apart */
  function offer(f, v) { return KIND[f] === 'date' ? AP.monthDay(v).replace(/^([A-Z][a-z]{2})[a-z]*/, '$1') + ', ' + v.slice(0, 4) : written(f, v); }
  function val(i, f) { var p = pending[i.id]; return p && f in p ? p[f] : i[f].value; }
  function money(i) { var a = val(i, 'amount'); return typeof a === 'number' ? AP.money(a, val(i, 'currency') || 'USD') : ''; }
  function name(i) { return [val(i, 'vendor'), val(i, 'number')].filter(Boolean).join(' ') || i.pdf_name; }
  function marked(i, kind) { return i.marks.filter(function (m) { return m.kind === kind; })[0]; }
  function tracked(i) { var m = marked(i, 'In Tracker'); return i.state === 'to_save' && !!m && m.same_amount; }

  /* ---------- the list ---------- */
  function some(state) { return !N ? [] : N.items.filter(function (i) { return i.state === state && !tracked(i); }); }
  function known() { return !N ? [] : N.items.filter(tracked); }
  function notCount() { return some('aside').length + (N ? N.not_invoices.length : 0); }
  var SHORT = ['In Tracker', 'Duplicate', 'Scan', 'Credit Memo', 'No PO'];
  function sections() {
    function one(i) {
      var k = SHORT.filter(function (x) { return marked(i, x); })[0];
      if (i.state === 'enter') k = i.saved[0] && i.saved[0].late ? 'Not in Tracker' : ''; if (i.state === 'aside') k = '';
      return { id: i.id, title: val(i, 'vendor') || i.pdf_name, text: h`<span class="am-rec-no">${val(i, 'number') || 'No number'}</span>`, amount: money(i) || (val(i, 'vendor') ? '–' : ''), note: k || AP.date(val(i, 'received')), tone: k && k !== 'Credit Memo' ? 'warning' : '' };
    }
    function mail(key) { return function (m) { return { id: key + m.file, title: m.subject || m.file, text: m.sender || m.reason, amount: '', note: m.received ? AP.date(m.received) : '' }; }; }
    return !N ? [] : [
      { title: 'To Save', items: some('to_save').map(one) }, { title: 'Enter in Tracker', items: some('enter').map(one) },
      { title: 'Not Read', items: N.unread.map(mail('unread:')) },
      { title: 'Already in Tracker', items: showTracked ? known().map(one) : [] },
      { title: 'Not Invoices', items: showNot ? some('aside').map(one).concat(N.not_invoices.map(mail('email:'))) : [] }
    ];
  }

  /* ---------- the open one ---------- */
  function warn(text, end) { return h`<div class="am-rec-warn">${AP.icon('warning')}<p class="am-grow">${text}</p>${end || ''}</div>`; }
  function small(id, text, data) { return h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" ${data || ''}>${text}</button>`; }
  function marks(i) {
    return i.marks.map(function (m) {
      if (m.kind === 'No PO') return '';                                   /* the field says it */
      if (m.kind === 'Credit Memo') return h`<div class="am-rec-credit">${AP.icon('info')}<b>Credit Memo</b></div>`;
      var row = m.rows.length && S.snap.invoices.filter(function (x) { return x.row === m.rows[0]; })[0], twin = m.items.filter(function (x) { return items[x]; })[0];
      return warn(m.detail, row ? small('', 'Show', h`data-page-open="invoice" data-page-id="${row.id}"`) : twin ? small('', 'Show', h`data-new-show="${twin}"`) : '');
    });
  }
  function head(i) {
    var e = i.emails[0] || {}, more = i.emails.length - 1;
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${val(i, 'vendor') || i.pdf_name}</h2>
      <p class="am-muted">${e.subject || 'No subject'}</p><p class="am-muted">${[e.sender || e.address, e.received ? AP.date(e.received) : '', more > 0 ? 'and in ' + AP.n(more, 'other email') : ''].filter(Boolean).join(', ')}</p></div>${P.pdfButton(MAIL + i.id)}</header>`;
  }
  function file(i) {
    var code = String(val(i, 'company') || '').slice(0, 4), folder = N.folders[code];
    return h`${i.file_name ? h`<p class="am-new-name">${i.file_name}</p>` : ''}${!i.file_name ? h`<p class="am-muted">${i.file_name_problem || 'The file name is not complete.'}</p>` : i.file_name_problem ? h`<p class="am-warn">${AP.icon('warning')}<span>${i.file_name_problem}</span></p>` : ''}<p class="am-muted">${folder || 'Select the company.'}</p>`;
  }
  function form(i) {
    return h`<div id="new-head"></div><div id="new-marks"></div><section class="s4-pane am-new-file" id="new-file" aria-label="File Name and Folder"></section>
      <div class="am-new-fields" role="group" aria-label="Invoice">${FIELDS.map(function (f) {
        var id = 'new-' + f[0], pick = f[2] === 'pick';
        return h`<div class="am-new-field" data-field="${f[0]}" ${f[3] ? h`data-wide` : ''}><div class="s4-text-field">${f[2] === 'select' ? h`<select id="${id}"><option value=""></option></select>` : h`<input id="${id}" type="text" autocomplete="off" spellcheck="false" maxlength="300" ${f[2] === 'money' ? h`inputmode="decimal"` : ''}>`}<label for="${id}">${f[1]}</label>${pick ? h`<button class="s4-icon-button" type="button" data-new-pick="${f[0]}" aria-label="${'Select ' + f[1]}" tabindex="-1">${AP.icon('chevron-down')}</button>` : ''}</div>
          ${pick ? h`<div data-slot="${'new ' + f[0]}"></div>` : ''}<div class="am-new-under"></div></div>`;
      })}</div><div id="new-others"></div>
      <div class="am-new-end"><p class="am-muted" id="new-told" role="status"></p><div class="am-buttons"><button class="s4-button" type="button" id="new-save">${AP.icon('check')}Save to Pending${AP.kbd('Enter')}</button><span class="am-grow"></span><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="new-not">Not an Invoice${AP.kbd('X')}</button></div></div>`;
  }
  /* what stands under a field: where a value that is not printed came from, values to choose from, warnings */
  function under(i, f) {
    var x = i[f], mine = pending[i.id] && f in pending[i.id] || x.origin === 'typed', note = '', list = mine ? [] : x.options;
    if (KIND[f] === 'select' && list.length > 2) list = [];                /* the list itself has them all */
    if (mine) note = h`Edited. <button class="am-link" type="button" data-new-restore="${f}">Restore</button>`;
    else if (f === 'vendor_id' && x.value && /^Printed/.test(x.note)) note = 'From the vendor’s name';
    else if (x.origin !== 'printed') note = list.length ? list[0].note : x.note;
    return h`${list.length ? h`<div class="am-new-options" role="group" aria-label="${LABEL[f] + ' found'}">${list.slice(0, 3).map(function (o, n) { return h`<button class="s4-button" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-new-option="${f}" data-at="${n}">${offer(f, o.value)}</button>`; })}</div>` : ''}
      ${note ? h`<p class="am-new-note">${note}</p>` : ''}${x.warnings.map(function (w) { return h`<p class="am-warn">${AP.icon('warning')}<span>${w}</span></p>`; })}`;
  }
  /* GST and QST are for Quebec and Tax for the others; a value AP found is always shown */
  function hides(i, f) {
    if (['gst', 'qst', 'tax'].indexOf(f) < 0 || val(i, f) != null && val(i, f) !== '' || i[f].options.length || i[f].warnings.length || wrong[i.id + f]) return false;
    var code = String(val(i, 'company') || '').slice(0, 4); return !!code && (code === '1320') !== (f !== 'tax');
  }
  function fill(i) {
    var el = $('new-work');
    AP.draw($('new-head'), head(i)); AP.draw($('new-marks'), h`${marks(i)}`); $('new-marks').hidden = !$('new-marks').textContent.trim(); AP.draw($('new-file'), file(i));
    FIELDS.forEach(function (d) {
      var f = d[0], box = el.querySelector('[data-field="' + f + '"]'), input = $('new-' + f), v = val(i, f), bad = wrong[i.id + f];
      box.hidden = hides(i, f) && document.activeElement !== input;
      if (KIND[f] === 'select') {
        var all = f === 'company' ? N.companies.map(function (c) { return c.name; }) : ['USD', 'CAD', 'EUR', 'GBP', 'MXN'];
        if (v && all.indexOf(v) < 0) all.push(v);
        AP.draw(input, h`<option value=""></option>${all.map(function (x) { return h`<option value="${x}">${x}</option>`; })}`);
        if (input.value !== (v || '')) input.value = v || '';
      } else if (!input.dataset.typing) { var t = bad ? bad.text : written(f, v); if (input.value !== t) input.value = t; }
      var field = input.closest('.s4-text-field'), e = bad ? bad.error : '';
      if ((field.dataset.error || '') !== e) { if (e) field.dataset.error = e; else delete field.dataset.error; }
      AP.draw(box.querySelector('.am-new-under'), under(i, f));
    });
    AP.draw($('new-others'), i.others.length ? h`<section class="s4-pane" aria-label="Other PDFs"><h3 class="s4-pane-title">Other PDFs</h3>${i.others.map(function (o) { return h`<p>${AP.link('pdf', MAIL + o.id, o.name)} <span class="am-muted">${[o.kind, AP.n(o.pages, 'page')].filter(Boolean).join(', ')}</span></p>`; })}</section>` : h``);
  }
  function saved(i) {
    var c = i.saved[0], r = rows[i.id], act = S.acts.filter(function (a) { return a.id === c.act && a.undo && !a.undone && !a.undo.not; })[0], n = r && r.number;
    return h`${head(i)}<section class="s4-pane am-rec-state" aria-label="Saved"><p class="am-say">Saved ${AP.when(c.at, S.today)}${c.late ? '. It is still not in the tracker.' : '. It leaves this list once the tracker has it.'}</p>
        <div><p class="am-new-name">${c.name}</p><p class="am-muted">${N.folders[c.company] || c.company}</p></div>
        <div class="am-buttons"><button class="s4-button" type="button" id="new-copy" ${r ? '' : h`disabled`}>${AP.icon('copy')}Copy Row${AP.kbd('Enter')}</button><span class="am-grow"></span>${act ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-back="${act.id}">Undo Save</button>` : ''}</div></section>
      ${N.row_problem ? warn(N.row_problem) : ''}
      ${n ? h`${warn('Excel would change this invoice number, so it is not in the row. Copy it separately, then double-click its cell and paste.')}${AP.copy('Invoice Number', n, "'" + n)}` : ''}
      ${r ? r.notes.map(function (t) { return warn(t); }) : ''}
      ${r ? h`<section class="s4-pane" aria-label="Tracker Row"><h3 class="s4-pane-title">Tracker Row</h3><dl class="s4-dl">${r.cells.map(function (x) { return h`<div class="s4-dl-row"><dt>${x.heading}</dt><dd>${x.value}${x.note ? h`<span class="am-new-note">${x.note}</span>` : ''}</dd></div>`; })}</dl></section>` : ''}
      <p class="am-muted am-told" id="new-told" role="status"></p>`;
  }
  function aside(i) {
    return h`${head(i)}<section class="s4-pane am-rec-state" aria-label="Not an Invoice"><p class="am-say">Marked as not an invoice.</p><div class="am-buttons"><button class="s4-button" type="button" id="new-back">Put Back${AP.kbd('Enter')}</button></div></section><p class="am-muted am-told" id="new-told" role="status"></p>`;
  }
  function email(m, unread) {
    return h`<header class="am-head"><div class="am-grow"><h2 class="s4-headline-small">${m.subject || m.file}</h2><p class="am-muted">${unread ? '' : [m.sender, AP.date(m.received)].filter(Boolean).join(', ')}</p></div></header>
      <section class="s4-pane am-rec-state" aria-label="Email"><p class="am-say">${m.reason}</p><div class="am-buttons"><button class="s4-button" type="button" id="new-mail">Open Email${AP.kbd('Enter')}</button></div></section><p class="am-muted am-told" id="new-told" role="status"></p>`;
  }
  function open(id) {
    var i = items[id], m = others[id], el = $('new-work'), now = !id ? '' : id + ' ' + (i ? i.state : 'email');
    if (shown !== now) { spot = null; openedAt = Date.now(); if (shown.split(' ')[0] !== String(id)) told = {}; }
    if (!i && !m) { shown = ''; AP.draw(el, h``); return; }
    if (i && i.state === 'to_save') {
      if (shown !== now) { AP.picker.close(); el._apHtml = null; AP.draw(el, form(i)); S4.init(el); }
      fill(i);
    } else AP.draw(el, !i ? email(m, id.indexOf('unread:') === 0) : i.state === 'enter' ? saved(i) : aside(i));
    if (shown !== now) { el.scrollTop = 0; el.closest('.am-detail').scrollTop = 0; } shown = now;
    paint(); AP.picker.put(el);
    side(h``, i ? MAIL + i.id : '', '', m ? ' ' : '', m ? 'No PDF' : '');
  }
  function paint() {
    var t = $('new-told'), b = $('new-save'); if (t) t.textContent = told.id === q.current ? told.text : ''; if (b) b.disabled = leaving;
  }
  function tell(id, text) { told = { id: id, text: text }; paint(); }

  /* ---------- the place on the PDF of the field in use ---------- */
  function point(box) { var v = side.viewer(); spot = box || null; if (v && items[q.current]) v.spot(MAIL + q.current, spot); }
  document.addEventListener('focusin', function (e) {
    if (!e.target.closest('#new-work')) return;
    var i = items[q.current], o = e.target.closest('[data-new-option]'), f = e.target.closest('[data-field]'); if (!i || i.state !== 'to_save' || !f) return;
    point(o ? i[o.dataset.newOption].options[+o.dataset.at].box : i[f.dataset.field].box);
  });
  $('new-work').addEventListener('mouseover', function (e) {
    var o = e.target.closest('[data-new-option]'), i = items[q.current]; if (o && i) point(i[o.dataset.newOption].options[+o.dataset.at].box);
  });

  /* ---------- one call after the other, so an older answer never covers a newer one ---------- */
  var chain = Promise.resolve();
  function go(fn) { var p = chain.then(fn); chain = p.then(function () {}, function (e) { console.warn('AP: New Invoices', e); }); return p; }
  function take(r) {
    if (AP.isError(r)) { if (r.error.code !== 'not_ready') failed = r.error.message; return false; }
    failed = ''; N = Object.assign({ items: [], not_invoices: [], unread: [], warnings: [], companies: [], folders: {}, row_problem: '' }, r.list || {}, r); items = {}; others = {}; rows = r.rows || {};
    N.items.forEach(function (i) { items[i.id] = i; });
    N.not_invoices.forEach(function (m) { others['email:' + m.file] = m; }); N.unread.forEach(function (m) { others['unread:' + m.file] = m; });
    return true;
  }
  var waiting = false;
  function load() { if (waiting) return chain; waiting = true; return go(function () { waiting = false; return AP.api.new_invoices().then(function (r) { take(r); render(); }); }); }

  /* what a person entered: on screen at once, then in Python, which works out the rest again */
  function put(id, values) {
    var mine = pending[id] = Object.assign({}, pending[id], values);
    Object.keys(values).forEach(function (f) { delete wrong[id + f]; });
    render();
    return go(function () {
      return AP.api.type_new_invoice(id, values).then(function (r) {
        Object.keys(values).forEach(function (f) { if (pending[id] && pending[id][f] === values[f]) delete pending[id][f]; });
        if (!Object.keys(pending[id] || {}).length) delete pending[id];
        if (AP.isError(r)) tell(id, r.error.message); else take(r);
        render(); return !AP.isError(r);
      });
    });
  }
  function commit(input) {
    var f = input.id.slice(4), i = items[q.current]; if (!i || !KIND[f]) return;
    delete input.dataset.typing;
    var v = typed(f, input.value), was = val(i, f);
    if (v && v.error) { wrong[i.id + f] = { text: input.value, error: v.error }; render(); return; }
    if (v === (was == null ? '' : was)) { delete wrong[i.id + f]; fill(i); return; }
    var x = {}; x[f] = v; put(i.id, x);
  }

  /* ---------- acts ---------- */
  function get() { return items[q.current]; }
  function after(id) { var a = some('to_save').map(function (i) { return i.id; }), n = a.indexOf(id); return a.slice(n + 1).concat(a.slice(0, Math.max(n, 0)))[0] || ''; }
  /* the row folds away and the next one opens; from: the answer to draw */
  function next(id, r) {
    var to = after(id), focused = $('new-split').contains(document.activeElement);
    return new Promise(function (over) {
      q.acted = true;
      /* the person went to another one meanwhile: that one stays open */
      (q.current === id ? q.leave : function (go) { go(); })(function () { leaving = false; q.acted = true; if (to && q.current === id) q.current = to; if (r) take(r); render(); if (focused && q.el() && q.visible()) q.el().focus({ preventScroll: true }); over(); });
    });
  }
  function save() {
    var i = get(), active = document.activeElement; if (!i || i.state !== 'to_save' || leaving || q.held() || Date.now() - openedAt < SLOW && !active.closest('.am-new-fields')) return;
    if (active.dataset && active.dataset.typing) commit(active);
    var id = i.id, bad = FIELDS.filter(function (f) { return wrong[id + f[0]]; })[0];
    if (bad) { tell(id, 'Correct the ' + bad[1].toLowerCase().replace('gst', 'GST').replace('qst', 'QST') + ' first.'); $('new-' + bad[0]).focus(); return; }
    var saw = {}, own = Object.keys(pending[id] || {}); NAMED.forEach(function (f) { saw[f] = val(i, f); });
    if (!own.length && (i.file_name_problem || !i.file_name)) return tell(id, i.file_name_problem || 'The file name is not complete.');
    leaving = true; tell(id, '');
    S.queue(go(function () {
      var now = items[id];
      function stop(text) { leaving = false; render(); tell(id, text); }
      if (!now || now.state !== 'to_save') return stop('');
      if (now.file_name_problem || !now.file_name) return stop(now.file_name_problem || 'The file name is not complete.');
      /* the name follows from what this person just typed; anything else that changed they have not seen yet */
      var other = NAMED.filter(function (f) { return now[f].value !== saw[f] && own.indexOf(f) < 0; })[0];
      if (other) return stop('The ' + LABEL[other].toLowerCase() + ' changed. Check it, then save again.');
      return AP.api.save_new_invoice(id, now.file_name, now.company.value || '').then(function (r) {
        if (AP.isError(r)) return AP.api.new_invoices().then(function (x) { take(x); stop(r.error.message); });
        S.readActs();
        return AP.api.new_invoices().then(function (x) {
          AP.say('Saved: ' + name(now), r.act ? 'Undo' : '', back = !r.act ? null : function () { back = null; S.undo(r.act); });
          return next(id, x);
        });
      });
    }));
  }
  function setAside(id, yes) {
    var i = items[id]; if (!i || leaving || yes && (i.state !== 'to_save' || q.held())) return;
    leaving = true;
    go(function () {
      return AP.api.set_not_invoice(id, yes).then(function (r) {
        if (AP.isError(r)) { leaving = false; paint(); return tell(id, r.error.message); }
        if (yes) { AP.say('Not an invoice: ' + name(i), 'Put Back', back = function () { back = null; setAside(id, false); }); return next(id, r); }
        leaving = false; take(r); q.acted = true; q.current = id; render(); q.select(id, q.visible());
      });
    });
  }
  function copy(some) {
    var ready = some.filter(function (i) { return rows[i.id]; }), one = some.length === 1 && some[0].id;
    if (!ready.length || Date.now() - copyClick < TWICE) return; copyClick = Date.now();
    AP.toClipboard(ready.map(function (i) { return rows[i.id].text; }).join('\r\n')).then(function (ok) {
      if (!ok) return;
      var apart = ready.filter(function (i) { return rows[i.id].number; }).length;
      AP.say((ready.length > 1 ? ready.length + ' rows copied' : 'Row copied') + (apart && !one ? ', without ' + AP.n(apart, 'invoice number') : ''), 'Open Tracker', AP.openTracker);
      tell(q.current, 'Copied. In the tracker, select Date Received in the first empty row and paste.');
    });
  }
  function openEmail() { var m = others[q.current]; if (m) AP.api.open_email(m.file).then(function (r) { if (AP.isError(r)) tell(q.current, r.error.message); }); }
  function main() {
    var i = get(); if (!i) return openEmail();
    if (i.state === 'to_save') save(); else if (i.state === 'enter') copy([i]); else setAside(i.id, false);
  }
  function undo() { if (back) { AP.unsay(); back(); } else S.undo(); }

  function find(f) {
    var i = get(); if (!i) return; var id = i.id, vid = String(val(i, 'vendor_id') || ''), code = String(val(i, 'company') || '').slice(0, 4), like = AP.matcher(String(val(i, 'vendor') || '-').split(/\s+/)[0]);
    AP.picker.open($('new-work'), { key: 'new ' + f, label: FIND[f],
      from: function () {
        choices = choices || AP.api.new_invoice_choices(); var mine = choices;
        return choices.then(function (c) {
          if (AP.isError(c)) { if (choices === mine) choices = null; AP.say(c.error.message); return null; }
          function first(list, key) { return list.map(function (x, n) { return [key(x), n, x]; }).sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; }).map(function (x) { return x[2]; }); }
          if (f === 'vendor') return first(c.vendors, function (v) { return like(v.name) ? 0 : 1; }).map(function (v) { return { id: v, title: v.name, text: v.id }; });
          if (f === 'requestor') { var o = i.requestor.options.map(function (x) { return x.value; }); return o.concat(c.people.filter(function (p) { return o.indexOf(p) < 0; })).map(function (p) { return { id: p, title: p }; }); }
          return [{ id: 'No', title: 'No', text: 'No PR or PO yet' }, { id: 'N/A', title: 'N/A', text: 'No PO needed' }].concat(first(c.pos, function (p) { return (p.vendor_id && p.vendor_id === vid ? 0 : 4) + (code && p.company !== code ? 2 : 0) + (p.usable && !(p.left <= 0) ? 0 : 1); }).map(function (p) {
            return { id: p.value, title: p.kind + ' ' + p.ref, text: [p.vendor, p.text, p.company].filter(Boolean).join(', '), amount: p.left == null ? '' : AP.money(p.left, p.currency) + ' left', words: [p.kind, p.ref, p.vendor, p.vendor_id, p.text, p.people, p.company].join(' ') };
          }));
        });
      },
      pick: function (x) { var v = {}; if (f === 'vendor') { v.vendor = x.name; v.vendor_id = x.id; } else v[f] = x; put(id, v); setTimeout(function () { var n = $('new-' + f); if (n) n.focus({ preventScroll: true }); }, 0); } });
  }

  /* ---------- the screen ---------- */
  function choose() {
    return AP.api.choose_email_folder().then(function (r) { if (AP.isError(r)) return AP.say(r.error.message); if (!r.cancelled) { failed = ''; return load(); } });
  }
  function nothing() {
    function say(title, text, more) { return h`<div class="am-finish am-done"><div><h2 class="s4-display-small">${title}</h2><p>${text}</p></div>${more || ''}</div>`; }
    var pick = h`<div class="s4-row"><button class="s4-button" data-size="m" type="button" data-choose-emails>Choose Folder</button></div>`;
    if (!N) return failed ? say('New Invoices Could Not Be Read', failed) : say('Loading', 'Reading the tracker.');
    if (!N.folder) return say('Choose the Email Folder', 'The folder where invoice emails are saved. AP only reads it.', pick);
    if (!N.found) return say('Email Folder Not Found', N.folder, h`<div class="s4-row"><button class="s4-button" data-size="m" type="button" data-cmd-run="refresh">Try Again</button><button class="s4-button" data-size="m" data-variant="tonal" data-color="neutral" type="button" data-choose-emails>Choose Folder</button></div>`);
    if (reading || N.reading) return say('Reading Emails', progress() || 'New invoices appear here.');
    return say('No New Invoices', 'Invoices from new emails appear here.');
  }
  function progress() { var r = reading; return r && r.of ? 'Reading emails, ' + r.read + ' of ' + r.of : ''; }
  function render() {
    if (!S.snap) return;
    var ok = N && N.folder && N.found, a = ok ? known().length : 0, b = ok ? notCount() : 0, e = ok ? some('enter').filter(function (i) { return rows[i.id]; }).length : 0, any = ok && (N.items.length || N.unread.length || b);
    if (!ok) { items = {}; others = {}; }
    if (ok) q.render(); else { q.order = []; q.current = null; shown = ''; AP.draw($('new-work'), h``); }
    var none = !q.order.length;
    $('new-split').toggleAttribute('data-alone', !any); $('new-work').closest('.am-duo').hidden = none; $('new-finished').hidden = !none;
    if (none) AP.draw($('new-finished'), nothing());
    AP.draw($('new-top'), h`${(ok ? N.warnings : []).concat(ok && failed ? [failed] : []).map(function (w) { return h`<p class="am-warn">${AP.icon('warning')}<span>${w}</span></p>`; })}`);
    function fold(what, on, label, n) { return n ? h`<button class="s4-button" data-variant="text" data-color="neutral" data-size="xs" type="button" id="${'new-fold-' + what}" data-new-fold="${what}" aria-expanded="${String(on)}">${AP.icon(on ? 'chevron-down' : 'chevron-up')}${label} (${n})</button>` : ''; }
    var had = document.activeElement && document.activeElement.id;
    if (AP.draw($('new-end'), e > 1 || a || b ? h`${e > 1 ? h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="new-copy-all">${AP.icon('copy')}Copy ${e} Rows</button>` : ''}${a || b ? h`<div class="am-new-folds">${fold('tracked', showTracked, 'Already in Tracker', a)}${fold('not', showNot, 'Not Invoices', b)}</div>` : ''}` : h``) && had && $(had) && $('new-end').contains($(had))) $(had).focus({ preventScroll: true });
    AP.emit('new'); AP.bar.draw();
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return; var d = b.dataset, i = get();
    if (b.hasAttribute('data-choose-emails')) choose();
    else if (d.newFold) { if (d.newFold === 'not') showNot = !showNot; else showTracked = !showTracked; q.acted = true; render(); if (d.newFold === 'not' ? showNot : showTracked) { var s = (d.newFold === 'not' ? some('aside').map(function (x) { return x.id; }).concat(N.not_invoices.map(function (m) { return 'email:' + m.file; })) : known().map(function (x) { return x.id; }))[0]; if (s) q.select(s); } }
    else if (b.id === 'new-copy-all') copy(some('enter'));
    else if (!b.closest('#new-work') || !q.current) return;
    else if (b.id === 'new-save') save();
    else if (b.id === 'new-not') setAside(i.id, true);
    else if (b.id === 'new-back') setAside(i.id, false);
    else if (b.id === 'new-copy') copy([i]);
    else if (b.id === 'new-mail') openEmail();
    else if (d.newPick) { if (AP.picker.key() === 'new ' + d.newPick) AP.picker.close(); else find(d.newPick); }
    else if (d.newOption) { var v = {}; v[d.newOption] = i[d.newOption].options[+d.at].value; if (d.newOption === 'vendor' && i.vendor.options[+d.at].vendor_id) v.vendor_id = i.vendor.options[+d.at].vendor_id; put(i.id, v); $('new-' + d.newOption).focus({ preventScroll: true }); }
    else if (d.newRestore) { var x = {}; x[d.newRestore] = null; if (d.newRestore === 'vendor') x.vendor_id = null; put(i.id, x); $('new-' + d.newRestore).focus({ preventScroll: true }); }
    else if (d.newShow) { if (tracked(items[d.newShow])) showTracked = true; if (items[d.newShow].state === 'aside') showNot = true; render(); q.select(d.newShow, true); }
  });
  var work = $('new-work');
  work.addEventListener('input', function (e) { if (e.target.matches('.am-new-field input[type="text"][id^="new-"]')) e.target.dataset.typing = '1'; });
  work.addEventListener('change', function (e) { if (e.target.matches('.am-new-field select, .am-new-field input[id^="new-"]')) commit(e.target); });
  work.addEventListener('keydown', function (e) {
    var t = e.target; if (!t.matches('.am-new-field input[id^="new-"]')) return;
    var f = t.id.slice(4), i = get();
    if (e.key === 'Enter' && !e.ctrlKey) { e.preventDefault(); if (t.dataset.typing) commit(t); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); delete t.dataset.typing; delete wrong[i.id + f]; fill(i); if (q.el()) q.el().focus({ preventScroll: true }); }
    else if (e.altKey && e.key === 'ArrowDown' && KIND[f] === 'pick') { e.preventDefault(); find(f); }
  });
  /* from a field, Ctrl+Enter does what Enter does in the list */
  document.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.repeat && q.visible() && !e.target.closest('.am-picker')) { e.preventDefault(); main(); } });

  AP.newView = { left: function () { return some('to_save').length; }, folder: function () { return N ? { folder: N.folder, found: N.found } : null; }, choose: choose };
  AP.bar('new', function () {
    var a = some('to_save').length, b = some('enter').length;
    return { note: [a ? a + ' to save' : '', b ? b + ' to enter in the tracker' : '', a || b ? progress().replace(/^R/, 'r') : ''].filter(Boolean).join(', ') };
  });
  side = P.side($('new-side'));
  q = AP.queue({ list: 'new-list', sections: sections, open: open, keys: { Enter: main, x: function () { if (get()) setAside(q.current, true); }, u: undo } });
  AP.on('view', function (v) { back = null; if (v === 'new') render(); });
  /* the answer comes from a refresh of its own, so not with every mark: only a new snapshot */
  AP.on('data', function () { if (!N) load(); });
  AP.on('snapshot', function () { choices = null; load(); });
  AP.on('acts', function () { var i = S.snap && get(); if (i && i.state === 'enter') open(q.current); });
  AP.on('undone', function (act) {
    back = null; if (act.kind !== 'save' || !act.undo) return;
    var id = act.undo.item; load().then(function () { q.acted = true; if (items[id]) q.select(id, q.visible()); });
  });
  /* emails are being read: the list grows a few times, never under what is open */
  var last = 0;
  AP.on('new_invoices', function (p) {
    reading = p.done || !p.of ? null : p;
    if (p.done || Date.now() - last > 3000) { last = Date.now(); load(); } else { if (!q.order.length && N && !$('new-finished').hidden) AP.draw($('new-finished'), nothing()); AP.bar.draw(); }
  });
})();
