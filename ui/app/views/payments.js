/* Payments: an empty view until P6 (AP_Design.md §4). */
AP.views.register('payments', {
  html: function () {
    return AP.views.empty({ icon: 'wallet', title: 'No Payments Yet', text: 'Recorded invoices waiting for payment will be listed here, ready to mark paid.', milestone: 'Comes in P6' });
  }
});
