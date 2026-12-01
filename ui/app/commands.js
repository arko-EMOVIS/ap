/* The one list of commands (AP_Design.md §12): the menu bar, right-click menus, the palette (Ctrl+K), buttons
   (data-cmd) and shortcuts all come from here. Commands that are not built yet are present but disabled
   (enabled() is false), so people learn where they will live. */
(function () {
  var AP = window.AP = window.AP || {};
  var NO = function () { return false; };
  var later = function (id, label, group, extra) {
    var c = { id: id, label: label, group: group, enabled: NO, run: function () {} };
    for (var k in extra || {}) c[k] = extra[k];
    return c;
  };
  /* the destinations, in rail order; Ctrl+1 … Ctrl+7 go to the first seven */
  AP.DESTINATIONS = [
    ['overview', 'Overview', 'dashboard'], ['inbox', 'Inbox', 'inbox'], ['invoices', 'Invoices', 'bills'],
    ['record', 'Record in SAP', 'check'], ['payments', 'Payments', 'wallet'], ['reminders', 'Reminders', 'mail'],
    ['metrics', 'Metrics', 'chart'], ['sapdata', 'SAP Data', 'refresh'], ['settings', 'Settings', 'settings']];

  /* A screen's own commands: AP.commandsFor('inbox', [{ id: 'invoice.add', label: 'Add Invoice', group: 'Invoice',
     run: …, enabled: … }]) from its view file (at load or in wire). A command whose id is a stub here (later(...))
     replaces the stub and so takes its place in the menus; new ids appear in the palette and data-cmd buttons. Views
     are drawn before AP.setupCommands runs, so a plain S4.commands.add from a view would be undone by the stubs:
     this hook adds them after the stubs, or at once if they are already in. */
  /* AP.commandsFor itself is defined in views/views.js, which loads before every view, so a view can call it at
     load; it queues into AP._commandsByArea until setupCommands below has added the stubs. */

  AP.setupCommands = function (app) {
    var viewer = function () { return AP.viewer && AP.viewer.active(); };
    var hasViewer = function () { var v = viewer(); return !!(v && v.doc); };
    var statusBar = function () { return document.querySelector('.s4-statusbar'); };
    var rail = function () { return document.getElementById('rail'); };
    /* Help, Show Demo Data / Show My Data: Python switches modes, then the page reloads and reads app_info().demo again */
    var setDemo = function (on) {
      AP.api.set_demo(on).then(function (r) {
        if (AP.isError(r)) { S4.snackbar({ text: r.error.message }); return; }
        location.reload();
      });
    };
    var go = function (name) { S4.app.go(app, name); };
    var inspector = function () { return document.getElementById('inv-inspector'); };
    /* the invoice a command means: the row's (right-click), the open page's, or the row you are on */
    var invoice = function (ctx) {
      var open = AP.invoicePage && AP.invoicePage.isOpen() && AP.invoicePage.current();
      return open || (AP.invoices && AP.invoices.current()) || null;
    };

    S4.commands.add([
      /* File */
      { id: 'invoice.new', label: 'New Invoice', group: 'File', icon: 'add', shortcut: 'mod+n', keywords: 'inbox add pdf', run: function () { go('inbox'); } },
      { id: 'file.openPdf', label: 'Open PDF…', group: 'File', icon: 'document', shortcut: 'mod+o', keywords: 'view look pdf preview file',
        run: function () { document.getElementById('pdf-input').click(); } },
      later('file.spreadsheet', 'Make AP Spreadsheet', 'File', { icon: 'export', shortcut: 'mod+e' }),
      later('file.register', 'Make Month-End Register…', 'File'),
      later('exports.load', 'Load Newest SAP Exports', 'File', { icon: 'refresh', shortcut: 'f5' }),
      later('file.inboxFolder', 'Open Inbox Folder', 'File', { icon: 'folder' }),
      later('file.handOver', 'Hand Over Editing', 'File'),
      { id: 'app.settings', label: 'Settings', group: 'File', icon: 'settings', shortcut: 'mod+comma', run: function () { go('settings'); } },
      { id: 'app.exit', label: 'Exit', group: 'File', icon: 'logout', palette: false,
        enabled: function () { return AP.backend === 'pywebview'; },
        run: function () { AP.api.window_action('close'); } },
      /* Edit: Orion and the browser handle cut, copy and paste in fields; undo comes with the record (P2) */
      later('edit.undo', 'Undo', 'Edit', { icon: 'undo', shortcut: 'mod+z', palette: false }),
      later('edit.redo', 'Redo', 'Edit', { shortcut: 'mod+shift+z', palette: false }),
      { id: 'edit.cut', label: 'Cut', group: 'Edit', palette: false, run: function () { document.execCommand('cut'); } },
      { id: 'edit.copy', label: 'Copy', group: 'Edit', icon: 'copy', palette: false, run: function () { document.execCommand('copy'); } },
      { id: 'edit.paste', label: 'Paste', group: 'Edit', palette: false, enabled: NO, run: function () {} },
      { id: 'edit.find', label: 'Find', group: 'Edit', icon: 'search', shortcut: 'mod+f', keywords: 'search pdf',
        enabled: hasViewer, run: function () { var v = viewer(); if (v) v.find(); } },
      /* View */
      { id: 'view.sidebar', label: 'Show Sidebar', group: 'View', type: 'check', shortcut: 'mod+b',
        checked: function () { return rail().hasAttribute('data-expanded'); },
        run: function () { rail().querySelector('[data-rail-toggle]').click(); S4.commands.refresh(); } },
      { id: 'view.inspector', label: 'Show Inspector', group: 'View', type: 'check', shortcut: 'mod+alt+i',
        enabled: function () { return !document.querySelector('.s4-view[data-view="invoices"]').hidden; },
        checked: function () { return !inspector().hidden; },
        run: function () { S4.desktop.inspector(inspector(), inspector().hidden); S4.commands.refresh(); } },
      { id: 'view.status', label: 'Show Status Bar', group: 'View', type: 'check',
        checked: function () { return !statusBar().hidden; }, run: function () { statusBar().hidden = !statusBar().hidden; } },
      { id: 'view.invoiceDrafts', label: 'Show Invoice List Drafts', group: 'View', type: 'check', keywords: 'invoices list side panel pdf draft layout',
        checked: function () { return !!(AP.invoiceDrafts && AP.invoiceDrafts.shown()); },
        run: function () { if (AP.invoiceDrafts) AP.invoiceDrafts.set(!AP.invoiceDrafts.shown()); S4.commands.refresh(); } },
      { id: 'pdf.zoomIn', label: 'Zoom In', group: 'PDF', icon: 'ap-zoom-in', shortcut: 'mod+=', enabled: hasViewer, run: function () { viewer().zoom(1.2); } },
      { id: 'pdf.zoomOut', label: 'Zoom Out', group: 'PDF', icon: 'ap-zoom-out', shortcut: 'mod+-', enabled: hasViewer, run: function () { viewer().zoom(1 / 1.2); } },
      { id: 'pdf.fitWidth', label: 'Fit Width', group: 'PDF', enabled: hasViewer, run: function () { viewer().zoom('width'); } },
      { id: 'pdf.fitPage', label: 'Fit Page', group: 'PDF', enabled: hasViewer, run: function () { viewer().zoom('page'); } },
      { id: 'pdf.actual', label: 'Actual Size', group: 'PDF', enabled: hasViewer, run: function () { viewer().zoom('actual'); } },
      { id: 'pdf.rotate', label: 'Rotate View', group: 'PDF', icon: 'ap-rotate', enabled: hasViewer, run: function () { viewer().rotate(); } },
      { id: 'theme.light', label: 'Light', type: 'radio', radio: 'theme', palette: false, checked: function () { return S4.theme().mode === 'light'; }, run: function () { S4.theme({ mode: 'light' }); } },
      { id: 'theme.system', label: 'System', type: 'radio', radio: 'theme', palette: false, checked: function () { return (S4.theme().mode || 'system') === 'system'; }, run: function () { S4.theme({ mode: 'system' }); } },
      { id: 'theme.dark', label: 'Dark', type: 'radio', radio: 'theme', palette: false, checked: function () { return S4.theme().mode === 'dark'; }, run: function () { S4.theme({ mode: 'dark' }); } },
      /* Invoice */
      later('invoice.add', 'Add Invoice', 'Invoice', { icon: 'check', shortcut: 'mod+enter' }),
      { id: 'pdf.openExternal', label: 'Open in Acrobat', group: 'Invoice', icon: 'export', shortcut: 'mod+shift+o',
        enabled: function () { return !!viewer(); }, run: function () { viewer().openExternal(); } },
      later('pdf.openSelected', 'Open Selected in Acrobat', 'Invoice'),
      { id: 'invoice.copyNo', label: 'Copy Invoice No.', group: 'Invoice', icon: 'copy', enabled: function () { return !!invoice(); },
        run: function () { var r = invoice(); if (r) AP.invoices.copyText(r.invoice_number || '', 'Copied ' + (r.invoice_number || 'invoice number')); } },
      { id: 'invoice.copyText', label: 'Copy Text', group: 'Invoice', shortcut: 'mod+shift+c', enabled: function () { return !!invoice(); },
        run: function () { var r = invoice(); if (r) AP.invoices.copyText(AP.invoices.label(r), 'Copied ' + AP.invoices.label(r)); } },
      later('invoice.showFolder', 'Show in Folder', 'Invoice', { icon: 'folder' }),
      later('invoice.match', 'Match', 'Invoice'),
      later('invoice.record', 'Record in SAP', 'Invoice'),
      later('record.confirm', 'Confirm Recorded', 'Invoice', { icon: 'check' }),
      later('invoice.markPaid', 'Mark Paid…', 'Invoice'),
      later('invoice.void', 'Void', 'Invoice'),
      later('invoice.flag', 'Add Flag…', 'Invoice'),
      later('use.invoiceNo', 'Invoice No.', 'Use Selection as', { palette: false }),
      later('use.invoiceDate', 'Invoice Date', 'Use Selection as', { palette: false }),
      later('use.amount', 'Amount', 'Use Selection as', { palette: false }),
      later('use.po', 'PO', 'Use Selection as', { palette: false }),
      later('notInvoice.statement', 'Statement', 'Not an Invoice', { palette: false }),
      later('notInvoice.remittance', 'Remittance', 'Not an Invoice', { palette: false }),
      later('notInvoice.reminder', 'Reminder', 'Not an Invoice', { palette: false }),
      later('notInvoice.notAp', 'Not AP', 'Not an Invoice', { palette: false }),
      later('notInvoice.duplicate', 'Duplicate Of…', 'Not an Invoice', { palette: false }),
      /* Go */
      later('go.next', 'Next', 'Go', { icon: 'forward', shortcut: 'mod+j' }),
      later('go.previous', 'Previous', 'Go', { icon: 'back', shortcut: 'mod+shift+j' }),
      /* Help */
      { id: 'help.keys', label: 'Keyboard Shortcuts', group: 'Help', icon: 'help', shortcut: 'mod+/', keywords: 'keys shortcuts', run: function () { S4.palette.open(); } },
      { id: 'help.samplePdf', label: 'Show Sample PDF', group: 'Help', icon: 'document', keywords: 'viewer demo made up pdf', run: function () { S4.pages.open(app, 'sample-pdf', { title: 'Sample PDF' }); } },
      { id: 'help.demo', label: 'Show Demo Data', group: 'Help', icon: 'bills', keywords: 'demo made up sample data try preview',
        enabled: function () { return AP.backend === 'pywebview' && !AP.demo; },
        run: function () { setDemo(true); } },
      { id: 'help.myData', label: 'Show My Data', group: 'Help', icon: 'bills', keywords: 'real data demo off back',
        enabled: function () { return AP.backend === 'pywebview' && (AP.demo || AP.mode === 'folder'); },
        run: function () { setDemo(false); } },
      later('help.updates', 'Check for Updates', 'Help', { icon: 'download' }),
      { id: 'help.about', label: 'About AP', group: 'Help', icon: 'info', run: function () { go('settings'); setTimeout(function () { if (AP.settings) AP.settings.show('about'); }, 0); } }
    ].concat(AP.DESTINATIONS.map(function (d, i) {
      var c = { id: 'go.' + d[0], label: d[1], group: 'Go', icon: d[2], keywords: 'go to open', paletteLabel: 'Go to ' + d[1], run: function () { go(d[0]); } };
      if (i < 7) c.shortcut = 'mod+' + (i + 1);
      return c;
    })));
    /* the screens' own commands (AP.commandsFor) win over the stubs above, whenever the screen registered them */
    var byArea = AP._commandsByArea;
    AP._commandsReady = true;
    Object.keys(byArea).forEach(function (area) { S4.commands.add(byArea[area]); });

    S4.commands.menu('ap', [
      { label: 'File', items: ['invoice.new', 'file.openPdf', 'file.spreadsheet', 'file.register', 'exports.load', 'file.inboxFolder', 'file.handOver', '-', 'file.demoSetup', 'file.demoOpen', 'file.demoFill', '-', 'app.settings', '-', 'app.exit'] },
      { label: 'Edit', items: ['edit.undo', 'edit.redo', '-', 'edit.cut', 'edit.copy', 'edit.paste', '-', 'edit.find'] },
      { label: 'View', items: ['view.sidebar', 'view.inspector', 'view.status', 'view.invoiceDrafts', '-',
        { label: 'Zoom (PDF)', icon: 'ap-zoom-in', items: ['pdf.zoomIn', 'pdf.zoomOut', '-', 'pdf.fitWidth', 'pdf.fitPage', 'pdf.actual', '-', 'pdf.rotate'] },
        { label: 'Theme', icon: 'dark-mode', items: ['theme.light', 'theme.system', 'theme.dark'] }] },
      { label: 'Invoice', items: ['invoice.add', 'pdf.openExternal', 'pdf.openSelected', '-',
        { label: 'Not an Invoice', items: ['notInvoice.statement', 'notInvoice.remittance', 'notInvoice.reminder', 'notInvoice.notAp', 'notInvoice.duplicate'] },
        { label: 'Use Selection as', items: ['use.invoiceNo', 'use.invoiceDate', 'use.amount', 'use.po'] }, '-',
        'invoice.copyNo', 'invoice.copyText', 'invoice.showFolder', '-', 'record.confirm', 'invoice.markPaid', 'invoice.void', 'invoice.flag'] },
      { label: 'Go', items: AP.DESTINATIONS.slice(0, 8).map(function (d) { return 'go.' + d[0]; }).concat(['-', 'go.next', 'go.previous']) },
      { label: 'Help', items: ['help.keys', 'help.samplePdf', 'help.demo', 'help.myData', '-', 'help.updates', 'help.about'] }]);
  };
})();
