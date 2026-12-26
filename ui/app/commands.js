/* What AP can do, written once: the menus, the shortcuts, the command list (Ctrl+K) and buttons with data-cmd all come
   from here. Finding an invoice is the search's work (search.js), not this list's. */
(function () {
  var AP = window.AP, S = AP.store;
  function ready() { return S.phase === 'ready'; }
  AP.view = function () { var v = document.querySelector('.s4-nav-rail .s4-nav-item[aria-current]'); return !v ? 'today' : v.dataset.view === 'sap' ? AP.filing.now() : v.dataset.view; };
  function onToday() { return ready() && AP.view() === 'today' && AP.today.any() && !S4.pages.current(AP.app()); }
  function go(v) { return function () { AP.go(v); }; }

  S4.commands.add([
    { id: 'refresh', label: 'Refresh', group: 'File', icon: 'refresh', shortcut: 'f5', keywords: 'reload update read tracker exports', enabled: function () { return !!S.setup && S.setup.ready && !S.refreshing; }, run: function () { S.refresh(); } },
    { id: 'export', label: 'Export to Excel…', group: 'File', icon: 'export', shortcut: 'mod+e', keywords: 'spreadsheet save download', enabled: function () { return ready() && AP.exporter.can(AP.view()); }, run: function () { AP.exporter.open(AP.view()); } },
    { id: 'tracker', label: 'Open Tracker', group: 'File', icon: 'table', keywords: 'excel spreadsheet', enabled: ready, run: AP.openTracker },
    { id: 'folder', label: 'Choose AP Folder…', group: 'File', icon: 'folder', run: function () { AP.choose(); } },
    { id: 'emails', label: 'Choose Email Folder…', group: 'File', icon: 'mail', enabled: ready, run: function () { AP.newView.choose(); } },
    { id: 'close', label: 'Close AP', group: 'File', icon: 'close', keywords: 'quit exit', run: function () { AP.api.window_action('close'); } },
    { id: 'undo', label: 'Undo', group: 'Edit', icon: 'undo', shortcut: 'mod+z', enabled: function () { return !!S.lastAct() || S.saving > 0; }, run: function () { S.undo(); } },
    { id: 'find', label: 'Search', group: 'Edit', icon: 'search', shortcut: 'mod+f', enabled: ready, run: function () {
      var pdf = document.querySelector('.s4-subpage[data-page="pdf"]:not([hidden]) input');
      if (pdf) { pdf.focus(); pdf.select(); } else AP.search.focus();
    } },
    { id: 'larger', label: 'Larger Text', group: 'View', icon: 'add', keywords: 'zoom bigger size', enabled: function () { return AP.look.zoom() < 150; }, run: function () { AP.look.step(1); } },
    { id: 'smaller', label: 'Smaller Text', group: 'View', icon: 'minus', keywords: 'zoom size', enabled: function () { return AP.look.zoom() > 90; }, run: function () { AP.look.step(-1); } },
    { id: 'normal', label: 'Normal Text Size', group: 'View', keywords: 'zoom reset 100', enabled: function () { return AP.look.zoom() !== 100; }, run: function () { AP.look.set(100); } },
    { id: 'dark', label: 'Switch Light and Dark', group: 'View', icon: 'dark-mode', keywords: 'theme mode', run: function () { var m = S4.theme().mode, dark = m === 'dark' || (m !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches); S4.theme({ mode: dark ? 'light' : 'dark' }); AP.emit('look'); } },
    { id: 'copy', label: 'Copy and Go to Cell', group: 'Invoice', icon: 'copy', enabled: onToday, run: function () { AP.today.copy(); } },
    { id: 'reminders', label: 'Open Reminder Emails in Outlook', group: 'Invoice', icon: 'mail', keywords: 'email send gr po', enabled: function () { return ready() && AP.remindersView.any(); }, run: function () { AP.go('reminders'); } },
    { id: 'directory', label: 'People and Emails', group: 'Invoice', icon: 'people', keywords: 'directory email address manager', enabled: function () { return ready() && AP.remindersView.loaded(); }, run: function () { AP.remindersView.directory(); } },
    { id: 'go.today', label: 'Today', group: 'Go', icon: 'inbox', shortcut: 'mod+1', enabled: ready, run: go('today') },
    { id: 'go.new', label: 'New Invoices', group: 'Go', icon: 'document', shortcut: 'mod+2', keywords: 'email msg pdf save pending', enabled: ready, run: go('new') },
    { id: 'go.reminders', label: 'Reminders', group: 'Go', icon: 'mail', shortcut: 'mod+3', enabled: ready, run: go('reminders') },
    { id: 'go.files', label: 'File Issues', group: 'Go', icon: 'folder', keywords: 'files misplaced missing rename pdf folder', enabled: ready, run: go('files') },
    { id: 'go.shared', label: 'Shared Invoices', group: 'Go', icon: 'people', shortcut: 'mod+4', enabled: ready, run: go('shared') },
    { id: 'go.orders', label: 'Purchase Orders', group: 'Go', icon: 'cart', shortcut: 'mod+5', enabled: ready, run: go('orders') },
    { id: 'go.metrics', label: 'Metrics', group: 'Go', icon: 'chart', shortcut: 'mod+9', enabled: ready, run: go('metrics') },
    { id: 'go.accrual', label: 'Accrual', group: 'Go', icon: 'calendar', shortcut: 'mod+8', keywords: 'month end close gl wbs cost center coding', enabled: ready, run: go('accrual') },
    { id: 'go.record', label: 'Record in SAP', group: 'Go', icon: 'checklist', shortcut: 'mod+6', keywords: 'ready to record miro fb60 enter copy gl cost center wbs', enabled: ready, run: go('record') },
    { id: 'go.sap', label: 'Invoice Filing', group: 'Go', icon: 'tag', shortcut: 'mod+7', keywords: 'stamp file sap numbers stamp 5500 1500 payment recorded file move pdf', enabled: ready, run: go('sap') },
    { id: 'go.history', label: 'History', group: 'Go', icon: 'history', shortcut: 'mod+h', enabled: ready, run: go('history') },
    { id: 'settings', label: 'Settings', group: 'File', icon: 'settings', shortcut: 'mod+comma', enabled: ready, run: go('settings') },
    { id: 'keys', label: 'Keyboard Shortcuts', group: 'Help', icon: 'info', enabled: ready, run: function () { AP.settings.show('keys'); } },
    { id: 'updates', label: 'Check for Updates', group: 'Help', icon: 'download', keywords: 'version new beta', enabled: function () { return ready() && AP.updates.can(); }, run: function () { AP.settings.show('updates'); AP.updates.check(); } },
    { id: 'about', label: 'About AP', group: 'Help', icon: 'info', enabled: ready, run: function () { AP.settings.show('about'); } }
  ]);
  S4.commands.menu('ap', [
    { label: 'File', items: ['refresh', 'export', 'tracker', '-', 'folder', 'emails', 'settings', '-', 'close'] },
    { label: 'Edit', items: ['undo', 'find'] },
    { label: 'View', items: ['go.today', 'go.new', 'go.reminders', 'go.shared', 'go.orders', 'go.record', 'go.sap', 'go.files', 'go.accrual', 'go.metrics', 'go.history', '-', 'larger', 'smaller', 'normal', '-', 'dark'] },
    { label: 'Invoice', items: ['copy', 'reminders', 'directory'] },
    { label: 'Help', items: ['keys', 'updates', 'about'] }
  ]);
  /* the screen or page in front changed: say again what can be done here (once it is really in front) */
  var soon = 0;
  function again() { clearTimeout(soon); soon = setTimeout(function () { S4.commands.refresh(); AP.emit('view', AP.view()); soon = setTimeout(S4.commands.refresh, 600); }, 60); }
  document.addEventListener('s4-change', function (e) { if (e.detail && (e.detail.view || e.target.id === 'sap-tabs')) again(); });
  document.addEventListener('s4-open', again, true);
  document.addEventListener('s4-close', again, true);
  window.addEventListener('hashchange', again); window.addEventListener('popstate', again);
})();
