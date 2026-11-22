/* Metrics: an empty view until P8 (AP_Design.md §4). */
AP.views.register('metrics', {
  html: function () {
    return AP.views.empty({ icon: 'chart', title: 'No Metrics Yet', text: 'How many invoices came in, how long they took and what held them up will show here.', milestone: 'Comes in P8' });
  }
});
