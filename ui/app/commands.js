/* What AP can do, written once: the palette, the shortcuts and the buttons in the bar all come from this list. While a
   person types in the palette, the invoices, vendors, POs, PRs and GRs that match are added on top of it. */
(function () {
  var AP = window.AP, S = AP.store;
  function ready() { return S.phase === 'ready'; }
  function view() { var v = document.querySelector('.s4-nav-rail .s4-nav-item[aria-current]'); return v ? v.dataset.view : 'today'; }
  var EXPORT = ['today', 'orders', 'files', 'shared', 'invoices', 'metrics'];
  function say(r) { if (AP.isError(r)) AP.say(r.error.message); }

  S4.commands.add([
    { id: 'refresh', label: 'Refresh', group: 'AP', icon: 'refresh', shortcut: 'f5', keywords: 'reload update read tracker exports', enabled: function () { return !!S.setup && S.setup.ready && !S.refreshing; }, run: function () { S.refresh(); } },
    { id: 'export', label: 'Export to Excel', group: 'AP', icon: 'export', keywords: 'spreadsheet save download', enabled: function () { return ready() && EXPORT.indexOf(view()) >= 0 && !S4.pages.current(AP.app()); }, run: function () {
      /* the rows on screen: a list when something narrows them, null for all */
      var v = view(), from = { today: AP.today, orders: AP.ordersView, shared: AP.sharedView, invoices: AP.invoicesView }[v], ids = from ? from.ids() : null;
      if (ids && !ids.length) return AP.say('There is nothing in this list to export.');
      AP.api.export_excel(v, ids).then(function (r) {
        if (AP.isError(r)) return AP.say(r.error.message);
        AP.say(r.name + ' saved', 'Open', function () { AP.api.open_export(r.name).then(say); });
      });
    } },
    { id: 'tracker', label: 'Open Tracker', group: 'AP', icon: 'table', keywords: 'excel spreadsheet', enabled: ready, run: AP.openTracker },
    { id: 'find', label: 'Find an Invoice', group: 'AP', icon: 'search', shortcut: 'mod+f', enabled: ready, run: function () {
      var box = document.querySelector('.s4-subpage[data-page="pdf"]:not([hidden]) input') || document.querySelector('.s4-view:not([hidden]) .s4-search-input');
      if (box && box.getClientRects().length) { box.focus(); box.select(); } else AP.invoicesView.search();
    } },
    { id: 'reminders', label: 'Review and Send Reminders', group: 'Reminders', icon: 'mail', keywords: 'email outlook gr po', enabled: function () { return ready() && AP.remindersView.any(); }, run: function () { AP.remindersView.review(); } },
    { id: 'directory', label: 'Open the Directory', group: 'Reminders', icon: 'people', keywords: 'email address manager', enabled: function () { return ready() && AP.remindersView.loaded(); }, run: function () { AP.remindersView.directory(); } },
    { id: 'folder', label: 'Choose Folder', group: 'AP', icon: 'folder', run: function () { AP.choose(); } },
    { id: 'copy', label: 'Copy and Go to Cell', group: 'Today', icon: 'copy', enabled: function () { return AP.today.any() && view() === 'today'; }, run: function () { AP.today.copy(); } },
    { id: 'undo', label: 'Undo the Last Mark', group: 'Today', icon: 'undo', enabled: function () { return AP.today.canUndo(); }, run: function () { AP.today.undo(); } },
    { id: 'recording', label: 'Show Invoices Ready to Record', group: 'Invoices', icon: 'bills', enabled: ready, run: function () { AP.invoicesView.show('ready'); } },
    { id: 'paying', label: 'Show Invoices to Be Paid', group: 'Invoices', icon: 'wallet', enabled: ready, run: function () { AP.invoicesView.show('to_pay'); } }
  ]);
  /* the screen or page in front changed: say again what can be done here (once it is really in front) */
  var soon = 0;
  function again() { clearTimeout(soon); soon = setTimeout(function () { S4.commands.refresh(); soon = setTimeout(S4.commands.refresh, 600); }, 60); }
  document.addEventListener('s4-change', function (e) { if (e.detail && e.detail.view) again(); });
  document.addEventListener('s4-open', again, true);
  document.addEventListener('s4-close', again, true);
  window.addEventListener('hashchange', again); window.addEventListener('popstate', again);

  /* ---------- searching the snapshot from the palette ---------- */
  var MAX = 8, added = [];
  function clear() { added.forEach(function (id) { S4.commands.remove(id); }); added = []; }
  function results(q) {
    var hit = AP.matcher(q), out = [], vendors = {};
    if (q.trim().length < 2 || !S.snap) return out;
    function take(list, max) { out = out.concat(list.slice(0, max)); }
    var inv = S.snap.invoices.filter(function (i) { return hit([i.vendor, i.number, i.requestor, i.prpo, AP.plain(i.amount), AP.money(i.amount, i.currency), 'invoice'].join(' ')); });
    inv.sort(function (a, b) { return S.OPEN.indexOf(b.stage) - S.OPEN.indexOf(a.stage) > 0 && S.OPEN.indexOf(a.stage) < 0 ? 1 : S.OPEN.indexOf(b.stage) < 0 && S.OPEN.indexOf(a.stage) >= 0 ? -1 : 0; });
    take(inv.map(function (i) { return { label: 'Invoice ' + i.number + ', ' + i.vendor + ', ' + S.amount(i), icon: 'bills', run: function () { AP.open('invoice', i.id); } }; }), MAX);
    S.orders().forEach(function (x) { if (hit([x.pr ? 'PR' : 'PO', x.no, x.o.vendor, x.o.text, x.o.owner].join(' '))) vendors['#' + x.no] = { label: (x.pr ? 'PR ' : 'PO ') + x.no + ', ' + (x.o.vendor || x.o.text), icon: 'cart', run: function () { AP.open('order', x.no); } }; });
    take(Object.keys(vendors).map(function (k) { return vendors[k]; }), MAX);
    var grs = [];
    S.snap.pos.forEach(function (p) { p.grs.forEach(function (g) { if (/\d{3}/.test(q) && hit('GR ' + g.doc + ' ' + g.reference)) grs.push({ label: 'GR ' + g.doc + ', on PO ' + p.number, icon: 'tick', run: function () { AP.open('order', p.number); } }); }); });
    take(grs, 5);
    var names = {};
    S.snap.invoices.forEach(function (i) { names[i.vendor] = (names[i.vendor] || 0) + 1; });
    take(Object.keys(names).filter(function (n) { return hit(n + ' vendor'); }).map(function (n) { return { label: 'All Invoices from ' + n, icon: 'account', run: function () { AP.invoicesView.show('', n); } }; }), 4);
    return out;
  }
  function look(e) {
    var box = e.target; if (!box.closest || !box.closest('.s4-palette') || box.tagName !== 'INPUT') return;
    clear();
    added = results(box.value).map(function (r, n) { return Object.assign(r, { id: 'found.' + n, group: 'Found', keywords: box.value }); });
    if (added.length) { S4.commands.add(added); added = added.map(function (r) { return r.id; }); }
  }
  document.addEventListener('input', look, true);
  document.addEventListener('search', look, true);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && e.target.closest && e.target.closest('.s4-palette')) clear(); }, true);
  document.addEventListener('s4-close', function (e) { if (e.target.closest && e.target.closest('.s4-palette')) setTimeout(clear, 600); }, true);
  document.addEventListener('s4-open', function (e) { var box = e.target.querySelector && e.target.matches('.s4-palette') && e.target.querySelector('input'); if (box) { box.placeholder = 'Invoice, Vendor, PO, GR or Command'; box.setAttribute('aria-label', 'Search invoices, vendors, POs, GRs and commands'); } }, true);
})();
