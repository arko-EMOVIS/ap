/* Test only (tests/e2e/harness.py), never part of ui/: stands in for pywebview inside the AP window.
   - window.pywebview.api.<name>(...) posts the arguments to the harness on 127.0.0.1, which runs the real Python
     Api.<name> and answers as pywebview does (a Promise of the JSON result; a Python exception rejects it).
   - Arguments go through JSON.stringify, as pywebview's own stringify does.
   - window.pywebview appears just after the page has loaded and 'pywebviewready' fires then, as in WebView2.
   - Scripts Python runs with window.evaluate_js (events: AP.emit(...)) are fetched and run every 100 ms. */
(function () {
  if (window !== window.top) return;            /* the page only, never a frame inside it */
  var CHANNEL = '/__ap_test__/';
  /* the answer is the script pywebview would run: eval("window.__apTestReturn[id]({value: '…'})"); the callback
     below is pywebview's own _checkValue */
  var returns = window.__apTestReturn = {}, next = 1;
  function call(name, args) {
    var id = String(next++);
    var answer = new Promise(function (resolve, reject) {
      returns[id] = function (o) {
        delete returns[id];
        if (o.isError) { var e = JSON.parse(o.value), err = new Error(e.message); err.name = e.name; reject(err); }
        else resolve(JSON.parse(o.value));
      };
    });
    return fetch(CHANNEL + 'call/' + encodeURIComponent(name) + '?id=' + id, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args)
    }).then(function (r) {
      return r.text().then(function (t) {
        if (!r.ok) { delete returns[id]; var e = JSON.parse(t), err = new Error(e.message); throw err; }
        (0, eval)(t);
        return answer;
      });
    });
  }
  var api = new Proxy({}, {
    get: function (made, name) {
      if (typeof name !== 'string' || name === 'then' || name.charAt(0) === '_') return undefined;
      return made[name] || (made[name] = function () { return call(name, Array.prototype.slice.call(arguments)); });
    }
  });
  function install() {
    window.pywebview = { api: api, platform: 'edgechromium', token: 'test' };
    if (!window.__apTestSkipReady) window.dispatchEvent(new Event('pywebviewready'));   /* a test can lose the event */
    setInterval(function () {
      fetch(CHANNEL + 'events').then(function (r) { return r.json(); }).then(function (scripts) {
        scripts.forEach(function (s) { try { (0, eval)(s); } catch (e) { console.error('AP test: event script failed', e); } });
      }, function () {});
    }, 100);
  }
  if (document.readyState === 'complete') setTimeout(install, 30);
  else window.addEventListener('load', function () { setTimeout(install, 30); }, { once: true });
})();
