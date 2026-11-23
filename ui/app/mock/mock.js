/* The browser mock of the Python bridge: the same methods and shapes as ap.app.bridge.Api, with made-up data only.
   Used when the page runs outside the AP window (tests, screenshots, the cloud). */
(function () {
  var AP = window.AP = window.AP || {};
  function err(code, message) { return { error: { code: code, message: message } }; }
  function validId(id) { return typeof id === 'string' && /^[A-Za-z0-9_.-]{1,64}$/.test(id); }
  function data() { return AP.mockData && AP.mockData.invoices; }
  /* ?nodb in the URL shows the no-database state */
  var noDb = /(^|[?&])nodb(=|&|$)/.test(location.search.slice(1));
  function dbState() {
    var d = data();
    if (noDb || !d) return { present: false, invoices: 0, file: null, last_import: null, message: 'There is no database yet. Run the tracker import (see docs/STATUS.md).' };
    return { present: true, invoices: d.list.length, file: 'AP.sqlite', last_import: '2026-11-20', message: null };
  }
  function find(id) { var d = data(); return d && d.list.filter(function (i) { return i.id === id; })[0]; }
  function detail(inv) {
    var d = data(), copy = JSON.parse(JSON.stringify(inv));
    copy.age_days = inv.age_days;
    return { invoice: copy, history: JSON.parse(JSON.stringify(d.history[inv.id] || [])) };
  }
  AP.mock = {
    app_info: function () {
      return { name: 'AP', version: '0.0.1', frameless: true, python: 'none (browser preview)', pywebview: 'none (browser preview)',
        pymupdf: 'none (browser preview)', orion: 'S4 Orion 1.1.0', pdfjs: 'pdfjs-dist 5.7.284 (standard build)', platform: 'browser', mock: true, build: 'development', database: dbState() };
    },
    invoices: function () {
      var d = data(), st = dbState();
      if (!st.present) return { invoices: [], counts: {}, database: st };
      return { invoices: d.list.map(d.row), counts: d.counts(), database: st };
    },
    invoice: function (id) {
      if (typeof id !== 'number' || id < 1 || id % 1) return err('invalid_input', 'That invoice_id is not valid.');
      if (!dbState().present) return err('no_database', 'There is no database yet.');
      var inv = find(id); if (!inv) return err('not_found', 'There is no invoice with that id.');
      return detail(inv);
    },
    update_notes: function (id, notes) {
      if (typeof id !== 'number' || id < 1 || id % 1) return err('invalid_input', 'That invoice_id is not valid.');
      if (notes != null && (typeof notes !== 'string' || notes.length > 4000)) return err('invalid_input', 'That notes is not valid.');
      var inv = find(id); if (!inv) return err('not_found', 'There is no invoice with that id.');
      var text = (notes || '').trim() || null;
      if (text !== inv.notes) {
        var h = AP.mockData.invoices.history; (h[id] = h[id] || []).push({ id: Date.now(), at: new Date().toISOString(), by: 'Pat Example', action: 'edited', field: 'notes', field_label: 'Notes', old: inv.notes, new: text, note: null });
        inv.notes = text;
      }
      return detail(inv);
    },
    set_demo: function () { return err('no_window', 'This is a browser preview: it already shows made-up data.'); },
    window_action: function (action) {
      if (['minimize', 'maximize', 'restore', 'toggle', 'close'].indexOf(action) < 0) return err('invalid_input', 'That action is not valid.');
      return err('no_window', 'This is a browser preview: there is no AP window to change.');
    },
    pdf: function (id) {
      if (!validId(id)) return err('invalid_input', 'That doc_id is not valid.');
      var isDoc = /^doc-\d+-\d+$/.test(id);
      if ((id !== 'sample' && !isDoc) || !(AP.mockData && AP.mockData.samplePdf)) return err('not_found', 'There is no document with that id.');
      return { name: 'Sample Vendor Ltd. INV-0001 (made up).pdf', data_base64: AP.mockData.samplePdf };
    },
    open_external: function (id) {
      if (!validId(id)) return err('invalid_input', 'That doc_id is not valid.');
      return err('not_available', 'Open in Acrobat works in the AP window on Windows. This is a browser preview.');
    }
  };

  /* Answers recorded from Python on the demo world (mock/recorded/<area>.js, written by scripts/make_mock_data.py from
     each api_<area>.py's RECORD), keyed 'name|' + JSON.stringify(args), or 'name|*' for any arguments. */
  AP.mockRecorded = AP.mockRecorded || {};
  /* One call in the browser preview: the hand-written mock above first, then the recorded answers, else a sentence. */
  AP.mockAnswer = function (name, args) {
    args = args || [];
    if (typeof AP.mock[name] === 'function') return AP.mock[name].apply(AP.mock, args);
    var rec = AP.mockRecorded, key = name + '|' + JSON.stringify(args);
    var hit = Object.prototype.hasOwnProperty.call(rec, key) ? rec[key] : Object.prototype.hasOwnProperty.call(rec, name + '|*') ? rec[name + '|*'] : undefined;
    if (hit !== undefined) return JSON.parse(JSON.stringify(hit));   /* a copy: a view may change what it gets */
    return err('not_in_preview', 'This is a browser preview: that action works in the AP window.');
  };
})();
