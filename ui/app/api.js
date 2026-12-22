/* AP.api: the page's one way to reach Python.
   - AP.api.<method>(...) returns a Promise of the method's JSON result. An error is { error: { code, message } }
     (from Python, or made here when the bridge itself fails), never a thrown exception.
   - Calls go to window.pywebview.api. Only ?mock (or ?state=) in the address, for tests and screenshots, sends them to
     the made-up answers in ui/app/mock/ instead. Never as a fallback: made-up invoices must not pass for real ones.
     The folder is left out of the installed app.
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
  function loadMock() {
    return ['snapshot.js', 'pdf.js', 'mock.js'].reduce(function (p, f) {
      return p.then(function () {
        return new Promise(function (ok, no) {
          var s = document.createElement('script');
          s.src = new URL('app/mock/' + f, document.baseURI).href; s.onload = ok; s.onerror = no;
          document.head.appendChild(s);
        });
      });
    }, Promise.resolve());
  }

  /* Which backend. pywebview adds window.pywebview just after the page loads; its 'pywebviewready' event was once
     missed after a reload, so its api is also looked for every 100 ms and the event alone is never trusted. */
  AP.backend = null;
  AP.ready = new Promise(function (resolve) {
    if (/(^|[?&])(mock|state)(=|&|$)/.test(location.search.slice(1))) return resolve('mock');
    if (pyReady()) return resolve('python');
    window.addEventListener('pywebviewready', function () { if (pyReady()) resolve('python'); });
    var lost = false, started = Date.now(), poll = setInterval(function () {
      if (pyReady()) { clearInterval(poll); if (lost) location.reload(); else resolve('python'); }
      else if (!lost && Date.now() - started > 20000) { lost = true; resolve('none'); }   /* keeps looking */
    }, 100);
  }).then(function (b) { return b === 'mock' ? loadMock().then(function () { return b; }) : b; })
    .then(function (b) { AP.backend = b; return b; });

  function failed(message) { return { error: { code: 'bridge_failed', message: message } }; }
  function call(name, args) {
    return AP.ready.then(function (b) {
      if (b === 'none') return { error: { code: 'no_bridge', message: 'AP did not start properly. Close it and open it again.' } };
      var api = b === 'python' ? window.pywebview.api : AP.mock;
      if (!api || typeof api[name] !== 'function') return failed('AP cannot do that yet.');
      return Promise.resolve(api[name].apply(api, args)).then(function (r) { return r == null ? {} : r; });
    }).catch(function (e) {
      console.warn('AP: ' + name + ' failed', e);
      return failed('Something went wrong inside AP. Try again.');
    });
  }
  AP.api = {};
  ['app_info', 'window_action', 'setup_status', 'choose_folder', 'snapshot', 'refresh', 'set_mark', 'clear_mark', 'go_to_cell',
    'open_tracker', 'pdf', 'open_file', 'show_in_folder', 'export_excel', 'open_export', 'set_demo', 'line_rules', 'assign_line', 'remove_line_rule',
    'reminders', 'save_person', 'remove_person', 'set_ticks', 'set_reminder_settings', 'reminder_message', 'open_reminder', 'check_sent',
    'mark_sent', 'import_reminders'].forEach(function (name) {
    AP.api[name] = function () { return call(name, Array.prototype.slice.call(arguments)); };
  });
  AP.isError = function (r) { return !!(r && r.error); };

  /* the frameless window: Orion's window buttons ask Python, and the window's state comes back */
  document.addEventListener('s4-window', function (e) {
    AP.api.window_action(e.detail.action).then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
  });
  /* the title bar's empty space, as in any Windows app: double-click to maximize, and again to go back */
  function bar(e) { return e.button === 0 && e.target.matches && e.target.matches('.pywebview-drag-region') && AP.store.info.frameless; }
  document.addEventListener('dblclick', function (e) {
    if (bar(e)) AP.api.window_action('toggle').then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
  });
  /* dragging a maximized window makes it small again under the mouse, and it follows from there. pywebview's own
     dragging only moves the window, so it gets its mousedown once the window is small */
  var held = null;
  document.addEventListener('mousedown', function (e) {
    if (!e.isTrusted || !bar(e) || !/maximized/.test(document.documentElement.dataset.windowState || '')) return;
    e.stopPropagation();
    held = { el: e.target, x: e.screenX, y: e.screenY, at: e.clientX / window.innerWidth, top: e.clientY, now: e, going: false };
  }, true);
  window.addEventListener('mousemove', function (e) {
    var d = held; if (!d || !e.isTrusted) return;
    if (!(e.buttons & 1)) { held = null; return; }
    d.now = e;
    if (d.going || Math.hypot(e.screenX - d.x, e.screenY - d.y) < 5) return;
    d.going = true;
    var wide = window.innerWidth;
    AP.api.window_action('restore').then(function (r) {
      if (AP.isError(r)) { held = null; return AP.say(r.error.message); }
      var tries = 0;
      (function follow() {                       /* the page learns its new size a moment later */
        if (held !== d) return;
        if (window.innerWidth === wide && ++tries < 20) return void setTimeout(follow, 15);
        held = null;
        function tell(to, type, x, y) { to.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, buttons: 1, clientX: x, clientY: y, screenX: d.now.screenX, screenY: d.now.screenY })); }
        tell(d.el, 'mousedown', Math.round(d.at * window.innerWidth), d.top);
        tell(window, 'mousemove', d.now.clientX, d.now.clientY);
      })();
    });
  }, true);
  window.addEventListener('mouseup', function () { held = null; }, true);
  AP.on('window', function (s) {
    var root = document.documentElement, words = [s.fullscreen && 'fullscreen', s.maximized && 'maximized'].filter(Boolean);
    root.toggleAttribute('data-window-blurred', s.focused === false);
    if (words.length) root.dataset.windowState = words.join(' '); else delete root.dataset.windowState;
  });
})();
