/* AP.api: the page's one way to reach Python (AP_Design.md §7).
   - AP.api.<method>(...) returns a Promise of the method's JSON result. Errors come back as { error: { code, message } }
     (from Python, or made here when the bridge itself fails), never as a thrown exception.
   - Inside the AP window every call goes to pywebview's js_api (window.pywebview.api), in demo mode too (Python then
     works on a made-up world). In a plain browser (tests, screenshots, the cloud) they go to the mock in ui/app/mock/
     (AP.mockAnswer: the hand-written AP.mock, then the answers recorded from Python in mock/recorded/). ?mock in the
     URL forces the mock.
   - AP.on(name, fn) / AP.emit(name, payload): the event bus; Python raises events with evaluate_js("AP.emit(...)").
   - AP.onWindowState: set by the shell shim; 'window-state' events from Python are passed to it.
   - Inside pywebview the orionShell shim is installed, then Orion's shell-bridge.js is loaded, so the bridge sees it. */
(function () {
  var AP = window.AP = window.AP || {};

  /* ---------- events ---------- */
  var handlers = {};
  AP.on = function (name, fn) { (handlers[name] = handlers[name] || []).push(fn); return function () { handlers[name] = handlers[name].filter(function (f) { return f !== fn; }); }; };
  AP.emit = function (name, payload) {
    (handlers[name] || []).slice().forEach(function (fn) { try { fn(payload); } catch (e) { console.warn('AP: handler for ' + name + ' failed', e); } });
  };
  AP.onWindowState = null;
  AP.on('window-state', function (s) { if (typeof AP.onWindowState === 'function') AP.onWindowState(s); });

  /* ---------- which backend ---------- */
  function pyReady() { return !!(window.pywebview && window.pywebview.api && typeof window.pywebview.api.app_info === 'function'); }
  var forcedMock = /(^|[?&])mock(=|&|$)/.test(location.search.slice(1));
  AP.demo = false;                                     /* true in demo mode: Python works on its made-up world */
  AP.mode = 'real';                                    /* 'real', 'demo' or 'folder' (a demo folder the person picked) */
  AP.backend = null;                                   /* 'pywebview' | 'mock', once known */
  AP.ready = new Promise(function (resolve) {
    if (forcedMock) return resolve('mock');
    if (pyReady()) return resolve('pywebview');
    window.addEventListener('pywebviewready', function () { resolve('pywebview'); }, { once: true });
    /* pywebview adds window.pywebview just after the page loads. A page that has none a moment after loading is in
       a browser: it uses the mock. If pywebview turns up later after all, the next calls go to it (see below).
       The 'pywebviewready' event alone is not trusted: if it is missed (it was, after a reload, in Edge) the page
       would wait for ever with no data, so while window.pywebview is there its api is looked for every 100 ms. */
    function fallback() {
      setTimeout(function () { if (!window.pywebview) resolve('mock'); }, 250);
      var tries = 0, poll = setInterval(function () {
        if (pyReady()) { clearInterval(poll); resolve('pywebview'); if (AP.backend === 'mock') lateSwitch(); }
        else if (++tries > 300) clearInterval(poll);   /* 30 s: then only the event or the late switch below */
      }, 100);
    }
    if (document.readyState === 'complete') fallback(); else window.addEventListener('load', fallback, { once: true });
  }).then(function (b) {
    AP.backend = b;
    if (b !== 'pywebview') return b;
    installShell();
    return detectDemo();
  }).then(function (b) { AP.emit('backend', b); return b; });
  /* demo mode: Python says so in app_info; the calls still go to Python, which answers from its made-up world */
  function detectDemo() {
    return Promise.resolve(window.pywebview.api.app_info()).then(function (i) {
      AP.demo = !!(i && i.demo); AP.mode = (i && i.mode) || (AP.demo ? 'demo' : 'real');   /* real, demo or folder (a demo folder) */
    }, function () {}).then(function () { return 'pywebview'; });
  }
  /* a late pywebview (slow machine): switch to it, install the shell and tell the page so it reloads its data */
  function lateSwitch() {
    if (AP.backend === 'mock' && !forcedMock) { AP.backend = 'pywebview'; installShell(); detectDemo().then(function () { AP.emit('backend', 'pywebview'); }); }
  }
  window.addEventListener('pywebviewready', lateSwitch);

  function bridgeError(message) { return { error: { code: 'bridge_failed', message: message } }; }
  function call(name, args) {
    return AP.ready.then(function () {
      var answer;
      if (AP.backend === 'pywebview') {
        var py = window.pywebview.api;
        if (!py || typeof py[name] !== 'function') return bridgeError('AP cannot do that yet.');
        answer = function () { return py[name].apply(py, args); };
      } else {
        if (typeof AP.mockAnswer !== 'function') return bridgeError('AP cannot do that yet.');
        answer = function () { return AP.mockAnswer(name, args); };
      }
      return Promise.resolve().then(answer).then(function (r) {
        return r == null ? {} : r;
      }, function (e) {
        console.warn('AP: ' + name + ' failed', e);
        return bridgeError('Something went wrong talking to AP. Try again.');
      });
    });
  }
  /* AP.api.<anyName>(...): no list to keep; a name Python (or the mock) lacks answers with an error. 'then' and the
     like are left out so AP.api is never mistaken for a Promise. */
  var SKIP = { then: 1, catch: 1, finally: 1, toJSON: 1, constructor: 1, valueOf: 1, toString: 1 };
  AP.api = new Proxy({}, {
    get: function (made, name) {
      if (typeof name !== 'string' || SKIP[name] || name.charAt(0) === '_') return undefined;
      return made[name] || (made[name] = function () { return call(name, Array.prototype.slice.call(arguments)); });
    }
  });
  AP.isError = function (r) { return !!(r && r.error); };

  /* ---------- the shell shim (AP_Design.md §3.3), then Orion's shell bridge ---------- */
  var shellInstalled = false;
  function installShell() {
    if (shellInstalled) return; shellInstalled = true;
    window.orionShell = {
      name: 'pywebview', platform: 'windows',
      setMenu: function () {}, onMenu: function () {},
      windowAction: function (a) {
        AP.api.window_action(a).then(function (r) { if (AP.isError(r) && window.S4) S4.snackbar({ text: r.error.message }); });
      },
      onWindowState: function (fn) { AP.onWindowState = fn; }
    };
    var s = document.createElement('script');
    s.src = new URL('vendor/orion/shell-bridge.js', document.baseURI).href;
    document.body.appendChild(s);
  }
})();
