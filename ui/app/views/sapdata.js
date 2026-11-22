/* SAP Data: an empty view until P4 (AP_Design.md §4). */
AP.views.register('sapdata', {
  html: function () {
    return AP.views.empty({ icon: 'refresh', title: 'No SAP Exports Loaded', text: 'The daily SAP exports AP reads (POs, goods receipts, vendor items) will be listed here with their dates.', milestone: 'Comes in P4' });
  }
});
