/* AP.api: the page's one way to reach Python.
   - AP.api.<method>(...) returns a Promise of the method's JSON result. An error is { error: { code, message } }
     (from Python, or made here when the bridge itself fails), never a thrown exception.
   - Calls go to window.pywebview.api. The tests put the real Python behind it too (tests/e2e/harness.py).
   - AP.on(name, fn) / AP.emit(name, payload): the event bus. Python calls AP.emit('progress' | 'snapshot' |
     'refresh_failed' | 'window', payload). */
(function () {
  var AP = window.AP = window.AP || {};

  var handlers = {};
  AP.on = function (name, fn) { (handlers[name] = handlers[name] || []).push(fn); };
  AP.emit = function (name, payload) {
    (handlers[name] || []).slice().forEach(function (fn) { try { fn(payload); } catch (e) { console.error('AP: ' + name + ' failed', e); } });
  };

  function pyReady() { return !!(window.pywebview && window.pywebview.api && typeof window.pywebview.api.app_info === 'function'); }
  /* Which backend. pywebview adds window.pywebview just after the page loads; its 'pywebviewready' event was once
     missed after a reload, so its api is also looked for every 100 ms and the event alone is never trusted. */
  AP.backend = null;
  AP.ready = new Promise(function (resolve) {
    if (pyReady()) return resolve('python');
    window.addEventListener('pywebviewready', function () { if (pyReady()) resolve('python'); });
    var lost = false, started = Date.now(), poll = setInterval(function () {
      if (pyReady()) { clearInterval(poll); if (lost) location.reload(); else resolve('python'); }
      else if (!lost && Date.now() - started > 20000) { lost = true; resolve('none'); }   /* keeps looking */
    }, 100);
  }).then(function (b) { AP.backend = b; return b; });

  function failed(message) { return { error: { code: 'bridge_failed', message: message } }; }
  function call(name, args) {
    return AP.ready.then(function (b) {
      if (b === 'none') return { error: { code: 'no_bridge', message: 'AP could not start. Close it and open it again.' } };
      var api = window.pywebview.api;
      if (!api || typeof api[name] !== 'function') return failed('AP cannot do that yet.');
      return Promise.resolve(api[name].apply(api, args)).then(function (r) { return r == null ? {} : r; });
    }).catch(function (e) {
      console.warn('AP: ' + name + ' failed', e);
      return failed('Something went wrong inside AP. Try again.');
    });
  }
  AP.api = {};
  ['app_info', 'page_missed', 'window_action', 'setup_status', 'choose_folder', 'snapshot', 'refresh', 'set_mark', 'clear_mark', 'go_to_cell',
    'open_tracker', 'pdf', 'open_file', 'show_in_folder', 'open_issue_folder', 'export_excel', 'open_export', 'set_demo', 'line_rules', 'assign_line', 'remove_line_rule',
    'reminders', 'save_person', 'remove_person', 'set_ticks', 'assign_reminder', 'set_reminder_settings', 'reminder_message', 'open_reminder', 'check_sent',
    'mark_sent', 'import_reminders', 'set_zoom',
    /* history */ 'activity', 'undo_act', 'undo_batch', /* export */ 'export_info', 'choose_export_folder', 'show_export',
    /* reminders */ 'open_reminders', /* Accrual */ 'accrual', 'choose_accrual', 'accrual_table', /* Invoice Filing */ 'stamp_look', 'stamp', 'stamp_pdfs', 'stamp_folders', 'look_moves', 'move_pdfs', 'look_renames', 'rename_pdf', /* Record in SAP */ 'set_recorded', /* New Invoices */ 'new_invoices', 'email_folder', 'choose_email_folder', 'new_invoice_choices', 'type_new_invoice', 'set_not_invoice', 'save_new_invoice', 'open_email', /* Matching */ 'match_settings', 'change_setting', 'choose_settings',
    /* updates */ 'update_status', 'check_updates', 'save_update_key', 'remove_update_key', 'restart_to_update'].forEach(function (name) {
    AP.api[name] = function () { return call(name, Array.prototype.slice.call(arguments)); };
  });
  AP.isError = function (r) { return !!(r && r.error); };

  /* Orion's window buttons ask Python, and the window's state comes back. Dragging and double-click on the title bar
     are Windows' own (src/ap/app/nativeframe.py) */
  document.addEventListener('s4-window', function (e) {
    AP.api.window_action(e.detail.action).then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
  });
  document.addEventListener('pointerdown', function (e) { if (e.target.id === 'edge' && e.button === 0) { e.preventDefault(); AP.api.window_action('resize'); } });
  AP.on('window', function (s) {
    var root = document.documentElement, words = [s.fullscreen && 'fullscreen', s.maximized && 'maximized'].filter(Boolean);
    root.toggleAttribute('data-window-blurred', s.focused === false);
    if (words.length) root.dataset.windowState = words.join(' '); else delete root.dataset.windowState;
  });
})();
