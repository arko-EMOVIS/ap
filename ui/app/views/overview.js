/* Overview: an empty view until P4 (AP_Design.md §4). */
AP.views.register('overview', {
  html: function () {
    return AP.views.empty({ icon: 'dashboard', title: 'Nothing to Show Yet', text: 'The day at a glance (what is waiting, what is ready, what is late) shows here once AP keeps the invoices.', milestone: 'Comes in P4' });
  }
});
