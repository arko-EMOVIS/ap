/* SAP Data (AP_Design.md §5.9): the export files in the SAP Exports folder, Load Today's Exports, and what the last load
   changed. Python does the work (sapdata_state, sapdata_load); this view only draws it. Shared with Overview and Match as
   AP.sapdata (helpers used at run time, after every view file has loaded). */
(function () {
  var AP = window.AP = window.AP || {};
  var esc = function (t) { return t == null ? '' : AP.esc(t); };
  var app = function () { return document.querySelector('.s4-app'); };
  var busy = false, section = null, trail = [];

  /* run open() now when a page is open or the Invoices register is showing; otherwise choose Invoices first */
  function go(a, open) {
    var inv = a.querySelector('.s4-view[data-view="invoices"]');
    if (S4.pages.depth(a) || (inv && !inv.hidden)) { open(); return; }
    S4.app.go(a, 'invoices');
    setTimeout(open, 0);
  }

  /* the pages open now, bottom to top, kept from the pages' own s4-open and s4-close (Orion's stack is private) */
  document.addEventListener('s4-open', function (e) {
    var name = e.target && e.target.dataset && e.target.dataset.page; if (!name) return;
    var id = String((e.detail && e.detail.id) || '');
    if (trail.length && trail[trail.length - 1].name === name) trail[trail.length - 1].id = id; else trail.push({ name: name, id: id });
  });
  document.addEventListener('s4-close', function (e) {
    var name = e.target && e.target.dataset && e.target.dataset.page; if (!name) return;
    trail = trail.filter(function (t) { return t.name !== name; });
  });
  function openPage(name, id, title) {
    var a = app(), key = String(id), at = -1;
    trail.forEach(function (t, i) { if (t.name === name) at = i; });
    if (at >= 0 && at < trail.length - 1) {
      if (trail[at].id === key) { history.go(-(trail.length - 1 - at)); return; }
      /* back to the view through the browser's history (reset would leave stale entries that Back then replays as
         Forward); open the page once the stack has emptied */
      S4.pages.home(a);
      var tries = 0;
      (function wait() {
        if ((S4.pages.depth(a) || !a.querySelector('.s4-view:not([hidden])')) && ++tries < 60) { setTimeout(wait, 30); return; }
        setTimeout(function () { go(a, function () { S4.pages.open(a, name, { id: key, title: title }); }); }, 0);
      })();
      return;
    }
    go(a, function () { S4.pages.open(a, name, { id: key, title: title }); });
  }

  function dateText(iso) { return AP.invoices ? AP.invoices.dateText(iso) : (iso || ''); }
  function when(iso) {
    var d = new Date(iso); if (isNaN(d)) return iso || '';
    return d.toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' });
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
  function size(bytes) {
    if (bytes == null) return '';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + ' KB';
    return (bytes / 1024 / 1024).toFixed(1) + ' MB';
  }

  /* ---------- shared with Overview and Match ---------- */
  AP.sapdata = {
    plural: plural, when: when,
    /* the Invoices register filtered (S4.filter's own state; the register's filter is made once its rows arrive) */
    showInvoices: function (f) {
      S4.app.go(app(), 'invoices');
      var tries = 0;
      (function apply() {
        var flt = AP.invoices && AP.invoices.state.filter;
        if (!flt) { if (++tries < 40) setTimeout(apply, 100); return; }
        flt.state = { q: '', f: JSON.parse(JSON.stringify(f || {})), sort: null };
        flt.view = flt.views[0].id; flt.after();
      })();
    },
    /* Pages the way Orion intends: S4.pages.open pushes onto the stack from whatever is showing (a page or a view), so
       the one below is hidden and Back returns to it. Switching views while a page is open would empty the stack and
       leave the old page showing. A view is chosen first only when no page is open and the Invoices register is not
       the view on screen, so Back lands on the register. A page that is already further down the stack is never pushed
       a second time (one element cannot sit twice): the same record goes back to it, another record closes the stack
       and opens fresh from the view. */
    openInvoice: function (id, label) { openPage('invoice', id, label || 'Invoice'); },
    openMatch: function (id, label) { openPage('match', id, 'Match · ' + (label || 'Invoice')); },
    /* a list of invoices, each a link to its page */
    invoiceList: function (items, note) {
      if (!items || !items.length) return '';
      return '<ul class="s4-list ap-sd-list" data-density="compact">' + items.map(function (x) {
        var extra = note ? note(x) : '';
        return '<li><button type="button" class="s4-list-item" data-open-invoice="' + x.id + '" data-label="' + esc(x.label) + '">' +
          '<span class="s4-list-content"><span class="s4-list-headline">' + esc(x.label) + '</span>' +
          (extra ? '<span class="s4-list-supporting">' + esc(extra) + '</span>' : '') + '</span>' +
          '<span class="s4-list-trailing"><span class="s4-list-amount">' + AP.moneyHtml(x.amount, x.currency) + '</span></span></button></li>';
      }).join('') + '</ul>';
    },
    wireLinks: function (box) {
      box.addEventListener('click', function (e) {
        var b = e.target.closest('[data-open-invoice]'); if (!b || !box.contains(b)) return;
        AP.sapdata.openInvoice(+b.getAttribute('data-open-invoice'), b.getAttribute('data-label'));
      });
    },
    load: load
  };

  /* ---------- the view ---------- */
  function html() {
    return '<div class="ap-sd" data-sd-root>' +
      '<div class="s4-states" data-sd-states data-state="loading">' +
        '<div data-when="loading" class="ap-sd-skeleton"><div class="s4-skeleton" data-shape="card"></div><div class="s4-skeleton" data-shape="card"></div></div>' +
        '<div data-when="ready" data-sd-body></div>' +
        AP.views.empty({ when: 'error', icon: 'warning', title: 'Couldn’t Read SAP Data', text: 'AP could not look at the SAP Exports folder. Nothing was changed.', textAttrs: 'data-sd-error' }) +
      '</div></div>';
  }

  var TONE = { 'Loaded': '', 'Not Loaded': 'warning', 'Missing': 'error', 'Cannot Read': 'error', 'Not There': '', 'Not Used': '' };
  function stateWord(f) {
    var tone = TONE[f.state] != null ? TONE[f.state] : '';
    return '<span class="s4-status"' + (tone ? ' data-tone="' + tone + '"' : '') + '>' + esc(f.state) + '</span>';
  }
  function ageWord(f) {
    if (!f.name) return '<span class="ap-sd-quiet">—</span>';
    var tone = f.age_days === 0 ? 'primary' : 'error';
    return '<span class="s4-status" data-tone="' + tone + '">' + esc(f.age_word) + '</span>';
  }

  function filesPane(st) {
    var folder = st.folder, last = st.last_load;
    var rows = folder.files.map(function (f) {
      return '<tr>' +
        '<td data-primary><span class="ap-sd-kind">' + esc(f.title) + '</span>' + (f.required ? '' : '<span class="ap-sd-quiet ap-sd-sub">Optional</span>') + '</td>' +
        '<td data-wrap>' + (f.name ? '<span class="ap-sd-file">' + esc(f.name) + '</span><span class="ap-sd-quiet ap-sd-sub">' + esc(size(f.size)) + '</span>' : '<span class="ap-sd-quiet">' + (f.kind === 'vendor_list' ? 'AP has no vendor master export yet' : 'Not in the folder') + '</span>') + '</td>' +
        '<td class="s4-num">' + (f.modified ? esc(dateText(f.date)) + '<span class="ap-sd-quiet ap-sd-sub">' + esc(f.modified.slice(11, 16)) + '</span>' : '') + '</td>' +
        '<td>' + (f.kind === 'vendor_list' ? '' : ageWord(f)) + '</td>' +
        '<td class="s4-num">' + (f.rows != null ? f.rows.toLocaleString() : '') + '</td>' +
        '<td>' + stateWord(f) + '</td></tr>';
    }).join('');
    var can = folder.can_load;
    return '<section class="s4-pane ap-sd-files" aria-labelledby="sd-files-title">' +
      '<div class="ap-sd-head"><div><h2 class="s4-pane-title" id="sd-files-title">Exports in the SAP Exports Folder</h2>' +
        '<p class="s4-pane-supporting">The newest file of each kind. Loading reads them (never changes them) and works out every open invoice’s flags and status.</p></div>' +
        '<button class="s4-button" data-variant="filled" type="button" data-cmd="exports.load"' + (can ? '' : ' disabled') + '><span class="s4-icon" data-icon="refresh"></span>Load Today’s Exports</button></div>' +
      (can ? '' : '<p class="ap-sd-why" data-sd-why>' + esc(folder.why_not || '') + '</p>') +
      '<div class="s4-table-wrap"><table class="s4-table ap-sd-table"><caption class="s4-visually-hidden">Export files</caption><thead><tr>' +
        '<th scope="col" data-primary>Kind</th><th scope="col">File</th><th scope="col" class="s4-num">Saved</th><th scope="col">Age</th><th scope="col" class="s4-num">Rows</th><th scope="col">Loaded</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<p class="ap-sd-note"><span class="s4-icon" data-icon="info"></span>' + esc(st.vendor_list) + '</p>' +
      (last ? '' : '<p class="ap-sd-note">No exports have been loaded yet.</p>') +
    '</section>';
  }

  function stat(label, n, meta) {
    return '<div class="s4-stat"><span class="s4-stat-label">' + esc(label) + '</span><span class="s4-stat-value">' + n + '</span>' + (meta ? '<span class="s4-stat-meta">' + esc(meta) + '</span>' : '') + '</div>';
  }
  function group(title, body) {
    return body ? '<div class="ap-sd-group"><h3 class="s4-title-small">' + esc(title) + '</h3>' + body + '</div>' : '';
  }
  function lastPane(last) {
    if (!last) {
      return '<section class="s4-pane ap-sd-last" aria-label="Last load">' +
        AP.views.empty({ icon: 'refresh', title: 'Nothing Loaded Yet', text: 'Save today’s four SAP exports in the SAP Exports folder, then press Load Today’s Exports. AP then works out every open invoice’s flags.' }) + '</section>';
    }
    var t = last.totals || {};
    var flags = (last.raised || []).map(function (x) { return { id: x.id, label: x.label, amount: x.amount, currency: x.currency, note: 'Raised: ' + x.flag + (x.note ? ' · ' + x.note : '') }; })
      .concat((last.cleared || []).map(function (x) { return { id: x.id, label: x.label, amount: x.amount, currency: x.currency, note: 'Cleared: ' + x.flag }; }));
    var L = AP.sapdata.invoiceList;
    return '<section class="s4-pane ap-sd-last" aria-labelledby="sd-last-title">' +
      '<div class="ap-sd-head"><div><h2 class="s4-pane-title" id="sd-last-title">Last Load</h2>' +
      '<p class="s4-pane-supporting">Exports of ' + esc(dateText(last.as_of)) + ', loaded ' + esc(when(last.at)) + ' by ' + esc(last.by) + '. Open invoices: ' + ((last.counts || {}).open || 0) + ', of which ' + ((last.counts || {}).ready || 0) + ' Ready to Record.</p></div></div>' +
      '<div class="s4-stat-row">' + stat('Now Ready to Record', t.became_ready || 0) + stat('Back to Pending', t.back_to_pending || 0) +
        stat('Flags Raised', t.raised || 0) + stat('Flags Cleared', t.cleared || 0) + '</div>' +
      '<div class="ap-sd-groups">' +
        group('Now Ready to Record', L(last.became_ready, function () { return 'GR in place by the calculation'; })) +
        group('Back to Pending', L(last.back_to_pending, function (x) { return x.reason; })) +
        group('Requisitions That Became POs', L(last.pr_to_po, function (x) { return 'PR ' + x.pr + ' → PO ' + x.po; })) +
        group('Already in SAP (Vendor Items)', L(last.posted, function (x) { return 'SAP document ' + x.document_number + ' (' + x.strength + '): ' + x.reason + '. Confirm Recorded when it is.'; })) +
        group('Flags Raised and Cleared', L(flags, function (x) { return x.note; })) +
      '</div>' +
      (!(t.became_ready || t.back_to_pending || t.raised || t.cleared) ? '<p class="ap-sd-note">Nothing changed at this load.</p>' : '') +
    '</section>';
  }
  function historyPane(list) {
    if (!list || list.length < 2) return '';
    return '<section class="s4-pane ap-sd-history" aria-labelledby="sd-hist-title"><h2 class="s4-pane-title" id="sd-hist-title">Earlier Loads</h2>' +
      '<ul class="s4-list" data-density="compact">' + list.slice(1).map(function (l) {
        return '<li><div class="s4-list-item"><span class="s4-list-content"><span class="s4-list-headline">Exports of ' + esc(dateText(l.as_of)) + '</span>' +
          '<span class="s4-list-supporting">' + esc(when(l.at)) + ' · ' + esc(l.by) + '</span></span>' +
          '<span class="s4-list-trailing"><span class="s4-list-supporting">' + plural(l.became_ready, 'Now Ready', 'Now Ready') + ' · ' + l.back_to_pending + ' Back</span></span></div></li>';
      }).join('') + '</ul></section>';
  }

  function draw(st) {
    var body = section.querySelector('[data-sd-body]');
    var banner = '';
    if (st.last_load && st.last_load.as_of && st.last_load.as_of < st.today) {
      banner = '<div class="s4-banner" role="status" data-tone="error"><span class="s4-icon" data-icon="warning"></span>' +
        '<p class="s4-banner-text">The exports AP last loaded are from ' + esc(dateText(st.last_load.as_of)) + '. No invoice can become Ready to Record until today’s are loaded.</p></div>';
    }
    body.innerHTML = banner + '<div class="ap-sd-grid"><div class="ap-sd-col">' + filesPane(st) + historyPane(st.loads) + '</div>' +
      '<div class="ap-sd-col">' + lastPane(st.last_load) + '</div></div>';
    S4.init(body);
    S4.states.set(section.querySelector('[data-sd-states]'), 'ready');
    S4.commands.refresh();
  }
  var lastState = null;
  function refresh() {
    if (!section) return Promise.resolve();
    return AP.api.sapdata_state().then(function (st) {
      if (AP.isError(st)) {
        section.querySelector('[data-sd-error]').textContent = st.error.message;
        S4.states.set(section.querySelector('[data-sd-states]'), 'error'); lastState = null; S4.commands.refresh(); return;
      }
      lastState = st; draw(st); statusBar(st);
    });
  }

  function load() {
    if (busy) return;
    busy = true; S4.commands.refresh();
    var btn = section && section.querySelector('[data-cmd="exports.load"]');
    if (btn) { btn.disabled = true; btn.lastChild.textContent = 'Loading…'; }
    S4.snackbar({ text: 'Loading today’s SAP exports…' });
    AP.api.sapdata_load().then(function (r) {
      busy = false;
      if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); refresh(); return; }
      var t = r.load.totals || {};
      S4.snackbar({ text: 'Loaded. ' + plural(t.became_ready || 0, 'invoice') + ' now Ready to Record, ' + (t.back_to_pending || 0) + ' back to Pending.' });
      refresh();
      AP.emit('exports-loaded', r.load);
      AP.emit('record-changed', { source: 'sapdata' });
      if (AP.invoices && AP.invoices.reload) AP.invoices.reload();
    });
  }

  /* the status bar's export date (index.html's "SAP Exports" item): error-toned when not today's (§5.9) */
  function statusBar(st) {
    var item = document.getElementById('sb-exports') || Array.prototype.filter.call(document.querySelectorAll('.s4-statusbar-item'), function (el) {
      return /SAP Exports/.test(el.textContent);
    })[0];
    if (!item) return;
    var last = st && st.last_load, text = last ? 'SAP Exports: ' + dateText(last.as_of) : 'SAP Exports: None Loaded';
    var icon = item.querySelector('.s4-icon');
    item.textContent = ''; if (icon) item.appendChild(icon); item.appendChild(document.createTextNode(text));
    if (!last || last.as_of < st.today) item.setAttribute('data-tone', 'error'); else item.removeAttribute('data-tone');
  }
  AP.sapdata.statusBar = statusBar;

  function wire(s) {
    register();
    section = s;
    s.dataset.width = 'full';  /* ap.js reads it when the view shows: the panes use the window's width */
    AP.sapdata.wireLinks(s);
    refresh();
    AP.on('backend', refresh);
    AP.on('lines-changed', refresh);
    new MutationObserver(function () { if (!s.hidden) refresh(); }).observe(s, { attributes: true, attributeFilter: ['hidden'] });
  }

  /* the commands: Load Today's Exports (File menu, F5) and Match (the invoice page's Match button) */
  var current = function () {
    var open = AP.invoicePage && AP.invoicePage.isOpen() && AP.invoicePage.current();
    return open || (AP.invoices && AP.invoices.current()) || null;
  };
  var COMMANDS = [
    { id: 'exports.load', label: 'Load Today’s Exports', group: 'File', icon: 'refresh', shortcut: 'f5', keywords: 'sap exports po gr refresh flags',
      enabled: function () { return !busy && !!(lastState ? lastState.folder.can_load : true); }, run: load },
    { id: 'invoice.match', label: 'Match', group: 'Invoice', icon: 'search', keywords: 'po gr goods receipt lines match sap',
      enabled: function () { return !!current(); },
      run: function () { var r = current(); if (r) AP.sapdata.openMatch(r.id, AP.invoices.label(r)); } }
  ];
  /* AP.commandsFor is callable at load once it lives in views.js; until then (commands.js loads after this file) the
     commands are registered from wire, which runs before AP.setupCommands */
  var registered = false;
  function register() { if (!registered && AP.commandsFor) { registered = true; AP.commandsFor('sapdata', COMMANDS); } }
  register();

  AP.views.register('sapdata', { html: html, wire: wire });
})();
