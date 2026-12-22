/* AP.api: the page's one way to reach Python.
   - AP.api.<method>(...) returns a Promise of the method's JSON result. An error is { error: { code, message } }
     (from Python, or made here when the bridge itself fails), never a thrown exception.
   - In the AP window calls go to window.pywebview.api. In a plain browser (tests, screenshots) they go to the made-up
     answers in ui/app/mock/, loaded only then. ?mock in the address forces them.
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
    var tries = 0, poll = setInterval(function () {
      if (pyReady()) { clearInterval(poll); resolve('python'); }
      else if (!window.pywebview && document.readyState === 'complete' && ++tries > 4) { clearInterval(poll); resolve('mock'); }
    }, 100);
  }).then(function (b) { return b === 'mock' ? loadMock().then(function () { return b; }) : b; })
    .then(function (b) { AP.backend = b; return b; });

  function failed(message) { return { error: { code: 'bridge_failed', message: message } }; }
  function call(name, args) {
    return AP.ready.then(function (b) {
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
    'open_tracker', 'pdf', 'open_file', 'show_in_folder', 'export_excel', 'open_export', 'set_demo'].forEach(function (name) {
    AP.api[name] = function () { return call(name, Array.prototype.slice.call(arguments)); };
  });
  AP.isError = function (r) { return !!(r && r.error); };

  /* the frameless window: Orion's window buttons ask Python, and the window's state comes back */
  document.addEventListener('s4-window', function (e) {
    AP.api.window_action(e.detail.action).then(function (r) { if (AP.isError(r)) AP.say(r.error.message); });
  });
  AP.on('window', function (s) {
    var root = document.documentElement, words = [s.fullscreen && 'fullscreen', s.maximized && 'maximized'].filter(Boolean);
    root.toggleAttribute('data-window-blurred', s.focused === false);
    if (words.length) root.dataset.windowState = words.join(' '); else delete root.dataset.windowState;
  });
})();
