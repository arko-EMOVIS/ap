/* The browser mock of the Python bridge: the same methods and shapes as ap.app.bridge.Api, with made-up data only.
   Used when the page runs outside the AP window (tests, screenshots, the cloud). */
(function () {
  var AP = window.AP = window.AP || {};
  function err(code, message) { return { error: { code: code, message: message } }; }
  function validId(id) { return typeof id === 'string' && /^[A-Za-z0-9_.-]{1,64}$/.test(id); }
  AP.mock = {
    app_info: function () {
      return { name: 'AP', version: '0.0.1', frameless: true, python: 'none (browser preview)', pywebview: 'none (browser preview)',
        pymupdf: 'none (browser preview)', orion: 'S4 Orion 1.1.0', pdfjs: 'pdfjs-dist 5.7.284 (standard build)', platform: 'browser', mock: true };
    },
    window_action: function (action) {
      if (['minimize', 'maximize', 'restore', 'toggle', 'close'].indexOf(action) < 0) return err('invalid_input', 'That action is not valid.');
      return err('no_window', 'This is a browser preview: there is no AP window to change.');
    },
    pdf: function (id) {
      if (!validId(id)) return err('invalid_input', 'That doc_id is not valid.');
      if (id !== 'sample' || !(AP.mockData && AP.mockData.samplePdf)) return err('not_found', 'There is no document with that id.');
      return { name: 'Sample Vendor Ltd. INV-0001 (made up).pdf', data_base64: AP.mockData.samplePdf };
    },
    open_external: function (id) {
      if (!validId(id)) return err('invalid_input', 'That doc_id is not valid.');
      return err('not_available', 'Open in Acrobat works on real invoices from P2. This sample has no file.');
    }
  };
})();
