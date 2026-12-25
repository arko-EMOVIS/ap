/* Reminders: one list of people, each opening to their invoices with tick boxes. One press opens every ticked person's
   message in Outlook, where a person presses Send; AP never sends. People and Emails is the page with everyone's address
   and manager. Settings has the email's words. The shapes are in src/ap/model.py. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$;
  var data = null, error = '', edit = null, drafts = {}, saving = {}, cc = {}, told = {}, failed = [], opened = {}, peek = {}, busy = null, last = null;
  var find = $('rem-find'), scroll = $('rem-scroll'), people = $('rem-people');
  var NEEDS = { VENDOR: 'Vendor Setup', PO: 'PO', PA: 'Approval', GR: 'GR' };

  /* ---------- loading: with every snapshot, and after everything saved ---------- */
  var asked = 0, taken = 0;
  /* every answer brings the whole list. An older one that arrives late is not used */
  /* what is on its way to the file: an email is made from the file, so opening waits for it */
  var flying = [], failedAt = 0;
  function ask(call, reads) {
    var mine = ++asked;
    if (!reads) { flying.push(call); call.then(function (r) { flying.splice(flying.indexOf(call), 1); if (AP.isError(r)) failedAt = Date.now(); }); }
    return call.then(function (r) { if (!AP.isError(r) && r.reminders && mine > taken) { taken = mine; take(r.reminders); } return r; });
  }
  /* settings on their way to the file, one after the other: an answer to an earlier one does not have the later ones yet */
  var onWay = [], turnOf = Promise.resolve();
  function send(change) {
    data.settings = Object.assign({}, data.settings, change); onWay.push(change);
    function done(r) {
      onWay.splice(onWay.indexOf(change), 1);
      if (!r || AP.isError(r)) setTimeout(load, 0);   /* the page goes back to what the file has */
      return r;
    }
    var going = turnOf.then(function () { return AP.api.set_reminder_settings(change); }).then(done, function (e) { done(); throw e; });
    turnOf = going.catch(function () {});
    return ask(going);
  }
  function take(list) {
    error = ''; data = list;
    onWay.forEach(function (x) { Object.assign(data.settings, x); });
    /* a tick on its way to the file is not in this answer yet: what the person just did stays */
    rows().forEach(function (x) { if (saving[x.id]) x.on = saving[x.id].on; });
    render(); renderDirectory(); fillSettings();
  }
  function load() { return ask(AP.api.reminders(), true).then(function (r) { if (AP.isError(r) && !data) { error = r.error.message; render(); } }); }
  function rows() { return data ? [].concat.apply([], data.people.map(function (p) { return p.rows; })) : []; }
  function person(name) { return data && data.people.filter(function (p) { return p.person.name === name; })[0]; }
  function on(list) { return list.filter(function (r) { return r.on; }); }
  function manager(p) { return p.person.manager || p.person.manager_email; }
  function copies(p) { var n = p.person.name; return !!manager(p) && (n in cc ? cc[n] : p.person.cc_manager); }
  function sendable(p) { return !!on(p.rows).length && !p.problem; }
  function day(iso) { return AP.local(iso).slice(0, 10); }
  function ticked() { return data ? data.people.filter(function (p) { return on(p.rows).length; }) : []; }

  /* ---------- words ---------- */
  function invoice(r) { return S.inv[r.invoice_id] || { vendor: 'Not in the Tracker', number: r.invoice_id.split('|')[0], description: '' }; }
  /* the shared invoice and this person's part of it, when the row is one */
  function share(r) {
    var s = r.id !== r.invoice_id && S.snap.shared.filter(function (x) { return x.invoice_id === r.invoice_id; })[0], p = s && s.shares.filter(function (x) { return x.key === r.id; })[0];
    return p ? { s: s, p: p } : null;
  }
  function what(r) {
    if (r.id === r.invoice_id) return invoice(r).description || '';
    var x = share(r); return 'Share: ' + (!x ? r.id.split('|').pop().toLowerCase() : x.p.lines.length === 1 ? x.p.lines[0].item : x.p.group);
  }
  function owes(list) {
    var n = { GR: 0, PO: 0, PA: 0, VENDOR: 0 }; list.forEach(function (r) { n[r.missing]++; });
    return [n.GR && AP.n(n.GR, 'missing GR', 'missing GRs'), n.PO && n.PO + ' no PO', n.PA && n.PA + ' pending approval', n.VENDOR && n.VENDOR + ' vendor setup'].filter(Boolean).join(', ') || 'None selected';
  }
  function total(list) {
    var by = {}; list.forEach(function (r) { by[r.currency] = (by[r.currency] || 0) + Math.round(r.amount * 100); });
    return Object.keys(by).map(function (c) { return AP.money(by[c] / 100, c); }).join(' + ');
  }
  /* shown when one was opened today, or two or more times in the last 7 days. It never says "sent" */
  function already(p) {
    var list = p.opens || [], n = list.length, latest = n && list[n - 1], today = latest && day(latest) === S.today;
    if (!today && n < 2) return '';
    var at = today && AP.local(latest).length > 10 ? ' at ' + AP.time(latest) : '';
    if (n > 2 || !today) return 'Opened ' + n + ' times this week' + (today ? ', last' + at : '');
    var other = n === 2 && day(list[0]);
    return 'Opened today' + at + (other && other !== S.today ? ' and on ' + AP.date(other).slice(0, 5) : n === 2 ? ', twice' : '');
  }
  /* what the tracker still has to say before anyone is asked: gone as soon as Today has it as done */
  function behind(names) {
    var open = S.pending().concat(S.late('change')).filter(function (c) { return c.sure !== false; }).map(function (c) { return c.invoice_id || (S.change[c.key] || {}).invoice_id; });
    var theirs = names && [].concat.apply([], names.map(function (n) { return (person(n) || { rows: [] }).rows.map(function (r) { return r.invoice_id; }); }));
    return data.to_update.filter(function (id) { return open.indexOf(id) >= 0 && S.inv[id] && (!theirs || theirs.indexOf(id) >= 0); });
  }
  /* what is true of everyone is said once, above the list */
  function everyone(test) { return data.people.length > 1 && data.people.every(test); }
  function unaddressed(p) { return !!p.problem && /address/i.test(p.problem) && !p.person.email; }
  /* the small notes on a closed row: [icon, words, tone] */
  function notes(p) {
    var n = p.person.name, out = [], again = already(p), held = !on(p.rows).length && p.rows.filter(function (r) { return r.held && r.warning; })[0];
    if (failed.some(function (f) { return f.name === n; })) out.push(['warning', 'Not opened', 'warning']);
    if (p.problem && !everyone(unaddressed)) out.push(['warning', unaddressed(p) ? 'No email address' : p.problem.replace(/\.$/, ''), 'warning']);
    if (again) out.push(['history', again, 'warning']);
    if (behind([n]).length && !everyone(function (x) { return behind([x.person.name]).length > 0; })) out.push(['refresh', 'Update the tracker first', 'info']);
    if (held) out.push(['info', held.warning, '']);
    return out;
  }

  /* ---------- pieces ---------- */
  function warn(t) { return h`<p class="am-warn">${AP.icon('warning')}<span>${t}</span></p>`; }
  function field(id, name, text, type, value) { return h`<div class="s4-text-field"><input id="${id}-${name}" name="${name}" type="${type || 'text'}" autocomplete="off" spellcheck="false" value="${value || ''}"><label for="${id}-${name}">${text}</label></div>`; }
  function form(p, kind) {
    var n = p.person.name, id = 'row-' + kind;
    return h`<form class="am-rem-form" data-person="${n}" data-what="${kind}" data-draft="${kind}|${n}" novalidate>${kind === 'email' ? field(id, 'email', n + '’s Email', 'email', p.person.email) : h`${field(id, 'manager', n + '’s Manager', '', p.person.manager)}${field(id, 'manager_email', 'Manager’s Email', 'email', p.person.manager_email)}`}
      <button class="s4-button" data-variant="text" data-color="neutral" type="button" data-form-close>Cancel</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="submit">Save</button></form>`;
  }
  function tickbox(r, label) { return h`<label class="s4-checkbox"><input type="checkbox" data-k="r:${r.id}" data-tick="${r.id}" aria-label="${label}"><span class="s4-checkbox-box"></span></label>`; }
  function age(n) { return n == null ? '' : h`<span class="am-age" data-late="${n > 30}">${n}</span>`; }
  function pos(r) {
    if (!r.pos.length) return h`<span class="am-muted">None</span>`;
    return h`${r.pos.slice(0, 2).map(function (n) { return h`<span class="am-po">${AP.link('order', n, n)}</span>`; })}${r.pos.length > 2 ? h`<span class="am-muted" data-tooltip="${r.pos.slice(2).join(', ')}">${r.pos.length - 2} More</span>` : r.partly ? h`<small>Covers part</small>` : ''}`;
  }
  /* what a part of a shared invoice is made of, as the email's table says it */
  function partLines(r) {
    var x = share(r); if (!x) return '';
    var a = x.p, m = function (n) { return AP.money(n, x.s.currency); };
    return h`<tr class="am-rem-more" data-row="${r.id}"><td></td><td colspan="7"><span class="am-muted">${x.s.period ? x.s.period + ': ' : ''}${a.lines.map(function (l, k) { return h`${k ? ', ' : ''}${l.item} ${m(l.amount)}${l.page ? ' (page ' + l.page + ')' : ''}`; })}. GR in SAP ${a.existing_gr ? m(a.existing_gr) : 'none'}, GR to post <b>${m(a.to_post)}</b>.</span></td></tr>`;
  }
  function said(r) {
    var x = r.id !== r.invoice_id && share(r), short = x && x.p.short > 0 ? 'New PO needed: this one is ' + AP.money(x.p.short, x.s.currency) + ' short.' : '';
    var own = x ? x.p.notes.filter(function (n) { return !short || !/new P[OR]|nothing left|short/i.test(n); }) : [];
    var list = [r.warning, short].concat(own, !r.file_id && r.missing !== 'PA' ? 'No PDF was found, so none is attached.' : '').filter(Boolean);
    return h`${list.map(warn)}${r.notes ? h`<p class="am-muted">${r.notes}</p>` : ''}${AP.proof.noted(r.pos, invoice(r).vendor_id, invoice(r).vendor).map(function (n) { return h`<p class="am-muted">${n.about === 'vendor' ? '' : n.about + ' ' + n.ref + ': '}${n.text}</p>`; })}`;
  }
  function invoiceRow(r, box) {
    var who = r.assigned ? h`<p class="am-muted">Assigned by you. <button class="am-link" type="button" data-unassign="${r.id}">Unassign</button></p>` : !box ? h`<button class="s4-button am-rem-assign" data-variant="tonal" data-color="neutral" data-size="xs" type="button" data-assign="${r.id}">Assign Person</button>` : '';
    var i = invoice(r), text = what(r);
    return h`<tr class="am-rem-row" data-row="${r.id}"><td>${box ? tickbox(r, i.vendor + ', invoice ' + i.number + (r.id === r.invoice_id ? '' : ', ' + text)) : ''}</td>
      <td><span class="am-cut">${i.vendor}</span>${text ? h`<small class="am-cut">${text}</small>` : ''}</td>
      <td><button class="am-link" type="button" data-k="i:${r.id}" data-page-open="invoice" data-page-id="${r.invoice_id}">${i.number}</button></td>
      <td>${NEEDS[r.missing] || r.missing}</td><td>${pos(r)}</td><td class="s4-num">${AP.money(r.amount, r.currency)}</td><td class="s4-num">${age(r.days)}</td>
      <td class="am-rem-note">${said(r)}${who}</td></tr>${partLines(r)}${box ? '' : h`<tr class="am-slot"><td colspan="8"><div data-slot="${'assign ' + r.id}"></div></td></tr>`}`;
  }
  function invoiceTable(list, box, label) {
    return h`<div class="s4-table-wrap" data-layout="scroll"><table class="s4-table am-rem-table" aria-label="${label}"><colgroup><col data-c="tick"><col data-c="vendor"><col data-c="number"><col data-c="needs"><col data-c="po"><col data-c="amount"><col data-c="days"><col></colgroup>
      <thead><tr><th scope="col"><span class="s4-visually-hidden">Include</span></th><th scope="col">Vendor</th><th scope="col">Invoice #</th><th scope="col">Needs</th><th scope="col">PR/PO</th><th scope="col" class="s4-num">Amount</th><th scope="col" class="s4-num">Days</th><th scope="col">Note</th></tr></thead>
      <tbody>${list.map(function (r) { return invoiceRow(r, box); })}</tbody></table></div>`;
  }
  function editing(p, kind) { return !!edit && edit.name === p.person.name && edit.what === kind; }
  function fix(p, kind, text) { return h`<button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-k="${kind}:${p.person.name}" data-fix="${kind}" data-name="${p.person.name}" aria-expanded="${editing(p, kind)}">${text}</button>`; }

  /* ---------- a person: the row, and what it opens to. What a tick changes is not in these: patch() sets it ---------- */
  function topHtml(p) {
    var n = p.person.name;
    return h`<label class="s4-checkbox"><input type="checkbox" data-k="p:${n}" data-all="${n}" aria-label="Every invoice of ${n}"><span class="s4-checkbox-box"></span></label>
      <button class="am-per-name" type="button" data-k="t:${n}" data-toggle="${n}" aria-expanded="false"><b class="am-cut">${n}</b></button>
      <span class="am-per-notes" data-part="notes"></span><span class="am-per-count" data-part="count"></span><span data-part="owes"></span>
      <span class="am-per-total" data-part="total"></span><span class="am-per-days" data-part="days"></span><span class="am-per-chevron" aria-hidden="true">${AP.icon('chevron-down')}</span>`;
  }
  function bodyHtml(p) {
    var d = p.person, n = d.name, s = data.settings, t = told[n] || {}, bad = failed.filter(function (f) { return f.name === n; })[0];
    return h`<div class="am-per-head"><dl class="am-rem-to"><div><dt>To</dt><dd>${d.email || 'No address yet'} ${fix(p, 'email', d.email ? 'Change' : 'Add Email')}</dd></div>${s.cc ? h`<div><dt>CC</dt><dd>${s.cc}</dd></div>` : ''}${s.sender ? h`<div><dt>From</dt><dd>${s.sender}</dd></div>` : ''}</dl>
        ${manager(p) ? h`<span class="am-per-cc"><label class="s4-switch"><input type="checkbox" role="switch" data-k="c:${n}" data-cc="${n}"><span class="s4-switch-track"><span class="s4-switch-handle"></span></span><span>CC Manager, ${manager(p)}</span></label>${fix(p, 'manager', 'Change')}</span>` : fix(p, 'manager', 'Add Manager')}</div>
      ${edit && edit.name === n ? form(p, edit.what) : ''}
      ${p.problem && !unaddressed(p) ? warn(p.problem + ' This is required to open the message.') : ''}
      ${bad ? warn('Not opened: ' + bad.message) : ''}${(t.warnings || []).map(warn)}
      ${t.copied ? h`<p class="am-muted" role="status">Copied. Paste it into a new message and send it there.</p>` : ''}
      ${invoiceTable(p.rows, true, 'Invoices of ' + n)}
      <div class="am-per-acts"><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-k="y:${n}" data-copy="${n}">${AP.icon('copy')}Copy Email</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-k="o:${n}" data-one="${n}">${AP.icon('mail')}Open This Email</button></div>`;
  }
  var CHECK = ' check';
  function cardOf(key) { return Array.prototype.filter.call(people.children, function (c) { return c.dataset.name === key; })[0]; }
  function card(key) {
    var c = document.createElement('div'); c.className = 'am-per'; c.dataset.name = key;
    c.innerHTML = '<div class="am-per-top"></div><div class="am-per-body" hidden></div>';
    return c;
  }
  /* keep the keyboard where it was when a piece is drawn again, and what was half written */
  function keeping(box, html) {
    var a = document.activeElement, inside = box.contains(a), key = inside && a.dataset.k, name = inside && a.name;
    if (!AP.draw(box, html)) return false;
    var f = box.querySelector('form[data-draft]'), d = f && drafts[f.dataset.draft];
    if (d) Object.keys(d).forEach(function (k) { if (f.elements[k]) f.elements[k].value = d[k]; });
    if (inside && document.activeElement !== a) { var to = key ? at(box, key) : name && box.querySelector('form [name="' + name + '"]'); if (to) to.focus({ preventScroll: true }); }
    return true;
  }
  function at(box, key) { return Array.prototype.filter.call(box.querySelectorAll('[data-k]'), function (x) { return x.dataset.k === key; })[0]; }
  function isOpen(key) { return !!opened[key] || !!peek[key]; }
  function text(el, words) { if (el.textContent !== words) el.textContent = words; }
  function half(box, list) { var n = on(list).length; box.checked = !!list.length && n === list.length; box.indeterminate = n > 0 && n < list.length; }
  /* the search: a person's name brings all of their invoices, else only the rows that match */
  /* who: the person, or for an invoice in nobody's reminder whoever the tracker names */
  function found(r, who, hit) { var i = S.inv[r.invoice_id] || {}; return hit([who || i.requestor, i.vendor, i.number, i.description, r.pos.join(' '), r.notes, r.amount == null ? '' : AP.plain(r.amount)].join(' ')); }
  function shownRows(p) { var hit = AP.matcher(find.value), n = p.person.name; return hit(n) ? p.rows : p.rows.filter(function (r) { return found(r, n, hit); }); }

  /* everything a tick changes, set in place so Orion's movement plays */
  function patch(c) {
    var p = person(c.dataset.name), body = c.lastChild;
    if (p) {
      var mine = on(p.rows), top = c.firstChild, part = function (n) { return top.querySelector('[data-part="' + n + '"]'); };
      var days = Math.max.apply(null, (mine.length ? mine : p.rows).map(function (r) { return r.days || 0; }).concat(0));
      half(top.querySelector('[data-all]'), shownRows(p));
      c.dataset.off = String(!mine.length);
      text(part('count'), mine.length + ' of ' + p.rows.length + ' selected'); text(part('owes'), owes(mine)); text(part('total'), total(mine));
      text(part('days'), days ? AP.n(days, 'day') : ''); part('days').dataset.late = days > 30;
      AP.draw(part('notes'), h`${notes(p).map(function (x) { return h`<span class="am-note-pill" data-tone="${x[2]}">${AP.icon(x[0])}<span class="am-cut">${x[1]}</span></span>`; })}`);
    }
    if (body.hidden) return;
    var list = p ? p.rows : data.check;
    list.forEach(function (r) {
      body.querySelectorAll('[data-row]').forEach(function (tr) { if (tr.dataset.row === r.id) tr.dataset.on = p ? r.on : true; });
      body.querySelectorAll('[data-tick]').forEach(function (b) { if (b.dataset.tick === r.id) b.checked = r.on; });
    });
    var show = p ? shownRows(p) : list.filter(function (r) { return found(r, '', AP.matcher(find.value)); });
    body.querySelectorAll('[data-row]').forEach(function (tr) { tr.hidden = !show.some(function (r) { return r.id === tr.dataset.row; }); });
    if (!p) return;
    var sw = body.querySelector('[data-cc]'); if (sw) sw.checked = copies(p);
    var one = body.querySelector('[data-one]');
    one.setAttribute('aria-disabled', String(!sendable(p) || !!busy));
  }
  function drawBody(c) {
    var key = c.dataset.name, p = person(key);
    if (!p) AP.picker.keep();
    keeping(c.lastChild, p ? bodyHtml(p) : h`${invoiceTable(data.check, false, 'Invoices to review')}`);
    if (!p) AP.picker.put(people);
  }
  /* only what changed is drawn again, so the scroll position, the focus and a half-written address stay */
  function drawList() {
    var top = scroll.scrollTop, hit = AP.matcher(find.value), want = [];
    data.people.forEach(function (p) { var list = shownRows(p); if (list.length) want.push({ key: p.person.name, p: p, peek: !!find.value && !hit(p.person.name) }); });
    var check = data.check.filter(function (r) { return found(r, '', hit); });
    if (check.length) want.push({ key: CHECK, p: null, peek: !!find.value });
    var have = {}; Array.prototype.forEach.call(people.children, function (c) { have[c.dataset.name] = c; });
    peek = {};
    want.forEach(function (w, n) {
      var c = have[w.key] || card(w.key); delete have[w.key];
      if (people.children[n] !== c) people.insertBefore(c, people.children[n] || null);
      if (w.peek) peek[w.key] = true;
      if (w.p) keeping(c.firstChild, topHtml(w.p));
      else AP.draw(c.firstChild, h`<span class="am-per-icon" aria-hidden="true">${AP.icon('visible')}</span><button class="am-per-name" type="button" data-k="t:check" data-toggle="${CHECK}" aria-expanded="false"><b>Needs Review</b></button><span class="am-per-notes am-muted">${AP.n(data.check.length, 'invoice')}, not in any reminder</span><span></span><span></span><span></span><span></span><span class="am-per-chevron" aria-hidden="true">${AP.icon('chevron-down')}</span>`);
      var open = isOpen(w.key), body = c.lastChild;
      if (open) { body.hidden = false; drawBody(c); } else if (!c.dataset.closing) body.hidden = true;
      c.toggleAttribute('data-open', open);
      c.firstChild.querySelector('[data-toggle]').setAttribute('aria-expanded', open);
      patch(c);
    });
    Object.keys(have).forEach(function (k) { have[k].remove(); });
    scroll.scrollTop = top;
  }
  function toggle(key, want) {
    var c = cardOf(key); if (!c) return;
    var open = want == null ? !isOpen(key) : want; if (open === isOpen(key)) return;
    var body = c.lastChild;
    if (open) opened[key] = true; else { delete opened[key]; delete peek[key]; }
    c.toggleAttribute('data-open', open); c.firstChild.querySelector('[data-toggle]').setAttribute('aria-expanded', open);
    if (open) { delete c.dataset.closing; body.hidden = false; drawBody(c); patch(c); S4.transition.reveal(body, { open: true }).then(function () { S4.transition.restore(body); body.style.overflow = ''; }); }
    else { c.dataset.closing = '1'; S4.transition.reveal(body, { open: false }).then(function (done) { if (done) { body.hidden = true; delete c.dataset.closing; S4.transition.restore(body); } }); }
    expandWord();
  }
  function keys() { return Array.prototype.map.call(people.children, function (c) { return c.dataset.name; }); }
  function expandWord() { var all = keys(); $('rem-expand').textContent = all.length && all.every(isOpen) ? 'Collapse All' : 'Expand All'; $('rem-expand').hidden = !all.length; }

  /* ---------- the title bar: how many, and the one button ---------- */
  function barWords() {
    var who = ticked(), can = who.filter(sendable).length, ids = {};
    who.forEach(function (p) { on(p.rows).forEach(function (r) { ids[r.invoice_id] = true; }); });
    return { note: data ? AP.n(who.length, 'person', 'people') + ', ' + AP.n(Object.keys(ids).length, 'invoice') : '', can: can,
      label: busy ? 'Opening ' + Math.min(busy.done + 1, busy.total) + ' of ' + busy.total + '…' : can ? 'Open ' + can + ' in Outlook' : 'Open in Outlook' };
  }
  function barHtml() {
    var w = barWords();
    return { note: h`${w.note}`, actions: h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="rem-text">${AP.icon('edit')}Email Text</button><button class="s4-button" type="button" id="rem-open-all" aria-disabled="${!w.can || !!busy}">${AP.icon('mail')}<span data-label>${w.label}</span></button>` };
  }
  /* the button stays the same element, so it keeps the keyboard while its number changes */
  function bar() {
    var b = $('rem-open-all');
    if (b) {
      var w = barWords(); b.setAttribute('aria-disabled', String(!w.can || !!busy)); text(b.querySelector('[data-label]'), w.label);
      $('bar-actions')._apHtml = String(barHtml().actions);
    }
    AP.bar.draw();
  }
  AP.bar('reminders', barHtml);

  function options() {
    var s = data.settings, pa = s.pending_approval ? rows().filter(function (r) { return r.missing === 'PA'; }).length : data.left_out, d = s.gr_deadline_day;
    $('rem-pa').checked = s.pending_approval;
    text($('rem-pa-count'), pa ? String(pa) : '');
    text($('rem-deadline'), 'GR Deadline: ' + (!d ? 'Off' : AP.month(S.today).slice(0, 3) + ' ' + d + (d < +S.today.slice(8, 10) ? ', passed' : '')));
  }
  function counts() {
    var all = [].concat.apply([], (data ? data.people : []).map(shownRows));
    half($('rem-all'), all); $('rem-all').disabled = !all.length;
    bar(); AP.emit('reminders');
  }
  function drawBehind() {
    var ids = behind(), n = ids.length, blank = everyone(unaddressed);
    $('rem-behind').hidden = !n && !blank;
    AP.draw($('rem-behind'), h`${blank ? h`<div class="am-rem-behind" data-tone="warning">${AP.icon('warning')}<span class="am-grow">No email addresses have been added. They are required to open the emails.</span><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" id="rem-blank-open">Add Email Addresses</button></div>` : ''}${n ? h`<div class="am-rem-behind">${AP.icon('refresh')}<span class="am-grow">SAP is ahead of the tracker for ${AP.n(n, 'invoice')}. Update the tracker first.</span><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" id="rem-behind-open">Show in Today</button></div>` : ''}`);
  }
  function drawResult() {
    var el = $('rem-result'); el.hidden = !failed.length;
    AP.draw(el, failed.length ? h`<div class="am-rem-behind" data-tone="warning">${AP.icon('warning')}<div class="am-grow"><b>${AP.n(failed.length, 'email')} not opened</b>${failed.map(function (f) { return h`<p>${f.name}: ${f.message}</p>`; })}</div><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" id="rem-result-close">Close</button></div>` : h``);
  }
  function render() {
    if (!S.snap) return;
    var empty = !data || !(data.people.length || data.check.length), none = $('rem-none');
    if (data) { options(); drawList(); drawBehind(); drawResult(); counts(); }
    var tell = data ? data.warnings : [];
    $('rem-warnings').hidden = !tell.length; AP.draw($('rem-warnings'), h`${tell.map(warn)}`);
    scroll.hidden = !people.children.length; none.hidden = !scroll.hidden;
    AP.draw(none, !data ? error ? AP.empty('warning', 'Reminders Could Not Be Read', error, h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="rem-again">Try Again</button>`) : h``
      : empty ? AP.empty('check', 'No Reminders Due', 'No pending invoice is missing a PO or a GR.') : AP.empty('search', 'No Results', 'Try a different search.'));
    expandWord();
  }

  /* ---------- ticks: on screen at once, put back when they could not be saved ---------- */
  function ticksChanged() { Array.prototype.forEach.call(people.children, patch); counts(); }
  function tick(ids, to) {
    var was = {}, mine = { on: to };
    rows().forEach(function (r) { if (ids.indexOf(r.id) >= 0 && r.on !== to) { was[r.id] = r.on; saving[r.id] = mine; r.on = to; } });
    var moved = Object.keys(was); ticksChanged();
    if (!moved.length) return;
    ask(AP.api.set_ticks(moved, to)).then(function (r) {
      var bad = AP.isError(r), back = moved.filter(function (id) { if (saving[id] !== mine) return false; delete saving[id]; return bad; });
      if (!bad) return;
      rows().forEach(function (x) { if (back.indexOf(x.id) >= 0) x.on = was[x.id]; });
      ticksChanged();
      AP.say('Not saved, so the ' + (moved.length === 1 ? 'tick is' : 'ticks are') + ' back as before. ' + r.error.message);
    });
  }
  /* a box for many: ticks what would be ticked by itself (not what the rules hold back), and clears everything once that
     is done already */
  function all(list) {
    var usual = list.filter(function (r) { return !r.held; }); if (!usual.length) usual = list;
    var done = usual.every(function (r) { return r.on; });
    tick((done ? list : usual).map(function (r) { return r.id; }), !done);
  }
  var BOXES = '[data-tick], [data-all]';
  function visibleBoxes(which) { return Array.prototype.filter.call(people.querySelectorAll(which), function (x) { return x.getClientRects().length; }); }
  $('rem-all').addEventListener('click', function () { all([].concat.apply([], data.people.map(shownRows))); counts(); });
  /* an invoice with nobody, or several people, to ask: a person says who */
  function assign(id) {
    AP.picker.open(people, { key: 'assign ' + id, label: 'Find a person',
      from: function () {
        var seen = {}; data.directory.concat(data.people.map(function (p) { return p.person; })).forEach(function (p) { if (p.name) seen[p.name] = seen[p.name] || p; });
        S.snap.invoices.forEach(function (i) { var n = i.requestor; if (n && n.length > 3 && !/[,;\/&+]| and /i.test(n) && !seen[n]) seen[n] = { name: n }; });
        return Object.keys(seen).sort().map(function (n) { return { id: n, title: n, text: seen[n].email || '' }; });
      },
      pick: function (name) { give(id, name); } });
  }
  function give(id, name) {
    AP.api.assign_reminder(id, name).then(function (r) {
      if (AP.isError(r)) return AP.say(r.error.message);
      data = r.reminders; if (name) opened[name] = true; render();
      if (r.act) AP.say(name ? 'Assigned to ' + name : 'Unassigned', 'Undo', function () { S.undo(r.act); });
    });
  }
  people.addEventListener('click', function (e) {
    var b = e.target.closest('[data-assign], [data-unassign]'); if (!b) return;
    if (b.dataset.assign) assign(b.dataset.assign); else give(b.dataset.unassign, '');
  });
  people.addEventListener('mousedown', function (e) { if (e.shiftKey && e.target.closest('.s4-checkbox')) e.preventDefault(); });
  people.addEventListener('click', function (e) {
    var b = e.target;
    if (b.matches(BOXES)) {
      b.focus({ preventScroll: true });                             /* Shift+click selects a range, and so did not move the focus */
      if (b.dataset.all) return all(shownRows(person(b.dataset.all)));
      var list = visibleBoxes('[data-tick]').map(function (x) { return x.dataset.tick; }), here = list.indexOf(b.dataset.tick), from = e.shiftKey && last ? list.indexOf(last) : -1;
      last = b.dataset.tick;
      return tick(from >= 0 ? list.slice(Math.min(here, from), Math.max(here, from) + 1) : [last], b.checked);
    }
    var top = e.target.closest('.am-per-top');
    if (top && !e.target.closest('.s4-checkbox')) toggle(top.parentNode.dataset.name);
  });
  people.addEventListener('change', function (e) {
    var n = e.target.dataset.cc; if (!n) return;
    cc[n] = e.target.checked;
  });
  /* Up and Down go from box to box and name to name; Space is the box's own */
  people.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    var which = e.target.matches(BOXES) ? BOXES : e.target.matches('[data-toggle]') ? '[data-toggle]' : ''; if (!which) return;
    var list = visibleBoxes(which), to = list[list.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1)];
    e.preventDefault(); if (to) { to.focus({ preventScroll: true }); AP.reveal(to.closest('tr, .am-per-top')); }
  });
  /* words that did not fit show in full on hover */
  document.addEventListener('mouseover', function (e) {
    var c = e.target.closest && e.target.closest('.am-cut'); if (!c || !c.closest('.am-rem')) return;
    if (c.scrollWidth > c.clientWidth) c.dataset.tooltip = c.textContent; else delete c.dataset.tooltip;
  }, true);
  find.addEventListener('input', render);
  $('rem-expand').addEventListener('click', function () {
    var list = keys(), open = !list.every(isOpen);
    list.forEach(function (k) { toggle(k, open); });
  });
  $('rem-pa').addEventListener('change', function (e) { setting({ pending_approval: e.target.checked }); });
  $('rem-deadline').addEventListener('click', function () { AP.settings.show('reminders'); });

  function setting(change) {
    var going = send(change); options();
    return going.then(function (r) {
      if (!AP.isError(r)) return true;
      options(); fillSettings(); AP.say(r.error.message);
    });
  }

  /* ---------- opening in Outlook ---------- */
  function redraw() { render(); }
  function ccFor(names) { var out = {}; names.forEach(function (n) { out[n] = copies(person(n)); }); return out; }
  /* go() once everything is saved. When something was not, nobody gets an email that says something else than the list */
  function saved(go) {
    flush();
    Promise.all(flying).then(function (all) {
      /* also one that failed a moment ago, while the question before this was open */
      if (!all.some(AP.isError) && Date.now() - failedAt > 5000) return go();
      failedAt = 0; busy = null; redraw(); AP.say('A change was not saved, so no email was opened. Check the list, then try again.');
    });
  }
  function openAll(names) {
    if (busy || !names.length) return;
    busy = { done: 0, total: names.length }; failed = []; told = {}; redraw();
    saved(function () { ask(AP.api.open_reminders(names, ccFor(names)), true).then(function (r) {
      busy = null;
      if (AP.isError(r)) { redraw(); return AP.say(r.error.message); }
      failed = r.failed; Object.keys(r.warnings).forEach(function (n) { told[n] = { warnings: r.warnings[n] }; });
      redraw();
      var k = r.opened.length, noted = Object.keys(r.warnings).length;
      if (k) AP.say('Opened ' + AP.n(k, 'email') + ' in Outlook' + (noted ? '. ' + AP.n(noted, 'person has', 'people have') + ' a note: open their row.' : ''));
      S.readActs();
    }); });
  }
  function openOne(name) {
    if (busy) return;
    busy = { done: 0, total: 1 }; failed = failed.filter(function (f) { return f.name !== name; }); redraw();
    saved(function () { ask(AP.api.open_reminder(name, copies(person(name))), true).then(function (r) {
      busy = null;
      if (AP.isError(r)) { failed.push({ name: name, message: r.error.message }); redraw(); return AP.say(r.error.message); }
      told[name] = { warnings: r.warnings }; redraw();
      AP.say('Opened the email for ' + name + ' in Outlook'); S.readActs();
    }); });
  }
  AP.on('reminder_progress', function (p) { if (busy) { busy.done = p.done; bar(); } });
  /* once for the same invoices; the line above the list stays */
  var shownOnce = {}, onward = null;
  function start(names, button, go) {
    var ids = behind(names);
    if (!ids.some(function (id) { return !shownOnce[id]; })) return go();
    ids.forEach(function (id) { shownOnce[id] = true; });
    onward = { go: go, first: ids[0] };
    $('behind').querySelector('[data-close="go-on"]').textContent = 'Open Anyway';
    AP.draw($('behind-text'), h`<p>SAP is ahead of the tracker for ${AP.n(ids.length, 'invoice')}:</p><ul class="am-behind">${ids.slice(0, 5).map(function (id) {
      var i = S.inv[id]; return h`<li><b>${i.vendor}</b> ${i.number}<span>${S.snap.changes.filter(function (c) { return c.invoice_id === id && c.sure && !S.isTax(c.field); }).map(function (c) { return c.field + ' to ' + c.to; }).join(', ')}</span></li>`;
    })}</ul>${ids.length > 5 ? h`<p>And ${ids.length - 5} more.</p>` : ''}`);
    S4.dialog.open('behind', { anchor: button });
  }
  $('behind').addEventListener('s4-close', function (e) {
    var to = onward, v = e.detail && e.detail.value; onward = null; if (!to) return;
    if (v === 'today') AP.today.open(to.first); else if (v === 'go-on') to.go();
  });

  /* ---------- an address or a manager, added where it is missing ---------- */
  function address(v, several) { return !v || (several ? v.split(/\s*;\s*/).filter(Boolean) : [v]).every(function (x) { return /^[^\s@;,]+@[^\s@;,]+\.[^\s@;,]+$/.test(x); }); }
  function good(input, need, several) {
    var v = input.value.trim(), ok = v ? address(v, several) : !need, box = input.closest('.s4-text-field');
    if (ok) box.removeAttribute('data-error'); else box.dataset.error = v ? 'This does not look like an email address.' : 'Enter an email address.';
    return ok;
  }
  function problem(r) { if (AP.isError(r)) AP.say(r.error.message); }
  function openForm(name, kind) {
    edit = edit && edit.name === name && edit.what === kind ? null : { name: name, what: kind }; drawList();
    var f = edit && people.querySelector('.am-rem-form input'); if (f) f.focus({ preventScroll: true });
  }
  function closeForm() {
    var e = edit; if (!e) return; delete drafts[e.what + '|' + e.name]; edit = null; drawList();
    var b = at(people, e.what + ':' + e.name); if (b) b.focus({ preventScroll: true });
  }
  document.addEventListener('input', function (e) { var f = e.target.closest('form[data-draft]'); if (f) (drafts[f.dataset.draft] = drafts[f.dataset.draft] || {})[e.target.name] = e.target.value; });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && edit && e.target.closest('.am-rem-form')) { e.preventDefault(); closeForm(); } });
  document.addEventListener('submit', function (e) {
    var f = e.target.closest('.am-rem-form'); if (!f) return; e.preventDefault();
    var was = person(f.dataset.person).person, next = Object.assign({}, was), mail = f.elements.email || f.elements.manager_email, name = was.name, kind = f.dataset.what, go = f.querySelector('[type="submit"]');
    if (!good(mail, true)) return mail.focus();
    Array.prototype.forEach.call(f.querySelectorAll('input'), function (i) { next[i.name] = i.value.trim(); });
    go.disabled = true;
    /* the name the tracker writes is the key: a person without a line in the directory gets one */
    var known = data.directory.some(function (d) { return d.name.toLowerCase() === name.toLowerCase(); });
    var before = cc[name]; if (kind === 'manager') cc[name] = true;                    /* a manager added from here is wanted on this message */
    var shut = edit; edit = null;
    ask(AP.api.save_person(next, known ? name : '')).then(function (r) {
      if (AP.isError(r)) { cc[name] = before; if (before == null) delete cc[name]; edit = shut; go.disabled = false; return AP.say(r.error.message); }
      delete drafts[f.dataset.draft];
      var b = at(people, kind + ':' + name); if (b) b.focus({ preventScroll: true });
      AP.say(name + ' saved', 'Undo', function () { delete cc[name]; ask(known ? AP.api.save_person(was, name) : AP.api.remove_person(name)).then(problem); });
    });
  });

  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b || b.disabled || b.getAttribute('aria-disabled') === 'true') return;
    if (b.id === 'rem-again') return void load();
    if (!data) return;
    if (b.dataset.fix) openForm(b.dataset.name, b.dataset.fix);
    else if ('formClose' in b.dataset) closeForm();
    else if (b.id === 'rem-text') AP.settings.show('email');
    else if (b.id === 'rem-people-page' || b.id === 'rem-blank-open') { AP.open('directory'); }
    else if (b.id === 'rem-open-all') { var names = ticked().filter(sendable).map(function (p) { return p.person.name; }); start(names, b, function () { openAll(names); }); }
    else if (b.dataset.one) start([b.dataset.one], b, function () { openOne(b.dataset.one); });
    else if (b.id === 'rem-behind-open') AP.today.open(behind()[0]);
    else if (b.id === 'rem-result-close') { failed = []; render(); }
    else if (b.dataset.copy) {
      var n = b.dataset.copy;
      AP.api.reminder_message(n, copies(person(n))).then(function (m) {
        if (AP.isError(m)) return AP.say(m.error.message);
        m = m.message; return AP.toClipboard(m.text, { html: m.html }).then(function (ok) { if (!ok) return; told[n] = Object.assign({ warnings: [] }, told[n], { copied: true }); AP.say('Message for ' + n + ' copied'); render(); });
      });
    }
  });

  /* ---------- the directory ---------- */
  var page = document.querySelector('[data-page="directory"]'), dirFind = $('dir-find'), order = [], body = $('dir-rows');
  function cell(d, k, text) {
    return h`<td data-empty="${k === 'email' && !d.email}"><div class="s4-inline-edit" data-field="${k}" data-undo-text="${d.name}’s ${text} changed"><input aria-label="${d.name}’s ${text}" value="${d[k]}" placeholder="${k === 'email' ? 'No Email Address' : k === 'manager' ? 'Add Manager' : d.manager ? 'Add Email' : ''}" autocomplete="off" spellcheck="false" ${k === 'name' ? h`required` : ''}></div></td>`;
  }
  function dirHtml() {
    var hit = AP.matcher(dirFind.value);
    return h`${order.map(entry).filter(function (d) { return d && hit([d.name, d.email, d.manager, d.manager_email].join(' ')); }).map(function (d) {
      return h`<tr data-name="${d.name}">${cell(d, 'name', 'name')}${cell(d, 'email', 'email')}${cell(d, 'manager', 'manager')}${cell(d, 'manager_email', 'manager’s email')}<td><label class="s4-switch"><input type="checkbox" role="switch" data-always ${d.cc_manager ? h`checked` : ''} ${d.manager_email || d.manager ? '' : h`disabled`} aria-label="Always copy ${d.name}’s manager"><span class="s4-switch-track"><span class="s4-switch-handle"></span></span></label></td>
        <td><button class="s4-icon-button" type="button" data-remove aria-label="Remove ${d.name}" data-tooltip="Remove">${AP.icon('delete')}</button></td></tr>`; })}`;
  }
  function row(n) { return Array.prototype.filter.call(body.rows, function (r) { return r.dataset.name === n; })[0]; }
  function entry(n) { return data.directory.filter(function (d) { return d.name === n; })[0]; }
  /* names keep their place while the page is open, so a changed name does not jump away with its Undo */
  function renderDirectory(force) {
    if (!data || (page.hidden && !force)) return;
    order = order.filter(entry);
    data.directory.map(function (d) { return d.name; }).forEach(function (n) { if (order.indexOf(n) < 0) { var k = order.findIndex(function (o) { return o.localeCompare(n) > 0; }); order.splice(k < 0 ? order.length : k, 0, n); } });
    /* never under a cursor: the table catches up when the field is left */
    var a = document.activeElement, tr = body.contains(a) && a.closest('tr'), n = tr && tr.dataset.name;
    if (!force && tr && a.closest('.s4-inline-edit')) return;
    AP.draw(body, dirHtml());
    if (n && document.activeElement !== a && row(n)) row(n).querySelector(a.matches('[data-always]') ? '[data-always]' : '[data-remove]').focus({ preventScroll: true });
    var none = !body.rows.length; $('dir-wrap').hidden = none; $('dir-none').hidden = !none;
    AP.draw($('dir-none'), dirFind.value ? AP.empty('search', 'No Results', 'Try a different search.') : AP.empty('people', 'No People Added', 'Add people by hand, or import the directory from your reminder workbook.'));
  }
  /* the page already shows this: the next quiet refresh leaves it, and its Undo, alone */
  function keep() { body._apHtml = String(dirHtml()); }
  /* a field was changed, or its Undo was pressed: Orion puts the old words back and says so with the same event */
  body.addEventListener('s4-change', function (e) {
    var f = e.target.closest('.s4-inline-edit'); if (!f || !e.detail) return;
    var tr = f.closest('tr'), old = tr.dataset.name, d = entry(old), k = f.dataset.field, v = String(e.detail.value || '').trim(), was = d && d[k]; if (!d || v === was) return;
    function back(why) { S4.inlineEdit.set(f, was); setTimeout(function () { AP.say(why); }, 0); }
    if (k === 'name' && entry(v)) return back(v + ' is in the directory already.');
    if (/email/.test(k) && !address(v)) return back('This does not look like an email address, so it was not saved.');
    var before = Object.assign({}, d), next = Object.assign({}, d); next[k] = v; if (!next.manager && !next.manager_email) next.cc_manager = false;
    function put(x) { var from = d.name; Object.assign(d, x); order[order.indexOf(from)] = tr.dataset.name = d.name; var a = tr.querySelector('[data-always]'); a.disabled = !(d.manager || d.manager_email); a.checked = d.cc_manager; f.closest('td').dataset.empty = k === 'email' && !d.email; }
    put(next); keep();
    ask(AP.api.save_person(next, old)).then(function (r) { if (AP.isError(r)) { put(before); back(r.error.message); keep(); } });
  });
  body.addEventListener('change', function (e) {
    var b = e.target, d = b.matches('[data-always]') && entry(b.closest('tr').dataset.name); if (!d) return;
    d.cc_manager = b.checked; delete cc[d.name]; keep();
    ask(AP.api.save_person(Object.assign({}, d), d.name)).then(function (r) { if (AP.isError(r)) { d.cc_manager = b.checked = !b.checked; keep(); AP.say(r.error.message); } });
  });
  body.addEventListener('click', function (e) {
    var b = e.target.closest('[data-remove]'); if (!b) return;
    var tr = b.closest('tr'), d = entry(tr.dataset.name), beside = tr.nextElementSibling || tr.previousElementSibling, to = beside && beside.dataset.name;
    data.directory = data.directory.filter(function (x) { return x !== d; }); renderDirectory(true);
    (to && row(to) ? row(to).querySelector('[data-remove]') : $('dir-add')).focus({ preventScroll: true });
    function restore() { if (!entry(d.name)) data.directory.push(d); renderDirectory(true); }
    ask(AP.api.remove_person(d.name)).then(function (r) {
      if (AP.isError(r)) { restore(); return AP.say(r.error.message); }
      AP.say(d.name + ' removed', 'Undo', function () { ask(AP.api.save_person(d, '')).then(problem); });
    });
  });
  function adding(yes) {
    $('dir-form').hidden = !yes; $('dir-add').setAttribute('aria-expanded', yes);
    AP.draw($('dir-form'), yes ? h`<form class="s4-pane am-dir-new" novalidate aria-label="New person"><div class="am-dir-fields">${field('new', 'name', 'Name')}${field('new', 'email', 'Email', 'email')}${field('new', 'manager', 'Manager')}${field('new', 'manager_email', 'Manager’s Email', 'email')}</div>
      <div class="am-dir-end"><p class="am-muted am-grow">Write the name as the tracker’s Requestor column does.</p><button class="s4-button" data-variant="text" data-color="neutral" type="button" id="dir-cancel">Cancel</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="submit">Add</button></div></form>` : h``);
    $(yes ? 'new-name' : 'dir-add').focus({ preventScroll: true });
  }
  $('dir-form').addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.preventDefault(); adding(false); } });
  $('dir-form').addEventListener('click', function (e) { if (e.target.closest('#dir-cancel')) adding(false); });
  $('dir-form').addEventListener('submit', function (e) {
    e.preventDefault(); var f = e.target.elements, x = { cc_manager: false }, box = f.name.closest('.s4-text-field');
    ['name', 'email', 'manager', 'manager_email'].forEach(function (k) { x[k] = f[k].value.trim(); });
    if (!x.name || entry(x.name)) { box.dataset.error = x.name ? x.name + ' is in the directory already.' : 'Enter a name.'; return f.name.focus(); }
    box.removeAttribute('data-error');
    if (!good(f.email)) return f.email.focus();
    if (!good(f.manager_email)) return f.manager_email.focus();
    ask(AP.api.save_person(x, '')).then(function (r) {
      if (AP.isError(r)) return AP.say(r.error.message);
      dirFind.value = ''; adding(false); renderDirectory(true); AP.reveal(row(x.name));
      AP.say(x.name + ' added', 'Undo', function () { ask(AP.api.remove_person(x.name)).then(problem); });
    });
  });
  $('dir-add').addEventListener('click', function () { adding($('dir-form').hidden); });
  $('dir-import').addEventListener('click', function () {
    var b = this; b.disabled = true;
    ask(AP.api.import_reminders()).then(function (r) {
      b.disabled = false; if (AP.isError(r)) return AP.say(r.error.message); if (r.cancelled) return;
      AP.draw($('dir-notes'), h`${r.warnings.map(warn)}`); $('dir-notes').hidden = !r.warnings.length;
      var got = [r.people && AP.n(r.people, 'person', 'people'), r.filled && AP.n(r.filled, 'missing detail'), r.sent && AP.n(r.sent, 'earlier reminder')].filter(Boolean);
      AP.say(got.length ? got.join(', ') + ' imported' : 'Nothing new in that workbook');
    });
  });
  dirFind.addEventListener('input', function () { renderDirectory(true); });
  page.addEventListener('s4-open', function (e) { if (e.target !== page) return; dirFind.value = ''; order = []; $('dir-notes').hidden = true; $('dir-form').hidden = true; $('dir-form')._apHtml = null; $('dir-add').setAttribute('aria-expanded', false); renderDirectory(true); });

  /* ---------- Settings: the reminders' own switches, and the email's words ---------- */
  var FIELDS = [
    ['Opening', [['subject', 'Subject', 1], ['greeting', 'Greeting', 1], ['intro', 'Intro'], ['attached', 'Added When Invoices Are Attached']]],
    ['Vendor Setup', [['vendor_heading', 'Heading', 1], ['vendor_request', 'Request']]],
    ['Missing PO', [['po_heading', 'Heading', 1], ['po_request', 'Request'], ['po_partly', 'Added When a PO Covers Only Part'], ['po_more', 'Insufficient PO']]],
    ['Pending Approval', [['pa_heading', 'Heading', 1], ['pa_request', 'Request']]],
    ['Goods Receipts', [['gr_heading', 'Heading', 1], ['gr_request', 'Request'], ['gr_deadline', 'GR Deadline Line']]],
    ['Closing', [['contact', 'Contact Line'], ['contact_people', 'Contact People Line'], ['closing', 'Closing'], ['signature', 'Signature']]]
  ];
  var NAMES = [].concat.apply([], FIELDS.map(function (g) { return g[1].map(function (f) { return f[0]; }); }));
  var HOLES = { FirstName: 'First Name', Name: 'Name', Missing: 'Missing', Summary: 'Summary', InvoiceCount: 'Invoice Count', VendorCount: 'Vendor Setup Count', POCount: 'PO Count', PACount: 'Approval Count', GRCount: 'GR Count', GRDeadline: 'GR Deadline', Contacts: 'Contacts' };
  var typed = {}, lastBox = null, later = 0, shownName = null;
  var grow = window.ResizeObserver ? new ResizeObserver(function (list) {
    /* a box drawn while it is out of sight has no height to take: it takes it once it shows */
    list.forEach(function (x) { var t = x.target, w = Math.round(x.contentRect.width); if (w && t._apWidth !== w) { t._apWidth = w; fit(t); } });
  }) : null;
  function fit(t) { if (t.tagName !== 'TEXTAREA' || !t.offsetWidth) return; t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; }
  function box(f) {
    var id = 'mail-' + f[0];
    return h`<div class="am-mail-field" data-field="${f[0]}"><div class="s4-text-field">${f[2] ? h`<input id="${id}" data-mail="${f[0]}" autocomplete="off">` : h`<textarea id="${id}" data-mail="${f[0]}" rows="1"></textarea>`}<label for="${id}">${f[1]}</label></div>
      <p class="am-warn" data-unknown hidden>${AP.icon('warning')}<span></span></p><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-reset="${f[0]}" aria-label="Original text for ${f[1]}" hidden>${AP.icon('undo')}Default Text</button></div>`;
  }
  function mail(el) {
    AP.draw(el, h`<div class="am-mail" id="am-mail"><section class="s4-pane" aria-label="Reminder Email">
        <div class="am-line"><h2 class="s4-pane-title am-grow">Reminder Email</h2><span class="am-muted" id="mail-saved" role="status"></span><button class="s4-button" data-variant="text" data-color="neutral" type="button" id="mail-reset" aria-disabled="true">${AP.icon('undo')}Restore Default Text</button></div>
        <div class="am-mail-holes" aria-label="Click to insert"><span class="am-muted">Click to insert</span>${Object.keys(HOLES).map(function (k) { return h`<button class="s4-chip" type="button" data-hole="${k}">${HOLES[k]}</button>`; })}</div>
        ${FIELDS.map(function (g) { return h`<h3 class="am-set-title">${g[0]}</h3>${g[1].map(box)}`; })}
        <p class="am-muted">Saved as you type. An empty box leaves its line out.</p></section>
      <section class="s4-pane am-mail-example" aria-label="Example"><h2 class="s4-pane-title">Example</h2><p class="am-muted" id="mail-who"></p><p><b id="mail-subject"></b></p><iframe id="mail-view" sandbox="" title="Example email"></iframe></section></div>`);
    if (grow) el.querySelectorAll('textarea').forEach(function (t) { t._apWidth = 0; grow.observe(t); });
    shownName = null; fillSettings();
  }
  function reminders(el) {
    AP.draw(el, h`<section class="s4-pane am-remset" id="am-remset" aria-label="Reminders"><h2 class="s4-pane-title">Reminders</h2>
      <div class="am-dir-fields">
        <div class="s4-text-field"><input id="set-sender" data-set="sender" type="email" autocomplete="off" spellcheck="false"><label for="set-sender">Send From</label><div class="s4-text-field-supporting">A shared mailbox. Empty: your own.</div></div>
        <div class="s4-text-field"><input id="set-cc" data-set="cc" autocomplete="off" spellcheck="false"><label for="set-cc">Always CC</label><div class="s4-text-field-supporting">On every reminder. Several with ; between them.</div></div>
      </div>
      <div class="am-line"><div class="am-grow"><b>GR Deadline</b><p class="am-muted">A day of this month. The line leaves the email once it has passed.</p></div><span class="s4-text-field s4-number-field" data-inline><input id="set-day" aria-label="Day of the month for the GR deadline" value="${data && data.settings.gr_deadline_day || monthEnd()}" data-min="1" data-max="31"></span><label class="s4-switch"><input type="checkbox" role="switch" id="set-deadline" aria-label="GR deadline"><span class="s4-switch-track"><span class="s4-switch-handle"></span></span></label></div>
      <div class="am-line"><div class="am-grow"><b>Include Pending Approval</b><p class="am-muted">Also remind about POs waiting for approval.</p></div><label class="s4-switch"><input type="checkbox" role="switch" id="set-pa" aria-label="Include Pending Approval"><span class="s4-switch-track"><span class="s4-switch-handle"></span></span></label></div>
      <h3 class="am-set-title">Additional Contacts</h3>
      ${[0, 1].map(function (k) { return h`<div class="am-dir-fields" data-contact="${k}"><div class="s4-text-field"><input id="set-name-${k}" data-contact-name autocomplete="off" spellcheck="false"><label for="set-name-${k}">Name</label></div><div class="s4-text-field"><input id="set-email-${k}" data-contact-email type="email" autocomplete="off" spellcheck="false"><label for="set-email-${k}">Email</label></div></div>`; })}
      <div><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="rem-people-page">${AP.icon('people')}People and Emails</button></div></section>`);
    fillSettings();
  }
  function monthEnd() { return S.today ? new Date(+S.today.slice(0, 4), +S.today.slice(5, 7), 0).getDate() : 28; }
  /* never under a cursor: a field a person is in keeps what they type */
  function put(input, value) { if (input && input !== document.activeElement && input.value !== value) input.value = value; }
  function fillSettings() {
    if (!data) return;
    var s = data.settings;
    if ($('am-remset')) {
      put($('set-sender'), s.sender); put($('set-cc'), s.cc);
      $('set-deadline').checked = !!s.gr_deadline_day; $('set-pa').checked = s.pending_approval;
      if (s.gr_deadline_day) put($('set-day'), String(s.gr_deadline_day));
      [0, 1].forEach(function (k) { var c = s.contacts[k] || { name: '', email: '' }; if (!$('set-name-' + k).closest('[data-contact]').contains(document.activeElement)) { $('set-name-' + k).value = c.name; $('set-email-' + k).value = c.email; } });
    }
    if ($('am-mail')) {
      NAMES.forEach(function (k) { var t = $('mail-' + k); if (!(k in typed)) put(t, s[k]); fit(t); check(t); });
      example();
    }
  }
  function changed() { return NAMES.filter(function (k) { return k !== 'signature' && $('mail-' + k).value.trim() !== data.defaults[k]; }); }
  function check(t) {
    var k = t.dataset.mail, row = t.closest('[data-field]'), unknown = (t.value.match(/\{[^{}]*\}/g) || []).filter(function (x) { return !(x.slice(1, -1) in HOLES); }), p = row.querySelector('[data-unknown]');
    p.hidden = !unknown.length;
    if (unknown.length) p.lastChild.textContent = unknown.join(', ') + (unknown.length > 1 ? ' are not placeholders' : ' is not a placeholder') + ' Confirmed as typed.';
    row.querySelector('[data-reset]').hidden = t.value.trim() === data.defaults[k];
    $('mail-reset').setAttribute('aria-disabled', String(!changed().length));
  }
  /* the words as they are saved, on the first person who has something ticked */
  function example() {
    var p = ticked()[0] || data.people[0];
    if (!p) { $('mail-who').textContent = 'No recipient to preview.'; return; }
    var n = p.person.name, key = JSON.stringify([n, data.settings, p.rows]);
    if (key === shownName) return;
    shownName = key;
    AP.api.reminder_message(n, copies(p)).then(function (r) {
      if (AP.isError(r) || !$('mail-view') || key !== shownName) return;
      $('mail-who').textContent = 'The email to ' + n + ', as it is saved now.';
      $('mail-subject').textContent = r.message.subject;
      $('mail-view').srcdoc = r.message.html;
    });
  }
  var saves = 0;
  function save(change) {
    Object.keys(change).forEach(function (k) { if (change[k].trim() === data.settings[k]) delete change[k]; });
    if (!Object.keys(change).length) return Promise.resolve(true);
    var turn = ++saves;
    return send(change).then(function (r) {
      var saved = $('mail-saved');
      if (AP.isError(r)) {
        Object.keys(change).forEach(function (k) { if (!(k in typed)) typed[k] = change[k]; });   /* the words stay in the box, and the next save tries again */
        AP.say(r.error.message); if (saved) saved.textContent = 'Not saved'; return false; }
      if (saved && turn === saves && !Object.keys(typed).length) saved.textContent = 'Saved';   /* not while newer words still wait */
      return true;
    });
  }
  function flush() { clearTimeout(later); var change = typed; typed = {}; return save(change); }
  /* several boxes at once, with the way back */
  function replace(values, said) {
    var was = {}; Object.keys(values).forEach(function (k) { was[k] = $('mail-' + k).value; });
    function write(x) { Object.keys(x).forEach(function (k) { var t = $('mail-' + k); if (t) { t.value = x[k]; fit(t); check(t); } }); return save(Object.assign({}, x)); }
    flush(); write(values);
    AP.say(said, 'Undo', function () { write(was); });
  }
  var settingsBox = $('settings'), wait = 0, waiting = null;
  /* AP can be closed from the taskbar or with Alt+F4 before the pause after typing is over */
  var quiet = false;
  function now() {
    var box = document.activeElement;
    if (data && box && settingsBox.contains(box) && box.matches('[data-set], [data-contact-name], [data-contact-email]') && box.value !== box.defaultValue
      && (!(box.type === 'email' || box.dataset.set === 'cc') || !box.value.trim() || address(box.value.trim(), box.dataset.set === 'cc'))) { quiet = true; box.dispatchEvent(new Event('change', { bubbles: true })); quiet = false; }
    if (data) flush(); clearTimeout(wait); if (waiting) { var w = waiting; waiting = null; w(); } }
  window.addEventListener('blur', now);
  document.addEventListener('keydown', function (e) { if (e.key === 'Alt') now(); });
  settingsBox.addEventListener('focusin', function (e) { if (e.target.dataset.mail) lastBox = e.target; });
  settingsBox.addEventListener('input', function (e) {
    var t = e.target, k = t.dataset.mail; if (!k) return;
    typed[k] = t.value; check(t); $('mail-saved').textContent = '';
    clearTimeout(later); later = setTimeout(flush, 700);
  });
  settingsBox.addEventListener('mousedown', function (e) { if (e.target.closest('[data-hole]')) e.preventDefault(); });
  settingsBox.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b || !data) return;
    if (b.dataset.hole) {
      var t = lastBox && lastBox.isConnected ? lastBox : null; if (!t) return AP.say('Click in a box first, then on what to insert.');
      t.focus(); t.setRangeText('{' + b.dataset.hole + '}', t.selectionStart, t.selectionEnd, 'end');
      t.dispatchEvent(new Event('input', { bubbles: true }));
    } else if (b.dataset.reset) { var v = {}; v[b.dataset.reset] = data.defaults[b.dataset.reset]; replace(v, 'Default text restored'); }
    else if (b.id === 'mail-reset' && b.getAttribute('aria-disabled') !== 'true') { var all = {}; changed().forEach(function (k) { all[k] = data.defaults[k]; }); replace(all, 'Default text restored'); }
  });
  settingsBox.addEventListener('change', function (e) {
    var t = e.target, s = data && data.settings, key = t.dataset.set, change = {};
    if (!s) return;
    if (t.dataset.mail) return void flush();
    if (t.id === 'set-pa') change.pending_approval = t.checked;
    else if (t.id === 'set-deadline') change.gr_deadline_day = t.checked ? +$('set-day').value || monthEnd() : null;
    else if (key) {
      if (!good(t, false, key === 'cc')) return;
      if (t.value.trim() === s[key]) return; change[key] = t.value.trim();
    } else if ('contactName' in t.dataset || 'contactEmail' in t.dataset) {
      if (t.type === 'email' && !good(t)) return;
      /* a contact counts once it has a name; the email can come later */
      change.contacts = Array.prototype.map.call($('am-remset').querySelectorAll('[data-contact]'), function (r) { return { name: r.querySelector('[data-contact-name]').value.trim(), email: r.querySelector('[data-contact-email]').value.trim() }; }).filter(function (p) { return p.name; });
      if (t.type === 'email' && !t.closest('[data-contact]').querySelector('[data-contact-name]').value.trim()) return;
    } else return;
    var tell = !quiet;
    setting(change).then(function (ok) { if (ok && tell) AP.say('Saved'); });
  });
  /* the day of the month: saved once the steppers rest, and only while the deadline is on */
  settingsBox.addEventListener('s4-change', function (e) {
    var v = e.detail && e.detail.value; if (!data || !e.target.closest('.s4-number-field') || !$('am-remset') || !v || !data.settings.gr_deadline_day || v === data.settings.gr_deadline_day) return;
    clearTimeout(wait); waiting = function () { setting({ gr_deadline_day: v }); }; wait = setTimeout(now, 500);
  });
  /* settings.js is loaded after this file */
  document.addEventListener('DOMContentLoaded', function () {
    AP.settings.add({ id: 'email', label: 'Email Text', icon: 'mail', draw: mail }, 'folder');
    AP.settings.add({ id: 'reminders', label: 'Reminders', icon: 'people', draw: reminders }, 'folder');
  });

  AP.remindersView = {
    ready: function () { return data ? data.people.filter(function (p) { return sendable(p) && !(p.opens || []).some(function (t) { return day(t) === S.today; }); }).length : 0; },
    any: function () { return ticked().length > 0; }, loaded: function () { return !!data; },
    /* one person, opened: from a PO that needs them */
    show: function (name) {
      AP.go('reminders'); find.value = ''; render(); toggle(name, true);
      var c = cardOf(name); if (c) { c.scrollIntoView({ block: 'nearest' }); c.querySelector('[data-toggle]').focus({ preventScroll: true }); }
    },
    directory: function () { AP.open('directory'); }
  };
  AP.on('data', function () { if (data) render(); load(); });
})();
