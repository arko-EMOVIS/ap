/* Invoices: an empty view until P2 (AP_Design.md §4). */
AP.views.register('invoices', {
  html: function () {
    return AP.views.empty({ icon: 'bills', title: 'No Invoices Yet', text: 'Every invoice AP keeps will be listed here, with its status and flags. There is no database yet.', milestone: 'Comes in P2' });
  }
});
