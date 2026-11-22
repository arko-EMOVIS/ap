/* Record in SAP: an empty view until P5 (AP_Design.md §4). */
AP.views.register('record', {
  html: function () {
    return AP.views.empty({ icon: 'check', title: 'Nothing to Record Yet', text: 'Invoices ready to enter in SAP will be listed here, with copy boxes for each SAP field.', milestone: 'Comes in P5' });
  }
});
