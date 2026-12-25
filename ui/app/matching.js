/* Settings, Matching: what AP and Claude match invoices with (src/ap/match_settings.py). Every change is saved by itself
   and is in History. What Python refuses comes back as a sentence for one field. */
(function () {
  var AP = window.AP, h = AP.h, S = AP.store, $ = AP.$, root = $('settings'), data = null, open = null, all = {}, FEW = 8, turn = 0, folders = {}, waits = {}, last = Promise.resolve();
  var COMPANIES = ['1279', '1280', '1320', '1391'];

  /* one text for each line of a list: its key in the file, what it says, and what an edit starts from */
  function plain(kind, name) { return function (s) { return s[name].map(function (x) { return { key: x, title: x }; }); }; }
  var LISTS = {
    note: { title: 'Notes', add: 'Add Note', text: 'AP does not suggest a PO or PR that has a note, and shows the note as the reason. A note about a vendor is only shown.', none: 'No notes.',
      items: function (s) { return s.notes.map(function (n) { return { key: n.about + '|' + n.ref, title: n.about === 'vendor' ? n.name || n.ref : n.about + ' ' + n.ref, text: n.text, edit: { text: n.text } }; }); },
      fields: function (x) { return [x ? null : ['ref', 'PO, PR or Vendor', { list: vendors }], ['text', 'Note']]; } },
    owner: { title: 'Account Owners', add: 'Add Owner', text: 'Who posts the GR for each cloud account, and on which PO.', none: 'No account owners.',
      items: function (s) { return s.cloud_groups.map(function (g) { return { key: g.key, title: g.owner, text: 'PO ' + g.po + (g.coding ? ', ' + g.coding : '') + '. ' + AP.n(g.accounts.length, 'account') + ': ' + g.accounts.join(', '), edit: { owner: g.owner, po: g.po, coding: g.coding, accounts: g.accounts.join('\n') } }; }); },
      fields: function () { return [['owner', 'Name'], ['po', 'PO'], ['coding', 'Coding (Optional)'], ['accounts', 'Accounts, One on Each Line', { rows: 5 }]]; } },
    cloud_vendor: { title: 'Cloud Vendor IDs', add: 'Add Vendor ID', text: 'Invoices from these vendors are split by account.', none: 'No vendor IDs.', items: plain('cloud_vendor', 'cloud_vendor_ids'), fields: function () { return [['value', 'Vendor ID']]; } },
    closed: { title: 'Closed Projects', add: 'Add Closed Project', text: 'A PO on a WBS that starts like this has to be replaced.', none: 'No closed projects.', items: plain('closed', 'closed_wbs'), fields: function () { return [['value', 'WBS, or How It Starts']]; } },
    current: { title: 'Replacement Projects', add: 'Add Replacement Project', text: 'Where the new PRs are raised.', none: 'No replacement projects.', items: plain('current', 'current_wbs'), fields: function () { return [['value', 'WBS, or How It Starts']]; } },
    folder: { title: 'Vendor Folders', add: 'Add Vendor Folder', text: 'For a vendor whose Paid folder has another name than its PDFs.', none: 'No vendor folders.',
      items: function (s) {
        return Object.keys(s.vendor_folders).sort().reduce(function (out, c) { return out.concat(Object.keys(s.vendor_folders[c]).map(function (v) { return { key: c + '|' + v, title: v, text: c + ', folder “' + s.vendor_folders[c][v] + '”', edit: { folder: s.vendor_folders[c][v] } }; })); }, []);
      },
      fields: function (x) { return [x ? null : ['company', 'Company', { choice: COMPANIES }], x ? null : ['vendor', 'Vendor, as Its PDFs Are Named'], ['folder', 'Folder', { list: function () { return folders[company()] || []; } }]]; } }
  };
  var NUMBERS = [['tolerance_percent', 'Tolerance, %', 'Of the net amount. A smaller difference counts as covered.'], ['tolerance_cap', 'Tolerance Cap', 'The tolerance is never more than this amount.'], ['po_age_days', 'PO Age Limit, Days', 'A PO idle for longer is suggested only with strong proof, such as its amount.']];

  function vendors() { var seen = {}; S.snap && S.snap.invoices.forEach(function (i) { if (i.vendor) seen[i.vendor] = 1; }); return Object.keys(seen).sort(); }
  function company() {
    if (open && open.key) return open.key.slice(0, 4);
    var b = $('match-company') && $('match-company').querySelector('[aria-pressed="true"]'); return b ? b.value : '';
  }

  /* ---------- drawing ---------- */
  function number(id, label, text) { return h`<div class="s4-text-field"><input id="match-${id}" data-match="${id}" inputmode="decimal" autocomplete="off" spellcheck="false"><label for="match-${id}">${label}</label>${text ? h`<div class="s4-text-field-supporting">${text}</div>` : ''}</div>`; }
  function block(kind) { return h`<div class="am-match-block" data-list="${kind}"></div>`; }
  function draw(el) {
    AP.draw(el, h`<div class="am-matching" id="am-matching"><section class="s4-pane" aria-label="Matching"><h2 class="s4-pane-title">Matching</h2>
        <div id="match-warn"></div>
        <div class="am-dir-fields">${NUMBERS.map(function (n) { return number(n[0], n[1], n[2]); })}</div></section>
      <section class="s4-pane" aria-label="Notes">${block('note')}</section>
      <section class="s4-pane" aria-label="Cloud invoices"><h2 class="s4-pane-title">Cloud Invoices</h2>${block('owner')}${block('cloud_vendor')}</section>
      <section class="s4-pane" aria-label="Projects"><h2 class="s4-pane-title">Projects</h2>${block('closed')}${block('current')}</section>
      <section class="s4-pane" aria-label="Vendor Folders">${block('folder')}</section>
      <section class="s4-pane" aria-label="Tax GLs"><h2 class="s4-pane-title">Tax GLs</h2><div class="am-dir-fields">${number('GST', 'GST')}${number('QST', 'QST')}</div></section></div>`);
    fill(); load();
  }
  function fill() {
    if (!data || !$('am-matching')) return;
    var s = data.settings;
    AP.draw($('match-warn'), h`${data.warnings.map(function (w) { return h`<p class="am-warn">${AP.icon('warning')}<span>${w}</span></p>`; })}${data.lost.length ? h`<div class="am-dir-end"><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-match-lost="leave">Leave It</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-match-lost="back">Put Back</button></div>` : ''}`);
    NUMBERS.forEach(function (n) { put(n[0], String(s[n[0]])); });
    ['GST', 'QST'].forEach(function (k) { put(k, s.tax_gl[k] || ''); });
    Object.keys(LISTS).forEach(lines);
  }
  /* never over what a person typed: not under a cursor, not while its own answer is under way, not with its error */
  function put(id, value) { var f = $('match-' + id); if (f === document.activeElement || waits[id] || f.closest('[data-error]')) return; f.value = f.defaultValue = value; }
  function lines(kind) {
    var L = LISTS[kind], el = root.querySelector('[data-list="' + kind + '"]'), form = open && open.kind === kind;
    if (form && el.querySelector('form')) return;               /* being filled in: it stays as it is */
    var list = L.items(data.settings), few = all[kind] ? list : list.slice(0, FEW), H = kind === 'note' || kind === 'folder';
    AP.draw(el, h`<div class="am-line"><div class="am-grow">${H ? h`<h2 class="s4-pane-title">${L.title}</h2>` : h`<h3 class="am-set-title">${L.title}</h3>`}<p class="am-muted">${L.text}</p></div>
        ${form ? '' : h`<button class="s4-button" data-variant="tonal" data-color="neutral" type="button" data-match-add="${kind}">${AP.icon('add')}${L.add}</button>`}</div>
      ${form && !open.key ? fields(kind) : ''}
      ${list.length ? h`<ul class="am-match-list">${few.map(function (x) {
        return form && open.key === x.key ? h`<li>${fields(kind, x)}</li>` : h`<li data-key="${x.key}"><div><b>${x.title}</b>${x.text ? h`<p class="am-muted">${x.text}</p>` : ''}</div>
          ${x.edit ? h`<button class="s4-icon-button" type="button" data-match-edit="${kind}" aria-label="Edit ${x.title}" data-tooltip="Edit">${AP.icon('edit')}</button>` : ''}<button class="s4-icon-button" type="button" data-match-remove="${kind}" aria-label="Remove ${x.title}" data-tooltip="Remove">${AP.icon('delete')}</button></li>`;
      })}</ul>` : form ? '' : h`<p class="am-muted">${L.none}</p>`}
      ${list.length > few.length ? h`<div><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-match-all="${kind}">Show All ${list.length}</button></div>` : ''}`);
  }
  function fields(kind, x) {
    var L = LISTS[kind];
    return h`<form class="am-match-form" novalidate aria-label="${x ? 'Edit ' + x.title : L.add}">${x ? h`<b>${x.title}</b>` : ''}${L.fields(x).filter(Boolean).map(function (f) {
      var id = 'match-' + f[0], o = f[2] || {}, value = x ? x.edit[f[0]] : '';
      if (o.choice) return h`<div class="am-line"><span class="am-grow">${f[1]}</span><div class="s4-button-group" id="${id}" data-connected data-select="single" data-fit="content" aria-label="${f[1]}">${o.choice.map(function (c) { return h`<button class="s4-button" type="button" value="${c}" aria-pressed="false">${c}</button>`; })}</div></div><p data-error-for="${f[0]}" role="alert" hidden></p>`;
      return h`<div class="s4-text-field">${o.rows ? h`<textarea id="${id}" name="${f[0]}" rows="${o.rows}" spellcheck="false">${value}</textarea>` : h`<input id="${id}" name="${f[0]}" autocomplete="off" spellcheck="false" value="${value}" ${o.list ? h`list="${id}-list"` : ''}>`}<label for="${id}">${f[1]}</label></div>${o.list ? h`<datalist id="${id}-list">${o.list().map(function (v) { return h`<option value="${v}"></option>`; })}</datalist>` : ''}`;
    })}<div class="am-dir-end"><span class="am-grow"></span><button class="s4-button" data-variant="text" data-color="neutral" type="button" data-match-cancel>Cancel</button><button class="s4-button" data-variant="tonal" data-color="neutral" type="submit">${x ? 'Save' : 'Add'}</button></div></form>`;
  }

  /* ---------- reading and saving ---------- */
  function take(r) {
    data = r; fill();
    if (S.snap && JSON.stringify(S.snap.notes) !== JSON.stringify(r.settings.notes)) { S.snap.notes = r.settings.notes; AP.emit('data'); }
  }
  function load() { var n = ++turn; return AP.api.match_settings().then(function (r) { if (n !== turn) return; if (AP.isError(r)) { if (!data) AP.say(r.error.message); } else take(r); }); }
  function change(kind, key, value) {
    /* one after the other, so the last answer is always the newest */
    return last = last.then(function () { turn++; return AP.api.change_setting(kind, key, value); }).then(function (r) {
      turn++;                                                     /* what was read meanwhile may be from before this */
      if (AP.isError(r)) return r;
      if (r.act) { AP.say('Saved', 'Undo', function () { S.undo(r.act); }); S.recheck(); }
      return r;
    });
  }
  /* what the file lost without History saying who changed it: back again, or left as it is */
  function settle(b) {
    b.disabled = true;
    last = last.then(function () { turn++; return AP.api.settle_lost(b.dataset.matchLost === 'back'); }).then(function (r) {
      turn++; b.disabled = false; if (AP.isError(r)) return AP.say(r.error.message);
      take(r); S.recheck();
    });
  }
  function shut(focus) { var o = open; open = null; if (!o || !data || !$('am-matching')) return; root.querySelector('[data-list="' + o.kind + '"]').textContent = ''; root.querySelector('[data-list="' + o.kind + '"]')._apHtml = null; lines(o.kind); if (focus) { var b = root.querySelector('[data-match-add="' + o.kind + '"]'); if (b) b.focus({ preventScroll: true }); } }
  function show(kind, key) {
    shut(); open = { kind: kind, key: key || '' }; lines(kind);
    var f = root.querySelector('.am-match-form input, .am-match-form textarea, .am-match-form button'); if (f) f.focus();
    if (kind === 'folder') suggest();
  }
  function suggest() {
    var c = company(); if (!c) return;
    (folders[c] ? Promise.resolve() : AP.api.stamp_folders(c).then(function (r) { if (!AP.isError(r)) folders[c] = r.folders; })).then(function () {
      var l = $('match-folder-list'); if (l && company() === c) AP.draw(l, h`${(folders[c] || []).map(function (v) { return h`<option value="${v}"></option>`; })}`);
    });
  }

  root.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b || !data || !b.closest('#am-matching')) return;
    var d = b.dataset, li = b.closest('[data-key]');
    if (d.matchLost) settle(b);
    else if (d.matchAdd) show(d.matchAdd);
    else if (d.matchEdit) show(d.matchEdit, li.dataset.key);
    else if ('matchCancel' in d) shut(true);
    else if (d.matchAll) { all[d.matchAll] = true; lines(d.matchAll); }
    else if (d.matchRemove) { b.disabled = true; change(d.matchRemove, li.dataset.key, null).then(function (r) { b.disabled = false; if (AP.isError(r)) AP.say(r.error.message); else take(r); }); }
    else if (b.closest('#match-company')) { $('match-folder').value = ''; setTimeout(suggest); }
  });
  function wrong(f, text) { var box = f.closest('.s4-text-field'); if (text) box.dataset.error = text; else box.removeAttribute('data-error'); }
  root.addEventListener('submit', function (e) {
    var form = e.target.closest('.am-match-form'); if (!form) return;
    e.preventDefault(); if (!open || open.busy) return;
    var o = open, value = {};
    form.querySelectorAll('[name]').forEach(function (f) { value[f.name] = f.value; wrong(f); });
    form.querySelectorAll('[data-error-for]').forEach(function (p) { p.hidden = true; });
    if ('value' in value) value = value.value;
    else { if ('accounts' in value) value.accounts = value.accounts.split('\n'); if ($('match-company')) value.company = company(); }
    o.busy = true;
    change(o.kind, o.key, value).then(function (r) {
      o.busy = false;
      if (!AP.isError(r)) { if (open === o) shut(true); return take(r); }
      var f = form.querySelector('[name="' + r.error.field + '"]'), p = form.querySelector('[data-error-for="' + r.error.field + '"]');
      if (f) { wrong(f, r.error.message); f.focus(); } else if (p) { p.textContent = r.error.message; p.hidden = false; } else AP.say(r.error.message);
    });
  });
  root.addEventListener('keydown', function (e) { if (e.key === 'Escape' && e.target.closest('.am-match-form')) { e.preventDefault(); shut(true); } });
  /* a number or a GL: saved when the person leaves it or presses Enter */
  root.addEventListener('change', function (e) {
    var t = e.target, id = t.dataset.match; if (!id || !data) return;
    var typed = t.value;
    waits[id] = (waits[id] || 0) + 1;
    change(id === 'GST' || id === 'QST' ? 'tax_gl' : 'number', id, typed).then(function (r) {
      waits[id]--;
      var newer = t.value !== typed || waits[id];                  /* typed again since: that one has its own answer */
      if (AP.isError(r)) { if (newer) return; return r.error.field ? wrong(t, r.error.message) : AP.say(r.error.message); }
      var s = r.settings; t.defaultValue = String(id in s ? s[id] : s.tax_gl[id] || '');
      if (!newer) { wrong(t); t.value = t.defaultValue; }
      take(r);
    });
  });
  /* the window can be closed before the field is left */
  function now() { var t = document.activeElement; if (t && t.dataset && t.dataset.match && data && t.value !== t.defaultValue && !t.closest('[data-error]')) t.dispatchEvent(new Event('change', { bubbles: true })); }
  window.addEventListener('blur', now);
  document.addEventListener('keydown', function (e) { if (e.key === 'Alt') now(); });

  function again() { if ($('am-matching')) load(); }
  AP.on('undone', function (act) { if (act.kind === 'setting') { var f = $('match-' + (act.undo || {}).item); if (f && $('am-matching')) { wrong(f); f.blur(); } again(); } });
  AP.on('snapshot', again);
  /* settings.js is loaded after this file */
  document.addEventListener('DOMContentLoaded', function () { AP.settings.add({ id: 'matching', label: 'Matching', icon: 'tune', draw: draw }, 'folder'); });
})();
