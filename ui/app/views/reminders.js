/* Reminders (AP_Design.md §5.7): the reminder tool without pasting. A list-detail split: left, one row per person due
   a reminder (counts by kind and a status word); right, the email as it would go (the same HTML Python writes into the
   .eml), with a Skip switch per line. Mode (Test / Draft / Send) is a connected button group, Test after every start.
   Nothing is sent in this build: Save Drafts writes .eml files, Send and Confirm Sent wait for Arko's OK. */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var SEND_LATER = 'Sending from AP is not switched on yet. For now, save the drafts and send them from Outlook.';
  var KIND_SHORT = { missing_po: 'PO', pending_approval: 'Approval', missing_gr: 'GR', vendor_setup: 'Vendor Setup' };
  var TONE = { Ready: 'primary', Held: 'tertiary', Check: 'error', Sent: '', Drafted: '' };
  var reload = null;   /* the coalescing load (AP.fresh), set in wire */
  var state = { mode: 'test', overview: null, person: null, skipped: [], preview: null, root: null };

  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  function dateText(iso) { return AP.invoices && iso ? AP.invoices.dateText(iso) : (iso || ''); }

  function html() {
    return '<div class="ap-rem">' +
      '<div class="ap-rem-bar">' +
        '<div class="s4-button-group" data-connected data-select="single" data-fit="content" data-rem-mode aria-label="Mode">' +
          '<button class="s4-button" type="button" value="test" aria-pressed="true">Test</button>' +
          '<button class="s4-button" type="button" value="draft">Draft</button>' +
          '<button class="s4-button" type="button" value="send">Send</button></div>' +
        '<p class="ap-rem-mode-note" data-rem-mode-note></p>' +
        '<span class="ap-rem-grow"></span>' +
        '<button class="s4-button" data-variant="text" type="button" data-rem-confirm disabled data-tooltip="' + esc(SEND_LATER) + '">Confirm Sent</button>' +
        '<button class="s4-button" data-variant="filled" type="button" data-rem-go>Save Drafts</button>' +
      '</div>' +
      '<div class="s4-banner ap-rem-banner" role="status" data-tone="tertiary" data-rem-banner hidden><span class="s4-icon" data-icon="info"></span><p class="s4-banner-text" data-rem-banner-text></p></div>' +
      '<div class="s4-split ap-rem-split" data-detail-title="Reminders">' +
        '<section class="s4-split-pane ap-rem-people" aria-label="People">' +
          '<div data-rem-list></div>' +
        '</section>' +
        '<section class="s4-split-pane ap-rem-detail" data-sticky aria-label="Email" data-rem-detail>' +
          '<div class="s4-row"><button class="s4-button" data-variant="text" type="button" data-split-back><span class="s4-icon" data-icon="back"></span>Reminders</button></div>' +
          '<div data-rem-pane></div>' +
        '</section>' +
      '</div>' +
    '</div>';
  }

  /* ---------- the people list ---------- */
  function counts(p) {
    var parts = [];
    Object.keys(KIND_SHORT).forEach(function (k) { if (p.counts[k]) parts.push(p.counts[k] + ' ' + KIND_SHORT[k]); });
    return parts.join(' · ');
  }
  function drawList(root) {
    var box = root.querySelector('[data-rem-list]'), o = state.overview;
    if (!o) { box.innerHTML = ''; return; }
    if (!o.people.length) {
      box.innerHTML = AP.views.empty({ icon: 'mail', title: 'Nobody Is Due a Reminder', text: 'Invoices that wait on a PO, an approval, a goods receipt or a vendor setup will list their person here.' });
      S4.init(box); drawPane(root); return;
    }
    var ready = o.people.filter(function (p) { return p.status === 'Ready'; });
    box.innerHTML = '<p class="ap-rem-summary">' + esc(plural(o.summary.ready, 'person', 'people')) + ' ready · ' + esc(plural(o.summary.lines, 'line', 'lines')) +
      (o.summary.held ? ' · ' + esc(String(o.summary.held)) + ' held' : '') + (o.summary.check ? ' · ' + esc(String(o.summary.check)) + ' to check' : '') + '</p>' +
      '<ul class="s4-list" role="listbox" aria-label="People due a reminder" data-dividers data-rem-people>' + o.people.map(function (p) {
        var tone = TONE[p.status];
        return '<li role="none"><div class="s4-list-item" role="option" tabindex="0" aria-selected="' + (p.person === state.person) + '" data-value="' + esc(p.person) + '" data-split-open>' +
          '<span class="s4-list-leading"><span class="s4-avatar">' + esc(initials(p.person)) + '</span></span>' +
          '<span class="s4-list-content"><span class="s4-list-headline">' + esc(p.person) + '</span>' +
            '<span class="s4-list-supporting">' + esc(counts(p)) + '</span></span>' +
          '<span class="s4-list-trailing"><span class="s4-status"' + (tone ? ' data-tone="' + tone + '"' : '') + ' title="' + esc(p.note) + '">' + esc(p.status) + '</span>' +
            (p.manager_copy ? '<span class="s4-list-supporting">Manager Copied</span>' : '') + '</span></div></li>';
      }).join('') + '</ul>';
    S4.init(box);
    var list = box.querySelector('[data-rem-people]');
    list.addEventListener('s4-change', function () {
      var sel = list.querySelector('[aria-selected="true"]'); if (sel) pick(root, sel.dataset.value);
    });
    list.querySelectorAll('[role="option"]').forEach(function (el) {
      el.addEventListener('click', function () { pick(root, el.dataset.value); });
    });
    var go = root.querySelector('[data-rem-go]');
    go.textContent = goLabel(ready.length);
  }
  function initials(name) {
    var w = String(name).replace(/[()]/g, '').split(/\s+/).filter(Boolean);
    return ((w[0] || '?')[0] + (w.length > 1 ? w[w.length - 1][0] : '')).toUpperCase();
  }
  function goLabel(n) {
    if (state.mode === 'test') return 'Save Test Drafts';
    if (state.mode === 'draft') return n ? 'Save ' + plural(n, 'Draft', 'Drafts') : 'Save Drafts';
    return n ? 'Send ' + plural(n, 'Email', 'Emails') : 'Send Emails';
  }

  /* ---------- the detail: the email and its lines ---------- */
  function pick(root, person) {
    if (person === state.person && state.preview) return;
    state.person = person; state.skipped = [];
    root.querySelectorAll('[data-rem-people] [role="option"]').forEach(function (el) { el.setAttribute('aria-selected', String(el.dataset.value === person)); });
    loadPreview(root);
  }
  function loadPreview(root) {
    var person = state.person; if (!person) { drawPane(root); return; }
    AP.api.reminders_preview(person, state.mode, state.skipped).then(function (r) {
      if (state.person !== person) return;
      if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
      if (r.person !== person) return;   /* the browser preview has one answer per person */
      state.preview = r; drawPane(root);
    });
  }
  function status(p) { return '<span class="s4-status"' + (TONE[p.status] ? ' data-tone="' + TONE[p.status] + '"' : '') + '>' + esc(p.status) + '</span>'; }
  function drawPane(root) {
    var pane = root.querySelector('[data-rem-pane]'), p = state.preview;
    if (!p || p.person !== state.person) {
      pane.innerHTML = AP.views.empty({ icon: 'mail', title: 'Pick a Person', text: 'The email AP would send them appears here, with each invoice line and a switch to skip it.' });
      S4.init(pane); return;
    }
    var m = p.email, head = '';
    if (m) {
      head = '<dl class="s4-dl ap-rem-head">' +
        '<div class="s4-dl-row"><dt>To</dt><dd>' + (m.to ? esc(m.to) : '<em>No email address</em>') + '</dd></div>' +
        '<div class="s4-dl-row"><dt>CC</dt><dd>' + (m.cc.length ? esc(m.cc.join(', ')) + ' <span class="ap-rem-why">(manager: ' + esc(m.manager_reason || '') + ')</span>' :
          (m.manager_missing ? 'No manager in the Directory' : '—')) + '</dd></div>' +
        '<div class="s4-dl-row"><dt>Subject</dt><dd>' + esc(m.subject) + '</dd></div>' +
        '<div class="s4-dl-row"><dt>Attachments</dt><dd>' + (m.attachments.length ? esc(m.attachments.join(', ')) : 'None') + '</dd></div></dl>';
    }
    var body = m
      ? '<div class="ap-email" data-rem-email aria-label="Email preview">' + m.html + '</div>'
      : AP.views.empty({ icon: 'mail', title: 'Every Line Is Skipped', text: 'Switch a line back on to see the email.' });
    var lines = p.lines.map(function (l) {
      var amount = AP.moneyHtml ? AP.moneyHtml(l.amount, l.currency) : esc(l.amount);
      return '<li class="ap-rem-line">' +
        '<label class="s4-switch"><input type="checkbox" role="switch" data-rem-skip="' + esc(l.key) + '"' + (l.skipped ? '' : ' checked') + '>' +
          '<span class="s4-switch-track"><span class="s4-switch-handle"></span></span><span class="s4-visually-hidden">Include ' + esc(l.vendor) + ' Inv. ' + esc(l.invoice_number) + '</span></label>' +
        '<span class="ap-rem-line-text"><b>' + esc(l.vendor) + ' Inv. ' + esc(l.invoice_number) + '</b>' +
          '<span class="ap-rem-line-meta">' + esc(KIND_SHORT[l.kind]) + (l.po ? ' · ' + esc(l.po) : '') + ' · Reminder ' + esc(String(l.reminder_no)) +
          (l.last_sent ? ' · Last ' + esc(dateText(l.last_sent)) : '') + (l.days_waiting != null ? ' · ' + esc(String(l.days_waiting)) + ' Days' : '') + '</span></span>' +
        amount + '<button class="s4-button" data-variant="text" type="button" data-rem-open="' + l.invoice_id + '" data-rem-label="' + esc(l.vendor + ' Inv. ' + l.invoice_number) + '">Open</button></li>';
    }).join('');
    pane.innerHTML =
      '<div class="ap-rem-title"><h2 class="s4-title-large">' + esc(p.person) + '</h2>' + status(p) + '</div>' +
      (p.note ? '<p class="ap-rem-note">' + esc(p.note) + '</p>' : '') +
      (p.warnings || []).map(function (w) { return '<p class="ap-rem-note"><span class="s4-status" data-tone="tertiary">Check</span> ' + esc(w) + '</p>'; }).join('') +
      (p.placeholder_wording ? '<div class="s4-banner" role="note" data-tone="secondary"><span class="s4-icon" data-icon="info"></span><p class="s4-banner-text">This is draft wording and may change before reminders go out for real.</p></div>' : '') +
      head +
      '<section class="s4-pane" aria-labelledby="rem-lines"><h3 class="s4-pane-title" id="rem-lines">Invoices in This Email</h3>' +
        '<p class="s4-pane-supporting">Each line shows the amount for this person and the whole invoice in the email. Switch a line off to leave it out.</p>' +
        '<ul class="ap-rem-lines">' + lines + '</ul></section>' +
      body;
    S4.init(pane);
    pane.querySelectorAll('[data-rem-skip]').forEach(function (cb) {
      cb.addEventListener('change', function () {
        var k = cb.getAttribute('data-rem-skip'), i = state.skipped.indexOf(k);
        if (cb.checked && i >= 0) state.skipped.splice(i, 1);
        if (!cb.checked && i < 0) state.skipped.push(k);
        loadPreview(root);
      });
    });
    pane.querySelectorAll('[data-rem-open]').forEach(function (b) {
      b.addEventListener('click', function () {
        S4.pages.open(document.querySelector('.s4-app'), 'invoice', { id: b.getAttribute('data-rem-open'), title: b.getAttribute('data-rem-label') });
      });
    });
  }

  /* ---------- loading, mode, saving ---------- */
  function applyMode(root) {
    var note = root.querySelector('[data-rem-mode-note]'), ban = root.querySelector('[data-rem-banner]');
    note.textContent = state.mode === 'test' ? 'Every email is addressed to you only.' :
      state.mode === 'draft' ? 'Drafts are saved as files; nobody is emailed.' : 'Sending from AP is not switched on yet.';
    ban.hidden = state.mode !== 'send';
    root.querySelector('[data-rem-banner-text]').textContent = SEND_LATER;
    root.querySelector('[data-rem-go]').disabled = state.mode === 'send';
  }
  function load(root) {
    applyMode(root);
    return AP.api.reminders_overview(state.mode).then(function (o) {
      if (AP.isError(o)) { root.querySelector('[data-rem-list]').innerHTML = AP.views.empty({ icon: 'warning', title: 'Couldn’t Read the Reminders', text: o.error.message }); S4.init(root); return; }
      state.overview = o;
      if (!o.people.some(function (p) { return p.person === state.person; })) { state.person = null; state.preview = null; state.skipped = []; }
      if (!state.person && o.people.length) state.person = o.people[0].person;
      drawList(root);
      loadPreview(root);
    });
  }
  function save(root) {
    if (state.mode === 'send') { S4.snackbar({ text: SEND_LATER }); return; }
    var mode = state.mode;
    AP.api.reminders_save_drafts(mode, state.skipped.length && state.person ? state.skipped : [], null).then(function (r) {
      if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
      var n = r.saved.length, skipped = r.left_out.length;
      S4.snackbar({ text: n ? 'Saved ' + plural(n, 'draft', 'drafts') + (mode === 'test' ? ' to you' : '') + (skipped ? '; ' + skipped + ' left out' : '') + '.' : 'Nothing to save: ' + (skipped ? skipped + ' left out.' : 'nobody is due.') });
      if (n) AP.emit('reminders-saved', r);
      reload();
    });
  }
  function wire(section) {
    var root = state.root = section;
    section.dataset.width = 'full';   /* the same width rule as Invoices, Record in SAP and Payments */
    var group = root.querySelector('[data-rem-mode]');
    group.addEventListener('s4-change', function (e) {
      var v = (e.detail && e.detail.value) || '';
      if (v !== 'test' && v !== 'draft' && v !== 'send') return;
      state.mode = v; state.preview = null; reload();
    });
    root.querySelector('[data-rem-go]').addEventListener('click', function () { save(root); });
    AP.commandsFor('reminders', [
      { id: 'reminders.saveDrafts', label: 'Save Reminder Drafts', group: 'Reminders', keywords: 'reminders drafts email', enabled: function () { return state.mode !== 'send'; }, run: function () { save(root); } },
      { id: 'reminders.confirmSent', label: 'Confirm Sent', group: 'Reminders', enabled: function () { return false; }, run: function () {} }
    ]);
    reload = AP.fresh(root, function () { return load(root); });
    reload();
    AP.on('backend', reload);
  }

  AP.reminders = { state: state, reload: function () { if (reload) return reload(); } };
  AP.views.register('reminders', { html: html, wire: wire });
})();
