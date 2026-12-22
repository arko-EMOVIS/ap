/* Reminders: every pending invoice by person, each with a checkbox; then one person at a time, opened in Outlook, where a
   person presses Send. The Directory is the page with everyone's address and manager. The shapes are in src/ap/model.py. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$;
  var data = null, error = '', mode = 'list', open = null, edit = null, drafts = {}, saving = {}, cc = {}, skipped = {}, copied = {}, told = {}, trouble = [], last = null, busy = false, q;
  var find = $('rem-find'), wrap = $('rem-wrap'), table = $('rem-table');
  var MISSING = { PO: 'PO', PA: 'Approval', GR: 'GR' };

  /* ---------- loading: with every snapshot, and after everything saved ---------- */
  var asked = 0, taken = 0;
  /* every answer brings the whole list. An older one that arrives late is not used */
  function ask(call) {
    var mine = ++asked;
    return call.then(function (r) { if (!AP.isError(r) && r.reminders && mine > taken) { taken = mine; take(r.reminders); } return r; });
  }
  function take(list) {
    error = ''; data = list;
    /* a tick on its way to the file is not in this answer yet: what the person just did stays */
    rows().forEach(function (x) { if (saving[x.id]) x.on = saving[x.id].on; });
    render(); renderDirectory(); settings();
  }
  function load() { return ask(AP.api.reminders()).then(function (r) { if (AP.isError(r) && !data) { error = r.error.message; render(); } }); }
  function rows() { return data ? [].concat.apply([], data.people.map(function (p) { return p.rows; })) : []; }
  function person(name) { return data && data.people.filter(function (p) { return p.person.name === name; })[0]; }
  function on(p) { return p.rows.filter(function (r) { return r.on; }); }
  function manager(p) { return p.person.manager || p.person.manager_email; }
  function copies(p) { var n = p.person.name; return !!manager(p) && (n in cc ? cc[n] : p.person.cc_manager); }
  function today(p) { return !!p.last_sent && AP.local(p.last_sent).slice(0, 10) === S.today; }
  /* where a person stands: to send, opened, sent today, put aside, or without an address */
  function place(p) {
    if (p.opened) return 'opened';
    if (today(p)) return 'sent';
    if (!on(p).length) return mode === 'send' && open === p.person.name ? 'none' : '';     /* the last tick can still go back */
    return p.problem ? 'blocked' : skipped[p.person.name] ? 'skipped' : 'send';
  }
  function reminded(p) {
    if (!p.last_sent) return '';
    var d = AP.local(p.last_sent), gap = Math.round((new Date(S.today + 'T12:00') - new Date(d.slice(0, 10) + 'T12:00')) / 864e5);
    return 'Reminded ' + (gap === 0 ? 'Today' : gap === 1 ? 'Yesterday' : AP.date(d).slice(0, 5));
  }
  /* "No email address." is a sentence; on a pill it is a label */
  function label(t) { return t.replace(/\.$/, '').replace(/\b[a-z](?=[a-z]{2})/g, function (c) { return c.toUpperCase(); }); }
  function noAddress(p) { return /address|email/i.test(p.problem); }

  /* ---------- pieces both screens draw ---------- */
  function age(n) { return n == null ? '' : h`<span class="am-age" data-age="${n >= 30 ? 30 : n >= 20 ? 20 : n >= 10 ? 10 : ''}">${n}</span>`; }
  function pos(r) {
    if (!r.pos.length) return h`<span class="am-muted">None</span>`;
    var show = r.pos.length > 2 ? r.pos.slice(0, 1) : r.pos, more = r.pos.length - show.length;
    return h`${show.map(function (n) { return h`<span class="am-po">${n}</span>`; })}${more ? h`<span class="am-po am-muted" data-tooltip="${r.pos.slice(1).join(', ')}">${more} More</span>` : r.partly && r.pos.length === 1 ? h`<small>Covers Part</small>` : ''}`;
  }
  function invoice(r) { return S.inv[r.invoice_id] || { vendor: 'Not in the Tracker Now', number: r.invoice_id.split('|')[0], description: '', file_name: '' }; }
  /* the shared invoice and this person's part of it, when the row is one */
  function share(r) {
    var s = r.id !== r.invoice_id && S.snap.shared.filter(function (x) { return x.invoice_id === r.invoice_id; })[0], p = s && s.shares.filter(function (x) { return x.key === r.id; })[0];
    return p ? { s: s, p: p } : null;
  }
  function what(r) {
    if (r.id === r.invoice_id) return invoice(r).description || '';
    var x = share(r); return 'Their part, ' + (!x ? r.id.split('|').pop().toLowerCase() : x.p.lines.length === 1 ? x.p.lines[0].item : x.p.group);
  }
  function tickbox(r) { var i = invoice(r); return h`<label class="s4-checkbox"><input type="checkbox" data-k="r:${r.id}" data-tick="${r.id}" ${r.on ? h`checked` : ''} aria-label="${i.vendor}, invoice ${i.number}${r.id === r.invoice_id ? '' : ', ' + what(r)}"><span class="s4-checkbox-box"></span></label>`; }
  function line(r, box, short) {
    var i = invoice(r), text = what(r);
    return h`<tr class="am-rem-row" data-on="${box ? r.on : true}"><td>${box ? tickbox(r) : ''}</td>
      <td><span class="am-cut">${i.vendor}</span><small class="am-cut am-rem-under">${text}</small></td>
      <td><span class="am-cut"><button class="am-link" type="button" data-k="i:${r.id}" data-page-open="invoice" data-page-id="${r.invoice_id}">${i.number}</button></span></td>
      <td class="am-rem-text"><span class="am-cut">${text}</span></td><td class="s4-num"><span class="am-cut">${AP.money(r.amount, r.currency)}</span></td><td>${pos(r)}</td>${short ? '' : h`<td>${MISSING[r.missing] || r.missing}</td>`}<td class="s4-num">${age(r.days)}</td>
      <td class="am-rem-note" data-two="${!!(box && r.warning && r.notes)}">${box && r.warning ? h`<span class="am-warn">${AP.icon('warning')}<span class="am-cut">${r.warning}</span></span>` : ''}${r.notes ? h`<span class="am-cut">${r.notes}</span>` : ''}</td></tr>${short && (r.warning || r.notes) ? h`<tr class="am-rem-below"><td></td><td colspan="6">${r.warning ? warn(r.warning) : ''}${r.notes ? h`<p class="am-muted">${r.notes}</p>` : ''}</td></tr>` : ''}${!box && r.warning ? h`<tr class="am-rem-why"><td></td><td colspan="8">${warn(r.warning)}</td></tr>` : ''}`;
  }
  function chip(p, k) {
    return h`<button class="s4-chip" data-type="filter" type="button" data-k="${k}:${p.person.name}" data-cc="${p.person.name}" aria-pressed="${copies(p)}" aria-label="Copy ${manager(p)} on the message to ${p.person.name}"><span class="am-cut">CC ${manager(p)}</span></button>`;
  }
  function field(id, name, text, type, value) { return h`<div class="s4-text-field"><input id="${id}-${name}" name="${name}" type="${type || 'text'}" autocomplete="off" spellcheck="false" value="${value || ''}"><label for="${id}-${name}">${text}</label></div>`; }
  function form(p, kind) {
    var n = p.person.name, id = mode + '-' + kind;
    return h`<form class="am-rem-form" data-person="${n}" data-what="${kind}" data-draft="${kind}|${n}" novalidate>${kind === 'email' ? field(id, 'email', n + '’s Email', 'email', p.person.email) : h`${field(id, 'manager', n + '’s Manager', '', p.person.manager)}${field(id, 'manager_email', 'Manager’s Email', 'email', p.person.manager_email)}`}
      ${mode === 'send' && kind === 'email' ? '' : h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" data-form-close>Cancel</button>`}<button class="s4-button" data-variant="tonal" data-color="neutral" type="submit">Save</button></form>`;
  }
  function editing(p, kind) { return !!edit && edit.name === p.person.name && edit.what === kind; }
  function addManager(p, k) { return h`<button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-k="${k}:${p.person.name}" data-fix="manager" data-name="${p.person.name}" aria-expanded="${editing(p, 'manager')}">Add Manager</button>`; }
  function warn(t) { return h`<p class="am-warn">${AP.icon('warning')}<span>${t}</span></p>`; }

  /* an email like it is in Sent Items, without AP's own mark: only a person knows whether it is the one */
  function maybe(p) { return h`<button class="s4-button" data-size="xs" data-variant="tonal" data-color="neutral" type="button" data-k="y:${p.person.name}" data-was="yes" data-name="${p.person.name}">Yes, Sent</button><button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" data-k="n:${p.person.name}" data-was="no" data-name="${p.person.name}">Not This One</button>`; }

  /* ---------- the list ---------- */
  function many(p) { var k = on(p).length; return k === p.rows.length ? AP.n(k, 'invoice') : k + ' of ' + AP.n(p.rows.length, 'invoice'); }
  function band(p, seen) {
    var n = p.person.name, r = reminded(p);
    return h`<tr class="am-rem-person"><th colspan="9" scope="rowgroup"><div class="am-rem-band">
      <label class="s4-checkbox"><input type="checkbox" data-k="p:${n}" data-all="${n}" ${seen.every(function (x) { return x.on; }) ? h`checked` : ''} aria-label="Every invoice of ${n}"><span class="s4-checkbox-box"></span></label>
      <b class="am-cut">${n}</b><span class="am-muted" data-many>${many(p)}</span>
      ${p.probably_sent ? h`${AP.status('Probably Sent', 'info')}${maybe(p)}` : p.opened ? AP.status('Opened, Not Seen as Sent Yet', 'info') : r ? AP.status(r, p.recent ? 'warning' : '') : ''}
      ${p.problem ? h`${AP.status(label(p.problem), 'warning')}${noAddress(p) ? h`<button class="s4-button" data-size="xs" data-variant="tonal" data-color="neutral" type="button" data-k="e:${n}" data-fix="email" data-name="${n}" aria-expanded="${editing(p, 'email')}">Add Email</button>` : ''}` : ''}
      <span class="am-grow"></span>${manager(p) ? chip(p, 'c') : addManager(p, 'm')}
      <button class="s4-icon-button" type="button" data-k="g:${n}" data-to="${n}" ${on(p).length || p.opened || today(p) ? '' : h`disabled`} aria-label="Go to the message for ${n}" data-tooltip="Go to the Message">${AP.icon('forward')}</button></div>
      ${edit && edit.name === n ? form(p, edit.what) : ''}</th></tr>`;
  }
  function found(r, name, hit) { var i = S.inv[r.invoice_id] || {}; return hit([name, i.vendor, i.number, i.description, i.requestor, r.pos.join(' '), r.notes, r.amount == null ? '' : AP.plain(r.amount)].join(' ')); }
  /* what the search leaves: a person's name brings all of their invoices */
  function groups() {
    var hit = AP.matcher(find.value), out = data.people.map(function (p) {
      return { key: 'p:' + p.person.name, p: p, rows: hit(p.person.name) ? p.rows : p.rows.filter(function (r) { return found(r, p.person.name, hit); }) };
    }), check = data.check.filter(function (r) { return found(r, 'need a look', hit); });
    return out.concat({ key: 'check', rows: check }).filter(function (g) { return g.rows.length; });
  }
  function html(g) {
    if (!g.p) return h`<tr class="am-rem-person"><th colspan="9" scope="rowgroup"><div class="am-rem-band" data-look>${AP.icon('visible')}<b>Need a Look</b><span class="am-muted">${AP.n(g.rows.length, 'invoice')}, in nobody’s reminder</span></div></th></tr>${g.rows.map(function (r) { return line(r, false); })}`;
    return h`${band(g.p, g.rows)}${g.rows.map(function (r) { return line(r, true); })}`;
  }
  var shown = [];
  function half(body, g) { var box = body.querySelector('[data-all]'); if (box) { var n = g.rows.filter(function (r) { return r.on; }).length; box.checked = n === g.rows.length; box.indeterminate = n > 0 && n < g.rows.length; } }
  /* keep the keyboard where it was when a piece is drawn again */
  function keeping(box, draw) {
    var a = document.activeElement, inside = box.contains(a), key = inside && a.dataset.k, name = inside && a.name;
    draw();
    var f = box.querySelector('form[data-draft]'), d = f && drafts[f.dataset.draft];
    if (d) Object.keys(d).forEach(function (k) { if (f.elements[k]) f.elements[k].value = d[k]; });
    if (inside && document.activeElement !== a) { var to = key ? at(box, key) : name && box.querySelector('form [name="' + name + '"]'); if (to) to.focus({ preventScroll: true }); }
  }
  function at(box, key) { return Array.prototype.filter.call(box.querySelectorAll('[data-k]'), function (x) { return x.dataset.k === key; })[0]; }
  /* only the people who changed are drawn again; the scroll position, the focus and a half-written address stay */
  function drawList() {
    var top = wrap.scrollTop, have = {};
    shown = groups();
    Array.prototype.forEach.call(table.tBodies, function (b) { have[b.dataset.group] = b; });
    keeping(table, function () {
      shown.forEach(function (g, n) {
        var b = have[g.key] || document.createElement('tbody'); delete have[g.key]; b.dataset.group = g.key;
        if (table.tBodies[n] !== b) table.insertBefore(b, table.tBodies[n] || null);
        AP.draw(b, html(g)); half(b, g);
      });
      Object.keys(have).forEach(function (k) { have[k].remove(); });
    });
    wrap.scrollTop = top;
  }
  /* a tick changes the row and the person's line in place, so the box can finish its move */
  function patch(names) {
    shown.forEach(function (g, n) {
      var b = table.tBodies[n]; if (!g.p || !b || names.indexOf(g.p.person.name) < 0) return;
      g.rows.forEach(function (r, k) { var tr = b.rows[k + 1]; tr.dataset.on = r.on; tr.querySelector('[data-tick]').checked = r.on; });
      b.querySelector('[data-many]').textContent = many(g.p);
      b.querySelector('[data-to]').disabled = !(on(g.p).length || g.p.opened || today(g.p));
      half(b, g); b._apHtml = String(html(g));
    });
  }

  /* the switches above the list */
  function monthEnd() { return new Date(+S.today.slice(0, 4), +S.today.slice(5, 7), 0).getDate(); }
  function options() {
    var s = data.settings, pa = s.pending_approval ? rows().filter(function (r) { return r.missing === 'PA'; }).length : data.left_out, day = s.gr_deadline_day, box = $('rem-options'), a = document.activeElement, id = box.contains(a) && a.id;
    AP.draw(box, h`
      <label class="s4-switch"><input type="checkbox" role="switch" id="rem-pa" ${s.pending_approval ? h`checked` : ''}><span class="s4-switch-track"><span class="s4-switch-handle"></span></span><span>Include Pending Approval${pa ? h` <span class="am-sub">${pa}</span>` : ''}</span></label>
      <span class="am-rem-day"><label class="s4-switch"><input type="checkbox" role="switch" id="rem-deadline" ${day ? h`checked` : ''}><span class="s4-switch-track"><span class="s4-switch-handle"></span></span><span>GR Deadline${day ? ', ' + AP.month(S.today) : ''}</span></label>
      ${day ? h`<span class="s4-text-field s4-number-field" data-inline><input id="rem-dayno" aria-label="Day of ${AP.month(S.today)}" value="${day}" data-min="1" data-max="${monthEnd()}"></span>${day < +S.today.slice(8, 10) ? AP.status('Has Passed', 'warning') : ''}` : ''}</span>`);
    if (id && document.activeElement !== a && $(id)) $(id).focus({ preventScroll: true });
  }
  function counts() {
    var all = rows(), n = all.filter(function (r) { return r.on; }).length, who = data.people.filter(function (p) { return on(p).length; }).length;
    $('rem-count').textContent = all.length ? n + ' of ' + AP.n(all.length, 'invoice') + ', ' + AP.n(who, 'person', 'people') : '';
    $('rem-review').disabled = !everyone().length;
    AP.emit('reminders');
  }
  /* what the tracker still has to say before anyone is asked: gone as soon as Today has it as done */
  function behind(name) {
    var p = name && person(name), open = S.pending().concat(S.late('change')).filter(function (c) { return c.sure !== false; }).map(function (c) { return c.invoice_id || (S.change[c.key] || {}).invoice_id; });
    return data.to_update.filter(function (id) { return open.indexOf(id) >= 0 && S.inv[id] && (!p || p.rows.some(function (r) { return r.invoice_id === id; })); });
  }
  function drawBehind() {
    var ids = behind(), n = ids.length;
    $('rem-behind').hidden = !n;
    AP.draw($('rem-behind'), n ? h`<button class="am-alert" type="button" id="rem-behind-open"><span class="am-alert-mark">${AP.icon('warning')}</span><span class="am-grow"><b>Update the Tracker for ${AP.n(n, 'Invoice')}</b><span>SAP is ahead of the tracker. Update it first, so nobody is asked for something they already did.</span></span><span class="am-alert-go">Show in Today</span>${AP.icon('chevron-right')}</button>` : h``);
  }
  /* once for the same invoices; the bar above the list stays */
  var shownOnce = {}, onward = null;
  function start(name, button) {
    var ids = data ? behind(name) : [];
    if (!ids.some(function (id) { return !shownOnce[id]; })) return review(name);
    ids.forEach(function (id) { shownOnce[id] = true; });
    onward = { name: name, first: ids[0] };
    AP.draw($('behind-text'), h`<p>SAP is ahead of the tracker for ${AP.n(ids.length, 'invoice')}:</p><ul class="am-behind">${ids.slice(0, 5).map(function (id) {
      var i = S.inv[id]; return h`<li><b>${i.vendor}</b> ${i.number}<span>${S.snap.changes.filter(function (c) { return c.invoice_id === id && c.sure; }).map(function (c) { return c.field + ' to ' + c.to; }).join(', ')}</span></li>`;
    })}</ul>${ids.length > 5 ? h`<p>And ${ids.length - 5} more.</p>` : ''}`);
    S4.dialog.open('behind', { anchor: button });
  }
  $('behind').addEventListener('s4-close', function (e) {
    var to = onward, v = e.detail && e.detail.value; onward = null; if (!to) return;
    if (v === 'today') AP.today.open(to.first); else if (v === 'go-on') review(to.name);
  });
  function everyone() { return data ? data.people.filter(place) : []; }

  function render() {
    if (!S.snap) return;
    var none = $('rem-none'), empty = !data || !(data.people.length || data.check.length);
    $('rem-list').hidden = mode !== 'list'; $('rem-send').hidden = mode !== 'send';
    if (data) { options(); drawList(); counts(); drawBehind(); }
    var tell = (data ? data.warnings : []).concat(trouble);
    $('rem-warnings').hidden = !tell.length; AP.draw($('rem-warnings'), h`${tell.map(warn)}`);
    wrap.hidden = !shown.length; none.hidden = !wrap.hidden;
    AP.draw(none, !data ? error ? AP.empty('warning', 'Reminders Could Not Be Read', error, h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" id="rem-again">Try Again</button>`) : h``
      : empty ? AP.empty('check', 'Nobody to Remind', 'No pending invoice is missing a PO or a GR.') : AP.empty('search', 'Nothing Found', 'Try another word.'));
    if (mode === 'send') { progress(); q.render(); }
  }

  /* ---------- ticks: on screen at once, put back when they could not be saved ---------- */
  function ticked(names) { patch(names); if (mode === 'send') { progress(); q.render(); } counts(); }
  function tick(ids, to) {
    var was = {}, mine = { on: to }, names = [];
    data.people.forEach(function (p) { p.rows.forEach(function (r) {
      if (ids.indexOf(r.id) < 0) return;
      if (names.indexOf(p.person.name) < 0) names.push(p.person.name);
      if (r.on !== to) { was[r.id] = r.on; saving[r.id] = mine; r.on = to; }
    }); });
    var moved = Object.keys(was); ticked(names);
    if (!moved.length) return;
    ask(AP.api.set_ticks(moved, to)).then(function (r) {
      var bad = AP.isError(r), back = moved.filter(function (id) { if (saving[id] !== mine) return false; delete saving[id]; return bad; });
      if (!bad) return;
      rows().forEach(function (x) { if (back.indexOf(x.id) >= 0) x.on = was[x.id]; });
      ticked(names);
      AP.say('Not saved, so the ' + (moved.length === 1 ? 'tick is' : 'ticks are') + ' back as before. ' + r.error.message);
    });
  }
  var BOXES = '[data-tick], [data-all]';
  function boxes(box, which) { return Array.prototype.slice.call(box.querySelectorAll(which)); }
  [table, $('rem-parts')].forEach(function (box) {
    box.addEventListener('mousedown', function (e) { if (e.shiftKey && e.target.closest('.s4-checkbox')) e.preventDefault(); });
    box.addEventListener('click', function (e) {
      var b = e.target; if (!b.matches(BOXES)) return;
      b.focus({ preventScroll: true });                             /* Shift+click selects a range, and so did not move the focus */
      if (b.dataset.all) {
        var g = shown.filter(function (x) { return x.p && x.p.person.name === b.dataset.all; })[0];
        /* partly ticked becomes all ticked, all ticked becomes none */
        return tick(g.rows.map(function (r) { return r.id; }), !g.rows.every(function (r) { return r.on; }));
      }
      var all = boxes(box, '[data-tick]').map(function (x) { return x.dataset.tick; }), here = all.indexOf(b.dataset.tick), from = e.shiftKey && last ? all.indexOf(last) : -1;
      last = b.dataset.tick;
      tick(from >= 0 ? all.slice(Math.min(here, from), Math.max(here, from) + 1) : [last], b.checked);
    });
    /* Up and Down go from box to box; Space is the box's own */
    box.addEventListener('keydown', function (e) {
      if ((e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || !e.target.matches(BOXES)) return;
      var all = boxes(box, BOXES), to = all[all.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1)];
      e.preventDefault(); if (to) { to.focus({ preventScroll: true }); AP.reveal(to.closest('tr')); }
    });
  });
  /* words that did not fit show in full on hover */
  document.addEventListener('mouseover', function (e) {
    var c = e.target.closest && e.target.closest('.am-cut'); if (!c || !c.closest('.am-rem, #rem-send')) return;
    if (c.scrollWidth > c.clientWidth || c.scrollHeight > c.clientHeight + 2) c.dataset.tooltip = c.textContent; else delete c.dataset.tooltip;
  }, true);

  function setting(change) {
    var before = data.settings; data.settings = Object.assign({}, before, change); options();
    return ask(AP.api.set_reminder_settings(change)).then(function (r) {
      if (!AP.isError(r)) return true;
      data.settings = before; $('rem-options')._apHtml = null; options(); AP.say(r.error.message);
    });
  }
  var wait = 0, day = null;
  $('rem-options').addEventListener('change', function (e) {
    if (e.target.id === 'rem-pa') setting({ pending_approval: e.target.checked });
    if (e.target.id === 'rem-deadline') { day = data.settings.gr_deadline_day || day; setting({ gr_deadline_day: e.target.checked ? day || monthEnd() : null }); }
  });
  $('rem-options').addEventListener('s4-change', function (e) {
    var v = e.detail && e.detail.value; if (!e.target.closest('.s4-number-field') || !v || v === data.settings.gr_deadline_day) return;
    clearTimeout(wait); wait = setTimeout(function () { day = v; setting({ gr_deadline_day: v }); }, 500);
  });
  find.addEventListener('input', render);

  /* ---------- an address or a manager, added where it is missing ---------- */
  function address(v, several) { return !v || (several ? v.split(/\s*;\s*/).filter(Boolean) : [v]).every(function (x) { return /^[^\s@;,]+@[^\s@;,]+\.[^\s@;,]+$/.test(x); }); }
  function good(input, need, several) {
    var v = input.value.trim(), ok = v ? address(v, several) : !need, box = input.closest('.s4-text-field');
    if (ok) box.removeAttribute('data-error'); else box.dataset.error = v ? 'This does not look like an email address.' : 'Enter an email address.';
    return ok;
  }
  function said(r) { if (AP.isError(r)) AP.say(r.error.message); }
  function drawPeople() { if (mode === 'send') q.render(); else drawList(); }
  function openForm(name, kind) {
    edit = edit && edit.name === name && edit.what === kind ? null : { name: name, what: kind }; drawPeople();
    var f = edit && (mode === 'send' ? $('rem-head') : table).querySelector('.am-rem-form input'); if (f) f.focus({ preventScroll: true });
  }
  function closeForm() {
    var e = edit; if (!e) return; delete drafts[e.what + '|' + e.name]; edit = null; drawPeople();
    var b = at(mode === 'send' ? $('rem-head') : table, (e.what === 'email' ? 'e:' : 'm:') + e.name); if (b) b.focus({ preventScroll: true });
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
      var b = at(mode === 'send' ? $('rem-head') : table, mode === 'send' ? 'o:' + name : (kind === 'manager' ? 'c:' : 'g:') + name); if (b) b.focus({ preventScroll: true });
      AP.say(name + ' saved', 'Undo', function () { delete cc[name]; ask(known ? AP.api.save_person(was, name) : AP.api.remove_person(name)).then(said); });
    });
  });

  /* ---------- one person at a time ---------- */
  function of(where) { return everyone().filter(function (p) { return where.indexOf(place(p)) >= 0; }); }
  function asks(p) {
    var n = { GR: 0, PO: 0, PA: 0 }; on(p).forEach(function (r) { n[r.missing]++; });
    return [n.PO && AP.n(n.PO, 'PO'), n.PA && AP.n(n.PA, 'Approval'), n.GR && AP.n(n.GR, 'GR')].filter(Boolean).join(', ') || 'Nothing Ticked';
  }
  function clock(p) { var t = AP.local(p.last_sent); return t.length < 16 || t.slice(11, 16) === '00:00' ? 'Today' : AP.time(t); }
  function item(p) {
    var old = Math.max.apply(null, on(p).map(function (r) { return r.days || 0; }).concat(0)), w = place(p);
    return { id: p.person.name, title: p.person.name, text: asks(p), amount: w === 'sent' || !old ? '' : AP.n(old, 'day'), tone: w === 'blocked' || (w === 'send' && p.recent) ? 'warning' : '',
      note: w === 'sent' ? clock(p) : w === 'blocked' ? label(p.problem) : p.probably_sent ? 'Probably Sent' : w === 'opened' ? 'Opened ' + AP.when(p.opened, S.today) : reminded(p) || 'Never Reminded' };
  }
  function sections() {
    if (mode !== 'send' || !data) return [];
    return [[['send', 'none'], 'To Send'], [['opened'], 'Opened'], [['blocked'], 'Not Ready'], [['skipped'], 'Skipped'], [['sent'], 'Sent Today']].map(function (s) { return { title: s[1], items: of(s[0]).map(item) }; });
  }
  function progress() {
    var sent = of(['sent']).length, all = sent + of(['send', 'opened']).length;
    AP.draw($('rem-progress'), h`<p><b>${sent} of ${all}</b> sent</p><div class="am-rem-track" aria-hidden="true"><i style="--am-part: ${all ? sent / all : 0}"></i></div>`);
  }

  /* what the message will hold, in the app's own look. The email itself is seen in Outlook */
  function section(p, kind, title, note) {
    var list = p.rows.filter(function (r) { return r.missing === kind && !share(r); }); if (!list.length) return '';
    return h`<section class="s4-pane am-rem-sec" aria-label="${title}"><h3 class="s4-pane-title">${title} <span class="am-sub">${tally(list)}</span>${note ? h`<span class="am-grow"></span><span class="am-muted">${note}</span>` : ''}</h3>
      <div class="s4-table-wrap" data-layout="scroll"><table class="s4-table am-rem-table am-rem-short" aria-label="${title}"><colgroup><col data-c="tick"><col data-c="vendor"><col data-c="number"><col data-c="text"><col data-c="amount"><col data-c="po"><col data-c="days"><col></colgroup>
      <thead><tr><th scope="col"><span class="s4-visually-hidden">Include</span></th><th scope="col">Vendor</th><th scope="col">Invoice #</th><th scope="col" class="am-rem-text">Description</th><th scope="col" class="s4-num">Amount</th><th scope="col">PR/PO</th><th scope="col" class="s4-num">Days</th><th scope="col">Notes</th></tr></thead>
      <tbody>${list.map(function (r) { return line(r, true, true); })}</tbody></table></div></section>`;
  }
  function tally(list) { var k = list.filter(function (r) { return r.on; }).length; return k === list.length ? String(k) : k + ' of ' + list.length; }
  function shares(p) {
    var by = {}, ids = []; p.rows.forEach(function (r) { var x = share(r); if (!x) return; if (!by[r.invoice_id]) { by[r.invoice_id] = []; ids.push(r.invoice_id); } by[r.invoice_id].push({ r: r, s: x.s, p: x.p }); });
    return ids.map(function (id) {
      var list = by[id], i = invoice(list[0].r), s = list[0].s, m = function (n) { return AP.money(n, s.currency); };
      return h`<section class="s4-pane am-rem-sec" aria-label="Part of ${i.vendor} ${i.number}"><h3 class="s4-pane-title"><span class="am-cut">Part of ${i.vendor}</span> ${AP.link('invoice', id, i.number)}<span class="am-grow"></span><span class="am-muted">${s.period}</span></h3>
        <div class="s4-table-wrap am-split-table am-rem-split" data-layout="scroll"><table class="s4-table"><thead><tr><th scope="col"><span class="s4-visually-hidden">Include</span></th><th scope="col">Line</th><th scope="col">PO</th><th scope="col" class="s4-num">Page</th><th scope="col" class="s4-num">Billed</th><th scope="col" class="s4-num">GR in SAP</th><th scope="col" class="s4-num">GR to Post</th></tr></thead>
        ${list.map(function (x, k) {
          var a = x.p, short = a.short > 0 ? 'New PO needed: this one is ' + m(a.short) + ' short.' : '', words = [short].concat(a.notes.filter(function (n) { return !short || !/new P[OR]|nothing left|short/i.test(n); }), x.r.warning, x.r.notes).filter(Boolean);
          var one = a.lines.length === 1 && a.lines[0];                    /* one line says it all: no second row that repeats it */
          return h`<tbody data-on="${x.r.on}"><tr class="am-owner"><td>${tickbox(x.r)}</td><th scope="rowgroup">${one ? one.item : a.group}${one && one.account ? h`<small>${one.account}</small>` : ''}</th><td>${a.pos.length ? a.pos.map(function (n) { return h`<span class="am-po">${AP.link('order', n, n)}</span>`; }) : h`<span class="am-muted">None</span>`}</td><td class="s4-num">${(one && one.page) || ''}</td><td class="s4-num">${m(a.billed)}</td><td class="s4-num">${a.existing_gr ? m(a.existing_gr) : h`<span class="am-muted">None</span>`}</td><td class="s4-num"><b class="am-post">${m(a.to_post)}</b></td></tr>
            ${(one ? [] : a.lines).map(function (l) { return h`<tr class="am-part"><td></td><td>${l.item}${l.account ? h`<small>${l.account}</small>` : ''}</td><td>${a.pos.length === 1 ? a.pos[0] : ''}</td><td class="s4-num">${l.page || ''}</td><td class="s4-num">${m(l.amount)}</td><td></td><td></td></tr>`; })}
            ${words.map(function (t) { return h`<tr class="am-part"><td></td><td colspan="6">${t === x.r.notes ? t : warn(t)}</td></tr>`; })}${one && !words.length && k < list.length - 1 ? h`<tr class="am-rem-gap"><td colspan="7"></td></tr>` : ''}</tbody>`;
        })}</table></div></section>`;
    });
  }
  function pdfs(p) {
    var had = {}, list = on(p).filter(function (r) { if (r.missing === 'PA' || had[r.invoice_id]) return false; return (had[r.invoice_id] = true); }), none = list.filter(function (r) { return !r.file_id; }); list = list.filter(function (r) { return r.file_id; });
    if (!list.length && !none.length) return '';
    return h`<section class="s4-pane am-rem-sec" aria-label="PDFs"><h3 class="s4-pane-title">PDFs <span class="am-sub">${list.length}</span></h3>
      ${none.length ? warn('No PDF was found for ' + none.map(function (r) { return invoice(r).number; }).join(', ') + '.') : ''}
      ${list.length ? h`<div class="am-rem-files">${list.map(function (r) { var n = invoice(r).file_name || invoice(r).number + '.pdf'; return h`<button class="s4-chip" type="button" data-k="f:${r.id}" data-page-open="pdf" data-page-id="${r.file_id}" aria-label="Open ${n}">${AP.icon('attach')}<span class="am-cut">${n}</span></button>`; })}</div>` : ''}</section>`;
  }
  function envelope(p) {
    var d = p.person, s = data.settings, who = [copies(p) ? d.manager_email || d.manager : '', s.cc].filter(Boolean).join('; ');
    return h`<dl class="am-rem-to"><div><dt>To</dt><dd>${d.email || 'No address yet'}</dd></div><div><dt>CC</dt><dd>${who || 'Nobody'}</dd></div>${s.sender ? h`<div><dt>From</dt><dd>${s.sender}</dd></div>` : ''}</dl>`;
  }
  function parts(p) {
    var d = data.settings.gr_deadline_day, due = d && d >= +S.today.slice(8, 10) ? 'Due by ' + AP.month(S.today) + ' ' + d : '';
    return h`${section(p, 'PO', 'Missing PO')}${section(p, 'PA', 'Pending Approval')}${section(p, 'GR', 'Missing GR', due)}${shares(p)}${pdfs(p)}`;
  }

  function show(name) {
    var p = name && person(name), changed = open !== name; open = name;
    if (mode !== 'send') return;
    $('rem-head').hidden = $('rem-parts').hidden = !p; $('rem-done').hidden = !!p;
    if (!p) return AP.draw($('rem-done'), done());
    var w = place(p), next = after(name), k = on(p).length, off = k ? '' : h`disabled`;
    function b(id, text, icon, main, dead) { return h`<button class="s4-button" ${main ? h`data-main` : h`data-variant="tonal" data-color="neutral"`} type="button" id="${id}" data-k="${main ? 'o:' + name : id}" ${dead || ''}>${icon ? AP.icon(icon) : ''}${text}</button>`; }
    function plain(id, text) { return h`<button class="s4-button" data-variant="text" data-color="neutral" type="button" id="${id}" data-k="${id}">${text}</button>`; }
    var note = p.probably_sent ? ['An email like this one is in Sent Items, from ' + AP.when(p.probably_sent, S.today) + '. Is it this reminder?', 'help'] : w === 'opened' ? ['Opened in Outlook. Press Send there.', 'mail'] : w === 'sent' ? ['Sent ' + (clock(p) === 'Today' ? 'today' : 'at ' + clock(p)) + '.', 'check'] : copied[name] ? ['Copied. Paste it into a new message and send it there.', 'copy'] : null;
    keeping($('rem-head'), function () {
      AP.draw($('rem-head'), h`<header class="am-head am-rem-top"><div class="am-rem-who"><h2 class="s4-headline-small">${name}</h2>${envelope(p)}</div>
        <div class="am-rem-acts">${manager(p) ? chip(p, 's') : addManager(p, 'm')}
          ${w === 'blocked' ? b('rem-next', next ? 'Next Person' : 'Finish', '', false) : h`
          ${w === 'send' || w === 'none' ? plain('rem-skip', 'Skip') : w === 'skipped' ? plain('rem-unskip', 'Put Back') : ''}
          ${b('rem-copy', 'Copy', 'copy', false, off)}
          ${w === 'opened' || w === 'sent' ? h`${b('rem-open', 'Open Again', '', false, off)}${w === 'sent' || next ? b('rem-next', next ? 'Next Person' : 'Finish', next ? 'forward' : 'check', true) : p.probably_sent ? '' : b('rem-sent', 'Mark as Sent', 'check', true)}` : b('rem-open', 'Open in Outlook', 'mail', true, off)}`}</div></header>
        ${note ? h`<div class="am-rem-said" role="status" data-tone="${w === 'sent' ? 'success' : 'info'}">${AP.icon(note[1])}<span class="am-grow">${note[0]}</span>${p.probably_sent ? maybe(p) : w === 'sent' ? h`<button class="s4-button" data-size="xs" data-variant="text" data-color="neutral" type="button" id="rem-unsent">Not Sent</button>` : w === 'opened' && !next ? '' : h`<button class="s4-button" data-size="xs" data-variant="tonal" data-color="neutral" type="button" id="rem-sent">Mark as Sent</button>`}</div>` : ''}
        ${(told[name] || []).map(warn)}
        ${p.recent && /send|skipped/.test(w) && !copied[name] ? h`<div class="am-rem-said" data-tone="warning">${AP.icon('warning')}<span>${reminded(p)}. You can still send this one.</span></div>` : ''}
        ${w === 'blocked' ? h`<section class="s4-pane am-rem-sec" aria-label="What is missing">${warn(p.problem + ' The message can be opened once this is solved.')}${edit && edit.name === name ? form(p, edit.what) : noAddress(p) ? form(p, 'email') : ''}</section>` : edit && edit.name === name ? h`<section class="s4-pane am-rem-sec">${form(p, edit.what)}</section>` : ''}`);
    });
    keeping($('rem-parts'), function () { AP.draw($('rem-parts'), parts(p)); });
    if (changed) $('rem-work').parentNode.scrollTop = 0;
  }

  /* the end: a plain page, from the top */
  function done() {
    var n = of(['sent']).length, left = of(['blocked']).length, aside = of(['skipped']).length, wait = of(['opened']).length;
    return h`<div class="am-finish am-done"><div><h2 class="s4-headline-medium">${left ? AP.n(left, 'Person Has', 'People Have') + ' No Email Address' : n && !wait && !aside ? 'All Reminders Are Sent' : 'Nobody Left to Send To'}</h2>
      <p>${[n ? AP.n(n, 'person', 'people') + ' reminded today.' : '', wait ? AP.n(wait, 'message') + ' opened in Outlook and not seen as sent yet.' : '', aside ? aside + ' skipped.' : '', left ? 'Pick one on the left to add it.' : ''].filter(Boolean).join(' ')}</p></div>
      <div><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-list>Back to the List</button></div></div>`;
  }
  /* who comes after: the next one to send, down the list and then from its top */
  function after(name) {
    var ids = q.order, k = ids.indexOf(name), round = ids.slice(k + 1).concat(ids.slice(0, Math.max(k, 0)));
    return round.filter(function (n) { var p = person(n); return n !== name && p && place(p) === 'send'; })[0] || null;
  }
  function next() { var n = after(open); if (n) return q.select(n, true); open = null; q.clear(); var b = $('rem-done').querySelector('button'); if (b) b.focus({ preventScroll: true }); }
  function review(name) {
    if (!data) return;
    find.value = ''; edit = null; mode = 'send'; q.off = false;
    var first = of(['send'])[0] || of(['opened'])[0] || of(['blocked'])[0] || everyone()[0];
    q.current = open = name || (first ? first.person.name : null);
    render(); $('rem-work').parentNode.scrollTop = 0; var el = q.el(); if (el) el.focus({ preventScroll: true });
  }
  function list() {
    var name = open; mode = 'list'; edit = null; open = null; render();
    var b = name && at(table, 'g:' + name); if (b && !b.disabled) { b.focus({ preventScroll: true }); AP.reveal(b.closest('tr')); } else $('rem-review').focus({ preventScroll: true });
  }
  function act(call, then) {
    if (busy) return; busy = true;
    ask(call).then(function (r) { busy = false; if (AP.isError(r)) return AP.say(r.error.message); if (then) then(r); });
  }
  function sent(name, to) {
    var p = person(name), mine = to && copied[name] && !(p && p.opened);     /* sent by hand: AP opened nothing */
    act(mine ? AP.api.mark_sent(name, true, true, copies(p)) : AP.api.mark_sent(name, to), function () {
      if (!to) return;
      delete copied[name]; delete told[name];
      AP.say(name + ' marked as sent', 'Undo', function () { if (mine) copied[name] = true; sent(name, false); });
      if (open === name) next();
    });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b || b.disabled) return;
    if (b.id === 'rem-again') return void load();
    if (!data) return;
    var p = open && person(open), name = open;
    if (b.dataset.cc) { cc[b.dataset.cc] = !copies(person(b.dataset.cc)); drawPeople(); }
    else if (b.dataset.was) sent(b.dataset.name, b.dataset.was === 'yes');
    else if (b.dataset.fix) openForm(b.dataset.name, b.dataset.fix);
    else if ('formClose' in b.dataset) closeForm();
    else if (b.dataset.to) start(b.dataset.to, b);
    else if ('list' in b.dataset || b.id === 'rem-back') list();
    else if (b.id === 'rem-review') start(null, b);
    else if (b.id === 'rem-behind-open') AP.today.open(behind()[0]);
    else if (b.id === 'rem-next') next();
    else if (b.id === 'rem-skip') { var to = after(name); if (place(p) === 'send') skipped[name] = true; progress(); if (to) { q.current = to; q.render(); if (q.el()) q.el().focus({ preventScroll: true }); } else next(); }
    else if (b.id === 'rem-unskip') { delete skipped[name]; progress(); q.render(); }
    else if (b.id === 'rem-sent') sent(name, true);
    else if (b.id === 'rem-unsent') sent(name, false);
    else if (b.id === 'rem-copy') AP.api.reminder_message(name, copies(p)).then(function (m) {
      if (AP.isError(m)) return AP.say(m.error.message);
      m = m.message; return S4.copy.write(m.text, { html: m.html }).then(function () { copied[name] = true; AP.say('Message for ' + name + ' copied'); if (open === name) show(name); });
    });
    else if (b.id === 'rem-open') act(AP.api.open_reminder(name, copies(p)), function (r) { delete copied[name]; delete skipped[name]; told[name] = r.warnings || []; q.render(); });
  });
  /* Alt+Left goes back here too: one person is one step inside the list */
  document.addEventListener('keydown', function (e) { if (e.altKey && e.key === 'ArrowLeft' && !e.ctrlKey && q.visible()) { e.preventDefault(); list(); } });
  /* was it sent? Asked quietly when the screen opens and on the way back from Outlook, at most every 30 seconds */
  var looked = 0;
  function look() {
    if (!data || document.querySelector('.s4-view[data-view="reminders"]').hidden || Date.now() - looked < 30000) return; looked = Date.now();
    ask(AP.api.check_sent(true)).then(function (r) {
      if (AP.isError(r)) return;
      trouble = r.problems || []; render();
      if (r.found) AP.say(AP.n(r.found, 'message') + ' found in Sent Items');
    });
  }
  window.addEventListener('focus', function () { if (of(['opened']).length) look(); });
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view === 'reminders') setTimeout(look, 0); });

  q = AP.queue({ list: 'rem-people', sections: sections, open: show, keys: { Enter: function () { var b = $('rem-head').querySelector('[data-main]'); if (b && !$('rem-head').hidden) b.click(); } } });
  var front = q.visible; q.visible = function () { return mode === 'send' && front(); };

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
    AP.draw($('dir-none'), dirFind.value ? AP.empty('search', 'Nothing Found', 'Try another name.') : AP.empty('people', 'Nobody Here Yet', 'Add people by hand, or bring in the directory of your reminder workbook.'));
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
      AP.say(d.name + ' removed', 'Undo', function () { ask(AP.api.save_person(d, '')).then(said); });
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
      AP.say(x.name + ' added', 'Undo', function () { ask(AP.api.remove_person(x.name)).then(said); });
    });
  });
  $('dir-add').addEventListener('click', function () { adding($('dir-form').hidden); });
  $('dir-import').addEventListener('click', function () {
    var b = this; b.disabled = true;
    ask(AP.api.import_reminders()).then(function (r) {
      b.disabled = false; if (AP.isError(r)) return AP.say(r.error.message); if (r.cancelled) return;
      AP.draw($('dir-notes'), h`${r.warnings.map(warn)}`); $('dir-notes').hidden = !r.warnings.length;
      var got = [r.people && AP.n(r.people, 'person', 'people'), r.filled && AP.n(r.filled, 'missing detail'), r.sent && AP.n(r.sent, 'earlier reminder')].filter(Boolean);
      AP.say(got.length ? got.join(', ') + ' brought in' : 'Nothing new in that workbook');
    });
  });
  dirFind.addEventListener('input', function () { renderDirectory(true); });
  page.addEventListener('s4-open', function (e) { if (e.target !== page) return; dirFind.value = ''; order = []; $('dir-notes').hidden = true; $('dir-form').hidden = true; $('dir-form')._apHtml = null; $('dir-add').setAttribute('aria-expanded', false); renderDirectory(true); });

  /* ---------- the Reminders part of Settings: each field saves when it is left ---------- */
  function settings() {
    var el = $('settings-reminders'); if (!el || !data) return;
    if (el.contains(document.activeElement)) return;                  /* never under a cursor */
    var s = data.settings, c = [0, 1].map(function (k) { return s.contacts[k] || { name: '', email: '' }; });
    el.hidden = false;
    AP.draw(el, h`<h2 class="s4-pane-title">Reminders</h2>
      <div class="am-dir-fields">
        <div class="s4-text-field"><input id="set-sender" data-set="sender" type="email" autocomplete="off" spellcheck="false" value="${s.sender}"><label for="set-sender">Send From</label><div class="s4-text-field-supporting">A shared mailbox. Empty: your own.</div></div>
        <div class="s4-text-field"><input id="set-cc" data-set="cc" autocomplete="off" spellcheck="false" value="${s.cc}"><label for="set-cc">Always CC</label><div class="s4-text-field-supporting">On every reminder. Several with ; between them.</div></div>
      </div>
      <div class="am-set-row"><div class="am-grow"><b>Days Between Reminders</b><p class="am-muted">Sooner than this shows a warning. It never stops you.</p></div><span class="s4-text-field s4-number-field" data-inline><input id="set-days" aria-label="Days between reminders" value="${s.days_between}" data-min="0" data-max="60"></span></div>
      <h3 class="am-set-title">Also Reach Out To</h3>
      ${c.map(function (p, k) { return h`<div class="am-dir-fields" data-contact="${k}"><div class="s4-text-field"><input id="set-name-${k}" data-contact-name autocomplete="off" spellcheck="false" value="${p.name}"><label for="set-name-${k}">Name</label></div><div class="s4-text-field"><input id="set-email-${k}" data-contact-email type="email" autocomplete="off" spellcheck="false" value="${p.email}"><label for="set-email-${k}">Email</label></div></div>`; })}
      <div class="s4-text-field"><textarea id="set-signature" data-set="signature" rows="2">${s.signature}</textarea><label for="set-signature">Signature</label></div>`);
  }
  document.addEventListener('change', function (e) {
    var t = e.target, box = $('settings-reminders'); if (!box || !box.contains(t) || !data) return;
    var s = data.settings, key = t.dataset.set, change = {};
    if (key) {
      if (key !== 'signature' && !good(t, false, key === 'cc')) return;
      if (t.value.trim() === s[key]) return; change[key] = t.value.trim();
    } else if ('contactName' in t.dataset || 'contactEmail' in t.dataset) {
      if (t.type === 'email' && !good(t)) return;
      /* a contact counts once it has a name; the email can come later */
      change.contacts = Array.prototype.map.call(box.querySelectorAll('[data-contact]'), function (r) { return { name: r.querySelector('[data-contact-name]').value.trim(), email: r.querySelector('[data-contact-email]').value.trim() }; }).filter(function (p) { return p.name; });
      if (t.type === 'email' && !t.closest('[data-contact]').querySelector('[data-contact-name]').value.trim()) return;
    } else return;
    setting(change).then(function (ok) { if (ok) AP.say('Saved'); });
  });
  document.addEventListener('s4-change', function (e) {
    var box = $('settings-reminders'), v = e.detail && e.detail.value; if (!box || !box.contains(e.target) || !e.target.closest('.s4-number-field') || v == null || !data || v === data.settings.days_between) return;
    clearTimeout(wait); wait = setTimeout(function () { setting({ days_between: v }); }, 500);
  });

  AP.remindersView = {
    settings: settings,
    ready: function () { return data ? of(['send']).length : 0; }, any: function () { return everyone().length > 0; }, loaded: function () { return !!data; },
    review: function () { AP.go('reminders'); start(null, $('rem-review')); }, directory: function () { AP.go('reminders'); AP.open('directory'); }
  };
  AP.on('data', function () { if (data) render(); load(); });
})();
